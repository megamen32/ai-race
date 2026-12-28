"""Integrity/permission tests; synthetic files only, no model execution.

Statistical and observable validators have their own frozen tests. The small
FakeAudit below isolates the additional receipt/hash/publication contract.
"""
import copy
import gzip
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout, redirect_stderr

SOURCE = Path(__file__).resolve().parents[1] / "scripts/assess_f1.py"
spec = importlib.util.spec_from_file_location("assessment_under_test", SOURCE)
assessor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(assessor)


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def prescribed_stub():
    cases = []
    for identity in assessor.required_case_ids():
        small = "F1-small-" in identity
        profiles = 5 if small and identity.endswith("d2") else 3
        arms = 6 if small else (2 if "oracle" in identity else 3)
        paths = 128 if ("F1-large-" in identity and identity.endswith("d1")) or "coverage" in identity else 32
        cases.append(dict(id=identity, profiles=list(range(profiles)), paths=paths,
                          arms={str(k): {} for k in range(arms)}))
    return cases


def verified_report():
    return dict(assessment_status="verified_measurements_for_exploration", validated_cases=12,
        validated_jobs=46, validated_records=8640, deterministic_replay_checks=8,
        global_convergence_certified=False, H_advantage_certified=False,
        cases=[dict(case_id="F1-small-nominal-USA-d1", evidence_sha256="a" * 64)],
        headline="Exploration only", sign_flips=[dict(objective="race", reference_contrast=.3, compared_contrast=-.1)],
        numerical_sign_flips=[dict(objective="race", reference_contrast=.3, compared_contrast=-.1)],
        model_sensitivity_sign_flips=[], sign_change_counts=dict(numerical_refinement=1, model_sensitivity=0, total=1),
        numerical_scope_limits=assessor.LIMITS, source_revision="b" * 40, source_epoch="epoch",
        build_receipt_sha256="c" * 64, binary_sha256="d" * 64, input_sha256="e" * 64,
        physical_sha256="f" * 64, engine_source_sha256="1" * 64,
        completion_marker="complete.json", completion_marker_sha256="2" * 64,
        assessor_sha256="3" * 64)


