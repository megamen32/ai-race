"""Independent invariants of the planning calculation, not research outcomes."""
import importlib.util
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

PATH = Path(__file__).resolve().parents[1] / "scripts" / "plan_v11_study.py"
spec = importlib.util.spec_from_file_location("plan_v11_study", PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class PowerPlanningTests(unittest.TestCase):
    def test_archived_case_must_match_frozen_policy_and_run_identity(self):
        manifest = {
            "paths": 2, "seed": 7,
            "cases": [{"key": "a", "width": 2, "families": {
                "D": {"id": 1462}, "T": {"id": 12}}}],
        }
        case = manifest["cases"][0]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "manifest.json").write_text(json.dumps(manifest))
            folder = base / "cases" / "a"
            folder.mkdir(parents=True)
            protocol = {"manifest_sha256": hashlib.sha256(json.dumps(
                manifest, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                allow_nan=False).encode()).hexdigest(), "case": case,
                "refinement": False, "paths": 2, "seed": 7}
            result = {"case": "a", "width": 2, "paths": 2, "seed": 7,
                      "families": {"D": {"rule_id": 1462}, "T": {"rule_id": 12}}}
            (folder / "protocol.json").write_text(json.dumps(protocol))
            (folder / "result.json").write_text(json.dumps(result))
            np.savez(folder / "final-paths.npz", focal=np.ones((2, 2, 1)),
                     families=np.array(["D", "T"]), ids=np.array([1462, 12]),
                     metrics=np.array(["gdp"]), seed=np.uint64(7),
                     path_indices=np.arange(2))
            files = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
                     for name in ("protocol.json", "result.json", "final-paths.npz")}
            (folder / "completed.json").write_text(json.dumps(
                {"status": "completed", "files_sha256": files}))

            self.assertEqual(module.read_archived_case(base, "a", {"a": case}, {})[2], 7)
            protocol["case"] = {**case, "families": {"D": {"id": -999}, "T": {"id": 12}}}
            (folder / "protocol.json").write_text(json.dumps(protocol))
            files["protocol.json"] = hashlib.sha256((folder / "protocol.json").read_bytes()).hexdigest()
            (folder / "completed.json").write_text(json.dumps(
                {"status": "completed", "files_sha256": files}))
            with self.assertRaises(ValueError):
                module.read_archived_case(base, "a", {"a": case}, {})

    def test_comparison_rows_match_manifest_identity_and_endpoints(self):
        expected = [
            dict(comparison_id='ab', left_case='a', right_case='b',
                 left_family='D', right_family='T'),
            dict(comparison_id='ac', left_case='a', right_case='c',
                 left_family='D', right_family='H'),
        ]
        module.validate_comparisons(expected, expected, 2)
        for rows in (
            [expected[0], expected[0]],
            [expected[0]],
            [expected[0], dict(expected[1], right_case='b')],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                module.validate_comparisons(rows, expected, 2)

    def test_currency_units_do_not_change_sample_requirement(self):
        a = module.normal_sample_size(5000, 1000, alpha=.02, family_size=960, power=.9)
        b = module.normal_sample_size(5, 1, alpha=.02, family_size=960, power=.9)
        self.assertEqual(a, b)

    def test_one_standard_deviation_effect_requires_eight_pairs(self):
        self.assertEqual(module.normal_sample_size(1, 1, alpha=.05, family_size=1, power=.8), 8)

    def test_multiplicity_and_power_raise_required_size(self):
        one = module.normal_sample_size(1, .1, alpha=.05, family_size=1, power=.8)
        many = module.normal_sample_size(1, .1, alpha=.02, family_size=960, power=.9)
        self.assertGreater(many, one)

    def test_invalid_or_unidentified_scale_is_not_a_zero_cost_result(self):
        for sd, effect in [(float('nan'), 1), (-1, 1), (1, 0), (1, -1)]:
            with self.assertRaises(ValueError):
                module.normal_sample_size(sd, effect, alpha=.05, family_size=1, power=.8)

    def test_zero_observed_variance_is_marked_for_new_pilot(self):
        self.assertIsNone(module.normal_sample_size(0, 1, alpha=.05, family_size=1, power=.8))


if __name__ == '__main__':
    unittest.main()
