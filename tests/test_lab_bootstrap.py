"""The lab bootstrap must recognise a hub that is *waiting to be onboarded*.

A fresh Home Assistant answers ``GET /auth/providers`` with HTTP 400 and
``message_code: "onboarding_required"`` until the owner account exists. A
readiness check that insists on 200 there hangs on exactly the instance the
script exists to set up — which cost two CI runs before it was spotted.
"""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import ha_bootstrap


class _Hub(BaseHTTPRequestHandler):
    mode = "onboarding"

    def do_GET(self):
        if self.path != "/auth/providers":
            body, status = b"ok", 200
        elif self.mode == "onboarding":
            body = json.dumps({
                "message": "Onboarding not finished",
                "message_code": "onboarding_required",
            }).encode()
            status = 400
        elif self.mode == "onboarding_old":
            # Builds that send only the human-readable message.
            body = json.dumps({"message": "Onboarding not finished"}).encode()
            status = 400
        elif self.mode == "forbidden":
            body, status = json.dumps({"message": "Forbidden"}).encode(), 403
        else:
            body, status = b'[{"name": "Local", "id": null}]', 200
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # keep pytest output clean
        pass


@pytest.fixture
def hub():
    server = HTTPServer(("127.0.0.1", 0), _Hub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()


def test_fresh_hub_counts_as_ready(hub):
    _Hub.mode = "onboarding"
    base = f"http://127.0.0.1:{hub.server_port}"
    assert ha_bootstrap.wait_for_home_assistant(base, timeout=5) is True


def test_onboarded_hub_counts_as_ready(hub):
    _Hub.mode = "onboarded"
    base = f"http://127.0.0.1:{hub.server_port}"
    assert ha_bootstrap.wait_for_home_assistant(base, timeout=5) is True


def test_older_builds_message_only_body_is_ready(hub):
    _Hub.mode = "onboarding_old"
    base = f"http://127.0.0.1:{hub.server_port}"
    assert ha_bootstrap.wait_for_home_assistant(base, timeout=5) is True


def test_other_error_is_not_mistaken_for_ready():
    assert ha_bootstrap._is_ready(403, {"message": "Forbidden"}) is False
    assert ha_bootstrap._is_ready(500, {"message": "onboarding"}) is False


def test_nothing_listening_is_not_ready():
    # Port 1 is reserved and never served, so this exercises the timeout path.
    assert ha_bootstrap.wait_for_home_assistant("http://127.0.0.1:1", timeout=1) is False
