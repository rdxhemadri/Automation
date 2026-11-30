"""Behavioural priors: who usually uses this app, at this hour.

Two deliberately simple models:

* **Usage prior** — a Laplace-smoothed, time-decayed count of (person, app,
  hour) from the local audit trail. If only Priya ever opens Figma at 11:00,
  that is weak evidence for Priya at 11:00. It is *never* enough on its own to
  switch an account (see ``require_strong_signal`` in the config).
* **Cadence similarity** — cosine similarity between keystroke interval
  statistics. Off by default; useful as a continuous signal on shared desktops
  where a person types but does not speak.

Both return 0..1 scores per person, which the fusion step converts to
log-odds. Neither is a classifier trained on the customer's data, so there is
nothing to retrain and nothing to leak.
"""

from __future__ import annotations

import math
import time
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence

from steward.models import Signal, SignalKind

#: How strongly an hour two steps away still counts (Gaussian, sigma=2.5h).
_HOUR_SIGMA = 2.5


def _hour_weight(hour: int, target: int) -> float:
    delta = abs(hour - target)
    delta = min(delta, 24 - delta)  # wrap around midnight
    return math.exp(-(delta ** 2) / (2 * _HOUR_SIGMA ** 2))


def usage_scores(
    rows: Iterable[Mapping],
    people: Sequence[str],
    *,
    app: str | None = None,
    hour: int | None = None,
    smoothing: float = 1.0,
) -> dict[str, float]:
    """Return P(person | app, hour) over ``people`` from usage rows.

    A person with no history still gets the smoothing mass, so a new housemate
    is never assigned zero probability.
    """
    hour = int(time.localtime().tm_hour if hour is None else hour)
    totals: dict[str, float] = defaultdict(float)
    for person in people:
        totals[person] += smoothing
    for row in rows:
        person = str(row.get("person"))
        if person not in totals:
            continue
        if app and str(row.get("app", "")).lower() != app.lower():
            continue
        count = float(row.get("count") or 0)
        try:
            row_hour = int(row.get("hour") or 0)
        except (TypeError, ValueError):
            row_hour = 0
        totals[person] += count * _hour_weight(row_hour, hour)

    total = sum(totals.values()) or 1.0
    return {person: totals[person] / total for person in people}


def behaviour_signals(
    rows: Iterable[Mapping],
    people: Sequence[str],
    *,
    app: str | None = None,
    now: float | None = None,
    min_observations: int = 5,
) -> list[Signal]:
    """Turn usage history into at most one APP_USAGE signal per person."""
    rows = list(rows)
    observed = sum(float(r.get("count") or 0) for r in rows)
    if observed < min_observations:
        return []
    scores = usage_scores(rows, people, app=app)
    now = time.time() if now is None else now
    return [
        Signal(
            kind=SignalKind.APP_USAGE,
            person=person,
            score=score,
            source=f"usage:{app or 'any'}",
            at=now,
            meta={"observed": int(observed)},
        )
        for person, score in scores.items()
    ]


def cadence_features(inter_key_intervals_ms: Sequence[float]) -> dict[str, float]:
    """Summarise typing rhythm. Fewer than 8 keystrokes is not a rhythm."""
    values = [float(v) for v in inter_key_intervals_ms if v >= 0]
    if len(values) < 8:
        return {}
    mean = sum(values) / len(values)
    var = sum((v - mean) ** 2 for v in values) / len(values)
    ordered = sorted(values)
    median = ordered[len(ordered) // 2]
    p90 = ordered[int(len(ordered) * 0.9) - 1]
    return {
        "mean": mean,
        "std": math.sqrt(var),
        "median": median,
        "p90": p90,
        "cv": (math.sqrt(var) / mean) if mean else 0.0,
    }


def cadence_similarity(a: Mapping[str, float], b: Mapping[str, float]) -> float:
    """Cosine similarity over shared cadence features, mapped to 0..1."""
    keys = [k for k in ("mean", "std", "median", "p90", "cv") if k in a and k in b]
    if len(keys) < 3:
        return 0.0
    # Scale-free comparison: log-compress milliseconds, then normalise vectors.
    va = [math.log1p(float(a[k])) for k in keys]
    vb = [math.log1p(float(b[k])) for k in keys]
    na = math.sqrt(sum(x * x for x in va)) or 1.0
    nb = math.sqrt(sum(x * x for x in vb)) or 1.0
    cos = sum(x * y for x, y in zip(va, vb)) / (na * nb)
    return max(0.0, min(1.0, (cos + 1.0) / 2.0))
