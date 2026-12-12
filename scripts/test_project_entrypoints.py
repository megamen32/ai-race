"""Reject destructive output choices and invalid run settings before calculation."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import project_benchmark, validate_project_mixtures
from solvers import project_exhaustive


class ProjectEntrypointTests(unittest.TestCase):
    def test_benchmark_rejects_csv_alias_and_existing_companion(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            companion = folder / "result.csv"
            companion.write_text("existing evidence\n")
            with patch.object(project_benchmark, "calculate") as calculate:
                for out in (companion, folder / "result.json"):
                    with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                        project_benchmark.main(["--out", str(out)])
                calculate.assert_not_called()
            self.assertEqual(companion.read_text(), "existing evidence\n")
            self.assertFalse((folder / "result.json").exists())

    def test_unknown_environment_does_not_create_run_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "run"
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                project_exhaustive.main(["--out", str(out), "--environment", "unknown-environment"])
            self.assertFalse(out.exists())

    def test_mixture_calculation_cannot_verify_one_tree_and_execute_another(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp); out = folder / "validation"
            with patch.object(validate_project_mixtures, "discover") as discover:
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    validate_project_mixtures.main(["--run", str(folder / "training"),
                                                   "--repo", str(folder / "frozen-source"),
                                                   "--out", str(out)])
                discover.assert_not_called()
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
