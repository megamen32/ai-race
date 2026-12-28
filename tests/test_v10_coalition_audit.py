"""Independent checks of the revised v10 coalition mathematics.

These tests use direct permutation counting and the outcome theorem for a
sequential binary project game, rather than the implementation's subset
weights or memoized game tree.  They do not select institutional finalists.
"""
from __future__ import annotations

import ctypes
from dataclasses import replace
import itertools
import math
from pathlib import Path
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from versions.v10_coalition.politics import (
    Rule, catalog, initial_control, lattice_count, pivotal_weights,
    sequential_endorsement, sabotage_factor, compensation_required,
    entrenchment_step, purge_probability,
)


def positive_compositions(total, parts):
    """Integer controls with a one-unit floor, generated without binomials."""
    for cuts in itertools.combinations(range(1, total), parts-1):
        endpoints = (0, *cuts, total)
        yield tuple(endpoints[i+1]-endpoints[i] for i in range(parts))


def permutation_pivotal(control, leader, threshold):
    """Literal random-order pivotal frequencies for a leader-veto game."""
    n = len(control)
    count = np.zeros(n, dtype=np.int64)
    for permutation in itertools.permutations(range(n)):
        support = 0.
        has_leader = False
        for actor in permutation:
            support += control[actor]
            has_leader = has_leader or actor == leader
            if has_leader and support+1e-12 >= threshold:
                count[actor] += 1
                break
    return count / math.factorial(n)


def coalitions_in_order(actors):
    for size in range(len(actors)+1):
        yield from itertools.combinations(actors, size)


