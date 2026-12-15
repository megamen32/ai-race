import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from sklearn.ensemble import ExtraTreesRegressor

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from v11_feature_rows import FeatureRowStore, native_bounded_leaf_size


class FeatureRowsTests(unittest.TestCase):
    def test_streaming_is_detached_and_has_the_existing_tree_input_precision(self):
        rows = np.array([[.1, -0., 1e-20], [1 + 2**-30, .7, -3.2]], dtype=np.float64)
        expected = rows.astype(np.float32)
        with TemporaryDirectory() as parent:
            with FeatureRowStore(parent) as store:
                block = store.new('sample')
                for row in rows:
                    block.append(row)
                rows[:] = 99
                actual = np.asarray(block)
                self.assertEqual(actual.dtype, np.dtype(np.float32))
                np.testing.assert_array_equal(actual.view(np.uint32), expected.view(np.uint32))
                with self.assertRaises(ValueError):
                    block.append([1., 2.])
                with self.assertRaises(ValueError):
                    block.append([1., np.nan, 2.])
            self.assertEqual(list(Path(parent).iterdir()), [])

    def test_tree_structure_and_predictions_match_direct_float64_training(self):
        rng = np.random.RandomState(71283)
        x = rng.normal(size=(257, 9))
        x[:, 0] += 2**-30
        y = x[:, 1]**2 + x[:, 2] * x[:, 3]
        params = dict(n_estimators=9, max_depth=7, min_samples_leaf=3,
                      max_features=.5, random_state=319, n_jobs=1)
        direct = ExtraTreesRegressor(**params).fit(x, y)
        with TemporaryDirectory() as parent, FeatureRowStore(parent) as store:
            block = store.new('trees')
            for row in x:
                block.append(row)
            streamed = ExtraTreesRegressor(**params).fit(np.asarray(block), y)
            for left, right in zip(direct.estimators_, streamed.estimators_):
                for attr in ('children_left', 'children_right', 'feature', 'threshold', 'value'):
                    np.testing.assert_array_equal(getattr(left.tree_, attr), getattr(right.tree_, attr))
            np.testing.assert_array_equal(direct.predict(x), streamed.predict(x))

    def test_larger_fits_remain_within_the_native_node_limit(self):
        self.assertEqual(native_bounded_leaf_size(12960), 8)
        for rows in (1, 20000, 125000, 125001, 829440, 2_000_000):
            leaf = native_bounded_leaf_size(rows)
            maximum_nodes = 64 * (2 * max(1, rows // leaf) - 1)
            self.assertLessEqual(maximum_nodes, 2_000_000)
        with self.assertRaises(ValueError):
            native_bounded_leaf_size(0)


if __name__ == '__main__':
    unittest.main()
