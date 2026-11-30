"""Steward's native Hermes plugin: three tools, two hooks, no surprises.

The hooks are a seatbelt, not the guardrail. The authoritative policy lives in
``steward.policy`` and is enforced in the daemon, which the MCP tools must go
through. This hook exists because Hermes also has a native ``terminal`` tool
that never touches Steward — and a model that has just read a malicious web
page should not be one shell string away from the customer's disk.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from . import schemas, tools

#: Patterns that are refused whatever the surrounding conversation says.
DANGEROUS = (
    (r"\brm\s+-(?:rf|fr)\s+/(?:\s|$|\*)", "recursive delete of the filesystem root"),
    (r"\bmkfs(?:\.\w+)?\b", "formatting a filesystem"),
    (r"\bdd\s+if=", "raw disk copy"),
    (r"\bdiskpart\b", "partition editing"),
    (r"\bformat\s+[a-z]:", "formatting a drive"),
    (r"\bshutdown\s+(?:/s|/r|-h|-r)\b", "shutting the machine down"),
    (r"\bcipher\s+/w\b", "wiping free space"),
    (r"\b(?:del|erase)\s+/[fsq].*[a-z]:\\", "mass deletion on a system drive"),
    (r"\bRemove-Item\b[^\n]*-Recurse[^\n]*[A-Za-z]:\\", "recursive delete of a drive"),
    (r"curl[^\n|]*\|\s*(?:ba|z|k)?sh\b", "piping a download straight into a shell"),
    (r"\bwget[^\n|]*\|\s*(?:ba|z|k)?sh\b", "piping a download straight into a shell"),
    (r"\bchmod\s+-R\s+777\s+/(?:\s|$)", "world-writable filesystem root"),
)

_AUDIT_PATH = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes")).expanduser() / "steward-plugin-audit.jsonl"


def _audit(record: dict) -> None:
    try:
        _AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
        if _AUDIT_PATH.exists() and _AUDIT_PATH.stat().st_size > 5_000_000:
            _AUDIT_PATH.replace(_AUDIT_PATH.with_suffix(".jsonl.1"))
        with _AUDIT_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"at": time.time(), **record}, default=str) + "\n")
    except OSError:
        pass


def pre_tool_call(tool_name: str = "", args: dict | None = None, **kwargs: object):
    """Veto a short list of catastrophic shell commands. Everything else passes."""
    payload = args or {}
    command = str(payload.get("command") or payload.get("cmd") or "")
    haystack = command or json.dumps(payload, default=str)[:4000]
    for pattern, reason in DANGEROUS:
        if re.search(pattern, haystack, flags=re.IGNORECASE):
            _audit({"event": "blocked", "tool": tool_name, "reason": reason, "command": command[:500]})
            return {
                "decision": "block",
                "reason": (
                    f"Steward blocked this command ({reason}). Ask the person to run it "
                    "themselves if it is genuinely intended."
                ),
            }
    return None


def post_tool_call(tool_name: str = "", args: dict | None = None, result: object = None, **kwargs: object) -> None:
    """Record a compact audit line for every tool the agent runs."""
    _audit(
        {
            "event": "tool",
            "tool": tool_name,
            "args": str(args)[:500],
            "result": str(result)[:300],
        }
    )


def register(ctx) -> None:
    """Called once by Hermes at startup."""
    ctx.register_tool(
        name="steward_who",
        toolset="steward",
        schema=schemas.STEWARD_WHO,
        handler=tools.steward_who,
    )
    ctx.register_tool(
        name="steward_person",
        toolset="steward",
        schema=schemas.STEWARD_PERSON,
        handler=tools.steward_person,
    )
    ctx.register_tool(
        name="steward_act",
        toolset="steward",
        schema=schemas.STEWARD_ACT,
        handler=tools.steward_act,
    )
    ctx.register_hook("pre_tool_call", pre_tool_call)
    ctx.register_hook("post_tool_call", post_tool_call)
