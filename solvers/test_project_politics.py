import functools
from fractions import Fraction
import itertools
import unittest

import numpy as np

from solvers.fast_country import load_reference
from versions.v7.politics import PoliticalGame
from versions.v9.exact import rate_fractions, rates, scaled_floats, scaled_float_bounds
from versions.v9.politics import (
    CONSTITUTIONS, ProjectPoliticalTables, fixed_return_cash,
    normalize_rule, rule_catalog, selection_table,
)


def configured(rules=None, settings=None, cost=.1):
    ref = load_reference('v7')
    c = ref.cfg('base')
    a, e = rates(c)
    return ProjectPoliticalTables(c, None, None, rules or rule_catalog('constant')[:1],
                                   settings or {}, cost), c, a, e


class ProjectRuleTests(unittest.TestCase):
    def test_default_project_probabilities_and_cdf_are_correctly_rounded(self):
        g, _, _, _ = configured(settings=dict(horizon=1))
        expected, cdf = [], []
        for controls in g.states:
            weights = [int(controls[d])*int(controls[r]) for d, r in g.projects]
            expected.append([weight/sum(weights) for weight in weights])
            cdf.append([sum(weights[:i+1])/sum(weights) for i in range(len(weights))])
        np.testing.assert_array_equal(g.project_probability, expected)
        np.testing.assert_array_equal(g.cdf, cdf)

    def test_extreme_recipient_bias_has_finite_normalized_project_cdf(self):
        for bias in (10000.,):
            with self.subTest(bias=bias):
                g, _, _, _ = configured(settings=dict(horizon=2, recipient_bias=bias))
                self.assertTrue(np.isfinite(g.project_probability).all())
                self.assertTrue(np.isfinite(g.cdf).all())
                self.assertTrue(np.isfinite(g.power_values).all())
                np.testing.assert_allclose(g.project_probability.sum(axis=1), 1., atol=2e-15)
                np.testing.assert_array_equal(g.cdf[:, -1], 1.)
                self.assertTrue((np.diff(g.cdf, axis=1) >= 0).all())
                # Only the largest recipient(s) retain mass at these biases;
                # when tied, donor weights still split their probabilities.
                s = g.initial((5, 3, 2))
                expected = np.array([0., 0., .6, 0., .4, 0.])
                np.testing.assert_allclose(g.project_probability[s], expected, atol=2e-15)

    def test_unsupported_exact_bias_fails_explicitly(self):
        for bias in (.5, 10001, np.finfo(float).max, float('inf'), -1,
                     Fraction(2**1000+1, 2**1000), -Fraction(1, 2**2000)):
            with self.subTest(bias=bias):
                with self.assertRaisesRegex(ValueError, 'integer from 0 to 10000'):
                    configured(settings=dict(horizon=1, recipient_bias=bias))

    def test_exact_probability_validation_does_not_round_invalid_values_into_range(self):
        _, c, _, _ = configured(settings=dict(horizon=1))
        alpha, execution = rate_fractions(c)
        too_large = Fraction(2**1000+1, 2**1000)
        too_small = -Fraction(1, 2**2000)
        for bad in (too_large, too_small):
            for name in ('alpha', 'execution'):
                a, e = [list(row) for row in alpha], [list(row) for row in execution]
                (a if name == 'alpha' else e)[0][0] = bad
                with self.subTest(name=name, value_sign=bad > 0):
                    with self.assertRaisesRegex(ValueError, 'exact alpha/execution'):
                        ProjectPoliticalTables(c, a, e, rules=rule_catalog('constant')[:1],
                                                settings=dict(horizon=1))
            for name in ('discount', 'persistence'):
                changed = dict(c, **{name: bad})
                with self.subTest(name=name, value_sign=bad > 0):
                    with self.assertRaisesRegex(ValueError, 'exact discount/persistence'):
                        ProjectPoliticalTables(changed, rules=rule_catalog('constant')[:1],
                                                settings=dict(horizon=1))

    def test_decimal_rates_are_exact_and_explicit_custom_rates_are_respected(self):
        g, c, _, _ = configured(settings=dict(horizon=1))
        expected = ((Fraction('0.708588'), Fraction('0.970009850898'), Fraction('.94')),
                    (Fraction('0.09562403125'), Fraction('0.35595703125'), Fraction('.9')))
        self.assertEqual(g.exact_alpha, expected)
        a = np.full((2, 3), .1)
        e = np.full((2, 3), .2)
        custom = ProjectPoliticalTables(c, a, e, rules=rule_catalog('constant')[:1],
                                         settings=dict(horizon=1))
        self.assertEqual(custom.exact_alpha[0][0], Fraction.from_float(.1))
        self.assertEqual(custom.exact_execution[0][0], Fraction.from_float(.2))
        self.assertNotEqual(custom.exact_alpha, g.exact_alpha)

    def test_float_gain_bounds_enclose_exact_values_without_false_zero_points(self):
        denominator = 10**400
        values = np.array([0, 1, -1, denominator, denominator//2,
                           denominator//3, -denominator//7], dtype=object)
        rounded = scaled_floats(values, denominator)
        lower, upper = scaled_float_bounds(values, denominator, rounded)
        for numerator, lo, hi in zip(values, lower, upper):
            actual = Fraction(int(numerator), denominator)
            self.assertLessEqual(Fraction.from_float(float(lo)), actual)
            self.assertGreaterEqual(Fraction.from_float(float(hi)), actual)
            if lo != hi:
                self.assertEqual(np.nextafter(lo, np.inf), hi)
        self.assertEqual(lower[0], upper[0])
        self.assertEqual(lower[3], upper[3])
        self.assertEqual(lower[4], upper[4])
        self.assertLess(lower[1], upper[1])
        self.assertLess(lower[2], upper[2])

    def test_partial_underflow_preserves_donor_split_and_project_draw(self):
        g, _, _, _ = configured(settings=dict(horizon=2, recipient_bias=1073.))
        s = g.initial((5, 3, 2))
        # Both surviving projects have recipient 0, so its common power
        # cancels. Donor controls 3 and 2 must divide the mass as 3:2.
        expected = np.array([0., 0., 3/5, 0., 2/5, 0.])
        np.testing.assert_allclose(g.project_probability[s], expected, atol=2e-15)
        chosen = int(np.searchsorted(g.cdf[s], .7, side="right"))
        self.assertEqual(g.projects[chosen], (2, 0))
        self.assertTrue(np.isfinite(g.power_values).all())

    def test_underflow_boundaries_match_exact_integer_reference(self):
        for bias in (0, 1, 322, 323, 324, 810, 811, 812, 1070, 1071, 1072,
                     1073, 1074, 1075, 2085, 2090, 3320, 3340, 10000):
            with self.subTest(bias=bias):
                g, _, _, _ = configured(settings=dict(horizon=1, recipient_bias=bias))
                expected = []
                for controls in g.states:
                    # Exact integer arithmetic cancels the shared grid divisor
                    # before rounding. This reference uses no float powers/logs.
                    weights = [int(controls[d])*int(controls[r])**bias
                               for d, r in g.projects]
                    total = sum(weights)
                    expected.append([weight/total for weight in weights])
                expected = np.array(expected)
                np.testing.assert_allclose(g.project_probability, expected,
                                           rtol=2e-13, atol=2e-15)
                expected_cdf = np.cumsum(expected, axis=1)
                expected_cdf[:, -1] = 1.
                np.testing.assert_allclose(g.cdf, expected_cdf, rtol=2e-13, atol=2e-15)
                self.assertTrue(np.isfinite(g.project_probability).all())
                np.testing.assert_allclose(g.project_probability.sum(axis=1), 1., atol=2e-15)

    def test_exact_catalog_and_full_table_deduplication(self):
        g, _, _, _ = configured(settings=dict(horizon=1))
        self.assertEqual(len(rule_catalog('constant')), 9)
        self.assertEqual(len(rule_catalog('climate')), 81)
        self.assertEqual(len(rule_catalog('project')), 225)
        signatures = [selection_table(r, g.states, g.transitions, g.projects).tobytes()
                      for r in rule_catalog('project')]
        self.assertEqual(len(set(signatures)), 225)
        self.assertEqual(rule_catalog('project')[:81], rule_catalog('climate'))
        self.assertEqual(g.states.shape, (36, 3))
        self.assertEqual(g.projects, tuple(itertools.permutations(range(3), 2)))

    def test_predicates_ties_and_no_transfer_at_minimum(self):
        rr = [dict(feature='donor_largest', off=0, on=3),
              dict(feature='hhi_reduces', off=0, on=3)]
        g, _, _, _ = configured(rr, dict(horizon=1))
        s = g.initial((4, 4, 2))
        for donor in (0, 1):
            r = g.projects.index((donor, 2))
            self.assertEqual(g.current_constitution(0, 0, s, r), 3)
            self.assertEqual(g.current_constitution(1, 0, s, r), 3)
        r = g.projects.index((2, 0))
        self.assertEqual(g.current_constitution(0, 0, s, r), 0)
        self.assertEqual(g.current_constitution(1, 0, s, r), 0)
        s = g.initial((1, 4, 5)); r = g.projects.index((0, 2))
        self.assertEqual(g.transitions[s, r], s)
        self.assertEqual(g.current_constitution(1, 1, s, r), 0)

    def test_fee_uses_actual_constitution_when_project_changes(self):
        g, _, _, _ = configured([dict(feature='hhi_reduces', off=0, on=3)],
                                dict(horizon=1), cost=.1)
        s = g.initial((4, 4, 2))
        projects = [g.projects.index(pair) for pair in ((2, 0), (0, 2), (2, 0))]
        # Same climate and unchanged resource state (e.g. all votes pause).
        codes = [g.current_constitution(0, 0, s, r) for r in projects]
        self.assertEqual(codes, [0, 3, 0])
        previous = -1
        fees = []
        for code in codes:
            fees.append(g.fee_fraction(code, previous))
            previous = code  # Actual rule advances even if no project executes.
        self.assertEqual(fees, [0., .1, .1])
        self.assertEqual(g.fee_fraction(0, 0), 0.)
        with self.assertRaises(ValueError):
            normalize_rule(dict(feature='constant', off=0, on=3))


class ProjectCurrentVoteTests(unittest.TestCase):
    def test_exact_choice_keeps_tiny_real_preferences_and_true_ties_distinct(self):
        g, _, _, _ = configured(settings=dict(horizon=1))
        s = g.initial((5, 3, 2))
        args = (0, 0, 0, s, 0, 0)
        tiny = np.nextafter(0., 1.)
        self.assertEqual(g.choose_current_exact(*args, [0., tiny, 0., 0.], [0.]*4,
                                                 [0.]*4, budget=10., influence=0.), 1)
        self.assertEqual(g.choose_current_exact(*args, [0.]*4, [0.]*4,
                                                 [0.]*4, budget=10., influence=0.), 0)
        self.assertEqual(g.choose_current_exact(*args, [0, Fraction(1, 10**400), 0, 0],
                                                 [0]*4, [0]*4, influence=0.), 1)

    def test_influence_applied_once_and_current_plus_five_horizon(self):
        g, c, _, _ = configured([dict(feature='donor_largest', off=0, on=1)],
                                dict(horizon=6, influence=2.))
        s = g.initial((5, 3, 2)); r = g.projects.index((0, 2))
        args = (0, 2, 1, s, 1, r)
        cash = np.array([4., 7., 8., -1.])
        transfer = np.array([0., 2., 0., 0.])
        p = np.array([.2, .4, .8, 0.])
        values = [g.current_values(*args, cash, transfer, p, budget=10., influence=x)
                  for x in (0., 1., 2.)]
        np.testing.assert_allclose(values[2]-values[0], 2*(values[1]-values[0]), atol=2e-15)
        np.testing.assert_allclose(g.current_values(*args, cash, transfer, p, budget=10.), values[2])
        # Compensation reallocates current cash; it creates no national income.
        np.testing.assert_allclose(values[0].sum(axis=1), cash/10., atol=2e-15)
        total_power = sum(c['discount']**h for h in range(6))
        np.testing.assert_allclose(g.power_outcome_values(*args, p).sum(axis=1), total_power, atol=2e-14)
        # No economic continuation remains when influence is zero.
        expected = cash[:, None]*g.weights[s]/10.
        expected += transfer[:, None]*(np.eye(3)[0]-g.weights[s])/10.
        np.testing.assert_allclose(values[0], expected, atol=2e-15)

    def test_fixed_return_current_formula_matches_legacy_one_period(self):
        rr = [dict(feature='constant', off=i, on=i) for i in (0, 5)]
        g, c, a, e = configured(rr, dict(horizon=1))
        s = g.initial((5, 3, 2))
        for gid, cid in enumerate((0, 5)):
            quorum, authority = CONSTITUTIONS[cid]
            old = PoliticalGame(a, e, c['over'], c['comp'], c['switch'], c['persistence'],
                                discount=c['discount'], horizon=1, quorum=quorum, authority=authority)
            for rotation, z, mode, r in itertools.product(range(3), range(2), range(3), range(6)):
                O = np.asarray(c['over'])+c['switch']*(np.arange(3) != mode)
                comp = np.array([0., c['comp'], 0.])
                J = a[z]*e[z]*np.maximum(1-O-comp, 0.)
                T = a[z]*np.minimum(comp, np.maximum(1-O, 0.))
                cash = np.r_[fixed_return_cash(J, O), 0.]
                choice = g.choose_current(gid, rotation, z, s, mode, r, cash,
                                          np.r_[T, 0.], np.r_[a[z]*e[z], 0.])
                self.assertEqual(choice, old.policy[rotation, z, s, mode, r])


class PowerContinuationTests(unittest.TestCase):
    def test_exact_scalar_two_step_ballot_recursion(self):
        rr = [dict(feature='climate', off=0, on=5),
              dict(feature='donor_largest', off=3, on=1)]
        g, _, _, _ = configured(rr, dict(grid=5, horizon=3))
        beta, persistence = Fraction('.97'), Fraction('.85')
        a = ((Fraction('.708588'), Fraction('.970009850898'), Fraction('.94')),
             (Fraction('.09562403125'), Fraction('.35595703125'), Fraction('.9')))
        e = ((Fraction('.94'), Fraction('.94'), Fraction('.92')),
             (Fraction('.94'), Fraction('.94'), Fraction('.89')))

        @functools.lru_cache(None)
        def value(depth, gid, rotation, z, s):
            if depth == 0:
                return (Fraction(0),)*3
            result = [Fraction(0)]*3
            controls = [int(x) for x in g.states[s]]
            weights = [controls[d]*controls[r] for d, r in g.projects]
            probabilities = [Fraction(weight, sum(weights)) for weight in weights]
            for project, probability in enumerate(probabilities):
                _, chosen_value = vote(depth, gid, rotation, z, s, project)
                for player in range(3):
                    result[player] += probability*chosen_value[player]
            return tuple(result)

        def vote(depth, gid, rotation, z, s, project):
            shares = [int(x) for x in g.states[s]]
            donor, recipient = g.projects[project]
            target = shares.copy()
            if target[donor] > 1:
                target[donor] -= 1; target[recipient] += 1
            ns = g.index[tuple(target)]
            w, wn = ([Fraction(x, g.grid) for x in row] for row in (shares, target))
            rule = rr[gid]
            flag = bool(z) if rule['feature'] == 'climate' else shares[donor] == max(shares)
            cid = rule['on'] if flag else rule['off']
            quorum_numerator = (51, 67, 100)[cid//3]
            authority = Fraction(cid % 3, 4)
            nxt = (rotation+1) % 3

            def ev(state):
                same = value(depth-1, gid, nxt, z, state)
                other = value(depth-1, gid, nxt, 1-z, state)
                return tuple(persistence*x+(1-persistence)*y for x, y in zip(same, other))

            values = []
            for mode in range(3):
                probability = a[z][mode]*e[z][mode]
                rights = [x+probability*(y-x) for x, y in zip(w, wn)]
                if mode == 2:
                    coordinator = shares.index(max(shares))
                    rights = [(1-authority)*x+authority*int(player == coordinator)
                              for player, x in enumerate(rights)]
                values.append(tuple(right+beta*((1-probability)*old+probability*new)
                                    for right, old, new in zip(rights, ev(s), ev(ns))))
            values.append(tuple(right+beta*future for right, future in zip(w, ev(s))))
            order = tuple((rotation+i) % 3 for i in range(3))

            def ballot(level, votes):
                if level == 3:
                    totals = [sum(shares[j] for j in range(3) if votes[j] == m) for m in range(4)]
                    return max(range(4), key=totals.__getitem__) if max(totals)*100 >= quorum_numerator*g.grid else 3
                player = order[level]
                outcomes = []
                for action in range(4):
                    changed = list(votes); changed[player] = action
                    outcomes.append(ballot(level+1, changed))
                return max(outcomes, key=lambda outcome: values[outcome][player])

            chosen = ballot(0, [0, 0, 0])
            return chosen, values[chosen]

        for gid, rotation, z, s in itertools.product(range(2), range(3), range(2), range(g.S)):
            expected = value(2, gid, rotation, z, s)
            for player in range(3):
                actual = Fraction(int(g.power_numerators[gid, rotation, z, s, player]), g.power_denominator)
                self.assertEqual(actual, expected[player])
            for old_mode in range(3):
                np.testing.assert_array_equal(g.power_values[gid, rotation, z, s, old_mode],
                                              [float(x) for x in expected])
            for project in range(g.P):
                chosen, _ = vote(2, gid, rotation, z, s, project)
                self.assertEqual(g.power_policy[gid, rotation, z, s, 0, project], chosen)

    def test_full_catalog_exact_conservation_self_loops_and_cached_subsets(self):
        catalog = rule_catalog('project')
        g, _, _, _ = configured(catalog, dict(horizon=6))
        total = sum(Fraction('.97')**h for h in range(5))
        for value in g.power_numerators.sum(axis=-1).flat:
            self.assertEqual(Fraction(int(value), g.power_denominator), total)
        for s, project in itertools.product(range(g.S), range(g.P)):
            if g.transitions[s, project] == s:
                np.testing.assert_array_equal(g.exact_gain_numerators[:, :, :, s, project], 0)
                np.testing.assert_array_equal(g.power_gains[:, :, :, s, project], 0.)
                np.testing.assert_array_equal(g.power_gain_lower[:, :, :, s, project], 0.)
                np.testing.assert_array_equal(g.power_gain_upper[:, :, :, s, project], 0.)
        # The first unstable ballot from the audit is a genuine self-loop tie.
        s = g.initial((1, 3, 6))
        project = g.projects.index((0, 1))
        np.testing.assert_array_equal(g.power_policy[33, :, 0, s, :, project], 0)
        np.testing.assert_array_equal(g.power_advantages_exact(33, 0, 0, s, project, g.success[0]), 0)
        indices = [33, 155, 5]
        subset, _, _, _ = configured([catalog[i] for i in indices], dict(horizon=6))
        self.assertEqual(subset.power_denominator, g.power_denominator)
        np.testing.assert_array_equal(subset.power_numerators, g.power_numerators[indices])
        np.testing.assert_array_equal(subset.power_policy, g.power_policy[indices])
        np.testing.assert_array_equal(subset.power_gains, g.power_gains[indices])
        np.testing.assert_array_equal(subset.power_gain_lower, g.power_gain_lower[indices])
        np.testing.assert_array_equal(subset.power_gain_upper, g.power_gain_upper[indices])

    def test_unmanageable_exact_game_fails_before_allocating_dp(self):
        with self.assertRaisesRegex(ValueError, '512 MiB work budget'):
            configured(rule_catalog('project'), dict(horizon=10000))


if __name__ == '__main__':
    unittest.main()
