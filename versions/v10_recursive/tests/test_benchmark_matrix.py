"""Driver tests use fake commands only; no model, compiler, network, or API."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

SOURCE = Path(__file__).resolve().parents[1] / "scripts" / "benchmark_matrix.py"
SPEC = importlib.util.spec_from_file_location("portable_benchmark_matrix", SOURCE)
driver = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(driver)


def record(job, profile, elapsed=.1, value=1):
    return {"years": job["years"], "case_id": job["case"]["id"], "seed": job["seed"],
            "profile_id": profile["id"], "path": 0, "gdp": [value],
            "state_digest": "a" * 64, "elapsed_ms": elapsed}


class MatrixTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="matrix-tests-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "paths with spaces $(literal)"
        self.root.mkdir()
        self.baseline, self.candidate = self.root / "baseline", self.root / "candidate"
        for path in (self.baseline, self.candidate):
            path.write_text("fake binary; never executed\n")
            path.chmod(0o700)
        inputs = self.root / "inputs"
        inputs.mkdir()
        (inputs / "empirical.json").write_text("{}\n")
        (inputs / "physical.json").write_text("{}\n")
        self.template = {"case": {"focal": "USA", "coverage": .8}, "years": 60,
                         "seed": 987654321, "split": "mock-only", "paths": 999,
                         "data": "inputs/empirical.json", "physical": "inputs/physical.json"}
        self.template_path = self.root / "template.json"
        self.template_path.write_text(json.dumps(self.template))
        self.output = self.root / "output"
        self.arguments = ["--baseline", str(self.baseline), "--candidate", str(self.candidate),
                          "--template", str(self.template_path), "--output", str(self.output)]

    def invoke(self, extra=()):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return driver.main(self.arguments + list(extra))

    def fake_run(self, command, **kwargs):
        self.assertIsInstance(command, list)
        self.assertNotIn("shell", kwargs)
        self.assertEqual(command[1], "-job")
        self.assertEqual(kwargs["env"]["GOGC"], "200")
        job = json.loads(Path(command[2]).read_text())
        candidate = Path(command[0]) == self.candidate
        data = [record(job, profile, .2 if candidate else .1) for profile in job["profiles"]]
        Path(job["output"]).write_text("".join(json.dumps(row, separators=(",", ":")) + "\n" for row in data))
        return SimpleNamespace(returncode=0)

    def test_preserved_scope_seed_and_template_immutability(self):
        before = json.dumps(self.template, sort_keys=True)
        cases = driver.make_cases(self.template)
        self.assertEqual(len(cases), 8)
        self.assertEqual(sum(len(job["profiles"]) for _, job in cases), 20)
        for _, job in cases:
            self.assertEqual((job["years"], job["paths"], job["workers"], job["seed"]), (60, 1, 1, 987654321))
            self.assertTrue(job["case"]["trace_state_digest"])
        self.assertEqual(json.dumps(self.template, sort_keys=True), before)
        changed = dict(self.template, years=3)
        with self.assertRaises(ValueError):
            driver.make_cases(changed)

    def test_only_elapsed_value_is_normalized_and_ambiguity_fails(self):
        base = record(self.template | {"case": {"id": "x"}}, {"id": "p"})
        first = json.dumps(base, separators=(",", ":")).encode()
        other = dict(base, elapsed_ms=123.456)
        self.assertEqual(driver.normalized_record(first)[1], driver.normalized_record(json.dumps(other, separators=(",", ":")).encode())[1])
        changed = first.replace(b'"gdp":[1]', b'"gdp":[1.0000000000000002]')
        self.assertNotEqual(driver.normalized_record(first)[1], driver.normalized_record(changed)[1])
        for bad in (first[:-1] + b',"elapsed_ms":7}', first[:-1] + b',"nested":{"elapsed_ms":7}}'):
            with self.assertRaises(ValueError):
                driver.normalized_record(bad)

    def test_record_coverage_and_duplicates_fail_closed(self):
        _, job = driver.make_cases(self.template)[0]
        path = self.root / "records.ndjson"
        one = json.dumps(record(job, job["profiles"][0])) + "\n"
        for data in (one, one + one):
            path.write_text(data)
            with self.assertRaises(ValueError):
                driver.load_records(path, job)

    def test_plan_only_resolves_template_paths_and_starts_nothing(self):
        with mock.patch.object(driver.subprocess, "run") as called:
            self.assertEqual(self.invoke(["--plan-only"]), 0)
            called.assert_not_called()
        plan = json.loads((self.output / "matrix-plan.json").read_text())
        self.assertEqual(plan["cases"][0]["job"]["data"], str((self.root / "inputs/empirical.json").resolve()))
        self.assertEqual(plan["source_pins"][str(self.candidate)], driver.sha(self.candidate))
        self.assertFalse((self.output / "matrix-complete.json").exists())
        # A retry cannot overwrite or silently reuse existing evidence.
        with mock.patch.object(driver.subprocess, "run") as called:
            self.assertEqual(self.invoke(), 2)
            called.assert_not_called()

    def test_mocked_end_to_end_matrix_and_literal_argv(self):
        with mock.patch.object(driver.subprocess, "run", side_effect=self.fake_run) as called:
            self.assertEqual(self.invoke(), 0)
            self.assertEqual(called.call_count, 16)
        complete = json.loads((self.output / "matrix-complete.json").read_text())
        self.assertEqual((complete["cases"], complete["records"], complete["all_equal"]), (8, 20, True))
        self.assertTrue(all(row["all_record_bytes_except_elapsed_equal"] for row in complete["results"]))

    def test_scientific_mismatch_preserves_files_and_never_completes(self):
        def altered(command, **kwargs):
            result = self.fake_run(command, **kwargs)
            if Path(command[0]) == self.candidate:
                job = json.loads(Path(command[2]).read_text())
                path = Path(job["output"])
                path.write_bytes(path.read_bytes().replace(b'"gdp":[1]', b'"gdp":[2]'))
            return result
        with mock.patch.object(driver.subprocess, "run", side_effect=altered) as called:
            self.assertEqual(self.invoke(), 2)
            self.assertEqual(called.call_count, 2)
        self.assertTrue((self.output / "matrix-failed.json").exists())
        self.assertTrue(list(self.output.glob("*.ndjson")))
        self.assertFalse((self.output / "matrix-complete.json").exists())

    def test_binary_drift_stops_before_next_arm(self):
        def changed(command, **kwargs):
            result = self.fake_run(command, **kwargs)
            self.candidate.write_text("changed during comparison")
            return result
        with mock.patch.object(driver.subprocess, "run", side_effect=changed) as called:
            self.assertEqual(self.invoke(), 2)
            self.assertEqual(called.call_count, 1)
        self.assertFalse((self.output / "matrix-complete.json").exists())
        failed = json.loads((self.output / "matrix-failed.json").read_text())
        self.assertIn("changed during comparison", failed["error"])

    def test_nonzero_command_status_preserves_log_and_fails(self):
        with mock.patch.object(driver.subprocess, "run", return_value=SimpleNamespace(returncode=9)) as called:
            self.assertEqual(self.invoke(), 2)
            self.assertEqual(called.call_count, 1)
        self.assertTrue(list(self.output.glob("*.log")))
        self.assertTrue((self.output / "matrix-failed.json").exists())
        self.assertFalse((self.output / "matrix-complete.json").exists())


if __name__ == "__main__":
    unittest.main()
