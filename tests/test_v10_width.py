"""Independent input, replay, accounting and width-mechanism checks.

Analytical identities are tested separately. These tests do not choose a
winning institutional rule or assume that a finite best width must exist.
"""
from __future__ import annotations

import ctypes
from dataclasses import fields, replace
import itertools
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from versions.v10_width.engine import Config, Evaluator, METRICS, TRACE_FIELDS, initial_trust
from versions.v10_coalition.engine import Config as LegacyConfig, Evaluator as LegacyEvaluator
from versions.v10_coalition.engine import METRICS as LEGACY_METRICS, TRACE_FIELDS as LEGACY_TRACE_FIELDS
from versions.v10_coalition.politics import Rule, initial_control


def permutation_pivotal(control, leader, threshold):
    """Exhaustive random-order frequencies, independent of subset formulas."""
    count = np.zeros(len(control), dtype=np.int64)
    for permutation in itertools.permutations(range(len(control))):
        support, has_leader = 0., False
        for actor in permutation:
            support += control[actor]
            has_leader = has_leader or actor == leader
            if has_leader and support + 1e-12 >= threshold:
                count[actor] += 1
                break
    return count / math.factorial(len(control))


class WidthInputs(unittest.TestCase):
    def test_persistent_types_have_common_random_prefixes_across_width_and_sample_size(self):
        small_config = Config(actors=4, trust_mean=.35, trust_concentration=4.)
        small = initial_trust(small_config, 3, 2, 107)
        large = initial_trust(replace(small_config, actors=20), 8, 3, 107)
        np.testing.assert_array_equal(small, large[:3, :2, :4])
        self.assertFalse(np.array_equal(small, initial_trust(small_config, 3, 2, 108)))
        self.assertFalse(np.array_equal(small[:, 0], small[:, 1]))
        self.assertTrue(((small >= 0) & (small <= 1)).all())

    def test_beta_endpoint_means_and_zero_concentration_are_deterministic(self):
        for mean, concentration in itertools.product((0., 1.), (0., .1, 10.)):
            types = initial_trust(Config(actors=6, trust_mean=mean, trust_concentration=concentration),
                                  4, 2, 991)
            np.testing.assert_array_equal(types, np.full((4, 2, 6), mean))
        homogeneous = initial_trust(Config(actors=8, trust_mean=.37, trust_concentration=0),
                                    4, 2, 991)
        np.testing.assert_array_equal(homogeneous, np.full((4, 2, 8), .37))

    def test_beta_types_match_configured_marginal_mean_and_variance(self):
        # A fixed addressed sample checks the shape-parameter interpretation,
        # not future shocks or a fitted outcome in the economic model.
        mean, concentration = .35, 4.
        types = initial_trust(Config(actors=6, trust_mean=mean, trust_concentration=concentration),
                              4096, 2, 741)
        variance = mean*(1-mean)/(concentration+1)
        self.assertAlmostEqual(float(types.mean()), mean,
                               delta=6*math.sqrt(variance/types.size))
        self.assertAlmostEqual(float(types.var()), variance, delta=.002)

    def test_actor_width_does_not_change_country_count_or_total_resources(self):
        # Only the width library is mocked: inherited country inputs are real.
        with patch('versions.v10_width.engine.build_library', return_value=object()):
            ev = Evaluator(Config(actors=20, years=2, horizon=1), n=2, paths=3)
        self.assertEqual(ev.weights.shape, (2, 20))
        self.assertEqual(ev.trusts.shape, (3, 2, 20))
        self.assertEqual(ev.country.shape[0], 2)
        np.testing.assert_allclose(ev.weights.sum(-1), 1., atol=1e-15, rtol=0)
        with self.assertRaisesRegex(ValueError, 'country count'):
            Evaluator(Config(actors=4), n=4)

    def test_tiny_and_zero_resource_shares_survive_without_floor_or_renormalization(self):
        weights = np.array([1-1e-8-1e-10, 1e-8, 1e-10, 0.])
        trusts = np.arange(24, dtype=float).reshape(3, 2, 4)/24
        with patch('versions.v10_width.engine.build_library', return_value=object()):
            ev = Evaluator(Config(actors=4, years=2, horizon=1), n=2, paths=3,
                           weights=weights, trusts=trusts)
        np.testing.assert_array_equal(ev.weights, np.tile(weights, (2, 1)))
        np.testing.assert_array_equal(ev.trusts, trusts)

    def test_incomplete_weights_and_wrong_trust_shapes_are_rejected(self):
        config = Config(actors=4, years=2, horizon=1)
        for weights in ([.3, .2, .1, .1], [.2, .3, -.1, .6], [1., 0., 0.],
                        [.3, .2, .2, math.nan], [[.25]*4]*3):
            with self.assertRaisesRegex(ValueError, 'resource vector'):
                Evaluator(config, n=2, paths=3, weights=weights)
        for trusts in (np.zeros((2, 3, 4)), np.ones((3, 2, 4))*1.01,
                       np.ones((3, 2, 4))*math.nan):
            with self.assertRaisesRegex(ValueError, 'trusts must have shape'):
                Evaluator(config, n=2, paths=3, trusts=trusts)

    def test_disabled_default_weights_retain_legacy_definition(self):
        for actors in (4, 6):
            with patch('versions.v10_width.engine.build_library', return_value=object()):
                ev = Evaluator(Config(actors=actors, enabled=False, years=2, horizon=1),
                               n=2, paths=2)
            np.testing.assert_array_equal(ev.weights,
                                          np.tile(initial_control(actors-1), (2, 1)))

    def test_width_configuration_rejects_invalid_probabilities_and_precision(self):
        for kwargs in (dict(actors=1), dict(actors=21), dict(actors=2.5),
                       dict(actors=20, control_floor=.1), dict(trust_mean=1.1),
                       dict(trust_concentration=-1), dict(own_plan_quality=-.01),
                       dict(imitation_eta=1.01), dict(shock_correlation=1.01),
                       dict(selection_rate=-.01),
                       dict(exact_limit=7), dict(shapley_samples=0),
                       dict(enabled=False, actors=3), dict(leader_perfect=1),
                       dict(leader_perfect_country=-2), dict(leader_perfect_country=3),
                       dict(leader_perfect_country=.5), dict(leader_perfect_country=True)):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Config(**kwargs)

    def test_perfect_leader_country_must_exist_in_the_run(self):
        with self.assertRaisesRegex(ValueError, 'perfect-leader country'):
            Evaluator(Config(leader_perfect=True, leader_perfect_country=2), n=2)