class IndependentPoliticalMath(unittest.TestCase):
    def test_lattice_counts_require_all_actor_floors(self):
        for groups, expected in ((3, 84), (5, 126)):
            points = list(positive_compositions(10, groups+1))
            self.assertEqual(len(points), expected)
            self.assertEqual(lattice_count(groups), len(points))
            self.assertTrue(all(min(point) >= 1 and sum(point) == 10 for point in points))

    def test_all_four_actor_lattice_power_against_permutations(self):
        for units in positive_compositions(10, 4):
            control = np.asarray(units)/10
            for threshold in (.3, .4, .5, .67, .8):
                np.testing.assert_allclose(
                    pivotal_weights(control, 0, threshold),
                    permutation_pivotal(control, 0, threshold), atol=2e-15, rtol=0,
                    err_msg=f"control={control}, threshold={threshold}",
                )

    def test_six_actor_power_rotating_leader_and_unanimity(self):
        points = list(positive_compositions(10, 6))
        for units in points[::21]:
            control = np.asarray(units)/10
            for leader in (0, 3, 5):
                for threshold in (.3, .67, 1.):
                    observed = pivotal_weights(control, leader, threshold)
                    np.testing.assert_allclose(
                        observed, permutation_pivotal(control, leader, threshold),
                        atol=2e-15, rtol=0,
                    )
                    self.assertAlmostEqual(float(observed.sum()), 1, places=14)
                    self.assertTrue((observed >= 0).all())
                    if threshold == 1:
                        np.testing.assert_allclose(observed, np.ones(6)/6, atol=2e-15, rtol=0)
                    if control[leader]+1e-12 >= threshold:
                        expected = np.zeros(6); expected[leader] = 1.
                        np.testing.assert_allclose(observed, expected, atol=2e-15, rtol=0)

    def test_leader_veto_is_present_even_with_tiny_economic_control(self):
        control = np.array([.1, .7, .1, .1])
        # A nonleader controlling .7 still cannot propose alone. The weighted
        # game is unanimity between the incumbent and this strong group.
        np.testing.assert_allclose(pivotal_weights(control, 0, .67), [.5, .5, 0, 0])
        np.testing.assert_allclose(pivotal_weights(control, 1, .67), [0, 1, 0, 0])

    def test_sequential_outcome_exhaustive_private_preferences(self):
        # With outcome-only utilities, passing is feasible exactly when the
        # strictly willing invitees plus the proposer can meet support. Later
        # indifferent free riders decline, so accepted supporters need not
        # equal the set of all actors who prefer the proposal.
        controls = ([.3, .3, .2, .2], [.1, .6, .1, .2], [.4, .1, .3, .2])
        for control in controls:
            for leader in range(4):
                actors = tuple(i for i in range(4) if i != leader)
                for coalition in coalitions_in_order(actors):
                    for preferences in itertools.product((-2., 0., 3.), repeat=3):
                        reject = np.array([.4, -.1, .7, .2])
                        gains = np.zeros(4)
                        gains[list(actors)] = preferences
                        for threshold in (.3, .5, .67, .8):
                            result = sequential_endorsement(
                                control, leader, threshold, coalition,
                                reject+gains, reject_utilities=reject,
                            )
                            willing = [i for i in coalition if gains[i] > 1e-10]
                            feasible = control[leader]+sum(control[i] for i in willing)+1e-10 >= threshold
                            self.assertEqual(result.passed, feasible)
                            self.assertTrue(set(result.accepted) <= set(willing))
                            self.assertAlmostEqual(
                                result.support, control[leader]+sum(control[i] for i in result.accepted),
                            )
                            self.assertEqual(result.passed, result.support+1e-10 >= threshold)

    def test_authorization_and_emergency_support_are_distinct_games(self):
        c = [.3, .3, .2, .2]
        u = [2., -2., -2., -2.]
        self.assertFalse(sequential_endorsement(c, 0, .67, (1, 2, 3), u).passed)
        self.assertTrue(sequential_endorsement(c, 0, .3, (1, 2, 3), u).passed)
        # This is the witness used by the kernel audit: its implementation
        # must authorize a new emergency using .67, never using .3 itself.

    def test_repeated_entrenchment_reaches_controls_without_rounding(self):
        c = initial_control(3)
        for delta in (.05, .15, .3):
            k = np.zeros(4)
            for year in range(1, 61):
                k = entrenchment_step(c, k, delta)
                np.testing.assert_allclose(k, c*(1-(1-delta)**year), atol=2e-15, rtol=0)
                self.assertTrue(((k >= 0) & (k <= 1)).all())
            self.assertGreater(float(k.min()), 0)

    def test_compensation_does_not_remove_other_actors_sabotage(self):
        c = initial_control(5)
        k = np.array([.2, .7, .4, 0., .3, .9])
        for beta in (0., .5, 1., 2.):
            observed = sabotage_factor(c, k, [0, 2, 5], [2, 4], beta)
            expected = math.exp(-beta*(c[0]*(1+k[0])+c[5]*(1+k[5])))
            self.assertAlmostEqual(observed, expected, places=15)
        # The nominal transfer threshold is explicitly control-rent based.
        discount=.97; horizon=12
        expected = 1.7*1.3*.4*.07*sum(discount**t for t in range(horizon))
        self.assertAlmostEqual(compensation_required(.07, .7, 1.3, .4, discount, horizon), expected, places=14)

    def test_purge_contest_is_scale_invariant_and_target_entrenchment_hurts(self):
        for m in (1, 2, 4):
            for leader, target in ((.1, .5), (.3, .3), (.6, .1)):
                for k in (0., .5, 1.):
                    p = purge_probability(leader, target, k, m)
                    self.assertAlmostEqual(p, purge_probability(leader/2, target/2, k, m), places=15)
                    self.assertGreater(p, 0); self.assertLess(p, 1)
                    self.assertLessEqual(p, purge_probability(leader, target, 0, m))

    def test_regime_labels_are_operational_not_name_bonuses(self):
        for rule in catalog():
            expected = (
                'D' if rule.s >= .5 and not rule.purge and rule.r and rule.te and not rule.se
                else 'T' if rule.s <= .5 and not rule.r and not rule.te
                else 'H'
            )
            self.assertEqual(rule.family, expected)
        self.assertEqual(Rule(s=.5, se=.3, tau=1).family, 'H')


class IndependentKernelParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from versions.v10_coalition.engine import build_library
        cls.lib = build_library()
        ptr = np.ctypeslib.ndpointer(dtype=np.float64, flags='C_CONTIGUOUS')
        cls.lib.coalition_pivotal_weights.argtypes = [ptr, ctypes.c_int, ctypes.c_int, ctypes.c_double, ptr]
        cls.lib.coalition_pivotal_weights.restype = ctypes.c_int
        cls.lib.coalition_endorsement.argtypes = [ptr, ctypes.c_int, ctypes.c_int, ctypes.c_double,
            ctypes.c_int, ctypes.c_int, ptr, ctypes.c_double]
        cls.lib.coalition_endorsement.restype = ctypes.c_int

    def test_native_pivotal_power_against_independent_permutation_counts(self):
        for groups in (3, 5):
            c = initial_control(groups)
            for leader in range(groups+1):
                for threshold in (.3, .4, .5, .67, .8, 1.):
                    native = np.zeros(groups+1)
                    status = self.lib.coalition_pivotal_weights(c, groups+1, leader, threshold, native)
                    self.assertEqual(status, 0)
                    np.testing.assert_allclose(native, permutation_pivotal(c, leader, threshold), atol=2e-14, rtol=0)

    def test_native_sequential_game_matches_full_python_tree(self):
        for groups in (3, 5):
            c = initial_control(groups); n=groups+1
            for leader in range(n):
                actor_mask = ((1 << n)-1) ^ (1 << leader)
                for rotation in range(n):
                    ordered = tuple((rotation+j) % n for j in range(n) if (rotation+j) % n != leader)
                    for coalition_mask in range(1 << n):
                        if coalition_mask & (1 << leader):
                            continue
                        coalition=tuple(i for i in ordered if coalition_mask & (1 << i))
                        # Every actor is selfish under the same utility map;
                        # positive/negative roles rotate independently of office.
                        u = np.asarray([(-1., 0., 2.)[(j+rotation) % 3] for j in range(n)])
                        for threshold in (.3, .5, .67, .8):
                            py = sequential_endorsement(c, leader, threshold, coalition, u)
                            result = self.lib.coalition_endorsement(c, n, leader, threshold,
                                coalition_mask & actor_mask, rotation, u, 1e-10)
                            passed = result >= 0
                            mask = result if passed else -result-1
                            self.assertEqual(passed, py.passed)
                            self.assertEqual(mask, sum(1 << i for i in py.accepted))

    def test_support_tolerance_is_distinct_from_utility_tie_tolerance(self):
        # A floating support deficit between 1e-12 and 1e-10 must not be
        # accepted by Python while being rejected by the native kernel.
        c = np.array([.3-5e-11, .3+5e-11, .2, .2])
        u = np.ones(4)
        py = sequential_endorsement(c, 0, .5, (2,), u, epsilon=1e-10)
        native = self.lib.coalition_endorsement(c, 4, 0, .5, 1 << 2, 0, u, 1e-10)
        self.assertFalse(py.passed)
        self.assertLess(native, 0)
        c[0] += 5e-11; c[1] -= 5e-11
        self.assertTrue(sequential_endorsement(c, 0, .5, (2,), u).passed)
        self.assertGreaterEqual(self.lib.coalition_endorsement(c, 4, 0, .5, 1 << 2, 0, u, 1e-10), 0)


