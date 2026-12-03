"""The radio path, as far as software can go without a USB stick.

A coordinator is simulated (``scripts/radio_bridge.py``) but nothing else is:
a real Mosquitto broker, Home Assistant's real MQTT integration, a real daemon,
real policy and a real audit row. The topics are exactly zigbee2mqtt's, so the
only thing missing is the radio itself — pairing, firmware and range.

    STEWARD_INTEGRATION=1 pytest tests/integration/test_radio_path.py
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
LIGHT = "light.hall_lamp"
SENSOR = "sensor.kitchen_plug_power"


def _broker_reachable(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


@pytest.fixture(scope="module")
def bridge(tmp_path_factory):
    host = os.environ.get("MQTT_HOST", "127.0.0.1")
    port = int(os.environ.get("MQTT_PORT", "1883"))
    if not _broker_reachable(host, port):
        pytest.skip(f"no MQTT broker at {host}:{port} "
                    "(docker compose -f deploy/lab/docker-compose.yml up -d mosquitto)")

    workdir = tmp_path_factory.mktemp("radio")
    ready = workdir / "ready"
    log = workdir / "bridge.log"
    proc = subprocess.Popen(
        [sys.executable, "scripts/radio_bridge.py",
         "--host", host, "--port", str(port),
         "--ready", str(ready), "--log", str(log)],
        cwd=str(REPO), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    deadline = time.time() + 30
    try:
        while time.time() < deadline:
            if ready.exists():
                break
            if proc.poll() is not None:
                output = proc.stdout.read() if proc.stdout else ""
                pytest.fail(f"radio bridge exited early:\n{output[-2000:]}")
            time.sleep(0.2)
        else:
            pytest.fail("radio bridge never reported ready")
        yield {"log": log, "ready": ready}
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def _hub_candidates(ha) -> list[str]:
    """What the hub actually has, so a timeout says what is missing.

    "the lamp never appeared" cost three runs when the real answer was "it
    appeared as light.hall_lamp_2" or "the entity is unavailable".
    """
    with suppress(Exception):
        return sorted(
            f"{state['entity_id']}={state.get('state')}"
            for state in ha.states()
            if any(word in state["entity_id"] for word in ("hall", "kitchen", "lab"))
        )
    return ["(could not read states from the hub)"]


def _wait_for_state(ha, entity_id: str, wanted: str, timeout: float = 30.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        # Before the MQTT entity exists the hub answers 404; that is a wait, not
        # a failure, so the loop retries until the deadline and the assertion
        # reports the timeout.
        with suppress(Exception):
            if str(ha.state(entity_id).get("state")) == wanted:
                return True
        time.sleep(0.5)
    print(f"hub has no {entity_id}={wanted}; candidates: {_hub_candidates(ha)}")
    return False


def test_a_bridge_device_reaches_the_hub(bridge, ha):
    """Coordinator -> broker -> MQTT integration -> hub, with retained state."""
    assert _wait_for_state(ha, LIGHT, "off"), "the hall lamp never appeared in the hub"
    power = ha.state(SENSOR)
    assert float(power["state"]) == pytest.approx(42.5)
    assert power["attributes"].get("unit_of_measurement") == "W"


def test_a_radio_device_is_readable_as_an_entity(daemon_http, ha):
    """The daemon sees the bridge's devices in the same state dump as the demo house."""
    assert any(state["entity_id"] == LIGHT for state in ha.states()), _hub_candidates(ha)
    status, body = daemon_http("/v1/actions", {"action": "home.read", "person_id": "arjun"})
    assert status == 200 and body["ok"], body
    assert LIGHT in body["data"]["summary"]


def test_toggling_it_is_a_real_round_trip(bridge, ha, daemon_http):
    """daemon -> hub -> broker -> coordinator -> broker -> hub -> daemon."""
    daemon_http("/v1/identity/confirm", {"person_id": "arjun"})

    status, body = daemon_http("/v1/actions", {
        "action": "home.control",
        "args": {"entity_id": LIGHT, "state": "on"},
        "person_id": "arjun",
    })
    assert status == 200 and body["ok"], body
    assert _wait_for_state(ha, LIGHT, "on"), "the hub never saw the light turn on"

    status, body = daemon_http("/v1/actions", {
        "action": "home.control",
        "args": {"entity_id": LIGHT, "state": "off"},
        "person_id": "arjun",
    })
    assert status == 200 and body["ok"], body
    assert _wait_for_state(ha, LIGHT, "off")

    log = bridge["log"].read_text(encoding="utf-8", errors="replace")
    assert "command hall_lamp ON" in log, log
    assert "command hall_lamp OFF" in log, log


def test_the_audit_row_names_the_entity(daemon_http):
    _, body = daemon_http("/v1/audit?limit=50")
    controls = [row for row in body["audit"]
                if row["action"] == "home.control" and row["outcome"] == "ok"]
    assert controls, "no successful home.control rows were written"
    assert any(LIGHT in str(row.get("detail")) for row in controls)
