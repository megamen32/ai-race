"""Finite institutional rules and exact small coalition games.

Actors retain their identities when the office changes hands. The incumbent is
always a required proposer, but owns no votes beyond their economic control.
The continuous simulation uses a .1 control floor. The 84/126 lattice counts
refer only to the separate positive .1-grid audit, not the dynamic state space.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from functools import lru_cache
from itertools import product
import math
import numpy as np

SUPPORT = (.3, .4, .5, .67, .8)
TRIGGERS = ('donor_largest', 'near_threshold', 'behind')


@dataclass(frozen=True, order=True)
class Rule:
    s: float = .5
    purge: bool = False
    r: float = .51
    te: int = 4
    se: float = 0.
    tau: int = 0
    trigger: str = 'donor_largest'

    def __post_init__(self):
        if (self.s not in SUPPORT or not isinstance(self.purge, bool)
            or self.r not in (0., .51, .67) or self.te not in (0, 4, 8, 12)
            or self.se not in (0., .3, .4) or self.tau not in (0, 1, 2, 4, 8)
            or self.trigger not in TRIGGERS):
            raise ValueError('invalid finite institutional rule')
        if self.se and self.se >= self.s:
            raise ValueError('emergency threshold must be lower than ordinary support')
        if not self.se and (self.tau or self.trigger != TRIGGERS[0]):
            raise ValueError('inactive emergency coordinates must be canonical')

    @property
    def family(self):
        if self.s >= .5 and not self.purge and self.r and self.te and not self.se:
            return 'D'
        if self.s <= .5 and not self.r and not self.te:
            return 'T'
        return 'H'

    def vector(self):
        return (self.s, int(self.purge), self.r, self.te, self.se,
                self.tau, TRIGGERS.index(self.trigger), 0)

    def describe(self):
        return dict(asdict(self), family=self.family)


def catalog():
    ordinary = [Rule(s, purge, r, te) for s, purge, r, te in
                product(SUPPORT, (False, True), (0., .51, .67), (0, 4, 8, 12))]
    emergency = [Rule(s, purge, r, te, se, tau, trigger)
                 for s, purge, r, te, se, tau, trigger in
                 product(SUPPORT, (False, True), (0., .51, .67), (0, 4, 8, 12),
                         (.3, .4), (0, 1, 2, 4, 8), TRIGGERS) if se < s]
    return tuple(sorted(ordinary + emergency))


def initial_control(groups=3):
    if groups not in (3, 5):
        raise ValueError('three or five nonleader groups required')
    return np.array([.3, .3, .2, .2] if groups == 3 else [.3, .2, .2, .1, .1, .1])


def lattice_count(groups=3, units=10):
    """Positive integer compositions: each actor owns at least one unit."""
    if groups not in (3, 5) or units < groups+1:
        raise ValueError('invalid positive-share lattice')
    return math.comb(units-1, groups)


def _shares(control):
    c = np.asarray(control, dtype=float)
    if (c.ndim != 1 or len(c) not in (4, 6) or not np.isfinite(c).all()
        or np.any(c < 0) or not np.isclose(c.sum(), 1, rtol=0, atol=1e-12)):
        raise ValueError('four or six nonnegative shares summing to one required')
    return c


def _actor_arrays(control, k):
    c = _shares(control)
    k = np.asarray(k, dtype=float)
    if k.shape != c.shape or not np.isfinite(k).all() or np.any((k < 0) | (k > 1)):
        raise ValueError('bounded entrenchment array required')
    return c, k


def entrenchment_step(control, k, delta):
    c, k = _actor_arrays(control, k)
    if not 0 <= delta <= 1:
        raise ValueError('delta must lie in [0,1]')
    return (1-delta)*k + delta*c


def pivotal_weights(control, leader, threshold):
    """Exact Shapley-Shubik weights for mandatory-incumbent support voting."""
    c = _shares(control)
    n = len(c)
    if leader not in range(n) or not 0 < threshold <= 1:
        raise ValueError('invalid incumbent or support threshold')
    values = np.zeros(1 << n, dtype=np.int8)
    for mask in range(1 << n):
        support = sum(c[i] for i in range(n) if mask & (1 << i))
        values[mask] = bool(mask & (1 << leader)) and support+1e-12 >= threshold
    result = np.zeros(n)
    for i in range(n):
        for mask in range(1 << n):
            if mask & (1 << i):
                continue
            size = mask.bit_count()
            factor = math.factorial(size)*math.factorial(n-size-1)/math.factorial(n)
            result[i] += factor * (values[mask | (1 << i)]-values[mask])
    return result


@dataclass(frozen=True)
class Endorsement:
    passed: bool
    accepted: tuple[int, ...]
    support: float


def sequential_endorsement(control, proposer, threshold, coalition, utilities,
                           *, reject_utilities=None, epsilon=1e-10):
    """Exact backward induction; indifferent actors decline endorsement.

    The proposer counts once. Every invited actor chooses yes/no anticipating
    the later choices. Passing/rejecting utilities are fixed for the proposal;
    there are no secret side payments or membership bonuses. Coalition order
    is the provided order, normally a public annual rotation of actor identity.
    """
    c = _shares(control)
    n = len(c)
    coalition = tuple(coalition)
    u = np.asarray(utilities, dtype=float)
    z = np.zeros(n) if reject_utilities is None else np.asarray(reject_utilities, dtype=float)
    if (proposer not in range(n) or not 0 < threshold <= 1
        or len(set(coalition)) != len(coalition) or proposer in coalition
        or any(i not in range(n) for i in coalition) or u.shape != c.shape
        or z.shape != c.shape or not np.isfinite(u).all() or not np.isfinite(z).all()
        or not math.isfinite(epsilon) or epsilon <= 0):
        raise ValueError('invalid sequential coalition game')

    @lru_cache(None)
    def solve(position, mask):
        if position == len(coalition):
            support = c[proposer] + sum(c[i] for i in coalition if mask & (1 << i))
            return bool(support+1e-12 >= threshold), mask
        actor = coalition[position]
        no = solve(position+1, mask)
        yes = solve(position+1, mask | (1 << actor))
        uy = u[actor] if yes[0] else z[actor]
        un = u[actor] if no[0] else z[actor]
        return yes if uy > un+epsilon else no

    passed, mask = solve(0, 0)
    accepted = tuple(i for i in coalition if mask & (1 << i))
    return Endorsement(passed, accepted, float(c[proposer]+sum(c[i] for i in accepted)))


def sabotage_factor(control, k, losers, compensated, beta):
    c, k = _actor_arrays(control, k)
    losers, compensated = set(losers), set(compensated)
    if (not math.isfinite(beta) or beta < 0 or
        any(i not in range(len(c)) for i in losers | compensated)):
        raise ValueError('invalid sabotage inputs')
    return math.exp(-beta*sum(c[i]*(1+k[i]) for i in losers-compensated))


def compensation_required(control_loss, k, influence, control_weight, discount, horizon):
    """Control-rent compensation in units of one annual project fund.

    This compensates the material control loss only. A recipient can still
    reject because of formal pivotal power or career concerns. A smaller
    payment remains a real fiscal expense but does not suppress sabotage.
    """
    vals = (control_loss, k, influence, control_weight, discount, horizon)
    if (not all(math.isfinite(x) for x in vals) or control_loss < 0 or influence < 0
        or not 0 <= k <= 1 or not 0 <= control_weight <= 1
        or not 0 < discount <= 1 or horizon < 1 or int(horizon) != horizon):
        raise ValueError('invalid compensation inputs')
    ann = horizon if discount == 1 else -math.expm1(horizon*math.log(discount))/(1-discount)
    return (1+k)*influence*control_weight*control_loss*ann


def purge_probability(leader_control, target_control, target_k, m):
    if (not all(math.isfinite(x) for x in (leader_control, target_control, target_k, m))
        or min(leader_control, target_control, target_k) < 0 or m <= 0):
        raise ValueError('invalid contest')
    a = leader_control**m
    b = (target_control*(1+target_k))**m
    if a+b <= 0:
        raise ValueError('empty contest')
    return a/(a+b)


def representative_ids(rules, limit=96):
    """Data-independent starts, with every pure D/T retained."""
    ids = {i for i, r in enumerate(rules) if r.family in ('D', 'T')}
    ids.update(int(i) for i in np.linspace(0, len(rules)-1, limit, dtype=int))
    return sorted(ids)


def neighbors(rule, rules):
    base = rule.vector()
    return [i for i, r in enumerate(rules)
            if sum(a != b for a, b in zip(base, r.vector())) <= 1]
