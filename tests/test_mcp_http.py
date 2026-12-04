"""The agent's half of the wiring: the tools over HTTP, with the daemon's token.

A container install has no Steward package inside the Hermes image, so the stdio
servers cannot start there. These tests boot the real daemon app and speak the
MCP handshake to ``/mcp/<server>/`` the way Hermes does — without one, the
installer would report success while the agent had 0 tools.
"""

from __future__ import annotations

import json
import threading
import time

import httpx
import pytest

uvicorn = pytest.importorskip("uvicorn")


def _parse(text: str, content_type: str) -> dict:
    """A Streamable HTTP answer is either JSON or one SSE ``data:`` line."""
    if "text/event-stream" in content_type:
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("data:"):
                return json.loads(line[len("data:"):].strip())
        raise AssertionError(f"no SSE data line in {text[:200]!r}")
    return json.loads(text)


@pytest.fixture
def daemon(config, tmp_path, monkeypatch):
    """The real app on a real socket, because the MCP client speaks HTTP."""
    from steward.server import create_app

    monkeypatch.setenv("STEWARD_TOKEN", "http-token")
    app = create_app(config, str(tmp_path / "steward.db"))
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 20
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    if not server.started:  # pragma: no cover - a failed bind is the finding
        raise AssertionError("the daemon app did not start")
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def _initialize(base: str, server: str = "identity", token: str = "") -> httpx.Response:
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "steward-test", "version": "1"},
        },
    }
    headers = {"Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.post(f"{base}/mcp/{server}/", json=body, headers=headers, timeout=10)


def test_the_endpoint_needs_the_token(daemon):
    """An agent without the token must be refused, not tolerated."""
    response = _initialize(daemon)
    assert response.status_code == 401


def test_every_server_answers_the_handshake_with_the_token(daemon):
    for name in ("identity", "home", "desktop"):
        response = _initialize(daemon, name, "http-token")
        payload = _parse(response.text, response.headers.get("content-type", ""))
        assert "error" not in payload, (name, response.status_code, response.text[:300])
        assert payload["result"]["serverInfo"]["name"] == f"steward-{name}"


def test_the_tools_are_listed_over_http(daemon):
    """The handshake alone is not the wiring; the tools have to be there."""
    url = f"{daemon}/mcp/identity/"
    headers = {
        "Accept": "application/json, text/event-stream",
        "Authorization": "Bearer http-token",
    }
    message = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "steward-test", "version": "1"},
        },
    }
    started = httpx.post(url, json=message, headers=headers, timeout=10)
    session = started.headers.get("mcp-session-id", "")
    if session:
        headers["mcp-session-id"] = session
    httpx.post(url, json={"jsonrpc": "2.0", "method": "notifications/initialized"},
               headers=headers, timeout=10)
    listed = httpx.post(
        url, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        headers=headers, timeout=10,
    )

    payload = _parse(listed.text, listed.headers.get("content-type", ""))
    names = {tool.get("name") for tool in (payload.get("result") or {}).get("tools") or []}
    assert "who_is_here" in names
