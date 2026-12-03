"""A Zigbee bridge, without the radio.

A USB coordinator is the one part of the device plane no cloud can provide: a
CI VM has no USB device to pass through, and every free-tier host that does
needs a card to sign up. What *can* be tested for real is the whole chain on
either side of it, and that is what this process stands in for: it speaks the
exact MQTT contract zigbee2mqtt uses, so Home Assistant's MQTT integration,
Steward's hub adapter and the policy engine all run unmodified against topics
that are bit-for-bit the ones a real coordinator publishes.

Topic shapes (zigbee2mqtt 2.x, the contract a customer's install actually has):

    zigbee2mqtt/bridge/state                        online | offline
    zigbee2mqtt/<device>/state                      ON | OFF (retained)
    zigbee2mqtt/<device>/set                        ON | OFF | {"state":"ON"}
    zigbee2mqtt/<device>/<property>                 e.g. power in W (retained)

What is *not* proven here: pairing, radio firmware, range, interference, and
whether a given bulb answers. Those need the stick — but they need it on the
customer's site, not in a data centre, because that is where the bulbs are.

::

    python scripts/radio_bridge.py --host 127.0.0.1 --ready /tmp/radio.ready

Exit codes: 0 on a clean shutdown, 2 when the broker cannot be reached.
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import time
from pathlib import Path

try:  # the lab extra installs it; importing the module must still work without
    import paho.mqtt.client as mqtt
except ImportError:  # pragma: no cover
    mqtt = None  # type: ignore[assignment]

BASE = "zigbee2mqtt"

# What the coordinator remembers about its network.
DEVICES: dict[str, dict] = {
    "hall_lamp": {"state": "OFF"},
    "kitchen_plug": {"state": "ON", "power": 42.5},
}

# MQTT discovery, published retained exactly as zigbee2mqtt does it. Home
# Assistant 2026 removed YAML setup for the MQTT integration, so this is not a
# convenience: it is the only way a bridge announces a device.
DISCOVERY: dict[str, dict] = {
    "homeassistant/light/hall_lamp/config": {
        # Pin the entity id. With a device name and an entity name, Home
        # Assistant's default naming produced light.hall_lamp_hall_lamp, which
        # is why the lab kept reporting "the lamp never appeared" while the hub
        # was serving it under a doubled id. Real bridges do this too.
        "default_entity_id": "light.hall_lamp",
        "name": "Hall lamp",
        "unique_id": "lab_hall_lamp",
        "state_topic": f"{BASE}/hall_lamp/state",
        "command_topic": f"{BASE}/hall_lamp/set",
        "payload_on": "ON",
        "payload_off": "OFF",
        "availability_topic": f"{BASE}/bridge/state",
        "device": {
            "identifiers": ["lab_hall_lamp"],
            "name": "Hall lamp",
            "manufacturer": "Steward Lab",
            "model": "Simulated Zigbee plug",
        },
    },
    "homeassistant/sensor/kitchen_plug_power/config": {
        "default_entity_id": "sensor.kitchen_plug_power",
        "name": "Kitchen plug power",
        "unique_id": "lab_kitchen_plug_power",
        "state_topic": f"{BASE}/kitchen_plug/power",
        "unit_of_measurement": "W",
        "device_class": "power",
        "state_class": "measurement",
        "availability_topic": f"{BASE}/bridge/state",
        "device": {
            "identifiers": ["lab_kitchen_plug"],
            "name": "Kitchen plug",
            "manufacturer": "Steward Lab",
            "model": "Simulated Zigbee plug",
        },
    },
}

LOG_LINES: list[str] = []
LOG_PATH: Path | None = None


def log(line: str, path: Path | None) -> None:
    stamped = f"{time.strftime('%H:%M:%S')} {line}"
    LOG_LINES.append(stamped)
    print(stamped, flush=True)
    if path:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(stamped + "\n")


def publish_state(client, device: str) -> None:
    state = DEVICES[device]["state"]
    client.publish(f"{BASE}/{device}/state", state, qos=1, retain=True)


def _connected(reason_code) -> bool:
    """Did the CONNACK say yes?

    paho 2.x hands the callback a ``ReasonCode``, which is *not* equal to the
    int 0 (it only compares against another ReasonCode), so the obvious
    ``if reason_code != 0`` is always true and silently skips every publish —
    the broker logs a clean connection, the bridge reports ready, and no entity
    ever appears. That cost three integration runs to find.
    """
    is_failure = getattr(reason_code, "is_failure", None)
    if isinstance(is_failure, bool):
        return not is_failure
    try:
        return int(reason_code) == 0
    except (TypeError, ValueError):
        return reason_code is None


def on_connect(client, _userdata, _flags, reason_code, _properties=None) -> None:
    if not _connected(reason_code):
        log(f"broker refused the connection: {reason_code}", None)
        return
    client.subscribe(f"{BASE}/+/set", qos=1)
    client.publish(f"{BASE}/bridge/state", "online", qos=1, retain=True)
    client.publish(
        f"{BASE}/bridge/info",
        json.dumps({
            "version": "2.4.0-lab",
            "coordinator": {"type": "zStack3x0", "meta": {"revision": "20240710"}},
            "note": "simulated coordinator: real MQTT contract, no radio",
        }),
        qos=1,
        retain=True,
    )
    for topic, payload in DISCOVERY.items():
        client.publish(topic, json.dumps(payload), qos=1, retain=True)
    for device, props in DEVICES.items():
        publish_state(client, device)
        for name, value in props.items():
            if name == "state":
                continue
            client.publish(f"{BASE}/{device}/{name}", str(value), qos=1, retain=True)
    log(f"connected; {len(DEVICES)} devices announced on the network", None)


def on_message(client, _userdata, message) -> None:
    parts = message.topic.split("/")
    if len(parts) != 3 or parts[0] != BASE or parts[2] != "set":
        return
    device = parts[1]
    raw = message.payload.decode(errors="replace").strip()
    wanted = raw
    if raw.startswith("{"):
        try:
            wanted = str(json.loads(raw).get("state", "")).strip()
        except ValueError:
            wanted = ""
    wanted = wanted.upper()
    if device not in DEVICES or wanted not in ("ON", "OFF"):
        log(f"ignored {message.topic} {raw!r}", None)
        return
    DEVICES[device]["state"] = wanted
    publish_state(client, device)
    log(f"command {device} {wanted}", LOG_PATH)


def main() -> int:
    if mqtt is None:
        print("paho-mqtt is required: pip install '.[lab]'", file=sys.stderr)
        return 3
    parser = argparse.ArgumentParser(description="Simulated zigbee2mqtt coordinator")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--ready", default="", help="write this file once connected")
    parser.add_argument("--log", default="", help="append commands here")
    parser.add_argument("--seconds", type=float, default=0.0,
                        help="run for N seconds instead of until interrupted")
    args = parser.parse_args()

    global LOG_PATH
    LOG_PATH = Path(args.log) if args.log else None
    ready = Path(args.ready) if args.ready else None

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="steward-radio-bridge")
    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=5)
    try:
        client.connect(args.host, args.port, keepalive=30)
    except (OSError, ValueError) as exc:
        print(f"no broker at {args.host}:{args.port}: {exc}", file=sys.stderr)
        return 2

    client.loop_start()
    # Ready means "connected and the retained states are out", not "process up".
    deadline = time.time() + 20
    while time.time() < deadline and not client.is_connected():
        time.sleep(0.1)
    if not client.is_connected():
        print(f"broker at {args.host}:{args.port} did not complete a connect", file=sys.stderr)
        return 2
    time.sleep(0.5)
    if ready:
        ready.write_text("ready\n", encoding="utf-8")
    log("ready", None)

    stopping = {"value": False}

    def _stop(_signum, _frame) -> None:
        stopping["value"] = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    started = time.time()
    while not stopping["value"]:
        if args.seconds and time.time() - started > args.seconds:
            break
        time.sleep(0.2)

    client.publish(f"{BASE}/bridge/state", "offline", qos=1, retain=True)
    client.loop_stop()
    client.disconnect()
    log("stopped", None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
