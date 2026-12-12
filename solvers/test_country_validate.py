"""The audit CLI must not certify a misspelled or empty input as complete."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from solvers.country_validate import ROOT, discover_cases


class ValidationInputTests(unittest.TestCase):
    def assert_rejected(self, run, out, message):
        result = subprocess.run(
            [sys.executable, "-m", "solvers.country_validate", "--run", str(run),
             "--out", str(out), "--paths", "1", "--workers", "1"],
            cwd=ROOT, capture_output=True, text=True, timeout=30,
        )
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(message, result.stderr)
        self.assertFalse(out.exists(), "Failed input validation created an output artifact")

    def write_case(self, run, name, profile=None):
        case = run / name
        case.mkdir(parents=True)
        result = dict(status="not_certified" if profile is None else "pure_nash_certified_finite_sample",
                      evaluation_profile=profile, objective="growth")
        source = "versions/v7/politics.py"
        manifest = dict(version="v7", countries=["US", "CN"],
                        source_sha256={source: hashlib.sha256((ROOT / source).read_bytes()).hexdigest()})
        (case / "result.json").write_text(json.dumps(result))
        (case / "manifest.json").write_text(json.dumps(manifest))
        return case

    def test_missing_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.assert_rejected(base / "missing", base / "out", "Run directory does not exist")

    def test_empty_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.assert_rejected(base, base / "out", "No case results found")

    def test_case_directory_is_not_run_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            case = self.write_case(base, "v7-2-growth", [0, 0])
            self.assert_rejected(case, base / "out", "No case results found")

    def test_no_selected_pure_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.write_case(base, "v7-2-growth")
            self.assert_rejected(base, base / "out", "No eligible selected pure profiles")

    def test_malformed_result_and_missing_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            case = self.write_case(base, "v7-2-growth", [0, 0])
            (case / "result.json").write_text("{")
            self.assert_rejected(base, base / "out", "Invalid case v7-2-growth")
            (case / "result.json").write_text(json.dumps(dict(evaluation_profile=[0, 0], objective="growth")))
            (case / "manifest.json").unlink()
            self.assert_rejected(base, base / "out", "Invalid case v7-2-growth")

    def test_invalid_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.write_case(base, "v7-2-growth", [])
            self.assert_rejected(base, base / "out", "Invalid selected pure profile")

    def test_mixed_run_reports_skipped_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.write_case(base, "selected", [0, 0])
            self.write_case(base, "no-pure-profile")
            groups, skipped = discover_cases(base)
            self.assertEqual(len(groups[("v7", 2)]), 1)
            self.assertEqual(skipped, [dict(case="no-pure-profile",
                                           reason="No selected pure profile", status="not_certified")])


if __name__ == "__main__":
    unittest.main()
