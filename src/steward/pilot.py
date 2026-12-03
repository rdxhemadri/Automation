"""The five numbers a client should be quoted.

``docs/RESEARCH.md`` §8 names them: false accepts, time to identify after first
speech, browser-profile switch errors, actions refused vs. carried out, and
model cost per day. Nothing in the product produced them, so every accuracy
claim was an anecdote and every threshold was tuned by feel.

``steward pilot`` reads the same SQLite file the daemon writes and turns it into
one page. It is deliberately honest about sample size: a report over nine
decisions says "insufficient data" instead of printing a percentage that will
not reproduce.

Definitions, stated so a client can argue with them:

* **False accept** — a ``confident`` decision for person A, followed within
  ``correction_window`` seconds by an ``explicit`` signal for person B. That is
  the observable form of "it opened the wrong profile and was corrected".
* **Time to identify** — for each confident decision, the gap between the first
  signal in that person's unbroken burst of evidence and the decision.
* **Profile-switch error rate** — refused or failed ``desktop.switch_account``
  attempts over all of them, from the audit table.
* **Refused vs. carried out** — every audit row, by outcome.
* **Cost per day** — from the model ledger, with the month's projection.
"""

from __future__ import annotations

import statistics
import time
from typing import Any

from steward import db
from steward import ledger as ledger_module

#: How long after a confident call a correction still counts as one.
CORRECTION_WINDOW_S = 300.0

#: Below this many attempts, a rate is a story, not a measurement.
MIN_SAMPLE = 20


def _rate(numerator: int, denominator: int) -> dict[str, Any]:
    if denominator <= 0:
        return {"count": 0, "of": 0, "rate": None, "measured": False}
    return {
        "count": numerator,
        "of": denominator,
        "rate": round(numerator / denominator, 4),
        "measured": denominator >= MIN_SAMPLE,
    }


