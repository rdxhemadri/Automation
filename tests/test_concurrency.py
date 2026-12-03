"""Concurrency: the daemon serves requests from many threads at once.

Found by the load test (`scripts/stress.py`, see docs/LAB.md): the daemon shared
one sqlite3 connection between FastAPI's threadpool and its background threads.
`check_same_thread=False` silences Python's check but not the C library's, so
2.7% of requests at 16 concurrent clients returned HTTP 500 with
`InterfaceError: bad parameter or other API misuse`, and throughput collapsed to
22 req/s. After serialising statements, the same load gives 0 errors and
257 req/s.
"""

from __future__ import annotations

import threading

from steward import db


def _hammer(conn, worker: int, errors: list[BaseException]) -> None:
    try:
        for index in range(25):
            db.record_signal(conn, {
                "kind": "voice", "person": "arjun", "score": 0.9,
                "source": f"worker-{worker}", "meta": {"i": index},
            })
            db.recent_signals(conn, max_age=60)
            db.audit(conn, person="arjun", action="home.read", risk="low",
                     outcome="ok", detail={"worker": worker})
            db.recent_audit(conn, limit=5)
    except BaseException as exc:  # noqa: BLE001 - any failure is the point
        errors.append(exc)


def test_one_connection_is_safe_across_threads(tmp_path):
    conn = db.init_db(tmp_path / "concurrent.db")
    errors: list[BaseException] = []
    threads = [threading.Thread(target=_hammer, args=(conn, worker, errors))
               for worker in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert errors == [], f"{len(errors)} thread(s) failed: {errors[:2]}"
    assert len(db.recent_signals(conn, max_age=3600)) == 8 * 25


def test_rows_behave_like_a_cursor(tmp_path):
    conn = db.init_db(tmp_path / "rows.db")
    db.record_signal(conn, {"kind": "voice", "person": "arjun", "score": 0.9})
    rows = conn.execute("SELECT person FROM signals").fetchall()
    assert [row["person"] for row in rows] == ["arjun"]
    assert conn.execute("SELECT COUNT(*) AS n FROM signals").fetchone()["n"] == 1
    deleted = conn.execute("DELETE FROM signals WHERE person = ?", ("nobody",))
    assert deleted.rowcount == 0
