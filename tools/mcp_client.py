"""A tiny synchronous MCP client, for tests and release checks.

Steward ships three stdio MCP servers; the only honest way to know they work is
to speak the protocol to them. This is deliberately small — initialize, list
tools, call a tool — using the same framing a real client uses.

Used by `tools/smoke.py` (no daemon needed for `tools()`) and by
`tests/integration/test_real_stack.py` (a real tool call through a real daemon).
"""

from __future__ import annotations

import contextlib
import json
import os
import select
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PROTOCOL_VERSION = "2024-11-05"


class MCPError(RuntimeError):
    pass


class MCPClient:
    """One stdio MCP server, one conversation."""

    def __init__(self, module: str, *, env: dict[str, str] | None = None,
                 timeout: float = 30.0, cwd: str | Path | None = None) -> None:
        self.module = module
        self.timeout = timeout
        self._next_id = 0
        self._process = subprocess.Popen(
            [sys.executable, "-m", module],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(cwd or REPO),
            env={**os.environ, **(env or {})},
        )

    # -- transport ---------------------------------------------------------
    def _send(self, message: dict) -> None:
        assert self._process.stdin is not None
        self._process.stdin.write((json.dumps(message) + "\n").encode())
        self._process.stdin.flush()

    def _read(self, deadline: float) -> dict | None:
        assert self._process.stdout is not None
        while time.time() < deadline:
            ready, _, _ = select.select(
                [self._process.stdout], [], [], max(0.0, deadline - time.time())
            )
            if not ready:
                return None
            line = self._process.stdout.readline()
            if not line:
                return None
            line = line.strip()
            if line.startswith(b"{"):
                try:
                    return json.loads(line)
                except ValueError:
                    continue
        return None

    # -- protocol ----------------------------------------------------------
    def start(self) -> MCPClient:
        self._next_id += 1
        self._send({
            "jsonrpc": "2.0",
            "id": self._next_id,
            "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "steward-client", "version": "1"},
            },
        })
        response = self._read(time.time() + self.timeout)
        if not response or "result" not in response:
            raise MCPError(f"{self.module} failed to initialize: {response}")
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self

    def request(self, method: str, params: dict | None = None,
                timeout: float | None = None) -> dict:
        self._next_id += 1
        request_id = self._next_id
        message = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        self._send(message)
        deadline = time.time() + (timeout or self.timeout)
        while True:
            response = self._read(deadline)
            if response is None:
                raise MCPError(f"{self.module}: no answer to {method}")
            if response.get("id") != request_id:
                continue
            if "error" in response:
                raise MCPError(f"{self.module}: {method} failed: {response['error']}")
            return response.get("result") or {}

    def tools(self) -> list[str]:
        result = self.request("tools/list")
        return [str(tool.get("name")) for tool in result.get("tools") or []
                if tool.get("name")]

    def call(self, name: str, arguments: dict | None = None) -> dict:
        """Call a tool and return its payload as a dict."""
        result = self.request("tools/call", {"name": name, "arguments": arguments or {}})
        if isinstance(result.get("structuredContent"), dict):
            return result["structuredContent"]
        for block in result.get("content") or []:
            if block.get("type") == "text":
                try:
                    return json.loads(block.get("text") or "{}")
                except ValueError:
                    return {"text": block.get("text")}
        return result

    # -- lifecycle ---------------------------------------------------------
    def close(self) -> None:
        try:
            if self._process.stdin:
                self._process.stdin.close()
        except OSError:
            pass
        try:
            self._process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._process.kill()
        finally:
            for stream in (self._process.stdout, self._process.stderr):
                with contextlib.suppress(OSError):
                    if stream:
                        stream.close()

    def stderr(self) -> str:
        if not self._process.stderr:
            return ""
        try:
            return self._process.stderr.read().decode(errors="replace")[-2000:]
        except (OSError, ValueError):
            return ""


@contextlib.contextmanager
def mcp_session(module: str, *, env: dict[str, str] | None = None,
                timeout: float = 30.0) -> Iterator[MCPClient]:
    client = MCPClient(module, env=env, timeout=timeout)
    try:
        yield client.start()
    finally:
        client.close()