class ContractTests(unittest.TestCase):
    def test_prescribed_scope_and_budget(self):
        cases = prescribed_stub()
        protocol = dict(schema="recursive-f-independent-f1/1", years=60, seed=assessor.SEED,
            alpha=.05, bootstrap_repetitions=4000, planned_objective_comparisons=664, cases=cases)
        assessor.verify_protocol(protocol, copy.deepcopy(cases))
        for field, value in (("years", 12), ("planned_objective_comparisons", 663)):
            bad = dict(protocol, **{field: value})
            with self.assertRaises(assessor.Blocked):
                assessor.verify_protocol(bad, cases)
        bad = copy.deepcopy(protocol)
        bad["cases"][-1] = copy.deepcopy(bad["cases"][0])
        with self.assertRaises(assessor.Blocked):
            assessor.verify_protocol(bad, bad["cases"])

    def test_partial_or_changed_budget_rejected(self):
        cases = prescribed_stub()
        cases[0]["paths"] = 31
        protocol = dict(schema="recursive-f-independent-f1/1", years=60, seed=assessor.SEED,
            alpha=.05, bootstrap_repetitions=4000, planned_objective_comparisons=664, cases=cases)
        with self.assertRaises(assessor.Blocked):
            assessor.verify_protocol(protocol, cases)

    def test_strict_json(self):
        for text in ('{"a":1,"a":2}', '{"x":NaN}', '{"x":Infinity}'):
            with self.assertRaises(assessor.Blocked):
                assessor.parse_json(text)

    def test_relative_paths_do_not_escape(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "root"
            root.mkdir()
            for name in ("../elsewhere", "/etc/passwd"):
                with self.assertRaises(assessor.Blocked):
                    assessor.inside(root, name)

    def test_pending_and_failed_readiness(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            epoch = root / "epochs/e"
            epoch.mkdir(parents=True)
            state = assessor.readiness(root, epoch)
            self.assertFalse(state["ready_for_assessment"])
            self.assertNotIn("f1_passed", state)
            put(epoch / "jobs/job/receipt.json", {"status": "failed"})
            with self.assertRaises(assessor.Blocked):
                assessor.readiness(root, epoch)

    def test_completed_marker_cannot_hide_missing_jobs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            epoch = root / "epochs/e"
            put(epoch / "results/f1/complete.json", {"status": "measurement_completed"})
            with self.assertRaises(assessor.Blocked):
                assessor.readiness(root, epoch)

    def test_large_finite_error_allows_only_exploration(self):
        report = verified_report()
        report["unresolved_finite_error"] = 1e99
        gate = assessor.gate_document(report, Path("report.json"), "4" * 64)
        self.assertTrue(gate["f1_passed"])
        self.assertFalse(gate["global_convergence_certified"])
        self.assertFalse(gate["H_advantage_certified"])
        self.assertEqual(gate["gate_kind"], "exploratory_scaling_only")
        self.assertEqual(gate["sign_flips"], report["sign_flips"])
        self.assertIn("not universal", gate["boolean_semantics"]["f1_passed"])

    def test_gate_requires_full_scope_and_all_replays(self):
        for field, value in (("validated_jobs", 45), ("validated_records", 8639),
                             ("deterministic_replay_checks", 7), ("global_convergence_certified", True)):
            with self.assertRaises(assessor.Blocked):
                assessor.gate_document(dict(verified_report(), **{field: value}), Path("report.json"), "4" * 64)

    def test_sign_flips_are_descriptive_and_ties_not_flips(self):
        before = {p: dict(gdp=100., race=value, p5=80., catastrophe=0.) for p, value in (("a", .6), ("b", .2))}
        after = copy.deepcopy(before)
        after["a"]["race"] = .1
        flips = assessor.point_sign_flips("case", "pair", before, after)
        self.assertEqual(len(flips), 1)
        self.assertEqual(flips[0]["objective"], "race")
        self.assertIn("no inferred winner", flips[0]["interpretation"])
        self.assertEqual(flips[0]["sign_change_rule"], assessor.SIGN_CHANGE_RULE)
        self.assertEqual(flips[0]["tie_epsilon"], 1e-10)
        after["a"]["race"] = .2
        self.assertEqual(assessor.point_sign_flips("case", "pair", before, after), [])

    def test_atomic_publication_is_idempotent_and_preserves_conflicts(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "out/report.json"
            digest = assessor.write_new_or_equal(path, {"headline": "limited", "x": 1})
            self.assertEqual(digest, assessor.write_new_or_equal(path, {"headline": "limited", "x": 1}))
            with self.assertRaises(assessor.Blocked):
                assessor.write_new_or_equal(path, {"x": 2})
            self.assertEqual(json.loads(path.read_text())["x"], 1)


class CLITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.f1 = self.root / "f1"
        (self.f1 / "epochs/e").mkdir(parents=True)
        self.build = self.root / "build/build.json"
        put(self.build, {"fixture": True})
        self.output = self.root / "result/gate.json"
        self.args = ["--f1-root", str(self.f1), "--build-receipt", str(self.build),
                     "--build-sha256", assessor.sha(self.build), "--output", str(self.output)]

    def tearDown(self):
        self.temp.cleanup()

    def run_cli(self, extra, effect=None, result=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(assessor, "assess", side_effect=effect, return_value=result) as mocked:
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = assessor.main(self.args + extra)
        return code, stdout.getvalue(), stderr.getvalue(), mocked

    def test_plan_never_assesses_or_writes(self):
        code, stdout, _, mocked = self.run_cli(["--plan"])
        self.assertEqual(code, 0)
        mocked.assert_not_called()
        self.assertFalse(json.loads(stdout)["gate_issued"])
        self.assertFalse(self.output.exists())

    def test_dry_run_never_writes_or_emits_pass_boolean(self):
        code, stdout, _, _ = self.run_cli(["--dry-run"], result=verified_report())
        self.assertEqual(code, 0)
        value = json.loads(stdout)
        self.assertFalse(value["gate_issued"])
        self.assertNotIn("f1_passed", value)
        self.assertFalse(self.output.exists())

    def test_pending_cannot_issue_gate(self):
        code, stdout, _, _ = self.run_cli(["--write-gate"], effect=assessor.Pending("unfinished"))
        self.assertEqual(code, 3)
        self.assertFalse(json.loads(stdout)["gate_issued"])
        self.assertFalse(self.output.exists())

    def test_corruption_cannot_issue_gate(self):
        code, _, stderr, _ = self.run_cli(["--write-gate"], effect=assessor.Blocked("hash mismatch"))
        self.assertEqual(code, 2)
        self.assertFalse(json.loads(stderr)["gate_issued"])
        self.assertFalse(self.output.exists())

    def test_write_gate_and_repeat(self):
        code, stdout, _, _ = self.run_cli(["--write-gate"], result=verified_report())
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(stdout)["gate_issued"])
        first = self.output.read_bytes()
        code, _, _, _ = self.run_cli(["--write-gate"], result=verified_report())
        self.assertEqual(code, 0)
        self.assertEqual(first, self.output.read_bytes())

    def test_snapshot_output_is_rejected(self):
        self.output = self.build.parent / "new-gate.json"
        self.args[-1] = str(self.output)
        code, _, _, _ = self.run_cli(["--write-gate"], result=verified_report())
        self.assertEqual(code, 2)
        self.assertFalse(self.output.exists())

    def test_existing_different_gate_is_never_overwritten(self):
        put(self.output, {"preserve": "existing"})
        code, _, _, _ = self.run_cli(["--write-gate"], result=verified_report())
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(self.output.read_text()), {"preserve": "existing"})


class SealedJobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.epoch = self.root / "epoch"
        self.snapshot = self.root / "snapshot"
        self.profiles = [{"id": "p-0000", "rule_ids": [0]}]
        self.item = dict(id="F1-small-nominal-USA-d1", case={"id": "F1-small-nominal-USA-d1", "trace_state_digest": True},
                         profiles=self.profiles, paths=2, arms={"exact": {"changes": {}, "workers": 30}})
        self.protocol = {"fixture": "hash/receipt test, not model data"}
        self.pins = {key: {} if key in ("engine_sources", "audit_sources") else "a" * 64 for key in assessor.PIN_FIELDS}
        self.revision = "b" * 40
        countries = ("USA", "CHN", "DEU", "JPN", "IND", "RUS")
        semantic = dict(stage="f1", case=self.item["case"], profiles=self.profiles, paths=2, years=60,
            split="f1_exact", seed=assessor.SEED, workers=30, execution_epoch="epoch",
            context={"protocol_sha256": assessor.fingerprint(self.protocol), "arm": "exact"})
        self.identity = "f1-" + self.item["id"] + "-exact-" + assessor.fingerprint(semantic)[:20]
        self.directory = self.epoch / "jobs" / self.identity
        self.raw = self.directory / "raw.attempt1.ndjson"
        spec = {key: semantic[key] for key in ("case", "profiles", "paths", "years", "seed", "split", "workers")}
        spec.update(output=str(self.raw), data=str(self.snapshot / "inputs/empirical.json"), physical=str(self.snapshot / "inputs/physical_reference.json"))
        put(self.directory / "job.attempt1.json", spec)
        self.er = dict(spec)
        self.er.update(revision=self.revision, observables_schema="course-r-v1", country_order=list(countries),
            input_sha256=self.pins["input_sha256"], physical_sha256=self.pins["physical_sha256"],
            tolerances=dict(mass=1e-10, ledger=1e-8, chip=1e-7), records=2)
        self.rows = [dict(case_id=self.item["id"], profile_id="p-0000", seed=assessor.SEED, path=path,
            focal="USA", split="f1_exact", years=60, rule_ids=[0], state_digest="d" * 64,
            max_mass_error=0, max_ledger_error=0, max_chip_excess=0,
            parent_refund_deviation=0, unfunded_project_commits=0) for path in range(2)]
        self.resources = dict(peak_rss_kb=1, elapsed_seconds=1., user_seconds=1., system_seconds=0.)
        put(self.directory / "resources.attempt1.json", self.resources)
        self.receipt = dict(schema="recursive-f-study-v1", status="completed", id=self.identity, semantic=semantic,
            attempt=1, source_pins=self.pins, job_sha256=assessor.sha(self.directory / "job.attempt1.json"),
            raw_gzip="raw.attempt1.ndjson.gz", records=2, resources=self.resources)
        summary = {"summaries": [{"profile_id": "p-0000", "objective_scores": {key: 0. for key in assessor.OBJECTIVES}}]}
        self.summary = summary
        put(self.epoch / "results/f1" / self.item["id"] / "exact-summary.json", summary)
        self.context = dict(runner=SimpleNamespace(profiles_unique=lambda value: value, COUNTRIES=countries),
            protocol=self.protocol, pins=self.pins, snapshot=self.snapshot, build={"revision": self.revision},
            audit=SimpleNamespace(analyze_records=lambda *args, **kwargs: copy.deepcopy(summary)), catalog=[])
        self.seal()

    def seal(self):
        payload = b"\n".join(json.dumps(row).encode() for row in self.rows) + b"\n"
        compressed = Path(str(self.raw) + ".gz")
        compressed.write_bytes(gzip.compress(payload, mtime=0))
        digest = hashlib.sha256(payload).hexdigest()
        self.er["output_sha256"] = digest
        er_path = Path(str(self.raw) + ".receipt.json")
        put(er_path, self.er)
        self.receipt.update(engine_receipt=copy.deepcopy(self.er), engine_receipt_sha256=assessor.sha(er_path),
                            raw_sha256=digest, raw_gzip_sha256=assessor.sha(compressed))
        put(self.directory / "receipt.json", self.receipt)

    def tearDown(self):
        self.temp.cleanup()

    def verify(self):
        return assessor.verify_job(self.epoch, self.item, "exact", self.context)

    def test_complete_sealed_job(self):
        rows, _, report = self.verify()
        self.assertEqual(len(rows), 2)
        self.assertEqual(report["records"], 2)

    def test_end_recheck_rejects_artifact_changed_after_validation(self):
        _, _, report = self.verify()
        evidence = self.epoch / "results/f1" / self.item["id"] / "evidence.json"
        put(evidence, {"fixture": True})
        cases = [dict(case_id=self.item["id"], evidence_sha256=assessor.sha(evidence), jobs={"exact": report})]
        assessor.recheck_completed_artifacts(self.epoch, cases)
        compressed = Path(str(self.raw) + ".gz")
        compressed.write_bytes(compressed.read_bytes() + b"later mutation")
        with self.assertRaisesRegex(assessor.Blocked, "final completed-artifact"):
            assessor.recheck_completed_artifacts(self.epoch, cases)

    def test_raw_archive_corruption(self):
        path = Path(str(self.raw) + ".gz")
        path.write_bytes(path.read_bytes() + b"corrupt")
        with self.assertRaises(assessor.Blocked):
            self.verify()

    def test_consistent_hashes_do_not_hide_invariant_violation(self):
        self.rows[0]["unfunded_project_commits"] = 1
        self.seal()
        with self.assertRaisesRegex(assessor.Blocked, "Unfunded"):
            self.verify()

    def test_nonzero_parent_refund_is_rejected(self):
        self.rows[0]["parent_refund_deviation"] = 1e-12
        self.seal()
        with self.assertRaisesRegex(assessor.Blocked, "Parent refund"):
            self.verify()

    def test_duplicate_path_rejected_even_with_resealed_hashes(self):
        self.rows[1] = copy.deepcopy(self.rows[0])
        self.seal()
        with self.assertRaisesRegex(assessor.Blocked, "Missing/duplicate"):
            self.verify()

    def test_missing_digest_rejected(self):
        del self.rows[0]["state_digest"]
        self.seal()
        with self.assertRaisesRegex(assessor.Blocked, "state digest"):
            self.verify()

    def test_summary_tampering_rejected(self):
        put(self.epoch / "results/f1" / self.item["id"] / "exact-summary.json", {"summaries": []})
        with self.assertRaisesRegex(assessor.Blocked, "Saved summary"):
            self.verify()

    def test_source_pins_tampering_rejected(self):
        self.receipt["source_pins"] = dict(self.pins, binary_sha256="c" * 64)
        put(self.directory / "receipt.json", self.receipt)
        with self.assertRaisesRegex(assessor.Blocked, "another binary"):
            self.verify()

    def test_relaxed_tolerances_rejected(self):
        self.er["tolerances"]["ledger"] = 1.
        self.seal()
        with self.assertRaisesRegex(assessor.Blocked, "tolerance"):
            self.verify()


if __name__ == "__main__":
    unittest.main()
