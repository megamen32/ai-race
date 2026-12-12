import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np

from scripts import run_v10_countries as c
from versions.v10.statistics_v10 import make_seed_splits


class CountryProtocolTests(unittest.TestCase):
    def test_primary_rules_and_identity_counterexample_are_frozen(self):
        primary, variants = c.templates()
        self.assertEqual(primary['USA'].rule.s, .5)
        self.assertEqual(primary['EU'].rule.r, .67)
        self.assertTrue(primary['RUS'].rule.purge)
        self.assertEqual(primary['CHN'].rule.te, 0)
        identity = next(x for x in variants if x.kind == 'identity_control')
        self.assertEqual(identity.rule, primary['RUS'].rule)
        self.assertEqual(len(variants), 11)
        self.assertTrue(all(x.rule.se == 0 for x in (*primary.values(), *variants)))

    def test_full_design_contains_six_pairs_both_orders_and_four_controls(self):
        pairs = c.pairs()
        self.assertEqual(sum(p.suite == 'main' for p in pairs), 6)
        self.assertEqual(sum(p.suite == 'same_rule_control' for p in pairs), 4)
        contexts, assignments = c.profile_plan(pairs, (1., 1.))
        self.assertEqual(len(assignments), 2 * 10 * 2)
        self.assertEqual(len(contexts), 2)
        self.assertTrue(all(len(group) == 16 for group in contexts.values()))
        design = c.case_design()
        self.assertEqual(len(design), 13)
        self.assertEqual(sum(case['kind'] == 'institutional_grid' for case in design), 9)
        self.assertEqual(c.planned_family_size(design), 3488)
        self.assertEqual(c.workload(design, 1024, 60)['unique_numeric_profiles'], 608)

    def test_resource_scale_follows_the_named_role_when_player_order_changes(self):
        pairs = c.pairs()
        _, assignments = c.profile_plan(pairs, (.5, 1.))
        for _, _, order, (_, scales), _ in assignments:
            self.assertEqual(scales, (.5, 1.) if order == 0 else (1., .5))

    def test_physical_scaling_updates_all_stocks_and_grid_capacity_only(self):
        country = np.arange(1., 21.).reshape(2, 10)
        original = country.copy()
        evaluator = SimpleNamespace(n=2, country=country,
            cfg=SimpleNamespace(years=3, horizon=2),
            economic_config={'energy_share': .2, 'grid_growth': .03, 'energy_intensity': 2.},
            gridcap=np.zeros((6, 2)), supply=np.array([9., 10.]), targets=np.array([5.]))
        c.scale_economy(evaluator, (.5, 2.))
        for field in range(10):
            expected = original[:, field] * (np.array([.5, 2.]) if field in c.SCALE_FIELDS else 1.)
            np.testing.assert_array_equal(evaluator.country[:, field], expected)
        expected_grid = .1 * evaluator.country[None, :, 9] * np.exp(.03*np.arange(6)[:, None])
        np.testing.assert_allclose(evaluator.gridcap, expected_grid)
        np.testing.assert_array_equal(evaluator.supply, [9., 10.])
        np.testing.assert_array_equal(evaluator.targets, [5.])

    def test_two_player_orders_are_clustered_in_the_path_not_double_counted(self):
        a = np.zeros((4, 2, len(c.SAVED_METRICS)))
        b = a.copy()
        a[:, :, c.SAVE_INDEX['gdp']] = [[1., 3.], [2., 4.], [3., 5.], [4., 6.]]
        result = c.comparisons(a, b, 8)
        self.assertEqual(result['gdp']['n'], 4)
        self.assertEqual(result['gdp']['estimate'], 3.5)
        self.assertAlmostEqual(result['gdp']['stderr'], np.std([2., 3., 4., 5.], ddof=1)/2)
        self.assertGreater(result['gdp']['simultaneous']['upper'], result['gdp']['upper'])

    def test_zero_observed_events_keep_nonzero_uncertainty_and_allow_race_ties(self):
        zeros = np.zeros(1024)
        result = c.bounded_paired_ci(zeros, zeros)
        self.assertLess(result['lower'], 0)
        self.assertGreater(result['upper'], 0)
        tied = c.bounded_paired_ci(np.full(1024, .5), zeros)
        self.assertEqual(tied['estimate'], .5)
        self.assertTrue(tied['bounded_fractional_scores'])

    def test_quantiles_describe_positions_but_tail_warning_counts_path_blocks(self):
        samples = np.zeros((256, 2, len(c.SAVED_METRICS)))
        samples[:, :, c.SAVE_INDEX['gdp']] = np.arange(512).reshape(256, 2) + 1
        summary = c.distribution(samples, 10.)
        self.assertEqual(summary['path_blocks'], 256)
        self.assertAlmostEqual(summary['p5_expected_tail_blocks'], 12.8)
        self.assertTrue(summary['p5_exploratory'])
        self.assertAlmostEqual(summary['p5_gdp'], np.quantile(np.arange(1, 513), .05))
        self.assertIn('no confidence interval', summary['quantile_inference'])

    def test_seed_domain_is_deterministic_and_distinct_from_search_pipeline(self):
        self.assertEqual(c.stable_seed(), c.stable_seed())
        previous = make_seed_splits(1, 1, 1)
        self.assertNotIn(c.stable_seed(), {seed for values in previous.values() for seed in values})
        self.assertNotEqual(c.stable_seed(), c.stable_seed(domain='bootstrap'))
        with self.assertRaises(ValueError):
            c.stable_seed(1.5)

    def test_invalid_horizons_and_resource_factors_are_rejected(self):
        for options in ({'horizons': (6.5,)}, {'resource_factors': (0.,)},
                        {'course_rates': (float('nan'),)}):
            with self.assertRaises(ValueError):
                c.case_design(**options)

    def test_robustness_retains_reversal_and_does_not_absorb_resource_effect(self):
        def row(estimate, *, a='USA', b='EU', kind='institutional_grid'):
            values = {name: {'estimate': estimate,
                'simultaneous': {'lower': estimate-.1, 'upper': estimate+.1}} for name in c.CI_METRICS}
            return {'a': a, 'b': b, 'case_kind': kind, 'a_minus_b': values}
        records = [row(1.), row(1., a='EU', b='USA'), row(20., kind='resource_counterfactual')]
        result = next(x for x in c.robustness(records) if x['a']=='USA' and x['b']=='EU' and x['metric']=='gdp')
        self.assertEqual(result['status'], 'sign_changes_with_prespecified_assumptions')
        self.assertFalse(result['robust_over_tested_scope'])
        self.assertEqual(result['max_estimate'], 1.)
        self.assertEqual(result['resource_estimate_range'], [20., 20.])


