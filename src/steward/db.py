"""SQLite persistence — stdlib only.

Three things are stored: raw signals (short-lived, for explaining a decision),
decisions (audit trail), and enrolled biometric vectors (never leaves the
machine). Behaviour priors live in ``usage``.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS signals (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    at        REAL NOT NULL,
    kind      TEXT NOT NULL,
    person    TEXT,
    score     REAL NOT NULL,
    source    TEXT,
    meta      TEXT
);
CREATE INDEX IF NOT EXISTS signals_at ON signals(at);

CREATE TABLE IF NOT EXISTS decisions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    at         REAL NOT NULL,
    person     TEXT,
    decision   TEXT NOT NULL,
    confidence REAL NOT NULL,
    payload    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS decisions_at ON decisions(at);

CREATE TABLE IF NOT EXISTS enrollments (
    person     TEXT NOT NULL,
    kind       TEXT NOT NULL,
    vector     BLOB NOT NULL,
    samples    INTEGER NOT NULL DEFAULT 1,
    updated_at REAL NOT NULL,
    PRIMARY KEY (person, kind)
);

CREATE TABLE IF NOT EXISTS usage (
    person TEXT NOT NULL,
    app    TEXT NOT NULL,
    hour   INTEGER NOT NULL,
    count  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (person, app, hour)
);

CREATE TABLE IF NOT EXISTS audit (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    at      REAL NOT NULL,
    person  TEXT,
    action  TEXT NOT NULL,
    risk    TEXT NOT NULL,
    outcome TEXT NOT NULL,
    detail  TEXT
);
CREATE INDEX IF NOT EXISTS audit_at ON audit(at);
"""


class Rows:
    """The result of one statement, already fetched.

    Fetching immediately is what makes a shared connection safe: no cursor is
    left holding the connection after the lock is released.
    """

    def __init__(self, rows: list[sqlite3.Row], rowcount: int) -> None:
        self._rows = rows
        self.rowcount = rowcount

    def fetchall(self) -> list[sqlite3.Row]:
        return list(self._rows)

    def fetchone(self) -> sqlite3.Row | None:
        return self._rows[0] if self._rows else None

    def __iter__(self):
        return iter(self._rows)

    def __len__(self) -> int:
        return len(self._rows)


class Connection:
    """A sqlite3 connection that can be shared between threads.

    The daemon serves requests from FastAPI's threadpool while background
    threads ingest signals, so several threads touch one connection. sqlite3
    objects are not thread-safe, and ``check_same_thread=False`` only silences
    Python's check: concurrent statements raise ``InterfaceError: bad parameter
    or other API misuse`` (measured: 2.7% of requests at 16 concurrent clients
    before this lock existed). Every statement therefore takes a lock, and rows
    are fetched while it is held.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._lock = threading.RLock()

    def execute(self, sql: str, params: tuple | list = ()) -> Rows:
        with self._lock:
            cursor = self._conn.execute(sql, params)
            return Rows(cursor.fetchall(), cursor.rowcount)

    def executescript(self, script: str) -> None:
        with self._lock:
            self._conn.executescript(script)

    def commit(self) -> None:
        with self._lock:
            self._conn.commit()

    def rollback(self) -> None:
        with self._lock:
            self._conn.rollback()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self):
        # Untyped on purpose: `Self` is 3.11+, and this package supports 3.10.
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        # Same contract as sqlite3.Connection: commit on success, roll back on
        # an exception, never swallow it.
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        return False


def connect(db_path: str | Path) -> Connection:
    path = Path(db_path).expanduser()
    if path.parent and str(path.parent) not in ("", "."):
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    # Wait for a writer instead of raising "database is locked" when another
    # process (the CLI, a smoke test) holds the database for a moment.
    conn.execute("PRAGMA busy_timeout=5000")
    return Connection(conn)


def init_db(db_path: str | Path) -> Connection:
    conn = connect(db_path)
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


# -- signals ---------------------------------------------------------------

def record_signal(conn: sqlite3.Connection, sig: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO signals (at, kind, person, score, source, meta) VALUES (?,?,?,?,?,?)",
        (
            float(sig.get("at") or time.time()),
            str(sig["kind"]),
            sig.get("person"),
            float(sig["score"]),
            str(sig.get("source") or ""),
            json.dumps(sig.get("meta") or {}),
        ),
    )
    conn.commit()


def recent_signals(
    conn: sqlite3.Connection,
    max_age: float,
    now: float | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Newest signals inside the window, optionally only the newest ``limit``.

    ``limit`` bounds the work a single identity read can do. Without it, a busy
    site makes every request scan the whole 15-minute window: measured at 8
    clients, throughput fell from 126 req/s to 24 req/s over 25 minutes and p95
    went from 136 ms to 804 ms, purely from reading and parsing the window.
    """
    now = time.time() if now is None else now
    sql = "SELECT at, kind, person, score, source, meta FROM signals WHERE at >= ? ORDER BY at DESC"
    params: tuple = (now - max_age,)
    if limit is not None:
        sql += " LIMIT ?"
        params += (int(limit),)
    rows = conn.execute(sql, params).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["meta"] = json.loads(item["meta"] or "{}")
        out.append(item)
    return out


