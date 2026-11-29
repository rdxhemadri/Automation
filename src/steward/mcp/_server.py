"""MCP plumbing shared by Steward's servers.

The official Python SDK renamed its high-level server class between v1
(``mcp.server.fastmcp.FastMCP``) and v2 (``mcp.server.MCPServer``). Hermes
accepts stdio MCP servers from either era, so Steward supports both and picks
whichever is installed.
"""

from __future__ import annotations

import os
from typing import Any

DAEMON_URL = os.environ.get("STEWARD_URL", "http://127.0.0.1:8790").rstrip("/")
DAEMON_TOKEN = os.environ.get("STEWARD_TOKEN", "")


def make_server(name: str):
    try:  # MCP Python SDK v2+
        from mcp.server import MCPServer  # type: ignore

        return MCPServer(name)
    except Exception:  # noqa: BLE001 — fall through to v1 layout
        try:
            from mcp.server.fastmcp import FastMCP  # type: ignore

            return FastMCP(name)
        except Exception as exc:
            raise SystemExit(
                "The MCP Python SDK is not installed. Run `pip install -e .` "
                "inside the Steward environment, or point Hermes at the server "
                "with `command: python` and the same interpreter."
            ) from exc


def run_server(server) -> None:
    try:
        server.run(transport="stdio")
    except TypeError:  # older builds default to stdio already
        server.run()


def _client():
    import httpx

    if not DAEMON_TOKEN:
        raise RuntimeError(
            "STEWARD_TOKEN is not set. Run `steward init`, or copy the token from "
            "the Steward .env into this MCP server's env block."
        )
    return httpx.Client(
        base_url=DAEMON_URL,
        timeout=60.0,
        headers={"Authorization": f"Bearer {DAEMON_TOKEN}"},
    )


def act(action: str, **args: Any) -> dict:
    """Ask the daemon to run (and authorise) an action.

    The MCP server never touches a device itself, and never passes
    ``confirmed=True``: confirmation is a human act that happens in the UI or
    the daemon's confirmation endpoint.
    """
    try:
        with _client() as client:
            response = client.post("/v1/actions", json={"action": action, "args": args})
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "error": f"cannot reach the Steward daemon at {DAEMON_URL}: {exc}",
            "hint": "start it with `steward run`",
        }
    if response.status_code == 401:
        return {"ok": False, "error": "STEWARD_TOKEN rejected by the daemon"}
    try:
        return response.json()
    except ValueError:
        return {"ok": False, "error": f"daemon returned HTTP {response.status_code}"}


def get(path: str, **params: Any) -> dict:
    try:
        with _client() as client:
            response = client.get(path, params=params or None)
            return response.json()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"cannot reach the Steward daemon: {exc}"}
