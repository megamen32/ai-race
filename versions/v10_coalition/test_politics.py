import math
import unittest
import numpy as np
from .politics import (Rule, catalog, initial_control, lattice_count,
    pivotal_weights, sequential_endorsement, sabotage_factor,
    compensation_required, entrenchment_step, purge_probability)


class CoalitionPrimitives(unittest.TestCase):
    def test_catalog_is_canonical_and_classes_match_definition(self):
        rules = catalog()
        self.assertEqual(len(rules), 2640)
        self.assertEqual(len(set(rules)), len(rules))
        self.assertEqual(sum(r.family == 'D' for r in rules), 18)
        self.assertEqual(sum(r.family == 'T' for r in rules), 96)
        for r in rules:
            self.assertEqual(len(r.vector()), 8)
            if not r.se:
                self.assertEqual((r.tau, r.trigger), (0, 'donor_largest'))
            else:
                self.assertLess(r.se, r.s)

    def test_four_and_six_actor_initial_state_and_positive_lattice(self):
        np.testing.assert_allclose(initial_control(3), [.3, .3, .2, .2])
        np.testing.assert_allclose(initial_control(5), [.3, .2, .2, .1, .1, .1])
        self.assertEqual(lattice_count(3), 84)
        self.assertEqual(lattice_count(5), 126)

    def test_leader_needs_real_endorsements(self):
        c = initial_control(3)
        self.assertFalse(sequential_endorsement(c, 0, .5, (), [1, 1, 1, 1]).passed)
        vote = sequential_endorsement(c, 0, .5, (2,), [1, 1, 1, 1])
        self.assertTrue(vote.passed)
        self.assertEqual(vote.accepted, (2,))
        self.assertAlmostEqual(vote.support, .5)

    def test_solo_rule_and_rejected_coalition(self):
        c = initial_control(3)
        self.assertTrue(sequential_endorsement(c, 0, .3, (), [1, -1, -1, -1]).passed)
        self.assertFalse(sequential_endorsement(c, 0, .8, (1, 2, 3), [1, -1, 1, 1]).passed)
        # A nonpivotal participant declines. The last pivotal supporter accepts.
        vote = sequential_endorsement(c, 0, .5, (1, 2), [1, 1, 1, 1])
        self.assertEqual(vote.accepted, (2,))
        self.assertFalse(sequential_endorsement(c, 0, .5, (2,), [1, 1, 0, 1]).passed)

    def test_shapley_veto_and_solo_power(self):
        c = initial_control(3)
        np.testing.assert_allclose(pivotal_weights(c, 0, .3), [1, 0, 0, 0])
        w = pivotal_weights(c, 0, .5)
        self.assertAlmostEqual(w.sum(), 1)
        self.assertGreater(w[0], w[1])
        np.testing.assert_allclose(pivotal_weights([.25] * 4, 0, .5), [.75, 1/12, 1/12, 1/12])

    def test_uncompensated_outsider_or_leader_can_sabotage(self):
        c = initial_control(3)
        k = np.array([.2, .3, .4, .5])
        expected = math.exp(-2 * c[2] * (1+k[2]))
        self.assertAlmostEqual(sabotage_factor(c, k, [2], [], 2), expected)
        self.assertEqual(sabotage_factor(c, k, [2], [2], 2), 1)
        self.assertLess(sabotage_factor(c, k, [0], [], 2), 1)
        self.assertEqual(sabotage_factor(c, k, [], [], 2), 1)

    def test_compensation_threshold_and_entrenchment(self):
        x = compensation_required(.02, 0, 1, .5, .97, 12)
        self.assertAlmostEqual(compensation_required(.02, .5, 1, .5, .97, 12), 1.5*x)
        self.assertEqual(compensation_required(0, .5, 1, .5, .97, 12), 0)
        np.testing.assert_allclose(entrenchment_step(initial_control(3), np.zeros(4), .15), [.045, .045, .03, .03])
        self.assertAlmostEqual(purge_probability(.3, .3, 0, 2), .5)
        self.assertLess(purge_probability(.3, .3, .5, 2), .5)


if __name__ == '__main__':
    unittest.main()