class IndependentCausalOrdering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from versions.v10_coalition.engine import Config, Evaluator, METRICS, TRACE_FIELDS
        cls.Config, cls.Evaluator = Config, Evaluator
        cls.f = {name: i for i, name in enumerate(TRACE_FIELDS)}
        cls.m = {name: i for i, name in enumerate(METRICS)}

    def test_emergency_is_authorized_by_current_threshold(self):
        cfg = self.Config(years=8, horizon=6, sigma=2, influence=.1,
                          office_value=0, delegation_cost=0)
        ev = self.Evaluator(cfg, paths=16, seed=70111, workers=2, n=2)
        rule = Rule(s=.67, se=.3, tau=2)
        _, trace = ev.trace([rule, rule])
        f = self.f
        granted = trace[..., f['grant_requested']] > .5
        self.assertGreater(int(granted.sum()), 0, 'probe must actually authorize emergencies')
        np.testing.assert_array_equal(trace[..., f['support_threshold']][granted], np.full(int(granted.sum()), rule.s))
        self.assertTrue((trace[..., f['support_at_vote']][granted]+1e-12 >= rule.s).all())
        for row in trace.reshape(-1, trace.shape[-1]):
            if not row[f['project_accepted']]:
                continue
            leader = int(row[f['leader_at_vote']])
            mask = int(row[f['accepted_mask']])
            invited = int(row[f['coalition_mask']])
            self.assertEqual(mask & (1 << leader), 0)
            self.assertEqual(mask & ~invited, 0)
            support = row[f[f'vote_control{leader}']] + sum(
                row[f[f'vote_control{i}']] for i in range(4) if mask & (1 << i)
            )
            self.assertAlmostEqual(support, row[f['support_at_vote']], places=14)
            self.assertGreaterEqual(support+1e-12, row[f['support_threshold']])

    def test_no_extra_exogenous_alpha_gate(self):
        cfg = self.Config(years=8, horizon=6, sigma=2, influence=.1, office_value=0)
        rules = [Rule(), Rule(s=.3, r=0, te=0), Rule(s=.67, se=.3, tau=2)]
        profiles = [[r, rules[(i+1) % len(rules)]] for i, r in enumerate(rules)]
        ev = self.Evaluator(cfg, paths=8, seed=873, workers=2, n=2)
        normal, normal_trace = ev.evaluate(profiles, trace=True)
        ev.constants[19:25] = 0.  # Legacy alpha table must be irrelevant here.
        zero_alpha, zero_trace = ev.evaluate(profiles, trace=True)
        np.testing.assert_array_equal(normal, zero_alpha)
        np.testing.assert_array_equal(normal_trace, zero_trace)
        self.assertGreater(int(normal_trace[..., self.f['project_executed']].sum()), 0)

    def test_purge_is_after_project_and_charged_on_both_branches(self):
        # This is an intentional stress configuration that exercises both
        # purge outcomes. It is not a production estimate or selected policy.
        cfg = self.Config(years=1, horizon=6, sigma=2, influence=10,
                          office_value=0, control_weight=1, chi=.001, xi=.05)
        ev = self.Evaluator(cfg, paths=16, seed=70111, workers=2, n=2)
        rule = Rule(s=.3, r=0, te=0)
        raw, trace = ev.evaluate([[rule, rule], [replace(rule, purge=True)]*2], trace=True)
        f, m = self.f, self.m
        purged = trace[1, ..., f['purge']] > .5
        success = trace[1, ..., f['purge_success']] > .5
        self.assertGreater(int(success.sum()), 0)
        self.assertGreater(int((purged & ~success).sum()), 0)
        self.assertGreater(float(trace[..., f['current_actual']].sum()), 0)
        for name in ('mode', 'project_accepted', 'project_executed', 'execution_probability',
                     'current_actual', 'current_plan', 'coalition_mask', 'accepted_mask', 'alignment'):
            np.testing.assert_array_equal(trace[0, ..., f[name]], trace[1, ..., f[name]], err_msg=name)
        # Physical investment was already made before either power action.
        np.testing.assert_array_equal(raw[0, ..., m['gdp_potential_next']], raw[1, ..., m['gdp_potential_next']])
        gdp = trace[..., f['gdp']]
        cost_fraction = trace[..., f['power_cost']]
        gross = gdp/(1-cost_fraction)
        np.testing.assert_allclose(gross[0], gross[1], rtol=2e-15, atol=1e-12)
        np.testing.assert_allclose(raw[..., m['gdp']], gdp[:, :, -1], rtol=0, atol=0)
        np.testing.assert_allclose(raw[..., m['cumulative_gdp']], gdp.sum(axis=2), rtol=0, atol=0)
        np.testing.assert_allclose(raw[..., m['power_output_loss']], (gross*cost_fraction).sum(axis=2), rtol=2e-14, atol=1e-12)
        expected_purge_loss = (gross*cfg.chi*trace[..., f['purge']]).sum(axis=2)
        np.testing.assert_allclose(raw[..., m['purge_output_loss']], expected_purge_loss, rtol=2e-14, atol=1e-12)
        self.assertTrue((raw[1, ..., m['purge_output_loss']][purged[:, 0]] > 0).all())
        expected_skill = np.where(success, 1-cfg.xi, 1.)
        np.testing.assert_allclose(trace[1, ..., f['competence']], expected_skill, rtol=0, atol=1e-15)
        self.assertTrue((raw[..., m['fiscal_error']] < 1e-10).all())

    def test_no_funded_investment_means_no_control_or_alignment_progress(self):
        cfg = self.Config(years=8, horizon=6, sigma=2, influence=0, office_value=0,
                          course_rate=0, compensation_enabled=False)
        ev = self.Evaluator(cfg, paths=16, seed=70111, workers=2, n=2)
        ev.constants[16:19] = 2.  # Execution costs consume the entire fund.
        ev.constants[2] = 0.
        raw, trace = ev.trace([Rule(s=.3, r=0, te=0)]*2)
        f, m = self.f, self.m
        self.assertGreater(int(trace[..., f['project_executed']].sum()), 0)
        np.testing.assert_array_equal(trace[..., f['current_actual']], 0)
        np.testing.assert_array_equal(trace[..., f['alignment']], 0)
        np.testing.assert_array_equal(raw[..., m['W']], 0)
        controls = trace[..., [f[f'control{i}'] for i in range(4)]]
        np.testing.assert_array_equal(controls, np.broadcast_to(initial_control(3), controls.shape))

    def test_identical_actions_have_no_regime_name_bonus(self):
        cfg = self.Config(years=4, horizon=6, sigma=0, influence=0,
                          office_value=0, valuation_scale=0, compensation_enabled=False)
        ev = self.Evaluator(cfg, paths=8, seed=914, workers=2, n=2)
        rules = [Rule(), Rule(s=.3, r=0, te=0, purge=True), Rule(s=.67, se=.3, tau=1)]
        raw, trace = ev.evaluate([[r, r] for r in rules], trace=True)
        self.assertTrue((trace[..., self.f['mode']] == 3).all())
        for i in range(1, len(rules)):
            np.testing.assert_array_equal(raw[0], raw[i])
            for name in ('gdp', 'alignment', 'current_actual', 'current_plan', 'purge', 'capture_ever'):
                np.testing.assert_array_equal(trace[0, ..., self.f[name]], trace[i, ..., self.f[name]])


if __name__ == '__main__':
    unittest.main()
