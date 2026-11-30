"""Load a running Steward daemon and report what the hardware actually did.

The daemon is a single process with a SQLite (WAL) database and a bearer token,
so the questions worth asking are concrete:

* how many concurrent identities/signals can it take before p95 collapses?
* does SQLite write contention make signal ingest error out under load?
* does the audit trail keep up, or does it fall behind silently?

Uses only the standard library, so it runs on a customer's box as easily as in
CI::

    python scripts/stress.py --base-url http://127.0.0.1:8790 --token "$STEWARD_TOKEN"
    python scripts/stress.py --concurrency 32 --requests 4000 --max-p95 250

Exit code 0 when every threshold holds, 1 when one does not, 2 on setup error.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field


@dataclass
class Stats:
    latencies: list[float] = field(default_factory=list)
    errors: dict[str, int] = field(default_factory=dict)
    statuses: dict[int, int] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def add(self, seconds: float, status: int | None, error: str | None = None) -> None:
        with self.lock:
            self.latencies.append(seconds)
            if error:
                self.errors[error] = self.errors.get(error, 0) + 1
            if status is not None:
                self.statuses[status] = self.statuses.get(status, 0) + 1

    def percentile(self, fraction: float) -> float:
        if not self.latencies:
            return 0.0
        ordered = sorted(self.latencies)
        index = min(len(ordered) - 1, round(fraction * (len(ordered) - 1)))
        return ordered[index]


MIX = [
    ("GET", "/healthz", None, 0.05),
    ("GET", "/v1/identity", None, 0.35),
    ("POST", "/v1/signals", "signal", 0.30),
    ("POST", "/v1/actions", "read", 0.20),
    ("POST", "/v1/actions", "refused", 0.05),
    ("GET", "/v1/audit?limit=20", None, 0.05),
]


def pick() -> tuple[str, str, str | None]:
    total = sum(weight for *_, weight in MIX)
    roll = random.uniform(0, total)
    upto = 0.0
    for method, path, kind, weight in MIX:
        upto += weight
        if roll <= upto:
            return method, path, kind
    return MIX[0][0], MIX[0][1], MIX[0][2]


def payload_for(kind: str | None, people: list[str]) -> dict | None:
    if kind == "signal":
        return {"kind": "voice", "person": random.choice(people),
                "score": round(random.uniform(0.55, 0.98), 3), "source": "stress"}
    if kind == "read":
        return {"action": "home.read", "person_id": random.choice(people)}
    if kind == "refused":
        return {"action": "home.lock.unlock", "confirmed": True}
    return None


def worker(base: str, token: str, people: list[str], count: int, stats: Stats,
           stop_at: float) -> None:
    opener = urllib.request.build_opener()
    for _ in range(count):
        if time.time() > stop_at:
            return
        method, path, kind = pick()
        body = payload_for(kind, people)
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            base + path, data=data, method=method,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        started = time.perf_counter()
        try:
            with opener.open(request, timeout=30) as response:
                response.read()
                stats.add(time.perf_counter() - started, response.status)
        except urllib.error.HTTPError as exc:
            exc.read()
            stats.add(time.perf_counter() - started, exc.code, f"http_{exc.code}")
        except (urllib.error.URLError, OSError) as exc:
            stats.add(time.perf_counter() - started, None, type(exc).__name__)


def main() -> int:
    parser = argparse.ArgumentParser(description="Load-test a running Steward daemon")
    parser.add_argument("--base-url", default="http://127.0.0.1:8790")
    parser.add_argument("--token", default="")
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--requests", type=int, default=800,
                        help="total requests across all workers")
    parser.add_argument("--duration", type=float, default=0.0,
                        help="stop after N seconds instead of a request count")
    parser.add_argument("--max-p95", type=float, default=500.0, help="milliseconds")
    parser.add_argument("--max-error-rate", type=float, default=0.0,
                        help="fraction of requests that may fail (default: none)")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    token = args.token
    if not token:
        print("--token (or STEWARD_TOKEN) is required", file=sys.stderr)
        return 2
    try:
        with urllib.request.urlopen(f"{base}/healthz", timeout=10) as response:
            health = json.loads(response.read().decode())
    except (urllib.error.URLError, OSError) as exc:
        print(f"daemon is not answering at {base}: {exc}", file=sys.stderr)
        return 2

    people = health.get("people") or ["arjun"]
    per_worker = max(1, args.requests // args.concurrency)
    stop_at = time.time() + args.duration if args.duration else float("inf")
    stats = Stats()
    print(f"target {base}  concurrency {args.concurrency}  "
          f"requests {per_worker * args.concurrency}  people {people}")

    started = time.perf_counter()
    threads = [
        threading.Thread(target=worker,
                         args=(base, token, people, per_worker, stats, stop_at),
                         daemon=True)
        for _ in range(args.concurrency)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    elapsed = time.perf_counter() - started

    total = len(stats.latencies)
    failures = sum(stats.errors.values())
    error_rate = failures / total if total else 1.0
    p50 = statistics.median(stats.latencies) * 1000 if stats.latencies else 0.0

    print(f"\nrequests   {total} in {elapsed:.1f}s  ({total / elapsed:.0f} req/s)")
    print(f"latency    p50 {p50:.0f}ms  p95 {stats.percentile(0.95) * 1000:.0f}ms  "
          f"p99 {stats.percentile(0.99) * 1000:.0f}ms  "
          f"max {max(stats.latencies, default=0) * 1000:.0f}ms")
    print(f"statuses   {dict(sorted(stats.statuses.items()))}")
    if stats.errors:
        print(f"errors     {dict(sorted(stats.errors.items()))}")

    problems = []
    if total == 0:
        problems.append("no requests completed")
    if stats.statuses.get(500):
        problems.append(f"{stats.statuses[500]} HTTP 500s")
    if error_rate > args.max_error_rate:
        problems.append(f"error rate {error_rate:.2%} > {args.max_error_rate:.2%}")
    p95 = stats.percentile(0.95) * 1000
    if p95 > args.max_p95:
        problems.append(f"p95 {p95:.0f}ms > {args.max_p95:.0f}ms")

    if problems:
        print("\nFAIL: " + "; ".join(problems))
        return 1
    print("\nPASS: every threshold held")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
