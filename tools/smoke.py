"""Release smoke test: the things a unit test cannot prove.

Starts the real daemon on a free port, talks to it over HTTP, then runs each MCP
server over stdio and asks it for its tool list. No hardware, no Home Assistant,
no model, no network — it exercises the wiring that `steward demo` stubs out.

    python tools/smoke.py

Exit code 0 means every check passed. Run it before tagging a release; it is
also the fastest way to answer "is this install actually alive?" on a
customer's machine.
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.mcp_client import MCPError, mcp_session

EXAMPLE = ROOT / "steward.example.yaml"
TOKEN = "smoke-token"
MCP_SERVERS = ("steward.mcp.identity", "steward.mcp.home", "steward.mcp.desktop")

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok, detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name:<34} {detail}")
    return ok


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def http(url: str, *, token: str | None = TOKEN, payload: dict | None = None,
         timeout: float = 10.0) -> tuple[int, dict]:
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode() or "{}"
            try:
                return response.status, json.loads(body)
            except ValueError:
                # /ui is HTML; a status check is all this test needs.
                return response.status, {"raw": body[:200]}
    except urllib.error.HTTPError as exc:
        body = exc.read().decode() or "{}"
        try:
            return exc.code, json.loads(body)
        except ValueError:
            return exc.code, {"raw": body}


def wait_for_daemon(base: str, timeout: float = 25.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            status, _ = http(f"{base}/healthz", token=None, timeout=2.0)
            if status == 200:
                return True
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.25)
    return False


def daemon_checks(port: int, workdir: Path) -> None:
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ)
    env.update({
        "STEWARD_TOKEN": TOKEN,
        "STEWARD_DB": str(workdir / "smoke.db"),
        "STEWARD_CONFIG": str(EXAMPLE),
    })
    log = (workdir / "daemon.log").open("w", encoding="utf-8")
    process = subprocess.Popen(
        [sys.executable, "-m", "steward.cli", "run", "--port", str(port),
         "--config", str(EXAMPLE), "--db", str(workdir / "smoke.db")],
        cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    try:
        if not wait_for_daemon(base):
            detail = ""
            log.flush()
            try:
                detail = (workdir / "daemon.log").read_text(encoding="utf-8")[-400:]
            except OSError:
                pass
            check("daemon starts", False, detail.replace("\n", " ")[:200])
            return
        check("daemon starts", True, base)

        status, body = http(f"{base}/healthz", token=None)
        check("healthz is public", status == 200 and body.get("ok") is True,
              f"HTTP {status}, {len(body.get('people', []))} people")

        status, _ = http(f"{base}/v1/identity", token=None)
        check("identity rejects no token", status == 401, f"HTTP {status}")

        status, _ = http(f"{base}/v1/identity", token="wrong-token")
        check("identity rejects a wrong token", status == 401, f"HTTP {status}")

        status, body = http(f"{base}/v1/identity")
        check("identity answers with the token", status == 200 and body.get("ok") is True)

        status, body = http(f"{base}/v1/signals", payload={
            "kind": "voice", "person": "arjun", "score": 0.95, "source": "smoke",
        })
        estimate = (body or {}).get("estimate") or {}
        check("a strong signal becomes confident",
              status == 200 and estimate.get("decision") == "confident",
              f"{estimate.get('person')} / {estimate.get('decision')}")

        status, body = http(f"{base}/v1/signals", payload={
            "kind": "aura", "person": "arjun", "score": 0.9,
        })
        check("an unknown signal kind is rejected", status == 400, f"HTTP {status}")

        status, body = http(f"{base}/v1/actions", payload={
            "action": "home.lock.unlock", "confirmed": True,
        })
        check("unlock is refused over HTTP",
              status == 200 and body.get("ok") is False and "hard-denied" in body.get("reason", ""),
              str(body.get("reason", ""))[:60])

        status, body = http(f"{base}/v1/actions", payload={"action": "identity.status"})
        check("a harmless action runs",
              status == 200 and body.get("ok") is True, str(body.get("person")))

        status, body = http(f"{base}/v1/audit?limit=20")
        rows = (body or {}).get("audit") or []
        outcomes = {row.get("outcome") for row in rows}
        check("refusals are audited",
              bool(rows) and "denied" in outcomes and "ok" in outcomes,
              f"{len(rows)} rows")

        status, body = http(f"{base}/v1/usage", payload={
            "model": "gpt-4o-mini", "prompt_tokens": 1000,
            "completion_tokens": 100, "latency_ms": 250,
        })
        check("model usage is recorded",
              status == 200 and (body or {}).get("recorded", {}).get("cost_usd", 0) > 0,
              f"${(body or {}).get('recorded', {}).get('cost_usd', 0):.6f}")

        status, body = http(f"{base}/v1/usage?days=1")
        check("cost is reported back",
              status == 200 and (body or {}).get("summary", {}).get("calls") == 1,
              f"{((body or {}).get('summary') or {}).get('calls')} call(s)")

        status, body = http(f"{base}/healthz", token=None)
        check("healthz reports live mode",
              (body or {}).get("mode") == "live", str((body or {}).get("mode")))

        status, body = http(f"{base}/ui", token=None)
        check("the local UI is served", status == 200, f"HTTP {status}")
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        log.close()


def mcp_checks() -> None:
    for module in MCP_SERVERS:
        try:
            with mcp_session(module, env={"STEWARD_TOKEN": TOKEN}) as session:
                tools = session.tools()
        except MCPError as exc:
            check(f"{module} lists tools", False, str(exc)[:120])
            continue
        check(f"{module} lists tools", bool(tools),
              f"{len(tools)} tools: {', '.join(tools)[:70]}" if tools
              else "no tools/list response")


def main() -> int:
    import tempfile

    print("Steward smoke test\n")
    with tempfile.TemporaryDirectory(prefix="steward-smoke-") as tmp:
        workdir = Path(tmp)
        print("daemon")
        daemon_checks(free_port(), workdir)
        print("\nMCP stdio servers")
        mcp_checks()

    failed = [name for name, ok, _ in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    if failed:
        print("failed: " + ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
