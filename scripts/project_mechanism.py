#!/usr/bin/env python3
"""Controlled economic counterfactuals for the v9 project valuation.

This diagnostic does not solve a political equilibrium. It holds an observed
world fixed and compares a project now with a pause under the same declared
technical continuation. The threshold sweep is a synthetic sensitivity study,
not an observed or forecast national trajectory.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from solvers.project_country import ProjectCountryEvaluator
from solvers.project_economy import EconomicModel, D, F
from solvers.project_exhaustive import source_hashes
from versions.v9.exact import rates
from versions.v9.politics import rule_catalog


def build(horizons=(6, 12, 24), offsets=None):
    horizons = tuple(horizons)
    if not horizons or any(type(h) is not int or h < 1 for h in horizons):
        raise ValueError("positive integer forecast horizons are required")
    offsets = tuple((-10., -5., -2.5, -2., -1., -.2, -.000001)
                    if offsets is None else offsets)
    policies = np.tile([0., 0., 0., 0., 1., 0., 0., 0.], (3, 1))
    previous = np.zeros(3, dtype=int)
    names = ("distributed", "compensated", "central")
    initial, rows = [], []
    for environment in ("base", "no_jumps"):
        # A current observation still needs a complete future forecast buffer.
        # Use the same canonical rates/time inputs as the v9 race, while retaining
        # the historical nominal-price convention. Political decisions do not
        # select the plotted counterfactuals; all three actions are compared.
        e = ProjectCountryEvaluator(n=3, env=environment, paths=1, years=1, workers=1,
                                    nominal=True, rules=rule_catalog('constant')[:1],
                                    forecast_horizon=max(horizons))
        alpha, execution = rates(e.config)
        for horizon in horizons:
            model = EconomicModel(e, forecast_horizon=horizon, forecast_credit=True)
            state = model.initial_state()
            if environment == "base":
                for country in range(3):
                    for climate in range(2):
                        value = model.project_values(state, 0, previous, policies, country,
                                                     0., alpha[climate], execution[climate])
                        initial.append(dict(country=e.ref.COUNTRIES[country], climate=climate,
                                            horizon=horizon, cash_per_fund=value["cash"].tolist(),
                                            transfer_per_fund=value["transfer"].tolist(),
                                            productive_probability=value["success"].tolist()))
            for offset in offsets:
                observed = state.copy()
                observed[0, D] = e.targets[0] + offset
                if observed[0, D] < 0 or offset >= 0:
                    raise ValueError("threshold diagnostic requires a nonnegative stock below the first threshold")
                # All currently available technology is already adopted. Both
                # jump settings start from the SAME physical state at each
                # point, so no existing adoption backlog drives this contrast.
                observed[0, F] = 1.+.1*math.log1p(observed[0, D]/e.config["research_scale"])
                value = model.project_values(observed, 0, previous, policies, 0,
                                             0., alpha[0], execution[0])
                fund = model.output(observed, 0)[0] * e.config["fund"]
                for mode, name in enumerate(names):
                    rows.append(dict(environment=environment, horizon=horizon,
                                     country="USA", climate="calm", research_offset=offset,
                                     accumulated_research=float(observed[0, D]), mode=name,
                                     expected_net_pv_per_fund=float(value["cash"][mode]),
                                     successful_net_pv_per_fund=float(value["branch_pv"][mode, 2]/fund),
                                     expected_transfer_per_fund=float(value["transfer"][mode]),
                                     productive_probability=float(value["success"][mode])))
    hashes = source_hashes()
    hashes['scripts/project_mechanism.py'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    metadata = dict(
        version="v9", horizons=list(horizons), source_sha256=hashes,
        modes=list(names), finance_policy=policies[0].tolist(),
        economic_scale="Nominal-price convention (nominal=True), unchanged from the original diagnostic.",
        time_inputs="Canonical v9 declared-decimal arrays, with a buffer covering the largest forecast horizon.",
        rates="Canonical v9 declared-decimal acceptance and execution rates.",
        forecast="Current events integrated exactly; future compensated plans succeed, with current finance policy.",
        unit="Net discounted consumption change divided by the current unborrowed strategic fund.",
        pause="Same already-installed constitution fee; no project in the current year.",
        current_rivals="Same compensated technical plan in all counterfactual branches.",
        threshold_sweep="Synthetic USA states just below the first research threshold. Current smooth frontier is fully adopted; both jump settings use identical stocks at each point. Other stocks are initial values.",
        scope="Economic mechanism diagnostic, not a political equilibrium or a national prediction.",
        initial_values=initial, threshold_values=rows)
    return metadata


def plot(data, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    horizons = data["horizons"]
    fig, axes = plt.subplots(1, len(horizons), figsize=(5*len(horizons), 4.3),
                             sharey=True, squeeze=False)
    colors = {"distributed": "#7851d7", "compensated": "#2caa70", "central": "#df8150"}
    labels = {"distributed": "Распределённо", "compensated": "С компенсацией", "central": "Единый центр"}
    for ax, horizon in zip(axes[0], horizons):
        for mode, color in colors.items():
            for environment, style in (("base", "-"), ("no_jumps", "--")):
                points = [r for r in data["threshold_values"]
                          if r["horizon"] == horizon and r["mode"] == mode
                          and r["environment"] == environment]
                ax.plot([r["research_offset"] for r in points],
                        [r["expected_net_pv_per_fund"] for r in points],
                        linestyle=style, marker=".", markersize=4, color=color,
                        label=labels[mode] if environment == "base" else None)
        ax.axhline(0, color="#555555", linewidth=.8)
        ax.axvline(0, color="#888888", linewidth=.8, linestyle=":")
        ax.set_title(f"Горизонт оценки: {horizon} лет")
        ax.set_xlabel("Запас исследований относительно порога")
        ax.grid(alpha=.15)
    axes[0, 0].set_ylabel("Чистая выгода / текущий фонд проекта")
    axes[0, -1].legend(frameon=False)
    fig.suptitle("Одно состояние экономики: выполнить проект или отложить\nСплошные линии: скачки ИИ включены; пунктир: скачки отключены", fontsize=12)
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    plt.close(fig)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--horizons", type=int, nargs="+", default=[6, 12, 24])
    parser.add_argument("--plot", action="store_true", help="Requires matplotlib; numerical output does not.")
    args = parser.parse_args(argv)
    if not args.horizons or any(h < 1 for h in args.horizons):
        parser.error("horizons must be positive integers")
    args.out.mkdir(parents=True, exist_ok=False)
    data = build(tuple(args.horizons))
    (args.out / "mechanism.json").write_text(json.dumps(data, ensure_ascii=False,
                                                     indent=2, allow_nan=False)+"\n")
    rows = data["threshold_values"]
    with (args.out / "threshold-values.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    if args.plot:
        plot(data, args.out / "threshold-values.png")
    print(json.dumps({"output": str(args.out), "initial_cases": len(data["initial_values"]),
                      "threshold_rows": len(rows)}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
