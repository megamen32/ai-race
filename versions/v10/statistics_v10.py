"""Auditable statistical helpers for the v10 institutional simulation.

Only the Python standard library and NumPy are required. Inputs to paired
intervals must already be matched by exogenous random seed. Resampling or
pairing independently generated paths does not create common random numbers.

Mean intervals use a paired Student t approximation. Quantile intervals use a
paired percentile bootstrap; neither method is distribution-free. Bonferroni
controls familywise error to the extent that the constituent intervals have
their advertised coverage. Kaplan-Meier summaries are descriptive and provide
no independence-based confidence intervals for clustered course episodes.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping, Sequence
from functools import lru_cache
from statistics import NormalDist
from typing import Any

import numpy as np


def _alpha(confidence: float, family_size: int = 1) -> float:
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be strictly between zero and one")
    if isinstance(family_size, bool) or int(family_size) != family_size or family_size < 1:
        raise ValueError("family_size must be a positive integer")
    alpha = (1.0 - confidence) / int(family_size)
    if 1.0 - alpha / 2.0 == 1.0:
        raise ValueError("requested confidence exceeds floating-point tail resolution")
    return alpha


def _paired(a: Sequence[float], b: Sequence[float], min_n: int = 2):
    left = np.asarray(a, dtype=float)
    right = np.asarray(b, dtype=float)
    if left.ndim != 1 or right.ndim != 1 or left.shape != right.shape:
        raise ValueError("paired inputs must be one-dimensional and have identical shapes")
    if left.size < min_n:
        raise ValueError(f"at least {min_n} paired observations are required")
    if not np.all(np.isfinite(left)) or not np.all(np.isfinite(right)):
        raise ValueError("paired observations must be finite; do not silently drop paths")
    return left, right


def _beta_fraction(a: float, b: float, x: float) -> float:
    """Continued fraction for the regularized incomplete beta function."""
    tiny = 1e-300
    c = 1.0
    d = 1.0 - (a + b) * x / (a + 1.0)
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    result = d
    for m in range(1, 1001):
        twice = 2.0 * m
        coefficient = m * (b - m) * x / ((a - 1.0 + twice) * (a + twice))
        d = 1.0 + coefficient * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + coefficient / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        result *= d * c
        coefficient = -(a + m) * (a + b + m) * x / ((a + twice) * (a + 1.0 + twice))
        d = 1.0 + coefficient * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + coefficient / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        update = d * c
        result *= update
        if abs(update - 1.0) < 3e-14:
            return result
    raise ArithmeticError("incomplete beta continued fraction did not converge")


def _regularized_beta(x: float, a: float, b: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    scale = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
        + a * math.log(x) + b * math.log1p(-x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        value = scale * _beta_fraction(a, b, x) / a
    else:
        value = 1.0 - scale * _beta_fraction(b, a, 1.0 - x) / b
    return min(1.0, max(0.0, value))


def _student_t_cdf(value: float, df: int) -> float:
    if value == 0.0:
        return 0.5
    x = df / (df + value * value)
    tail_twice = _regularized_beta(x, df / 2.0, 0.5)
    return 1.0 - tail_twice / 2.0 if value > 0 else tail_twice / 2.0


@lru_cache(maxsize=256)
def student_t_quantile(probability: float, df: int) -> float:
    """Inverse Student t CDF, avoiding an undeclared SciPy dependency."""
    if not 0.0 < probability < 1.0:
        raise ValueError("probability must be strictly between zero and one")
    if int(df) != df or df < 1:
        raise ValueError("degrees of freedom must be a positive integer")
    if probability == 0.5:
        return 0.0
    if probability < 0.5:
        return -student_t_quantile(1.0 - probability, df)
    low, high = 0.0, 1.0
    while _student_t_cdf(high, df) < probability:
        high *= 2.0
        if high > 1e16:
            raise ArithmeticError("Student t quantile exceeds numerical search range")
    for _ in range(100):
        middle = (low + high) / 2.0
        if _student_t_cdf(middle, df) < probability:
            low = middle
        else:
            high = middle
    return (low + high) / 2.0


def paired_mean_ci(
    a: Sequence[float],
    b: Sequence[float],
    *,
    confidence: float = 0.95,
    family_size: int = 1,
) -> dict[str, Any]:
    """Estimate E[a-b] and its paired Student t interval.

    A family_size of M applies alpha/M to each two-sided interval. It must be
    the predeclared number of comparisons, not the number found significant.
    """
    alpha = _alpha(confidence, family_size)
    left, right = _paired(a, b)
    difference = left - right
    count = int(difference.size)
    estimate = float(np.mean(difference))
    stderr = float(np.std(difference, ddof=1) / math.sqrt(count))
    critical = student_t_quantile(1.0 - alpha / 2.0, count - 1)
    half_width = critical * stderr
    if stderr > 0.0:
        p_one_sided = 1.0 - _student_t_cdf(estimate / stderr, count - 1)
    else:
        p_one_sided = 0.0 if estimate > 0.0 else 1.0
    return {
        "estimate": estimate,
        "lower": estimate - half_width,
        "upper": estimate + half_width,
        "stderr": stderr,
        "n": count,
        "mean_a": float(np.mean(left)),
        "mean_b": float(np.mean(right)),
        "confidence": confidence,
        "effective_alpha": alpha,
        "family_size": int(family_size),
        "p_value_one_sided": p_one_sided,
        "method": "paired_student_t_bonferroni" if family_size > 1 else "paired_student_t",
    }


def paired_quantile_ci(
    a: Sequence[float],
    b: Sequence[float],
    *,
    q: float = 0.05,
    confidence: float = 0.95,
    n_bootstrap: int = 4000,
    seed: int = 20261212,
    family_size: int = 1,
    chunk_size: int = 128,
) -> dict[str, Any]:
    """Paired bootstrap CI for quantile_q(a) - quantile_q(b).

    This is not quantile_q(a-b). Each bootstrap sample uses the same path
    indices for both regimes. A warning flags tails too sparse for the
    requested multiplicity; do not treat these as certified fine tail bounds.
    """
    alpha = _alpha(confidence, family_size)
    left, right = _paired(a, b)
    if not 0.0 <= q <= 1.0:
        raise ValueError("q must lie in [0,1]")
    if int(n_bootstrap) != n_bootstrap or n_bootstrap < 20:
        raise ValueError("n_bootstrap must be an integer of at least 20")
    if int(chunk_size) != chunk_size or chunk_size < 1:
        raise ValueError("chunk_size must be a positive integer")
    count = int(left.size)
    rng = np.random.default_rng(seed)
    bootstrapped = np.empty(int(n_bootstrap), dtype=float)
    for start in range(0, int(n_bootstrap), int(chunk_size)):
        batch = min(int(chunk_size), int(n_bootstrap) - start)
        index = rng.integers(0, count, size=(batch, count))
        bootstrapped[start:start + batch] = (
            np.quantile(left[index], q, axis=1, method="linear")
            - np.quantile(right[index], q, axis=1, method="linear")
        )
    quantile_a = float(np.quantile(left, q, method="linear"))
    quantile_b = float(np.quantile(right, q, method="linear"))
    lower, upper = np.quantile(bootstrapped, [alpha / 2.0, 1.0 - alpha / 2.0])
    tail_resamples = int(n_bootstrap) * alpha / 2.0
    resolution_adequate = tail_resamples >= 10.0
    return {
        "estimate": quantile_a - quantile_b,
        "lower": float(lower),
        "upper": float(upper),
        "quantile": q,
        "quantile_a": quantile_a,
        "quantile_b": quantile_b,
        "n": count,
        "n_bootstrap": int(n_bootstrap),
        "seed": int(seed),
        "confidence": confidence,
        "effective_alpha": alpha,
        "family_size": int(family_size),
        "expected_resamples_per_tail": tail_resamples,
        "tail_resolution_adequate": resolution_adequate,
        "warning": None if resolution_adequate else (
            "Fewer than 10 bootstrap replicates per requested tail; "
            "increase n_bootstrap before using this as a decisive bound."
        ),
        "method": "paired_percentile_bootstrap",
    }


def wilson_interval(
    successes: int,
    n: int,
    *,
    confidence: float = 0.95,
    family_size: int = 1,
) -> dict[str, Any]:
    """Wilson score interval for an integer number of Bernoulli successes.

    Fractional scores from split race ties are not Bernoulli outcomes; use a
    mean interval on those path scores instead. Zero observations return the
    uninformative [0,1] range and an explicitly missing estimate.
    """
    alpha = _alpha(confidence, family_size)
    if isinstance(n, bool) or int(n) != n or n < 0:
        raise ValueError("n must be a nonnegative integer")
    if int(successes) != successes or successes < 0 or successes > n:
        raise ValueError("successes must be an integer between zero and n")
    common = {
        "n": int(n), "successes": int(successes), "confidence": confidence,
        "effective_alpha": alpha, "family_size": int(family_size), "method": "wilson",
    }
    if n == 0:
        return {**common, "estimate": None, "lower": 0.0, "upper": 1.0}
    estimate = successes / n
    z = NormalDist().inv_cdf(1.0 - alpha / 2.0)
    denominator = 1.0 + z * z / n
    center = (estimate + z * z / (2.0 * n)) / denominator
    half_width = z * math.sqrt(estimate * (1.0 - estimate) / n + z * z / (4.0 * n * n)) / denominator
    return {
        **common,
        "estimate": estimate,
        "lower": max(0.0, center - half_width),
        "upper": min(1.0, center + half_width),
    }


def holm_adjust(p_values: Mapping[str, float], *, alpha: float = 0.05) -> dict[str, Any]:
    """Holm step-down adjusted p values for a predeclared hypothesis family.

    Holm provides adjusted tests, not data-dependent simultaneous CIs. Use
    family_size in the CI helpers for straightforward Bonferroni intervals.
    """
    if not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be strictly between zero and one")
    if any(not math.isfinite(float(p)) or not 0.0 <= float(p) <= 1.0 for p in p_values.values()):
        raise ValueError("p values must be finite and lie in [0,1]")
    ordered = sorted(p_values, key=lambda key: (p_values[key], str(key)))
    adjusted: dict[str, float] = {}
    previous = 0.0
    count = len(ordered)
    for rank, key in enumerate(ordered):
        previous = min(1.0, max(previous, (count - rank) * float(p_values[key])))
        adjusted[key] = previous
    return {
        "adjusted_p": {key: adjusted[key] for key in p_values},
        "rejected": {key: adjusted[key] <= alpha for key in p_values},
        "alpha": alpha,
        "family_size": count,
        "method": "holm_step_down",
    }


def hybrid_dominance(
    hybrid: Sequence[float],
    democracy: Sequence[float],
    tyranny: Sequence[float],
    *,
    confidence: float = 0.95,
    grid_size: int = 1,
) -> dict[str, Any]:
    """Require H to beat both poles, pointwise and for the entire grid family.

    Inputs must come from frozen finalists evaluated on held-out final seeds.
    For a grid of G points the simultaneous family contains 2G comparisons.
    This routine does not select profiles using their final-sample outcomes.
    """
    if int(grid_size) != grid_size or grid_size < 1:
        raise ValueError("grid_size must be a positive integer")
    pointwise = {
        "H_minus_D": paired_mean_ci(hybrid, democracy, confidence=confidence),
        "H_minus_T": paired_mean_ci(hybrid, tyranny, confidence=confidence),
    }
    familywise = {
        "H_minus_D": paired_mean_ci(hybrid, democracy, confidence=confidence, family_size=2 * int(grid_size)),
        "H_minus_T": paired_mean_ci(hybrid, tyranny, confidence=confidence, family_size=2 * int(grid_size)),
    }
    return {
        "pointwise": pointwise,
        "familywise": familywise,
        "pointwise_confirmed": all(item["lower"] > 0.0 for item in pointwise.values()),
        "familywise_confirmed": all(item["lower"] > 0.0 for item in familywise.values()),
        "family_size": 2 * int(grid_size),
        "interpretation": "comparison of finalists fixed before observing the final sample",
    }


def kaplan_meier(
    durations: Sequence[float],
    observed: Sequence[bool],
    *,
    horizon: float | None = None,
) -> dict[str, Any]:
    """KM completion-time summary and restricted mean time to completion.

    observed=True means 80% reallocation was reached. Right censoring occurs
    at an oracle course change or end of observation. At tied times, censored
    episodes remain in the risk set for events at that time. The estimate
    assumes independent censoring; dependence between course changes and
    progress invalidates that interpretation and must be discussed separately.

    We never extend a positive survivor curve beyond last observed follow-up.
    If needed, RMST is restricted to that supported horizon and the requested
    longer-horizon completion probability is returned as missing.
    """
    times = np.asarray(durations, dtype=float)
    events_raw = np.asarray(observed)
    if times.ndim != 1 or events_raw.ndim != 1 or times.shape != events_raw.shape:
        raise ValueError("durations and observed must be matched one-dimensional arrays")
    if not np.all(np.isfinite(times)) or np.any(times < 0):
        raise ValueError("durations must be finite and nonnegative")
    if not np.all(np.isin(events_raw, [False, True])):
        raise ValueError("observed must contain only boolean or 0/1 indicators")
    events = events_raw.astype(bool)
    if horizon is not None and (not math.isfinite(horizon) or horizon < 0):
        raise ValueError("horizon must be finite and nonnegative")
    count = int(times.size)
    if count == 0:
        return {
            "n": 0, "events": 0, "censored": 0, "censored_fraction": None,
            "curve": [], "median_time": None, "rmst": None,
            "horizon_requested": horizon, "horizon_used": None,
            "requested_horizon_supported": False,
            "completion_probability": None,
            "completion_probability_at_requested_horizon": None,
        }
    requested = float(np.max(times)) if horizon is None else float(horizon)
    at_risk = count
    survival = 1.0
    curve: list[dict[str, Any]] = []
    median = None
    for time in np.unique(times):
        same_time = times == time
        event_count = int(np.sum(events[same_time]))
        censored_count = int(np.sum(~events[same_time]))
        survival *= 1.0 - event_count / at_risk
        if median is None and survival <= 0.5:
            median = float(time)
        curve.append({
            "time": float(time), "at_risk": at_risk, "events": event_count,
            "censored": censored_count, "survival": survival,
            "completion_probability": 1.0 - survival,
        })
        at_risk -= event_count + censored_count
    max_followup = float(np.max(times))
    supported = requested <= max_followup or survival == 0.0
    used = requested if supported else max_followup
    area = 0.0
    previous_time = 0.0
    previous_survival = 1.0
    for row in curve:
        if row["time"] > used:
            break
        area += previous_survival * (row["time"] - previous_time)
        previous_time = row["time"]
        previous_survival = row["survival"]
    area += previous_survival * (used - previous_time)
    completion = 1.0 - previous_survival
    event_total = int(np.sum(events))
    return {
        "n": count,
        "events": event_total,
        "censored": count - event_total,
        "censored_fraction": (count - event_total) / count,
        "curve": curve,
        "median_time": median,
        "rmst": area,
        "horizon_requested": requested,
        "horizon_used": used,
        "requested_horizon_supported": supported,
        "completion_probability": completion,
        "completion_probability_at_requested_horizon": completion if supported else None,
    }


def course_lag_episodes(
    course_ids: Sequence[Any],
    times: Sequence[float],
    relocated_fractions: Sequence[float],
    *,
    threshold: float = 0.8,
    include_initial: bool = False,
    observation_end: float | None = None,
) -> list[dict[str, Any]]:
    """Extract completion/censoring records from one country's ordered trace.

    Fractions are the model's share of the required reallocation already
    completed, not an investment fraction or output share. Timestamps must
    represent a consistent observation convention. A completion at the first
    observation of a new course consequently has lag zero. For year-end
    traces, supply actual switch-start timestamps through explicit episode
    logs instead if those starts precede the observation by one year.
    """
    ids = list(course_ids)
    clock = np.asarray(times, dtype=float)
    fraction = np.asarray(relocated_fractions, dtype=float)
    if clock.ndim != 1 or fraction.ndim != 1 or len(ids) != clock.size or clock.shape != fraction.shape:
        raise ValueError("course_ids, times, and fractions must be matched one-dimensional sequences")
    if not 0.0 < threshold <= 1.0:
        raise ValueError("threshold must lie in (0,1]")
    if not np.all(np.isfinite(clock)) or (len(clock) > 1 and np.any(np.diff(clock) <= 0)):
        raise ValueError("timestamps must be finite and strictly increasing")
    if not np.all(np.isfinite(fraction)) or np.any((fraction < 0.0) | (fraction > 1.0)):
        raise ValueError("relocated fractions must lie in [0,1]")
    if not ids:
        return []
    final_time = float(clock[-1]) if observation_end is None else float(observation_end)
    if not math.isfinite(final_time) or final_time < clock[-1]:
        raise ValueError("observation_end cannot precede the last observation")
    starts = [0] + [index for index in range(1, len(ids)) if ids[index] != ids[index - 1]]
    records: list[dict[str, Any]] = []
    for segment, start in enumerate(starts):
        if segment == 0 and not include_initial:
            continue
        stop = starts[segment + 1] if segment + 1 < len(starts) else len(ids)
        censor_time = float(clock[stop]) if stop < len(ids) else final_time
        completed_indices = np.flatnonzero(fraction[start:stop] >= threshold)
        completed = bool(completed_indices.size)
        stop_time = float(clock[start + int(completed_indices[0])]) if completed else censor_time
        records.append({
            "course_id": ids[start],
            "start": float(clock[start]),
            "stop": stop_time,
            "duration": stop_time - float(clock[start]),
            "observed": completed,
            "reason": "completed" if completed else (
                "course_changed" if stop < len(ids) else "observation_ended"
            ),
        })
    return records


def make_seed_splits(
    n_search: int = 128,
    n_validation: int = 256,
    n_final: int = 2048,
    *,
    master_seed: int = 20261212,
) -> dict[str, list[int]]:
    """Version-stable fixed uint64 path seeds from SHA-256, with overlap checks."""
    counts = {"search": n_search, "validation": n_validation, "final": n_final}
    if int(master_seed) != master_seed or master_seed < 0:
        raise ValueError("master_seed must be a nonnegative integer")
    if any(int(count) != count or count < 1 for count in counts.values()):
        raise ValueError("each split must contain a positive integer number of paths")
    splits = {
        label: [
            int.from_bytes(
                hashlib.sha256(f"ai-race-v10:{int(master_seed)}:{label}:{index}".encode()).digest()[:8],
                "little",
            )
            for index in range(int(count))
        ]
        for label, count in counts.items()
    }
    validate_seed_splits(splits)
    return splits


def validate_seed_splits(splits: Mapping[str, Sequence[int]]) -> None:
    """Reject overlap both within and between search, validation, and final."""
    if set(splits) != {"search", "validation", "final"}:
        raise ValueError("splits must have exactly search, validation, and final keys")
    seen: set[int] = set()
    for label, seeds in splits.items():
        if not len(seeds):
            raise ValueError(f"{label} split must not be empty")
        for seed in seeds:
            if int(seed) != seed or not 0 <= seed < 2**64:
                raise ValueError("path seeds must be uint64-compatible integers")
            if int(seed) in seen:
                raise ValueError(f"seed {seed} is reused within or across splits")
            seen.add(int(seed))


def select_finalist(
    search_scores: Sequence[float],
    validation_scores: Sequence[float],
    profile_ids: Sequence[str],
    *,
    top_k: int = 5,
    maximize: bool = True,
    tie_tolerance: float = 1e-12,
) -> dict[str, Any]:
    """Freeze one finalist using search/validation, never final outcomes.

    Call once per objective and regime class before final evaluation. This
    function deliberately accepts no final score argument. Ties within the
    absolute declared tolerance prefer the lexicographically smallest ID.
    """
    search, validation = _paired(search_scores, validation_scores, min_n=1)
    ids = list(profile_ids)
    if len(ids) != search.size or len(set(ids)) != len(ids):
        raise ValueError("profile IDs must be unique and match score lengths")
    if any(not isinstance(identifier, str) for identifier in ids):
        raise ValueError("profile IDs must be strings")
    if int(top_k) != top_k or top_k < 1:
        raise ValueError("top_k must be a positive integer")
    if not math.isfinite(tie_tolerance) or tie_tolerance < 0:
        raise ValueError("tie_tolerance must be finite and nonnegative")
    direction = 1.0 if maximize else -1.0

    def choose(scores: np.ndarray, pool: Sequence[int]) -> int:
        best = max(direction * scores[index] for index in pool)
        tied = [index for index in pool if best - direction * scores[index] <= tie_tolerance]
        return min(tied, key=lambda index: ids[index])

    pool = list(range(len(ids)))
    shortlist = []
    for _ in range(min(int(top_k), len(ids))):
        selected = choose(search, pool)
        shortlist.append(selected)
        pool.remove(selected)
    finalist = choose(validation, shortlist)
    return {
        "profile_id": ids[finalist],
        "profile_index": finalist,
        "search_shortlist": [ids[index] for index in shortlist],
        "search_score": float(search[finalist]),
        "validation_score": float(validation[finalist]),
        "selection_frozen": True,
        "tie_rule": "lexicographic_profile_id_within_absolute_tolerance",
        "tie_tolerance": tie_tolerance,
        "maximize": maximize,
        "warning": "Evaluate this fixed finalist on the final split; do not reselect using final results.",
    }
