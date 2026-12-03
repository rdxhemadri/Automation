"""Native Hermes plugin tools.

Why a plugin at all when Steward already ships MCP servers? Two reasons:

1. It works even if a customer's Hermes build has MCP disabled.
2. The plugin can register **hooks**, which is how Steward sees tool calls
   Hermes makes natively (``terminal``, ``write_file``) and can veto the few
   patterns that must never run on someone's laptop.

Uses only the standard library so it cannot break a Hermes environment.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

DAEMON = os.environ.get("STEWARD_URL", "http://127.0.0.1:8790").rstrip("/")
TIMEOUT = 30.0


def _request(path: str, payload: dict | None = None) -> dict:
    token = os.environ.get("STEWARD_TOKEN", "")
    if not token:
        return {"ok": False, "error": "STEWARD_TOKEN is not set in this Hermes profile's .env"}
    data = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(
        f"{DAEMON}{path}",
        data=data,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST" if data else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        return {"ok": False, "error": f"HTTP {exc.code}: {exc.read()[:300].decode(errors='replace')}"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"cannot reach Steward at {DAEMON}: {exc}"}


def steward_who(**_: object) -> str:
    """Return who Steward believes is present, with confidence and context."""
    return json.dumps(_request("/v1/identity"), ensure_ascii=False)


def steward_person(person_id: str = "", **_: object) -> str:
    """Return one person's profile (apps, accounts, browser profiles)."""
    query = f"?person={urllib.parse.quote(person_id)}" if person_id else ""
    return json.dumps(_request(f"/v1/people{query}"), ensure_ascii=False)


def steward_act(action: str, args: dict | None = None, **_: object) -> str:
    """Perform an authorised action through the Steward daemon."""
    return json.dumps(
        _request("/v1/actions", {"action": action, "args": args or {}}),
        ensure_ascii=False,
    )
