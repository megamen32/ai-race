"""Behavioral requirements written before the v10 implementation."""
import math
import unittest
import numpy as np
from versions.v10.politics import (Rule, catalog, entrenchment_step,
    purge_probability, holding_probability, recall_passes, decision_weights)


class PoliticalRequirements(unittest.TestCase):
    def test_pure_poles_and_exhaustive_catalog(self):
        rules = catalog()
        self.assertEqual(len(rules), len(set(rules)))
        self.assertEqual(sum(r.family == 'D' for r in rules), 15)
        self.assertEqual(sum(r.family == 'T' for r in rules), 2)
        self.assertTrue(any(r.tau == 0 and r.a > 0 for r in rules))
        self.assertTrue(any(r.a == 1 and r.qr == .67 for r in rules))

    def test_leader_needs_no_resource_majority(self):
        r = Rule(decision='leader')
        self.assertEqual(r.family, 'T')
        np.testing.assert_array_equal(decision_weights((.1,.4,.5),1,0), (.1,.4,.5))
        np.testing.assert_array_equal(decision_weights((.1,.4,.5),0,1), (1,0,0))

    def test_continuous_entrenchment_converges(self):
        c = np.array([.5,.3,.2]); k = np.zeros(3)
        for _ in range(600): k = entrenchment_step(c,k,.05)
        np.testing.assert_allclose(k,c,atol=1e-12)
        self.assertGreater(entrenchment_step(c,np.zeros(3),.05)[0],0)
        self.assertLessEqual(float(np.dot(c,k)),1)

    def test_recall_uses_absolute_control(self):
        self.assertFalse(recall_passes((.5,.3,.2),0,.51,(False,True,True)))
        self.assertTrue(recall_passes((.4,.4,.2),0,.51,(False,True,True)))
        self.assertFalse(recall_passes((.1,.4,.5),0,0,(False,True,True)))

    def test_contest_formula(self):
        self.assertAlmostEqual(purge_probability(.5,.3,.2,2), .25/(.25+.36**2))
        p = holding_probability((.5,.3,.2),(0,0,0),0,2)
        self.assertAlmostEqual(p,.5)
        self.assertGreater(holding_probability((.5,.3,.2),(1,0,0),0,2),p)

    def test_invalid_inputs(self):
        for args in [dict(q=.1),dict(a=2),dict(te=-1),dict(decision='tyrant')]:
            with self.assertRaises(ValueError): Rule(**args)
        with self.assertRaises(ValueError): entrenchment_step((.5,.3,.2),(0,0,0),2)


if __name__ == '__main__': unittest.main()
