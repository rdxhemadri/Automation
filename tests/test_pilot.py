"""The pilot report has to be arithmetic, not narrative."""

from __future__ import annotations

import time

from steward import db, pilot


def seed(conn, now):
    # Two confident calls for arjun, one corrected 30 s later.
    db.record_signal(conn, {"kind": "voice", "person": "arjun", "score": 0.95,
                            "source": "mic", "at": now - 20})
    db.record_signal(conn, {"kind": "explicit", "person": "priya", "score": 0.99,
                            "source": "ui", "at": now - 10})
    db.record_decision(conn, {"person": "arjun", "decision": "confident",
                              "confidence": 0.8}, at=now - 40)
    db.record_decision(conn, {"person": "arjun", "decision": "confident",
                              "confidence": 0.9}, at=now - 25)
    db.record_decision(conn, {"person": None, "decision": "unknown",
                              "confidence": 0.0}, at=now - 5)
    db.audit(conn, person="arjun", action="home.read", risk="low", outcome="ok")
    db.audit(conn, person="arjun", action="home.lock.unlock", risk="critical",
             outcome="denied", detail={"reason": "hard-denied"})
    db.audit(conn, person="arjun", action="desktop.switch_account", risk="medium",
             outcome="needs_identity", detail={"reason": "not confident"})
    db.record_ledger(conn, person="arjun", model="gpt-4o-mini", prompt_tokens=100_000,
                     completion_tokens=10_000, cost_usd=0.021, latency_ms=420,
                     at=now - 30)


def test_false_accepts_are_counted_from_corrections(config, conn):
    now = time.time()
    seed(conn, now)
    data = pilot.collect(config, conn, days=1, now=now)
    assert data["identity"]["confident_decisions"] == 2
    assert data["identity"]["false_accepts"]["count"] == 1
    assert data["identity"]["false_accepts"]["of"] == 2
    assert data["identity"]["false_accept_examples"][0]["corrected_to"] == "priya"


def test_actions_and_profile_errors_come_from_the_audit_table(config, conn):
    now = time.time()
    seed(conn, now)
    # audit rows are stamped with the real clock, a moment after `now`
    data = pilot.collect(config, conn, days=1, now=time.time() + 1)
    assert data["actions"]["attempted"] == 3
    assert data["actions"]["refused"] == 2
    assert data["actions"]["profile_switch_errors"]["count"] == 1
    assert data["actions"]["top_refusals"][0]["action"] == "home.lock.unlock"


def test_cost_per_day_and_projection(config, conn):
    now = time.time()
    seed(conn, now)
    data = pilot.collect(config, conn, days=1, now=now)
    assert data["cost"]["calls"] == 1
    assert data["cost"]["per_day_usd"] == 0.021


def test_a_small_sample_is_flagged_instead_of_quoted(config, conn):
    now = time.time()
    seed(conn, now)
    data = pilot.collect(config, conn, days=1, now=now)
    assert data["samples"]["enough_for_a_quote"] is False
    text = pilot.render(data)
    assert "Not enough data for a quote" in text
    assert "False accepts" in text


def test_an_empty_window_renders_without_crashing(config, conn):
    data = pilot.collect(config, conn, days=7)
    text = pilot.render(data)
    assert "no confident decisions yet" in text
    assert data["identity"]["false_accepts"]["rate"] is None
