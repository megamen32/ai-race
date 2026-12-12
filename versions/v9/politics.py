"""Project-observable rules and a dimensionless strategic power continuation.

Current monetary project NPVs are supplied by the macro evaluator once. The
future proxy below contains influence rewards only: it neither repeats those
cash NPVs nor claims to solve the full macroeconomic Bellman problem.
"""
from __future__ import annotations

from functools import lru_cache
from fractions import Fraction
import itertools
import numpy as np

from versions.v7.politics import sequential_outcome
from versions.v9.exact import (
    binary_fraction, decimal_fraction, integer_bias, project_arrays,
    project_fractions, rate_fractions, scaled_floats, scaled_float_bounds, solve_power,
)

FEATURES = ("constant", "climate", "donor_largest", "hhi_reduces")
CONSTITUTIONS = tuple(itertools.product((.51, .67, 1.), (0., .25, .5)))


@lru_cache(maxsize=16)
def _geometry(grid):
    if not isinstance(grid, (int, np.integer)) or grid < 3:
        raise ValueError("control grid must be an integer >= 3")
    states = np.array([(a, b, grid-a-b) for a in range(1, grid-1)
                       for b in range(1, grid-a)], dtype=np.int32)
    index = {tuple(row): i for i, row in enumerate(states)}
    projects = tuple(itertools.permutations(range(3), 2))
    transitions = np.empty((len(states), len(projects)), dtype=np.int32)
    for s, shares in enumerate(states):
        for r, (donor, recipient) in enumerate(projects):
            target = shares.copy()
            if target[donor] > 1:
                target[donor] -= 1
                target[recipient] += 1
            transitions[s, r] = index[tuple(target)]
    states.setflags(write=False)
    transitions.setflags(write=False)
    return states, index, projects, transitions


def normalize_rule(rule):
    try:
        feature, off, on = rule["feature"], rule["off"], rule["on"]
    except (KeyError, TypeError) as exc:
        raise ValueError("rule requires feature, off and on") from exc
    if feature not in FEATURES or any(not isinstance(x, (int, np.integer))
                                      or isinstance(x, (bool, np.bool_))
                                      or not 0 <= x < 9 for x in (off, on)):
        raise ValueError("invalid rule feature or constitution ID")
    if feature == "constant" and off != on:
        raise ValueError("constant rule must use one constitution")
    return feature, int(off), int(on)


def selection_table(rule, states, transitions, projects):
    """Return actual constitution IDs, axes (climate, control, project)."""
    feature, off, on = normalize_rule(rule)
    states = np.asarray(states)
    transitions = np.asarray(transitions)
    S, P = len(states), len(projects)
    if transitions.shape != (S, P):
        raise ValueError("control/project geometry does not match")
    if feature == "constant":
        flag = np.zeros((2, S, P), dtype=bool)
    elif feature == "climate":
        flag = np.broadcast_to(np.array([False, True])[:, None, None], (2, S, P))
    elif feature == "donor_largest":
        donors = np.array([d for d, _ in projects])
        # All tied largest holders qualify, with no arbitrary identity choice.
        selected = states[:, donors] == states.max(axis=1)[:, None]
        flag = np.broadcast_to(selected, (2, S, P))
    else:
        # Integer sums of squared control units avoid floating threshold ties.
        before = (states.astype(np.int64)**2).sum(axis=1)
        after = (states[transitions].astype(np.int64)**2).sum(axis=2)
        flag = np.broadcast_to(after < before[:, None], (2, S, P))
    return np.ascontiguousarray(np.where(flag, on, off), dtype=np.int8)


def rule_catalog(family="project", grid=10):
    """9 constants; 81 climate rules; 225 full-table-distinct rules at grid10."""
    if family not in ("constant", "climate", "project"):
        raise ValueError("family must be constant, climate or project")
    states, _, projects, transitions = _geometry(grid)
    candidates = [dict(feature="constant", off=i, on=i) for i in range(9)]
    features = () if family == "constant" else ("climate",)
    if family == "project":
        features += ("donor_largest", "hhi_reduces")
    for feature in features:
        candidates.extend(dict(feature=feature, off=a, on=b)
                          for a, b in itertools.product(range(9), repeat=2) if a != b)
    result, seen = [], set()
    for rule in candidates:
        signature = selection_table(rule, states, transitions, projects).tobytes()
        if signature not in seen:
            result.append(rule)
            seen.add(signature)
    return result


