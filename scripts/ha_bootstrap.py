"""Bootstrap a fresh Home Assistant container without a browser.

A new Home Assistant instance sits in onboarding: the first visitor picks the
owner account. That is fine for a human and useless for CI. This script does
exactly what the onboarding UI does, over the same public endpoints:

1. ``POST /api/onboarding/users``  — create the owner, get an ``auth_code``.
2. ``POST /api/onboarding/core_config`` — finish the wizard so HA stops nagging.
3. ``POST /auth/token``            — exchange the code for an access token.
4. WebSocket ``auth/long_lived_access_token`` — mint the token Steward needs.

Prints shell assignments, so it composes:

    eval "$(python scripts/ha_bootstrap.py --base-url http://127.0.0.1:8123)"

Exit codes: 0 on success, 2 if HA never became reachable, 3 if onboarding or the
token step failed (with the server's own message on stderr).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

OWNER_NAME = "Steward Lab"
USERNAME = "steward"
PASSWORD = "steward-lab-password"


def request(base: str, path: str, *, token: str | None = None, payload: dict | None = None,
            form: dict | None = None, timeout: float = 15.0) -> tuple[int, dict]:
    url = base.rstrip("/") + path
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
    elif form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=data, headers=headers,
                                 method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            body = response.read().decode() or "{}"
            return response.status, _json(body)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode() or "{}"
        return exc.code, _json(body)


def _json(body: str) -> dict:
    try:
        parsed = json.loads(body)
    except ValueError:
        return {"raw": body[:400]}
    return parsed if isinstance(parsed, dict) else {"value": parsed}


def _is_ready(status: int, body: dict) -> bool:
    """Is this the answer of a hub that is up, whether onboarded or not?"""
    if status == 200:
        return True
    if status != 400:
        return False
    # Home Assistant 2026.x: 400 with message_code "onboarding_required". Older
    # builds sent the same condition with only a human-readable message, so the
    # wording is checked too rather than depending on one build's field.
    if body.get("message_code") == "onboarding_required":
        return True
    return "onboarding" in str(body.get("message", "")).lower()


def wait_for_home_assistant(base: str, timeout: float = 180.0) -> bool:
    """Wait for a hub that is up — onboarding finished or not.

    A fresh instance answers ``/auth/providers`` with HTTP 400
    (``onboarding_required``). Waiting for a 200 there would spin until the
    timeout on a hub that is ready to onboard, which is exactly the hub this
    script exists for.
    """
    global _LAST_PROBE
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            status, body = request(base, "/auth/providers", timeout=5.0)
            _LAST_PROBE = f"HTTP {status} {body}"
            if _is_ready(status, body):
                return True
        except (urllib.error.URLError, OSError) as exc:
            _LAST_PROBE = f"{type(exc).__name__}: {exc}"
        time.sleep(2.0)
    return False


# What the last readiness probe saw. Printed when the wait times out, so the
# failure says "403 Forbidden" or "connection refused" instead of "no answer".
_LAST_PROBE = "no attempt made"


def onboard(base: str) -> str:
    """Create the owner and return an access token (long-lived if possible)."""
    # HA auto-registers the origin it was first reached on as a client; using
    # the actual base keeps this working when the lab is on a non-default port.
    client_id = base.rstrip("/") + "/"
    status, body = request(base, "/api/onboarding/users", payload={
        "client_id": client_id,
        "name": OWNER_NAME,
        "username": USERNAME,
        "password": PASSWORD,
        "language": "en",
    })
    if status not in (200, 403):  # 403 = already onboarded, which is fine
        raise SystemExit(f"onboarding failed: HTTP {status} {body}")

    auth_code = body.get("auth_code")
    if not auth_code:
        # Already onboarded earlier: log in like the UI would.
        auth_code = _login_for_code(base, client_id)

    request(base, "/api/onboarding/core_config", payload={})

    access_token = _access_token(base, auth_code, client_id)
    long_lived = _long_lived_token(base, access_token)
    return long_lived or access_token


def _login_for_code(base: str, client_id: str) -> str:
    status, body = request(base, "/auth/login_flow", payload={
        "client_id": client_id,
        "handler": ["homeassistant", None],
        "redirect_uri": client_id,
    })
    flow_id = body.get("flow_id")
    if not flow_id:
        raise SystemExit(f"could not start a login flow: HTTP {status} {body}")
    status, body = request(base, f"/auth/login_flow/{flow_id}", payload={
        "client_id": client_id,
        "username": USERNAME,
        "password": PASSWORD,
    })
    code = body.get("result")
    if not code:
        raise SystemExit(f"login failed: HTTP {status} {body}")
    return str(code)


def _access_token(base: str, code: str, client_id: str) -> str:
    # Some builds return a usable access token directly; prefer it when it works.
    status, _ = request(base, "/api/", token=code, timeout=10.0)
    if status == 200:
        return code
    status, body = request(base, "/auth/token", form={
        "grant_type": "authorization_code",
        "code": code,
        "client_id": client_id,
    })
    token = body.get("access_token")
    if status != 200 or not token:
        raise SystemExit(f"token exchange failed: HTTP {status} {body}")
    return str(token)


def _long_lived_token(base: str, access_token: str) -> str | None:
    """Mint a non-expiring token over the WebSocket API, if we can reach it.

    Falls back to the short-lived access token (30 minutes), which is plenty for
    a CI job. ``pip install -e ".[lab]"`` adds the websockets client.
    """
    try:
        from websockets.sync.client import connect  # type: ignore
    except ImportError:
        return None

    ws_url = base.replace("http://", "ws://").replace("https://", "wss://").rstrip("/")
    try:
        with connect(f"{ws_url}/api/websocket", open_timeout=15, close_timeout=5) as ws:
            hello = json.loads(ws.recv(timeout=15))
            if hello.get("type") != "auth_required":
                return None
            ws.send(json.dumps({"type": "auth", "access_token": access_token}))
            if json.loads(ws.recv(timeout=15)).get("type") != "auth_ok":
                return None
            ws.send(json.dumps({
                "id": 11,
                "type": "auth/long_lived_access_token",
                "client_name": "Steward Lab",
                "lifespan": 30,
            }))
            while True:
                message = json.loads(ws.recv(timeout=20))
                if message.get("id") == 11:
                    return str(message["result"]) if message.get("success") else None
    except (OSError, ValueError, KeyError) as exc:
        print(f"note: long-lived token unavailable ({exc}); using a session token",
              file=sys.stderr)
        return None


def configure_mqtt(base: str, token: str, broker: str, port: int = 1883) -> str:
    """Add a broker through the config-entry API.

    Home Assistant removed YAML setup for MQTT (a ``mqtt:`` block now fails with
    "'broker' is an invalid option"), so the hub is configured the way the UI
    configures it: start the flow, submit the broker, let it create the entry.
    Then discovery works, which is how a real zigbee2mqtt install appears.
    """
    status, body = request(base, "/api/config/config_entries/flow", token=token,
                           payload={"handler": "mqtt"})
    if status != 200 or not body.get("flow_id"):
        return f"could not start the flow: HTTP {status} {json.dumps(body)[:200]}"
    flow = body["flow_id"]
    # Home Assistant's broker step has a required *section* (other_settings:
    # transport, certificate mode, client certificate). Sending only
    # broker/port fails with "required key not provided", which is exactly what
    # the first two runs of this did.
    payload = schema_payload(body.get("data_schema") or [])
    payload["broker"] = broker
    payload["port"] = port
    # The flow has as many steps as this build wants (broker, then
    # ``other_settings``, which asks about discovery). Each step publishes its
    # own schema, so answer it from the schema instead of guessing: required
    # fields without a default get a type-appropriate value, everything with a
    # default keeps it.
    for _ in range(6):
        status, body = request(base, f"/api/config/config_entries/flow/{flow}",
                               token=token, payload=payload)
        kind = body.get("type")
        if kind == "create_entry":
            return "created"
        if kind == "abort":
            reason = body.get("reason")
            return ("already configured" if reason == "single_instance_allowed"
                    else f"aborted: {reason}")
        if kind != "form":
            return f"unexpected answer: HTTP {status} {json.dumps(body)[:300]}"
        if body.get("errors"):
            return (f"step {body.get('step_id')} rejected the values: "
                    f"{json.dumps(body['errors'])[:200]}")
        payload = schema_payload(body.get("data_schema") or [])
    return "the config flow would not settle"


# The lab's answers to the broker step's advanced section. Home Assistant
# publishes the section as nested JSON but does not always publish the option
# values, and a rejected value reads as "value must be one of ['auto','custom',
# 'off'] at 'other_settings.set_ca_cert'" — which cost two runs to read.
SET_CA_CERT = "set_ca_cert"
CHOSEN = {
    SET_CA_CERT: "off",        # plaintext broker on a private compose network
    "transport": "tcp",
    "set_client_cert": False,
}


def schema_payload(schema: list) -> dict:
    """Turn a flow's ``data_schema`` into a submit payload.

    Home Assistant publishes each step's schema as JSON; sending the defaults
    back is what the UI does when the operator presses Submit without editing.
    Sections are always included (the broker step's ``other_settings`` is a
    required section) and recursed into, because leaving one out is the
    difference between "configured" and "required key not provided".
    """
    payload: dict = {}
    for field in schema:
        if not isinstance(field, dict) or not field.get("name"):
            continue
        name = field["name"]
        if name in CHOSEN:
            payload[name] = CHOSEN[name]
            continue
        nested = field.get("schema")
        if isinstance(nested, list):
            payload[name] = schema_payload(nested)
            continue
        if "default" in field:
            payload[name] = field["default"]
            continue
        if field.get("optional"):
            continue
        kind = field.get("type")
        options = field.get("options") or []
        if kind == "boolean":
            # False, not True: "do I want client certificates?" defaults to no.
            payload[name] = False
        elif kind in ("integer", "float"):
            payload[name] = 0
        elif options:
            first = options[0]
            payload[name] = first.get("value") if isinstance(first, dict) else first
        else:
            payload[name] = ""
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap a headless Home Assistant")
    parser.add_argument("--base-url", default="http://127.0.0.1:8123")
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--quiet", action="store_true", help="print only HA_URL/HA_TOKEN")
    parser.add_argument("--mqtt-broker", default="",
                        help="also add this MQTT broker as a config entry (e.g. mosquitto)")
    parser.add_argument("--mqtt-port", type=int, default=1883)
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    if not wait_for_home_assistant(base, args.timeout):
        print(f"Home Assistant was not ready at {base} after {args.timeout:.0f}s.\n"
              f"last probe: {_LAST_PROBE}", file=sys.stderr)
        return 2

    token = onboard(base)
    if not args.quiet:
        print(f"# Home Assistant ready at {base}", file=sys.stderr)
    if args.mqtt_broker:
        result = configure_mqtt(base, token, args.mqtt_broker, args.mqtt_port)
        print(f"# mqtt broker {args.mqtt_broker}:{args.mqtt_port}: {result}", file=sys.stderr)
        if result not in ("created", "already configured"):
            # The radio path is optional for the rest of the lab, but a silent
            # half-configured hub is worse than a loud note.
            print("# warning: MQTT is not configured; radio-path tests will skip",
                  file=sys.stderr)
    print(f"export HA_URL={base}")
    print(f"export HA_TOKEN={token}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