def actor_columns(field, actors):
    return [TRACE_FIELDS.index(f'{field}_{i}') for i in range(actors)]


def trace_column(trace, name):
    return trace[..., TRACE_FIELDS.index(name)]


class WidthDynamics(unittest.TestCase):
    def test_control_trust_and_entrenchment_bounds_across_supported_widths(self):
        for actors in (2, 4, 8, 20):
            config = Config(actors=actors, years=3, horizon=1, imitation_eta=.3,
                            control_weight=1., elections_enabled=False, purges_enabled=False)
            ev = Evaluator(config, n=2, paths=2, workers=1, seed=831)
            raw, tr = ev.trace([Rule(s=.3, r=0, te=0)]*2, autonomy=.6)
            controls = tr[..., actor_columns('control', actors)]
            trust = tr[..., actor_columns('trust', actors)]
            entrenchment = tr[..., actor_columns('entrenchment', actors)]
            choices = tr[..., actor_columns('oracle_choice', actors)]
            self.assertTrue(np.isfinite(raw).all())
            self.assertTrue(np.isfinite(tr).all())
            np.testing.assert_allclose(controls.sum(-1), 1., atol=2e-12, rtol=0)
            self.assertTrue((controls >= -1e-12).all())
            self.assertTrue(((trust >= 0) & (trust <= 1)).all())
            self.assertTrue(((entrenchment >= 0) & (entrenchment <= 1)).all())
            self.assertTrue(np.isin(choices, (0., 1.)).all())
            self.assertTrue(((raw[..., METRICS.index('W')] >= 0) &
                             (raw[..., METRICS.index('W')] <= 1)).all())
            self.assertLess(float(raw[..., METRICS.index('fiscal_error')].max()), 1e-10)
            self.assertLess(float(raw[..., METRICS.index('control_sum_error')].max()), 1e-10)
            self.assertLess(float(raw[..., METRICS.index('budget_slice_error')].max()), 1e-10)
            np.testing.assert_array_equal(raw[..., METRICS.index('gdp')],
                                          trace_column(tr, 'gdp')[:, -1])
            np.testing.assert_allclose(raw[..., METRICS.index('cumulative_gdp')],
                                       trace_column(tr, 'gdp').sum(axis=1), rtol=1e-13)

    def test_eta_zero_keeps_individual_types_fixed_despite_observed_returns(self):
        config = Config(actors=4, years=5, horizon=2, imitation_eta=0,
                        control_weight=1., purges_enabled=False)
        trusts = np.tile([0., .2, .8, 1.], (3, 2, 1))
        ev = Evaluator(config, n=2, paths=3, workers=1, seed=713, trusts=trusts)
        raw, tr = ev.trace([Rule(s=.3, r=0, te=0)]*2, autonomy=.7)
        expected = np.broadcast_to(trusts[:, None], (3, 5, 2, 4))
        np.testing.assert_array_equal(tr[..., actor_columns('trust', 4)], expected)
        self.assertTrue((raw[..., METRICS.index('imitation_steps')] == 0).all())
        choices = tr[..., actor_columns('oracle_choice', 4)]
        self.assertTrue((choices[..., 0] == 0).all())
        self.assertTrue((choices[..., 3] == 1).all())

    def test_perfectly_common_choice_shock_removes_independent_pilot_advantage(self):
        config = Config(actors=8, years=4, horizon=1, trust_mean=.35,
                        trust_concentration=0, shock_correlation=1,
                        control_weight=1., influence=0, office_value=0,
                        imitation_eta=0, selection_rate=0,
                        elections_enabled=False, purges_enabled=False)
        _, tr = Evaluator(config, n=2, paths=4, workers=1, seed=414).trace(
            [Rule(s=.3, r=0, te=0)]*2, autonomy=.6)
        choices = tr[..., actor_columns('oracle_choice', 8)]
        np.testing.assert_array_equal(choices, np.broadcast_to(choices[..., :1], choices.shape))
        # Under equal types and one common uniform, any = one actor's choice;
        # the independent 1-(1-p)^n expression is inapplicable here.
        np.testing.assert_array_equal(choices.max(axis=-1), choices[..., 0])

    def test_full_choice_persistence_retains_initial_decisions_without_course_reset(self):
        config = Config(actors=4, years=4, horizon=1, adoption_persistence=1,
                        course_rate=0, imitation_eta=0, selection_rate=0,
                        control_weight=1., influence=0, office_value=0,
                        elections_enabled=False, purges_enabled=False)
        _, tr = Evaluator(config, n=2, paths=3, workers=1, seed=415).trace(
            [Rule(s=.3, r=0, te=0)]*2, autonomy=.6)
        choices = tr[..., actor_columns('oracle_choice', 4)]
        np.testing.assert_array_equal(choices, np.broadcast_to(choices[:, :1], choices.shape))

    def test_perfect_incumbent_listens_even_when_all_initial_types_are_zero(self):
        config = Config(actors=4, years=4, horizon=1, leader_perfect=True,
                        trust_mean=0, imitation_eta=0, control_shift=0,
                        control_weight=1., influence=0, office_value=0,
                        elections_enabled=False, purges_enabled=False)
        ev = Evaluator(config, n=2, paths=3, workers=1, seed=612)
        _, tr = ev.trace([Rule(s=.3, r=0, te=0)]*2, autonomy=.5)
        choices = tr[..., actor_columns('oracle_choice', 4)]
        leaders = trace_column(tr, 'leader_at_vote').astype(int)
        incumbent_choices = np.take_along_axis(choices, leaders[..., None], axis=-1)[..., 0]
        np.testing.assert_array_equal(incumbent_choices, 1.)
        np.testing.assert_array_equal(choices.sum(-1), 1.)

    def test_focal_perfect_leader_preserves_opponents_trust_and_adoption_inputs(self):
        config = Config(actors=4, years=3, horizon=1, trust_mean=0,
                        imitation_eta=0, selection_rate=0, control_shift=0,
                        course_rate=0, control_weight=1., influence=0, office_value=0,
                        elections_enabled=False, purges_enabled=False)
        profiles = [Rule(s=.3, r=0, te=0)] * 3
        baseline = Evaluator(config, n=3, paths=3, workers=1, seed=612)
        focal = Evaluator(replace(config, leader_perfect=True, leader_perfect_country=0),
                          n=3, paths=3, workers=1, seed=612)
        universal = Evaluator(replace(config, leader_perfect=True),
                              n=3, paths=3, workers=1, seed=612)
        np.testing.assert_array_equal(focal.trusts, baseline.trusts)
        np.testing.assert_array_equal(focal.weights, baseline.weights)
        _, original = baseline.trace(profiles, autonomy=.5)
        _, isolated = focal.trace(profiles, autonomy=.5)
        _, all_leaders = universal.trace(profiles, autonomy=.5)
        choices = actor_columns('oracle_choice', 4)
        probabilities = actor_columns('trust', 4)
        # Rival realized economies may respond through the common chip market.
        # Their latent trust, adoption rule and random choices are unchanged.
        np.testing.assert_array_equal(isolated[:, :, 1:, choices], original[:, :, 1:, choices])
        np.testing.assert_array_equal(isolated[:, :, 1:, probabilities], original[:, :, 1:, probabilities])
        np.testing.assert_array_equal(original[..., choices], 0.)
        leaders = trace_column(isolated, 'leader_at_vote').astype(int)
        selected = np.take_along_axis(isolated[..., choices], leaders[..., None], axis=-1)[..., 0]
        np.testing.assert_array_equal(selected[..., 0], 1.)
        np.testing.assert_array_equal(selected[..., 1:], 0.)
        universal_leaders = trace_column(all_leaders, 'leader_at_vote').astype(int)
        universal_choices = np.take_along_axis(all_leaders[..., choices], universal_leaders[..., None], axis=-1)[..., 0]
        np.testing.assert_array_equal(universal_choices, 1.)

    def test_learning_and_resource_selection_are_separate_and_follow_observed_results(self):
        config = Config(actors=4, years=2, horizon=1, imitation_eta=0,
                        selection_rate=0, own_plan_quality=.1, control_shift=0,
                        control_weight=1., influence=0, office_value=0, beta=0,
                        sigma=0, elections_enabled=False, purges_enabled=False)
        trusts = np.tile([0., 0., 1., 1.], (4, 2, 1))
        traces = []
        for scenario in (config, replace(config, imitation_eta=.3), replace(config, selection_rate=.3)):
            ev = Evaluator(scenario, n=2, paths=4, workers=1, seed=753, trusts=trusts)
            _, tr = ev.trace([Rule(s=.3, r=0, te=0)]*2, autonomy=1.)
            traces.append(tr)
        neutral, learning, selection = traces
        controls = actor_columns('control', 4)
        probabilities = actor_columns('trust', 4)
        # Both mechanisms act after current investment: switching either on
        # cannot retroactively change the first physical result or its funding.
        for candidate in (learning, selection):
            for name in ('gdp', 'gross_output', 'project_spending', 'net_budget'):
                np.testing.assert_array_equal(trace_column(neutral, name)[:, 0],
                                              trace_column(candidate, name)[:, 0])
        np.testing.assert_allclose(neutral[..., controls], .25, rtol=0, atol=1e-14)
        np.testing.assert_allclose(learning[..., controls], .25, rtol=0, atol=1e-14)
        self.assertTrue(np.any(np.abs(selection[..., controls]-.25) > 1e-10))
        expected = np.broadcast_to(trusts[:, None], (4, 2, 2, 4))
        np.testing.assert_array_equal(neutral[..., probabilities], expected)
        np.testing.assert_array_equal(selection[..., probabilities], expected)
        self.assertTrue(np.any(np.abs(learning[..., probabilities]-expected) > 1e-10))

    def test_disabled_feature_replays_both_legacy_actor_counts_bit_for_bit(self):
        profiles = [[Rule(), Rule(s=.3, r=0, te=0)],
                    [Rule(s=.67, se=.3, tau=1), Rule()]]
        for actors in (4, 6):
            config = Config(actors=actors, enabled=False, years=4, horizon=2,
                            symmetric_countries=False, trust_mean=0, imitation_eta=.3)
            old_values = {f.name: getattr(config, f.name) for f in fields(LegacyConfig)
                          if f.name != 'groups'}
            legacy = LegacyConfig(groups=actors-1, **old_values)
            old_raw, old_trace = LegacyEvaluator(legacy, n=2, paths=2, workers=1, seed=317).evaluate(
                profiles, trace=True)
            raw, tr = Evaluator(config, n=2, paths=2, workers=1, seed=317).evaluate(
                profiles, trace=True, autonomy=0.)
            np.testing.assert_array_equal(raw[..., :len(LEGACY_METRICS)], old_raw)
            np.testing.assert_array_equal(tr[..., :len(LEGACY_TRACE_FIELDS)], old_trace)

    def test_enabled_neutral_limit_reproduces_legacy_physics_and_politics(self):
        profiles = [[Rule(), Rule(s=.3, r=0, te=0)],
                    [Rule(s=.67, se=.3, tau=1), Rule()]]
        for actors in (4, 6):
            config = Config(actors=actors, years=3, horizon=2, trust_mean=1,
                            imitation_eta=0, selection_rate=0, control_floor=.1,
                            symmetric_countries=False)
            old_values = {f.name: getattr(config, f.name) for f in fields(LegacyConfig)
                          if f.name != 'groups'}
            legacy = LegacyConfig(groups=actors-1, **old_values)
            old_raw = LegacyEvaluator(legacy, n=2, paths=2, workers=1, seed=317).evaluate(profiles)
            raw = Evaluator(config, n=2, paths=2, workers=1, seed=317,
                            weights=initial_control(actors-1)).evaluate(profiles, autonomy=0.)
            # This executes the new budget kernel, unlike the disabled replay.
            np.testing.assert_array_equal(raw[..., :len(LEGACY_METRICS)], old_raw)

    def test_profile_order_and_worker_count_do_not_change_random_trajectories(self):
        config = Config(actors=8, years=3, horizon=1, control_weight=1.,
                        purges_enabled=False, elections_enabled=False)
        profiles = [[Rule(), Rule(s=.3, r=0, te=0)],
                    [Rule(s=.67, se=.3, tau=1), Rule()]]
        autonomy = np.array([[.7, 0.], [.2, .4]])
        first = Evaluator(config, n=2, paths=3, workers=1, seed=96).evaluate(
            profiles, autonomy=autonomy)
        reversed_order = Evaluator(config, n=2, paths=3, workers=2, seed=96).evaluate(
            profiles[::-1], autonomy=autonomy[::-1])
        np.testing.assert_array_equal(first, reversed_order[::-1])

    def test_debt_stocks_flows_and_disjoint_budgets_reconstruct_independent_identities(self):
        config = Config(actors=4, years=6, horizon=1, trust_mean=1,
                        beta=0, sigma=0, control_shift=0, control_weight=1.,
                        influence=0, office_value=0, elections_enabled=False, purges_enabled=False)
        ev = Evaluator(config, n=2, paths=3, workers=1, seed=17, weights=[.6, .15, .15, .1])
        profiles = [[Rule(s=.3, r=0, te=0)]*2]*3
        _, tr = ev.evaluate(profiles, trace=True, autonomy=np.array([[0., 0.], [.4, .4], [1., 1.]]))
        amort, rd, re = (ev.economic_config[key] for key in ('amort', 'rd', 're'))
        column = lambda name: trace_column(tr, name)
        for prefix, credit in (('LD', 'new_domestic_credit'), ('LE', 'new_external_credit')):
            before, after = column(prefix+'_before'), column(prefix+'_after')
            np.testing.assert_allclose(after, (1-amort)*before+column(credit), rtol=1e-12, atol=1e-11)
            np.testing.assert_array_equal(before[:, :, 0], 0.)
            np.testing.assert_array_equal(before[:, :, 1:], after[:, :, :-1])
        np.testing.assert_allclose(column('domestic_service'), (amort+rd)*column('LD_before'),
                                   rtol=1e-12, atol=1e-11)
        np.testing.assert_allclose(column('external_service'), (amort+re)*column('LE_before'),
                                   rtol=1e-12, atol=1e-11)
        np.testing.assert_allclose(column('base_budget'), ev.economic_config['fund']*column('gross_output'),
                                   rtol=1e-12, atol=1e-11)
        net = (column('base_budget')+column('new_domestic_credit')+column('new_external_credit')
               -column('domestic_service')-column('external_service'))
        np.testing.assert_allclose(column('net_budget'), net, rtol=1e-12, atol=1e-11)
        np.testing.assert_allclose(column('central_budget')+column('autonomous_budget'), net,
                                   rtol=1e-12, atol=1e-11)
        # Current realized GDP and consumption both include power-stage costs.
        available = column('gdp')+column('new_external_credit')-column('external_service')
        uses = (column('current_consumption')+column('ordinary_investment')
                +column('project_spending')+column('overhead_spending'))
        np.testing.assert_allclose(available, uses, rtol=1e-11, atol=1e-10)
        debt_ratio = (column('LD_after')+column('LE_after'))/column('gross_output')
        self.assertLessEqual(float(debt_ratio.max()), float(ev.constants[8])+1e-10)
        self.assertGreater(float(column('new_domestic_credit').max()), 0.)
        self.assertGreater(float(column('domestic_service').max()), 0.)
        self.assertTrue((column('current_consumption') >= 0).all())


