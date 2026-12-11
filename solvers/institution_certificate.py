"""Enumerate all 3**6 stationary rules in v5's small institutional MDP.

This solves a six-state expected-execution problem, not the macroeconomic race.
It is a useful exact-enumeration control with a Bellman residual certificate.
"""
import argparse
import itertools
import json

import numpy as np

try:
    from .policy_space import _V5
except ImportError:
    from policy_space import _V5


def enumerate_institutions(env="baseline"):
    c = _V5.config(env)
    eta = _V5.etas(c)
    beta, persistence = c["discount"], c["persistence"]
    states = np.array(list(itertools.product(range(2), range(3))))
    policies = np.array(list(itertools.product(range(3), repeat=6)), dtype=np.int64)
    reward = np.empty((6, 3))
    transition = np.zeros((6, 3, 6))
    for s, (z, previous) in enumerate(states):
        for action in range(3):
            reward[s, action] = eta[z, action] * (
                1 - c["overhead"][action] - c["compensation"][action]
                - c["switch"] * (action != previous))
            transition[s, action, z * 3 + action] = persistence
            transition[s, action, (1 - z) * 3 + action] = 1 - persistence
    rows = np.arange(6)[None, :]
    p_pi = transition[rows, policies]
    r_pi = reward[rows, policies]
    values = np.linalg.solve(np.eye(6)[None, :, :] - beta * p_pi, r_pi[..., None])[..., 0]
    upper_by_state = values.max(axis=0)
    tolerance = 1e-10
    optimal = np.flatnonzero(np.max(upper_by_state - values, axis=1) <= tolerance)
    if not len(optimal):
        raise AssertionError("No common Bellman-optimal stationary policy found")
    # Among ties choose fewer distinct actions, then fewer climate/state conditions.
    chosen = min(optimal, key=lambda k: (
        len(set(policies[k])), int(np.any(policies[k][:3] != policies[k][3:])),
        int(any(len(set(row)) > 1 for row in policies[k].reshape(2, 3))), tuple(policies[k])))
    value = values[chosen]
    q = reward + beta * np.einsum("sak,k->sa", transition, value)
    residual = float(np.max(np.abs(q.max(axis=1) - value)))
    greedy_defect = float(np.max(q.max(axis=1) - q[np.arange(6), policies[chosen]]))
    reference = _V5.institution_dp(c)
    difference = float(np.max(np.abs((1 - beta) * value.reshape(2, 3)
                                     - np.array(reference["value"]))))
    # Initial action has no switching cost because there is no previous mode.
    initial_q = eta * (1 - np.array(c["overhead"]) - np.array(c["compensation"]))
    initial_q += beta * (persistence * value.reshape(2, 3)
                         + (1 - persistence) * value.reshape(2, 3)[::-1])
    return dict(
        environment=env, states=states.tolist(), actions=list(_V5.NAMES),
        policy_count=len(policies), evaluated_policy_count=len(policies),
        optimal_policy_count_within_tolerance=len(optimal), tolerance=tolerance,
        policy=policies[chosen].reshape(2, 3).tolist(), initial_action=initial_q.argmax(axis=1).tolist(),
        normalized_value=((1 - beta) * value.reshape(2, 3)).tolist(),
        bellman_residual=residual, value_error_bound=residual / (1 - beta),
        greedy_defect=greedy_defect, reference_difference=difference,
        claim="All 729 stationary deterministic institutional rules; discounted six-state MDP only",
        limitation="Fixed normalized resource budget and expected execution; no credit, GDP, resource stocks or competing country",
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--environment", choices=list(_V5.ENV), default="baseline")
    args = parser.parse_args()
    print(json.dumps(enumerate_institutions(args.environment), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