def collect(config, conn, days: int = 7, now: float | None = None,
            correction_window: float = CORRECTION_WINDOW_S) -> dict[str, Any]:
    now = time.time() if now is None else now
    since = now - max(int(days), 1) * 86400
    signals = db.signals_between(conn, since, now)
    decisions = db.decisions_between(conn, since, now)
    audit = db.audit_rows_since(conn, since, now)
    max_age = float(getattr(config.identity, "max_age_seconds", 900))

    # -- false accepts -----------------------------------------------------
    explicit = [
        s for s in signals if s["kind"] == "explicit" and s["person"]
    ]
    confident = [d for d in decisions if d["decision"] == "confident" and d["person"]]
    corrections = 0
    examples: list[dict[str, Any]] = []
    # One correction is one explicit signal. Counting it once per earlier
    # confident decision would inflate the rate on a quiet installation.
    attributed: set[tuple[float, str]] = set()
    for decision in confident:
        window_end = decision["at"] + correction_window
        for signal in explicit:
            key = (float(signal["at"]), str(signal["person"]))
            if (
                decision["at"] <= signal["at"] <= window_end
                and signal["person"] != decision["person"]
                and signal["score"] >= 0.9
                and key not in attributed
            ):
                attributed.add(key)
                corrections += 1
                if len(examples) < 5:
                    examples.append(
                        {
                            "at": decision["at"],
                            "said": decision["person"],
                            "corrected_to": signal["person"],
                            "seconds_later": round(signal["at"] - decision["at"], 1),
                        }
                    )
                break

    # -- time to identify --------------------------------------------------
    by_person: dict[str, list[dict[str, Any]]] = {}
    for signal in signals:
        if signal["person"]:
            by_person.setdefault(signal["person"], []).append(signal)
    for rows in by_person.values():
        rows.sort(key=lambda r: r["at"])

    latencies: list[float] = []
    for decision in confident:
        rows = by_person.get(decision["person"] or "", [])
        burst_start = decision["at"]
        for row in reversed([r for r in rows if r["at"] <= decision["at"]]):
            # An unbroken burst: a gap larger than the fusion window starts a
            # new arrival, and timing from there would flatter the product.
            if burst_start - row["at"] > max_age:
                break
            burst_start = row["at"]
        latencies.append(max(decision["at"] - burst_start, 0.0))

    # -- profile switches --------------------------------------------------
    switches = [r for r in audit if r["action"] == "desktop.switch_account"]
    switch_errors = [
        r for r in switches
        if r["outcome"] in {"denied", "needs_identity", "error"}
    ]

    # -- refusals vs carried out ------------------------------------------
    outcomes: dict[str, int] = {}
    for row in audit:
        outcomes[row["outcome"]] = outcomes.get(row["outcome"], 0) + 1
    attempted = sum(outcomes.values())
    refused = sum(
        outcomes.get(name, 0) for name in ("denied", "needs_identity", "error")
    )

    # -- cost --------------------------------------------------------------
    cost = ledger_module.summary(conn, days=days, now=now)
    cost_status = ledger_module.status(config, conn, now=now)
    active_days = max(len(cost["per_day"]), 1)

    return {
        "site": config.site.get("name"),
        "window": {"days": days, "since": since, "until": now},
        "identity": {
            "signals": len(signals),
            "by_kind": _count(signals, "kind"),
            "decisions": len(decisions),
            "by_decision": _count(decisions, "decision"),
            "confident_decisions": len(confident),
            "mean_confidence": round(
                statistics.fmean([float(d["confidence"]) for d in confident]), 4
            ) if confident else None,
            "false_accepts": _rate(corrections, len(confident)),
            "false_accept_examples": examples,
            "time_to_identify_s": {
                "median": round(statistics.median(latencies), 1) if latencies else None,
                "p95": round(sorted(latencies)[min(len(latencies) - 1,
                                                   int(0.95 * len(latencies)))], 1)
                if latencies else None,
                "of": len(latencies),
                "measured": len(latencies) >= MIN_SAMPLE,
            },
        },
        "actions": {
            "attempted": attempted,
            "refused": refused,
            "carried_out": outcomes.get("ok", 0) + outcomes.get("shadow", 0),
            "by_outcome": dict(sorted(outcomes.items())),
            "refusal_rate": _rate(refused, attempted),
            "profile_switch_errors": _rate(len(switch_errors), len(switches)),
            "top_refusals": _top_actions(
                [r for r in audit if r["outcome"] in {"denied", "needs_identity"}]
            ),
        },
        "cost": {
            "per_day_usd": round(cost["cost_usd"] / active_days, 3),
            "window_usd": cost["cost_usd"],
            "projected_month_usd": cost["projected_month_usd"],
            "calls": cost["calls"],
            "cap_usd": cost_status["cap_usd"],
            "over_budget": cost_status["over"],
        },
        "samples": {
            "confident_decisions": len(confident),
            "profile_switches": len(switches),
            "actions": attempted,
            "enough_for_a_quote": (
                len(confident) >= MIN_SAMPLE and len(switches) >= 3
            ),
        },
    }


def _count(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in rows:
        value = str(row.get(key))
        out[value] = out.get(value, 0) + 1
    return dict(sorted(out.items()))


def _top_actions(rows: list[dict[str, Any]], limit: int = 5) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["action"]] = counts.get(row["action"], 0) + 1
    ranked = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:limit]
    return [{"action": action, "count": count} for action, count in ranked]


def _pct(rate: dict[str, Any]) -> str:
    if rate.get("rate") is None:
        return "no attempts"
    flag = "" if rate.get("measured") else " *"
    return f"{rate['rate'] * 100:.1f}% ({rate['count']}/{rate['of']}){flag}"


