"""Model cost and latency, per person and per month.

"What will this cost me a month?" is the second question a client asks, and
until now the product had no answer. Hermes reports token usage per call; this
module stores those rows and turns them into one number, one projection and one
decision: keep going, or move to the local model because the cap is reached.

Prices are a table, not a promise: a client on a negotiated rate overrides them
in ``steward.yaml`` under ``budget.prices``. The fallback is deliberately a
*local* model — an over-budget site must not stop working, and it must not
silently keep spending either.

    budget:
      monthly_usd: 40
      on_exceed: downgrade        # downgrade | notify | stop
      fallback_provider: ollama
      fallback_model: qwen3:8b
"""

from __future__ import annotations

import time
from typing import Any

from steward import db

#: USD per 1M tokens, (input, output). Published list prices at the time of
#: writing; a client's own numbers win via ``budget.prices``.
PRICES: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "claude-sonnet-4-5": (3.00, 15.00),
    "claude-sonnet-4.5": (3.00, 15.00),
    "claude-haiku": (1.00, 5.00),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.00),
    "hermes-4-405b": (0.90, 0.90),
}

#: Anything local costs nothing at the margin. Matching on these prefixes keeps
#: a new Ollama tag from being priced as if it were a cloud model.
LOCAL_PREFIXES = ("qwen", "llama", "mistral", "gemma", "phi", "deepseek-r1", "hermes-3")

DEFAULT_MONTHLY_USD = 0.0


def _price_for(model: str, prices: dict[str, Any] | None = None) -> tuple[float, float]:
    name = (model or "").strip().lower()
    table = {**PRICES, **{str(k).lower(): tuple(v) for k, v in (prices or {}).items()}}
    if name in table:
        return float(table[name][0]), float(table[name][1])
    for prefix in LOCAL_PREFIXES:
        if name.startswith(prefix):
            return 0.0, 0.0
    for key, value in table.items():
        if key and key in name:
            return float(value[0]), float(value[1])
    return 0.0, 0.0


def cost_of(model: str, prompt_tokens: int, completion_tokens: int,
            prices: dict[str, Any] | None = None) -> float:
    inp, out = _price_for(model, prices)
    return round(
        (max(int(prompt_tokens), 0) / 1_000_000) * inp
        + (max(int(completion_tokens), 0) / 1_000_000) * out,
        6,
    )


def record(conn, *, person: str | None, model: str, prompt_tokens: int = 0,
           completion_tokens: int = 0, latency_ms: float | None = None,
           source: str = "hermes", prices: dict[str, Any] | None = None,
           cost_usd: float | None = None, at: float | None = None) -> dict[str, Any]:
    """Store one call. A caller that knows the real charge may pass it."""
    cost = cost_of(model, prompt_tokens, completion_tokens, prices) if cost_usd is None else float(cost_usd)
    db.record_ledger(
        conn, person=person, model=model, prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens, cost_usd=cost,
        latency_ms=latency_ms, source=source, at=at,
    )
    return {
        "person": person,
        "model": model,
        "prompt_tokens": int(prompt_tokens),
        "completion_tokens": int(completion_tokens),
        "cost_usd": cost,
        "latency_ms": latency_ms,
    }


def _day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def summary(conn, days: int = 30, now: float | None = None,
            prices: dict[str, Any] | None = None) -> dict[str, Any]:
    """Totals, per-day and per-person, plus a projection for the month."""
    now = time.time() if now is None else now
    days = max(int(days), 1)
    since = now - days * 86400
    rows = db.ledger_rows(conn, since, now)

    by_day: dict[str, dict[str, float]] = {}
    by_person: dict[str, dict[str, float]] = {}
    by_model: dict[str, dict[str, float]] = {}
    latencies: list[float] = []
    total = 0.0
    prompt = 0
    completion = 0
    for row in rows:
        cost = float(row["cost_usd"] or 0.0)
        total += cost
        prompt += int(row["prompt_tokens"] or 0)
        completion += int(row["completion_tokens"] or 0)
        day = _day(row["at"])
        bucket = by_day.setdefault(day, {"cost_usd": 0.0, "calls": 0})
        bucket["cost_usd"] = round(bucket["cost_usd"] + cost, 6)
        bucket["calls"] += 1
        person = row["person"] or "(unattributed)"
        person_bucket = by_person.setdefault(person, {"cost_usd": 0.0, "calls": 0})
        person_bucket["cost_usd"] = round(person_bucket["cost_usd"] + cost, 6)
        person_bucket["calls"] += 1
        model = row["model"] or "(unknown)"
        model_bucket = by_model.setdefault(model, {"cost_usd": 0.0, "calls": 0})
        model_bucket["cost_usd"] = round(model_bucket["cost_usd"] + cost, 6)
        model_bucket["calls"] += 1
        if row["latency_ms"] is not None:
            latencies.append(float(row["latency_ms"]))

    # Project the month from the days that actually have traffic, not from the
    # calendar: a site idle for a week should not look cheap because of it.
    active_days = max(len(by_day), 1)
    per_day = total / active_days
    projection = round(per_day * 30, 2)
    latencies.sort()

    def percentile(p: float) -> float | None:
        if not latencies:
            return None
        index = min(len(latencies) - 1, max(0, round(p * (len(latencies) - 1))))
        return round(latencies[index], 1)

    return {
        "window_days": days,
        "calls": len(rows),
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "cost_usd": round(total, 4),
        "projected_month_usd": projection,
        "per_day": dict(sorted(by_day.items())),
        "per_person": dict(sorted(by_person.items())),
        "per_model": dict(sorted(by_model.items())),
        "latency_ms": {
            "p50": percentile(0.5),
            "p95": percentile(0.95),
            "max": round(latencies[-1], 1) if latencies else None,
        },
        "measured": bool(rows),
    }


