"""Fusion must be decisive with strong evidence and humble without it."""

from __future__ import annotations

import time

import pytest

from steward.identity.fusion import fuse
from steward.models import Decision, Signal, SignalKind

PEOPLE = ["arjun", "priya", "guest"]
NOW = time.time()


def sig(kind, person, score, age=0.0):
    return Signal(kind=kind, person=person, score=score, source="test", at=NOW - age)


def test_voice_plus_device_is_confident():
    estimate = fuse(
        [sig(SignalKind.VOICE, "arjun", 0.93), sig(SignalKind.DEVICE, "arjun", 0.9)],
        PEOPLE, now=NOW,
    )
    assert estimate.decision is Decision.CONFIDENT
    assert estimate.person == "arjun"
    assert estimate.confidence > 0.9


def test_behaviour_alone_never_confident():
    estimate = fuse([sig(SignalKind.APP_USAGE, "arjun", 0.95)], PEOPLE, now=NOW)
    assert estimate.decision is not Decision.CONFIDENT
    assert estimate.evidence < 0.85


def test_weak_cap_keeps_behaviour_a_tiebreaker():
    signals = [
        sig(SignalKind.APP_USAGE, "arjun", 0.99),
        sig(SignalKind.CALENDAR, "arjun", 0.99),
        sig(SignalKind.DEVICE, "arjun", 0.01),
    ]
    estimate = fuse(signals, PEOPLE, now=NOW)
    assert estimate.decision is not Decision.CONFIDENT


def test_two_plausible_people_do_not_produce_a_winner():
    estimate = fuse(
        [sig(SignalKind.VOICE, "arjun", 0.80), sig(SignalKind.VOICE, "priya", 0.78)],
        PEOPLE, now=NOW,
    )
    assert estimate.decision in (Decision.UNKNOWN, Decision.AMBIGUOUS)
    assert estimate.margin < 1.0


def test_stale_evidence_is_ignored():
    estimate = fuse([sig(SignalKind.VOICE, "arjun", 0.99, age=400)], PEOPLE, now=NOW)
    assert estimate.decision is Decision.UNKNOWN
    assert estimate.person is None


def test_foreign_person_is_ignored():
    estimate = fuse([sig(SignalKind.VOICE, "neighbour", 0.99)], PEOPLE, now=NOW)
    assert estimate.decision is Decision.UNKNOWN


def test_expired_beyond_max_age_is_dropped():
    estimate = fuse([sig(SignalKind.VOICE, "arjun", 0.99, age=5000)], PEOPLE, now=NOW,
                    max_age=900)
    assert estimate.person is None


def test_decay_reduces_older_evidence():
    fresh = fuse([sig(SignalKind.VOICE, "arjun", 0.9, age=0)], PEOPLE, now=NOW)
    old = fuse([sig(SignalKind.VOICE, "arjun", 0.9, age=180)], PEOPLE, now=NOW)
    assert fresh.evidence > old.evidence


def test_explicit_confirmation_dominates():
    estimate = fuse([sig(SignalKind.EXPLICIT, "priya", 0.99)], PEOPLE, now=NOW)
    assert estimate.person == "priya"
    assert estimate.decision is Decision.CONFIDENT


def test_no_signals_is_unknown():
    estimate = fuse([], PEOPLE, now=NOW)
    assert estimate.decision is Decision.UNKNOWN
    assert estimate.person is None


def test_no_candidates_is_unknown():
    estimate = fuse([sig(SignalKind.VOICE, "arjun", 0.9)], [], now=NOW)
    assert estimate.decision is Decision.UNKNOWN


def test_invalid_score_rejected():
    with pytest.raises(ValueError):
        Signal(kind=SignalKind.VOICE, person="arjun", score=1.4)


def test_contributions_explain_the_decision():
    estimate = fuse(
        [sig(SignalKind.VOICE, "arjun", 0.93), sig(SignalKind.DEVICE, "arjun", 0.9)],
        PEOPLE, now=NOW,
    )
    kinds = {c["kind"] for c in estimate.contributions}
    assert {"voice", "device"} <= kinds
    assert all("delta" in c for c in estimate.contributions)


def test_require_strong_can_be_disabled():
    estimate = fuse([sig(SignalKind.APP_USAGE, "arjun", 0.95)], PEOPLE, now=NOW,
                    require_strong=False)
    assert estimate.decision is Decision.CONFIDENT