def prune(conn: sqlite3.Connection, older_than: float) -> int:
    cutoff = time.time() - older_than
    cur = conn.execute("DELETE FROM signals WHERE at < ?", (cutoff,))
    conn.execute("DELETE FROM decisions WHERE at < ?", (cutoff,))
    conn.commit()
    return cur.rowcount


def enforce_retention(
    conn: sqlite3.Connection,
    *,
    signal_max_age: float,
    audit_retention_days: float,
    now: float | None = None,
) -> dict[str, int]:
    """Apply the retention the customer was promised.

    Signals are transient evidence and only need to outlive ``max_age``; the
    audit trail is the deliverable that survives (a client, and in some
    jurisdictions a regulator, expects to read it back). Documents promise 90
    days, so something has to actually delete older rows.
    """
    now = time.time() if now is None else now
    # Keep twice the fusion window so `steward who --explain` can still explain
    # a decision made just before the cutoff.
    signal_cutoff = now - max(float(signal_max_age) * 2, 60.0)
    audit_cutoff = now - max(float(audit_retention_days), 1.0) * 86400.0
    deleted = {
        "signals": conn.execute("DELETE FROM signals WHERE at < ?", (signal_cutoff,)).rowcount,
        "decisions": conn.execute("DELETE FROM decisions WHERE at < ?", (audit_cutoff,)).rowcount,
        "audit": conn.execute("DELETE FROM audit WHERE at < ?", (audit_cutoff,)).rowcount,
    }
    conn.commit()
    return deleted


# -- decisions -------------------------------------------------------------

def record_decision(conn: sqlite3.Connection, estimate: dict[str, Any], at: float | None = None) -> None:
    conn.execute(
        "INSERT INTO decisions (at, person, decision, confidence, payload) VALUES (?,?,?,?,?)",
        (
            float(at or time.time()),
            estimate.get("person"),
            str(estimate["decision"]),
            float(estimate.get("confidence") or 0.0),
            json.dumps(estimate),
        ),
    )
    conn.commit()


# -- enrollments -----------------------------------------------------------

def save_embedding(conn: sqlite3.Connection, person: str, kind: str,
                   vector: Iterable[float], samples: int = 1) -> None:
    import array

    blob = array.array("f", [float(v) for v in vector]).tobytes()
    now = time.time()
    conn.execute(
        """INSERT INTO enrollments (person, kind, vector, samples, updated_at)
           VALUES (?,?,?,?,?)
           ON CONFLICT(person, kind) DO UPDATE SET
             vector=excluded.vector, samples=excluded.samples, updated_at=excluded.updated_at""",
        (person, kind, blob, samples, now),
    )
    conn.commit()


def load_embedding(conn: sqlite3.Connection, person: str, kind: str) -> list[float] | None:
    import array

    row = conn.execute(
        "SELECT vector FROM enrollments WHERE person=? AND kind=?", (person, kind)
    ).fetchone()
    if not row:
        return None
    arr = array.array("f")
    arr.frombytes(row["vector"])
    return list(arr)


def enrolled_people(conn: sqlite3.Connection, kind: str) -> list[str]:
    rows = conn.execute("SELECT person FROM enrollments WHERE kind=?", (kind,)).fetchall()
    return [r["person"] for r in rows]


def delete_embedding(conn: sqlite3.Connection, person: str, kind: str | None = None) -> int:
    """Forget a person's biometric data — a customer request, not a model tool."""
    if kind:
        cur = conn.execute("DELETE FROM enrollments WHERE person=? AND kind=?", (person, kind))
    else:
        cur = conn.execute("DELETE FROM enrollments WHERE person=?", (person,))
    conn.commit()
    return cur.rowcount


# -- usage priors ----------------------------------------------------------

def bump_usage(conn: sqlite3.Connection, person: str, app: str, hour: int | None = None) -> None:
    hour = int(time.localtime().tm_hour if hour is None else hour)
    conn.execute(
        """INSERT INTO usage (person, app, hour, count) VALUES (?,?,?,1)
           ON CONFLICT(person, app, hour) DO UPDATE SET count=count+1""",
        (person, app, hour),
    )
    conn.commit()


def usage_counts(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT person, app, hour, count FROM usage").fetchall()
    return [dict(r) for r in rows]


# -- audit -----------------------------------------------------------------

def audit(conn: sqlite3.Connection, *, person: str | None, action: str, risk: str,
          outcome: str, detail: dict[str, Any] | str | None = None) -> None:
    if isinstance(detail, dict):
        detail = json.dumps(detail)
    conn.execute(
        "INSERT INTO audit (at, person, action, risk, outcome, detail) VALUES (?,?,?,?,?,?)",
        (time.time(), person, action, risk, outcome, detail),
    )
    conn.commit()


def recent_audit(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT at, person, action, risk, outcome, detail FROM audit ORDER BY at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]