def status(config, conn, now: float | None = None) -> dict[str, Any]:
    """Where this month stands against ``budget.monthly_usd``."""
    now = time.time() if now is None else now
    budget = dict(getattr(config, "budget", {}) or {})
    cap = float(budget.get("monthly_usd") or DEFAULT_MONTHLY_USD)
    # A calendar month, so the number a client sees matches their invoice.
    local = time.localtime(now)
    month_start = time.mktime((local.tm_year, local.tm_mon, 1, 0, 0, 0, 0, 0, -1))
    rows = db.ledger_rows(conn, month_start, now)
    spent = round(sum(float(r["cost_usd"] or 0.0) for r in rows), 4)
    days_elapsed = max((now - month_start) / 86400, 1 / 24)
    days_in_month = 30.44
    projected = round(spent / days_elapsed * days_in_month, 2)
    return {
        "cap_usd": cap,
        "spent_usd": spent,
        "projected_month_usd": projected,
        "calls": len(rows),
        "on_exceed": str(budget.get("on_exceed") or "notify"),
        "fallback_provider": str(budget.get("fallback_provider") or "ollama"),
        "fallback_model": str(budget.get("fallback_model") or "qwen3:8b"),
        "over": bool(cap) and (spent >= cap or projected >= cap),
        "configured": bool(cap),
    }


def render(summary_data: dict[str, Any], status_data: dict[str, Any] | None = None) -> str:
    """One page a client can read without a spreadsheet."""
    lines = [
        "Steward model cost",
        "",
        f"  window        last {summary_data['window_days']} days",
        f"  calls         {summary_data['calls']}",
        (f"  tokens        {summary_data['prompt_tokens']:,} in / "
        f"{summary_data['completion_tokens']:,} out"),
        f"  cost          ${summary_data['cost_usd']:.2f}",
        f"  projection    ${summary_data['projected_month_usd']:.2f} / month",
    ]
    latency = summary_data.get("latency_ms") or {}
    if latency.get("p50") is not None:
        lines.append(
            f"  latency       p50 {latency['p50']:.0f} ms · "
            f"p95 {latency['p95']:.0f} ms · max {latency['max']:.0f} ms"
        )
    if status_data and status_data.get("configured"):
        lines += [
            "",
            f"  cap           ${status_data['cap_usd']:.2f} / month",
            (f"  this month    ${status_data['spent_usd']:.2f} "
            f"(projected ${status_data['projected_month_usd']:.2f})"),
            (f"  on exceed     {status_data['on_exceed']} → "
            f"{status_data['fallback_provider']}/{status_data['fallback_model']}"),
            "  status        " + ("OVER BUDGET" if status_data["over"] else "within budget"),
        ]
    if summary_data.get("per_person"):
        lines += ["", "  per person"]
        for person, bucket in summary_data["per_person"].items():
            lines.append(
                f"    {person:<12} ${bucket['cost_usd']:>8.2f}  {bucket['calls']} calls"
            )
    if summary_data.get("per_model"):
        lines += ["", "  per model"]
        for model, bucket in summary_data["per_model"].items():
            lines.append(
                f"    {model:<24} ${bucket['cost_usd']:>8.2f}  {bucket['calls']} calls"
            )
    if not summary_data.get("measured"):
        lines += ["", "  no calls recorded yet; Hermes posts usage to /v1/usage"]
    return "\n".join(lines)
