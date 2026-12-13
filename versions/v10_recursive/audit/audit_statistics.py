#!/usr/bin/env python3
"""Independent Stage F path statistics; imports no simulation or search engine.

For bounded differences the optional inference is Maurer & Pontil (2009),
Theorem 4, with a union bound over both tails. Source:
https://arxiv.org/pdf/0907.3740 . Difference support [-1,1] has range two.
GDP Student and percentile-bootstrap intervals are approximate inference.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

import numpy as np
from scipy import stats


def finite_array(values: Sequence[float], *, minimum=1) -> np.ndarray:
    result = np.asarray(values, dtype=np.float64)
    if result.ndim != 1 or len(result) < minimum or not np.isfinite(result).all():
        raise ValueError(f"finite one-dimensional sample with at least {minimum} entries required")
    return result


def paired_values(a, b):
    a = finite_array(a, minimum=2)
    b = finite_array(b, minimum=2)
    if len(a) != len(b):
        raise ValueError("equal-length paired samples required")
    return a, b


def align_records(first: Sequence[Mapping], second: Sequence[Mapping], *, id_key="path"):
    """Never infer pairing from file order and never silently intersect samples."""
    a = {row[id_key]: row for row in first}
    b = {row[id_key]: row for row in second}
    if len(a) != len(first) or len(b) != len(second):
        raise ValueError("duplicate independent path ID")
    if a.keys() != b.keys():
        raise ValueError("paired candidates do not have the same path IDs")
    ordered = sorted(a)
    return [a[key] for key in ordered], [b[key] for key in ordered]


def mean_ci(a, b, *, alpha=.05, bound=None):
    """Difference is a minus b. `bound` is known support of the difference.

    Bound applies to independent paths, not to independent countries. It is not
    inferred from observed sample extrema. The theorem's two tails use alpha/2.
    """
    if not 0 < alpha < 1:
        raise ValueError("alpha must be between zero and one")
    a, b = paired_values(a, b)
    delta = a - b
    n = len(delta)
    point = float(np.mean(delta))
    variance = float(np.var(delta, ddof=1))
    se = math.sqrt(variance / n)
    if bound is None:
        half = float(stats.t.ppf(1 - alpha / 2, n - 1)) * se
        lo, hi = point - half, point + half
        method = "paired Student; approximate for nonnormal finite samples"
    else:
        lo_limit, hi_limit = bound
        if not math.isfinite(lo_limit) or not math.isfinite(hi_limit) or lo_limit >= hi_limit:
            raise ValueError("known finite interval required")
        if min(delta) < lo_limit - 1e-12 or max(delta) > hi_limit + 1e-12:
            raise ValueError("sample outside the declared known support")
        log_term = math.log(4 / alpha)
        half = math.sqrt(2 * variance * log_term / n) + 7 * (hi_limit - lo_limit) * log_term / (3 * (n - 1))
        lo, hi = max(lo_limit, point - half), min(hi_limit, point + half)
        method = "paired empirical Bernstein; Maurer-Pontil theorem 4, two-sided union bound"
    return {"difference": point, "lower": lo, "upper": hi, "n": n,
            "alpha": alpha, "standard_error": se, "method": method,
            "sample_degenerate": variance == 0}


def wilson(successes: int, n: int, *, alpha=.05):
    if n < 1 or not 0 <= successes <= n or not 0 < alpha < 1:
        raise ValueError("valid count, sample size and alpha required")
    z = float(stats.norm.ppf(1 - alpha / 2))
    p = successes / n
    denominator = 1 + z * z / n
    middle = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return {"rate": p, "lower": max(0., middle - half), "upper": min(1., middle + half),
            "n": n, "successes": successes, "alpha": alpha, "method": "Wilson score"}


def paired_quantile_ci(a, b, *, q=.05, alpha=.05, repetitions=4000, seed=413063, chunk=128):
    if not 0 < q < 1 or not 0 < alpha < 1 or repetitions < 100:
        raise ValueError("interior quantile/alpha and at least 100 bootstrap repetitions required")
    a, b = paired_values(a, b)
    rng = np.random.default_rng(seed)
    result = np.empty(repetitions)
    n = len(a)
    for offset in range(0, repetitions, chunk):
        count = min(chunk, repetitions - offset)
        index = rng.integers(0, n, size=(count, n))
        result[offset:offset + count] = np.quantile(a[index], q, axis=1, method="linear") - np.quantile(b[index], q, axis=1, method="linear")
    point = float(np.quantile(a, q, method="linear") - np.quantile(b, q, method="linear"))
    lower, upper = np.quantile(result, [alpha / 2, 1 - alpha / 2], method="linear")
    return {"difference": point, "lower": float(lower), "upper": float(upper),
            "n": n, "alpha": alpha, "q": q, "method": "paired percentile bootstrap; linear quantile",
            "repetitions": repetitions, "bootstrap_seed": seed,
            "expected_tail_observations": n * min(q, 1 - q),
            "tail_exploratory": n * min(q, 1 - q) < 50}


def paired_quantile_contrast_ci(approx_a, ref_a, approx_b, ref_b, *, q=.05,
                                alpha=.05, repetitions=4000, seed=413063, chunk=128):
    """Four-arm paired refinement error: (Q(approx_a)-Q(ref_a))-(Q(approx_b)-Q(ref_b)).

    One bootstrap path index is shared by all four arms. It preserves CRN
    covariance rather than treating policy or precision arms as independent.
    This is approximate percentile-bootstrap inference, not a uniform error
    bound. Tail sparsity and finite bootstrap resolution are reported.
    """
    if not 0 < q < 1 or not 0 < alpha < 1 or repetitions < 100:
        raise ValueError("interior quantile/alpha and at least 100 bootstrap repetitions required")
    arrays = [finite_array(x, minimum=2) for x in (approx_a, ref_a, approx_b, ref_b)]
    if len({len(x) for x in arrays}) != 1:
        raise ValueError("all four refinement arms must have the same paired paths")
    n = len(arrays[0])
    signs = (1, -1, -1, 1)
    point = sum(sign * float(np.quantile(x, q, method="linear")) for sign, x in zip(signs, arrays))
    rng = np.random.default_rng(seed)
    values = np.empty(repetitions)
    for offset in range(0, repetitions, chunk):
        count = min(chunk, repetitions - offset)
        index = rng.integers(0, n, size=(count, n))
        values[offset:offset+count] = sum(sign * np.quantile(x[index], q, axis=1, method="linear") for sign, x in zip(signs, arrays))
    lower, upper = np.quantile(values, [alpha / 2, 1 - alpha / 2], method="linear")
    return {"difference": point, "lower": float(lower), "upper": float(upper),
            "n": n, "alpha": alpha, "q": q,
            "method": "four-arm paired percentile bootstrap; linear quantile; approximate",
            "repetitions": repetitions, "bootstrap_seed": seed,
            "expected_tail_observations": n * min(q, 1-q),
            "tail_exploratory": n * min(q, 1-q) < 50,
            "bootstrap_expected_draws_per_interval_tail": repetitions * alpha / 2,
            "bootstrap_resolution_insufficient": repetitions * alpha / 2 < 1}


def race_credits(hit_years: Sequence[float], *, horizon=60):
    """Each path has one common race, including observed external competitors."""
    values = finite_array(hit_years)
    eligible = (values >= 0) & (values <= horizon)
    out = np.zeros(len(values))
    if not eligible.any():
        return out
    first = np.min(values[eligible])
    tied = eligible & (values == first)
    out[tied] = 1 / int(np.sum(tied))
    return out


def will(actual: Sequence[float], plan: Sequence[float]):
    actual, plan = paired_values(actual, plan)
    if min(actual) < -1e-12 or min(plan) < -1e-12:
        raise ValueError("nonnegative current-plan flows required")
    denominator = float(np.sum(plan))
    return float(np.sum(np.minimum(actual, plan)) / denominator) if denominator else 0.


def drawdown_catastrophe(realized_gdp: Sequence[float], *, initial_gdp: float, threshold=.2):
    values = finite_array(realized_gdp)
    if initial_gdp <= 0 or min(values) < 0 or not 0 <= threshold <= 1:
        raise ValueError("valid GDP and drawdown threshold required")
    peak = initial_gdp
    for value in values:
        if value < (1 - threshold) * peak:
            return 1
        peak = max(peak, float(value))
    return 0


def approximation_metrics(reference: Mapping[str, Sequence[float]], approximate: Mapping[str, Sequence[float]], *, initial_gdp=1.):
    """Observed error on a declared validation sample, not a population bound."""
    if initial_gdp <= 0:
        raise ValueError("positive initial GDP normalization required")
    result = {"scope": "measured paired validation sample only; not a uniform large-tree bound"}
    for key in ("gdp", "race", "catastrophe", "W"):
        a, b = paired_values(approximate[key], reference[key])
        scale = initial_gdp if key == "gdp" else 1.
        result[key] = {
            "signed_mean_error": float(np.mean(a - b) / scale),
            "max_path_absolute_error": float(np.max(np.abs(a - b)) / scale),
            "mean_path_absolute_error": float(np.mean(np.abs(a - b)) / scale),
            "different_paths": int(np.count_nonzero(a != b)),
        }
    a, b = paired_values(approximate["gdp"], reference["gdp"])
    result["p5"] = {"signed_error": float((np.quantile(a, .05, method="linear") - np.quantile(b, .05, method="linear")) / initial_gdp)}
    return result


def robust_winner(comparisons: Mapping[str, Mapping], measured_contrast_errors: Mapping[str, float], *, numerical_tolerance=0.):
    """Require both D and T; a missing error estimate never means zero error."""
    if set(comparisons) != {"D", "T"} or set(measured_contrast_errors) != {"D", "T"}:
        raise ValueError("both H-D and H-T and their measured error allowances are required")
    if numerical_tolerance < 0 or any(v < 0 or not math.isfinite(v) for v in measured_contrast_errors.values()):
        raise ValueError("nonnegative finite error allowances required")
    margins = {key: comparisons[key]["lower"] - measured_contrast_errors[key] - numerical_tolerance for key in ("D", "T")}
    return {"H_advantage_supported_within_audited_error_envelope": all(v > 0 for v in margins.values()),
            "lower_bound_after_error": margins,
            "caveat": "measured approximation envelope is not a proof of uniform accuracy"}

