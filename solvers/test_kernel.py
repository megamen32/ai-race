"""Numerical-equivalence tests; the historical simulator is the independent oracle."""
import json
from pathlib import Path
import sys
import time
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fast_v5 import Evaluator, reference


class KernelTests(unittest.TestCase):
    def test_equivalent_to_frozen_simulator(self):
        rng = np.random.default_rng(20261211)
        pairs = [(reference.fixed(0, 0), reference.fixed(0, 0)),
                 (reference.fixed(1, 2, .12, 1), reference.fixed(2, 1, .12, 0)),
                 ((0, 2, 1, 0, 16, .15, .12, -.06, .12, .5),
                  (2, 0, 0, 1, 8, .015, 0, .12, -.06, 1))]
        for _ in range(5):
            pairs.append(tuple(tuple(float(rng.choice(g)) for g in reference.GRID) for j in range(2)))
        for env in reference.ENV:
            for paths, seed, years in [(16, 63, 3), (64, 1541, 100)]:
                engine = Evaluator(env, paths, seed, years, workers=2)
                values = engine.payoffs([p[0] for p in pairs], [p[1] for p in pairs])
                for i, (a, b) in enumerate(pairs):
                    with self.subTest(env=env, paths=paths, years=years, pair=i):
                        expected = reference.simulate(a, b, env, paths, seed, years)
                        actual = engine.path_outcomes(a, b)
                        self.assertAlmostEqual(values[i], expected["value"], delta=2e-12)
                        self.assertAlmostEqual(actual[:, 0].mean(), expected["value"], delta=2e-12)
                        self.assertAlmostEqual(actual[:, 0].std(ddof=1) / np.sqrt(paths), expected["se"], delta=2e-12)
                        np.testing.assert_allclose(actual[:, 1:3].mean(axis=0), expected["own"], rtol=2e-12, atol=2e-12)
                        np.testing.assert_allclose(actual[:, 3:5].mean(axis=0), expected["gdp"], rtol=2e-12, atol=2e-12)

    def test_parallel_reproducibility_and_large_sample(self):
        a = reference.fixed(1, 2, .12, .5)
        b = (2, 1, 0, 2, 16, .08, .03, -.06, .12, .25)
        one = Evaluator(paths=1024, horizon=100, workers=1)
        two = Evaluator(paths=1024, horizon=100, workers=2)
        np.testing.assert_array_equal(one.payoffs([a, b], [b, a]), two.payoffs([a, b], [b, a]))
        expected = reference.simulate(a, b, "baseline", 1024, 20261211, 100)
        self.assertAlmostEqual(one.payoffs(a, b)[0], expected["value"], delta=2e-12)

    def test_validation(self):
        e = Evaluator(paths=2, horizon=1)
        good = reference.fixed(0, 0)
        for bad in ([0] * 9, [3] * 10, [float("nan")] * 10):
            with self.assertRaises(ValueError):
                e.payoffs(good, bad)
        with self.assertRaises(ValueError):
            e.payoffs([good], [good, good])
        self.assertEqual(e.payoffs(np.empty((0, 10)), np.empty((0, 10))).shape, (0,))


def benchmark():
    """One CPU, same pairs and random tapes, warmed compiled library."""
    rng = np.random.default_rng(411)
    a = np.array([[rng.choice(g) for g in reference.GRID] for _ in range(24)], dtype=float)
    b = np.array([[rng.choice(g) for g in reference.GRID] for _ in range(24)], dtype=float)
    rows = []
    for paths in (64, 256, 1024):
        e = Evaluator(paths=paths, seed=514, horizon=100, workers=1)
        e.payoffs(a[:1], b[:1])
        started = time.perf_counter()
        expected = [reference.simulate(x, y, "baseline", paths, 514, 100)["value"] for x, y in zip(a, b)]
        reference_seconds = time.perf_counter() - started
        started = time.perf_counter()
        for _ in range(3):
            actual = e.payoffs(a, b)
        compiled_seconds = (time.perf_counter() - started) / 3
        np.testing.assert_allclose(actual, expected, rtol=2e-12, atol=2e-12)
        rows.append(dict(paths=paths, years=100, pairs=len(a), actual_workers=e.actual_workers,
            reference_seconds=reference_seconds, compiled_seconds=compiled_seconds,
            speedup=reference_seconds / compiled_seconds, pairs_per_second=len(a) / compiled_seconds,
            max_payoff_error=float(np.max(np.abs(actual - expected)))))
    print(json.dumps({"benchmark": "same-input one-CPU kernel", "rows": rows}, indent=2))


if __name__ == "__main__":
    if "--benchmark" in sys.argv:
        benchmark()
    else:
        unittest.main()
