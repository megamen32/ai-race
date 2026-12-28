"""Stage E: a transparent, uncalibrated resource frontier for a three-country race.

This satellite analysis does not replace the political game. It maps an execution
path produced by that game (or a constant W) to a narrowly defined race outcome.
Country labels never change a structural equation or productivity coefficient.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Optional

import numpy as np


@dataclass(frozen=True)
class RaceSpec:
    years: int = 60
    initial_gap: float = 5.
    second_rival_size: float = .8
    growth: tuple[float, float, float] = (.03, .04, .07)
    chips: float = 1.
    power: float = 1.
    rival_w: float = .6
    domains: int = 4
    focus: bool = False
    depreciation: float = .03
    stock_threshold: float = 5.

    def __post_init__(self):
        if self.years < 1 or self.domains < 1:
            raise ValueError('years and domains must be positive')
        if self.initial_gap <= 0 or self.second_rival_size <= 0:
            raise ValueError('initial sizes must be positive')
        if not (0 <= self.rival_w <= 1 and 0 <= self.depreciation < 1):
            raise ValueError('W/depreciation outside their physical bounds')
        if min(self.chips, self.power) < 0 or min(self.growth) <= -1:
            raise ValueError('capacity/growth must be nonnegative/greater than -1')
        if self.stock_threshold <= 0:
            raise ValueError('positive target required')


def catch_up_time(leader: float, follower: float, leader_growth: float,
                  follower_growth: float) -> float:
    """Real-valued crossover with annually compounded resource growth."""
    if min(leader, follower) <= 0 or min(leader_growth, follower_growth) <= -1:
        raise ValueError('positive resources and growth > -1 required')
    if follower >= leader:
        return 0.
    if follower_growth <= leader_growth:
        return math.inf
    return math.log(leader / follower) / math.log((1 + follower_growth) / (1 + leader_growth))


def shock_paths(n: int, years: int, seed: int, sigma: float = .15,
                persistence: float = .65, common_share: float = .5) -> np.ndarray:
    """Fixed tensors indexed by seed, year, country and resource, shared by policies.

    AR(1) log shocks start in their stationary distribution. Each resource has a
    common and a country component; subtracting sigma²/2 gives E[multiplier]=1.
    RNG streams have fixed keys and are not consumed by policy-dependent branches.
    """
    if not (n > 0 and years > 0 and sigma >= 0 and 0 <= persistence < 1 and 0 <= common_share <= 1):
        raise ValueError('invalid shock specification')
    common_rng = np.random.default_rng(np.random.SeedSequence([seed, 2101]))
    local_rng = np.random.default_rng(np.random.SeedSequence([seed, 2102]))
    common = common_rng.standard_normal((n, years, 1, 3))
    local = local_rng.standard_normal((n, years, 3, 3))
    scale = math.sqrt(1 - persistence ** 2)
    for t in range(1, years):
        common[:, t] = persistence * common[:, t - 1] + scale * common[:, t]
        local[:, t] = persistence * local[:, t - 1] + scale * local[:, t]
    normal = math.sqrt(common_share) * common + math.sqrt(1 - common_share) * local
    return np.exp(sigma * normal - .5 * sigma ** 2)


def capacity_paths(spec: RaceSpec, shocks: np.ndarray) -> np.ndarray:
    """Annual physical capacities: min(finance capacity, chips capacity, power capacity).

    The three inputs are normalized into the same usable-capacity unit before
    taking their minimum. The follower's chip and power factors are scenario
    assumptions, not estimates of actual Russian constraints.
    """
    if shocks.ndim != 4 or shocks.shape[1:] != (spec.years, 3, 3):
        raise ValueError('shocks must have shape (paths, years, 3 countries, 3 inputs)')
    if not np.all(np.isfinite(shocks)) or np.any(shocks < 0):
        raise ValueError('physical resource multipliers must be finite and nonnegative')
    sizes = np.array([1., spec.second_rival_size, 1 / spec.initial_gap])
    trajectory = sizes[None, :] * (1 + np.asarray(spec.growth))[None, :] ** np.arange(spec.years)[:, None]
    factors = np.ones((3, 3))
    factors[2] = [1., spec.chips, spec.power]
    return np.min(shocks * factors[None, None, :, :], axis=3) * trajectory[None, :, :]


def stock_paths(capacity: np.ndarray, w, share: float, depreciation: float = .03) -> np.ndarray:
    """Zero initial stock; W may be scalar, per-path vector or full annual tensor."""
    capacity = np.asarray(capacity, dtype=float)
    if capacity.ndim != 2 or not (0 <= share <= 1 and 0 <= depreciation < 1):
        raise ValueError('capacity must be paths × years and coefficients bounded')
    w = np.asarray(w, dtype=float)
    if not np.all(np.isfinite(w)) or np.any((w < 0) | (w > 1)):
        raise ValueError('execution W must lie in [0,1]')
    if not np.all(np.isfinite(capacity)) or np.any(capacity < 0):
        raise ValueError('physical capacity must be finite and nonnegative')
    if w.ndim == 1:
        w = w[:, None]
    realized = np.broadcast_to(w, capacity.shape) * share * capacity
    stocks = np.empty_like(realized)
    last = np.zeros(capacity.shape[0])
    for t in range(capacity.shape[1]):
        last = (1 - depreciation) * last + realized[:, t]
        stocks[:, t] = last
    return stocks


def first_crossing(stocks: np.ndarray, threshold: float) -> np.ndarray:
    """Years 1..H; H+1 is the explicit 'not attained in the observation window'."""
    attained = stocks >= threshold
    return np.where(np.any(attained, axis=1), attained.argmax(axis=1) + 1, stocks.shape[1] + 1)


def critical_w(spec: RaceSpec, capacities: np.ndarray) -> np.ndarray:
    """Exact pathwise minimum constant W for a strictly earlier domain milestone.

    There are no statistical or bisection approximations here: the follower's
    stock is linear in W. A tie in observed crossing year is not a win. Infinite
    values explicitly retain paths impossible even with arbitrary finite W.
    Values >1 retain paths outside the feasible execution interval.
    """
    if capacities.ndim != 3 or capacities.shape[1:] != (spec.years, 3):
        raise ValueError('capacities must have shape (paths, years, 3)')
    rival_t = np.minimum(
        first_crossing(stock_paths(capacities[:, :, 0], spec.rival_w, 1 / spec.domains, spec.depreciation), spec.stock_threshold),
        first_crossing(stock_paths(capacities[:, :, 1], spec.rival_w, 1 / spec.domains, spec.depreciation), spec.stock_threshold),
    )
    share = 1. if spec.focus else 1 / spec.domains
    full_stock = stock_paths(capacities[:, :, 2], 1., share, spec.depreciation)
    allowed = np.arange(1, spec.years + 1)[None, :] < rival_t[:, None]
    available = np.max(np.where(allowed, full_stock, 0.), axis=1)
    result = np.full(capacities.shape[0], np.inf)
    np.divide(spec.stock_threshold, available, out=result, where=available > 0)
    return result


def required_w(bounds: np.ndarray, probability: float) -> Optional[float]:
    """Smallest empirical W reaching at least p; None means infeasible in [0,1]."""
    if not (0 < probability <= 1) or len(bounds) == 0:
        raise ValueError('probability must be in (0,1] and sample nonempty')
    rank = max(0, math.ceil(len(bounds) * probability) - 1)
    value = float(np.partition(bounds, rank)[rank])
    return value if math.isfinite(value) and value <= 1. else None


def wilson_interval(successes: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n <= 0 or not 0 <= successes <= n:
        raise ValueError('valid binomial counts required')
    p = successes / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    radius = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (0. if successes == 0 else max(0., center - radius),
            1. if successes == n else min(1., center + radius))


def evaluate_w(bounds: np.ndarray, w: Optional[float]) -> dict:
    if w is None:
        return {'w': None, 'wins': None, 'n': int(len(bounds)), 'probability': None, 'ci95': None}
    n = len(bounds)
    wins = int(np.count_nonzero(bounds <= w))
    return {'w': float(w), 'wins': wins, 'n': n, 'probability': wins / n,
            'ci95': list(wilson_interval(wins, n))}


def gdp_paths(capacity: np.ndarray, w, focus: bool, domains: int = 4,
              initial_output: float = 1., base_growth: float = .03,
              depreciation: float = .03, ai_productivity: float = .02) -> np.ndarray:
    """Optional aggregate-output diagnostic, not the country's macroeconomic model.

    All domains count equally: diversified mean log capability is log(1+C/K),
    focused mean is log(1+C)/K. A niche winner therefore gets no hidden general-
    intelligence multiplier. Exogenous capacity paths do not feed back from GDP;
    the separate political model supplies its own endogenous macro results.
    """
    if domains < 1 or initial_output <= 0 or base_growth <= -1 or ai_productivity < 0:
        raise ValueError('invalid aggregate-output diagnostic')
    aggregate_stock = stock_paths(capacity, w, 1., depreciation)
    capability = np.log1p(aggregate_stock) / domains if focus else np.log1p(aggregate_stock / domains)
    year = np.arange(1, capacity.shape[1] + 1)
    return initial_output * (1 + base_growth) ** year[None, :] * np.exp(ai_productivity * np.cumsum(capability, axis=1))


def gdp_critical_w(spec: RaceSpec, capacities: np.ndarray, ai_productivity: float = .02,
                   iterations: int = 34) -> np.ndarray:
    """Smallest W overtaking BOTH rival outputs at any annual observation ≤H.

    Monotone bisection error ≤2**(-iterations). This is a separate outcome from
    the single-domain AI race; the same trajectory and all-domain accounting apply.
    """
    rival = np.maximum(
        gdp_paths(capacities[:, :, 0], spec.rival_w, False, spec.domains, 1., spec.growth[0], spec.depreciation, ai_productivity),
        gdp_paths(capacities[:, :, 1], spec.rival_w, False, spec.domains, spec.second_rival_size, spec.growth[1], spec.depreciation, ai_productivity),
    )

    def overtakes(w):
        follower = gdp_paths(capacities[:, :, 2], w, spec.focus, spec.domains, 1 / spec.initial_gap,
                             spec.growth[2], spec.depreciation, ai_productivity)
        return np.any(follower > rival, axis=1)

    lo = np.zeros(capacities.shape[0])
    hi = np.ones(capacities.shape[0])
    possible = overtakes(hi)
    already = overtakes(lo)
    for _ in range(iterations):
        middle = (lo + hi) / 2
        success = overtakes(middle)
        hi = np.where(success, middle, hi)
        lo = np.where(success, lo, middle)
    return np.where(already, 0., np.where(possible, hi, np.inf))


def evaluate_execution_paths(spec: RaceSpec, capacities: np.ndarray, execution: np.ndarray) -> dict:
    """Bridge from a political run: execution shape (paths, years, 3 countries).

    This function accepts actual annual W, not a regime-name multiplier. It does
    not collapse an early/late execution trajectory to an arithmetic mean.
    """
    if execution.shape != capacities.shape:
        raise ValueError('execution and capacities must have the same shape')
    crossing = []
    for country in range(3):
        share = 1. if country == 2 and spec.focus else 1 / spec.domains
        stock = stock_paths(capacities[:, :, country], execution[:, :, country], share, spec.depreciation)
        crossing.append(first_crossing(stock, spec.stock_threshold))
    crossing = np.stack(crossing, axis=1)
    rival_first = np.min(crossing[:, :2], axis=1)
    wins = (crossing[:, 2] < rival_first) & (crossing[:, 2] <= spec.years)
    ties = (crossing[:, 2] == rival_first) & (crossing[:, 2] <= spec.years)
    n = len(wins)
    return {'wins': int(wins.sum()), 'ties': int(ties.sum()), 'n': n,
            'probability': float(wins.mean()), 'ci95': list(wilson_interval(int(wins.sum()), n)),
            'unattained': int(np.count_nonzero(np.min(crossing, axis=1) > spec.years))}
