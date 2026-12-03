"""A week of "what it would have done".

Go-live used to be a leap: the only way to learn how Steward behaves in a real
house was to turn it on and watch. Shadow mode authorises every request exactly
as it normally would — same identity gate, same policy, same quiet hours — and
records the verdict without executing anything.

The executor writes ``outcome="shadow"`` rows with the action it *would* have
taken. This module turns those rows into the document a client signs before
go-live, including the uncomfortable part: the refusals and the confirmations
they did not expect.

    steward shadow --minutes 60          # observe for an hour, then report
    steward shadow --report --days 7     # report on what was already observed
"""

from __future__ import annotations

import json
import time
from typing import Any

from steward import db

#: Outcomes that mean "the chain reached a decision".
REFUSAL_OUTCOMES = ("denied", "needs_identity", "error")


def report(conn, *, since: float, until: float | None = None) -> dict[str, Any]:
    until = time.time() if until is None else until
    rows = db.audit_rows_since(conn, since, until)

    would_run: list[dict[str, Any]] = []
    would_ask: list[dict[str, Any]] = []
    refused: list[dict[str, Any]] = []
    for row in rows:
        detail = _detail(row)
        entry = {
            "at": row["at"],
            "person": row["person"],
            "action": row["action"],
            "risk": row["risk"],
            "reason": detail.get("reason", ""),
        }
        if row["outcome"] == "shadow":
            would_run.append(entry)
        elif row["outcome"] == "needs_identity" or (
            row["outcome"] == "denied" and "confirmation" in entry["reason"]
        ):
            would_ask.append(entry)
        elif row["outcome"] in REFUSAL_OUTCOMES:
            refused.append(entry)

    by_action: dict[str, dict[str, int]] = {}
    for bucket, name in ((would_run, "would_run"), (would_ask, "would_ask"),
                         (refused, "refused")):
        for entry in bucket:
            slot = by_action.setdefault(entry["action"], {"would_run": 0, "would_ask": 0, "refused": 0})
            slot[name] += 1

    return {
        "window": {"since": since, "until": until, "hours": round((until - since) / 3600, 2)},
        "observed": len(rows),
        "would_run": len(would_run),
        "would_ask": len(would_ask),
        "refused": len(refused),
        "by_action": dict(sorted(by_action.items())),
        "run_examples": would_run[:20],
        "ask_examples": would_ask[:20],
        "refused_examples": refused[:20],
        "clean": not would_ask and not refused,
    }


def _detail(row: dict[str, Any]) -> dict[str, Any]:
    detail = row.get("detail")
    if isinstance(detail, dict):
        return detail
    try:
        loaded = json.loads(detail or "{}")
        return loaded if isinstance(loaded, dict) else {}
    except ValueError:
        return {}


def render(data: dict[str, Any]) -> str:
    lines = [
        "# Shadow report — what Steward would have done",
        "",
        (f"Window: {data['window']['hours']:.1f} hours · "
        f"{data['observed']} requests observed · nothing was executed"),
        "",
        "| Would have… | Count |",
        "|---|---|",
        f"| Run without asking | {data['would_run']} |",
        f"| Asked for confirmation | {data['would_ask']} |",
        f"| Refused outright | {data['refused']} |",
        "",
    ]
    if data["by_action"]:
        lines += ["## By action", "", "| Action | Run | Ask | Refused |", "|---|---|---|---|"]
        for action, counts in data["by_action"].items():
            lines.append(
                f"| `{action}` | {counts['would_run']} | {counts['would_ask']} | "
                f"{counts['refused']} |"
            )
        lines.append("")

    if data["ask_examples"]:
        lines += ["## It would have stopped and asked", ""]
        for entry in data["ask_examples"]:
            stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry["at"]))
            lines.append(
                f"- {stamp} · `{entry['action']}` for {entry['person'] or 'unknown'} — "
                f"{entry['reason']}"
            )
        lines.append("")

    if data["refused_examples"]:
        lines += ["## It refused", ""]
        for entry in data["refused_examples"]:
            stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(entry["at"]))
            lines.append(
                f"- {stamp} · `{entry['action']}` for {entry['person'] or 'unknown'} — "
                f"{entry['reason']}"
            )
        lines.append("")

    if data["clean"]:
        lines.append("No unexpected refusals and no confirmations in this window.")
    else:
        lines += [
            "## Sign-off",
            "",
            ("The rows above are the behaviour to expect at go-live. Confirm each "
            "refusal and each confirmation is intended, then enable execution by "
            "restarting without `steward shadow`."),
        ]
    return "\n".join(lines) + "\n"
