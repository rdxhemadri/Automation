"""Replay must reproduce today's decisions, then show what a change would do."""

from __future__ import annotations

import time

from steward import replay as replay_module
from steward.models import Signal, SignalKind


def seed(conn, now, service):
    service.ingest(Signal(kind=SignalKind.VOICE, person="arjun", score=0.95,
                          source="mic", at=now - 4))
    service.ingest(Signal(kind=SignalKind.DEVICE, person="arjun", score=0.9,
                          source="phone", at=now - 3))
    # A competing weak signal, so a threshold change has something to flip.
    service.ingest(Signal(kind=SignalKind.CALENDAR, person="priya", score=0.6,
                          source="calendar", at=now - 2))
    service.refit(now=now)


def test_same_settings_reproduce_the_same_decisions(config, conn, service):
    now = time.time()
    seed(conn, now, service)
    report = replay_module.replay(config, conn, since=now - 60, until=now)
    assert report["compared"] >= 1
    assert report["flips"] == 0


def test_a_high_floor_flips_confident_decisions(config, conn, service):
    now = time.time()
    seed(conn, now, service)
    report = replay_module.replay(
        config, conn, since=now - 60, until=now,
        overrides={"confident_floor": 99.0},
    )
    assert report["flips"] >= 1
    assert any(
        flip["before"]["decision"] == "confident" for flip in report["examples"]
    )
    assert "confident_floor" in report["settings"]


def test_replay_never_mutates_the_live_config(config, conn, service):
    now = time.time()
    seed(conn, now, service)
    before = config.identity.confident_floor
    replay_module.replay(config, conn, since=now - 60, until=now,
                         overrides={"confident_floor": 9.0})
    assert config.identity.confident_floor == before


def test_overrides_are_validated(config):
    assert replay_module.parse_overrides(["confident_floor=2.4"]) == {"confident_floor": 2.4}
    try:
        replay_module.parse_overrides(["weights=1"])
    except ValueError as exc:
        assert "not replayable" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("an unknown override must be refused")


def test_window_times_accept_iso_and_epoch():
    assert replay_module.parse_time("2026-12-01T08:00", 0) > 0
    assert replay_module.parse_time("1700000000", 0) == 1700000000
