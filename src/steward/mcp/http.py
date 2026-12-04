"""Serve Steward's MCP tools over Streamable HTTP.

Hermes starts a stdio server by running a *command* — but inside the
``nousresearch/hermes-agent`` container there is no Steward package, so
``python -m steward.mcp.identity`` cannot start there and the agent comes up
with three failed servers and no tools. Pointing Hermes at an HTTP endpoint
instead removes the interpreter from the picture: the daemon already serves the
tools, so any agent — in a container, on another machine, on a different Python
— connects with one URL and one token.

The endpoint is mounted next to the JSON API on the same loopback port:

    http://127.0.0.1:8790/mcp/identity/    who_is_here, person_profile, …
    http://127.0.0.1:8790/mcp/home/        home_status, set_device, run_scene
    http://127.0.0.1:8790/mcp/desktop/     open_service_as, focus_window, …

Stdio keeps working unchanged: this is a second way to reach the same tools,
not a replacement, so a host install with no Docker needs nothing new.
"""

from __future__ import annotations

import contextlib
import hmac
import os
from typing import Any

from steward.mcp import desktop, home, identity

#: URL path -> the module whose ``mcp`` object holds that server's tools.
SERVERS: dict[str, Any] = {
    "identity": identity.mcp,
    "home": home.mcp,
    "desktop": desktop.mcp,
}

#: ``STEWARD_MCP_HTTP=0`` turns the endpoints off; they are on by default
#: because they cost nothing until an agent connects.
ENABLED_ENV = "STEWARD_MCP_HTTP"


def enabled() -> bool:
    return os.environ.get(ENABLED_ENV, "1") not in ("0", "false", "no")


class _RequireToken:
    """The same bearer check as ``/v1/*``, applied to the MCP routes.

    Hermes sends the profile's ``STEWARD_TOKEN`` in an ``Authorization``
    header, so the mounted servers are not a way around the daemon's auth.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        expected = os.environ.get("STEWARD_TOKEN", "")
        headers = dict(scope.get("headers") or [])
        raw = headers.get(b"authorization", b"").decode("latin-1")
        supplied = raw.removeprefix("Bearer ").strip()
        if expected and hmac.compare_digest(supplied, expected):
            await self.app(scope, receive, send)
            return
        if not expected and os.environ.get("STEWARD_ALLOW_NO_AUTH") == "1":
            await self.app(scope, receive, send)
            return
        from starlette.responses import JSONResponse

        if not expected:
            response = JSONResponse(
                {"error": "STEWARD_TOKEN is not set; run `steward init`"},
                status_code=503,
            )
        else:
            response = JSONResponse({"error": "invalid token"}, status_code=401)
        await response(scope, receive, send)


class Transport:
    """The three servers as ASGI apps, plus the lifespan they need.

    A FastMCP app holds a session manager that only runs inside its own
    lifespan. FastAPI does not enter a mounted app's lifespan, so the daemon's
    lifespan enters each one explicitly; skipping that leaves every request
    hanging on a session manager that was never started.
    """

    def __init__(self) -> None:
        self.apps: dict[str, Any] = {}
        self.error = ""
        self._stack: contextlib.AsyncExitStack | None = None

    def build(self) -> Transport:
        if not enabled():
            return self
        for name, server in SERVERS.items():
            builder = getattr(server, "streamable_http_app", None)
            if builder is None:  # older MCP SDK: no HTTP transport at all
                self.error = (
                    "this MCP SDK has no streamable HTTP transport; "
                    "upgrade `mcp` or keep the stdio servers"
                )
                self.apps.clear()
                return self
            # Path "/" so the mount itself is the endpoint: /mcp/<name>/
            self.apps[name] = builder(streamable_http_path="/", host="127.0.0.1")
        return self

    def mount(self, app: Any) -> None:
        for name, sub in self.apps.items():
            app.mount(f"/mcp/{name}", _RequireToken(sub))

    @contextlib.asynccontextmanager
    async def lifespan(self):
        stack = contextlib.AsyncExitStack()
        try:
            for sub in self.apps.values():
                await stack.enter_async_context(sub.router.lifespan_context(sub))
            self._stack = stack
            yield
        finally:
            self._stack = None
            await stack.aclose()


def build() -> Transport:
    """The transport to mount, or an empty one when it is off or unavailable."""
    try:
        return Transport().build()
    except Exception as exc:  # noqa: BLE001 - a broken MCP extra must not stop the daemon
        failed = Transport()
        failed.error = f"HTTP MCP transport unavailable: {exc}"
        return failed
