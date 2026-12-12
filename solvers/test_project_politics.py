import functools
import itertools
import unittest

import numpy as np

from solvers.fast_country import load_reference
from versions.v7.politics import PoliticalGame
from versions.v9.politics import (
    CONSTITUTIONS, ProjectPoliticalTables, fixed_return_cash,
    normalize_rule, rule_catalog, selection_table,
)


def configured(rules=None, settings=None, cost=.1):
    ref = load_reference('v7')
    c = ref.cfg('base')
    a, e = ref.rates(c)
    return ProjectPoliticalTables(c, a, e, rules or rule_catalog('constant')[:1],
                                   settings or {}, cost), c, a, e


class ProjectRuleTests(unittest.TestCase):
    def test_default_project_probabilities_are_bitwise_unchanged(self):
        g, _, _, _ = configured(settings=dict(horizon=1))
        original = np.empty((g.S, g.P))
        for r, (donor, recipient) in enumerate(g.projects):
            original[:, r] = g.weights[:, donor]*g.weights[:, recipient]**1.
        original /= original.sum(axis=1, keepdims=True)
        np.testing.assert_array_equal(g.project_probability, original)
        old_cdf = np.cumsum(original, axis=1); old_cdf[:, -1] = 1.
        np.testing.assert_array_equal(g.cdf, old_cdf)

    def test_extreme_recipient_bias_has_finite_normalized_project_cdf(self):
        for bias in (10000., np.finfo(float).max):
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
    def test_scalar_two_step_ballot_recursion(self):
        rr = [dict(feature='climate', off=0, on=5),
              dict(feature='donor_largest', off=3, on=1)]
        g, c, a, e = configured(rr, dict(grid=5, horizon=3))
        beta, persistence = c['discount'], c['persistence']

        @functools.lru_cache(None)
        def value(depth, gid, rotation, z, s):
            if depth == 0:
                return np.zeros(3)
            result = np.zeros(3)
            w = g.states[s]/g.grid
            probabilities = np.array([w[d]*w[r] for d, r in g.projects])
            probabilities /= probabilities.sum()
            for project, probability in enumerate(probabilities):
                _, chosen_value = vote(depth, gid, rotation, z, s, project)
                result += probability*chosen_value
            return result

        def vote(depth, gid, rotation, z, s, project):
            shares = g.states[s]
            donor, recipient = g.projects[project]
            target = shares.copy()
            if target[donor] > 1:
                target[donor] -= 1; target[recipient] += 1
            ns = g.index[tuple(target)]
            w, wn = shares/g.grid, target/g.grid
            rule = rr[gid]
            flag = bool(z) if rule['feature'] == 'climate' else shares[donor] == shares.max()
            cid = rule['on'] if flag else rule['off']
            q, authority = CONSTITUTIONS[cid]
            nxt = (rotation+1) % 3

            def ev(state):
                return (persistence*value(depth-1, gid, nxt, z, state)
                        +(1-persistence)*value(depth-1, gid, nxt, 1-z, state))

            values = []
            for mode in range(3):
                probability = a[z, mode]*e[z, mode]
                rights = w+probability*(wn-w)
                if mode == 2:
                    rights = (1-authority)*rights+authority*np.eye(3)[w.argmax()]
                values.append(rights+beta*((1-probability)*ev(s)+probability*ev(ns)))
            values.append(w+beta*ev(s))
            order = tuple((rotation+i) % 3 for i in range(3))

            def ballot(level, votes):
                if level == 3:
                    totals = np.array([sum(shares[j] for j in range(3) if votes[j] == m)
                                       for m in range(4)])
                    return int(totals.argmax()) if totals.max() >= q*g.grid-1e-10 else 3
                player = order[level]
                outcomes = []
                for action in range(4):
                    changed = list(votes); changed[player] = action
                    outcomes.append(ballot(level+1, changed))
                return outcomes[int(np.argmax([values[o][player] for o in outcomes]))]

            chosen = ballot(0, [0, 0, 0])
            return chosen, values[chosen]

        for gid, rotation, z, s in itertools.product(range(2), range(3), range(2), range(g.S)):
            expected = value(2, gid, rotation, z, s)
            for old_mode in range(3):
                np.testing.assert_allclose(g.power_values[gid, rotation, z, s, old_mode],
                                           expected, rtol=0, atol=3e-13)
            for project in range(g.P):
                chosen, _ = vote(2, gid, rotation, z, s, project)
                self.assertEqual(g.power_policy[gid, rotation, z, s, 0, project], chosen)


if __name__ == '__main__':
    unittest.main()
