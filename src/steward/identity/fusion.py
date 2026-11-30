"""Log-odds fusion of identity signals.

Why log-odds and not a vote: signals arrive at different rates, with different
reliability, at different times. Adding probabilities saturates; multiplying
them underflows; averaging loses the "one strong signal beats three weak ones"
property. Log-odds support all of it with plain arithmetic:

    total_p = Σ_kind  w_kind · ln( s_p / max(s_other, ε) ) · decay(age)

* ``w_kind`` encodes how much a kind of evidence is worth (see config).
* ``s_p / s_other`` is the likelihood ratio against the strongest *competing*
  candidate, so two people who both look plausible cancel out instead of both
  scoring high.
* ``decay`` halves evidence every ``half_life`` seconds, so yesterday's voice
  print cannot answer today's question.

A separate rule — not part of the arithmetic — is that behaviour alone can
never produce a "confident" answer. Habits are shared, learnable and easy to
imitate; they are a tie-breaker, not an identity.
"""

from __future__ import annotations

import math
import time
from collections.abc import Iterable, Mapping, Sequence

from steward.models import STRONG_KINDS, Decision, Estimate, Signal, SignalKind

#: Evidence weight per signal kind. Explicit confirmation dominates; calendar
#: hints are barely more than noise and exist only to break ties.
DEFAULT_WEIGHTS: dict[str, float] = {
    SignalKind.EXPLICIT.value: 3.2,
    SignalKind.VOICE.value: 2.4,
    SignalKind.FACE.value: 2.2,
    SignalKind.OS_SESSION.value: 1.7,
    SignalKind.DEVICE.value: 1.2,
    SignalKind.APP_USAGE.value: 0.7,
    SignalKind.CALENDAR.value: 0.4,
}

#: Total log-odds a person may accumulate from non-strong evidence.
WEAK_EVIDENCE_CAP = 1.6

#: Never divide by zero, and never let a 0.99 score mean infinite certainty.
FLOOR = 0.02


def sigmoid(x: float) -> float:
    if x < -60.0:
        return 0.0
    if x > 60.0:
        return 1.0
    return 1.0 / (1.0 + math.exp(-x))


def decay(age_seconds: float, half_life_seconds: float) -> float:
    if half_life_seconds <= 0:
        return 1.0
    return 0.5 ** (max(age_seconds, 0.0) / half_life_seconds)


def _latest_by_kind(signals: Iterable[Signal], candidates: Sequence[str],
                    now: float, max_age: float) -> dict[SignalKind, dict[str, Signal]]:
    """Keep the newest signal per (kind, person); drop stale and foreign ones."""
    newest: dict[tuple[str, str], Signal] = {}
    for sig in signals:
        if sig.person is None or sig.person not in candidates:
            continue
        age = now - sig.at
        # A little clock skew is tolerated; a future timestamp is not evidence.
        if age > max_age or age < -5.0:
            continue
        key = (sig.kind.value, sig.person)
        if key not in newest or sig.at >= newest[key].at:
            newest[key] = sig

    grouped: dict[SignalKind, dict[str, Signal]] = {}
    for (kind_value, person), sig in newest.items():
        grouped.setdefault(SignalKind(kind_value), {})[person] = sig
    return grouped


def fuse(
    signals: Iterable[Signal],
    candidates: Sequence[str],
    *,
    now: float | None = None,
    weights: Mapping[str, float] | None = None,
    half_life: float = 90.0,
    max_age: float = 900.0,
    confident_margin: float = 1.5,
    confident_floor: float = 2.0,
    candidate_floor: float = 1.0,
    require_strong: bool = True,
) -> Estimate:
    """Combine signals into one identity estimate.

    ``candidates`` is the list of people who *could* be the answer (everyone
    enrolled at this site). Signals naming anyone else are ignored, which is
    what keeps a neighbour's phone from voting in this house.
    """
    now = time.time() if now is None else now
    merged_weights = {**DEFAULT_WEIGHTS, **dict(weights or {})}
    candidate_list = list(dict.fromkeys(candidates))
    if not candidate_list:
        return Estimate(None, Decision.UNKNOWN, 0.0, 0.0, 0.0)

    grouped = _latest_by_kind(signals, candidate_list, now, max_age)

    totals: dict[str, float] = {p: 0.0 for p in candidate_list}
    strong: dict[str, bool] = {p: False for p in candidate_list}
    contributions: list[dict] = []

    for kind, per_person in grouped.items():
        weight = float(merged_weights.get(kind.value, 0.0))
        if weight == 0.0:
            continue
        # Score of everyone who produced this kind of evidence.
        observed = {p: float(s.score) for p, s in per_person.items()}
        for person, sig in per_person.items():
            score = min(max(observed[person], FLOOR), 1.0 - FLOOR)
            rivals = [v for q, v in observed.items() if q != person]
            # Absence of other candidates is not proof of absence, so the
            # remaining probability mass always counts as a rival.
            rival = max(rivals + [1.0 - score, FLOOR])
            age = now - sig.at
            weight_decay = decay(age, half_life)
            delta = weight * math.log(score / rival) * weight_decay
            totals[person] += delta
            if kind in STRONG_KINDS:
                strong[person] = True
            contributions.append(
                {
                    "kind": kind.value,
                    "person": person,
                    "score": round(sig.score, 4),
                    "rival": round(rival, 4),
                    "weight": weight,
                    "age_s": round(age, 1),
                    "decay": round(weight_decay, 4),
                    "delta": round(delta, 3),
                    "source": sig.source,
                }
            )

    # Behaviour-only evidence is capped; it can rank people but not declare one.
    for person in candidate_list:
        if require_strong and not strong[person]:
            totals[person] = min(totals[person], WEAK_EVIDENCE_CAP)

    ranked = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    top_person, top_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else float("-inf")
    margin = top_score - second_score if second_score != float("-inf") else top_score

    scores = {p: sigmoid(v) for p, v in totals.items()}
    evidence = sigmoid(top_score)
    confidence = sigmoid(top_score) * sigmoid(margin)

    has_strong = strong.get(top_person, False) or not require_strong
    if top_score < candidate_floor:
        decision = Decision.UNKNOWN
    elif top_score >= confident_floor and margin >= confident_margin and has_strong:
        decision = Decision.CONFIDENT
    elif margin < 0.8:
        decision = Decision.AMBIGUOUS
    else:
        decision = Decision.CANDIDATE

    return Estimate(
        person=top_person if decision in (Decision.CONFIDENT, Decision.CANDIDATE) else None,
        decision=decision,
        confidence=round(confidence, 4),
        evidence=round(evidence, 4),
        margin=round(margin, 4),
        scores=scores,
        contributions=sorted(contributions, key=lambda c: abs(c["delta"]), reverse=True),
        strong=has_strong,
    )
