"""Independent checks of the stage-E race frontier, not implementation copies."""

import math
import unittest

import numpy as np

from versions.v10.russia import (
    RaceSpec, capacity_paths, catch_up_time, critical_w, first_crossing,
    stock_paths, wilson_interval, gdp_paths, required_w,
    evaluate_execution_paths,
)


class RussiaFrontierTests(unittest.TestCase):
    def test_exact_discrete_growth_catchup(self):
        years = catch_up_time(100, 20, .03, .10)
        self.assertAlmostEqual(years, math.log(5) / math.log(1.10 / 1.03))
        self.assertLess(20 * 1.10 ** math.floor(years), 100 * 1.03 ** math.floor(years))
        self.assertGreaterEqual(20 * 1.10 ** math.ceil(years), 100 * 1.03 ** math.ceil(years))
        self.assertTrue(math.isinf(catch_up_time(100, 20, .03, .02)))

    def test_leontief_bottleneck(self):
        shocks = np.ones((2, 4, 3, 3))
        spec = RaceSpec(years=4, growth=(0., 0., 0.), initial_gap=5., chips=.3, power=.6)
        capacities = capacity_paths(spec, shocks)
        self.assertTrue(np.allclose(capacities[:, :, 2], .06))
        swapped = capacity_paths(RaceSpec(years=4, growth=(0., 0., 0.), initial_gap=5., chips=.6, power=.3), shocks)
        self.assertTrue(np.array_equal(capacities, swapped))

    def test_depreciating_stock_closed_form(self):
        stocks = stock_paths(np.ones((2, 5)), .4, .25, depreciation=.1)
        expected = .1 * (1 - .9 ** np.arange(1, 6)) / .1
        self.assertTrue(np.allclose(stocks, expected))

    def test_strict_first_and_ties(self):
        capacities = np.ones((1, 8, 3))
        spec = RaceSpec(years=8, stock_threshold=1., depreciation=0., domains=1,
                        rival_w=.5, focus=True)
        # Both rivals reach at year two: the follower must reach in year one.
        bound = critical_w(spec, capacities)
        self.assertAlmostEqual(bound[0], 1.)
        slow = first_crossing(stock_paths(capacities[:, :, 2], .5, 1., 0.), 1.)
        fast = first_crossing(stock_paths(capacities[:, :, 2], 1., 1., 0.), 1.)
        self.assertEqual(slow[0], 2)
        self.assertEqual(fast[0], 1)

    def test_analytic_frontier_agrees_with_brute_force(self):
        rng = np.random.default_rng(42)
        caps = rng.uniform(.2, 1.5, (19, 20, 3))
        spec = RaceSpec(years=20, stock_threshold=2., domains=2, rival_w=.55)
        bounds = critical_w(spec, caps)
        rival = np.minimum(
            first_crossing(stock_paths(caps[:, :, 0], spec.rival_w, .5, spec.depreciation), 2.),
            first_crossing(stock_paths(caps[:, :, 1], spec.rival_w, .5, spec.depreciation), 2.),
        )
        for w in [.0, .1, .2, .4, .65, .9, 1.]:
            ours = first_crossing(stock_paths(caps[:, :, 2], w, .5, spec.depreciation), 2.)
            brute = (ours < rival) & (ours <= spec.years)
            self.assertTrue(np.array_equal(w >= bounds, brute))

    def test_no_rival_crossing_still_requires_finite_horizon(self):
        caps = np.zeros((2, 4, 3))
        caps[:, :, 2] = .25
        spec = RaceSpec(years=4, domains=1, stock_threshold=1., depreciation=0.)
        self.assertTrue(np.allclose(critical_w(spec, caps), 1.))
        caps[:, :, 2] = 0
        self.assertTrue(np.all(np.isinf(critical_w(spec, caps))))

    def test_focus_changes_target_share_not_threshold(self):
        caps = np.ones((5, 30, 3))
        dispersed = RaceSpec(years=30, domains=4, stock_threshold=2., focus=False)
        concentrated = RaceSpec(years=30, domains=4, stock_threshold=2., focus=True)
        self.assertTrue(np.allclose(critical_w(dispersed, caps) / 4,
                                    critical_w(concentrated, caps)))

    def test_gdp_counts_all_domains_and_concentration_opportunity_cost(self):
        caps = np.ones((3, 20))
        spread = gdp_paths(caps, .8, focus=False, domains=4, initial_output=1.,
                           base_growth=0., depreciation=.03, ai_productivity=.02)
        focus = gdp_paths(caps, .8, focus=True, domains=4, initial_output=1.,
                          base_growth=0., depreciation=.03, ai_productivity=.02)
        self.assertTrue(np.all(spread >= focus))
        self.assertTrue(np.all(spread[:, -1] > focus[:, -1]))

    def test_wilson_not_zero_width_at_boundaries(self):
        zero = wilson_interval(0, 100)
        all_ = wilson_interval(100, 100)
        self.assertEqual(zero[0], 0.)
        self.assertGreater(zero[1], 0.)
        self.assertLess(all_[0], 1.)
        self.assertEqual(all_[1], 1.)

    def test_threshold_support_marks_infeasible(self):
        sample = np.array([.2, .4, 1.2, 2.])
        self.assertAlmostEqual(required_w(sample, .25), .2)
        self.assertAlmostEqual(required_w(sample, .5), .4)
        self.assertIsNone(required_w(sample, .75))

    def test_equal_average_w_can_hide_early_and_late_execution(self):
        spec = RaceSpec(years=4, domains=1, stock_threshold=1., depreciation=0.)
        caps = np.ones((1, 4, 3))
        early = np.full((1, 4, 3), .5)
        late = early.copy()
        early[0, :, 2] = [1., 1., 0., 0.]
        late[0, :, 2] = [0., 0., 1., 1.]
        self.assertEqual(early[:, :, 2].mean(), late[:, :, 2].mean())
        self.assertEqual(evaluate_execution_paths(spec, caps, early)['wins'], 1)
        self.assertEqual(evaluate_execution_paths(spec, caps, late)['wins'], 0)

    def test_nan_execution_is_rejected(self):
        with self.assertRaises(ValueError):
            stock_paths(np.ones((1, 2)), np.nan, 1.)


if __name__ == '__main__':
    unittest.main()
