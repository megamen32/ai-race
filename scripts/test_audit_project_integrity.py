"""Regression tests for real v9 artifact tampering and frozen source trees."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from solvers import project_exhaustive as search
from solvers.test_project_exhaustive import FakeEvaluator
from scripts import audit_project as audit


class ProjectAuditIntegrityTests(unittest.TestCase):
    def artifact(self, base, finance="fixed"):
        frozen = base/"frozen-sources"
        kernel = frozen/"solvers/project_kernel.cpp"
        kernel.parent.mkdir(parents=True)
        kernel.write_text("frozen deterministic fixture kernel")
        marker = frozen/"source_marker.py"
        marker.write_text("VERSION = 'frozen'\n")
        hashes = {str(p.relative_to(frozen)): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in (kernel, marker)}
        run = base/"run"
        args = ["--out", str(run), "--classes", "constant", "--valuations", "macro", "--countries", "2",
                "--objective", "growth", "--paths", "2", "--heldout-paths", "3", "--years", "2",
                "--workers", "1", "--forecast-horizon", "2", "--finance", finance]
        with patch.object(search, "build_evaluator", side_effect=FakeEvaluator), \
             patch.object(search, "source_hashes", return_value=hashes), \
             contextlib.redirect_stdout(io.StringIO()):
            search.main(args)
        self.assertTrue(audit.audit_run(run, source_root=frozen)["all_cases_certified"])
        return run, frozen

    @staticmethod
    def rewrite(path, mutate):
        value = json.loads(path.read_text()); mutate(value)
        path.write_text(json.dumps(value))

    def test_permuted_canonical_rows_rejected_despite_complete_coverage(self):
        for finance in ("fixed", "grid"):
            with self.subTest(finance=finance), tempfile.TemporaryDirectory() as tmp:
                run, frozen = self.artifact(Path(tmp), finance)
                space = next(run.glob("*/policy_space.npz"))
                with np.load(space, allow_pickle=False) as data:
                    arrays = {key: data[key].copy() for key in data.files}
                before = {tuple(row) for row in arrays["policies"]}
                for key in ("policies", "multiplicity", "complexity"):
                    arrays[key][[1, 2]] = arrays[key][[2, 1]]
                self.assertEqual({tuple(row) for row in arrays["policies"]}, before)
                np.savez(space, **arrays)
                with self.assertRaisesRegex(audit.AuditError, "Noncanonical policy row ordering"):
                    audit.audit_run(run, source_root=frozen)

    def test_removed_kernel_hash_rejected_even_when_manifests_agree(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, frozen = self.artifact(Path(tmp))
            for path in [run/"manifest.json", *run.glob("*/manifest.json")]:
                self.rewrite(path, lambda m: m["source_sha256"].pop("solvers/project_kernel.cpp"))
            with self.assertRaisesRegex(audit.AuditError, "Required source hash missing"):
                audit.audit_run(run, source_root=frozen)

    def test_wrong_heldout_seed_in_result_and_summary_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, frozen = self.artifact(Path(tmp))
            result = next(run.glob("*/*/result.json"))
            self.rewrite(result, lambda row: row.__setitem__("heldout_seed", row["heldout_seed"]+1))
            self.rewrite(run/"summary.json", lambda rows: rows[0].__setitem__("heldout_seed", rows[0]["heldout_seed"]+1))
            with self.assertRaisesRegex(audit.AuditError, "sample configuration mismatch: heldout_seed"):
                audit.audit_run(run, source_root=frozen)

    def test_explicit_frozen_source_root_checks_every_declared_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); run, frozen = self.artifact(base)
            advanced = base/"advanced-sources"; shutil.copytree(frozen, advanced)
            # Keep the required kernel intact, but advance another declared file.
            (advanced/"source_marker.py").write_text("VERSION = 'advanced'\n")
            report_path = base/"audit.json"
            with contextlib.redirect_stdout(io.StringIO()):
                good = audit.main(["--run", str(run), "--out", str(report_path), "--source-root", str(frozen)])
            self.assertEqual(good, 0)
            report = json.loads(report_path.read_text())
            self.assertEqual(report["source_root"], str(frozen.resolve()))
            self.assertEqual(report["source_files_checked"], 2)
            with contextlib.redirect_stdout(io.StringIO()):
                bad = audit.main(["--run", str(run), "--out", str(report_path), "--source-root", str(advanced)])
            self.assertEqual(bad, 2)
            report = json.loads(report_path.read_text())
            self.assertFalse(report["integrity_passed"])
            self.assertIn("source_marker.py", report["error"])


if __name__ == "__main__": unittest.main()
