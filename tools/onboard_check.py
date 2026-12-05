#!/usr/bin/env python3
"""Walk the documented first run, the way a stranger would.

This is the job the guides implicitly promise: a clean directory, no config, no
Hermes, no Home Assistant, no microphone — `steward init`, then every command the
README and `docs/DEPLOYMENT.md` tell a new user to run. It fails on the first
step whose exit code, HTTP status or output does not match what the guide says.

    python tools/onboard_check.py

It uses only the standard library and a throwaway HOME, so it is safe to run on
a laptop as well as in CI. Nothing outside the temp directory is written.
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FAILURES: list[str] = []


def step(name: str) -> None:
    print(f"\n== {name}")


def ok(message: str) -> None:
    print(f"  [ok]   {message}")


def bad(message: str) -> None:
    print(f"  [FAIL] {message}")
    FAILURES.append(message)


def check(condition: bool, message: str) -> bool:
    ok(message) if condition else bad(message)
    return condition


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def run(argv: list[str], *, cwd: Path, env: dict[str, str], timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(
        argv, check=False, cwd=cwd, env=env, capture_output=True, text=True,
        timeout=timeout,
    )


def main() -> int:
    # Prefer the console script of the interpreter running this file. A laptop
    # can have an older Steward in ~/.local/bin that is ahead on PATH, and then
    # the check would test that build instead of the checkout.
    neighbour = Path(sys.executable).with_name("steward")
    steward = str(neighbour) if neighbour.exists() else shutil.which("steward")
    if not steward:
        print("steward is not on PATH - run `pip install -e .` first")
        return 2

    with tempfile.TemporaryDirectory(prefix="steward-onboard-") as tmp:
        site = Path(tmp) / "site"
        site.mkdir()
        home = Path(tmp) / "home"
        home.mkdir()
        env = {
            **os.environ,
            "HOME": str(home),
            "HERMES_HOME": str(home / ".hermes"),
            "STEWARD_DB": str(site / "var" / "steward.db"),
            "PYTHONUNBUFFERED": "1",
        }
        # A stranger's shell has not exported anything: no STEWARD_TOKEN, no key.
        for inherited in ("STEWARD_TOKEN", "HA_URL", "HA_TOKEN", "STEWARD_URL"):
            env.pop(inherited, None)

        step("steward demo, before any configuration exists (README)")
        demo = run([steward, "demo"], cwd=site, env=env)
        check(demo.returncode == 0, "demo exits 0 on an empty directory")
        check("refused" in demo.stdout, "demo shows the refused unlock")
        check(not (site / "steward.yaml").exists(), "demo needs no config and writes none")

        step("steward init --yes (QUICKSTART step 4)")
        init = run([steward, "init", "--yes", "--skip-hermes"], cwd=site, env=env)
        check(init.returncode == 0, "init exits 0 without a terminal")
        check((site / "steward.yaml").exists(), "init wrote steward.yaml")
        check((site / ".env").exists(), "init wrote .env")
        config_text = (site / "steward.yaml").read_text(encoding="utf-8")
        check("people:" in config_text, "steward.yaml has a people list to edit")

        step("steward doctor (QUICKSTART checkpoint)")
        doctor = run([steward, "doctor"], cwd=site, env=env)
        check(doctor.returncode == 0, "doctor exits 0 when core checks pass")
        check("[PASS] config loads" in doctor.stdout, "config loads")
        check("[PASS] hard denies present" in doctor.stdout, "hard denies present")
        check("[PASS] STEWARD_TOKEN set" in doctor.stdout, "the generated token is found")
        check("[FAIL] database writable" not in doctor.stdout, "the database is writable")

        step("steward run, then the documented auth contract")
        port = free_port()
        daemon = subprocess.Popen(
            [steward, "run", "--port", str(port)], cwd=site, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        base = f"http://127.0.0.1:{port}"
        try:
            up = False
            for _ in range(80):
                try:
                    with urllib.request.urlopen(base + "/healthz", timeout=1) as response:
                        up = response.status == 200
                    if up:
                        break
                except (urllib.error.URLError, OSError):
                    time.sleep(0.25)
            if not check(up, f"the daemon answers /healthz on {port}"):
                return 1
            token = re.search(
                r"^STEWARD_TOKEN=(.+)$", (site / ".env").read_text(encoding="utf-8"),
                re.MULTILINE,
            )
            if not check(token is not None, "the token can be read from .env"):
                return 1
            secret = token.group(1).strip()

            def status(path: str, auth: str | None = None) -> int:
                request = urllib.request.Request(base + path)
                if auth:
                    request.add_header("Authorization", f"Bearer {auth}")
                try:
                    with urllib.request.urlopen(request, timeout=5) as response:
                        return response.status
                except urllib.error.HTTPError as exc:
                    return exc.code

            check(status("/v1/identity") == 401, "no token -> 401 (not 503)")
            check(status("/v1/identity", "wrong") == 401, "wrong token -> 401")
            check(status("/v1/identity", secret) == 200, "the generated token works")
            check(status("/ui") == 200, "/ui is served")
            check(status("/healthz") == 200, "/healthz needs no token")

            step("steward ui next to a running daemon (DEPLOYMENT step 7)")
            ui = run([steward, "ui", "--no-open", "--port", str(port)], cwd=site, env=env)
            check(ui.returncode == 0, "ui exits 0 instead of failing to bind")
            check("already answers" in ui.stdout, "ui says a daemon is already there")
        finally:
            daemon.terminate()
            try:
                daemon.wait(timeout=10)
            except subprocess.TimeoutExpired:
                daemon.kill()

        step("the Operating it (0.3) commands, in the documented order")
        db = str(site / "var" / "steward.db")
        redteam = run([steward, "redteam", "--db", db], cwd=site, env=env)
        check(redteam.returncode == 0, "redteam exits 0")
        check("16/16 refused" in redteam.stdout, "redteam refuses all 16 cases")
        pilot = run([steward, "pilot", "--days", "1", "--db", db], cwd=site, env=env)
        check(pilot.returncode == 0, "pilot exits 0")
        check("Not enough data" in pilot.stdout,
              "pilot refuses to quote a rate from adversarial rows")
        apply_plan = run([steward, "apply", "--plan"], cwd=site, env=env)
        check(apply_plan.returncode in (0, 1), "apply --plan parses and runs")
        check("unrecognized arguments" not in apply_plan.stderr, "apply --plan takes no error")
        shadow = run([steward, "shadow", "--report", "--days", "1", "--db", db],
                     cwd=site, env=env)
        check(shadow.returncode == 0, "shadow --report exits 0")
        check("nothing was executed" in shadow.stdout, "shadow says nothing executed")
        privacy = run([steward, "privacy", "policy", "--db", db], cwd=site, env=env)
        check(privacy.returncode == 0, "privacy policy exits 0")
        cost = run([steward, "cost", "--db", db], cwd=site, env=env)
        check(cost.returncode == 0, "cost exits 0")
        replay = run([steward, "replay", "--days", "1", "--db", db], cwd=site, env=env)
        check(replay.returncode == 0, "replay exits 0")

        step("the docs test suite agrees with this build")
        if importlib.util.find_spec("pytest") is None:
            # `pip install -e .` is the documented install; pytest is a dev tool.
            ok("skipped: pytest is not installed in this environment")
        else:
            docs = run([sys.executable, "-m", "pytest", "-q", "tests/test_docs.py"],
                       cwd=ROOT, env={**env, "HOME": str(home)})
            check(docs.returncode == 0, "documented commands and links resolve")

    print()
    if FAILURES:
        print(f"{len(FAILURES)} first-run check(s) failed:")
        for failure in FAILURES:
            print(f"  - {failure}")
        return 1
    print("First run: every documented step behaved as the guide says.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
