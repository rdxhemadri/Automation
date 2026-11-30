"""Core data types shared by the daemon, the MCP servers and the tests."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class SignalKind(str, Enum):
    """Every kind of evidence Steward understands.

    ``explicit`` is the only kind a person states directly ("this is me").
    Everything else is inferred and therefore only ever *evidence*.
    """

    EXPLICIT = "explicit"
    VOICE = "voice"
    FACE = "face"
    OS_SESSION = "os_session"
    DEVICE = "device"
    APP_USAGE = "app_usage"
    CALENDAR = "calendar"


#: Kinds that can, on their own, justify switching an account or profile.
STRONG_KINDS = frozenset({SignalKind.EXPLICIT, SignalKind.VOICE, SignalKind.FACE})


class Decision(str, Enum):
    UNKNOWN = "unknown"
    CANDIDATE = "candidate"
    CONFIDENT = "confident"
    AMBIGUOUS = "ambiguous"


class Risk(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True)
class Signal:
    """One observation about who is present or acting.

    ``score`` is the matcher's calibrated probability that the observation
    belongs to ``person`` (0..1). It is not a decision — the fusion step turns
    a bundle of signals into one, and a single signal can never do it alone.
    """

    kind: SignalKind
    person: str | None
    score: float
    source: str = ""
    at: float = field(default_factory=time.time)
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not 0.0 <= float(self.score) <= 1.0:
            raise ValueError(f"score must be within 0..1, got {self.score!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind.value,
            "person": self.person,
            "score": round(float(self.score), 4),
            "source": self.source,
            "at": self.at,
            "meta": self.meta,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Signal:
        return cls(
            kind=SignalKind(data["kind"]),
            person=data.get("person"),
            score=float(data["score"]),
            source=str(data.get("source", "")),
            at=float(data.get("at") or time.time()),
            meta=dict(data.get("meta") or {}),
        )


@dataclass
class Estimate:
    """The fused answer to "who is this?"."""

    person: str | None
    decision: Decision
    confidence: float
    evidence: float
    margin: float
    scores: dict[str, float] = field(default_factory=dict)
    contributions: list[dict[str, Any]] = field(default_factory=list)
    strong: bool = False

    @property
    def confident(self) -> bool:
        return self.decision is Decision.CONFIDENT

    def to_dict(self) -> dict[str, Any]:
        return {
            "person": self.person,
            "decision": self.decision.value,
            "confidence": round(self.confidence, 4),
            "evidence": round(self.evidence, 4),
            "margin": round(self.margin, 4),
            "scores": {k: round(v, 4) for k, v in self.scores.items()},
            "contributions": self.contributions,
            "strong": self.strong,
        }


@dataclass(frozen=True)
class Person:
    """A human Steward knows about."""

    id: str
    name: str
    role: str = "member"
    aliases: tuple[str, ...] = ()
    hermes_profile: str = ""
    os_users: tuple[str, ...] = ()
    browser_profiles: dict[str, str] = field(default_factory=dict)
    accounts: dict[str, str] = field(default_factory=dict)
    devices: tuple[str, ...] = ()
    apps: tuple[str, ...] = ()
    quiet_hours: dict[str, str] = field(default_factory=dict)
    permissions: dict[str, list[str]] = field(default_factory=dict)

    @property
    def profile(self) -> str:
        return self.hermes_profile or self.id

    @property
    def is_owner(self) -> bool:
        return self.role == "owner"

    @property
    def denied_actions(self) -> tuple[str, ...]:
        return tuple(self.permissions.get("deny", ()))

    def to_prompt(self) -> str:
        """Compact description handed to the LLM. No secrets, no embeddings."""
        bits = [f"id={self.id}", f"name={self.name}", f"role={self.role}"]
        if self.accounts:
            bits.append("accounts=" + ", ".join(f"{k}:{v}" for k, v in self.accounts.items()))
        if self.apps:
            bits.append("usual_apps=" + ", ".join(self.apps))
        return "; ".join(bits)