rules = rule_catalog


def fixed_return_cash(expected_productive, expected_overhead, roi=1.6):
    """Old aggregate current-money formula, before compensation redistribution.

    The caller supplies expectations in one consistent monetary unit. Transfers
    are allocated separately as (donor_indicator - current_weight) * transfer.
    """
    j, o = np.asarray(expected_productive, dtype=float), np.asarray(expected_overhead, dtype=float)
    if j.shape != o.shape or not np.isfinite(j).all() or not np.isfinite(o).all() or not np.isfinite(roi):
        raise ValueError("finite matching current project expectations required")
    return (roi-1.)*j-o


class ProjectPoliticalTables:
    """Power-only future voting game plus helpers for the current ballot.

    horizon counts the current ballot: horizon=6 means five future proxy steps.
    The proxy assumes a positive reference project budget, hence control success
    uses alpha*execution and does not forecast credit, monetary costs or fees.
    Actual fee memory belongs to the macro state, as previous constitution ID.

    Exact optimization supports integer recipient_bias from 0 to 10000 and
    rejects workloads above its explicit memory budget. Omitted rates use the
    decimal configuration's exact consent polynomial. Explicit float rates are
    their exact binary64 values; pass Fractions to declare exact custom rates.
    """
    def __init__(self, c, alpha=None, execution=None, rules=None, settings=None, rule_cost=0.):
        settings = dict(settings or {})
        self.grid = int(settings.get("grid", 10))
        self.horizon = int(settings.get("horizon", 6))
        self.future_steps = self.horizon-1
        self.discount = float(c["discount"])
        self.persistence = float(c["persistence"])
        self.influence = float(settings.get("influence", 1.))
        self.rule_cost = float(rule_cost)
        self.recipient_bias = integer_bias(settings.get("recipient_bias", 1.))
        if (self.horizon < 1 or not 0 <= self.discount <= 1 or not 0 <= self.persistence <= 1
                or not np.isfinite(self.influence) or self.influence < 0
                or not np.isfinite(self.rule_cost) or not 0 <= self.rule_cost <= 1):
            raise ValueError("invalid political horizon/rates/influence/cost")
        self.exact_discount = decimal_fraction(c['discount'])
        self.exact_persistence = decimal_fraction(c['persistence'])
        if not 0 <= self.exact_discount <= 1 or not 0 <= self.exact_persistence <= 1:
            raise ValueError('exact discount/persistence must be probabilities')
        if alpha is None and execution is None:
            alpha, execution = rate_fractions(c)
        elif alpha is None or execution is None:
            raise ValueError('supply both alpha and execution, or omit both for canonical rates')
        self.alpha = np.ascontiguousarray(alpha, dtype=float)
        self.execution = np.ascontiguousarray(execution, dtype=float)
        if (self.alpha.shape != (2, 3) or self.execution.shape != (2, 3)
                or not np.isfinite(self.alpha).all() or not np.isfinite(self.execution).all()
                or np.any((self.alpha < 0) | (self.alpha > 1))
                or np.any((self.execution < 0) | (self.execution > 1))):
            raise ValueError("alpha/execution must be probabilities with shape (2, 3)")
        self.exact_alpha = tuple(tuple(binary_fraction(value) for value in row)
                                 for row in np.asarray(alpha, dtype=object))
        self.exact_execution = tuple(tuple(binary_fraction(value) for value in row)
                                     for row in np.asarray(execution, dtype=object))
        if any(not 0 <= value <= 1 for matrix in (self.exact_alpha, self.exact_execution)
               for row in matrix for value in row):
            raise ValueError('exact alpha/execution must be probabilities')
        self.success = np.array([[float(a*e) for a, e in zip(arow, erow)]
                                 for arow, erow in zip(self.exact_alpha, self.exact_execution)])
        states, self.index, self.projects, transitions = _geometry(self.grid)
        self.states = states.copy()
        self.transitions = np.ascontiguousarray(transitions)
        self.S, self.P = self.transitions.shape
        self.weights = np.ascontiguousarray(self.states/self.grid, dtype=float)
        self.coordinator = np.ascontiguousarray(np.eye(3)[self.weights.argmax(axis=1)])
        self.quorums = np.array([q for q, _ in CONSTITUTIONS], dtype=float)
        self.authorities = np.array([a for _, a in CONSTITUTIONS], dtype=float)
        supplied = rule_catalog(grid=self.grid) if rules is None else list(rules)
        if not supplied:
            raise ValueError("at least one institutional rule is required")
        self.rules = [dict(zip(("feature", "off", "on"), normalize_rule(rule))) for rule in supplied]
        self.selectors = np.ascontiguousarray([
            selection_table(rule, self.states, self.transitions, self.projects)
            for rule in self.rules], dtype=np.int8)
        if len({s.tobytes() for s in self.selectors}) != len(self.rules):
            raise ValueError("duplicate full institutional selection table")
        self.G = len(self.rules)
        self.exact_project_probability = project_fractions(
            self.states, self.projects, self.recipient_bias)
        self.project_probability, self.cdf = project_arrays(self.exact_project_probability)
        self.project_cdf = self.cdf
        self.ballots = np.empty((self.S, 9, 4, 4, 4), dtype=np.int8)
        for vote in itertools.product(range(4), repeat=3):
            totals = np.stack([self.states[:, np.array(vote) == m].sum(axis=1)
                               for m in range(4)], axis=1)
            winner = totals.argmax(axis=1)
            for cid, quorum_numerator in enumerate((51, 51, 51, 67, 67, 67, 100, 100, 100)):
                valid = totals.max(axis=1)*100 >= quorum_numerator*self.grid
                self.ballots[(slice(None), cid)+vote] = np.where(valid, winner, 3)
        self.power_values, self.power_policy = self._solve_power()

    def initial(self, shares):
        a = tuple(shares)
        if a not in self.index:
            raise ValueError("initial shares must be positive units summing to the control grid")
        return self.index[a]

    def fee_fraction(self, current_constitution, previous_constitution):
        current = np.asarray(current_constitution)
        previous = np.asarray(previous_constitution)
        if (np.any(current != np.floor(current)) or np.any(previous != np.floor(previous))
                or np.any((current < 0) | (current >= 9))
                or np.any((previous < -1) | (previous >= 9))):
            raise ValueError("invalid current or previous constitution ID")
        fee = self.rule_cost*((previous >= 0) & (current != previous))
        return float(fee) if fee.ndim == 0 else fee

    def current_constitution(self, rule_id, climate, state, project):
        return int(self.selectors[rule_id, climate, state, project])

    def _solve_power(self):
        (self.power_numerators, self.power_denominator, policy,
         self.exact_gain_numerators, self.exact_gain_denominator) = solve_power(self)
        self.power_gains = np.ascontiguousarray(
            scaled_floats(self.exact_gain_numerators, self.exact_gain_denominator))
        self.power_gain_lower, self.power_gain_upper = scaled_float_bounds(
            self.exact_gain_numerators, self.exact_gain_denominator, self.power_gains)
        V = scaled_floats(self.power_numerators, self.power_denominator)
        values = np.ascontiguousarray(np.repeat(V[..., None, :], 3, axis=-2))
        policies = np.ascontiguousarray(np.repeat(policy[..., None, :], 3, axis=-2), dtype=np.int8)
        return values, policies

    def power_outcome_values(self, rule_id, rotation, climate, state, old_mode, project,
                             productive_probability):
        """Rounded display of exact current + H−1 influence; no influence scale."""
        advantage = self.power_advantages_exact(rule_id, rotation, climate, state,
                                                 project, productive_probability)
        nxt = (rotation+1) % 3
        V = self.power_numerators[rule_id, nxt]
        stay = self.exact_persistence
        baseline = [Fraction(int(self.states[state, player]), self.grid)+self.exact_discount*Fraction(
            stay.numerator*int(V[climate, state, player])
            +(stay.denominator-stay.numerator)*int(V[1-climate, state, player]),
            stay.denominator*self.power_denominator) for player in range(3)]
        return np.array([[float(baseline[player]+advantage[mode, player])
                          for player in range(3)] for mode in range(4)])

    def power_advantages_exact(self, rule_id, rotation, climate, state, project,
                               productive_probability):
        """Exact power advantage over pause, with no common baseline to cancel."""
        p = np.asarray(productive_probability, dtype=object)
        if p.shape == (3,):
            p = np.r_[p, 0]
        if p.shape != (4,):
            raise ValueError('three productive probabilities and a zero pause probability required')
        try:
            p = tuple(binary_fraction(value) for value in p)
        except (ValueError, OverflowError) as exc:
            raise ValueError('finite productive probabilities required') from exc
        if any(value < 0 or value > 1 for value in p) or p[3] != 0:
            raise ValueError('three productive probabilities and a zero pause probability required')
        next_state = int(self.transitions[state, project])
        cid = self.current_constitution(rule_id, climate, state, project)
        authority = Fraction(cid % 3, 4)
        nxt = (rotation+1) % 3
        gain = self.exact_gain_numerators[rule_id, nxt, climate, state, project]
        result = np.empty((4, 3), dtype=object)
        for player in range(3):
            weight = Fraction(int(self.states[state, player]), self.grid)
            change = Fraction(int(self.states[next_state, player]-self.states[state, player]), self.grid)
            exact_gain = Fraction(int(gain[player]), self.exact_gain_denominator)
            for mode in range(4):
                result[mode, player] = p[mode]*exact_gain
                if mode == 2:
                    result[mode, player] += authority*(int(self.coordinator[state, player])-weight-p[mode]*change)
        return result

    def current_values(self, rule_id, rotation, climate, state, old_mode, project,
                       cash_pv, expected_transfers, productive_probability,
                       budget=1., influence=None):
        """Cash inputs use the same currency; budget supplies one common unit.

        cash_pv includes ALL national costs once, either a macro consumption-NPV
        difference or fixed_return_cash. Compensation only reallocates that cash.
        Control weights share incremental project surplus, not all national wealth.
        """
        cash = np.asarray(cash_pv, dtype=float)
        transfer = np.asarray(expected_transfers, dtype=float)
        scale = self.influence if influence is None else float(influence)
        if (cash.shape != (4,) or transfer.shape != (4,) or not np.isfinite(cash).all()
                or not np.isfinite(transfer).all() or np.any(transfer < 0)
                or not np.isfinite(budget) or budget <= 0 or not np.isfinite(scale) or scale < 0):
            raise ValueError("finite four-outcome cash/transfer vectors and positive budget required")
        w = self.weights[state]
        donor = self.projects[project][0]
        incidence = np.eye(3)[donor]-w
        money = (cash[:, None]*w[None, :]+transfer[:, None]*incidence[None, :])/budget
        power = self.power_outcome_values(rule_id, rotation, climate, state, old_mode,
                                          project, productive_probability)
        return money+scale*power

    def choose_current(self, rule_id, rotation, climate, state, old_mode, project,
                       cash_pv, expected_transfers, productive_probability,
                       budget=1., influence=None):
        return self.choose_current_exact(rule_id, rotation, climate, state, old_mode, project,
                                          cash_pv, expected_transfers, productive_probability,
                                          budget, influence)

    def choose_current_exact(self, rule_id, rotation, climate, state, old_mode, project,
                             cash_pv, expected_transfers, productive_probability,
                             budget=1., influence=None):
        """Exact comparison of supplied float atoms and exact continuation gains.

        Float cash/transfer/probability inputs mean their exact binary64 values;
        Fraction inputs remain exact. No tolerance merges distinct preferences.
        The first action is retained only when utilities are genuinely equal.
        """
        cash = np.asarray(cash_pv, dtype=object)
        transfer = np.asarray(expected_transfers, dtype=object)
        if cash.shape != (4,) or transfer.shape != (4,):
            raise ValueError('four-outcome cash/transfer vectors required')
        try:
            cash = tuple(binary_fraction(value) for value in cash)
            transfer = tuple(binary_fraction(value) for value in transfer)
            budget = binary_fraction(budget)
            scale = binary_fraction(self.influence if influence is None else influence)
        except (ValueError, OverflowError) as exc:
            raise ValueError('finite cash/transfer vectors, positive budget and nonnegative influence required') from exc
        if any(value < 0 for value in transfer) or budget <= 0 or scale < 0:
            raise ValueError('nonnegative transfer/influence and positive budget required')
        value = self.power_advantages_exact(rule_id, rotation, climate, state, project,
                                            productive_probability)
        donor = self.projects[project][0]
        for mode in range(4):
            for player in range(3):
                weight = Fraction(int(self.states[state, player]), self.grid)
                incidence = int(player == donor)-weight
                money = ((cash[mode]-cash[3])*weight
                         +(transfer[mode]-transfer[3])*incidence)/budget
                value[mode, player] = money+scale*value[mode, player]
        cid = self.current_constitution(rule_id, climate, state, project)
        order = tuple((rotation+i) % 3 for i in range(3))
        return int(sequential_outcome(self.ballots[state, cid][None], value[None], order)[0])
