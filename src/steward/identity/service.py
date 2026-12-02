"""The identity orchestrator.

Owns the single question the rest of the product asks: *who is here, and how
sure are we?* It keeps the fusion inputs (recent signals + behaviour priors)
and the last answer, and writes every change of mind to the database so a
decision can be explained after the fact.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass

from steward import db
from steward.config import Config
from steward.identity.behaviour import behaviour_signals
from steward.identity.fusion import fuse
from steward.models import Decision, Estimate, Signal, SignalKind


@dataclass
class Snapshot:
    person: str | None
    person_name: str | None
    decision: str
    confidence: float
    evidence: float
    profiles: dict
    apps: list[str]
    accounts: dict[str, str]
    quiet_hours: dict
    scores: dict[str, float]

    def to_dict(self) -> dict:
        return {
            "person": self.person,
            "person_name": self.person_name,
            "decision": self.decision,
            "confidence": round(self.confidence, 3),
            "evidence": round(self.evidence, 3),
            "hermes_profile": self.profiles.get("hermes"),
            "browser_profiles": self.profiles.get("browser", {}),
            "apps": self.apps,
            "accounts": self.accounts,
            "quiet_hours": self.quiet_hours,
            "scores": {k: round(v, 3) for k, v in self.scores.items()},
        }


class IdentityService:
    def __init__(self, config: Config, conn, voice=None) -> None:
        self.config = config
        self.conn = conn
        self.voice = voice
        self._estimate = Estimate(None, Decision.UNKNOWN, 0.0, 0.0, 0.0)
        self._last_person: str | None = None

    # -- inputs ------------------------------------------------------------
    def ingest(self, signal: Signal) -> Estimate:
        """Record one observation and re-run fusion."""
        if signal.person is not None and signal.person not in self.config.people:
            raise ValueError(f"signal names an unknown person: {signal.person}")
        db.record_signal(self.conn, signal.to_dict())
        return self.refit()

    def behaviour_priors(self, app: str | None = None) -> list[Signal]:
        rows = db.usage_counts(self.conn)
        return behaviour_signals(rows, self.config.candidates(), app=app)

    # -- the decision ------------------------------------------------------
    def refit(self, now: float | None = None) -> Estimate:
        now = time.time() if now is None else now
        ident = self.config.identity
        signals = [
            Signal.from_dict(row)
            for row in db.recent_signals(
                self.conn,
                ident.max_age_seconds,
                now=now,
                limit=getattr(ident, "max_signals", None),
            )
        ]
        signals.extend(self.behaviour_priors())
        estimate = fuse(
            signals,
            self.config.candidates(),
            now=now,
            weights=ident.weights,
            half_life=ident.half_life_seconds,
            max_age=ident.max_age_seconds,
            confident_margin=ident.confident_margin,
            confident_floor=ident.confident_floor,
            candidate_floor=ident.candidate_floor,
            require_strong=ident.require_strong_signal,
        )
        self._estimate = estimate
        if estimate.person != self._last_person or estimate.decision is Decision.CONFIDENT:
            db.record_decision(self.conn, estimate.to_dict(), at=now)
            self._last_person = estimate.person
        return estimate

    @property
    def estimate(self) -> Estimate:
        return self._estimate

    def current(self) -> Estimate:
        return self.refit()

    def confirm(self, person_id: str, now: float | None = None) -> Estimate:
        """A human said "it's me". The strongest signal we accept."""
        if person_id not in self.config.people:
            raise KeyError(person_id)
        return self.ingest(
            Signal(
                kind=SignalKind.EXPLICIT,
                person=person_id,
                score=0.99,
                source="explicit",
                at=now or time.time(),
            )
        )

    # -- people ------------------------------------------------------------
    def snapshot(self, person_id: str | None = None) -> Snapshot:
        estimate = self._estimate
        pid = person_id or estimate.person
        person = self.config.people.get(pid) if pid else None
        return Snapshot(
            person=pid,
            person_name=person.name if person else None,
            decision=estimate.decision.value,
            confidence=estimate.confidence if person_id in (None, pid) else 0.0,
            evidence=estimate.evidence,
            profiles={
                "hermes": person.profile if person else None,
                "browser": dict(person.browser_profiles) if person else {},
            },
            apps=list(person.apps) if person else [],
            accounts=dict(person.accounts) if person else {},
            quiet_hours=dict(person.quiet_hours) if person else {},
            scores=estimate.scores if person_id is None else {pid: 1.0},
        )

    def explain(self, limit: int = 12) -> dict:
        estimate = self._estimate
        return {
            "person": estimate.person,
            "decision": estimate.decision.value,
            "confidence": round(estimate.confidence, 3),
            "margin": estimate.margin,
            "contributions": estimate.contributions[:limit],
            "audit": db.recent_audit(self.conn, limit=limit),
        }

    # -- enrolment ---------------------------------------------------------
    def enrolled(self, kind: str = "voice") -> list[str]:
        return db.enrolled_people(self.conn, kind)

    def enroll_voice(self, person_id: str, wav_paths: Sequence[str]) -> dict:
        if person_id not in self.config.people:
            raise KeyError(person_id)
        if self.voice is None:
            from steward.identity.voice import VoiceMatcher

            self.voice = VoiceMatcher()
        centroid = self.voice.enroll([str(p) for p in wav_paths])
        db.save_embedding(self.conn, person_id, "voice", centroid, samples=len(wav_paths))
        return {"person": person_id, "kind": "voice", "samples": len(wav_paths)}

    def voice_signals(self, wav_path: str, now: float | None = None) -> list[Signal]:
        """Score one clip against everyone enrolled on this machine."""
        if self.voice is None:
            from steward.identity.voice import VoiceMatcher

            self.voice = VoiceMatcher()
        embedding = self.voice.embed_file(wav_path)
        enrolled = {
            person: vector
            for person in self.enrolled("voice")
            if (vector := db.load_embedding(self.conn, person, "voice"))
        }
        at = now or time.time()
        return [
            Signal(kind=SignalKind.VOICE, person=person, score=prob,
                   source="voice", at=at, meta={"clip": str(wav_path)})
            for person, prob in self.voice.scores(embedding, enrolled)
        ]
