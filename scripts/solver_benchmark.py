#!/usr/bin/env python3
"""Matched-data timing of the frozen NumPy model and compiled payoff kernel."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np
from solvers.fast_v5 import Evaluator, reference


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--pairs", type=int, default=24)
    p.add_argument("--paths", type=int, nargs="+", default=[64, 256, 1024])
    p.add_argument("--years", type=int, default=100)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--repeat", type=int, default=3)
    p.add_argument("--seed", type=int, default=20261211)
    a = p.parse_args()
    if min(a.pairs, a.years, a.workers, a.repeat, *a.paths) < 1:
        p.error("all sizes must be positive")
    rng = random.Random(a.seed)
    A = np.array([tuple(rng.choice(g) for g in reference.GRID) for _ in range(a.pairs)])
    B = np.array([tuple(rng.choice(g) for g in reference.GRID) for _ in range(a.pairs)])
    records = []
    for paths in a.paths:
        evaluators = {w: Evaluator(paths=paths, seed=a.seed, horizon=a.years, workers=w)
                      for w in sorted(set([1, a.workers]))}
        # Library compilation, loading and the first call are excluded explicitly.
        for e in evaluators.values():
            e.payoffs(A[:1], B[:1])
        old_times, new_times = [], {w: [] for w in evaluators}
        for _ in range(a.repeat):
            t = time.perf_counter()
            expected = np.array([reference.simulate(x, y, "baseline", paths, a.seed, a.years)["value"]
                                 for x, y in zip(A, B)])
            old_times.append(time.perf_counter()-t)
            for w, e in evaluators.items():
                t = time.perf_counter()
                actual = e.payoffs(A, B)
                new_times[w].append(time.perf_counter()-t)
                np.testing.assert_allclose(actual, expected, rtol=2e-10, atol=2e-11)
        old_seconds = statistics.median(old_times)
        records.append(dict(paths=paths, years=a.years, pairs=a.pairs,
            reference_seconds=old_seconds, reference_pairs_per_second=a.pairs/old_seconds,
            reference_raw_times=old_times,
            compiled=[dict(workers=w, seconds=statistics.median(v),
                pairs_per_second=a.pairs/statistics.median(v),
                speedup_vs_serial_full_report=old_seconds/statistics.median(v), raw_times=v)
                for w, v in new_times.items()],
            max_abs_payoff_error=float(np.max(abs(actual-expected)))))
        print(json.dumps(records[-1]), flush=True)
    hashes = {str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest()
              for f in [ROOT/"versions/v5/optimize.py", ROOT/"solvers/kernel.cpp", ROOT/"solvers/fast_v5.py"]}
    payload = dict(seed=a.seed, repeats=a.repeat, python=platform.python_version(),
        platform=platform.platform(), numpy=np.__version__, logical_cpus=os.cpu_count(),
        source_sha256=hashes, records=records,
        scope="Same policies, environment, Monte Carlo paths and horizon. Reference builds a full economic report; compiled search kernel computes the payoff only. Compilation excluded. Timings are local measurements, not universal hardware claims.")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(payload, indent=2, allow_nan=False)+"\n")


if __name__ == "__main__":
    main()
