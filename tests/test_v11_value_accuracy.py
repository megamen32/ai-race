import importlib.util
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('value_accuracy',ROOT/'scripts/fit_v11_continuation.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class ConditionalAccuracyTests(unittest.TestCase):
    def test_opposite_errors_cannot_cancel_into_accuracy(self):
        errors=[];clusters=[]
        for path in range(128):
            errors += [.1,-.1];clusters += [('world',path)]*2
        receipt=module.cluster_summary(errors,clusters,1)
        self.assertEqual(receipt['simultaneous_upper_absolute_mean'],0)
        self.assertAlmostEqual(receipt['mean_absolute_relative_error'],.1)
        self.assertFalse(receipt['precision_passed'])

    def test_correlated_rows_do_not_create_independent_paths(self):
        receipt=module.cluster_summary([0]*256,[('world',0)]*256,1)
        self.assertEqual(receipt['independent_path_clusters'],1)
        self.assertFalse(receipt['precision_passed'])

    def test_small_errors_on_independent_paths_pass_development_check(self):
        receipt=module.cluster_summary([.001]*128,[('world',i) for i in range(128)],1)
        self.assertTrue(receipt['precision_passed'])


if __name__=='__main__':unittest.main()
