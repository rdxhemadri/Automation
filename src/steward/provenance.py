"""Proof that a signal came from the sensor it claims to come from.

The daemon's identity claim is structural: the model cannot vote on who is
present. That is only true if the *signal stream* is trustworthy. Without
provenance, any process holding the daemon token — a stray script, a buggy
sensor driver, an MCP server bug — can POST ``{"kind": "explicit", "score":
0.99}`` and mint a confident verdict for the wrong person.

Three rules, each cheap:

* **Allowlist.** With ``identity.sources`` configured, a signal whose
  ``source`` is not listed is refused. Naming a sensor is the enrolment step.
* **Signature.** With ``identity.require_signature`` on, the sensor HMACs
  ``kind|person|score|at|source|nonce`` with its key. The daemon verifies in
  constant time and never compares the secret itself.
* **Freshness and replay.** Each kind has a maximum accepted age, and every
  accepted nonce is stored once; a second use is a replay and is refused.

A refused signal is audited with ``outcome="denied"``, so a client can see a
misbehaving sensor in the same table as a refused door unlock.

``steward signal-key <name>`` generates a key and prints the configuration
line; ``steward signal`` signs and sends one, which is how a sensor driver is
tested before it is deployed.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import time
from dataclasses import dataclass
from typing import Any

from steward.config import IdentitySettings
from steward.models import SignalKind

#: Tolerance for clock skew between a sensor and the daemon. A signal dated
#: further into the future than this is a bug or an attack, not evidence.
FUTURE_TOLERANCE_S = 120.0


class ProvenanceError(ValueError):
    """A signal was refused before it could influence a decision."""


@dataclass(frozen=True)
class VerifiedSignal:
    payload: dict[str, Any]
    source: str


def canonical(kind: str, person: str | None, score: float, at: float,
              source: str, nonce: str) -> bytes:
    """The exact bytes both sides sign.

    A stable, unambiguous encoding: JSON with sorted keys, no whitespace, and
    the score rounded to six decimals so a float that survives a JSON round
    trip cannot fail verification on a last-bit difference.
    """
    return json.dumps(
        {
            "kind": str(kind),
            "person": person or "",
            "score": round(float(score), 6),
            "at": round(float(at), 6),
            "source": str(source),
            "nonce": str(nonce),
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def sign(secret: str, *, kind: str, person: str | None, score: float, at: float,
         source: str, nonce: str) -> str:
    return hmac.new(
        secret.encode("utf-8"),
        canonical(kind, person, score, at, source, nonce),
        hashlib.sha256,
    ).hexdigest()


def verify(secret: str, signature: str, *, kind: str, person: str | None,
           score: float, at: float, source: str, nonce: str) -> bool:
    if not signature or not secret:
        return False
    expected = sign(secret, kind=kind, person=person, score=score, at=at,
                    source=source, nonce=nonce)
    return hmac.compare_digest(expected, signature.strip().lower())


def check(
    settings: IdentitySettings,
    *,
    kind: SignalKind,
    person: str | None,
    score: float,
    at: float,
    source: str,
    nonce: str = "",
    signature: str = "",
    now: float | None = None,
) -> None:
    """Raise :class:`ProvenanceError` if this signal must not be believed.

    Order matters: the source allowlist is checked before any cryptography, so
    an unknown sensor gets a clear error and cannot use the daemon as a signing
    oracle. Signature failures never disclose whether the source is known.
    """
    now = time.time() if now is None else now
    source = (source or "").strip()

    if settings.sources and source not in settings.sources:
        raise ProvenanceError(
            f"unknown signal source {source!r}; configured: {sorted(settings.sources)}"
        )

    if settings.require_signature:
        if not signature:
            raise ProvenanceError(f"signal from {source!r} is unsigned")
        if source not in settings.sources:
            raise ProvenanceError(f"signal from {source!r} has no configured key")
        if not verify(
            settings.sources[source], signature, kind=kind.value, person=person,
            score=score, at=at, source=source, nonce=nonce,
        ):
            raise ProvenanceError(f"bad signature from {source!r}")
        if not nonce:
            raise ProvenanceError(f"signed signal from {source!r} has no nonce")

    limit = settings.max_age_by_kind.get(kind.value, settings.max_age_seconds)
    age = now - float(at)
    if age > limit:
        raise ProvenanceError(
            f"{kind.value} signal from {source or 'unknown'} is {age:.0f}s old "
            f"(limit {limit:.0f}s)"
        )
    if age < -FUTURE_TOLERANCE_S:
        raise ProvenanceError(
            f"{kind.value} signal from {source or 'unknown'} is dated "
            f"{-age:.0f}s in the future"
        )
    if math.isnan(score) or math.isinf(score):
        raise ProvenanceError("signal score is not a finite number")


def signed_payload(
    secret: str,
    *,
    kind: str,
    person: str | None,
    score: float,
    source: str,
    at: float | None = None,
    nonce: str | None = None,
) -> dict[str, Any]:
    """Build the JSON body a sensor should POST. Used by ``steward signal``."""
    import secrets

    at = time.time() if at is None else float(at)
    nonce = nonce or secrets.token_hex(16)
    payload = {
        "kind": kind,
        "person": person,
        "score": float(score),
        "source": source,
        "at": at,
        "nonce": nonce,
        "signature": sign(secret, kind=kind, person=person, score=score, at=at,
                          source=source, nonce=nonce),
    }
    return payload


def new_key() -> str:
    import secrets

    return secrets.token_urlsafe(32)
