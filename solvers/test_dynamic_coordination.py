import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np

from solvers.dynamic_coordination import (
    paired_summary, scan_shared, select_training, shared_profiles,
    social_scores, static_mask, validate_frozen,
)
from solvers.dynamic_country import DynamicCountryEvaluator
from solvers.dynamic_exhaustive import dynamic_space
from versions.v8.politics import rules


class CoordinationTests(unittest.TestCase):
    def test_exact_class_and_static_subset(self):
        # Enumeration needs only the public finance grid, not 81 Bellman solves.
        grid = [tuple(range(3))]*4 + [(0., .25, .5, 1.), (0., .25, .5, 1.), (0., .5, 1.)]
        e = SimpleNamespace(ref=SimpleNamespace(GRID=grid), rules=rules())
        p, multiplicity, complexity, raw = dynamic_space(e)
        self.assertEqual(p.shape, (3726, 8))
        self.assertEqual(int(static_mask(p, e.rules).sum()), 414)
        self.assertEqual(raw, 3888)
        self.assertEqual(int(multiplicity.sum()), raw)
        self.assertEqual(complexity.shape, (3726, 4))
        common = shared_profiles(p[:3], 3)
        np.testing.assert_array_equal(common[:, 0], common[:, 1])
        np.testing.assert_array_equal(common[:, 1], common[:, 2])

    def test_criteria_and_training_tie_break(self):
        rr = [rules()[0], rules()[3]]
        p = np.zeros((3, 8)); p[:, 7] = [1, 0, 1]
        complexity = np.array([[2, 0, 1, 1], [1, 0, 1, 1], [2, 0, 1, 1]])
        x = np.zeros((3, 2, 15))
        x[:, :, 0] = [[3., 1.], [2., 2.], [1., 1.]]
        x[:, :, 2] = [[10., 20.], [10., 20.], [40., 1.]]
        np.testing.assert_array_equal(social_scores(x, 'sum_log_growth'), [4, 4, 2])
        np.testing.assert_array_equal(social_scores(x, 'sum_final_gdp'), [30, 30, 41])
        selected = select_training(x, p, complexity, rr)
        # Equal macro outcomes choose the simpler constant rule.
        self.assertEqual(selected['sum_log_growth']['best_index'], 1)
        self.assertEqual(selected['sum_log_growth']['training_gain'], 0.)
        self.assertEqual(selected['sum_final_gdp']['best_index'], 2)
        self.assertEqual(selected['sum_final_gdp']['static_index'], 1)
        self.assertEqual(selected['sum_final_gdp']['training_gain'], 11.)

    def test_aggregate_paired_se_preserves_covariance(self):
        baseline = np.zeros((3, 2, 15))
        candidate = baseline.copy()
        candidate[:, :, 0] = [[1., -1.], [2., -2.], [3., -3.]]
        r = paired_summary(candidate, baseline, 'sum_log_growth')
        self.assertEqual(r['aggregate']['mean_difference'], 0.)
        self.assertEqual(r['aggregate']['paired_standard_error'], 0.)
        self.assertGreater(r['per_country']['paired_standard_error'][0], 0.)
        self.assertGreater(r['per_country']['paired_standard_error'][1], 0.)

    def test_heldout_does_not_reselect_training_winner(self):
        class FakeFresh:
            n = 2
            paths = 4
            seed = 41

            def outcomes(self, profiles, pathwise=False):
                self.requested = profiles.copy()
                x = np.zeros((len(profiles), self.paths, self.n, 15))
                # The training winner marked 1 is worse on every heldout path.
                for i, profile in enumerate(profiles):
                    x[i, :, :, 0] = 3. - profile[0, 4]
                    x[i, :, :, 2] = 10. - profile[0, 4]
                return x

        fresh = FakeFresh()
        p = np.zeros((3, 8)); p[:, 4] = [0., 1., 2.]
        chosen = {'sum_log_growth': dict(best_index=1, static_index=0),
                  'sum_final_gdp': dict(best_index=1, static_index=0)}
        with tempfile.TemporaryDirectory() as d:
            result, _ = validate_frozen(fresh, p, chosen, Path(d))
            self.assertEqual(fresh.requested.shape, (2, 2, 8))
            np.testing.assert_array_equal(fresh.requested[:, 0, 4], [0., 1.])
            self.assertEqual(result['sum_log_growth']['best_index'], 1)
            self.assertEqual(result['sum_log_growth']['aggregate']['mean_difference'], -2.)
            self.assertTrue(result['sum_final_gdp']['selection_frozen'])
            record = json.loads((Path(d)/'heldout-selected-indices.json').read_text())
            self.assertEqual(record['indices'], [0, 1])
            self.assertEqual(np.load(Path(d)/'heldout-selected.npy').shape, (2, 4, 2, 15))

    def test_small_real_sweep_and_frozen_validation(self):
        rr = [rules()[0], rules()[3]]
        e = DynamicCountryEvaluator(n=2, paths=4, years=3, workers=1,
                                    rules=rr, rule_cost=.02)
        p, _, complexity, _ = dynamic_space(e)
        self.assertEqual(len(p), 92)
        self.assertEqual(int(static_mask(p, rr).sum()), 46)
        progress = []
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            result = scan_shared(e, p, out, chunk=17, on_progress=progress.append)
            self.assertEqual(result.shape, (92, 2, 15))
            self.assertEqual(progress[-1]['completed'], 92)
            self.assertTrue(np.isfinite(np.load(out/'training-outcomes.npy')).all())
            selected = select_training(result, p, complexity, rr)
            fresh = DynamicCountryEvaluator(n=2, paths=5, years=3, workers=1,
                                            rules=rr, rule_cost=.02, seed=e.seed+991237)
            heldout, _ = validate_frozen(fresh, p, selected, out)
            for criterion, choice in selected.items():
                self.assertGreaterEqual(choice['training_gain'], 0.)
                self.assertEqual(heldout[criterion]['best_index'], choice['best_index'])
                self.assertEqual(heldout[criterion]['paths'], 5)


if __name__ == '__main__':
    unittest.main()
