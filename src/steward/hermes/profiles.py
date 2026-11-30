"""Wire Steward into Hermes.

Hermes already solves multi-agent isolation with profiles: each profile is a
separate ``HERMES_HOME`` with its own config, ``.env``, ``SOUL.md``, memories,
sessions, skills and gateway state. Steward maps **one person → one profile**,
which is what makes "the agent knows it is Arjun" structural rather than a
role-play instruction.

This module writes, idempotently:

* ``~/.hermes/profiles/<person>/config.yaml``  — model + ``mcp_servers`` + plugin
* ``~/.hermes/profiles/<person>/SOUL.md``      — identity and behaviour rules
* ``~/.hermes/profiles/<person>/.env``         — ``STEWARD_TOKEN`` only
* ``~/.hermes/plugins/steward/``               — native tools + hooks
* the default profile's ``config.yaml``        — same MCP block, for ``hermes chat``

It never overwrites unrelated keys: existing config is loaded and merged.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml

from steward.config import Config
from steward.hermes.models import LLM_ENV_KEYS, model_config
from steward.models import Person

PLUGIN_SOURCE = Path(__file__).resolve().parent / "plugin"
PLUGIN_FILES = ("plugin.yaml", "__init__.py", "schemas.py", "tools.py")
STEWARD_MODULES = {
    "steward-identity": "steward.mcp.identity",
    "steward-home": "steward.mcp.home",
    "steward-desktop": "steward.mcp.desktop",
}


def hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes")).expanduser()


def profile_dir(profile: str) -> Path:
    return hermes_home() / "profiles" / profile


def mcp_servers_block(config: Config, daemon_url: str | None = None) -> dict[str, Any]:
    """The exact ``mcp_servers`` mapping Hermes expects.

    ``env`` is filtered by Hermes for stdio servers, so the token must be
    listed explicitly. ``tools.exclude`` keeps Steward's own dangerous verbs out
    of reach even if a future version adds them.
    """
    url = daemon_url or os.environ.get("STEWARD_URL", "http://127.0.0.1:8790")
    block: dict[str, Any] = {}
    for name, module in STEWARD_MODULES.items():
        block[name] = {
            "command": sys.executable,
            "args": ["-m", module],
            "env": {"STEWARD_URL": url, "STEWARD_TOKEN": "${STEWARD_TOKEN}"},
            "timeout": 90,
            "enabled": True,
        }
    block["steward-identity"]["tools"] = {"exclude": []}
    block["steward-home"]["tools"] = {"exclude": ["unlock", "disarm"]}
    return block


def soul_markdown(person: Person, config: Config) -> str:
    site = config.site.get("name", "this site")
    lines = [
        f"# {person.name}",
        "",
        f"You are the Steward agent for **{person.name}** at **{site}**.",
        f"Your Hermes profile is `{person.profile}`; it is yours alone. Never pretend to be another person.",
        "",
        "## Before acting",
        "1. Call `who_is_here` before any personalised request (music, mail, YouTube, apps, files).",
        "2. If `decision` is not `confident`, say so and ask the person to confirm or speak a sentence.",
        "   Never switch an account, open someone's mail, or reveal preferences on a guess.",
        "3. Use `explain_identity` when asked how you know.",
        "",
        "## Device and desktop work",
        "- Read state first (`home_status`), then change one thing at a time with `set_device`.",
        "- Use the exact entity ids returned. Never invent an entity id.",
        "- Prefer `open_service_as` over guessing URLs: it uses each person's own browser profile.",
        "",
        "## Boundaries",
        "- Unlocking, disarming, payments, sending messages as someone, and shell access are hard-denied.",
        "  If asked, explain that Steward refuses and offer a safe alternative.",
        "- High-risk actions need a human confirmation; ask plainly and wait.",
        "- Never read biometric scores, embeddings or tokens aloud.",
        "",
    ]
    if person.apps:
        lines.append(f"Usual apps: {', '.join(person.apps)}.")
    if person.accounts:
        lines.append("Account labels: " + ", ".join(f"{k}={v}" for k, v in person.accounts.items()) + ".")
    return "\n".join(lines)


def _merge_profile_config(
    profile_path: Path, *, model: dict | None, mcp: dict, overwrite_model: bool = False
) -> Path:
    path = profile_path / "config.yaml"
    data: dict[str, Any] = {}
    if path.exists():
        try:
            loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if isinstance(loaded, dict):
                data = loaded
        except yaml.YAMLError:
            # Never destroy a config we cannot parse; back it up and start clean.
            shutil.copy2(path, path.with_suffix(".yaml.bak"))

    servers = dict(data.get("mcp_servers") or {})
    servers.update(mcp)
    data["mcp_servers"] = servers
    if model:
        existing_model = dict(data.get("model") or {})
        configured = any(
            existing_model.get(key) for key in ("provider", "default", "model")
        )
        if overwrite_model:
            # Moving to another model must not leave the old endpoint behind:
            # a stale `base_url` sends cloud requests to a local port. `model`
            # is a legacy alias for `default`; never keep both.
            for stale in ("model", "base_url", "context_length", "api_mode"):
                existing_model.pop(stale, None)
            existing_model.update(model)
        elif not configured:
            existing_model.update(model)
        data["model"] = existing_model

    plugins = dict(data.get("plugins") or {})
    enabled = list(plugins.get("enabled") or [])
    if "steward" not in enabled:
        enabled.append("steward")
    plugins["enabled"] = enabled
    data["plugins"] = plugins

    profile_path.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


def install_plugin() -> Path:
    """Copy the native plugin into the global Hermes plugins directory."""
    target = hermes_home() / "plugins" / "steward"
    target.mkdir(parents=True, exist_ok=True)
    for name in PLUGIN_FILES:
        source = PLUGIN_SOURCE / name
        if source.exists():
            shutil.copy2(source, target / name)
    return target


def _write_env(profile_path: Path, env: dict[str, str]) -> None:
    """Write the keys Hermes needs in this profile, replacing stale values.

    A profile is a separate ``HERMES_HOME``: Hermes reads API keys from *its*
    ``.env``, not from the project's. Copying the model key and the daemon
    token here is what makes ``arjun chat`` work straight after
    ``steward init`` instead of failing with "no API key".
    """
    wanted = {
        "STEWARD_TOKEN": env.get("STEWARD_TOKEN", ""),
        "STEWARD_URL": env.get("STEWARD_URL", "http://127.0.0.1:8790"),
    }
    for key in LLM_ENV_KEYS:
        if env.get(key):
            wanted[key] = env[key]

    path = profile_path / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    out: list[str] = []
    seen: set[str] = set()
    for line in lines:
        stripped = line.strip()
        key = stripped.split("=", 1)[0] if "=" in stripped and not stripped.startswith("#") else ""
        if key in wanted:
            out.append(f"{key}={wanted[key]}")
            seen.add(key)
        else:
            out.append(line)
    if out and out[-1].strip():
        out.append("")
    out.extend(f"{key}={value}" for key, value in wanted.items() if key not in seen)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def ensure_profile(person: Person, config: Config, *, model: dict | None,
                   mcp: dict, env: dict[str, str],
                   overwrite_model: bool = False) -> list[str]:
    """Create a profile if needed and write every Steward-owned file."""
    lines: list[str] = []
    target = profile_dir(person.profile)
    existed = target.exists()
    if not existed:
        # Prefer the real CLI so aliases and seeded skills are correct, but do
        # not require it: a directory with config.yaml is a valid profile.
        hermes = shutil.which("hermes")
        if hermes:
            subprocess.run(
                [hermes, "profile", "create", person.profile],
                capture_output=True, text=True, timeout=120, check=False,
            )
        target.mkdir(parents=True, exist_ok=True)

    _merge_profile_config(target, model=model, mcp=mcp, overwrite_model=overwrite_model)
    (target / "SOUL.md").write_text(soul_markdown(person, config), encoding="utf-8")
    _write_env(target, env)
    lines.append(
        f"profile {person.profile}: {'updated' if existed else 'created'} "
        f"({target})"
    )
    return lines


def sync_all(config: Config, *, provider: str = "", model: str = "",
             base_url: str = "", context_length: int | None = None,
             env: dict[str, str] | None = None,
             overwrite_model: bool = False) -> list[str]:
    """Write every person's profile plus the default profile. Idempotent.

    ``provider`` is a key from :data:`steward.hermes.models.PROVIDERS`. An
    existing, explicitly configured model is left alone unless
    ``overwrite_model`` is set (which ``steward llm`` and an explicit
    ``steward init --llm`` do).
    """
    env = dict(env or {})
    env.setdefault("STEWARD_TOKEN", "")
    mcp = mcp_servers_block(config)
    model_block: dict[str, Any] = (
        model_config(provider, model, base_url, context_length) if provider else {}
    )

    lines: list[str] = []
    for person in config.people.values():
        lines.extend(
            ensure_profile(
                person, config, model=model_block, mcp=mcp, env=env,
                overwrite_model=overwrite_model,
            )
        )

    # The default profile gets the same tools so a plain `hermes chat` works.
    default_home = hermes_home()
    default_home.mkdir(parents=True, exist_ok=True)
    _merge_profile_config(
        default_home, model=model_block, mcp=mcp, overwrite_model=overwrite_model
    )
    lines.append(f"default profile updated ({default_home / 'config.yaml'})")

    plugin = install_plugin()
    lines.append(f"plugin installed ({plugin})")
    lines.append("per-user gateway routing: see docs/HERMES-INTEGRATION.md (gateway.profile_routes)")
    return lines


def print_profile_routes(config: Config) -> str:
    """A ready-to-paste ``gateway.profile_routes`` stub for messaging gateways."""
    routes = []
    for person in config.people.values():
        routes.append(
            {
                "name": f"{person.id}-telegram",
                "platform": "telegram",
                "chat_id": f"<{person.id} telegram chat id>",
                "profile": person.profile,
            }
        )
    return json.dumps({"gateway": {"multiplex_profiles": True, "profile_routes": routes}}, indent=2)
