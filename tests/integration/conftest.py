"""Fixtures for the real-stack suite.

These tests only mean something against a genuine Home Assistant and a genuine
daemon, so they refuse to run unless ``STEWARD_INTEGRATION=1`` and ``HA_URL`` /
``HA_TOKEN`` are set. Everything else in the repository uses doubles; this is the
suite that proves the doubles were not lying.

    docker compose -f deploy/lab/docker-compose.yml up -d --wait
    eval "$(python scripts/ha_bootstrap.py)"
    STEWARD_INTEGRATION=1 pytest tests/integration -q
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

import pytest

REPO = Path(__file__).resolve().parents[2]
TOKEN = "integration-token"
CONFIG = """\
version: 1
site:
  name: "Integration Lab"
  kind: home
  timezone: "UTC"
server:
  audit_retention_days: 90
identity:
  half_life_seconds: 90
  require_strong_signal: true
policy:
  quiet_hours: { start: "23:00", end: "06:30" }
  hard_deny:
    - home.lock.unlock
    - home.alarm.disarm
    - home.camera.disable
    - finance.*
    - credentials.*
    - system.shell
  allow_guests: false
home_assistant:
  enabled: true
  scenes: {}
people:
  - id: arjun
    name: Arjun
    role: owner
    hermes_profile: arjun
    browser_profiles: { chromium: "Default", chrome: "Default" }
    accounts: { youtube: arjun@example.com }
    apps: [calculator]
  - id: priya
    name: Priya
    role: member
    hermes_profile: priya
    browser_profiles: { chromium: "Default", chrome: "Default" }
    accounts: { youtube: priya@example.com }
    apps: [calculator]
"""


def pytest_collection_modifyitems(config, items):
    enabled = os.environ.get("STEWARD_INTEGRATION") == "1"
    if enabled and os.environ.get("HA_URL") and os.environ.get("HA_TOKEN"):
        return
    skip = pytest.mark.skip(
        reason="real-stack suite: set STEWARD_INTEGRATION=1 with HA_URL and HA_TOKEN "
               "(see docs/LAB.md)"
    )
    for item in items:
        item.add_marker(skip)


@pytest.fixture(scope="session")
def ha_url() -> str:
    return os.environ["HA_URL"].rstrip("/")


@pytest.fixture(scope="session")
def ha_token() -> str:
    return os.environ["HA_TOKEN"]


@pytest.fixture(scope="session")
def ha(ha_url, ha_token):
    from steward.adapters.home_assistant import HomeAssistant

    client = HomeAssistant(ha_url, ha_token, timeout=20)
    yield client
    client.close()


@pytest.fixture(scope="session")
def states(ha) -> list[dict]:
    return ha.states()


@pytest.fixture(scope="session")
def config_file(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("integration") / "steward.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    return path


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="session")
def daemon(config_file, tmp_path_factory, ha_url, ha_token):
    """The real daemon, on a real port, pointed at the real hub."""
    port = free_port()
    workdir = tmp_path_factory.mktemp("daemon")
    env = {
        **os.environ,
        "STEWARD_TOKEN": TOKEN,
        "STEWARD_URL": f"http://127.0.0.1:{port}",
        "HA_URL": ha_url,
        "HA_TOKEN": ha_token,
    }
    log_path = workdir / "daemon.log"
    log = log_path.open("w", encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "steward.cli", "run", "--config", str(config_file),
         "--db", str(workdir / "steward.db"), "--port", str(port)],
        cwd=str(REPO), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base}/healthz", timeout=2) as response:
                if response.status == 200:
                    break
        except (urllib.error.URLError, OSError):
            time.sleep(0.25)
    else:
        proc.terminate()
        log.close()
        raise RuntimeError(f"daemon did not start:\n{log_path.read_text()[-2000:]}")

    class Daemon:
        url = base
        token = TOKEN
        port_number = port
        process = proc
        log_file = log_path

    yield Daemon
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    log.close()


@pytest.fixture()
def daemon_http(daemon):
    """POST/GET helper that fails loudly with the daemon's own answer."""

    def call(path: str, payload: dict | None = None, token: str | None = None,
             method: str | None = None) -> tuple[int, dict]:
        data = json.dumps(payload).encode() if payload is not None else None
        request = urllib.request.Request(
            f"{daemon.url}{path}", data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token or daemon.token}",
            },
            method=method or ("POST" if data else "GET"),
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.loads(response.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode() or "{}")

    return call
