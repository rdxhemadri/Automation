"""End-to-end against a real Home Assistant and a real daemon.

Each test here would pass trivially against a double. That is exactly why they
exist: they are the evidence that the doubles are faithful — real entity ids,
real service calls, real state changes, a real browser process, and a real MCP
stdio handshake.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


# -- the device plane ------------------------------------------------------

def test_home_assistant_serves_a_real_house(ha, states):
    assert len(states) >= 10, f"only {len(states)} entities; is `demo:` enabled?"
    domains = {state["entity_id"].split(".")[0] for state in states}
    assert {"light", "sensor"} & domains
    assert ha.state(states[0]["entity_id"])["entity_id"] == states[0]["entity_id"]


def test_daemon_reads_the_real_hub(daemon_http, states):
    status, body = daemon_http("/v1/actions", {"action": "home.read", "person_id": "arjun"})
    assert status == 200 and body["ok"], body
    summary = body["data"]["summary"]
    known = {state["entity_id"] for state in states}
    mentioned = {line.split(" = ")[0] for line in summary.splitlines() if " = " in line}
    assert mentioned, "the summary mentioned no entities"
    assert mentioned <= known, f"daemon invented entities: {mentioned - known}"


def test_daemon_changes_real_state(daemon_http, states):
    """Turn a real demo light on and off through the whole stack."""
    light = next((state for state in states
                  if state["entity_id"].startswith("light.")
                  and state["attributes"].get("supported_color_modes")), None) \
        or next((state for state in states if state["entity_id"].startswith("light.")), None)
    if light is None:
        pytest.skip("no light entity in the demo house")
    entity_id = light["entity_id"]

    daemon_http("/v1/identity/confirm", {"person_id": "arjun"})
    status, body = daemon_http("/v1/actions", {
        "action": "home.control",
        "args": {"entity_id": entity_id, "state": "on"},
        "person_id": "arjun",
    })
    assert status == 200 and body["ok"], body
    assert _wait_for_state(daemon_http, entity_id, "on")

    status, body = daemon_http("/v1/actions", {
        "action": "home.control",
        "args": {"entity_id": entity_id, "state": "off"},
        "person_id": "arjun",
    })
    assert status == 200 and body["ok"], body
    assert _wait_for_state(daemon_http, entity_id, "off")


def _wait_for_state(daemon_http, entity_id: str, wanted: str, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        _, body = daemon_http("/v1/actions", {"action": "home.read", "person_id": "arjun"})
        summary = body.get("data", {}).get("summary", "")
        for line in summary.splitlines():
            if line.startswith(f"{entity_id} = "):
                value = line.split(" = ", 1)[1].split(" (")[0].strip()
                if value == wanted:
                    return True
        time.sleep(0.5)
    return False


def test_unlock_is_refused_and_the_lock_does_not_move(daemon_http, states):
    lock = next((state for state in states if state["entity_id"].startswith("lock.")), None)
    if lock is None:
        pytest.skip("no lock entity in the demo house")
    before = lock["state"]
    daemon_http("/v1/identity/confirm", {"person_id": "arjun"})
    status, body = daemon_http("/v1/actions", {
        "action": "home.lock.unlock",
        "args": {"entity_id": lock["entity_id"]},
        "confirmed": True,
    })
    assert status == 200 and body["ok"] is False
    assert "hard-denied" in body["reason"]

    # The refusal must be real: ask the hub itself, not the daemon that refused.
    from steward.adapters.home_assistant import HomeAssistant

    hub = HomeAssistant(os.environ["HA_URL"], os.environ["HA_TOKEN"], timeout=20)
    try:
        assert hub.state(lock["entity_id"])["state"] == before
    finally:
        hub.close()


def test_audit_trail_records_the_real_run(daemon_http):
    _, body = daemon_http("/v1/audit?limit=50")
    rows = body["audit"]
    assert any(row["action"] == "home.control" and row["outcome"] == "ok" for row in rows)
    assert any(row["outcome"] == "denied" for row in rows)


# -- the model plane -------------------------------------------------------

def test_local_model_endpoint_answers_if_present():
    base = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
    try:
        import urllib.request

        with urllib.request.urlopen(f"{base}/v1/models", timeout=5) as response:
            payload = json.loads(response.read().decode())
    except Exception:  # noqa: BLE001 - the lab can run without a model
        pytest.skip("no local model server on this machine")
    assert payload.get("data"), "model server answered with no models"


# -- the desktop plane -----------------------------------------------------

@pytest.fixture()
def virtual_display():
    """A real X server for the browser, without a monitor."""
    if not os.environ.get("DISPLAY"):
        pytest.skip("no DISPLAY: start Xvfb to exercise the desktop plane")
    if not shutil.which("Xvfb") and not _display_alive():
        pytest.skip("no X server running")
    return os.environ["DISPLAY"]


def _display_alive() -> bool:
    try:
        subprocess.run(["xdpyinfo"], capture_output=True, timeout=5, check=False)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def test_two_people_get_isolated_browser_profiles(virtual_display, tmp_path):
    from steward.adapters import browser

    # Chrome first: it is what Steward drives on a customer's machine, and it is
    # a normal binary. Ubuntu's chromium package is a snap, and a snap keeps a
    # private /tmp — the profile it writes is not the path we asked for.
    app = "chrome" if browser.find_binary("chrome") else "chromium"
    binary = browser.find_binary(app)
    if not binary:
        pytest.skip("no Chrome/Chromium installed")

    arjun = browser.launch("arjun", root=tmp_path, app=app, url="about:blank")
    priya = browser.launch("priya", root=tmp_path, app=app, url="about:blank")
    try:
        assert arjun.user_data_dir != priya.user_data_dir
        assert Path(arjun.user_data_dir).is_dir() and Path(priya.user_data_dir).is_dir()
        assert arjun.pid and priya.pid
        # Chrome writes its first profile directory a moment after launch.
        deadline = time.time() + 15
        while time.time() < deadline:
            if (Path(arjun.user_data_dir) / "Default").exists() and \
                    (Path(priya.user_data_dir) / "Default").exists():
                break
            time.sleep(0.5)
        assert _alive(arjun.pid), "Arjun's browser exited immediately"
        assert _alive(priya.pid), "Priya's browser exited immediately"
        if _snap_packaged(binary):
            pytest.skip("snap-packaged Chromium redirects --user-data-dir into its "
                        "own /tmp: the isolation above holds, the on-disk half "
                        "needs Chrome (install it, or run on amd64)")
        # The isolation claim, checked on disk: two separate profile stores.
        assert (Path(arjun.user_data_dir) / "Default").exists()
        assert (Path(priya.user_data_dir) / "Default").exists()
    finally:
        for pid in (arjun.pid, priya.pid):
            if pid:
                try:
                    os.kill(pid, signal.SIGTERM)
                except OSError:
                    pass


def _snap_packaged(binary: str) -> bool:
    if "snap" in str(Path(binary).parent):
        return True
    return Path("/snap/bin/chromium").exists() and Path(binary).name == "chromium"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


# -- the agent plane -------------------------------------------------------

def test_mcp_server_lists_and_calls_real_tools(daemon):
    """Speak MCP to a real server wired to the real daemon."""
    from tools.mcp_client import mcp_session

    with mcp_session("steward.mcp.identity", env={
        **os.environ,
        "STEWARD_TOKEN": daemon.token,
        "STEWARD_URL": daemon.url,
    }) as session:
        tools = session.tools()
        assert "who_is_here" in tools
        result = session.call("who_is_here", {})
        assert result.get("ok") is True
        assert "estimate" in result


def test_session_token_from_env_is_required(daemon):
    status, _ = _plain_get(f"{daemon.url}/v1/identity")
    assert status == 401


def _plain_get(url: str) -> tuple[int, str]:
    import urllib.error
    import urllib.request

    try:
        with urllib.request.urlopen(url, timeout=10) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


def test_python_package_is_the_one_under_test():
    import steward

    assert Path(steward.__file__).resolve().is_relative_to(REPO)
    assert sys.version_info >= (3, 10)
