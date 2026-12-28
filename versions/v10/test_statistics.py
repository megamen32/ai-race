"""Independent numerical checks for v10 statistical reporting."""

import math
import unittest

import numpy as np

from versions.v10.statistics_v10 import (
    course_lag_episodes,
    holm_adjust,
    hybrid_dominance,
    kaplan_meier,
    make_seed_splits,
    paired_mean_ci,
    paired_quantile_ci,
    select_finalist,
    student_t_quantile,
    validate_seed_splits,
    wilson_interval,
)


class PairedIntervalsTests(unittest.TestCase):
    def test_constant_pair_difference_has_zero_standard_error(self):
        baseline = np.array([10.0, 100.0, 1000.0, 10000.0])
        result = paired_mean_ci(baseline + 3.0, baseline)
        self.assertEqual(result["estimate"], 3.0)
        self.assertEqual(result["lower"], 3.0)
        self.assertEqual(result["upper"], 3.0)

    def test_small_sample_student_t_reference(self):
        result = paired_mean_ci([-1.0, 0.0, 1.0], [0.0, 0.0, 0.0])
        # For df=2, CDF(t)=.5+t/(2*sqrt(t*t+2)); se=1/sqrt(3).
        critical = math.sqrt(2.0) * 0.95 / math.sqrt(1.0 - 0.95**2)
        expected = critical / math.sqrt(3.0)
        self.assertAlmostEqual(result["upper"], expected, places=10)
        self.assertAlmostEqual(result["lower"], -expected, places=10)

    def test_t_quantile_against_cauchy_identity(self):
        expected = math.tan(math.pi * (0.975 - 0.5))
        self.assertAlmostEqual(student_t_quantile(0.975, 1), expected, places=10)

    def test_familywise_interval_is_wider(self):
        a = np.arange(20.0) / 10.0
        pointwise = paired_mean_ci(a, np.zeros(20))
        simultaneous = paired_mean_ci(a, np.zeros(20), family_size=80)
        self.assertLess(simultaneous["lower"], pointwise["lower"])
        self.assertGreater(simultaneous["upper"], pointwise["upper"])

    def test_pairs_with_mismatched_shapes_or_nonfinite_values_are_rejected(self):
        with self.assertRaises(ValueError):
            paired_mean_ci([1.0, 2.0], [1.0])
        with self.assertRaises(ValueError):
            paired_mean_ci([1.0, float("nan")], [1.0, 2.0])
        with self.assertRaises(ValueError):
            paired_mean_ci([1.0], [0.0])

    def test_quantile_bootstrap_resamples_the_pairs_together(self):
        baseline = np.array([0.0, 10.0, 100.0, 1000.0, 10000.0])
        result = paired_quantile_ci(
            baseline + 7.0, baseline, q=0.05, n_bootstrap=400, seed=12
        )
        self.assertAlmostEqual(result["estimate"], 7.0)
        self.assertAlmostEqual(result["lower"], 7.0)
        self.assertAlmostEqual(result["upper"], 7.0)

    def test_quantile_interval_reproducibility_and_tail_warning(self):
        a = np.arange(20.0)
        b = a[::-1] / 2.0
        kwargs = dict(n_bootstrap=100, seed=21, family_size=100)
        first = paired_quantile_ci(a, b, **kwargs)
        second = paired_quantile_ci(a, b, **kwargs)
        self.assertEqual(first, second)
        self.assertFalse(first["tail_resolution_adequate"])

    def test_hybrid_must_beat_both_poles(self):
        result = hybrid_dominance(
            [2.0, 2.0, 2.0], [1.0, 1.0, 1.0], [3.0, 3.0, 3.0], grid_size=20
        )
        self.assertFalse(result["pointwise_confirmed"])
        self.assertFalse(result["familywise_confirmed"])


class BinomialAndMultiplicityTests(unittest.TestCase):
    def test_wilson_no_successes_retains_nonzero_upper_uncertainty(self):
        interval = wilson_interval(0, 20)
        self.assertAlmostEqual(interval["lower"], 0.0, places=15)
        self.assertAlmostEqual(interval["upper"], 0.161125158052819, places=10)

    def test_wilson_empty_sample_is_explicitly_uninformative(self):
        interval = wilson_interval(0, 0)
        self.assertIsNone(interval["estimate"])
        self.assertEqual((interval["lower"], interval["upper"]), (0.0, 1.0))

    def test_wilson_rejects_fractional_tie_scores(self):
        with self.assertRaises(ValueError):
            wilson_interval(2.5, 10)

    def test_holm_reference(self):
        result = holm_adjust({"a": 0.01, "b": 0.04, "c": 0.049})
        self.assertAlmostEqual(result["adjusted_p"]["a"], 0.03)
        self.assertAlmostEqual(result["adjusted_p"]["b"], 0.08)
        self.assertAlmostEqual(result["adjusted_p"]["c"], 0.08)
        self.assertEqual(result["rejected"], {"a": True, "b": False, "c": False})


