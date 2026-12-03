"""Retention is a promise to the client; prove it is enforced, not documented."""

from __future__ import annotations

import time

from steward import db
from steward.server import create_app


def test_old_signals_and_records_are_deleted(config, conn):
    now = time.time()
    day = 86400.0
    db.record_signal(conn, {"kind": "voice", "person": "arjun", "score": 0.9, "at": now - 40 * day})
    db.record_signal(conn, {"kind": "voice", "person": "arjun", "score": 0.9, "at": now})
    db.record_decision(conn, {"person": "arjun", "decision": "confident", "confidence": 1.0},
                       at=now - 120 * day)
    db.audit(conn, person="arjun", action="home.read", risk="low", outcome="ok")
    with conn:
        conn.execute(
            "UPDATE audit SET at = ? WHERE action = 'home.read'", (now - 120 * day,)
        )

    deleted = db.enforce_retention(
        conn,
        signal_max_age=config.identity.max_age_seconds,
        audit_retention_days=90,
        now=now,
    )

    assert deleted["signals"] == 1
    assert deleted["decisions"] == 1
    assert deleted["audit"] == 1
    remaining = conn.execute("SELECT COUNT(*) AS n FROM signals").fetchone()["n"]
    assert remaining == 1


def test_identity_reads_only_the_newest_signals_it_needs(config, conn):
    """A busy site must not make every request parse the whole window.

    Measured at 8 clients before this bound existed: throughput fell from 126 to
    24 req/s over 25 minutes as the window filled. The bound has to keep the
    newest rows, not an arbitrary 500.
    """
    now = time.time()
    for index in range(30):
        db.record_signal(conn, {"kind": "voice", "person": "arjun", "score": 0.9,
                                "at": now - 30 + index})

    rows = db.recent_signals(conn, 900, now=now, limit=5)
    assert len(rows) == 5
    assert [row["at"] for row in rows] == sorted((row["at"] for row in rows), reverse=True)
    assert max(row["at"] for row in rows) == now - 1
    assert len(db.recent_signals(conn, 900, now=now)) == 30


def test_daemon_applies_retention_on_startup(config, tmp_path):
    from fastapi.testclient import TestClient

    conn = db.init_db(tmp_path / "retention.db")
    db.audit(conn, person=None, action="old.action", risk="low", outcome="ok")
    with conn:
        conn.execute("UPDATE audit SET at = ?", (time.time() - 200 * 86400,))

    app = create_app(config, db_path=str(tmp_path / "retention.db"))
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200

    rows = db.recent_audit(conn, limit=10)
    assert not any(r["action"] == "old.action" for r in rows)
    assert any(r["action"] == "daemon.start" for r in rows)
