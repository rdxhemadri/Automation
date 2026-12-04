"""Desired state, not one-shot generation.

``steward init`` writes profiles, MCP registrations, ``SOUL.md`` and the plugin
once. After a Hermes upgrade, a hand edit or a removed person, the documented
fix was "re-run init" — which regenerates everything and tells you nothing about
what was wrong.

``steward apply`` compares ``steward.yaml`` with what is actually on disk and
reports drift in the same vocabulary an operator would use::

    drift  profile priya        missing mcp server steward-desktop
    drift  SOUL.md arjun        modified outside Steward
    drift  browser arjun        var/browser-profiles/arjun/chrome missing
    drift  profiles             orphan directory for 'guest'

Only fixable drift is repaired, and only with ``--apply``. Customer edits to
``SOUL.md`` are reported, and replaced because Steward owns that file — saying so
in the report is the difference between a tool and a surprise.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from steward.hermes.models import read_env_file, read_model_config
from steward.hermes.profiles import (
    PLUGIN_FILES,
    hermes_home,
    install_plugin,
    mcp_servers_block,
    profile_dir,
    soul_markdown,
    sync_all,
    transport_mismatch,
)


@dataclass(frozen=True)
class Drift:
    kind: str
    subject: str
    detail: str
    fixable: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "subject": self.subject,
            "detail": self.detail,
            "fixable": self.fixable,
        }


def _browser_root(config) -> Path:
    configured = (config.raw.get("browser") or {}).get("profiles_root")
    return Path(configured).expanduser() if configured else Path.cwd() / "var" / "browser-profiles"


def _profile_config(path: Path) -> dict[str, Any]:
    file = path / "config.yaml"
    if not file.exists():
        return {}
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    except (yaml.YAMLError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def plan(config, *, home: Path | None = None, env: dict[str, str] | None = None) -> list[Drift]:
    """Every difference between the config and the filesystem, in reading order."""
    home = Path(home) if home else hermes_home()
    env = dict(env if env is not None else read_env_file(Path.cwd() / ".env"))
    drifts: list[Drift] = []

    expected_block = mcp_servers_block(config)
    expected_mcp = set(expected_block)
    expected_profiles = {person.profile for person in config.people.values()}

    # -- default profile (plain `hermes chat`) -----------------------------
    default_config = _profile_config(home)
    missing_default = expected_mcp - set(default_config.get("mcp_servers") or {})
    if not (home / "config.yaml").exists():
        drifts.append(Drift("default-profile", "default", "no ~/.hermes/config.yaml", True))
    elif missing_default:
        drifts.append(
            Drift("default-profile", "default",
                  f"missing mcp server(s): {', '.join(sorted(missing_default))}", True)
        )
    else:
        stale = transport_mismatch(default_config.get("mcp_servers") or {}, expected_block)
        if stale:
            drifts.append(
                Drift("default-profile", "default",
                      f"mcp server(s) on the other transport: {', '.join(stale)}", True)
            )

    # -- one profile per person --------------------------------------------
    for person in config.people.values():
        target = profile_dir(person.profile) if home == hermes_home() else home / "profiles" / person.profile
        if not target.exists():
            drifts.append(Drift("profile", person.profile, "directory missing", True))
        else:
            data = _profile_config(target)
            missing = expected_mcp - set(data.get("mcp_servers") or {})
            if not data:
                drifts.append(Drift("profile", person.profile,
                                    "config.yaml missing or unreadable", True))
            elif missing:
                drifts.append(
                    Drift("profile", person.profile,
                          f"missing mcp server(s): {', '.join(sorted(missing))}", True)
                )
            else:
                stale = transport_mismatch(
                    data.get("mcp_servers") or {}, expected_block
                )
                if stale:
                    drifts.append(
                        Drift("profile", person.profile,
                              f"mcp server(s) on the other transport: {', '.join(stale)}",
                              True)
                    )
            soul = target / "SOUL.md"
            expected_soul = soul_markdown(person, config)
            if not soul.exists():
                drifts.append(Drift("soul", person.profile, "SOUL.md missing", True))
            elif soul.read_text(encoding="utf-8").strip() != expected_soul.strip():
                drifts.append(
                    Drift("soul", person.profile,
                          "SOUL.md differs from steward.yaml (edited outside Steward)", True)
                )
            profile_env = read_env_file(target / ".env")
            if not profile_env.get("STEWARD_TOKEN"):
                drifts.append(Drift("profile-env", person.profile,
                                    "STEWARD_TOKEN missing", True))
            elif env.get("STEWARD_TOKEN") and profile_env["STEWARD_TOKEN"] != env["STEWARD_TOKEN"]:
                drifts.append(
                    Drift("profile-env", person.profile,
                          "STEWARD_TOKEN differs from the daemon's token", True)
                )

        root = _browser_root(config)
        for app in person.browser_profiles:
            if not (root / person.id / app).exists():
                drifts.append(
                    Drift("browser", person.id,
                          f"{root / person.id / app} missing (sign-in still required)", True)
                )

    # -- plugin ------------------------------------------------------------
    plugin_dir = home / "plugins" / "steward"
    missing_files = [name for name in PLUGIN_FILES if not (plugin_dir / name).exists()]
    if missing_files:
        drifts.append(
            Drift("plugin", "steward", f"missing {', '.join(missing_files)}", True)
        )

    # -- orphans and model drift ------------------------------------------
    profiles_root = home / "profiles"
    if profiles_root.exists():
        for child in sorted(profiles_root.iterdir()):
            if child.is_dir() and child.name not in expected_profiles:
                drifts.append(
                    Drift("orphan", child.name,
                          "profile directory exists but no person uses it", False)
                )

    wanted_model = str(env.get("STEWARD_LLM_MODEL") or "").strip()
    if wanted_model:
        for person in config.people.values():
            target = profile_dir(person.profile) if home == hermes_home() else home / "profiles" / person.profile
            configured = read_model_config(target)
            actual = str(configured.get("default") or configured.get("model") or "").strip()
            if actual and actual != wanted_model:
                drifts.append(
                    Drift("model", person.profile,
                          f"profile uses {actual}, .env says {wanted_model}", True)
                )

    return drifts


def apply(config, drifts: list[Drift], *, home: Path | None = None,
          env: dict[str, str] | None = None) -> list[str]:
    """Repair the fixable drift. Returns the lines to show the operator."""
    home = Path(home) if home else hermes_home()
    env = dict(env if env is not None else read_env_file(Path.cwd() / ".env"))
    fixable = [drift for drift in drifts if drift.fixable]
    if not fixable:
        return ["nothing to apply"]

    lines: list[str] = []
    browser_paths = {
        Path(drift.detail.split(" missing")[0])
        for drift in fixable
        if drift.kind == "browser"
    }
    for path in sorted(browser_paths):
        path.mkdir(parents=True, exist_ok=True)
        lines.append(f"created {path} (sign that person in before use)")

    needs_sync = any(
        drift.kind in {"profile", "profile-env", "soul", "default-profile", "model"}
        for drift in fixable
    )
    if needs_sync:
        lines.extend(
            sync_all(
                config,
                provider=str(env.get("STEWARD_LLM_PROVIDER") or ""),
                model=str(env.get("STEWARD_LLM_MODEL") or ""),
                base_url=str(env.get("STEWARD_LLM_BASE_URL") or ""),
                env=env,
                overwrite_model=any(drift.kind == "model" for drift in fixable),
            )
        )
    if any(drift.kind == "plugin" for drift in fixable):
        lines.append(f"plugin installed ({install_plugin()})")
    return lines


def render(drifts: list[Drift], *, fixed: list[str] | None = None) -> str:
    if not drifts:
        return "No drift: the filesystem matches steward.yaml."
    lines = [f"{len(drifts)} drift item(s):", ""]
    for drift in drifts:
        flag = "fix" if drift.fixable else "manual"
        lines.append(f"  [{flag:<6}] {drift.kind:<16} {drift.subject:<12} {drift.detail}")
    lines.append("")
    if any(not drift.fixable for drift in drifts):
        lines.append("Items marked `manual` are reported, never changed automatically.")
    if fixed:
        lines += ["", "Applied:"] + [f"  {line}" for line in fixed]
    else:
        lines.append("Run `steward apply --apply` to repair the `fix` items.")
    return "\n".join(lines)