class CountryKernelSmoke(unittest.TestCase):
    def test_real_kernel_identity_pairing_raw_files_and_strict_resume(self):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary)
            options = dict(paths=4, workers=1, years=3, horizons=(2,),
                           course_rates=(.25,), baseline_horizon=2,
                           resource_factors=(1.,), rule_sensitivity=True,
                           diagnostic_only=True)
            summary = c.run_study(out, **options)
            self.assertEqual(summary['cases_completed'], 1)
            self.assertEqual(len(summary['identity_controls']), 8)
            self.assertTrue(all(x['passed'] for x in summary['identity_controls']))
            result_path = out / summary['cases'][0]['file']
            result = json.loads(result_path.read_text())
            with np.load(result_path.with_name('paths.npz'), allow_pickle=False) as raw:
                self.assertEqual(raw['pair_profile_index'].shape, (2, 54, 2))
                self.assertEqual(raw['values'].shape[1:3], (4, 2))
                indices = raw['pair_profile_index'][1, 0]
                gdp_index = list(raw['metrics']).index('gdp')
                manual = np.mean(.5 * (raw['values'][indices[0], :, 0, gdp_index]
                                     + raw['values'][indices[1], :, 1, gdp_index]))
                first_on = next(x for x in result['comparisons'] if x['pair']=='USA--USA' and x['compensation_enabled'])
                self.assertAlmostEqual(manual, first_on['a_summary']['mean_gdp'])
            again = c.run_study(out, **options)
            self.assertEqual(summary['cases'][0]['raw_sha256'], again['cases'][0]['raw_sha256'])
            with self.assertRaises(ValueError):
                c.run_study(out, **(options | {'paths': 8}))


if __name__ == '__main__':
    unittest.main()