class CensoringTests(unittest.TestCase):
    def test_hand_calculated_km_and_rmst(self):
        # S: 1 on [0,1), .75 on [1,3), .375 on [3,4].
        result = kaplan_meier([1, 2, 3, 4], [True, False, True, False], horizon=4)
        self.assertAlmostEqual(result["rmst"], 2.875)
        self.assertAlmostEqual(result["completion_probability"], 0.625)
        self.assertEqual(result["median_time"], 3.0)
        self.assertEqual(result["events"], 2)
        self.assertEqual(result["censored"], 2)

    def test_ties_keep_same_time_censored_people_in_risk_set(self):
        result = kaplan_meier([1, 1, 2], [True, False, True], horizon=2)
        self.assertAlmostEqual(result["curve"][0]["survival"], 2.0 / 3.0)
        self.assertAlmostEqual(result["rmst"], 1.0 + 2.0 / 3.0)

    def test_all_censored_data_do_not_look_like_completed_lags(self):
        result = kaplan_meier([2, 4], [False, False], horizon=4)
        self.assertIsNone(result["median_time"])
        self.assertEqual(result["events"], 0)
        self.assertEqual(result["rmst"], 4.0)
        self.assertEqual(result["completion_probability"], 0.0)

    def test_no_extrapolation_past_last_followup(self):
        result = kaplan_meier([2, 4], [False, False], horizon=10)
        self.assertFalse(result["requested_horizon_supported"])
        self.assertEqual(result["horizon_used"], 4.0)
        self.assertEqual(result["rmst"], 4.0)
        self.assertIsNone(result["completion_probability_at_requested_horizon"])

    def test_everyone_completed_allows_known_zero_survival_tail(self):
        result = kaplan_meier([1, 2], [True, True], horizon=10)
        self.assertTrue(result["requested_horizon_supported"])
        self.assertAlmostEqual(result["rmst"], 1.5)

    def test_empty_km_is_missing_not_success(self):
        result = kaplan_meier([], [], horizon=5)
        self.assertEqual(result["n"], 0)
        self.assertIsNone(result["rmst"])
        self.assertIsNone(result["median_time"])

    def test_course_change_and_terminal_lags_are_censored(self):
        episodes = course_lag_episodes(
            course_ids=[0, 0, 1, 1, 2, 2],
            times=[0, 1, 2, 3, 4, 5],
            relocated_fractions=[0.1, 0.9, 0.1, 0.2, 0.3, 0.4],
            include_initial=True,
            observation_end=6,
        )
        self.assertEqual([x["duration"] for x in episodes], [1.0, 2.0, 2.0])
        self.assertEqual([x["observed"] for x in episodes], [True, False, False])
        self.assertEqual(
            [x["reason"] for x in episodes], ["completed", "course_changed", "observation_ended"]
        )


class SelectionProtocolTests(unittest.TestCase):
    def test_split_seeds_are_fixed_and_disjoint(self):
        first = make_seed_splits(5, 7, 9, master_seed=19)
        self.assertEqual(first, make_seed_splits(5, 7, 9, master_seed=19))
        validate_seed_splits(first)
        flattened = sum(first.values(), [])
        self.assertEqual(len(flattened), len(set(flattened)))

    def test_overlapping_split_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_seed_splits({"search": [1], "validation": [2], "final": [1]})

    def test_finalist_is_selected_by_validation_only_within_search_shortlist(self):
        result = select_finalist(
            [100.0, 90.0, 10.0],
            [1.0, 5.0, 1000.0],
            ["A", "B", "C"],
            top_k=2,
        )
        self.assertEqual(result["profile_id"], "B")
        self.assertEqual(result["search_shortlist"], ["A", "B"])

    def test_tie_break_is_explicit_and_independent_of_input_order(self):
        result = select_finalist([2, 2], [3, 3], ["Z", "A"], top_k=2)
        self.assertEqual(result["profile_id"], "A")


if __name__ == "__main__":
    unittest.main()
