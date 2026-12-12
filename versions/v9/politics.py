"""Project-observable rules and a dimensionless strategic power continuation.

Current monetary project NPVs are supplied by the macro evaluator once. The
future proxy below contains influence rewards only: it neither repeats those
cash NPVs nor claims to solve the full macroeconomic Bellman problem.
"""
from __future__ import annotations

from functools import lru_cache
import itertools
import numpy as np

from versions.v7.politics import sequential_outcome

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
    """
    def __init__(self, c, alpha, execution, rules=None, settings=None, rule_cost=0.):
        settings = dict(settings or {})
        self.grid = int(settings.get("grid", 10))
        self.horizon = int(settings.get("horizon", 6))
        self.future_steps = self.horizon-1
        self.discount = float(c["discount"])
        self.persistence = float(c["persistence"])
        self.influence = float(settings.get("influence", 1.))
        self.rule_cost = float(rule_cost)
        bias = float(settings.get("recipient_bias", 1.))
        if (self.horizon < 1 or not 0 <= self.discount <= 1 or not 0 <= self.persistence <= 1
                or not np.isfinite(self.influence) or self.influence < 0
                or not np.isfinite(self.rule_cost) or not 0 <= self.rule_cost <= 1
                or not np.isfinite(bias) or bias < 0):
            raise ValueError("invalid political horizon/rates/influence/cost")
        self.alpha = np.ascontiguousarray(alpha, dtype=float)
        self.execution = np.ascontiguousarray(execution, dtype=float)
        if (self.alpha.shape != (2, 3) or self.execution.shape != (2, 3)
                or not np.isfinite(self.alpha).all() or not np.isfinite(self.execution).all()
                or np.any((self.alpha < 0) | (self.alpha > 1))
                or np.any((self.execution < 0) | (self.execution > 1))):
            raise ValueError("alpha/execution must be probabilities with shape (2, 3)")
        self.success = self.alpha*self.execution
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
        probability = np.empty((self.S, self.P))
        for r, (donor, recipient) in enumerate(self.projects):
            probability[:, r] = self.weights[:, donor]*self.weights[:, recipient]**bias
        totals = probability.sum(axis=1, keepdims=True)
        unstable = ((~np.isfinite(totals[:, 0]))
                    | np.any(probability < np.finfo(float).tiny, axis=1))
        if unstable.any():
            # Every mathematical weight is positive. Subnormal/zero weights
            # lose relative precision even when their sum remains positive.
            # Normalize these rows in logs; keep the ordinary path bitwise unchanged.
            # Center recipient logs before multiplying even for huge finite bias.
            log_weights = np.log(self.weights[unstable])
            donors, recipients = np.asarray(self.projects).T
            recipient_logs = log_weights[:, recipients]
            recipient_logs = recipient_logs-recipient_logs.max(axis=1, keepdims=True)
            with np.errstate(over='ignore', under='ignore'):
                log_probability = log_weights[:, donors]+bias*recipient_logs
                log_probability -= log_probability.max(axis=1, keepdims=True)
                probability[unstable] = np.exp(log_probability)
            totals[unstable] = probability[unstable].sum(axis=1, keepdims=True)
        probability /= totals
        self.project_probability = np.ascontiguousarray(probability)
        self.cdf = np.ascontiguousarray(np.cumsum(probability, axis=1))
        self.cdf[:, -1] = 1.
        self.project_cdf = self.cdf
        self.ballots = np.empty((self.S, 9, 4, 4, 4), dtype=np.int8)
        for vote in itertools.product(range(4), repeat=3):
            totals = np.stack([self.states[:, np.array(vote) == m].sum(axis=1)
                               for m in range(4)], axis=1)
            winner = totals.argmax(axis=1)
            for cid, quorum in enumerate(self.quorums):
                valid = totals.max(axis=1) >= quorum*self.grid-1e-10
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
        # With no financial rewards or costs, previous execution mode has no
        # effect in this proxy. Solve that exact smaller state, then expose a
        # repeated old-mode axis for the shared C ABI/current continuation.
        V = np.zeros((self.G, 3, 2, self.S, 3))
        policy = np.full((self.G, 3, 2, self.S, self.P), 3, dtype=np.int8)
        state_ids = np.arange(self.S)[None, :]
        flat_ids = np.arange(self.G*self.S)
        w = self.weights
        for _depth in range(self.future_steps):
            Vnew = np.zeros_like(V)
            for rotation in range(3):
                order = tuple((rotation+i) % 3 for i in range(3))
                nxt = (rotation+1) % 3
                for z in range(2):
                    EV = self.persistence*V[:, nxt, z]+(1-self.persistence)*V[:, nxt, 1-z]
                    p = self.success[z]
                    for r in range(self.P):
                        ns = self.transitions[:, r]
                        cid = self.selectors[:, z, :, r]
                        authority = self.authorities[cid]
                        expected_w = w[:, None, :]+p[None, :, None]*(w[ns]-w)[:, None, :]
                        rights = np.broadcast_to(expected_w, (self.G, self.S, 3, 3)).copy()
                        rights[:, :, 2, :] = ((1-authority[:, :, None])*rights[:, :, 2, :]
                                              + authority[:, :, None]*self.coordinator[None, :, :])
                        continuation = ((1-p)[None, None, :, None]*EV[:, :, None, :]
                                        + p[None, None, :, None]*EV[:, ns, None, :])
                        value = rights+self.discount*continuation
                        pause = w[None, :, :]+self.discount*EV
                        value = np.concatenate((value, pause[:, :, None, :]), axis=2)
                        ballots = self.ballots[state_ids, cid].reshape(self.G*self.S, 4, 4, 4)
                        flat_value = value.reshape(self.G*self.S, 4, 3)
                        chosen = sequential_outcome(ballots, flat_value, order)
                        policy[:, rotation, z, :, r] = chosen.reshape(self.G, self.S)
                        Vnew[:, rotation, z] += (flat_value[flat_ids, chosen].reshape(self.G, self.S, 3)
                                                * self.project_probability[None, :, r, None])
            V = Vnew
        values = np.ascontiguousarray(np.repeat(V[..., None, :], 3, axis=-2))
        policies = np.ascontiguousarray(np.repeat(policy[..., None, :], 3, axis=-2), dtype=np.int8)
        return values, policies

    def power_outcome_values(self, rule_id, rotation, climate, state, old_mode, project,
                             productive_probability):
        """Current + H−1 future influence units; no influence scale applied."""
        p = np.asarray(productive_probability, dtype=float)
        if p.shape == (3,):
            p = np.r_[p, 0.]
        if (p.shape != (4,) or not np.isfinite(p).all()
                or np.any((p < 0) | (p > 1)) or p[3] != 0):
            raise ValueError("three productive probabilities and a zero pause probability required")
        w = self.weights[state]
        ns = int(self.transitions[state, project])
        rights = w[None, :]+p[:, None]*(self.weights[ns]-w)[None, :]
        cid = self.current_constitution(rule_id, climate, state, project)
        a = self.authorities[cid]
        rights[2] = (1-a)*rights[2]+a*self.coordinator[state]
        nxt = (rotation+1) % 3
        V = self.power_values[rule_id, nxt]
        EV = self.persistence*V[climate]+(1-self.persistence)*V[1-climate]
        continuation = np.empty((4, 3))
        for mode in range(3):
            continuation[mode] = (1-p[mode])*EV[state, mode]+p[mode]*EV[ns, mode]
        continuation[3] = EV[state, old_mode]
        return rights+self.discount*continuation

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
        value = self.current_values(rule_id, rotation, climate, state, old_mode, project,
                                    cash_pv, expected_transfers, productive_probability,
                                    budget, influence)
        cid = self.current_constitution(rule_id, climate, state, project)
        order = tuple((rotation+i) % 3 for i in range(3))
        return int(sequential_outcome(self.ballots[state, cid][None], value[None], order)[0])
