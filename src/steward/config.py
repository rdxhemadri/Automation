"""Configuration loading and validation.

One YAML file is the customer-facing source of truth (``steward.yaml``).
Secrets stay in ``.env`` and are never read from here.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from steward.models import Person

DEFAULT_CONFIG_PATHS = (
    Path("steward.yaml"),
    Path("steward.yml"),
    Path.home() / ".steward" / "steward.yaml",
)

VALID_ROLES = {"owner", "member", "guest"}


class ConfigError(ValueError):
    """Raised when the customer's configuration cannot be used as written."""


@dataclass
class IdentitySettings:
    half_life_seconds: float = 90.0
    max_age_seconds: float = 900.0
    # Fusion reads the newest signals in the window, not every one of them. A
    # signal 15 minutes old contributes ~0.1 % of the weight of a fresh one with
    # a 90 s half-life, so the tail above this bound cannot change a decision —
    # but it can turn a 24/7 daemon into a database scan. A household produces a
    # few signals a minute; 500 is hours of evidence and a hard ceiling on work
    # per request.
    max_signals: int = 500
    confident_margin: float = 1.5
    confident_floor: float = 2.0
    candidate_floor: float = 1.0
    require_strong_signal: bool = True
    weights: dict[str, float] = field(default_factory=dict)


@dataclass
class PolicySettings:
    quiet_hours: dict[str, str] = field(default_factory=lambda: {"start": "23:00", "end": "06:30"})
    hard_deny: tuple[str, ...] = ()
    allow_guests: bool = False


@dataclass
class Config:
    site: dict[str, Any]
    identity: IdentitySettings
    policy: PolicySettings
    people: dict[str, Person]
    raw: dict[str, Any] = field(default_factory=dict)
    path: Path | None = None

    # -- lookups -----------------------------------------------------------
    def person(self, person_id: str) -> Person | None:
        return self.people.get(person_id)

    def candidates(self) -> list[str]:
        return list(self.people)

    def person_for_os_user(self, username: str) -> Person | None:
        needle = (username or "").strip().lower()
        if not needle:
            return None
        # Accept DOMAIN\user and user@host forms.
        short = needle.split("\\")[-1].split("@")[0]
        for person in self.people.values():
            for candidate in person.os_users:
                c = candidate.strip().lower()
                if c == needle or c == short or c.split("\\")[-1] == short:
                    return person
        return None

    def person_for_device(self, token: str) -> Person | None:
        needle = (token or "").strip().lower()
        for person in self.people.values():
            if needle in {d.strip().lower() for d in person.devices}:
                return person
        return None

    def person_for_browser_profile(self, app: str, profile: str) -> Person | None:
        for person in self.people.values():
            if person.browser_profiles.get(app, "").strip().lower() == profile.strip().lower():
                return person
        return None


def _as_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,)
    if isinstance(value, (list, tuple)):
        return tuple(str(v) for v in value)
    raise ConfigError(f"expected a string or list, got {type(value).__name__}")


def _parse_person(item: dict[str, Any], index: int) -> Person:
    if not isinstance(item, dict):
        raise ConfigError(f"people[{index}] must be a mapping")
    person_id = str(item.get("id", "")).strip().lower()
    if not person_id:
        raise ConfigError(f"people[{index}] is missing an id")
    role = str(item.get("role", "member")).strip().lower()
    if role not in VALID_ROLES:
        raise ConfigError(f"person '{person_id}' has unknown role '{role}'")
    permissions = item.get("permissions") or {}
    if not isinstance(permissions, dict):
        raise ConfigError(f"person '{person_id}' permissions must be a mapping")
    return Person(
        id=person_id,
        name=str(item.get("name") or person_id),
        role=role,
        aliases=_as_tuple(item.get("aliases")),
        hermes_profile=str(item.get("hermes_profile") or person_id),
        os_users=_as_tuple(item.get("os_users")),
        browser_profiles={str(k): str(v) for k, v in (item.get("browser_profiles") or {}).items()},
        accounts={str(k): str(v) for k, v in (item.get("accounts") or {}).items()},
        devices=_as_tuple(item.get("devices")),
        apps=_as_tuple(item.get("apps")),
        quiet_hours={str(k): str(v) for k, v in (item.get("quiet_hours") or {}).items()},
        permissions={
            "deny": [str(a) for a in permissions.get("deny", [])],
            "extra_allow": [str(a) for a in permissions.get("extra_allow", [])],
        },
    )


def parse_config(raw: dict[str, Any], path: Path | None = None) -> Config:
    if not isinstance(raw, dict):
        raise ConfigError("configuration root must be a mapping")

    people_raw = raw.get("people") or []
    if not isinstance(people_raw, list) or not people_raw:
        raise ConfigError("configuration needs a non-empty 'people' list")

    people: dict[str, Person] = {}
    for index, item in enumerate(people_raw):
        person = _parse_person(item, index)
        if person.id in people:
            raise ConfigError(f"duplicate person id '{person.id}'")
        people[person.id] = person

    owners = [p for p in people.values() if p.is_owner]
    if not owners:
        raise ConfigError("at least one person must have role: owner")

    ident_raw = raw.get("identity") or {}
    identity = IdentitySettings(
        half_life_seconds=float(ident_raw.get("half_life_seconds", 90)),
        max_age_seconds=float(ident_raw.get("max_age_seconds", 900)),
        max_signals=int(ident_raw.get("max_signals", 500)),
        confident_margin=float(ident_raw.get("confident_margin", 1.5)),
        confident_floor=float(ident_raw.get("confident_floor", 2.0)),
        candidate_floor=float(ident_raw.get("candidate_floor", 1.0)),
        require_strong_signal=bool(ident_raw.get("require_strong_signal", True)),
        weights={str(k): float(v) for k, v in (ident_raw.get("weights") or {}).items()},
    )
    if identity.half_life_seconds <= 0:
        raise ConfigError("identity.half_life_seconds must be positive")

    policy_raw = raw.get("policy") or {}
    policy = PolicySettings(
        quiet_hours={str(k): str(v) for k, v in (policy_raw.get("quiet_hours") or {}).items()},
        hard_deny=_as_tuple(policy_raw.get("hard_deny")),
        allow_guests=bool(policy_raw.get("allow_guests", False)),
    )

    site = dict(raw.get("site") or {})
    site.setdefault("name", "Steward Site")
    site.setdefault("kind", "home")

    return Config(
        site=site,
        identity=identity,
        policy=policy,
        people=people,
        raw=raw,
        path=path,
    )


def read_yaml(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise ConfigError(
            "PyYAML is required to read steward.yaml. Install it with "
            "`pip install pyyaml` or `pip install -e .`."
        ) from exc
    data = yaml.safe_load(text) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a YAML mapping")
    return data


def find_config(explicit: str | os.PathLike[str] | None = None) -> Path:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.exists():
            raise ConfigError(f"configuration file not found: {path}")
        return path
    env_path = os.environ.get("STEWARD_CONFIG")
    if env_path:
        path = Path(env_path).expanduser()
        if not path.exists():
            raise ConfigError(f"STEWARD_CONFIG points at a missing file: {path}")
        return path
    for candidate in DEFAULT_CONFIG_PATHS:
        if candidate.expanduser().exists():
            return candidate.expanduser()
    raise ConfigError(
        "no steward.yaml found. Run `steward init` or copy steward.example.yaml "
        "to steward.yaml."
    )


def load_config(path: str | os.PathLike[str] | None = None) -> Config:
    resolved = find_config(path)
    return parse_config(read_yaml(resolved), resolved)
