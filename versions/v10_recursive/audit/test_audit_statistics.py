"""Independent hand-computable statistical and accounting-semantic checks."""
import math
import unittest

from audit_inputs import prefix_count
from audit_statistics import (align_records, approximation_metrics, drawdown_catastrophe,
                              mean_ci, paired_quantile_ci, race_credits, robust_winner, will, wilson)


class AuditSemantics(unittest.TestCase):
    def test_strict_coverage_includes_equal_half_next_actor(self):
        self.assertEqual(prefix_count([".3", ".2", ".5"], ".5")[0], 3)

    def test_pairing_uses_ids_not_file_order(self):
        a, b = align_records([{"path": 2}, {"path": 1}], [{"path": 1}, {"path": 2}])
        self.assertEqual(a, b)
        with self.assertRaises(ValueError):
            align_records([{"path": 1}], [{"path": 2}])
        with self.assertRaises(ValueError):
            align_records([{"path": 1}, {"path": 1}], [{"path": 1}])

    def test_race_ties_split_and_nonhits_do_not_win(self):
        self.assertEqual(race_credits([18, 18, 61]).tolist(), [.5, .5, 0])
        self.assertEqual(race_credits([61, 61, 61]).tolist(), [0, 0, 0])

    def test_w_is_ratio_of_capped_sums(self):
        self.assertAlmostEqual(will([100, 0], [1, 9]), .1)
        self.assertNotEqual(will([100, 0], [1, 9]), .5)
        self.assertEqual(will([0, 0], [0, 0]), 0)

    def test_drawdown_uses_previous_realized_peak_and_strict_threshold(self):
        self.assertEqual(drawdown_catastrophe([110, 88], initial_gdp=100), 0)
        self.assertEqual(drawdown_catastrophe([110, 87.9], initial_gdp=100), 1)
        self.assertEqual(drawdown_catastrophe([79, 200], initial_gdp=100), 1)

    def test_paired_student_constant_shift(self):
        result = mean_ci([2, 4, 9], [1, 3, 8])
        self.assertEqual(result["difference"], 1)
        self.assertEqual(result["standard_error"], 0)

    def test_zero_event_bounded_interval_is_nondegenerate(self):
        result = mean_ci([0] * 100, [0] * 100, bound=(-1, 1))
        expected = 14 * math.log(80) / (3 * 99)
        self.assertAlmostEqual(result["lower"], -expected)
        self.assertAlmostEqual(result["upper"], expected)
        self.assertGreater(wilson(0, 100)["upper"], 0)

    def test_p5_pairing_preserves_constant_shift(self):
        result = paired_quantile_ci(list(range(3, 103)), list(range(100)), repetitions=200)
        self.assertAlmostEqual(result["difference"], 3)
        self.assertAlmostEqual(result["lower"], 3)
        self.assertAlmostEqual(result["upper"], 3)
        self.assertTrue(result["tail_exploratory"])

    def test_approximation_checks_outcomes_not_only_w(self):
        ref = {"gdp": [10, 20], "race": [0, 1], "catastrophe": [0, 0], "W": [.5, .5]}
        approx = {"gdp": [10, 25], "race": [1, 0], "catastrophe": [0, 1], "W": [.5, .5]}
        result = approximation_metrics(ref, approx, initial_gdp=10)
        self.assertEqual(result["W"]["max_path_absolute_error"], 0)
        self.assertEqual(result["gdp"]["max_path_absolute_error"], .5)
        self.assertEqual(result["race"]["different_paths"], 2)
        self.assertEqual(result["catastrophe"]["signed_mean_error"], .5)

    def test_advantage_gate_subtracts_contrast_error(self):
        cis = {"D": {"lower": .02}, "T": {"lower": .01}}
        result = robust_winner(cis, {"D": .001, "T": .011})
        self.assertFalse(result["H_advantage_supported_within_audited_error_envelope"])
        with self.assertRaises(ValueError):
            robust_winner(cis, {"D": .001})


if __name__ == "__main__":
    unittest.main()
