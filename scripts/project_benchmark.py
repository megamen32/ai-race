#!/usr/bin/env python3
"""Small fixed v9 scenarios for comparing calculations across commits.

These are reproducible benchmark policies, not optimized or calibrated results.
The main experiment performs full finite-class response scans separately.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from solvers.project_country import ProjectCountryEvaluator
from versions.v9.politics import rule_catalog


def calculate(paths=16, years=24, forecast_horizon=12, workers=2, seed=20261211):
    rules = rule_catalog()
    definitions = [
        ("majority", dict(feature="constant", off=0, on=0)),
        ("majority_authority", dict(feature="constant", off=2, on=2)),
        ("unanimity", dict(feature="constant", off=6, on=6)),
        ("authority_when_largest_donates", dict(feature="donor_largest", off=0, on=2)),
    ]
    ids = [rules.index(rule) for _, rule in definitions]
    profiles = np.array([[[0., 0., 0., 0., 1., 0., 0., gid]]*3 for gid in ids])
    rows, outcomes, timings = [], {}, {}
    for valuation in ("constant", "macro"):
        start = time.perf_counter()
        evaluator = ProjectCountryEvaluator(n=3, paths=paths, years=years, seed=seed,
            workers=workers, rules=rules, valuation=valuation, forecast_horizon=forecast_horizon)
        setup = time.perf_counter()-start
        start = time.perf_counter()
        values = evaluator.outcomes(profiles, pathwise=True)
        timings[valuation] = dict(setup_seconds=setup, evaluation_seconds=time.perf_counter()-start)
        outcomes[valuation] = values
        for scenario, ((label, rule), mean) in enumerate(zip(definitions, values.mean(axis=1))):
            for country, country_values in zip(evaluator.ref.COUNTRIES[:3], mean):
                row = dict(scenario=label, valuation=valuation, country=country)
                row.update(zip(evaluator.metrics, map(float, country_values)))
                rows.append(row)
    differences = []
    delta = outcomes["macro"]-outcomes["constant"]
    for index, (label, _) in enumerate(definitions):
        differences.append(dict(scenario=label,
            mean_difference=delta[index].mean(axis=0).tolist(),
            paired_standard_error=(delta[index].std(axis=0, ddof=1)/np.sqrt(paths)).tolist()
            if paths > 1 else None))
    files = ("scripts/project_benchmark.py", "solvers/project_economy.py",
             "solvers/project_country.py", "solvers/project_kernel.cpp", "versions/v9/politics.py")
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    return dict(version="v9", git_commit=revision.stdout.strip() if revision.returncode == 0 else None,
        source_sha256={name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in files},
        paths=paths, years=years, forecast_horizon=forecast_horizon, seed=seed, workers=evaluator.actual_workers,
        python=platform.python_version(), numpy=np.__version__, metrics=list(evaluator.metrics),
        forecast=evaluator.forecast_spec, config=evaluator.config,
        scenarios=[dict(name=n, rule=r) for n, r in definitions],
        scope="Fixed small benchmark scenarios, not equilibrium search or country forecasts.",
        timings=timings, rows=rows, paired_macro_minus_constant=differences)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--paths", type=int, default=16)
    parser.add_argument("--years", type=int, default=24)
    parser.add_argument("--forecast-horizon", type=int, default=12)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--seed", type=int, default=20261211)
    args = parser.parse_args(argv)
    if min(args.paths, args.years, args.forecast_horizon, args.workers) < 1:
        parser.error("paths, years, forecast horizon and workers must be positive")
    if args.out.suffix.lower() != ".json":
        parser.error("output must have a .json suffix; the paired table uses .csv")
    outputs = (args.out, args.out.with_suffix(".csv"))
    if any(path.exists() or path.is_symlink() for path in outputs):
        parser.error("output JSON or paired CSV already exists")
    data = calculate(args.paths, args.years, args.forecast_horizon, args.workers, args.seed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x") as handle:
        handle.write(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n")
    with args.out.with_suffix(".csv").open("x", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(data["rows"][0]))
        writer.writeheader()
        writer.writerows(data["rows"])
    print(json.dumps({"output": str(args.out), "rows": len(data["rows"]), "timings": data["timings"]}), flush=True)


if __name__ == "__main__":
    main()
