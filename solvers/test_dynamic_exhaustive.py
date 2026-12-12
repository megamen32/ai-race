"""Coverage and frozen held-out comparisons for the dynamic-rule search."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np

from solvers.dynamic_exhaustive import (POLITICAL_BASE, DynamicOracle, dynamic_space,
                                       paired_comparison, parse_args, remap_profile,
                                       run_family, static_rules)
from versions.v8.politics import normalize_rule, rules


class DynamicSpaceTests(unittest.TestCase):
    def evaluator(self, selected_rules):
        grid = [tuple(range(3))] * 4 + [(0., .25, .5, 1.)] * 2 + [(0., .5, 1.)]
        return SimpleNamespace(rules=selected_rules, ref=SimpleNamespace(GRID=grid))

    def test_complete_counts_and_static_subset(self):
        full = rules()
        p, mult, complexity, raw = dynamic_space(self.evaluator(full))
        self.assertEqual((len(p), raw, int(mult.sum())), (3726, 3888, 3888))
        self.assertEqual(int((complexity[:, 0] == 1).sum()), 414)
        self.assertEqual(int((complexity[:, 0] == 2).sum()), 3312)
        sp, sm, _, sr = dynamic_space(self.evaluator(static_rules()))
        self.assertEqual((len(sp), sr, int(sm.sum())), (414, 432, 432))
        all_rows = {tuple(row) for row in p}
        mapped = remap_profile(sp, static_rules(), full)
        self.assertTrue(all(tuple(row) in all_rows for row in mapped))
        # The zero-credit foreign gene has no economic effect and is counted.
        self.assertEqual(int(mult.max()), 3)

    def test_seed_matrix_small_but_scans_keep_full_space(self):
        e = self.evaluator(rules())
        e.n = 2
        e.rule_cost = 0.
        p, mult, c, _ = dynamic_space(e)
        with tempfile.TemporaryDirectory() as tmp:
            o = DynamicOracle(e, p, c, mult, Path(tmp))
            self.assertEqual(o.N, 3726)
            self.assertEqual(len(o.seeds()), 11)
            self.assertTrue(o.describe(o.baseline())["constant_rule"])
            self.assertEqual(o.describe(o.baseline())["request_per_fund"], [1., 1.])

    def test_empty_class_and_invalid_arguments(self):
        with self.assertRaises(ValueError):
            dynamic_space(self.evaluator([]))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            for args in (["--paths", "0"], ["--costs", "nan"],
                         ["--costs", "0", "0"], ["--costs"]):
                with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        parse_args(["--out", str(out), *args])
                self.assertFalse(out.exists())

    def test_rule_remapping_preserves_frozen_policy(self):
        full = rules()
        source = static_rules()
        profile = np.array([[0, 0, 0, 0, 1, .5, .5, 2],
                            [0, 0, 0, 0, .5, 0, 0, 7]], dtype=float)
        original = profile.copy()
        mapped = remap_profile(profile, source, full)
        np.testing.assert_array_equal(profile, original)
        np.testing.assert_array_equal(mapped[:, :7], original[:, :7])
        for before, after in zip(profile, mapped):
            self.assertEqual(normalize_rule(source[int(before[7])]),
                             normalize_rule(full[int(after[7])]))
        with self.assertRaises(ValueError):
            remap_profile(profile, source, full[:1])

    def test_paired_standard_error_uses_path_differences(self):
        class Fake:
            paths, n, seed = 4, 2, 77

            def outcomes(self, profiles, pathwise=False):
                self.seen = profiles.copy()
                assert pathwise
                r = np.zeros((2, self.paths, self.n, 15))
                base = np.array([10., 20., 30., 40.])[:, None]
                r[1, :, :, 0] = base
                r[0, :, :, 0] = base + np.array([1., 2.])
                r[1, :, :, 2] = 100. * base
                r[0, :, :, 2] = 100. * base + np.array([10., 20.])
                return r

        e = Fake()
        selected, baseline = np.ones((2, 8)), np.zeros((2, 8))
        report = paired_comparison(e, selected, baseline)
        self.assertEqual(report["own"]["mean_difference"], [1., 2.])
        self.assertEqual(report["own"]["paired_standard_error"], [0., 0.])
        self.assertEqual(report["final_gdp"]["mean_difference"], [10., 20.])
        np.testing.assert_array_equal(e.seen, np.stack((selected, baseline)))
        self.assertTrue(report["selection_frozen"])

    def test_small_real_full_scan_and_heldout(self):
        selected_rules = [rules()[0], rules()[8]]
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            out = Path(tmp) / "run"
            result = run_family(out, n=2, rules=selected_rules, cost=.02,
                                objectives=["growth"], paths=4, heldout_paths=6,
                                seed=123, years=2, workers=1, rounds=4,
                                political_base=dict(POLITICAL_BASE, horizon=2))
            row = result["growth"]
            self.assertEqual(row["canonical_policies_per_player"], 92)
            self.assertEqual(row["raw_policies_per_player"], 96)
            self.assertIsNotNone(row["selected_profile"])
            self.assertEqual(row["heldout_complete_scans"], 2)
            self.assertTrue(row["heldout"]["selection_frozen"])
            scans = list((out / "growth" / "heldout").glob("scan-*.json"))
            self.assertEqual(len(scans), 2)
            for scan in scans:
                metadata = json.loads(scan.read_text())
                self.assertEqual(metadata["completed"], 92)
                self.assertEqual(metadata["raw_covered"], 96)
                self.assertTrue(scan.with_suffix(".npy").is_file())


if __name__ == "__main__":
    unittest.main()