class WidthPoliticalCalibration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from versions.v10_width.engine import build_library
        cls.lib = build_library()
        double_array = np.ctypeslib.ndpointer(dtype=np.float64, flags='C_CONTIGUOUS')
        cls.lib.width_pivotal_weights.argtypes = [double_array, ctypes.c_int, ctypes.c_int,
                                                ctypes.c_double, ctypes.c_int, ctypes.c_int, double_array]
        cls.lib.width_pivotal_weights.restype = ctypes.c_int
        cls.lib.width_best_coalition.argtypes = [double_array, ctypes.c_int, ctypes.c_int,
                                               ctypes.c_double, double_array, ctypes.c_double, double_array]
        cls.lib.width_best_coalition.restype = ctypes.c_int

    def pivotal(self, controls, leader, threshold, exact_limit=6, samples=128):
        controls = np.ascontiguousarray(controls, dtype=np.float64)
        result = np.zeros(len(controls))
        status = self.lib.width_pivotal_weights(controls, len(controls), leader, threshold,
                                                exact_limit, samples, result)
        self.assertEqual(status, 0)
        self.assertTrue((result >= 0).all())
        self.assertAlmostEqual(float(result.sum()), 1., places=12)
        return result

    def test_exact_pivotal_weights_against_literal_permutation_enumeration(self):
        for controls in ([.8, .2], [.01, .49, .25, .25], [.1, .2, .3, .05, .15, .2]):
            for leader, threshold in itertools.product((0, len(controls)-1), (.3, .67, 1.)):
                np.testing.assert_allclose(self.pivotal(controls, leader, threshold),
                                           permutation_pivotal(controls, leader, threshold),
                                           rtol=0, atol=3e-15)

    def test_sampled_pivotal_weights_calibrate_and_improve_at_higher_precision(self):
        low_error, high_error = [], []
        for controls in ([.01, .49, .25, .25], [.1, .2, .3, .05, .15, .2]):
            for leader, threshold in itertools.product((0, len(controls)-1), (.3, .67, 1.)):
                exact = permutation_pivotal(controls, leader, threshold)
                low = self.pivotal(controls, leader, threshold, exact_limit=2, samples=128)
                high = self.pivotal(controls, leader, threshold, exact_limit=2, samples=16384)
                np.testing.assert_array_equal(high, self.pivotal(controls, leader, threshold,
                                                                 exact_limit=2, samples=16384))
                # Conservative per-coordinate Monte Carlo calibration bound.
                self.assertLess(float(np.max(np.abs(high-exact))), .025)
                low_error.extend((low-exact)**2)
                high_error.extend((high-exact)**2)
        self.assertLess(math.sqrt(float(np.mean(high_error))), math.sqrt(float(np.mean(low_error))))

    def test_large_node_with_sufficient_incumbent_control_is_exactly_dictatorial(self):
        expected = np.zeros(20); expected[0] = 1.
        np.testing.assert_array_equal(self.pivotal([.6]+[.4/19]*19, 0, .3, samples=128), expected)

    def test_large_coalition_feasibility_matches_willing_weight_theorem(self):
        for actors in (4, 6, 20):
            controls = np.arange(1, actors+1, dtype=float)
            controls /= controls.sum()
            for proposer, threshold in itertools.product((0, actors-1), (.3, .67, .9)):
                utilities = np.where(np.arange(actors) % 3 == 0, -1., 2.)
                utilities[proposer] = 3.
                result = np.zeros(3)
                status = self.lib.width_best_coalition(controls, actors, proposer, threshold,
                                                       utilities, 1e-10, result)
                self.assertEqual(status, 0)
                willing = [i for i in range(actors) if i != proposer and utilities[i] > 1e-10]
                feasible = controls[proposer]+controls[willing].sum()+1e-12 >= threshold
                self.assertEqual(bool(result[0]), feasible)
                if feasible:
                    accepted = [i for i in range(actors) if int(result[1]) & (1 << i)]
                    self.assertTrue(set(accepted) <= set(willing))
                    self.assertAlmostEqual(result[2], controls[proposer]+controls[accepted].sum(), places=13)
                    self.assertGreaterEqual(result[2]+1e-12, threshold)

    def test_fast_coalition_matches_exhaustive_small_node_tie_breaks(self):
        rng = np.random.default_rng(413)
        for actors in (4, 6):
            for case in range(12):
                # Integer resource units keep support boundary cases exact.
                controls = rng.integers(1, 10, actors).astype(float)
                controls /= controls.sum()
                utilities = rng.choice([-1., 0., 1e-10, 1e-10+1e-12, 2.], actors)
                proposer = case % actors
                utilities[proposer] = 2.
                for threshold in (.3, .5, .67, .8, 1.):
                    feasible_masks = []
                    for mask in range(1 << actors):
                        if mask & (1 << proposer):
                            continue
                        members = [i for i in range(actors) if mask & (1 << i)]
                        if any(utilities[i] <= 1e-10 for i in members):
                            continue
                        if controls[proposer]+controls[members].sum()+1e-12 >= threshold:
                            feasible_masks.append(mask)
                    result = np.zeros(3)
                    status = self.lib.width_best_coalition(controls, actors, proposer, threshold,
                                                           utilities, 1e-10, result)
                    self.assertEqual(status, 0)
                    self.assertEqual(bool(result[0]), bool(feasible_masks))
                    if feasible_masks:
                        expected = min(feasible_masks, key=lambda mask: (mask.bit_count(), mask))
                        self.assertEqual(int(result[1]), expected)


if __name__ == '__main__':
    unittest.main()
