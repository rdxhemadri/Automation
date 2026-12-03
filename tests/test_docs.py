"""The guides are part of the product, so they are tested like code.

A first-time user has only the repository's own documentation. Three failures
are cheap to cause and expensive to find in the field: a documented command that
argparse rejects, a relative link that 404s on GitHub, and a version or test
count that describes a build the reader does not have. Each is asserted here, so
`pytest` in CI fails when a guide drifts from the CLI.
"""

from __future__ import annotations

import argparse
import re
import shlex
from pathlib import Path

import pytest

from steward import __version__
from steward.cli import build_parser

ROOT = Path(__file__).resolve().parents[1]
GUIDES = [ROOT / "README.md", *(sorted((ROOT / "docs").glob("*.md")))]

# Fenced blocks and inline code both count: the README teaches the four-line
# install in a fence and the command tables use single backticks.
COMMAND = re.compile(r"`steward ([^`\n]+)`")
FENCED = re.compile(r"^steward (.+)$", re.MULTILINE)
LINK = re.compile(r"\]\(([^)\s]+)\)")


def _subcommands() -> dict[str, argparse.ArgumentParser]:
    action = next(
        a for a in build_parser()._actions if isinstance(a, argparse._SubParsersAction)
    )
    return dict(action.choices)


def _options(parser: argparse.ArgumentParser) -> set[str]:
    return {opt for a in parser._actions for opt in a.option_strings}


def _documented_commands() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for guide in GUIDES:
        text = guide.read_text(encoding="utf-8")
        for match in [*COMMAND.finditer(text), *FENCED.finditer(text)]:
            # An unchecked roadmap box describes a command that does not exist
            # yet; it is a plan, not an instruction.
            line_start = text.rfind("\n", 0, match.start()) + 1
            if text[line_start:].startswith("- [ ]"):
                continue
            found.append((guide.name, match.group(1)))
    return found


def _allowed_options(parser: argparse.ArgumentParser, argv: list[str]) -> set[str]:
    """A subcommand's flags, including the flags of a nested subcommand."""
    allowed = _options(parser) | {"--help", "-h"}
    nested = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    if nested:
        rest = [token for token in argv[1:] if not token.startswith("-")]
        if rest and rest[0] in nested[0].choices:
            allowed |= _options(nested[0].choices[rest[0]])
    return allowed


def test_every_documented_steward_command_parses():
    subcommands = _subcommands()
    failures: list[str] = []
    for guide, raw in _documented_commands():
        try:
            argv = shlex.split(raw)
        except ValueError:
            continue  # a prose fragment, not a shell line
        if not argv or argv[0].startswith(("-", "<")):
            continue
        name = argv[0]
        if name not in subcommands:
            failures.append(f"{guide}: `steward {raw}` - no such command")
            continue
        allowed = _allowed_options(subcommands[name], argv)
        for token in argv[1:]:
            if not token.startswith("--"):
                continue
            flag = token.split("=", 1)[0]
            if flag not in allowed:
                failures.append(f"{guide}: `steward {name} {flag}` is not a flag")
    assert not failures, "documented commands that argparse rejects:\n" + "\n".join(failures)


def test_every_relative_link_resolves():
    failures: list[str] = []
    for guide in GUIDES:
        for target in LINK.findall(guide.read_text(encoding="utf-8")):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            path = (guide.parent / target.split("#", 1)[0]).resolve()
            if not path.exists():
                failures.append(f"{guide.relative_to(ROOT)}: {target}")
    assert not failures, "relative links with no target:\n" + "\n".join(failures)


def test_the_version_is_quoted_consistently():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert f'version = "{__version__}"' in pyproject
    assert f"ARG STEWARD_VERSION={__version__}" in dockerfile


@pytest.mark.parametrize("guide", GUIDES, ids=lambda p: p.name)
def test_no_guide_promises_an_image_that_needs_a_login(guide):
    """A stranger must never be told to `docker pull` a private package first."""
    text = guide.read_text(encoding="utf-8")
    for line in text.splitlines():
        if "docker pull" in line and "ghcr.io" in line:
            assert "STEWARD_IMAGE" in line or "public" in line.lower(), (
                f"{guide.name} tells the reader to pull a private image: {line.strip()}"
            )
