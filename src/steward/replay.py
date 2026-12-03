"""Re-decide a recorded day, without touching the site.

Support, in one sentence: *"it opened Priya's browser"*. The answer used to be
``SELECT * FROM audit`` and an on-site visit. ``decisions`` stores the full
estimate and ``signals`` keeps the inputs, so the same fusion can be run again
with different weights, half-lives or thresholds and compared decision by
decision.

Two rules make the output trustworthy:

* **No mutation.** The live config is copied, never edited. A replay cannot
  change what the daemon believes, and ``--apply`` is not a flag.
* **Same clock.** Each decision is re-fused against signals that existed at
  that decision's timestamp, not against everything recorded since. Otherwise
  every replay would "predict" the past with future evidence.

    steward replay --days 7 --set confident_floor=2.3
    steward replay --since 2026-12-01T08:00 --until 2026-12-01T18:00 --set half_life_seconds=60
"""

from __future__ import annotations

import time
from dataclasses import replace
from typing import Any

from steward import db
from steward.identity.fusion import fuse
from steward.models import Signal

#: Identity settings a replay may override. Everything else — the site, the
#: people, the policy — is not a variable in this experiment.
OVERRIDABLE = (
    "half_life_seconds",
    "max_age_seconds",
    "confident_floor",
    "confident_margin",
    "candidate_floor",
    "require_strong_signal",
    "max_signals",
)


def parse_time(value: str | None, default: float) -> float:
    """Accept an epoch number or ``YYYY-MM-DD[THH:MM]`` in local time."""
    if not value:
        return default
    text = str(value).strip()
    try:
        return float(text)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return time.mktime(time.strptime(text, fmt))
        except ValueError:
            continue
    raise ValueError(f"cannot read a time from {value!r}; use epoch or 2026-12-01T08:00")


def parse_overrides(pairs: list[str] | None) -> dict[str, Any]:
    """``--set key=value`` → typed overrides, validated against the schema."""
    out: dict[str, Any] = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise ValueError(f"--set needs key=value, got {pair!r}")
        key, _, raw = pair.partition("=")
        key = key.strip()
        if key not in OVERRIDABLE:
            raise ValueError(
                f"{key!r} is not replayable; choose from {', '.join(OVERRIDABLE)}"
            )
        raw = raw.strip()
        if key == "require_strong_signal":
            out[key] = raw.lower() in {"1", "true", "yes", "on"}
        elif key == "max_signals":
            out[key] = int(raw)
        else:
            out[key] = float(raw)
    return out


def replay(
    config,
    conn,
    *,
    since: float,
    until: float,
    overrides: dict[str, Any] | None = None,
    limit: int = 5000,
) -> dict[str, Any]:
    """Re-fuse every recorded decision in the window and diff the outcome."""
    settings = replace(config.identity, **(overrides or {}))
    signals_raw = db.signals_between(conn, since - settings.max_age_seconds, until)
    decisions = db.decisions_between(conn, since, until, limit=limit)
    signals = [Signal.from_dict(row) for row in signals_raw]

    flips: list[dict[str, Any]] = []
    unchanged = 0
    skipped = 0
    for decision in decisions:
        at = float(decision["at"])
        # Only evidence that existed at that instant is admissible.
        window = [s for s in signals if at - settings.max_age_seconds <= s.at <= at]
        if not window:
            skipped += 1
            continue
        estimate = fuse(
            window,
            config.candidates(),
            now=at,
            weights=settings.weights,
            half_life=settings.half_life_seconds,
            max_age=settings.max_age_seconds,
            confident_margin=settings.confident_margin,
            confident_floor=settings.confident_floor,
            candidate_floor=settings.candidate_floor,
            require_strong=settings.require_strong_signal,
        )
        before = {
            "person": decision["person"],
            "decision": decision["decision"],
            "confidence": round(float(decision["confidence"]), 4),
        }
        after = {
            "person": estimate.person,
            "decision": estimate.decision.value,
            "confidence": round(estimate.confidence, 4),
        }
        if before["person"] != after["person"] or before["decision"] != after["decision"]:
            flips.append({"at": at, "before": before, "after": after})
        else:
            unchanged += 1

    by_direction: dict[str, int] = {}
    for flip in flips:
        key = f"{flip['before']['decision']} -> {flip['after']['decision']}"
        by_direction[key] = by_direction.get(key, 0) + 1

    return {
        "window": {"since": since, "until": until},
        "overrides": dict(overrides or {}),
        "decisions": len(decisions),
        "compared": unchanged + len(flips),
        "skipped": skipped,
        "flips": len(flips),
        "by_direction": dict(sorted(by_direction.items())),
        "examples": flips[:20],
        "settings": {
            "half_life_seconds": settings.half_life_seconds,
            "max_age_seconds": settings.max_age_seconds,
            "confident_floor": settings.confident_floor,
            "confident_margin": settings.confident_margin,
            "candidate_floor": settings.candidate_floor,
            "require_strong_signal": settings.require_strong_signal,
        },
    }


def render(report: dict[str, Any]) -> str:
    lines = [
        "Steward replay",
        "",
        "  overrides     "
        + (", ".join(f"{k}={v}" for k, v in report["overrides"].items()) or "(none)"),
        (f"  decisions     {report['decisions']} in window, "
        f"{report['compared']} compared, {report['skipped']} without evidence"),
        f"  flips         {report['flips']}",
    ]
    if report["by_direction"]:
        lines.append("  directions    " + ", ".join(
            f"{k}: {v}" for k, v in report["by_direction"].items()
        ))
    for example in report["examples"]:
        at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(example["at"]))
        lines.append(
            f"    {at}  {example['before']['person'] or '-'} "
            f"{example['before']['decision']} → "
            f"{example['after']['person'] or '-'} {example['after']['decision']}"
        )
    if not report["flips"]:
        lines += ["", "  These settings change nothing in this window. Safe to adopt."]
    else:
        lines += [
            "",
            "  Review the flips above before adopting: `--apply` does not exist on",
            "  purpose. Edit steward.yaml, then restart the daemon.",
        ]
    return "\n".join(lines)
