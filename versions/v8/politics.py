"""Finite voting game for precommitted, climate-contingent constitutions.

A rule is two pairs (quorum, temporary authority), for calm/resistance.
Groups foresee the *conditional* rule in their finite-horizon continuation.
Changing the actual pair consumes rule_cost of one normalized strategic fund,
including when this year's vote postpones the project. This is a separate
model extension; the historical v7 module remains unchanged.
"""
from functools import lru_cache
import itertools
import numpy as np
from versions.v7.politics import PoliticalGame, sequential_outcome


def rule_pairs():
    return tuple(itertools.product((.51, .67, 1.), (0., .25, .5)))


def rules():
    return [dict(calm=dict(quorum=q0, authority=a0),
                 resistance=dict(quorum=q1, authority=a1))
            for (q0, a0), (q1, a1) in itertools.product(rule_pairs(), repeat=2)]


def normalize_rule(rule):
    pairs = tuple((float(rule[z]["quorum"]), float(rule[z]["authority"]))
                  for z in ("calm", "resistance"))
    if any(not .5 < q <= 1 or not 0 <= a <= 1 for q, a in pairs):
        raise ValueError("invalid conditional constitution")
    return pairs


class DynamicPoliticalGame(PoliticalGame):
    def __init__(self, alpha, execution, overhead, comp, switch, persistence,
                 rule, rule_cost=0., discount=.95, grid=10, horizon=6,
                 influence=1., roi=1.6, recipient_bias=1.):
        if not np.isfinite(rule_cost) or not 0 <= rule_cost <= 1:
            raise ValueError("rule_cost must be a finite fraction in [0, 1]")
        pairs = normalize_rule(rule)
        q0, authority0 = pairs[0]
        # Reuse v7's state/project construction and ballot-tree convention.
        super().__init__(alpha, execution, overhead, comp, switch, persistence,
                         discount, grid, 1, q0, influence, authority0, roi,
                         recipient_bias)
        self.horizon = horizon
        if horizon < 1:
            raise ValueError("horizon must be positive")
        self.rule = rule
        self.pairs = pairs
        self.rule_cost = rule_cost
        self.fees = np.array([[rule_cost * (pairs[z] != pairs[oldz])
                               for oldz in range(2)] for z in range(2)])
        self.rule_changed = np.array([[pairs[z] != pairs[oldz]
                                       for oldz in range(2)] for z in range(2)],
                                     dtype=np.int32)
        w = self.weights
        S, P = len(self.states), len(self.projects)
        ballots = []
        for quorum, _ in pairs:
            outcomes = np.empty((S, 4, 4, 4), dtype=np.int8)
            for vote in itertools.product(range(4), repeat=3):
                totals = np.stack([self.states[:, np.array(vote) == m].sum(axis=1)
                                   for m in range(4)], axis=1)
                winner = totals.argmax(axis=1)
                valid = totals.max(axis=1) >= quorum * grid - 1e-10
                outcomes[(slice(None),) + vote] = np.where(valid, winner, 3)
            ballots.append(outcomes)
        self.ballots = np.asarray(ballots)
        self.policy = np.empty((3, 2, 2, S, 3, P), dtype=np.int8)
        # rotation, climate, previous climate, resource-control state,
        # previous execution mode, group receiving utility.
        V = np.zeros((3, 2, 2, S, 3, 3))
        modes = np.arange(3)
        compensation = np.array([0., comp, 0.])
        coordinator = np.eye(3)[w.argmax(axis=1)]
        for _depth in range(horizon):
            Vnew = np.zeros_like(V)
            for rotation in range(3):
                order = tuple((rotation + i) % 3 for i in range(3))
                nxt = (rotation + 1) % 3
                for z in range(2):
                    # Even a pause advances the rule memory to current z.
                    EV = persistence * V[nxt, z, z] + (1 - persistence) * V[nxt, 1-z, z]
                    a = np.asarray(alpha[z])
                    ex = a * np.asarray(execution[z])
                    authority = pairs[z][1]
                    for oldz in range(2):
                        fee = self.fees[z, oldz]
                        for old in range(3):
                            O = np.minimum(1., np.asarray(overhead) + switch * (modes != old) + fee)
                            T = a * np.minimum(compensation, np.maximum(1 - O, 0))
                            available = np.maximum(1 - O - compensation, 0)
                            J = ex * available
                            # Control moves only if productive budget survives.
                            success = ex * (available > 0)
                            for r, (donor, _recipient) in enumerate(self.projects):
                                ns = self.transitions[:, r]
                                wn = w[ns]
                                ew = w[:, None, :] + success[None, :, None] * (wn - w)[:, None, :]
                                money = (w[:, None, :] * ((roi - 1) * J - O - T)[None, :, None]
                                         + np.eye(3)[donor][None, None, :] * T[None, :, None])
                                rights = ew.copy()
                                rights[:, 2, :] = (1 - authority) * ew[:, 2, :] + authority * coordinator
                                continuation = ((1 - success[None, :, None]) * EV
                                                + success[None, :, None] * EV[ns])
                                value = money + influence * rights + discount * continuation
                                pause = -fee * w + influence * w + discount * EV[:, old]
                                value = np.concatenate((value, pause[:, None, :]), axis=1)
                                result = sequential_outcome(self.ballots[z], value, order)
                                self.policy[rotation, z, oldz, :, old, r] = result
                                Vnew[rotation, z, oldz, :, old] += (
                                    value[np.arange(S), result] * self.project_probability[:, r, None])
            V = Vnew
        self.value = V


def from_config(c, alpha, execution, rule, rule_cost=0., settings=None):
    s = dict(settings or {})
    pairs = normalize_rule(rule)
    return cached(tuple(np.ravel(alpha)), tuple(np.ravel(execution)), tuple(c["over"]),
                  float(c["comp"]), float(c["switch"]), float(c["persistence"]),
                  float(c["discount"]), int(s.get("grid", 10)), int(s.get("horizon", 6)),
                  float(s.get("influence", 1.)), float(s.get("roi", 1.6)),
                  float(s.get("recipient_bias", 1.)), pairs, float(rule_cost))


@lru_cache(maxsize=256)
def cached(alpha, execution, overhead, comp, switch, persistence, discount,
           grid, horizon, influence, roi, recipient_bias, pairs, rule_cost):
    rule = dict(calm=dict(quorum=pairs[0][0], authority=pairs[0][1]),
                resistance=dict(quorum=pairs[1][0], authority=pairs[1][1]))
    return DynamicPoliticalGame(np.array(alpha).reshape(2, 3),
                                np.array(execution).reshape(2, 3), overhead,
                                comp, switch, persistence, rule, rule_cost,
                                discount, grid, horizon, influence, roi,
                                recipient_bias)
