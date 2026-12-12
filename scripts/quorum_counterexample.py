#!/usr/bin/env python3
"""Reproduce a local counterexample to pointwise quorum dominance.

These are policies of two different fixed-constitution continuation games,
not an intervention which changes today's quorum and holds the future fixed.
"""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from solvers.fast_country import load_reference


def example():
    reference = load_reference("v7")
    config = reference.cfg("base")
    acceptance, execution = reference.rates(config)
    results = []
    for quorum in (.51, .67):
        settings = dict(grid=10, horizon=6, influence=1., authority=0.,
                        quorum=quorum, roi=1.6, recipient_bias=1.)
        game = reference.politics.from_config(
            dict(config, politics=settings), acceptance, execution)
        state = game.initial((4, 4, 2))
        project = game.projects.index((2, 0))
        chosen = int(game.policy[2, 0, state, 1, project])
        productive, net_money = 0., 0.
        if chosen != 3:
            overhead = config["over"][chosen] + config["switch"] * (chosen != 1)
            compensation = config["comp"] * (chosen == 1)
            productive = float(acceptance[0, chosen] * execution[0, chosen]
                               * max(1 - overhead - compensation, 0))
            net_money = (settings["roi"] - 1) * productive - overhead
        results.append(dict(quorum=quorum, required_control_units=6 if quorum == .51 else 7,
                            chosen_mode=chosen,
                            chosen_name="pause" if chosen == 3 else reference.NAMES[chosen],
                            expected_productive_budget=productive,
                            aggregate_immediate_net_money=net_money))
    names = ("versions/v7/economy.py", "versions/v7/politics.py")
    return dict(control=[4, 4, 2], climate="calm", previous_mode="compensated",
                speaking_order=[2, 0, 1], project=dict(donor=2, recipient=0),
                authority=0., horizon=6, results=results,
                source_sha256={n: hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in names},
                scope="Local policies under two fixed constitutions with different continuation games; "
                      "not a one-period switch holding continuation fixed, or a global macro optimum")


if __name__ == "__main__":
    print(json.dumps(example(), indent=2, allow_nan=False))
