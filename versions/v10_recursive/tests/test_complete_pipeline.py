"""Coordinator contracts using temporary files and a fully mocked process host.

No engine, service, Git command, browser, API, or network request is executed.
"""

import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import complete_pipeline as cp


def write(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def js(path, value):
    write(path, json.dumps(value, sort_keys=True) + "\n")


class FakeProcess:
    def __init__(self, pid, code):
        self.pid, self.code = pid, code

    def wait(self, timeout=None):
        return self.code


class FakeHost(cp.Host):
    def __init__(self, fixture):
        self.f = fixture
        self.head = fixture.head
        self.remote = self.head
        self.queries, self.spawns, self.query_timeouts = [], [], []
        self.index, self.changes, self.committed_paths = [], [], []
        self.commit_count = self.push_count = self.create_count = self.edit_count = 0
        self.service_states = ["inactive"]
        self.sleeps = 0
        self.rows = []
        self.failures = {}
        self.alive_calls = 0
        self.live_for = 0
        self.cpu = {0}
        self.push_loses_reply = False
        self.advance_during_pr = False

    def query(self, argv, cwd, timeout=60):
        self.queries.append(list(argv))
        self.query_timeouts.append((list(argv), timeout))
        out, code = "", 0
        args = argv[1:]
        if argv[0] == "systemctl":
            state = self.service_states[0]
            if len(self.service_states) > 1:
                self.service_states.pop(0)
            out = "LoadState=loaded\nActiveState=" + state + "\nSubState=dead\nResult=" + ("exit-code" if state == "failed" else "success") + "\nExecMainStatus=0\n"
        elif argv[0] == "git":
            if args[:2] == ["branch", "--show-current"]:
                out = "feat/v10-recursive-f"
            elif args[:2] == ["rev-parse", "HEAD"]:
                out = self.head
            elif args[0] == "diff":
                if "--cached" in args:
                    names = self.index
                elif "HEAD" in args:
                    names = sorted(set(self.changes + self.index))
                else:
                    names = [] if self.index else self.changes
                out = "\0".join(names) + ("\0" if names else "")
            elif args[0] == "add":
                self.index = list(self.changes)
            elif args[0] == "write-tree":
                out = "b" * 40
            elif args[0] == "commit":
                self.message = Path(args[args.index("--file") + 1]).read_text()
                self.parent = self.head
                self.head = "c" * 40
                self.committed_paths = list(self.index)
                self.changes, self.index = [], []
                self.commit_count += 1
            elif args[0] == "rev-list":
                out = self.head + " " + self.parent
            elif args[:3] == ["show", "-s", "--format=%T"]:
                out = "b" * 40
            elif args[:3] == ["show", "-s", "--format=%B"]:
                out = self.message
            elif args[0] == "diff-tree":
                out = "\0".join(self.committed_paths)
            elif args[:2] == ["remote", "get-url"]:
                out = "https://github.com/megamen32/ai-race.git"
            elif args[0] == "ls-remote":
                out = "" if self.remote is None else self.remote + "\trefs/heads/feat/v10-recursive-f\n"
            elif args[0] == "merge-base":
                code = 0 if self.remote == self.f.head else 1
            elif args[0] == "push":
                self.remote = self.head
                self.push_count += 1
                if self.push_loses_reply:
                    code = 1
                    self.push_loses_reply = False
            else:
                raise AssertionError("Unexpected git command: " + repr(argv))
        elif argv[0] == "gh":
            if args[:2] == ["pr", "list"]:
                out = json.dumps(self.rows)
            elif args[:2] == ["pr", "create"]:
                self.create_count += 1
                out = "https://github.com/megamen32/ai-race/pull/42\n"
                self.rows = [dict(number=42, url=out.strip(), state="OPEN", headRefName="feat/v10-recursive-f", baseRefName="main")]
            elif args[:2] == ["pr", "edit"]:
                self.edit_count += 1
            elif args[0] == "api":
                if self.advance_during_pr:
                    self.remote = "e" * 40
                row = self.rows[0]
                out = json.dumps(dict(html_url=row["url"], state=row["state"].lower(), head=dict(sha=self.remote, ref=row["headRefName"]), base=dict(ref=row["baseRefName"])))
            else:
                raise AssertionError("Unexpected gh command")
        else:
            raise AssertionError("Unexpected external command: " + repr(argv))
        return SimpleNamespace(returncode=code, stdout=out, stderr="mock failure" if code else "")

    def spawn(self, argv, cwd, env, stdout, stderr):
        self.spawns.append((list(argv), dict(env)))
        name = Path(argv[1]).name
        code = self.failures.get(name, 0)
        if code == 0:
            if name == "assess_f1.py":
                self.f.gate()
            elif name == "run_study.py":
                self.f.study_complete()
            elif name == "render_report.py":
                self.f.publication()
                self.changes = [cp.SITE + "/data/publication.json", cp.RESULTS, cp.COMPLETION]
                if self.f.config.get("write_coverage"):
                    self.changes.append(cp.COVERAGE)
            elif name == "build_article_site.mjs":
                write(self.f.root / self.f.config["article_output"] / "index.html", "ten chapters\n")
            elif name in ("check_article_site.mjs", "check_recursive_site.mjs"):
                self.f.qa(recursive=name == "check_recursive_site.mjs")
            elif name != "test_coalition_article.mjs":
                raise AssertionError("Unexpected spawned command: " + repr(argv))
        stdout.write((name + " mock command\n").encode())
        if code:
            stderr.write(b"Preserved failure evidence\n")
        return FakeProcess(1000 + len(self.spawns), code)

    def ticks(self, pid):
        return "1234"

    def alive(self, pid, ticks):
        self.alive_calls += 1
        return self.alive_calls <= self.live_for

    def sleep(self, seconds):
        self.sleeps += 1

    def affinity(self):
        return self.cpu


class Fixture:
    def __init__(self, root):
        self.root = root
        self.head, self.engine_head = "a" * 40, "1" * 40
        self.build_root = root / "out/frozen"
        for name in cp.REQUIRED_SOURCES + (cp.PROTOCOL,):
            write(root / name, "pinned publication source " + name + "\n")
        for name in ("engine/core.go", "recursive-f", "inputs/empirical.json", "inputs/physical_reference.json", "inputs/rules.json", "scripts/run_study.py", "audit/audit_results.py"):
            write(self.build_root / name, "frozen " + name + "\n")
        engine = {"engine/core.go": cp.sha(self.build_root / "engine/core.go")}
        self.build = dict(revision=self.engine_head, engine_sources=engine,
                          engine_source_sha256=hashlib.sha256(json.dumps(engine, sort_keys=True).encode()).hexdigest(),
                          binary_sha256=cp.sha(self.build_root / "recursive-f"),
                          input_sha256=cp.sha(self.build_root / "inputs/empirical.json"),
                          physical_sha256=cp.sha(self.build_root / "inputs/physical_reference.json"),
                          rules_sha256=cp.sha(self.build_root / "inputs/rules.json"))
        js(self.build_root / "build.json", self.build)
        self.pins = dict(self.build, actual_checkout_revision=self.engine_head,
                         orchestrator_sha256=cp.sha(self.build_root / "scripts/run_study.py"),
                         audit_sources={"audit/audit_results.py": cp.sha(self.build_root / "audit/audit_results.py")})
        self.f1 = root / "out/f1/epochs/f1epoch"
        self.study = root / "out/study/epochs/main"
        js(self.f1 / "source_pins.json", self.pins)
        # A packaging-only source commit may be newer than the frozen binary.
        js(self.study / "source_pins.json", dict(self.pins, actual_checkout_revision=self.head))
        write(root / "out/venv/bin/python", "fixture interpreter entry point\n")
        js(root / "out/study/budget.json", {"preset": "frozen"})
        launch = dict(command=[str(root / "out/venv/bin/python"), str(self.build_root / "scripts/run_study.py"),
                               "--stage", "all", "--binary", str(self.build_root / "recursive-f"),
                               "--output", str(root / "out/study"), "--gates", str(root / "out/study/gates.json"),
                               "--budget-file", str(root / "out/study/budget.json"), "--workers", "30", "--execute"],
                      source_revision=self.engine_head, GOGC="200", affinity="0", unit="existing-main.service",
                      budget_sha256=cp.sha(root / "out/study/budget.json"))
        js(root / "out/study/launch.json", launch)
        self.config = dict(schema=cp.SCHEMA, repo=str(root), expected_head=self.head,
                           source_sha256={name: cp.sha(root / name) for name in cp.REQUIRED_SOURCES + (cp.PROTOCOL,)},
                           build_receipt="out/frozen/build.json", build_sha256=cp.sha(self.build_root / "build.json"),
                           f1_root="out/f1", f1_epoch="f1epoch", f1_service="already-running-f1.service",
                           study_root="out/study", study_epoch="main", launch_file="out/study/launch.json",
                           launch_sha256=cp.sha(root / "out/study/launch.json"), python="out/venv/bin/python",
                           gate_file="out/study/gates.json", assessment_file="out/study/f1-assessment.json",
                           state_dir="out/coordinator", article_output="out/article-build",
                           article_qa_output="out/article-qa", recursive_qa_output="out/recursive-qa")
        self.config_path = root / "pipeline.json"
        self.save_config()
        self.host = FakeHost(self)
        self.f1_complete()

    def save_config(self):
        js(self.config_path, self.config)

    def pipeline(self):
        return cp.Pipeline(cp.Config(self.config_path), self.host)

    def f1_complete(self):
        cases = [dict(id="case" + str(i)) for i in range(12)]
        js(self.root / "out/f1/f1_protocol.json", dict(cases=cases))
        rows = []
        for item in cases:
            path = self.f1 / "results/f1" / item["id"] / "evidence.json"
            js(path, dict(completed=True, case_id=item["id"]))
            rows.append(dict(case_id=item["id"], evidence_sha256=cp.sha(path)))
        js(self.f1 / "results/f1/complete.json", dict(status="measurement_completed", source_epoch="f1epoch", source_revision=self.engine_head, cases=rows))

    def gate(self):
        report = self.root / "out/study/f1-assessment.json"
        marker_sha = cp.sha(self.f1 / "results/f1/complete.json")
        assessor_sha = cp.sha(self.root / cp.ASSESSOR)
        js(report, dict(schema="recursive-f-independent-completion-assessment/1", assessment_status="verified_measurements_for_exploration",
                        validated_cases=12, validated_jobs=46, validated_records=8640, deterministic_replay_checks=8,
                        source_epoch="f1epoch", assessor_sha256=assessor_sha, completion_marker_sha256=marker_sha))
        gate = dict(smoke_passed=True, f1_passed=True, gate_kind="exploratory_scaling_only",
                    global_convergence_certified=False, H_advantage_certified=False,
                    source_revision=self.engine_head, build_receipt_sha256=self.config["build_sha256"],
                    assessment_sha256=cp.sha(report), smoke_evidence={"actual": True}, f1_evidence={"completion_marker_sha256": marker_sha},
                    source_epoch="f1epoch", assessor_sha256=assessor_sha,
                    **{key: self.build[key] for key in cp.PINS[:4]})
        js(self.root / "out/study/gates.json", gate)

    def study_complete(self):
        cases = [dict(id="c" + str(i), phases=["f2", "f3"] if i < 58 else ["f4"]) for i in range(86)]
        js(self.root / "out/study/protocol.json", dict(cases=cases))
        for stage in cp.COUNTS:
            ids = [row["id"] for row in cases if stage in row["phases"]]
            js(self.study / "stages" / (stage + ".json"), dict(status="completed", covered=ids, requested=ids, full_coverage=True, source_epoch="main", subset_scope=False))
            for identity in ids:
                directory = self.study / "results" / stage / identity
                done = dict(status="completed", stage=stage, case_id=identity, source_epoch="main", final_job=stage + "-" + identity)
                for filename, key in (("selection.json", "selection_sha256"), ("audit.json", "audit_sha256"), ("approximation.json", "approximation_sha256"), ("approximation_allowances.json", "approximation_allowances_sha256")):
                    js(directory / filename, {"identity": stage + "-" + identity, "artifact": filename})
                    done[key] = cp.sha(directory / filename)
                js(directory / "complete.json", done)
                js(self.study / "jobs" / done["final_job"] / "receipt.json", dict(id=done["final_job"], status="completed", source_pins={key: self.build[key] for key in cp.PINS}))

    def publication(self):
        root = self.root / cp.SITE
        data = dict(schema="recursive-f-publication/1", synthetic_fixture=False,
                    coverage=dict(completed=144, planned=144, unique_cases_planned=86, unique_cases_all_stages_completed=86,
                                  stages={stage: dict(completed=count, planned=count, full=True) for stage, count in cp.COUNTS.items()}),
                    provenance={key: self.build[key] for key in cp.PINS},
                    evidence_files=[dict(path="evidence/raw.ndjson.gz", raw_included=True)])
        js(root / "data/publication.json", data)
        write(root / "data/values.csv", "metric,value\nfixture,1\n")
        write(root / "index.html", "<h1>fixture for mocked coordinator only</h1>\n")
        write(root / "model.md", "model fixture\n")
        write(root / "evidence/raw.ndjson.gz", "mocked raw artifact; no model executed\n")
        write(root / "report.md", "# Result fixture\n\n[CSV](data/values.csv) · [Model](model.md)\n")
        for source, target in (("out/study/gates.json", "execution-gate.json"), ("out/study/f1-assessment.json", "f1-assessment.json")):
            write(root / "evidence" / target, (self.root / source).read_text())
        manifest = dict(schema="recursive-f-publication-manifest/1", synthetic_fixture=False, source_epoch="main", cases_completed=144, cases_planned=144,
                        files={str(p.relative_to(root)): dict(bytes=p.stat().st_size, sha256=cp.sha(p)) for p in root.rglob("*") if p.is_file()})
        js(root / "manifest.json", manifest)

    def qa(self, recursive=False):
        result = dict(status="passed", checks=["fixture check"], page_errors=[], network_errors=[])
        if recursive:
            result.update(schema="recursive-f-site-qa/1", synthetic_fixture=False, publication_sha256=cp.sha(self.root / cp.SITE / "data/publication.json"), widths=[1440, 390])
        js(self.root / ("out/recursive-qa" if recursive else "out/article-qa") / "qa.json", result)


class CoordinatorContracts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.f = Fixture(Path(self.temp.name))

    def test_complete_order_and_idempotent_resume_without_new_jobs_or_pr(self):
        pipeline = self.f.pipeline()
        state = pipeline.run()
        self.assertEqual(state["status"], "completed")
        self.assertEqual([Path(argv[1]).name for argv, _ in self.f.host.spawns], ["assess_f1.py", "run_study.py", "render_report.py", "test_coalition_article.mjs", "build_article_site.mjs", "check_article_site.mjs", "check_recursive_site.mjs"])
        self.assertEqual((self.f.host.commit_count, self.f.host.push_count, self.f.host.create_count), (1, 1, 1))
        self.assertEqual(self.f.host.spawns[1][1]["GOGC"], "200")
        self.assertEqual(self.f.host.spawns[4][1]["GITHUB_SHA"], self.f.head)
        self.assertIn("../v10-site/recursive/data/values.csv", (self.f.root / cp.RESULTS).read_text())
        self.assertIn("Глобальная сходимость", (self.f.root / "out/coordinator/pr-body.md").read_text())
        self.assertIn("Stage-F-Pipeline-Config:", self.f.host.message)
        self.f.pipeline().run()
        self.assertEqual(len(self.f.host.spawns), 7)
        self.assertEqual((self.f.host.commit_count, self.f.host.push_count, self.f.host.create_count), (1, 1, 1))
        self.assertFalse(any("--force" in argv or "merge" in argv or "restart" in argv or "stop" in argv for argv in self.f.host.queries))
        self.assertEqual([timeout for argv, timeout in self.f.host.query_timeouts if argv[:2] == ["git", "push"]], [None])
        self.assertEqual([(argv[2], timeout) for argv, timeout in self.f.host.query_timeouts if argv[:2] == ["gh", "api"]], [("repos/megamen32/ai-race/pulls/42", 60)])

    def test_completed_checkpoint_does_not_recreate_a_human_deleted_branch(self):
        self.f.pipeline().run()
        self.f.host.remote = None
        self.f.host.rows[0]["state"] = "MERGED"
        self.f.pipeline().run()
        self.assertIsNone(self.f.host.remote)
        self.assertEqual(self.f.host.push_count, 1)

    def test_lost_push_reply_resumes_without_repeating_model_or_duplicate_push(self):
        self.f.host.push_loses_reply = True
        with self.assertRaisesRegex(cp.Blocked, "Command failed"):
            self.f.pipeline().run()
        self.assertEqual(self.f.host.remote, "c" * 40)
        self.f.pipeline().run()
        self.assertEqual(len(self.f.host.spawns), 7)
        self.assertEqual((self.f.host.commit_count, self.f.host.push_count, self.f.host.create_count), (1, 1, 1))

    def test_remote_branch_advance_during_pr_call_prevents_completion(self):
        self.f.host.advance_during_pr = True
        with self.assertRaisesRegex(cp.Blocked, "Resulting PR does not point"):
            self.f.pipeline().run()
        saved = cp.read_json(self.f.root / "out/coordinator/status.json")
        self.assertEqual(saved["status"], "blocked")
        self.assertNotIn("pr_url", saved)

    def test_existing_f1_active_never_starts_a_model(self):
        self.f.host.service_states = ["active", "active", "inactive"]
        pipeline = self.f.pipeline()
        pipeline.wait_f1()
        self.assertEqual(self.f.host.sleeps, 2)
        self.assertEqual(self.f.host.spawns, [])
        self.assertEqual(pipeline.state["steps"]["wait_f1"]["status"], "completed")

    def test_f1_protocol_lives_at_root_not_inside_epoch(self):
        self.assertTrue((self.f.root / "out/f1/f1_protocol.json").is_file())
        self.assertFalse((self.f.f1 / "f1_protocol.json").exists())
        pipeline = self.f.pipeline()
        pipeline.guard()
        self.assertTrue(pipeline.f1_ready())

    def test_incomplete_stopped_f1_and_service_failure_fail_closed(self):
        (self.f.f1 / "results/f1/complete.json").unlink()
        with self.assertRaisesRegex(cp.Blocked, "stopped without"):
            self.f.pipeline().run()
        self.assertFalse(self.f.host.spawns)
        self.f.host.service_states = ["failed"]
        with self.assertRaisesRegex(cp.Blocked, "service failed"):
            self.f.pipeline().wait_f1()

    def test_failed_native_job_blocks_even_with_completion_marker(self):
        js(self.f.f1 / "jobs/broken/receipt.json", dict(status="failed"))
        with self.assertRaisesRegex(cp.Blocked, "Failed or unknown native job"):
            self.f.pipeline().run()
        self.assertFalse(self.f.host.spawns)

    def test_source_or_head_drift_blocks_before_any_process(self):
        write(self.f.root / cp.RENDERER, "unreviewed change")
        with self.assertRaisesRegex(cp.Blocked, "Publication source changed"):
            self.f.pipeline().run()
        self.assertFalse(self.f.host.spawns)
        self.assertFalse((self.f.root / cp.SITE).exists())
        self.f.host.head = "e" * 40
        with self.assertRaisesRegex(cp.Blocked, "HEAD drifted"):
            self.f.pipeline().guard()

    def test_frozen_launch_or_binary_cannot_change(self):
        write(self.f.build_root / "recursive-f", "different engine")
        with self.assertRaisesRegex(cp.Blocked, "Frozen build artifact changed"):
            self.f.pipeline().guard()
        self.assertFalse(self.f.host.spawns)

    def test_real_model_failure_is_retained_and_never_automatically_retried(self):
        self.f.host.failures["run_study.py"] = 23
        with self.assertRaisesRegex(cp.Blocked, "study exited 23"):
            self.f.pipeline().run()
        log = self.f.root / "out/coordinator/study.stderr.log"
        self.assertIn("Preserved failure evidence", log.read_text())
        before = len(self.f.host.spawns)
        with self.assertRaisesRegex(cp.Blocked, "Earlier study failed"):
            self.f.pipeline().run()
        self.assertEqual(len(self.f.host.spawns), before)
        self.assertEqual(log.read_text(), "Preserved failure evidence\n")

    def test_active_saved_main_is_waited_for_without_duplicate_launch(self):
        self.f.gate()
        self.f.study_complete()
        pipeline = self.f.pipeline()
        pipeline.guard()
        launch = cp.read_json(self.f.root / "out/study/launch.json")
        pipeline.state["steps"]["study"] = dict(status="running", argv=launch["command"], pid=911, pid_start_ticks="1234")
        self.f.host.live_for = 2
        pipeline.study()
        self.assertEqual(self.f.host.sleeps, 2)
        self.assertFalse(self.f.host.spawns)
        self.assertTrue(pipeline.state["steps"]["study"]["recovered_from_native_evidence"])

    def test_unknown_incomplete_main_and_foreign_active_jobs_are_not_relaunched(self):
        self.f.gate()
        pipeline = self.f.pipeline()
        pipeline.guard()
        launch = cp.read_json(self.f.root / "out/study/launch.json")
        pipeline.state["steps"]["study"] = dict(status="running", argv=launch["command"], pid=911, pid_start_ticks="1234")
        with self.assertRaises(cp.Blocked):
            pipeline.study()
        self.assertFalse(self.f.host.spawns)
        pipeline.state["steps"].pop("study")
        js(self.f.study / "jobs/live/receipt.json", dict(status="running", pid=9))
        with self.assertRaisesRegex(cp.Blocked, "no duplicate launch"):
            pipeline.study()
        self.assertFalse(self.f.host.spawns)

    def test_exact_stage_counts_and_frozen_case_hashes_are_required(self):
        self.f.study_complete()
        pipeline = self.f.pipeline()
        pipeline.guard()
        pipeline.verify_study()
        path = self.f.study / "stages/f4.json"
        marker = cp.read_json(path)
        marker["covered"].pop()
        js(path, marker)
        with self.assertRaisesRegex(cp.Blocked, "exactly 28"):
            pipeline.verify_study()
        self.f.study_complete()
        write(self.f.study / "results/f2/c0/audit.json", "corruption")
        with self.assertRaisesRegex(cp.Blocked, "Completed case artifact changed"):
            pipeline.verify_study()

    def test_self_consistent_case_rewrite_cannot_replace_an_accepted_checkpoint(self):
        self.f.study_complete()
        pipeline = self.f.pipeline()
        pipeline.guard()
        previous = {"artifacts": pipeline.verify_study()}
        directory = self.f.study / "results/f2/c0"
        js(directory / "audit.json", {"rewritten": True})
        marker = cp.read_json(directory / "complete.json")
        marker["audit_sha256"] = cp.sha(directory / "audit.json")
        js(directory / "complete.json", marker)
        # Current files remain internally consistent, but the earlier accepted
        # audit and its case marker are separately anchored in the checkpoint.
        pipeline.verify_study()
        with self.assertRaisesRegex(cp.Blocked, "Completed step artifact changed"):
            pipeline.artifacts_unchanged(previous)

    def test_gate_cannot_certify_unmeasured_global_convergence(self):
        self.f.gate()
        pipeline = self.f.pipeline()
        pipeline.guard()
        path = self.f.root / "out/study/gates.json"
        gate = cp.read_json(path)
        gate["global_convergence_certified"] = True
        js(path, gate)
        with self.assertRaisesRegex(cp.Blocked, "exploratory, non-victory scope"):
            pipeline.verify_gate()

    def test_renderer_manifest_preserved_and_added_receipts_are_hash_verified(self):
        self.f.gate()
        self.f.publication()
        pipeline = self.f.pipeline()
        pipeline.guard()
        manifest = self.f.root / cp.SITE / "manifest.json"
        original = manifest.read_bytes()
        pipeline.freeze_renderer_manifest()
        pipeline.add_attestations()
        self.assertEqual((manifest.parent / "evidence/pipeline/renderer-manifest.json").read_bytes(), original)
        self.assertIn("pipeline_attestations", cp.read_json(manifest))
        write(manifest.parent / "data/values.csv", "modified")
        with self.assertRaisesRegex(cp.Blocked, "Publication artifact changed"):
            pipeline.verify_manifest(manifest, exact=True)

    def test_synthetic_publication_and_mismatched_ui_receipt_block_release(self):
        self.f.gate()
        self.f.publication()
        pipeline = self.f.pipeline()
        pipeline.guard()
        file = self.f.root / cp.SITE / "data/publication.json"
        data = cp.read_json(file)
        data["synthetic_fixture"] = True
        js(file, data)
        with self.assertRaisesRegex(cp.Blocked, "actual saved publication"):
            pipeline.publication()
        self.f.qa(recursive=True)
        qa = self.f.root / "out/recursive-qa/qa.json"
        data = cp.read_json(qa)
        data["publication_sha256"] = "0" * 64
        js(qa, data)
        with self.assertRaisesRegex(cp.Blocked, "another publication"):
            pipeline.verify_qa(qa, recursive=True)

    def test_report_links_are_repo_relative_and_missing_or_escaping_links_fail(self):
        self.f.gate()
        self.f.publication()
        pipeline = self.f.pipeline()
        text = "[table](data/values.csv#x) [web](https://example.invalid/path)"
        rebased = pipeline.rebase_report(text)
        self.assertEqual(rebased, "[table](../v10-site/recursive/data/values.csv#x) [web](https://example.invalid/path)")
        for text in ("[bad](../../article.md)", "[bad](data/missing.csv)"):
            with self.assertRaisesRegex(cp.Blocked, "Broken report artifact"):
                pipeline.rebase_report(text)

    def test_publication_push_requires_the_exact_created_commit(self):
        pipeline = self.f.pipeline()
        pipeline.run()
        self.f.host.head = "e" * 40
        before = self.f.host.push_count
        with self.assertRaisesRegex(cp.Blocked, "HEAD drifted"):
            pipeline.push()
        self.assertEqual(self.f.host.push_count, before)

    def test_commit_crash_reconciles_exact_parent_tree_message(self):
        pipeline = self.f.pipeline()
        pipeline.run()
        pipeline.state.pop("publication_commit")
        pipeline.guard()
        self.assertEqual(pipeline.state["publication_commit"], "c" * 40)
        self.f.host.message += "another commit message"
        with self.assertRaisesRegex(cp.Blocked, "HEAD drifted"):
            pipeline.guard()

    def test_existing_pr_is_reused_and_closed_pr_is_not_duplicated(self):
        self.f.host.rows = [dict(number=17, url="https://github.com/megamen32/ai-race/pull/17", state="OPEN", headRefName="feat/v10-recursive-f", baseRefName="main")]
        pipeline = self.f.pipeline()
        pipeline.run()
        self.assertEqual((self.f.host.create_count, self.f.host.edit_count), (0, 1))
        self.f.host.rows[0]["state"] = "CLOSED"
        with self.assertRaisesRegex(cp.Blocked, "closed/merged PR"):
            pipeline.pull_request()
        self.assertEqual(self.f.host.create_count, 0)

    def test_config_change_cannot_reuse_old_checkpoint(self):
        pipeline = self.f.pipeline()
        pipeline.save()
        self.f.config["poll_seconds"] = 31
        self.f.save_config()
        with self.assertRaisesRegex(cp.Blocked, "another config"):
            self.f.pipeline()

    def test_optional_coverage_requires_and_links_the_preserved_protocol(self):
        self.f.config["write_coverage"] = True
        self.f.save_config()
        self.f.pipeline().run()
        self.assertIn("v10-recursive-protocol.md", (self.f.root / cp.COVERAGE).read_text())
        self.assertIn(cp.COVERAGE, self.f.host.committed_paths)
        self.assertNotIn(cp.PROTOCOL, self.f.host.committed_paths)

    def test_venv_symlink_entrypoint_is_not_replaced_by_system_python(self):
        python = self.f.root / "out/venv/bin/python"
        python.unlink()
        python.symlink_to(sys.executable)
        config = cp.Config(self.f.config_path)
        self.assertEqual(config.python, python)
        self.assertNotEqual(config.python, python.resolve())
        self.f.pipeline().guard()

    def test_process_boundary_never_uses_shell_for_metacharacters(self):
        argv = ["program", "literal; $(touch forbidden)", "line\nargument"]
        with patch.object(cp.subprocess, "Popen", return_value=object()) as call:
            cp.Host().spawn(argv, self.f.root, {}, None, None)
        self.assertEqual(call.call_args.args[0], argv)
        self.assertIs(call.call_args.kwargs["shell"], False)
        with patch.object(cp.subprocess, "run", return_value=object()) as call:
            cp.Host().query(argv, self.f.root)
        self.assertIs(call.call_args.kwargs["shell"], False)


if __name__ == "__main__":
    unittest.main()
