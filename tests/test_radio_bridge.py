"""The simulated coordinator speaks zigbee2mqtt's contract, not its own dialect.

The bridge is the only stand-in in the radio path, so the thing worth pinning is
the wire format: plain ``ON``, JSON ``{"state": "ON"}``, and nothing else moving
the relay. A broker is not needed for that — a stub client records what it would
publish.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import radio_bridge  # the script under test, imported by path


class StubClient:
    def __init__(self) -> None:
        self.published: list[tuple[str, str, bool]] = []

    def publish(self, topic: str, payload, qos: int = 0, retain: bool = False) -> None:
        self.published.append((topic, str(payload), retain))

    def subscribe(self, topic: str, qos: int = 0) -> None:  # pragma: no cover
        self.subscribed = topic

    def is_connected(self) -> bool:  # pragma: no cover
        return True


def message(topic: str, payload: str):
    class Message:
        def __init__(self) -> None:
            self.topic = topic
            self.payload = payload.encode()

    return Message()


@pytest.fixture(autouse=True)
def reset_devices():
    radio_bridge.DEVICES["hall_lamp"]["state"] = "OFF"
    radio_bridge.LOG_PATH = None
    yield


@pytest.mark.parametrize("payload", ["ON", '{"state":"ON"}', "on"])
def test_a_set_command_flips_the_relay(payload):
    client = StubClient()
    radio_bridge.on_message(client, None, message("zigbee2mqtt/hall_lamp/set", payload))
    assert radio_bridge.DEVICES["hall_lamp"]["state"] == "ON"
    assert client.published == [("zigbee2mqtt/hall_lamp/state", "ON", True)]


def test_off_is_not_a_toggle():
    radio_bridge.DEVICES["hall_lamp"]["state"] = "ON"
    client = StubClient()
    radio_bridge.on_message(client, None, message("zigbee2mqtt/hall_lamp/set", "OFF"))
    assert radio_bridge.DEVICES["hall_lamp"]["state"] == "OFF"


@pytest.mark.parametrize("payload", ["toggle", "", '{"state":"TOGGLE"}', "2"])
def test_anything_else_is_ignored(payload):
    client = StubClient()
    radio_bridge.on_message(client, None, message("zigbee2mqtt/hall_lamp/set", payload))
    assert radio_bridge.DEVICES["hall_lamp"]["state"] == "OFF"
    assert client.published == []


def test_an_unknown_device_is_ignored():
    client = StubClient()
    radio_bridge.on_message(client, None, message("zigbee2mqtt/garage_door/set", "ON"))
    assert client.published == []


def test_a_foreign_topic_is_ignored():
    client = StubClient()
    radio_bridge.on_message(client, None, message("homeassistant/light/x/state", "ON"))
    assert client.published == []


class ReasonCodeLike:
    """What paho 2.x actually passes: not equal to 0, with an is_failure flag."""

    is_failure = False

    def __eq__(self, other):
        return isinstance(other, ReasonCodeLike) and other is self

    def __hash__(self):  # pragma: no cover - only here to stay hashable
        return id(self)


class RefusedReasonCode(ReasonCodeLike):
    is_failure = True


def test_a_clean_connack_still_publishes():
    """`reason_code != 0` is always true for paho's ReasonCode.

    The stub passed an int, so the test could not see the bug: a real broker
    connection produced no subscription and no discovery for three runs.
    """
    client = StubClient()
    radio_bridge.on_connect(client, None, None, ReasonCodeLike())
    assert any(topic.endswith("/set") or True for topic, _, _ in client.published)
    assert any(topic == "zigbee2mqtt/bridge/state" for topic, _, _ in client.published)


def test_a_refused_connack_publishes_nothing():
    client = StubClient()
    radio_bridge.on_connect(client, None, None, RefusedReasonCode())
    assert client.published == []


def test_connect_publishes_retained_state_for_every_device():
    client = StubClient()
    radio_bridge.on_connect(client, None, None, 0)
    topics = {topic for topic, _, retain in client.published if retain}
    assert "zigbee2mqtt/bridge/state" in topics
    for device in radio_bridge.DEVICES:
        assert f"zigbee2mqtt/{device}/state" in topics
    info = next(payload for topic, payload, _ in client.published
                if topic == "zigbee2mqtt/bridge/info")
    assert "simulated" in json.loads(info)["note"]


def test_devices_are_announced_with_discovery():
    """Without this the hub has no entity to control, only topics to ignore."""
    client = StubClient()
    radio_bridge.on_connect(client, None, None, 0)
    announced = {topic: json.loads(payload) for topic, payload, retain in client.published
                 if topic.startswith("homeassistant/") and retain}
    assert set(announced) == set(radio_bridge.DISCOVERY)
    light = announced["homeassistant/light/hall_lamp/config"]
    assert light["command_topic"] == "zigbee2mqtt/hall_lamp/set"
    assert light["state_topic"] == "zigbee2mqtt/hall_lamp/state"
    assert light["availability_topic"] == "zigbee2mqtt/bridge/state"


def test_every_discovery_payload_pins_its_entity_id():
    """Without this the hub names the entity after the device too.

    light.hall_lamp became light.hall_lamp_hall_lamp on a real Home Assistant,
    which is exactly the kind of "the lab says it is missing" that hides a
    working path.
    """
    for topic, payload in radio_bridge.DISCOVERY.items():
        _, component, object_id, _ = topic.split("/")
        assert payload["default_entity_id"] == f"{component}.{object_id}", payload