def render(data: dict[str, Any]) -> str:
    """The one page. Markdown so it can be pasted into a proposal."""
    identity = data["identity"]
    actions = data["actions"]
    cost = data["cost"]
    window = data["window"]
    enough = data["samples"]["enough_for_a_quote"]
    lines = [
        f"# Steward pilot report — {data.get('site') or 'site'}",
        "",
        (f"Window: last {window['days']} days · "
        f"{identity['signals']} signals · {identity['decisions']} decisions · "
        f"{actions['attempted']} action attempts"),
        "",
        "## The five numbers",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| False accepts | {_pct(identity['false_accepts'])} |",
        "| Time to identify | "
        + (
            f"{identity['time_to_identify_s']['median']:.0f} s median, "
            f"{identity['time_to_identify_s']['p95']:.0f} s p95"
            if identity["time_to_identify_s"]["median"] is not None
            else "no confident decisions yet"
        )
        + " |",
        f"| Profile-switch errors | {_pct(actions['profile_switch_errors'])} |",
        f"| Actions refused | {_pct(actions['refusal_rate'])} |",
        (f"| Model cost | ${cost['per_day_usd']:.2f}/day, "
        f"${cost['projected_month_usd']:.2f}/month projected |"),
        "",
    ]
    if not enough:
        lines += [
            ("> **Not enough data for a quote.** "
            f"{identity['confident_decisions']} confident decisions and "
            f"{actions['attempted']} action attempts. Rates marked `*` cover fewer "
            f"than {MIN_SAMPLE} attempts and should not be quoted to a client."),
            "",
        ]

    lines += [
        "## Identity",
        "",
        f"- Confident decisions: {identity['confident_decisions']}"
        + (
            f", mean confidence {identity['mean_confidence']:.2f}"
            if identity["mean_confidence"] is not None
            else ""
        ),
        "- Decisions by type: "
        + (", ".join(f"{k} {v}" for k, v in identity["by_decision"].items()) or "none"),
        "- Signals by kind: "
        + (", ".join(f"{k} {v}" for k, v in identity["by_kind"].items()) or "none"),
    ]
    if identity["false_accept_examples"]:
        lines.append("- Corrections seen:")
        for example in identity["false_accept_examples"]:
            lines.append(
                f"  - said **{example['said']}**, corrected to "
                f"**{example['corrected_to']}** after {example['seconds_later']:.0f} s"
            )
    lines += [
        "",
        "## Actions",
        "",
        (f"- Carried out: {actions['carried_out']} · refused: {actions['refused']} · "
        f"attempted: {actions['attempted']}"),
        "- By outcome: "
        + (", ".join(f"{k} {v}" for k, v in actions["by_outcome"].items()) or "none"),
    ]
    if actions["top_refusals"]:
        lines.append("- Most refused: " + ", ".join(
            f"`{row['action']}` ×{row['count']}" for row in actions["top_refusals"]
        ))
    lines += [
        "",
        "## Cost",
        "",
        (f"- Last {data['window']['days']} days: ${cost['window_usd']:.2f} "
        f"over {cost['calls']} calls"),
        f"- Projection: ${cost['projected_month_usd']:.2f}/month"
        + (f" against a ${cost['cap_usd']:.2f} cap" if cost["cap_usd"] else ""),
    ]
    if cost["over_budget"]:
        lines.append("- **Over budget**: the fallback model is due (run `steward cost --enforce`).")

    lines += [
        "",
        "## What to change",
        "",
    ]
    advice = _advice(data)
    lines += [f"- {item}" for item in advice] or ["- Nothing: the numbers are within the design."]
    return "\n".join(lines) + "\n"


def _advice(data: dict[str, Any]) -> list[str]:
    out: list[str] = []
    false_accepts = data["identity"]["false_accepts"]
    if false_accepts.get("rate") and false_accepts["rate"] > 0.02 and false_accepts["measured"]:
        out.append(
            "Raise `identity.confident_floor` by 0.3 and shorten "
            "`identity.half_life_seconds` to 60, then replay the window "
            "(`steward replay --days 7 --set confident_floor=2.3`) before changing it."
        )
    latency = data["identity"]["time_to_identify_s"]
    if latency.get("median") and latency["median"] > 20:
        out.append(
            "Time to identify is above 20 s: check the voice gateway is running in "
            "the room (`steward listen --self-test`) before changing weights."
        )
    switches = data["actions"]["profile_switch_errors"]
    if switches.get("rate") and switches["rate"] > 0.05:
        out.append(
            "Profile switches are failing: run `steward apply --plan` — a missing "
            "browser-profile directory or a stale MCP block is the usual cause."
        )
    refusals = data["actions"]["top_refusals"]
    if refusals and refusals[0]["count"] > 10:
        out.append(
            f"`{refusals[0]['action']}` is refused often; confirm that is intended, "
            "and if not, adjust that person's `permissions.extra_allow`."
        )
    if data["cost"]["over_budget"]:
        out.append("Budget cap reached: `steward cost --enforce` moves every profile to the local model.")
    return out
