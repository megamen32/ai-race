"""A portability check must reject changed decisions even with identical GDP."""
from pathlib import Path
import tempfile
import unittest

import numpy as np

from scripts.check_project_stability import EVENT_METRICS, compare, fingerprint, write_json


class StabilityComparisonTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.left, self.right = self.root / 'left', self.root / 'right'
        self.metrics = [*EVENT_METRICS, 'gdp']
        self.values = np.ones((1, 2, 3, len(self.metrics)))
        self.decisions = np.zeros((1, 2, 5, 3, 4), dtype=np.int32)
        self.save(self.left)
        self.save(self.right)

    def save(self, root, *, values=None, decisions=None, inputs=None):
        root.mkdir(exist_ok=True)
        values = self.values if values is None else values
        decisions = self.decisions if decisions is None else decisions
        inputs = {'rates': np.array([.5, .9])} if inputs is None else inputs
        np.save(root / 'case-outcomes.npy', values, allow_pickle=False)
        np.save(root / 'case-decisions.npy', decisions, allow_pickle=False)
        np.savez(root / 'case-inputs.npz', **inputs)
        write_json(root / 'report.json', dict(schema=1, status='finished', paths=2,
            years=5, seed=3, source_sha256={'model.py': 'fixed'}, runtime={'python': 'test'},
            cases=[dict(name='case', metrics=self.metrics,
                        inputs={k: fingerprint(v) for k, v in inputs.items()},
                        outcomes=fingerprint(values), decisions=fingerprint(decisions))]))

    def compare(self):
        return compare(self.left, self.right, self.root / 'comparison.json')

    def test_roundoff_in_gdp_is_separate_from_a_discrete_decision(self):
        values = self.values.copy()
        values[..., -1] = np.nextafter(values[..., -1], 2.)
        self.save(self.right, values=values)
        result = self.compare()
        self.assertTrue(result['passed'])
        self.assertFalse(result['cases'][0]['outcomes_identical'])
        decisions = self.decisions.copy()
        decisions[0, 0, 0, 0, 0] = 1
        self.save(self.right, values=values, decisions=decisions)
        self.assertFalse(self.compare()['passed'])

    def test_different_inputs_fail_even_when_outcomes_happen_to_match(self):
        self.save(self.right, inputs={'rates': np.array([.5, np.nextafter(.9, 1.)])})
        result = self.compare()
        self.assertFalse(result['passed'])
        self.assertEqual(result['cases'][0]['changed_inputs'], ['rates'])

    def test_stale_manifest_does_not_certify_mutated_decisions(self):
        decisions = self.decisions.copy()
        decisions[0, 0, 0, 0, 0] = 2
        np.save(self.right / 'case-decisions.npy', decisions, allow_pickle=False)
        with self.assertRaisesRegex(ValueError, 'Decision checksum mismatch'):
            self.compare()


if __name__ == '__main__':
    unittest.main()
