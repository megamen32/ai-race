import unittest
import numpy as np
from versions.v10.politics import Rule
from versions.v10.engine import Config, Evaluator, METRICS, TRACE_FIELDS


class EngineRequirements(unittest.TestCase):
    def test_accounting_bounds_and_counter_crn(self):
        e=Evaluator(Config(years=12,course_rate=.25),paths=8,seed=91,workers=2)
        d=Rule(te=4);t=Rule(decision='leader');h=Rule(a=1,tau=2,qr=.51,te=4)
        a=e.evaluate([[d]*3,[t]*3,[h]*3])
        b=e.evaluate([[h]*3,[d]*3])
        np.testing.assert_array_equal(a[2],b[0]);np.testing.assert_array_equal(a[0],b[1])
        self.assertTrue(np.isfinite(a).all())
        for key in ('W','R_mean','capture','catastrophe','competence_final'):
            x=a[...,METRICS.index(key)];self.assertTrue(np.all((x>=0)&(x<=1)))
        self.assertTrue(np.all(a[...,METRICS.index('gdp')]>0))

    def test_explicit_turn_schedules_and_trace(self):
        e=Evaluator(Config(years=60,forced_turns=5),paths=3,seed=17,workers=1)
        r,tr=e.trace([Rule(te=4)]*3)
        self.assertEqual(tr.shape,(3,60,3,len(TRACE_FIELDS)))
        self.assertTrue(np.all(r[...,METRICS.index('turns')]==5))
        for field in ('control0','control1','control2','k0','k1','k2','alignment'):
            x=tr[...,TRACE_FIELDS.index(field)];self.assertTrue(np.all((x>=0)&(x<=1)))
        np.testing.assert_allclose(sum(tr[...,TRACE_FIELDS.index('control'+str(i))] for i in range(3)),1)

    def test_no_purges_without_permission(self):
        e=Evaluator(Config(years=10,chi=0,xi=0),paths=4,seed=1)
        r=e.evaluate([[Rule(decision='leader')]*3])
        self.assertTrue(np.all(r[...,METRICS.index('purges')]==0))

    def test_no_success_is_not_a_tied_race(self):
        e=Evaluator(Config(years=2,ai_threshold=100),paths=4,seed=6)
        r=e.evaluate([[Rule(te=4)]*3])
        self.assertTrue(np.all(r[...,METRICS.index('race_win')]==0))

    def test_same_result_across_worker_counts(self):
        cfg=Config(years=8);rules=[[Rule(te=4)]*3]
        x=Evaluator(cfg,paths=4,seed=80,workers=1).evaluate(rules)
        y=Evaluator(cfg,paths=4,seed=80,workers=2).evaluate(rules)
        np.testing.assert_array_equal(x,y)


if __name__=='__main__':unittest.main()
