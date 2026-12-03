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

-- One row per accepted signed signal. A replayed nonce cannot be inserted
-- twice, which is the whole anti-replay mechanism: no clock comparison needed.
CREATE TABLE IF NOT EXISTS signal_nonces (
    nonce TEXT PRIMARY KEY,
    at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS signal_nonces_at ON signal_nonces(at);

-- Per-call model accounting. Hermes reports usage; the daemon stores it so a
-- client can be shown a monthly number instead of a shrug.
CREATE TABLE IF NOT EXISTS ledger (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    at                REAL NOT NULL,
    person            TEXT,
    model             TEXT NOT NULL DEFAULT '',
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    cost_usd          REAL NOT NULL DEFAULT 0,
    latency_ms        REAL,
    source            TEXT
);
CREATE INDEX IF NOT EXISTS ledger_at ON ledger(at);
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


def audit_rows_since(conn: sqlite3.Connection, since: float,
                     until: float | None = None) -> list[dict[str, Any]]:
    """Audit rows in a window, oldest first — the order a report reads in."""
    until = time.time() if until is None else until
    rows = conn.execute(
        "SELECT at, person, action, risk, outcome, detail FROM audit "
        "WHERE at >= ? AND at <= ? ORDER BY at",
        (since, until),
    ).fetchall()
    return [dict(r) for r in rows]


# -- signal provenance -----------------------------------------------------

def claim_nonce(conn: sqlite3.Connection, nonce: str, at: float,
                ttl: float) -> bool:
    """Record a nonce exactly once. ``False`` means it is a replay."""
    conn.execute("DELETE FROM signal_nonces WHERE at < ?", (at - ttl,))
    cur = conn.execute(
        "INSERT OR IGNORE INTO signal_nonces (nonce, at) VALUES (?,?)", (nonce, at)
    )
    conn.commit()
    return cur.rowcount == 1


def prune_nonces(conn: sqlite3.Connection, older_than: float,
                 now: float | None = None) -> int:
    now = time.time() if now is None else now
    cur = conn.execute("DELETE FROM signal_nonces WHERE at < ?", (now - older_than,))
    conn.commit()
    return cur.rowcount


# -- replay ----------------------------------------------------------------

def signals_between(conn: sqlite3.Connection, start: float,
                    end: float) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT at, kind, person, score, source, meta FROM signals "
        "WHERE at >= ? AND at <= ? ORDER BY at",
        (start, end),
    ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["meta"] = json.loads(item["meta"] or "{}")
        out.append(item)
    return out


def decisions_between(conn: sqlite3.Connection, start: float,
                      end: float, limit: int = 5000) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, at, person, decision, confidence, payload FROM decisions "
        "WHERE at >= ? AND at <= ? ORDER BY at LIMIT ?",
        (start, end, int(limit)),
    ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        try:
            item["payload"] = json.loads(item["payload"] or "{}")
        except ValueError:
            item["payload"] = {}
        out.append(item)
    return out


# -- ledger ----------------------------------------------------------------

def record_ledger(conn: sqlite3.Connection, *, person: str | None, model: str,
                  prompt_tokens: int = 0, completion_tokens: int = 0,
                  cost_usd: float = 0.0, latency_ms: float | None = None,
                  source: str = "", at: float | None = None) -> None:
    conn.execute(
        "INSERT INTO ledger (at, person, model, prompt_tokens, completion_tokens, "
        "cost_usd, latency_ms, source) VALUES (?,?,?,?,?,?,?,?)",
        (float(at or time.time()), person, model, int(prompt_tokens),
         int(completion_tokens), float(cost_usd), latency_ms, source),
    )
    conn.commit()


def ledger_rows(conn: sqlite3.Connection, since: float,
                until: float | None = None) -> list[dict[str, Any]]:
    until = time.time() if until is None else until
    rows = conn.execute(
        "SELECT at, person, model, prompt_tokens, completion_tokens, cost_usd, "
        "latency_ms, source FROM ledger WHERE at >= ? AND at <= ? ORDER BY at",
        (since, until),
    ).fetchall()
    return [dict(r) for r in rows]


# -- privacy ---------------------------------------------------------------

def person_data(conn: sqlite3.Connection, person: str) -> dict[str, Any]:
    """Everything this database holds about one person.

    Embedding *vectors* are deliberately summarised, never exported: a JSON
    file with a voice print in it is a biometric leak waiting to happen.
    """
    signals = conn.execute(
        "SELECT at, kind, score, source FROM signals WHERE person = ? ORDER BY at",
        (person,),
    ).fetchall()
    decisions = conn.execute(
        "SELECT at, decision, confidence FROM decisions WHERE person = ? ORDER BY at",
        (person,),
    ).fetchall()
    enrollments = conn.execute(
        "SELECT kind, samples, updated_at, length(vector) AS bytes "
        "FROM enrollments WHERE person = ?",
        (person,),
    ).fetchall()
    usage = conn.execute(
        "SELECT app, hour, count FROM usage WHERE person = ? ORDER BY app, hour",
        (person,),
    ).fetchall()
    audit = conn.execute(
        "SELECT at, action, risk, outcome FROM audit WHERE person = ? ORDER BY at",
        (person,),
    ).fetchall()
    ledger = conn.execute(
        "SELECT at, model, prompt_tokens, completion_tokens, cost_usd "
        "FROM ledger WHERE person = ? ORDER BY at",
        (person,),
    ).fetchall()
    return {
        "signals": [dict(r) for r in signals],
        "decisions": [dict(r) for r in decisions],
        "enrollments": [dict(r) for r in enrollments],
        "usage": [dict(r) for r in usage],
        "audit": [dict(r) for r in audit],
        "ledger": [dict(r) for r in ledger],
    }


def delete_person_data(conn: sqlite3.Connection, person: str) -> dict[str, int]:
    """Erase a person's data, keeping the audit trail attributable to a pseudonym.

    Audit rows are the client's evidence that the system behaved; deleting them
    on request would destroy the very record a regulator may ask for. The person
    id is replaced by ``deleted:<hash>`` so the rows survive without naming
    anybody.
    """
    import hashlib

    pseudonym = "deleted:" + hashlib.sha256(f"steward:{person}".encode()).hexdigest()[:12]
    deleted = {
        "enrollments": conn.execute("DELETE FROM enrollments WHERE person = ?", (person,)).rowcount,
        "usage": conn.execute("DELETE FROM usage WHERE person = ?", (person,)).rowcount,
        "signals": conn.execute("DELETE FROM signals WHERE person = ?", (person,)).rowcount,
        "decisions": conn.execute("DELETE FROM decisions WHERE person = ?", (person,)).rowcount,
        "ledger": conn.execute("DELETE FROM ledger WHERE person = ?", (person,)).rowcount,
    }
    conn.execute("UPDATE audit SET person = ? WHERE person = ?", (pseudonym, person))
    conn.commit()
    deleted["audit_pseudonymised"] = conn.execute(
        "SELECT COUNT(*) AS n FROM audit WHERE person = ?", (pseudonym,)
    ).fetchone()["n"]
    return deleted
