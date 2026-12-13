#!/usr/bin/env python3
"""Complete the already authorized Stage F pipeline from a frozen JSON config.

No command is inferred from result text. No shell is used. This coordinator waits
for the EXISTING F1 service; it never starts, stops, or restarts that service. It
then runs the exact argv in the pinned main launch.json, packages the evidence,
checks both websites, and publishes one generated-files commit and one PR. It
never merges. A failed/ambiguous incomplete model process is never retried.

CLI: python complete_pipeline.py --config /absolute/pipeline.json
     python complete_pipeline.py --config /absolute/pipeline.json --check-config
     python complete_pipeline.py --config /absolute/pipeline.json --status

Config schema recursive-f-completion-config/1, required fields:
  repo, expected_head, source_sha256 {repo-relative path: SHA256},
  build_receipt, build_sha256, f1_root, f1_epoch, f1_service,
  study_root, study_epoch, launch_file, launch_sha256, python,
  gate_file, assessment_file, state_dir, article_output,
  article_qa_output, recursive_qa_output.
Paths may be absolute or repo-relative. expected_head is the reviewed publication
SOURCE commit, distinct from the executed engine revision in build.json. Pin all
publication sources and this coordinator in source_sha256. The generated output
paths are fixed: v10-site/recursive, docs/v10-recursive-results.md, and
docs/v10-recursive-completion.md. Optional write_coverage=true also replaces
docs/v10-recursive-coverage.md; it requires a pinned, already archived
docs/v10-recursive-protocol.md. Runtime defaults: node, git, gh, systemctl,
browser=/usr/bin/google-chrome, remote=origin, github_repo=megamen32/ai-race,
branch=feat/v10-recursive-f, base=main, poll_seconds=30.

Run this under the separately reviewed durable service with the launch.json CPU
affinity. State and per-attempt logs remain under state_dir on every failure.
Only completed steps with unchanged evidence are resumed. A push/PR transport
failure can be resumed: the remote branch and existing PR are queried first.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import unquote, urlsplit, urlunsplit


SCHEMA = "recursive-f-completion-config/1"
STATE_SCHEMA = "recursive-f-completion-state/1"
ROOT_SCRIPT = "versions/v10_recursive/scripts/complete_pipeline.py"
ASSESSOR = "versions/v10_recursive/scripts/assess_f1.py"
RENDERER = "versions/v10_recursive/scripts/render_report.py"
RECURSIVE_QA = "versions/v10_recursive/scripts/check_recursive_site.mjs"
MODEL = "docs/v10-recursive-model.md"
SITE = "v10-site/recursive"
RESULTS = "docs/v10-recursive-results.md"
COMPLETION = "docs/v10-recursive-completion.md"
COVERAGE = "docs/v10-recursive-coverage.md"
PROTOCOL = "docs/v10-recursive-protocol.md"
COUNTS = {"f2": 58, "f3": 58, "f4": 28}
PINS = ("binary_sha256", "engine_source_sha256", "input_sha256", "physical_sha256", "rules_sha256")
REQUIRED_SOURCES = (
    ROOT_SCRIPT, ASSESSOR, RENDERER, RECURSIVE_QA, MODEL, "article.md",
    "scripts/build_article_site.mjs", "scripts/build_coalition_article.mjs",
    "scripts/check_article_site.mjs", "tests/test_coalition_article.mjs",
    "versions/v10_recursive/site/index.html",
    "versions/v10_recursive/site/recursive.js",
    "versions/v10_recursive/site/recursive.css",
)
PIPELINE_FILES = (
    "renderer-manifest.json",
    "article-qa.json", "recursive-qa.json", "checks.json",
)


class Blocked(RuntimeError):
    """Evidence, source identity, or an earlier command prevents progress."""


def now():
    return datetime.now(timezone.utc).isoformat()


def require(condition, message):
    if not condition:
        raise Blocked(message)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read_json(path):
    try:
        with Path(path).open(encoding="utf-8") as source:
            return json.load(source)
    except (OSError, ValueError) as error:
        raise Blocked(f"Unreadable JSON {path}: {error}") from error


def atomic_bytes(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".tmp.{os.getpid()}")
    try:
        with temporary.open("wb") as target:
            target.write(content)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if temporary.exists():
            temporary.unlink()


def atomic_json(path, value):
    atomic_bytes(path, (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode())


def inside(path, parent):
    try:
        Path(path).resolve().relative_to(Path(parent).resolve())
        return True
    except ValueError:
        return False


def checked_child(parent, name):
    require(isinstance(name, str) and name and not Path(name).is_absolute(), "Expected a relative artifact path")
    result = Path(parent) / name
    require(inside(result, parent), f"Artifact escapes its root: {name}")
    require(not result.is_symlink(), f"Symlink artifact is not permitted: {result}")
    return result


def one_option(argv, name):
    require(argv.count(name) == 1, f"Frozen launch must contain exactly one {name}")
    index = argv.index(name)
    require(index + 1 < len(argv), f"Frozen launch lacks value for {name}")
    return argv[index + 1]


def cpu_set(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9, -]+", value) is not None, "Invalid frozen CPU affinity")
    answer = set()
    for token in value.replace(",", " ").split():
        bounds = token.split("-")
        require(len(bounds) in (1, 2), "Invalid CPU affinity range")
        low, high = int(bounds[0]), int(bounds[-1])
        require(0 <= low <= high < 65536, "Invalid CPU affinity bounds")
        answer.update(range(low, high + 1))
    require(bool(answer), "Empty CPU affinity")
    return answer


class Config:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.raw = self.path.read_bytes()
        self.digest = hashlib.sha256(self.raw).hexdigest()
        self.data = read_json(self.path)
        d = self.data
        require(d.get("schema") == SCHEMA, "Unsupported coordinator config schema")
        self.repo = Path(d["repo"]).resolve()
        require(self.repo.is_dir(), "Configured repository is missing")
        require(re.fullmatch(r"[0-9a-f]{40}", d.get("expected_head", "")) is not None, "expected_head must be a full reviewed commit")
        self.expected_head = d["expected_head"]
        self.write_coverage = d.get("write_coverage", False)
        require(type(self.write_coverage) is bool, "write_coverage must be a boolean")
        self.generated = [SITE, RESULTS, COMPLETION] + ([COVERAGE] if self.write_coverage else [])
        pins = d.get("source_sha256")
        require(isinstance(pins, dict) and bool(pins), "source_sha256 is required")
        for name, digest in pins.items():
            self.repo_child(name)
            require(not self.generated_name(name), "Generated output cannot also be an immutable source pin")
            require(re.fullmatch(r"[0-9a-f]{64}", digest or "") is not None, f"Invalid SHA256 for {name}")
        for name in REQUIRED_SOURCES + ((PROTOCOL,) if self.write_coverage else ()):
            require(name in pins, f"Unpinned required publication source: {name}")
        self.sources = pins
        for name in ("build_sha256", "launch_sha256"):
            require(re.fullmatch(r"[0-9a-f]{64}", d.get(name, "")) is not None, f"{name} is required")
        for name in ("build_receipt", "f1_root", "study_root", "launch_file", "python", "gate_file", "assessment_file", "state_dir", "article_output", "article_qa_output", "recursive_qa_output"):
            value = d.get(name)
            require(isinstance(value, str) and value and "\0" not in value, f"Missing configured path: {name}")
            candidate = Path(value)
            absolute = candidate if candidate.is_absolute() else self.repo / candidate
            # Keep the venv entry point: resolving its Python symlink would run
            # the system interpreter and lose the scientific environment.
            resolved = absolute.parent.resolve() / absolute.name if name == "python" else absolute.resolve()
            require(inside(resolved.parent if name == "python" else resolved, self.repo), f"Configured path must remain in this repository: {name}")
            setattr(self, name, resolved)
        for name in ("state_dir", "article_output", "article_qa_output", "recursive_qa_output"):
            require(inside(getattr(self, name), self.repo / "out"), f"{name} must be an uncommitted out/ path")
        require(len({self.state_dir, self.article_output, self.article_qa_output, self.recursive_qa_output}) == 4, "Output directories must be distinct")
        require(self.gate_file == self.study_root / "gates.json", "Gate must be the main study's declared gates.json")
        require(self.launch_file == self.study_root / "launch.json", "Pin the existing study launch.json")
        require(self.assessment_file != self.gate_file, "Assessment and gate must be separate files")
        for name in ("f1_epoch", "study_epoch"):
            require(re.fullmatch(r"[a-zA-Z0-9_-]+", d.get(name, "")) is not None, f"Invalid {name}")
            setattr(self, name, d[name])
        self.f1_directory = self.f1_root / "epochs" / self.f1_epoch
        self.study_directory = self.study_root / "epochs" / self.study_epoch
        self.f1_service = d.get("f1_service", "")
        require(re.fullmatch(r"[A-Za-z0-9_.@-]+\.service", self.f1_service) is not None and not self.f1_service.startswith("-"), "Invalid existing F1 service name")
        for name, default in (("node", "node"), ("git", "git"), ("gh", "gh"), ("systemctl", "systemctl"), ("browser", "/usr/bin/google-chrome")):
            value = d.get(name, default)
            require(isinstance(value, str) and bool(value) and not value.startswith("-") and "\0" not in value, f"Invalid executable: {name}")
            setattr(self, name, value)
        self.github_repo = d.get("github_repo", "megamen32/ai-race")
        require(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", self.github_repo) is not None, "Invalid GitHub repository")
        for name, default in (("branch", "feat/v10-recursive-f"), ("base", "main"), ("remote", "origin")):
            value = d.get(name, default)
            require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./-]*", value or "") is not None and ".." not in value and "//" not in value, f"Invalid {name}")
            setattr(self, name, value)
        self.poll_seconds = d.get("poll_seconds", 30)
        require(isinstance(self.poll_seconds, (int, float)) and 1 <= self.poll_seconds <= 60, "poll_seconds must be between 1 and 60")
        self.pr_title = d.get("pr_title", "Stage F: рекурсивная модель и полный сохранённый расчёт")
        self.commit_title = d.get("commit_title", "Publish completed Stage F recursive experiment")
        for title in (self.pr_title, self.commit_title):
            require(isinstance(title, str) and 1 <= len(title) <= 200 and "\n" not in title and "\0" not in title, "Invalid publication title")

    def repo_child(self, name):
        return checked_child(self.repo, name)

    def generated_name(self, name):
        return any(name == prefix or name.startswith(prefix + "/") for prefix in self.generated)


class Host:
    """Small injectable boundary. Tests replace it; no API/network is needed."""
    def query(self, argv, cwd, timeout=60):
        return subprocess.run(argv, cwd=cwd, text=True, capture_output=True, shell=False, timeout=timeout)

    def spawn(self, argv, cwd, env, stdout, stderr):
        return subprocess.Popen(argv, cwd=cwd, env=env, stdout=stdout, stderr=stderr, shell=False)

    def sleep(self, seconds):
        time.sleep(seconds)

    def ticks(self, pid):
        try:
            return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
        except (OSError, IndexError):
            return None

    def alive(self, pid, ticks):
        return bool(pid and ticks is not None and self.ticks(pid) == ticks)

    def affinity(self):
        return set(os.sched_getaffinity(0))


class Pipeline:
    def __init__(self, config, host=None):
        self.c = config
        self.host = host or Host()
        self.state_path = config.state_dir / "status.json"
        self.state = {"schema": STATE_SCHEMA, "config_sha256": config.digest, "created_utc": now(), "status": "prepared", "steps": {}}
        if self.state_path.exists():
            self.state = read_json(self.state_path)
            require(self.state.get("schema") == STATE_SCHEMA and self.state.get("config_sha256") == config.digest, "Existing state belongs to another config; preserve it and use a new state_dir")
        self.build = None

    @contextmanager
    def locked(self):
        self.c.state_dir.mkdir(parents=True, exist_ok=True)
        with (self.c.state_dir / "coordinator.lock").open("a+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise Blocked("Another coordinator holds this state_dir lock; no duplicate launch") from error
            yield

    def save(self):
        self.state["updated_utc"] = now()
        atomic_json(self.state_path, self.state)

    def event(self, event, **values):
        self.c.state_dir.mkdir(parents=True, exist_ok=True)
        data = (json.dumps({"utc": now(), "event": event, **values}, ensure_ascii=False, sort_keys=True) + "\n").encode()
        with (self.c.state_dir / "events.ndjson").open("ab") as target:
            target.write(data)
            target.flush()
            os.fsync(target.fileno())

    def query(self, argv, *, allowed=(0,), timeout=60):
        require(isinstance(argv, list) and all(isinstance(x, str) and "\0" not in x for x in argv), "Commands must be argv arrays")
        mutation = argv[0] == self.c.git and len(argv) > 1 and argv[1] in ("add", "commit", "push") or argv[0] == self.c.gh and argv[1:3] in (["pr", "create"], ["pr", "edit"])
        entry = None
        if mutation:
            history = self.state.setdefault("publication_commands", [])
            number = len(history) + 1
            entry = {"argv": argv, "started_utc": now(), "status": "running", "timeout_seconds": timeout,
                     "stdout": str(self.c.state_dir / f"publication-{number:03d}.stdout.log"),
                     "stderr": str(self.c.state_dir / f"publication-{number:03d}.stderr.log")}
            history.append(entry)
            self.save()
        try:
            result = self.host.query(argv, self.c.repo, timeout=timeout)
        except BaseException as error:
            if entry is not None:
                entry.update(status="uncertain", error=f"{type(error).__name__}: {error}", ended_utc=now())
                for stream in ("stdout", "stderr"):
                    partial = getattr(error, stream, None) or b""
                    atomic_bytes(entry[stream], partial if isinstance(partial, bytes) else partial.encode())
                self.save()
            raise
        if entry is not None:
            for stream in ("stdout", "stderr"):
                atomic_bytes(entry[stream], getattr(result, stream).encode())
            entry.update(status="completed" if result.returncode == 0 else "failed", returncode=result.returncode, ended_utc=now())
            self.save()
        require(result.returncode in allowed, f"Command failed ({result.returncode}): {argv!r}: {result.stderr[-2000:]}")
        return result

    def git(self, *args, allowed=(0,), timeout=60):
        return self.query([self.c.git, *args], allowed=allowed, timeout=timeout).stdout.strip()

    def validate_snapshot(self):
        c = self.c
        require(sha(c.build_receipt) == c.data["build_sha256"], "Frozen build.json changed")
        build = read_json(c.build_receipt)
        require(re.fullmatch(r"[0-9a-f]{40}", build.get("revision", "")) is not None, "Build lacks an executed revision")
        for key in PINS:
            require(re.fullmatch(r"[0-9a-f]{64}", build.get(key, "")) is not None, f"Build lacks {key}")
        root = c.build_receipt.parent
        files = {"recursive-f": build["binary_sha256"], "inputs/empirical.json": build["input_sha256"], "inputs/physical_reference.json": build["physical_sha256"], "inputs/rules.json": build["rules_sha256"]}
        require(isinstance(build.get("engine_sources"), dict) and bool(build["engine_sources"]), "Build lacks pinned engine sources")
        files.update(build["engine_sources"])
        actual_engine = {str(p.relative_to(root)) for p in (root / "engine").glob("*") if p.suffix in (".go", ".cpp", ".h")}
        require(actual_engine == set(build["engine_sources"]), "Frozen engine source inventory changed")
        for name, digest in files.items():
            require(sha(checked_child(root, name)) == digest, f"Frozen build artifact changed: {name}")
        require(sha(c.launch_file) == c.data["launch_sha256"], "Frozen main launch.json changed")
        launch = read_json(c.launch_file)
        argv = launch.get("command")
        require(isinstance(argv, list) and len(argv) > 2 and all(isinstance(x, str) and "\0" not in x for x in argv), "Frozen launch.command must be an argv array")
        require(Path(argv[0]).absolute() == c.python and Path(argv[1]).resolve() == root / "scripts/run_study.py", "Launch must use the declared Python and frozen main runner")
        require(launch.get("source_revision") == build["revision"], "Launch and build revisions differ")
        require(one_option(argv, "--stage") == "all" and argv.count("--execute") == 1 and "--plan" not in argv and "--only-case" not in argv and "--max-new-jobs" not in argv, "Launch must execute the entire predetermined main study")
        for option, path in (("--output", c.study_root), ("--gates", c.gate_file), ("--binary", root / "recursive-f")):
            require(Path(one_option(argv, option)).resolve() == path, f"Launch {option} points to a different artifact")
        budget = Path(one_option(argv, "--budget-file")).resolve()
        require(inside(budget, c.study_root) and sha(budget) == launch.get("budget_sha256"), "Frozen main budget changed")
        if "--timing-receipt" in argv:
            timing = Path(one_option(argv, "--timing-receipt")).resolve()
            require(inside(timing, c.repo) and sha(timing) == read_json(budget).get("pilot_receipt_sha256"), "Prospective timing receipt changed")
        require(re.fullmatch(r"[1-9][0-9]*", str(launch.get("GOGC", ""))) is not None, "Launch must declare GOGC")
        cpu_set(launch.get("affinity"))
        self.build = build
        return launch

    def recover_commit(self, head):
        plan = self.state.get("commit_plan")
        if not plan:
            return False
        parents = self.git("rev-list", "--parents", "-n", "1", head).split()
        if parents != [head, self.c.expected_head] or self.git("show", "-s", "--format=%T", head) != plan["tree"]:
            return False
        if self.git("show", "-s", "--format=%B", head).strip() != plan["message"].strip():
            return False
        names = self.git("diff-tree", "--no-commit-id", "--name-only", "-r", "-z", head).split("\0")
        if any(name and not self.c.generated_name(name) for name in names):
            return False
        self.state["publication_commit"] = head
        return True

    def guard(self, *, clean=False):
        c = self.c
        require(self.git("branch", "--show-current") == c.branch, "Repository branch drifted")
        head = self.git("rev-parse", "HEAD")
        known = self.state.get("publication_commit")
        require(known is None or head == known, "Publication HEAD drifted after the recorded commit")
        if head != c.expected_head:
            require(self.recover_commit(head), "Publication source HEAD drifted; no further writes or launches")
        for name, digest in c.sources.items():
            require(sha(c.repo_child(name)) == digest, f"Publication source changed: {name}")
        names = self.git("diff", "--name-only", "-z", "HEAD", "--").split("\0")
        require(not any(name and (clean or not c.generated_name(name)) for name in names), "Worktree/index contains an undeclared tracked change")
        self.validate_snapshot()

    def verify_pins(self, epoch):
        pins = read_json(Path(epoch) / "source_pins.json")
        for key in PINS:
            require(pins.get(key) == self.build[key], f"{epoch.name}: source mismatch for {key}")
        require(pins.get("engine_sources") == self.build["engine_sources"], "Epoch engine source map differs from build")
        # Git metadata may advance for publication-only work while the executed
        # frozen binary and every engine/auditor/input hash remain identical.
        checkout = {self.build["revision"]}
        if Path(epoch) == self.c.study_directory:
            checkout.add(self.c.expected_head)
        require(pins.get("actual_checkout_revision") in checkout, "Epoch checkout metadata is outside the declared source versions")
        frozen = self.c.build_receipt.parent
        require(sha(frozen / "scripts/run_study.py") == pins.get("orchestrator_sha256"), "Frozen runner changed")
        require(isinstance(pins.get("audit_sources"), dict) and bool(pins["audit_sources"]), "Epoch lacks audit source pins")
        actual_audit = {str(p.relative_to(frozen)) for p in (frozen / "audit").glob("*.py")}
        require(actual_audit == set(pins["audit_sources"]), "Frozen auditor source inventory changed")
        for name, digest in pins["audit_sources"].items():
            require(sha(checked_child(frozen, name)) == digest, f"Frozen auditor changed: {name}")
        return pins

    def active_epoch(self, root, expected):
        active = Path(root) / "active_epoch.json"
        if active.exists():
            require(read_json(active).get("epoch") == expected, "Active source epoch drifted")

    def job_states(self, epoch):
        counts = {}
        for path in sorted((Path(epoch) / "jobs").glob("*/receipt.json")):
            receipt = read_json(path)
            status = receipt.get("status")
            require(status in ("prepared", "running", "completed"), f"Failed or unknown native job retained: {path} ({status})")
            counts[status] = counts.get(status, 0) + 1
        return counts

    def service(self):
        result = self.query([self.c.systemctl, "show", self.c.f1_service, "--no-pager", "--property=LoadState,ActiveState,SubState,Result,ExecMainCode,ExecMainStatus"], allowed=(0, 1))
        fields = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        require("LoadState" in fields and "ActiveState" in fields, "Cannot determine existing F1 service state")
        require(fields.get("ActiveState") != "failed" and fields.get("Result", "") in ("", "success"), "Existing F1 service failed; no replacement calculation will be launched")
        require(fields.get("ExecMainStatus", "0") in ("", "0"), "Existing F1 service has a nonzero exit status")
        return fields

    def f1_ready(self):
        c = self.c
        self.active_epoch(c.f1_root, c.f1_epoch)
        self.verify_pins(c.f1_directory)
        counts = self.job_states(c.f1_directory)
        marker = c.f1_directory / "results/f1/complete.json"
        if not marker.exists():
            return False
        record = read_json(marker)
        require(record.get("status") == "measurement_completed" and record.get("source_epoch") == c.f1_epoch and record.get("source_revision") == self.build["revision"], "F1 marker does not attest this completed measurement")
        planned = read_json(c.f1_root / "f1_protocol.json")["cases"]
        planned_ids = {row["id"] for row in planned}
        require(len(planned) == len(planned_ids) == 12, "F1 must contain the full twelve nominal/PPP cases")
        rows = record.get("cases", [])
        require(len(rows) == 12 and {row.get("case_id") for row in rows} == planned_ids, "F1 marker lacks complete planned coverage")
        for row in rows:
            evidence = checked_child(c.f1_directory / "results/f1", row["case_id"] + "/evidence.json")
            require(sha(evidence) == row.get("evidence_sha256"), "F1 case evidence changed")
        require(not counts.get("running") and not counts.get("prepared"), "F1 completion marker coexists with unfinished native jobs")
        return True

    def wait_f1(self):
        while True:
            self.guard()
            ready = self.f1_ready()
            service = self.service()
            active = service["ActiveState"] in ("active", "activating", "reloading", "deactivating")
            if ready and not active:
                self.state["steps"]["wait_f1"] = {"status": "completed", "completed_utc": now(), "service": service, "marker_sha256": sha(self.c.f1_directory / "results/f1/complete.json")}
                self.save()
                return
            require(active, "F1 stopped without complete verified measurements; no new model jobs")
            self.state["status"] = "waiting_f1"
            self.state["f1_wait"] = {"measurement_ready": ready, "service": service, "utc": now()}
            self.save()
            self.host.sleep(self.c.poll_seconds)

    def verify_gate(self):
        gate = read_json(self.c.gate_file)
        for name in ("smoke_passed", "f1_passed"):
            require(gate.get(name) is True, f"Assessor did not issue {name}")
        for name in PINS[:4]:
            require(gate.get(name) == self.build[name], f"Gate source mismatch: {name}")
        require(gate.get("gate_kind") == "exploratory_scaling_only" and gate.get("global_convergence_certified") is False and gate.get("H_advantage_certified") is False, "Gate must preserve its exploratory, non-victory scope")
        require(gate.get("build_receipt_sha256") == self.c.data["build_sha256"] and gate.get("source_revision") == self.build["revision"], "Gate/build provenance differs")
        require(gate.get("smoke_evidence") and gate.get("f1_evidence"), "Gate lacks actual evidence references")
        require(gate.get("assessment_sha256") == sha(self.c.assessment_file), "Gate assessment was changed or is absent")
        report = read_json(self.c.assessment_file)
        require(report.get("schema") == "recursive-f-independent-completion-assessment/1" and report.get("assessment_status") == "verified_measurements_for_exploration", "Missing full independent F1 assessment")
        require((report.get("validated_cases"), report.get("validated_jobs"), report.get("validated_records"), report.get("deterministic_replay_checks")) == (12, 46, 8640, 8), "F1 assessment covers only part of the prescribed measurements")
        require(gate.get("source_epoch") == report.get("source_epoch") == self.c.f1_epoch, "F1 gate/assessment epoch differs")
        require(gate.get("assessor_sha256") == report.get("assessor_sha256") == sha(self.c.repo / ASSESSOR), "Gate came from another assessor source")
        marker_sha = sha(self.c.f1_directory / "results/f1/complete.json")
        require(report.get("completion_marker_sha256") == gate.get("f1_evidence", {}).get("completion_marker_sha256") == marker_sha, "Gate does not bind the completed F1 marker")
        return {str(self.c.gate_file): sha(self.c.gate_file), str(self.c.assessment_file): sha(self.c.assessment_file)}

    def verify_study(self):
        c = self.c
        self.active_epoch(c.study_root, c.study_epoch)
        self.verify_pins(c.study_directory)
        counts = self.job_states(c.study_directory)
        require(not counts.get("running") and not counts.get("prepared"), "Main study still contains unfinished native jobs")
        protocol_path = c.study_root / "protocol.json"
        protocol = read_json(protocol_path)
        cases = protocol.get("cases", [])
        require(len(cases) == 86 and len({row["id"] for row in cases}) == 86, "Main protocol must preserve all 86 cases")
        artifacts = {str(protocol_path): sha(protocol_path), str(c.study_directory / "source_pins.json"): sha(c.study_directory / "source_pins.json")}
        for stage, total in COUNTS.items():
            ids = {row["id"] for row in cases if stage in row["phases"]}
            require(len(ids) == total, f"Unexpected frozen {stage} scope")
            path = c.study_directory / "stages" / (stage + ".json")
            marker = read_json(path)
            covered, requested = marker.get("covered", []), marker.get("requested", [])
            require(marker.get("status") == "completed" and marker.get("full_coverage") is True and not marker.get("subset_scope") and marker.get("source_epoch") == c.study_epoch, f"{stage} stage marker is incomplete or from another epoch")
            require(len(covered) == len(requested) == total and set(covered) == set(requested) == ids, f"{stage} does not cover exactly {total} planned cases")
            artifacts[str(path)] = sha(path)
            for identity in ids:
                directory = checked_child(c.study_directory / "results" / stage, identity)
                complete_path = directory / "complete.json"
                done = read_json(complete_path)
                require(done.get("status") == "completed" and done.get("stage") == stage and done.get("case_id") == identity and done.get("source_epoch") == c.study_epoch, "Native case marker identity differs")
                artifacts[str(complete_path)] = sha(complete_path)
                for filename, key in (("selection.json", "selection_sha256"), ("audit.json", "audit_sha256"), ("approximation.json", "approximation_sha256"), ("approximation_allowances.json", "approximation_allowances_sha256")):
                    path = directory / filename
                    digest = sha(path)
                    require(digest == done.get(key), f"Completed case artifact changed: {path}")
                    artifacts[str(path)] = digest
                job_path = checked_child(c.study_directory / "jobs", done["final_job"] + "/receipt.json")
                job = read_json(job_path)
                artifacts[str(job_path)] = sha(job_path)
                require(job.get("status") == "completed" and job.get("id") == done["final_job"], "Final job receipt is not complete")
                for key in PINS:
                    require(job.get("source_pins", {}).get(key) == self.build[key], "Final job uses another source")
        return artifacts

    def artifacts_unchanged(self, step):
        for path, digest in step.get("artifacts", {}).items():
            require(sha(path) == digest, f"Completed step artifact changed: {path}")
        for name in ("stdout", "stderr"):
            if name + "_sha256" in step:
                require(sha(step[name]) == step[name + "_sha256"], "Completed command log changed")

    def run_logged(self, name, argv, verify, *, env=None, recover_native=False):
        previous = self.state["steps"].get(name)
        if previous and previous.get("status") == "completed":
            self.artifacts_unchanged(previous)
            verify()
            return
        if previous:
            require(previous.get("status") not in ("failed", "launching"), f"Earlier {name} failed or has an ambiguous launch; preserve its logs and review")
            require(previous.get("argv") == argv, "Resumed command differs from its stored argv")
            while self.host.alive(previous.get("pid"), previous.get("pid_start_ticks")):
                self.state["status"] = "waiting_" + name
                self.save()
                self.host.sleep(self.c.poll_seconds)
            code = previous.get("returncode")
            require(code == 0 or code is None and recover_native, f"Unknown or failed {name} completion; no automatic rerun")
            artifacts = verify()
            previous.update(status="completed", completed_utc=now(), artifacts=artifacts, recovered_from_native_evidence=code is None)
            self.save()
            return
        self.guard()
        self.c.state_dir.mkdir(parents=True, exist_ok=True)
        stdout_path = self.c.state_dir / (name + ".stdout.log")
        stderr_path = self.c.state_dir / (name + ".stderr.log")
        require(not stdout_path.exists() and not stderr_path.exists(), "Unrecorded command logs exist; preserve them rather than overwrite")
        step = {"status": "launching", "argv": argv, "started_utc": now(), "stdout": str(stdout_path), "stderr": str(stderr_path)}
        self.state["steps"][name] = step
        self.state["status"] = "running_" + name
        self.save()
        with stdout_path.open("xb") as stdout, stderr_path.open("xb") as stderr:
            process = self.host.spawn(argv, self.c.repo, dict(os.environ, **(env or {})), stdout, stderr)
            step.update(status="running", pid=process.pid, pid_start_ticks=self.host.ticks(process.pid))
            self.save()
            while True:
                try:
                    code = process.wait(timeout=self.c.poll_seconds)
                    break
                except subprocess.TimeoutExpired:
                    self.save()
            stdout.flush()
            stderr.flush()
            os.fsync(stdout.fileno())
            os.fsync(stderr.fileno())
        step.update(returncode=code, ended_utc=now(), stdout_sha256=sha(stdout_path), stderr_sha256=sha(stderr_path))
        self.save()
        if code:
            step["status"] = "failed"
            self.save()
            raise Blocked(f"{name} exited {code}; all outputs and logs retained")
        try:
            artifacts = verify()
        except BaseException:
            step["status"] = "failed"
            self.save()
            raise
        step.update(status="completed", completed_utc=now(), artifacts=artifacts)
        self.save()

    def assess(self):
        c = self.c
        argv = [str(c.python), str(c.repo / ASSESSOR), "--f1-root", str(c.f1_root), "--epoch", str(c.f1_directory), "--build-receipt", str(c.build_receipt), "--build-sha256", c.data["build_sha256"], "--output", str(c.gate_file), "--report", str(c.assessment_file), "--write-gate"]
        self.run_logged("assess_f1", argv, self.verify_gate)

    def study(self):
        launch = self.validate_snapshot()
        self.verify_gate()
        require(self.service()["ActiveState"] not in ("active", "activating", "reloading", "deactivating"), "F1 is still active; no main model jobs")
        require(self.host.affinity() == cpu_set(launch["affinity"]), "Coordinator CPU affinity differs from the frozen launch; configure its service first")
        native = self.job_states(self.c.study_directory)
        require("study" in self.state["steps"] or not (native.get("running") or native.get("prepared")), "Main native jobs already exist without this coordinator's process receipt; no duplicate launch")
        if "study" not in self.state["steps"] and all((self.c.study_directory / "stages" / (s + ".json")).exists() for s in COUNTS):
            artifacts = self.verify_study()
            self.state["steps"]["study"] = {"status": "completed", "completed_utc": now(), "reused_native_complete": True, "artifacts": artifacts}
            self.save()
            return
        self.run_logged("study", launch["command"], self.verify_study, env={"GOGC": str(launch["GOGC"])}, recover_native=True)

    def publication(self):
        path = self.c.repo / SITE / "data/publication.json"
        data = read_json(path)
        require(data.get("schema") == "recursive-f-publication/1" and data.get("synthetic_fixture") is False, "Only actual saved publication evidence is eligible")
        coverage = data.get("coverage", {})
        require(coverage.get("completed") == coverage.get("planned") == 144 and coverage.get("unique_cases_planned") == coverage.get("unique_cases_all_stages_completed") == 86, "Publication is incomplete")
        for stage, count in COUNTS.items():
            row = coverage.get("stages", {}).get(stage, {})
            require(row.get("completed") == row.get("planned") == count and row.get("full") is True, "Publication stage coverage differs")
        for key in PINS:
            require(data.get("provenance", {}).get(key) == self.build[key], f"Publication source mismatch: {key}")
        raw = [row for row in data.get("evidence_files", []) if "raw_included" in row]
        require(bool(raw) and all(row.get("raw_included") is True and row.get("path") for row in raw), "Publication omitted used raw evidence")
        return data

    def verify_manifest(self, path, *, exact=False):
        root = self.c.repo / SITE
        manifest = read_json(path)
        require(manifest.get("schema") == "recursive-f-publication-manifest/1" and manifest.get("synthetic_fixture") is False, "Invalid or synthetic publication manifest")
        require(manifest.get("source_epoch") == self.c.study_epoch and manifest.get("cases_completed") == manifest.get("cases_planned") == 144, "Publication manifest coverage differs")
        for name, row in manifest.get("files", {}).items():
            file = checked_child(root, name)
            require(file.is_file() and file.stat().st_size == row.get("bytes") and sha(file) == row.get("sha256"), f"Publication artifact changed: {name}")
        require(bool(manifest.get("files")), "Empty publication manifest")
        if exact:
            entries = list(root.rglob("*"))
            require(not any(p.is_symlink() for p in entries), "Publication contains a symlink outside its file manifest")
            actual = {str(p.relative_to(root)) for p in entries if p.is_file()}
            require(actual == set(manifest["files"]) | {"manifest.json"}, "Unmanifested or missing publication files")
        self.publication()
        return manifest

    def freeze_renderer_manifest(self):
        root = self.c.repo / SITE
        original = root / "evidence/pipeline/renderer-manifest.json"
        if not original.exists():
            self.guard()
            data = (root / "manifest.json").read_bytes()
            self.verify_manifest(root / "manifest.json", exact=True)
            atomic_bytes(original, data)
        self.verify_manifest(original)
        require(sha(root / "evidence/execution-gate.json") == sha(self.c.gate_file), "Renderer did not preserve the actual execution gate")
        require(sha(root / "evidence/f1-assessment.json") == sha(self.c.assessment_file), "Renderer did not preserve the actual F1 assessment")
        return {str(original): sha(original)}

    def render(self):
        c = self.c
        frozen = c.build_receipt.parent
        argv = [str(c.python), str(c.repo / RENDERER), "--study", str(c.study_root), "--epoch", c.study_epoch, "--f1", str(c.f1_root), "--build-receipt", str(c.build_receipt), "--data", str(frozen / "inputs/empirical.json"), "--rules", str(frozen / "inputs/rules.json"), "--physical", str(frozen / "inputs/physical_reference.json"), "--model", str(c.repo / MODEL), "--output", str(c.repo / SITE), "--require-complete", "--include-raw"]
        self.run_logged("render", argv, self.freeze_renderer_manifest, recover_native=True)

    def add_attestations(self, *, qa=False):
        self.guard()
        root = self.c.repo / SITE
        folder = root / "evidence/pipeline"
        original = folder / "renderer-manifest.json"
        manifest = self.verify_manifest(original)
        sources = {}
        if qa:
            sources.update({"article-qa.json": self.c.article_qa_output / "qa.json", "recursive-qa.json": self.c.recursive_qa_output / "qa.json"})
        for name, source in sources.items():
            destination = folder / name
            if destination.exists():
                require(destination.read_bytes() == source.read_bytes(), "Existing pipeline attestation differs; preserve it")
            else:
                atomic_bytes(destination, source.read_bytes())
        if qa:
            checks = {"schema": "recursive-f-pipeline-checks/1", "creator": ROOT_SCRIPT, "publication_source_head": self.c.expected_head, "config_sha256": self.c.digest, "executed_revision": self.build["revision"], "gate_kind": "exploratory_scaling_only", "global_convergence_certified": False, "steps": {k: v for k, v in self.state["steps"].items() if k != "wait_f1"}}
            encoded = (json.dumps(checks, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
            target = folder / "checks.json"
            if target.exists():
                require(target.read_bytes() == encoded, "Pipeline checks receipt changed")
            else:
                atomic_bytes(target, encoded)
        additions = []
        for path in sorted(folder.iterdir()):
            require(path.name in PIPELINE_FILES and path.is_file() and not path.is_symlink(), "Unknown pipeline attestation")
            name = str(path.relative_to(root))
            manifest["files"][name] = {"bytes": path.stat().st_size, "sha256": sha(path)}
            additions.append(name)
        manifest["pipeline_attestations"] = {"creator": ROOT_SCRIPT, "publication_source_head": self.c.expected_head, "config_sha256": self.c.digest, "added_files": additions, "renderer_manifest_sha256": sha(original)}
        atomic_json(root / "manifest.json", manifest)
        self.verify_manifest(root / "manifest.json", exact=True)

    def rebase_report(self, text):
        root = self.c.repo / SITE
        destination = self.c.repo / RESULTS

        def link(match):
            target = match.group(1)
            parsed = urlsplit(target)
            if parsed.scheme or parsed.netloc or not parsed.path:
                return match.group(0)
            require(not parsed.path.startswith("/"), "Root-relative report link is not a GitHub artifact link")
            source = (root / unquote(parsed.path)).resolve()
            require(inside(source, root) and source.is_file(), f"Broken report artifact link: {target}")
            relative = os.path.relpath(source, destination.parent).replace(os.sep, "/")
            return "](" + urlunsplit(("", "", relative, parsed.query, parsed.fragment)) + ")"

        return re.sub(r"\]\(([^\s)]+)\)", link, text)

    def write_results(self):
        self.guard()
        content = self.rebase_report((self.c.repo / SITE / "report.md").read_text(encoding="utf-8"))
        atomic_bytes(self.c.repo / RESULTS, content.encode())

    def verify_qa(self, path, *, recursive=False):
        data = read_json(path)
        require(data.get("status") == "passed", f"Browser QA did not pass: {path}")
        require(not data.get("page_errors") and not data.get("network_errors"), "QA contains page/network errors")
        if recursive:
            require(data.get("schema") == "recursive-f-site-qa/1" and data.get("synthetic_fixture") is False, "Recursive QA must attest an actual publication")
            require(data.get("publication_sha256") == sha(self.c.repo / SITE / "data/publication.json"), "QA covered another publication")
            require(set(data.get("widths", [])) == {1440, 390}, "Recursive QA lacks required desktop/mobile widths")
            require(bool(data.get("checks")), "Recursive QA has no checks")
        return {str(path): sha(path)}

    def quality(self):
        c = self.c
        self.run_logged("article_test", [c.node, str(c.repo / "tests/test_coalition_article.mjs")], lambda: {})
        index = c.article_output / "index.html"
        self.run_logged("article_build", [c.node, str(c.repo / "scripts/build_article_site.mjs"), "--output", str(index)], lambda: {str(index): sha(index)}, env={"GITHUB_SHA": c.expected_head})
        self.run_logged("article_qa", [c.node, str(c.repo / "scripts/check_article_site.mjs"), "--site", str(c.article_output), "--out", str(c.article_qa_output), "--browser", c.browser], lambda: self.verify_qa(c.article_qa_output / "qa.json"))
        self.run_logged("recursive_qa", [c.node, str(c.repo / RECURSIVE_QA), "--site", str(c.repo / SITE), "--out", str(c.recursive_qa_output), "--browser", c.browser], lambda: self.verify_qa(c.recursive_qa_output / "qa.json", recursive=True))

    def write_completion(self):
        self.guard()
        self.verify_study()
        self.verify_gate()
        self.publication()
        self.verify_qa(self.c.article_qa_output / "qa.json")
        self.verify_qa(self.c.recursive_qa_output / "qa.json", recursive=True)
        stamp = self.state.setdefault("publication_ready_utc", now())
        evidence = "../v10-site/recursive/evidence/pipeline/"
        lines = ["# Stage F: фактическое завершение", "", f"Проверено {stamp}.", "",
                 "Завершены все 12 предусмотренных измерений F1 и все 144 пары «этап × сценарий» в 86 уникальных сценариях основного расчёта.", "",
                 "| Этап | Завершено | Предусмотрено |", "|---|---:|---:|"]
        lines += [f"| {stage.upper()} | {count} | {count} |" for stage, count in COUNTS.items()]
        lines += ["", "F1 разрешает исследовательское расширение карты после проверки воспроизводимости и инвариантов. Глобальная сходимость большой игры не сертифицирована. Разрешение F1 само по себе не подтверждает преимущество H; выводы о классах сохраняют ограничения каждого сравнения.", "",
                  f"Исполненная версия модели: `{self.build['revision']}`. Подготовленный исходный код публикации: `{self.c.expected_head}`. Это разные роли версий; результаты не приписаны более позднему движку.", "",
                  "Проверки статьи, полная сборка, браузерный QA основной статьи и рекурсивной страницы завершились успешно. Сохранены сырые сжатые файлы использованных заданий и их квитанции.", "",
                  "[Результаты](v10-recursive-results.md) · [Модель](v10-recursive-model.md) · [Gate F1](../v10-site/recursive/evidence/execution-gate.json) · [Разбор F1](../v10-site/recursive/evidence/f1-assessment.json)", "",
                  f"[QA статьи]({evidence}article-qa.json) · [QA Stage F]({evidence}recursive-qa.json) · [Команды и проверки]({evidence}checks.json) · [Манифест файлов](../v10-site/recursive/manifest.json)", "",
                  "Этот документ фиксирует завершение расчёта и проверок. Создание PR не означает слияние или развёртывание сайта.", ""]
        atomic_bytes(self.c.repo / COMPLETION, "\n".join(lines).encode())
        if self.c.write_coverage:
            coverage = ["# Stage F: фактическое покрытие", "", f"Проверено {stamp}.", "",
                        "F1: 12 из 12 предусмотренных измерений. Основной расчёт: 144 из 144 пар «этап × сценарий», 86 из 86 уникальных сценариев.", "",
                        "| Этап | Завершено / предусмотрено |", "|---|---:|"]
            coverage += [f"| {stage.upper()} | {count} / {count} |" for stage, count in COUNTS.items()]
            coverage += ["", "Полное покрытие зафиксированного плана не означает полного перебора всех правил или доказанной глобальной сходимости. Частичная сетка смешанных последовательностей и ограничения численной оценки остаются указанными в модели и протоколе.", "",
                         "[Фактическое завершение и квитанции](v10-recursive-completion.md) · [Результаты](v10-recursive-results.md) · [Сохранённый предварительный протокол](v10-recursive-protocol.md) · [Математическая модель](v10-recursive-model.md)", ""]
            atomic_bytes(self.c.repo / COVERAGE, "\n".join(coverage).encode())
        self.save()

    def commit(self):
        self.guard()
        self.verify_manifest(self.c.repo / SITE / "manifest.json", exact=True)
        if self.state.get("publication_commit"):
            self.guard(clean=True)
            return self.state["publication_commit"]
        indexed = self.git("diff", "--cached", "--name-only", "-z", "--").split("\0")
        require(not any(name and not self.c.generated_name(name) for name in indexed), "Refusing to include a pre-existing nonpublication index entry")
        self.git("add", "-A", "--", *self.c.generated, timeout=None)
        names = self.git("diff", "--cached", "--name-only", "-z", "--").split("\0")
        require(all(not name or self.c.generated_name(name) for name in names), "Staged paths escape the generated allowlist")
        require(not self.git("diff", "--name-only", "-z", "--"), "Worktree changed during staging")
        if not any(names):
            self.state["publication_commit"] = self.c.expected_head
            self.state["no_new_publication_diff"] = True
            self.save()
            return self.c.expected_head
        message = self.c.commit_title + "\n\nStage-F-Pipeline-Config: " + self.c.digest + "\n"
        tree = self.git("write-tree")
        self.state["commit_plan"] = {"parent": self.c.expected_head, "tree": tree, "message": message, "paths": [x for x in names if x]}
        self.save()
        body = self.c.state_dir / "commit-message.txt"
        atomic_bytes(body, message.encode())
        self.guard()
        self.git("commit", "--file", str(body), timeout=None)
        head = self.git("rev-parse", "HEAD")
        require(self.recover_commit(head), "Created commit does not match the reviewed parent/tree/message")
        self.save()
        self.guard(clean=True)
        return head

    def remote_head(self):
        remote = self.git("remote", "get-url", self.c.remote)
        expected = self.c.github_repo
        require(remote in (f"https://github.com/{expected}", f"https://github.com/{expected}.git", f"git@github.com:{expected}.git", f"ssh://git@github.com/{expected}.git"), "Push remote differs from the configured GitHub repository")
        rows = self.git("ls-remote", "--heads", self.c.remote, "refs/heads/" + self.c.branch).splitlines()
        require(len(rows) <= 1, "Ambiguous remote branch lookup")
        if not rows:
            return None
        parts = rows[0].split()
        require(len(parts) == 2 and parts[1] == "refs/heads/" + self.c.branch and re.fullmatch(r"[0-9a-f]{40}", parts[0]), "Invalid remote branch response")
        return parts[0]

    def push(self):
        self.guard(clean=True)
        head = self.state["publication_commit"]
        require(self.git("rev-parse", "HEAD") == head, "Publication commit drifted before push")
        remote = self.remote_head()
        if remote != head:
            if remote:
                self.git("merge-base", "--is-ancestor", remote, head)
            self.event("push_attempt", head=head)
            # A large raw-data pack is allowed to take longer than a query.
            # If transport completion is uncertain, resume checks ls-remote
            # before attempting another ordinary, non-forced push.
            self.git("push", self.c.remote, "HEAD:refs/heads/" + self.c.branch, timeout=None)
            require(self.remote_head() == head, "Remote branch does not contain the expected publication commit")
        self.state["pushed_commit"] = head
        self.save()

    def pr_body(self):
        commit = self.state["publication_commit"]
        base = f"https://github.com/{self.c.github_repo}/blob/{commit}/"
        return "\n".join([
            "## Что завершено", "",
            "Рекурсивный Stage F использует одну политическую игру на национальном и мировом уровнях. Этот PR добавляет сохранённый полный расчёт, проверяемые артефакты и публикационную страницу.", "",
            "- F1: 12/12 предусмотренных измерений (nominal и PPP).",
            "- F2: 58/58; F3: 58/58; F4: 28/28. Всего 144 пары этап × сценарий, 86 уникальных сценариев.",
            "- Все использованные завершённые сырые NDJSON.gz включены вместе с квитанциями и SHA256.", "",
            "## Область вывода", "",
            "Gate F1 имеет тип `exploratory_scaling_only`: проверены воспроизводимость и инварианты, разрешена исследовательская карта. **Глобальная сходимость большой игры не сертифицирована.** Gate не удостоверяет преимущество H. В численных выводах остаются ограничения поиска, хвостовых выборок и конкретных сравнений; первое место по среднему ВВП не заменяет подтверждение победы класса.", "",
            f"Исполненный engine: `{self.build['revision']}`. Исходная версия публикационных средств: `{self.c.expected_head}`.", "",
            "## Проверки и артефакты", "",
            "Существующий тест статьи, полная сборка, браузерный QA основной статьи и отдельный QA Stage F прошли. Проверены desktop/mobile, ссылки и принадлежность квитанций этой публикации.", "",
            f"- [Фактическое завершение]({base}{COMPLETION})",
            f"- [Результаты]({base}{RESULTS})",
            f"- [Модель]({base}{MODEL})",
            f"- [Gate F1]({base}{SITE}/evidence/execution-gate.json)",
            f"- [Разбор F1]({base}{SITE}/evidence/f1-assessment.json)",
            f"- [Манифест публикации]({base}{SITE}/manifest.json)", "",
            "PR подготовлен для review; автоматическое слияние не выполняется.", "",
            "<!-- stage-f-pipeline-config:" + self.c.digest + " -->", "",
        ])

    def pull_request(self):
        self.guard(clean=True)
        require(self.remote_head() == self.state["publication_commit"], "Remote commit changed before PR")
        command = [self.c.gh, "pr", "list", "--repo", self.c.github_repo, "--head", self.c.branch, "--base", self.c.base, "--state", "all", "--json", "number,url,state,headRefName,baseRefName"]
        existing = json.loads(self.query(command).stdout)
        require(isinstance(existing, list), "Invalid PR lookup response")
        require(all(row.get("headRefName") == self.c.branch and row.get("baseRefName") == self.c.base for row in existing), "PR lookup returned another branch")
        opened = [row for row in existing if row.get("state") == "OPEN"]
        require(len(opened) <= 1, "Multiple open PRs for the configured branch")
        body = self.c.state_dir / "pr-body.md"
        atomic_bytes(body, self.pr_body().encode())
        if opened:
            pr = opened[0]
            require(isinstance(pr.get("number"), int) and str(pr.get("url", "")).startswith(f"https://github.com/{self.c.github_repo}/pull/"), "Invalid existing PR identity")
            if self.state.get("pr_url") != pr["url"] or self.state.get("pr_body_sha256") != sha(body):
                self.query([self.c.gh, "pr", "edit", str(pr["number"]), "--repo", self.c.github_repo, "--title", self.c.pr_title, "--body-file", str(body)])
            url = pr["url"]
        else:
            require(not existing, "A closed/merged PR already exists for this branch; do not create a duplicate automatically")
            self.event("pr_create_attempt", commit=self.state["publication_commit"])
            result = self.query([self.c.gh, "pr", "create", "--repo", self.c.github_repo, "--head", self.c.branch, "--base", self.c.base, "--title", self.c.pr_title, "--body-file", str(body)])
            url = result.stdout.strip()
            require(re.fullmatch(r"https://github\.com/" + re.escape(self.c.github_repo) + r"/pull/[0-9]+", url), "PR command returned no recognizable PR URL; lookup on resume")
        # Recheck after the API write: the same branch name can have advanced
        # during create/edit, so a pre-call ls-remote alone is insufficient.
        identity = re.fullmatch(r"https://github\.com/" + re.escape(self.c.github_repo) + r"/pull/([0-9]+)", url)
        require(identity is not None, "Unrecognized PR URL")
        # The installed gh supports its REST client but not headRefOid in the
        # older `pr view --json` field set. This remains one read-only GET.
        endpoint = "repos/" + self.c.github_repo + "/pulls/" + identity.group(1)
        viewed = json.loads(self.query([self.c.gh, "api", endpoint]).stdout)
        require(viewed.get("html_url") == url and viewed.get("state") == "open" and viewed.get("head", {}).get("ref") == self.c.branch and viewed.get("base", {}).get("ref") == self.c.base and viewed.get("head", {}).get("sha") == self.state["publication_commit"], "Resulting PR does not point to the reviewed publication commit")
        self.guard(clean=True)
        require(self.remote_head() == self.state["publication_commit"], "Remote branch advanced during PR creation/edit")
        self.state.update(pr_url=url, pr_body_sha256=sha(body), pr_head_oid=viewed["head"]["sha"], pr_checked_utc=now())
        self.save()

    def run(self):
        with self.locked():
            try:
                if self.state.get("status") == "completed":
                    # Completion is a terminal checkpoint. A later human merge
                    # or branch deletion must not cause an automatic re-push.
                    self.guard(clean=True)
                    self.verify_manifest(self.c.repo / SITE / "manifest.json", exact=True)
                    return self.state
                self.guard()
                self.wait_f1()
                self.assess()
                self.study()
                self.guard()
                self.render()
                self.add_attestations()
                self.write_results()
                self.quality()
                self.add_attestations(qa=True)
                self.write_completion()
                self.commit()
                self.push()
                self.pull_request()
                if "error" in self.state:
                    self.state["last_recovered_error"] = self.state.pop("error")
                self.state.update(status="completed", completed_utc=self.state.get("completed_utc", now()))
                self.save()
                return self.state
            except BaseException as error:
                self.state.update(status="blocked", error=f"{type(error).__name__}: {error}", blocked_utc=now())
                self.save()
                self.event("blocked", error=self.state["error"])
                raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check-config", action="store_true", help="read-only source/build/launch checks; no pipeline execution")
    mode.add_argument("--status", action="store_true", help="read saved coordinator state only")
    args = parser.parse_args(argv)
    try:
        pipeline = Pipeline(Config(args.config))
        if args.status:
            print(json.dumps(pipeline.state, ensure_ascii=False, sort_keys=True))
            return 0
        if args.check_config:
            pipeline.guard()
            print(json.dumps({"status": "config_verified", "config_sha256": pipeline.c.digest, "source_head": pipeline.c.expected_head, "executed_revision": pipeline.build["revision"], "generated_allowlist": pipeline.c.generated}, ensure_ascii=False))
            return 0
        state = pipeline.run()
        print(json.dumps({"status": state["status"], "publication_commit": state.get("publication_commit"), "pr_url": state.get("pr_url"), "state": str(pipeline.state_path)}, ensure_ascii=False))
        return 0
    except (Blocked, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(json.dumps({"status": "blocked", "error": f"{type(error).__name__}: {error}"}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
