"""Soak a running Steward daemon for hours and watch what a load test cannot see.

A four-minute load test answers "how fast". This answers "does it stay that way":
memory that climbs, file descriptors that never close, a WAL that stops being
checkpointed, an audit table that grows without bound, latency that drifts up as
the process ages. Those only show up after the fifth or the five-hundredth
minute, which is why the workflow that runs this is scheduled and not part of PR
CI.

The daemon is one process with a SQLite database, so the readings are concrete:
resident memory, open descriptors, database+WAL bytes, and the audit row count,
sampled every round next to a fresh latency percentile.

::

    python scripts/soak.py --token "$STEWARD_TOKEN" --pid "$(cat /tmp/daemon.pid)" \
        --minutes 180 --concurrency 8

Exit codes: 0 every threshold held, 1 a threshold broke, 2 setup problem.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import stress

# -- readings --------------------------------------------------------------

def rss_mb(pid: int | None) -> float | None:
    if not pid:
        return None
    try:
        text = Path(f"/proc/{pid}/status").read_text(encoding="utf-8")
    except OSError:
        return _rss_via_ps(pid)
    for line in text.splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    return None


def _rss_via_ps(pid: int) -> float | None:
    """macOS and anything without /proc (thousands of KB)."""
    try:
        import subprocess

        out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)],
                             capture_output=True, text=True, timeout=10,
                             check=False).stdout.strip()
        return int(out) / 1024 if out else None
    except (OSError, ValueError):
        return None


def fd_count(pid: int | None) -> int | None:
    if not pid:
        return None
    try:
        return len(os.listdir(f"/proc/{pid}/fd"))
    except OSError:
        return None


def db_bytes(path: str | None) -> int | None:
    if not path:
        return None
    total = 0
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(path + suffix)
        if candidate.exists():
            total += candidate.stat().st_size
    return total or None


def audit_rows(base: str, token: str) -> int | None:
    try:
        request = urllib.request.Request(
            f"{base}/v1/audit?limit=1",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = json.loads(response.read().decode() or "{}")
    except (urllib.error.URLError, OSError, ValueError):
        return None
    total = payload.get("total")
    if isinstance(total, int):
        return total
    rows = payload.get("audit") or []
    return len(rows) if rows else None


# -- one round -------------------------------------------------------------

def one_round(base: str, token: str, people: list[str], concurrency: int,
              seconds: float) -> tuple[stress.Stats, float, int]:
    """One round of load. The third value is how many clients never came back.

    A soak harness that hangs with the daemon is not a harness: if a client is
    still blocked well after the round should have ended, that is the finding,
    and it is reported as a wedged daemon rather than a job that never finishes.
    """
    stats = stress.Stats()
    stop_at = time.time() + seconds
    threads = [
        threading.Thread(target=stress.worker,
                         args=(base, token, people, 10**9, stats, stop_at),
                         daemon=True)
        for _ in range(concurrency)
    ]
    started = time.perf_counter()
    for thread in threads:
        thread.start()
    give_up = time.time() + seconds * 3 + 30
    for thread in threads:
        thread.join(timeout=max(0.1, give_up - time.time()))
    return stats, time.perf_counter() - started, sum(t.is_alive() for t in threads)


# -- main ------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="Soak a running Steward daemon")
    parser.add_argument("--base-url", default="http://127.0.0.1:8790")
    parser.add_argument("--token", default=os.environ.get("STEWARD_TOKEN", ""))
    parser.add_argument("--pid", type=int, default=0, help="daemon pid to sample")
    parser.add_argument("--db", default="", help="daemon database path to sample")
    parser.add_argument("--minutes", type=float, default=60.0)
    parser.add_argument("--round-seconds", type=float, default=45.0)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--max-p95", type=float, default=500.0, help="milliseconds")
    parser.add_argument("--max-rss-growth", type=float, default=0.20,
                        help="fractional growth allowed over the baseline (0.20 = 20%%)")
    parser.add_argument("--rss-slack-mb", type=float, default=48.0,
                        help="ignore growth below this, so a small process is not punished")
    parser.add_argument("--max-fd-growth", type=int, default=24)
    parser.add_argument("--json-out", default="")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    if not args.token:
        print("--token (or STEWARD_TOKEN) is required", file=sys.stderr)
        return 2
    try:
        with urllib.request.urlopen(f"{base}/healthz", timeout=10) as response:
            health = json.loads(response.read().decode())
    except (urllib.error.URLError, OSError) as exc:
        print(f"daemon is not answering at {base}: {exc}", file=sys.stderr)
        return 2

    problem = _auth_preflight(base, args.token)
    if problem:
        print(f"the daemon is not accepting this token: {problem}", file=sys.stderr)
        print("export STEWARD_TOKEN=... before starting it (steward init writes one)",
              file=sys.stderr)
        return 2

    people = health.get("people") or ["arjun"]
    deadline = time.time() + args.minutes * 60
    print(f"target {base}  pid {args.pid or '?'}  concurrency {args.concurrency}")
    print(f"soaking for {args.minutes:.0f} min in {args.round_seconds:.0f}s rounds")
    print(f"{'round':>5} {'req':>6} {'req/s':>6} {'p50':>6} {'p95':>6} "
          f"{'err':>4} {'rss':>8} {'fds':>5} {'db':>9} {'audit':>7}")

    rounds: list[dict] = []
    index = 0
    while time.time() < deadline:
        index += 1
        seconds = max(5.0, min(args.round_seconds, deadline - time.time()))
        stats, elapsed, stuck = one_round(base, args.token, people,
                                          args.concurrency, seconds)
        total = len(stats.latencies)
        failures = sum(stats.errors.values())
        row = {
            "round": index,
            "at": round(time.time(), 1),
            "requests": total,
            "rps": round(total / elapsed, 1) if elapsed else 0.0,
            "p50": round(statistics.median(stats.latencies) * 1000, 1) if total else 0.0,
            "p95": round(stats.percentile(0.95) * 1000, 1),
            "errors": failures,
            "stuck_clients": stuck,
            "statuses": dict(sorted(stats.statuses.items())),
            "rss_mb": _round(rss_mb(args.pid)),
            "fds": fd_count(args.pid),
            "db_bytes": db_bytes(args.db),
            "audit_total": audit_rows(base, args.token),
        }
        p99 = round(stats.percentile(0.99) * 1000, 1)
        rounds.append(row)
        print(f"{index:>5} {total:>6} {row['rps']:>6.0f} {row['p50']:>6.0f} "
              f"{row['p95']:>6.0f} {failures:>4} {_mib(row['rss_mb']):>8} "
              f"{row['fds'] if row['fds'] is not None else '-':>5} "
              f"{_mib(row['db_bytes']):>9} "
              f"{row['audit_total'] if row['audit_total'] is not None else '-':>7}"
              + (f"   (p99 {p99:.0f}ms)" if total else ""), flush=True)
        if row["errors"] and row["statuses"]:
            print(f"      statuses {row['statuses']}")
        if stuck:
            print(f"      {stuck} client(s) never returned: the daemon stopped answering",
                  flush=True)
            break

    return _verdict(rounds, args, base)


def _auth_preflight(base: str, token: str) -> str:
    """Fail at minute zero, not after three hours of 503s."""
    try:
        request = urllib.request.Request(
            f"{base}/v1/audit?limit=1",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return "" if response.status == 200 else f"HTTP {response.status}"
    except urllib.error.HTTPError as exc:
        return f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:200]}"
    except (urllib.error.URLError, OSError) as exc:
        return str(exc)


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


def _mib(value: int | None) -> str:
    """Format a byte count; memory is already in MiB and prints as-is."""
    if value is None:
        return "-"
    return f"{value:.1f}MB" if value < 100_000 else f"{value / (1024 * 1024):.1f}MB"


def _median(values: list[float | int | None]) -> float | None:
    clean = [float(v) for v in values if v is not None]
    return statistics.median(clean) if clean else None


def _verdict(rounds: list[dict], args, base: str) -> int:
    print()
    if not rounds:
        print("FAIL: no rounds completed")
        return 1

    # Warm-up: the first rounds fill caches and grow the audit table.
    warmup = 1 if len(rounds) < 5 else max(1, len(rounds) // 10)
    steady = rounds[warmup:max(warmup + 1, warmup + 4)]
    tail = rounds[-3:]

    baseline_rss = _median([r["rss_mb"] for r in steady])
    final_rss = _median([r["rss_mb"] for r in tail])
    baseline_fd = _median([r["fds"] for r in steady])
    final_fd = _median([r["fds"] for r in tail])

    total_requests = sum(r["requests"] for r in rounds)
    total_errors = sum(r["errors"] for r in rounds)
    worst_p95 = max(r["p95"] for r in rounds)
    worst_status = sorted({code for r in rounds for code in r["statuses"]})

    print(f"requests    {total_requests} over {len(rounds)} rounds, {total_errors} failed")
    print(f"worst p95   {worst_p95:.0f}ms (gate {args.max_p95:.0f}ms)")
    print(f"statuses    {worst_status}")
    if baseline_rss is not None and final_rss is not None:
        print(f"rss         {baseline_rss:.1f}MB -> {final_rss:.1f}MB "
              f"({(final_rss - baseline_rss) / baseline_rss * 100:+.1f}%)")
    if baseline_fd is not None and final_fd is not None:
        print(f"fds         {baseline_fd:.0f} -> {final_fd:.0f}")
    db_first, db_last = rounds[0]["db_bytes"], rounds[-1]["db_bytes"]
    if db_first and db_last:
        print(f"database    {db_first / 1024 / 1024:.1f}MB -> {db_last / 1024 / 1024:.1f}MB")
    audit_first, audit_last = rounds[0]["audit_total"], rounds[-1]["audit_total"]
    if audit_first is not None and audit_last is not None:
        print(f"audit rows  {audit_first} -> {audit_last}")

    problems: list[str] = []
    stuck_rounds = [r for r in rounds if r.get("stuck_clients")]
    if stuck_rounds:
        problems.append(
            f"the daemon stopped answering in round {stuck_rounds[0]['round']} "
            f"({stuck_rounds[0]['stuck_clients']} clients blocked past the deadline)")
    if total_requests == 0:
        problems.append("no requests completed")
    if 500 in worst_status:
        problems.append("HTTP 500s under sustained load")
    if total_errors:
        problems.append(f"{total_errors} failed requests")
    if worst_p95 > args.max_p95:
        problems.append(f"p95 reached {worst_p95:.0f}ms > {args.max_p95:.0f}ms")
    if baseline_rss and final_rss:
        growth = final_rss - baseline_rss
        if growth > max(args.rss_slack_mb, baseline_rss * args.max_rss_growth):
            problems.append(
                f"resident memory grew {growth:.1f}MB over the run (leak or cache growth)")
    if baseline_fd is not None and final_fd is not None and final_fd - baseline_fd > args.max_fd_growth:
        problems.append(f"open descriptors grew {final_fd - baseline_fd:.0f}")
    if not _alive(base):
        problems.append("daemon stopped answering /healthz at the end")

    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps({"rounds": rounds, "problem": problems}, indent=1),
            encoding="utf-8")
        print(f"\nwrote {args.json_out}")

    if problems:
        print("\nFAIL: " + "; ".join(problems))
        return 1
    print("\nPASS: latency, memory and descriptors held for the whole soak")
    return 0


def _alive(base: str) -> bool:
    try:
        with urllib.request.urlopen(f"{base}/healthz", timeout=10) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False


if __name__ == "__main__":
    raise SystemExit(main())
