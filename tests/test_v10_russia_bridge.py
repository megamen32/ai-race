import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from scripts.v10_russia_regime_bridge import read_trace, run_bridge


class RegimeBridgeTests(unittest.TestCase):
    def make_trace(self, root, value=.5, fields=True, seed=123):
        path = root / f'trace-{value}.npz'
        trace = np.zeros((8, 12, 3, 3))
        trace[:, :, :, 0] = value
        trace[:, :, :, 1] = value * 10
        trace[:, :, :, 2] = 10
        payload = {'trace': trace, 'political_seed': np.array(seed)}
        if fields:
            payload['trace_fields'] = np.array(['W_annual', 'current_actual', 'current_plan'])
        np.savez_compressed(path, **payload)
        return path

    def test_trace_readback_verifies_annual_denominator(self):
        with tempfile.TemporaryDirectory() as temp:
            path = self.make_trace(Path(temp), .5)
            data = read_trace(path, 6, 'D')
            self.assertEqual(data['execution'].shape, (8, 12, 3))
            self.assertTrue(np.allclose(data['macro_w'], .5))
            self.assertEqual(data['political_seed'], 123)

    def test_inconsistent_trace_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = self.make_trace(root, .5)
            payload = dict(np.load(path, allow_pickle=False))
            payload['trace'][:, :, :, 0] = .7
            np.savez_compressed(path, **payload)
            with self.assertRaises(ValueError):
                read_trace(path, 6, 'D')

    def test_bridge_does_not_replace_paths_by_average(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = self.make_trace(root, .5)
            data = read_trace(path, 6, 'D')
            result = run_bridge([data], sigma=0., seed=42, gap=5., domains=4,
                                stock_threshold=.25, depreciation=.03)
            self.assertEqual(len(result['rows']), 2)
            self.assertEqual(result['rows'][0]['n'], 8)
            self.assertIn('policy-execution transplant', result['scope'])
            self.assertEqual(len(result['source_traces']), 1)

    def test_pairing_requires_same_political_seed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = read_trace(self.make_trace(root, .4, seed=123), 6, 'D')
            second = read_trace(self.make_trace(root, .5, seed=456), 6, 'T')
            result = run_bridge([first, second], sigma=0., seed=42, gap=5., domains=4,
                                stock_threshold=.25, depreciation=.03)
            self.assertTrue(all(not p['paired'] for p in result['regime_comparisons']))

    def test_selected_focal_regime_maps_to_satellite_follower(self):
        with tempfile.TemporaryDirectory() as temp:
            path = self.make_trace(Path(temp), .5)
            payload = dict(np.load(path, allow_pickle=False))
            payload['trace'][:, :, :, 0] = [.8, .2, .3]
            payload['trace'][:, :, :, 1] = [8., 2., 3.]
            np.savez_compressed(path, **payload)
            data = read_trace(path, 6, 'D')
            result = run_bridge([data], sigma=0., seed=42, gap=5., domains=4,
                                stock_threshold=.25, depreciation=.03)
            self.assertEqual(result['satellite_country_source_indices'], [1, 2, 0])
            self.assertTrue(np.allclose(result['rows'][0]['original_macro_W_mean'], [.2, .3, .8]))


if __name__ == '__main__':
    unittest.main()
