import unittest
from dataclasses import replace
import numpy as np
from .engine import Config, Evaluator, METRICS, TRACE_FIELDS
from .politics import Rule


class CoalitionKernel(unittest.TestCase):
    def test_end_to_end_four_and_six_actors(self):
        for groups in (3, 5):
            cfg = Config(years=8, horizon=3, groups=groups, symmetric_countries=True)
            ev = Evaluator(cfg, paths=4, workers=1, seed=913, n=2)
            raw, tr = ev.trace([Rule(), Rule(s=.3, r=0, te=0, purge=True)])
            self.assertEqual(raw.shape, (4, 2, len(METRICS)))
            controls = tr[..., [TRACE_FIELDS.index(f'control{i}') for i in range(groups+1)]]
            np.testing.assert_allclose(controls.sum(-1), 1, atol=1e-12)
            self.assertTrue((controls >= .1-1e-12).all())
            self.assertTrue(((raw[..., METRICS.index('W')] >= 0) & (raw[..., METRICS.index('W')] <= 1)).all())
            self.assertLess(raw[..., METRICS.index('fiscal_error')].max(), 1e-10)
            np.testing.assert_array_equal(raw[..., METRICS.index('gdp')], tr[:, -1, :, TRACE_FIELDS.index('gdp')])
            np.testing.assert_allclose(raw[..., METRICS.index('cumulative_gdp')], tr[..., TRACE_FIELDS.index('gdp')].sum(1))
            self.assertEqual(ev.manifest()['config']['groups'], groups)

    def test_worker_and_profile_order_reproducibility(self):
        cfg = Config(years=6, horizon=3)
        profiles = [[Rule(), Rule(s=.3, r=0, te=0)], [Rule(s=.67, se=.3, tau=1), Rule()]]
        a = Evaluator(cfg, paths=4, workers=1, seed=317, n=2).evaluate(profiles)
        b = Evaluator(cfg, paths=4, workers=2, seed=317, n=2).evaluate(profiles[::-1])
        np.testing.assert_array_equal(a, b[::-1])

    def test_compensation_switch_and_weighted_w(self):
        cfg = Config(years=6, horizon=3, compensation_enabled=False)
        ev = Evaluator(cfg, paths=4, workers=1, seed=77, n=2)
        out, tr = ev.trace([Rule(s=.3, r=0, te=0)]*2)
        self.assertFalse((tr[..., TRACE_FIELDS.index('mode')] == 1).any())
        actual = np.minimum(tr[..., TRACE_FIELDS.index('current_actual')], tr[..., TRACE_FIELDS.index('current_plan')])
        plan = tr[..., TRACE_FIELDS.index('current_plan')]
        np.testing.assert_allclose(out[..., METRICS.index('W')], actual.sum(1)/plan.sum(1))

    def test_explicit_mixed_compensation_is_recorded(self):
        cfg = Config(years=5, horizon=3)
        ev = Evaluator(cfg, paths=4, workers=1, seed=77, n=2, compensation_by_country=(True, False))
        _, tr = ev.trace([Rule(s=.3, r=0, te=0)]*2)
        self.assertFalse((tr[:, :, 1, TRACE_FIELDS.index('mode')] == 1).any())
        self.assertEqual(ev.manifest()['compensation_by_country'], (True, False))

    def test_emergency_finite_expiry_with_automatic_return(self):
        cfg = Config(years=12, horizon=3, course_rate=0, automatic_return=True,
                     sigma=0, influence=.2, office_value=0)
        ev = Evaluator(cfg, paths=8, workers=1, seed=34, n=2)
        r = Rule(s=.5, se=.3, tau=1, r=0, te=0)
        out, tr = ev.trace([r, r])
        self.assertTrue((out[..., METRICS.index('capture')] == 0).all())
        self.assertTrue((tr[..., TRACE_FIELDS.index('captured')] == 0).all())


if __name__ == '__main__':
    unittest.main()
