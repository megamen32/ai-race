#!/usr/bin/env python3
"""Verify preserved F1 evidence and, explicitly, permit exploratory scaling.

This program never runs the model or controls a process. Only --write-gate may
create a gate. The runner's legacy smoke_passed/f1_passed booleans mean that
reproducible measurements and invariants passed, permitting an exploratory map.
They NEVER certify numerical convergence, all approximations, or an H advantage.

Exit 0: a plan/status-ready response, a successful dry run, or a written gate;
inspect the mode. Exit 3: incomplete measurements. Exit 2: failed, corrupt,
inconsistent or unverifiable evidence. Existing unequal output files are never
overwritten. The frozen source snapshot and its running study are only read.
"""
from __future__ import annotations

import argparse
from collections import Counter
import gzip
import hashlib
import importlib
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

EXPECTED_CASES = 12
EXPECTED_JOBS = 46
EXPECTED_ROWS = 8640
EXPECTED_COMPARISONS = 664
SEED = 20261213041
OBJECTIVES = ("gdp", "race", "p5", "catastrophe")
SIGN_CHANGE_RULE = "opposite strict signs beyond epsilon=1e-10*max(1,abs(reference_score_a),abs(reference_score_b),abs(compared_score_a),abs(compared_score_b))"
PIN_FIELDS = ("binary_sha256", "engine_source_sha256", "engine_sources",
              "input_sha256", "physical_sha256", "rules_sha256",
              "audit_sources", "orchestrator_sha256", "source_base")
LIMITS = [
    "Point contrasts may change sign under finite refinement; these changes are reported first and are not, by themselves, implementation defects.",
    "This gate permits an exploratory map with saved error envelopes. It does not certify convergence or a regime winner.",
    "The small exact reference solves finite current node games, not a 60-year political Bellman problem or a full joint-child expectation oracle.",
    "Large-node comparisons are finite same-target refinements, not uniform bounds on remaining Shapley/coup/action-search error.",
    "The deep delivery-oracle comparison is partial: joint-child expectation and other structural valuation approximations remain unquantified.",
    "F1 contains independent-country cases only; it does not certify the world/hegemon approximation.",
    "P5 has 1.6 or 6.4 expected observations in its lower tail here, and adjusted bootstrap resolution is insufficient for certification.",
    "Coverage changes are numerical sensitivity experiments; correlation changes are model sensitivity, never an approximation-error allowance.",
    "Only the measured fixed policies and structures are covered. Main finalists require their own paired same-target error assessment.",
]
BOOLEAN_SEMANTICS = {
    "smoke_passed": "Source-matched complete F1 raw paths pass receipt, accounting, resource, all-actor race and observable checks; this permits exploratory execution only.",
    "f1_passed": "All 12 prescribed F1 measurement cases, 46 jobs and 8640 rows are reproducible; block/worker invariance passes. Permission to calculate an exploratory map, not universal scientific accuracy.",
}


class Blocked(ValueError):
    pass


class Pending(Blocked):
    pass


def require(condition, message):
    if not condition:
        raise Blocked(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False).encode()


def fingerprint(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def parse_json(payload):
    def invalid(value):
        raise Blocked(f"Non-finite JSON value: {value}")
    return json.loads(payload, object_pairs_hook=_unique_pairs,
                      parse_constant=invalid)


def read_json(path):
    return parse_json(Path(path).read_bytes())


def valid_sha(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def verify_hash(path, expected, description):
    require(valid_sha(expected), f"Missing/invalid {description} SHA-256")
    require(Path(path).is_file(), f"Missing {description}: {path}")
    actual = sha(path)
    require(actual == expected, f"Changed {description}: {path}")
    return actual


def inside(root, relative):
    value = Path(relative)
    require(not value.is_absolute() and ".." not in value.parts,
            f"Unsafe artifact-relative path: {relative}")
    destination = (root / value).resolve()
    require(destination.is_relative_to(root.resolve()), f"Artifact escapes snapshot: {relative}")
    return destination


def required_case_ids():
    result = []
    for measure in ("nominal", "ppp"):
        result += [f"F1-small-{measure}-USA-d1", f"F1-small-{measure}-USA-d2",
                   f"F1-large-{measure}-USA-d1", f"F1-large-{measure}-USA-d2-oracle",
                   f"F1-coverage-{measure}-USA-d1", f"F1-correlation-{measure}-USA-d1"]
    return result


def choose_epoch(root, explicit=None):
    if explicit is not None:
        epoch = Path(explicit).resolve()
        require(epoch.parent == (root / "epochs").resolve(), "Explicit epoch must belong to this F1 root")
        return epoch
    directories = sorted(p for p in (root / "epochs").glob("*") if p.is_dir())
    if not directories:
        raise Pending("No F1 epoch exists yet")
    require(len(directories) == 1, "Multiple F1 epochs: select --epoch explicitly")
    return directories[0]


def readiness(root, epoch):
    """Cheap readiness only. A ready response never authorizes model execution."""
    statuses = Counter()
    records = 0
    for directory in sorted((epoch / "jobs").glob("*")):
        if not directory.is_dir():
            continue
        path = directory / "receipt.json"
        if not path.exists():
            statuses["missing_receipt"] += 1
            continue
        receipt = read_json(path)
        status = receipt.get("status")
        require(status in ("prepared", "running", "interrupted", "completed", "failed"),
                f"Unknown job status at {path}")
        require(status != "failed", f"Failed F1 job preserved at {path}")
        statuses[status] += 1
        if status == "completed":
            records += receipt.get("records", 0)
    complete_path = epoch / "results/f1/complete.json"
    complete = read_json(complete_path) if complete_path.exists() else None
    ready = complete is not None
    if ready:
        require(complete.get("status") == "measurement_completed", "F1 marker does not attest measurement completion")
        require(statuses == {"completed": EXPECTED_JOBS}, "Completed F1 marker has missing, extra or unfinished jobs")
        require(records == EXPECTED_ROWS, "Completed F1 record count differs from the prescribed budget")
    return dict(mode="status", ready_for_assessment=ready, gate_issued=False,
                scientific_accuracy_certified=False, source_epoch=epoch.name,
                job_statuses=dict(statuses), completed_records=records,
                expected_cases=EXPECTED_CASES, expected_jobs=EXPECTED_JOBS,
                expected_records=EXPECTED_ROWS)


def verify_protocol(protocol, expected_cases):
    require(protocol.get("schema") == "recursive-f-independent-f1/1", "Unknown F1 protocol schema")
    for key, value in (("years", 60), ("seed", SEED), ("alpha", .05),
                       ("bootstrap_repetitions", 4000),
                       ("planned_objective_comparisons", EXPECTED_COMPARISONS)):
        require(protocol.get(key) == value, f"Prescribed F1 {key} changed")
    cases = protocol.get("cases", [])
    require(cases == expected_cases, "F1 arms, policies, controls or path budgets differ from the frozen prescribed manifest")
    require(len(cases) == EXPECTED_CASES and {c["id"] for c in cases} == set(required_case_ids()),
            "F1 must contain each of the 12 prescribed nominal/PPP cases exactly once")
    jobs = sum(len(c["arms"]) for c in cases)
    rows = sum(len(c["arms"]) * len(c["profiles"]) * c["paths"] for c in cases)
    require((jobs, rows) == (EXPECTED_JOBS, EXPECTED_ROWS), "Prescribed F1 totals are not 46 jobs / 8640 rows")


def import_snapshot(snapshot, pins, plan):
    """Only import already hash-verified audit/planning modules; never an engine."""
    audit_paths = {str(p.relative_to(snapshot)) for p in (snapshot / "audit").glob("*.py")}
    require(audit_paths == set(pins["audit_sources"]), "Frozen audit source inventory changed")
    require({"audit/audit_results.py", "audit/audit_statistics.py", "audit/audit_observables.py"}.issubset(audit_paths),
            "Required frozen audit sources are missing")
    for relative, expected in pins["audit_sources"].items():
        verify_hash(inside(snapshot, relative), expected, "frozen auditor source")
    verify_hash(snapshot / "scripts/run_study.py", pins["orchestrator_sha256"], "frozen orchestrator")
    harness_path = snapshot / "scripts/f1_audit.py"
    verify_hash(harness_path, plan["harness_sha256"], "frozen F1 harness")
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(snapshot / "scripts"), str(snapshot / "audit")]
    for name in ("run_study", "audit_statistics", "audit_observables", "audit_results"):
        previous = sys.modules.get(name)
        if previous is not None:
            require(Path(previous.__file__).resolve().is_relative_to(snapshot.resolve()),
                    f"A different {name} is already imported; use a fresh assessor process")
    audit = importlib.import_module("audit_results")
    module_spec = importlib.util.spec_from_file_location("_preserved_f1_harness", harness_path)
    harness = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(harness)
    return audit, harness, harness.runner


def snapshot_context(root, epoch, build_path, build_sha256):
    verify_hash(build_path, build_sha256, "trusted build receipt")
    build = read_json(build_path)
    revision = build.get("revision", "")
    require(isinstance(revision, str) and len(revision) == 40 and all(c in "0123456789abcdef" for c in revision),
            "Build must identify its exact Git commit")
    snapshot = build_path.parent.resolve()
    pins_path = epoch / "source_pins.json"
    pins = read_json(pins_path)
    plan_path = epoch / "plan.json"
    plan = read_json(plan_path)
    protocol_path = root / "f1_protocol.json"
    protocol = read_json(protocol_path)
    require(plan.get("protocol") == protocol, "Epoch plan and frozen F1 protocol differ")
    require(plan.get("epoch") == epoch.name, "Plan names another F1 epoch")
    require(plan.get("build_receipt_sha256") == build_sha256, "Plan uses another build receipt")
    for key in PIN_FIELDS:
        require(plan["source_pins"].get(key) == pins.get(key), f"Plan/source pins disagree: {key}")
    for key in ("binary_sha256", "engine_source_sha256", "input_sha256", "physical_sha256", "rules_sha256", "engine_sources"):
        require(build.get(key) == pins.get(key), f"Build/source pins disagree: {key}")
    engine_paths = {str(p.relative_to(snapshot)) for p in (snapshot / "engine").glob("*") if p.suffix in (".go", ".cpp", ".h")}
    require(engine_paths == set(pins["engine_sources"]), "Frozen engine source inventory changed")
    for relative, expected in pins["engine_sources"].items():
        verify_hash(inside(snapshot, relative), expected, "frozen engine source")
    require(fingerprint(pins["engine_sources"]) == pins["engine_source_sha256"], "Engine source-map hash mismatch")
    verify_hash(snapshot / "recursive-f", pins["binary_sha256"], "frozen binary")
    for name, field in (("empirical.json", "input_sha256"), ("physical_reference.json", "physical_sha256"), ("rules.json", "rules_sha256")):
        verify_hash(snapshot / "inputs" / name, pins[field], "frozen input")
    audit, harness, runner = import_snapshot(snapshot, pins, plan)
    args = SimpleNamespace(suite=None, measure=["nominal", "ppp"], only_case=[], workers=30,
                           small_paths=32, large_paths=128, nonlinear_paths=32, noise_paths=32)
    verify_protocol(protocol, harness.manifest_cases(args))
    require(harness.f1_epoch_id(pins, plan["harness_sha256"], protocol) == epoch.name,
            "F1 epoch fingerprint does not match scientific pins/protocol")
    require(plan.get("jobs") == EXPECTED_JOBS and plan.get("trajectory_evaluations") == EXPECTED_ROWS,
            "F1 plan totals changed")
    return dict(build=build, pins=pins, plan=plan, protocol=protocol, snapshot=snapshot,
                audit=audit, harness=harness, runner=runner,
                catalog=read_json(snapshot / "inputs/rules.json"),
                initial_hashes={str(p): sha(p) for p in (build_path, pins_path, plan_path, protocol_path)})


def verify_job(epoch, item, arm, context):
    runner, protocol, pins = context["runner"], context["protocol"], context["pins"]
    setting = item["arms"][arm]
    case = dict(item["case"], **setting["changes"])
    profiles = runner.profiles_unique(item["profiles"])
    semantic = dict(stage="f1", case=case, profiles=profiles, paths=item["paths"], years=60,
                    split="f1_" + arm, seed=SEED, workers=setting["workers"],
                    execution_epoch=epoch.name,
                    context=dict(protocol_sha256=fingerprint(protocol), arm=arm))
    identity = "f1-" + item["id"] + "-" + arm + "-" + fingerprint(semantic)[:20]
    directory = inside(epoch / "jobs", identity)
    receipt_path = directory / "receipt.json"
    receipt = read_json(receipt_path)
    require(receipt.get("status") == "completed" and receipt.get("id") == identity,
            f"Job is not completed under its prescribed identity: {identity}")
    require(receipt.get("semantic") == semantic, f"Job semantic receipt changed: {identity}")
    require(receipt.get("schema") == "recursive-f-study-v1", f"Unknown job receipt schema: {identity}")
    for key in PIN_FIELDS:
        require(receipt["source_pins"].get(key) == pins.get(key), f"Job uses another {key}: {identity}")
    attempt = receipt.get("attempt")
    require(type(attempt) is int and attempt >= 1, f"Invalid attempt: {identity}")
    spec_path = directory / f"job.attempt{attempt}.json"
    verify_hash(spec_path, receipt.get("job_sha256"), "sealed job specification")
    spec = read_json(spec_path)
    raw_path = directory / f"raw.attempt{attempt}.ndjson"
    require(Path(spec["output"]).resolve() == raw_path.resolve(), f"Job output points elsewhere: {identity}")
    require(Path(spec["data"]).resolve() == (context["snapshot"] / "inputs/empirical.json").resolve(), "Job input path differs from frozen snapshot")
    require(Path(spec["physical"]).resolve() == (context["snapshot"] / "inputs/physical_reference.json").resolve(), "Job physical path differs from frozen snapshot")
    er_path = Path(str(raw_path) + ".receipt.json")
    verify_hash(er_path, receipt.get("engine_receipt_sha256"), "engine receipt")
    er = read_json(er_path)
    require(er == receipt.get("engine_receipt"), f"Embedded engine receipt differs: {identity}")
    for field in ("case", "profiles", "paths", "years", "seed", "split", "workers"):
        require(spec.get(field) == semantic[field] == er.get(field), f"Engine/job {field} mismatch: {identity}")
    require(er.get("revision") == context["build"]["revision"], f"Engine revision differs: {identity}")
    require(er.get("observables_schema") == "course-r-v1", f"Missing new observable schema: {identity}")
    require(er.get("country_order") == list(runner.COUNTRIES), f"Country order changed: {identity}")
    for field in ("input_sha256", "physical_sha256"):
        require(er.get(field) == pins[field], f"Engine {field} differs: {identity}")
    for name, expected in (("mass", 1e-10), ("ledger", 1e-8), ("chip", 1e-7)):
        require(er.get("tolerances", {}).get(name) == expected, f"Invariant tolerance changed: {identity}")
    gzip_path = inside(directory, receipt["raw_gzip"])
    require(gzip_path == Path(str(raw_path) + ".gz"), f"Unexpected raw archive name: {identity}")
    verify_hash(gzip_path, receipt.get("raw_gzip_sha256"), "sealed raw gzip")
    payload = gzip.decompress(gzip_path.read_bytes())
    raw_sha = hashlib.sha256(payload).hexdigest()
    require(raw_sha == receipt.get("raw_sha256") == er.get("output_sha256"), f"Uncompressed raw hash mismatch: {identity}")
    rows = [parse_json(line) for line in payload.splitlines() if line.strip()]
    expected_count = item["paths"] * len(profiles)
    require(len(rows) == expected_count == receipt.get("records") == er.get("records"), f"Record count mismatch: {identity}")
    expected_keys = {(p["id"], SEED, path) for p in profiles for path in range(item["paths"])}
    actual_keys = {(r["profile_id"], r["seed"], r["path"]) for r in rows}
    require(actual_keys == expected_keys and len(actual_keys) == len(rows), f"Missing/duplicate paired paths: {identity}")
    rule_vectors = {p["id"]: p["rule_ids"] for p in profiles}
    for row in rows:
        require(row["case_id"] == item["id"] and row["split"] == semantic["split"] and row["focal"] == "USA" and row.get("years") == 60,
                f"Raw case/split/focal/horizon changed: {identity}")
        require(row["rule_ids"] == rule_vectors[row["profile_id"]], f"Policy changed within raw: {identity}")
        require(row.get("unfunded_project_commits") == 0, f"Unfunded commitment invariant failed: {identity}")
        require(row.get("parent_refund_deviation") == 0, f"Parent refund invariant failed: {identity}")
        if case["trace_state_digest"]:
            require(valid_sha(row.get("state_digest")), f"Missing full state digest: {identity}")
    checked = context["audit"].analyze_records(rows, receipt=er, rule_catalog=context["catalog"], years=60)
    summary_path = epoch / "results/f1" / item["id"] / (arm + "-summary.json")
    saved = read_json(summary_path)
    for key in checked:
        if key != "runtime":
            require(saved.get(key) == checked[key], f"Saved summary differs from raw recomputation ({key}): {identity}")
    resources_path = directory / f"resources.attempt{attempt}.json"
    resources = read_json(resources_path)
    require(resources == receipt.get("resources"), f"Resource receipt changed: {identity}")
    for key in ("peak_rss_kb", "user_seconds", "system_seconds", "elapsed_seconds"):
        require(type(resources.get(key)) in (int, float) and math.isfinite(resources[key]) and resources[key] >= 0,
                f"Missing runtime/memory measurement: {identity}")
    require(resources["peak_rss_kb"] > 0, f"Missing peak RSS: {identity}")
    diagnostic_fields = ("max_mass_error", "max_ledger_error", "max_chip_excess", "parent_refund_deviation", "unfunded_project_commits")
    report = dict(job_id=identity, arm=arm, attempt=attempt, records=len(rows), receipt_sha256=sha(receipt_path),
                  job_sha256=receipt["job_sha256"], engine_receipt_sha256=receipt["engine_receipt_sha256"],
                  raw_sha256=raw_sha, raw_gzip_sha256=receipt["raw_gzip_sha256"],
                  summary_sha256=sha(summary_path), resources_sha256=sha(resources_path), resources=resources,
                  maxima={key: max(abs(r[key]) for r in rows) for key in diagnostic_fields})
    scores = {s["profile_id"]: s["objective_scores"] for s in checked["summaries"]}
    return rows, scores, report


def point_sign_flips(case_id, pair, reference_scores, approximate_scores, sensitivity=False):
    results = []
    profiles = sorted(reference_scores)
    for index, first in enumerate(profiles):
        for second in profiles[index + 1:]:
            for objective in OBJECTIVES:
                before = reference_scores[first][objective] - reference_scores[second][objective]
                after = approximate_scores[first][objective] - approximate_scores[second][objective]
                scale = max(1., abs(reference_scores[first][objective]), abs(reference_scores[second][objective]),
                            abs(approximate_scores[first][objective]), abs(approximate_scores[second][objective]))
                epsilon = 1e-10 * scale
                if (before > epsilon and after < -epsilon) or (before < -epsilon and after > epsilon):
                    results.append(dict(case_id=case_id, pair=pair, policy_a=first, policy_b=second,
                        objective=objective, reference_contrast=before, compared_contrast=after,
                        tie_epsilon=epsilon, sign_change_rule=SIGN_CHANGE_RULE,
                        scope="model sensitivity" if sensitivity else "finite numerical refinement",
                        interpretation="descriptive point sign change; no inferred winner or implementation defect"))
    return results


def verify_case(epoch, item, expected_evidence_hash, context):
    path = epoch / "results/f1" / item["id"] / "evidence.json"
    verify_hash(path, expected_evidence_hash, "completed F1 case evidence")
    saved = read_json(path)
    for key, value in (("case_id", item["id"]), ("kind", item["kind"]), ("error_scope", item["error_scope"]),
                       ("source_epoch", epoch.name), ("source_revision", context["build"]["revision"]),
                       ("measured_paths_per_profile", item["paths"]), ("completed", True),
                       ("automatic_scientific_gate", False)):
        require(saved.get(key) == value, f"F1 case {key} mismatch: {item['id']}")
    raw, scores, jobs = {}, {}, {}
    for arm in item["arms"]:
        raw[arm], scores[arm], jobs[arm] = verify_job(epoch, item, arm, context)
    require(saved.get("jobs") == {arm: report["job_id"] for arm, report in jobs.items()}, "Case job mapping changed")
    require(saved.get("resources") == {arm: report["resources"] for arm, report in jobs.items()}, "Case resource mapping changed")
    require(saved.get("state_digest_present") == all("state_digest" in r for rows in raw.values() for r in rows), "Case digest-presence flag changed")
    comparisons, invariance, flips = {}, {}, []
    envelopes = []
    audit, runner = context["audit"], context["runner"]
    for reference, approximate in item["pairs"]:
        label = reference + "--" + approximate
        if item["kind"] == "model_sensitivity":
            a, r = runner.group_rows(raw[approximate]), runner.group_rows(raw[reference])
            comparisons[label] = dict(scope="modeled-correlation sensitivity, not numerical error", profiles={
                profile: {goal: audit.compare_records(a[profile], r[profile], objective=goal,
                    alpha=.05 / (len(item["profiles"]) * len(item["pairs"]) * 4), bootstrap_repetitions=4000)
                    for goal in OBJECTIVES} for profile in r})
        else:
            comparison = audit.compare_approximations(raw[reference], raw[approximate], years=60,
                alpha=.05, planned_comparisons=EXPECTED_COMPARISONS, bootstrap_repetitions=4000)
            comparison["error_scope"] = item["error_scope"]
            comparisons[label] = comparison
            for contrast in comparison["contrasts"]:
                envelopes.append(dict(pair=label, policy_a=contrast["a"], policy_b=contrast["b"],
                    point_absolute_errors=contrast["contrast_absolute_errors"], intervals=contrast["contrast_error_intervals"]))
        if approximate in ("block64", "worker_replay"):
            check = context["harness"].semantic_record_differences(raw[reference], raw[approximate])
            require(check["exact_output_agreement"], f"Actual block/worker invariance defect: {item['id']} {label}")
            invariance[label] = check
        flips += point_sign_flips(item["id"], label, scores[reference], scores[approximate], item["kind"] == "model_sensitivity")
    require(saved.get("comparison_reports") == comparisons, f"Saved contrasts/intervals differ from raw recomputation: {item['id']}")
    require(saved.get("deterministic_checks") == invariance, f"Saved deterministic checks differ from raw: {item['id']}")
    return dict(case_id=item["id"], evidence_sha256=expected_evidence_hash, kind=item["kind"],
                error_scope=item["error_scope"], jobs=jobs, deterministic_checks=invariance,
                sign_flips=flips, measured_error_envelopes=envelopes,
                profile_point_scores=scores)


def recheck_completed_artifacts(epoch, cases):
    """Detect mutation of any already-checked completed artifact before a gate."""
    for case in cases:
        case_dir = epoch / "results/f1" / case["case_id"]
        verify_hash(case_dir / "evidence.json", case["evidence_sha256"], "final case evidence recheck")
        for arm, job in case["jobs"].items():
            directory = inside(epoch / "jobs", job["job_id"])
            attempt = job["attempt"]
            for name, field in (("receipt.json", "receipt_sha256"),
                    (f"job.attempt{attempt}.json", "job_sha256"),
                    (f"raw.attempt{attempt}.ndjson.receipt.json", "engine_receipt_sha256"),
                    (f"raw.attempt{attempt}.ndjson.gz", "raw_gzip_sha256"),
                    (f"resources.attempt{attempt}.json", "resources_sha256")):
                verify_hash(directory / name, job[field], "final completed-artifact recheck")
            verify_hash(case_dir / (arm + "-summary.json"), job["summary_sha256"], "final arm summary recheck")


def recheck_snapshot(context):
    snapshot, pins = context["snapshot"], context["pins"]
    for inventory in ("engine_sources", "audit_sources"):
        for relative, expected in pins[inventory].items():
            verify_hash(inside(snapshot, relative), expected, "final source recheck")
    for relative, expected in (("recursive-f", pins["binary_sha256"]),
            ("scripts/run_study.py", pins["orchestrator_sha256"]),
            ("scripts/f1_audit.py", context["plan"]["harness_sha256"]),
            ("inputs/empirical.json", pins["input_sha256"]),
            ("inputs/physical_reference.json", pins["physical_sha256"]),
            ("inputs/rules.json", pins["rules_sha256"])):
        verify_hash(snapshot / relative, expected, "final source/input/binary recheck")


def assess(root, epoch, build_path, build_sha256):
    state = readiness(root, epoch)
    if not state["ready_for_assessment"]:
        raise Pending("Prescribed F1 measurements are still incomplete; no gate issued")
    context = snapshot_context(root, epoch, build_path, build_sha256)
    marker_path = epoch / "results/f1/complete.json"
    marker_hash = sha(marker_path)
    marker = read_json(marker_path)
    require(marker.get("source_epoch") == epoch.name and marker.get("source_revision") == context["build"]["revision"], "Completion marker source mismatch")
    require(marker.get("f1_passed_not_automatically_issued") is True, "Completion marker improperly claims an automatic scientific pass")
    listed = marker.get("cases", [])
    require(len(listed) == EXPECTED_CASES and len({c["case_id"] for c in listed}) == EXPECTED_CASES,
            "Completion marker has missing/duplicate cases")
    hashes = {c["case_id"]: c["evidence_sha256"] for c in listed}
    require(set(hashes) == set(required_case_ids()), "Completion marker case scope differs from prescribed F1")
    cases = [verify_case(epoch, item, hashes[item["id"]], context) for item in context["protocol"]["cases"]]
    job_ids = {j["job_id"] for c in cases for j in c["jobs"].values()}
    actual_directories = {p.name for p in (epoch / "jobs").iterdir() if p.is_dir()}
    require(job_ids == actual_directories and len(job_ids) == EXPECTED_JOBS, "Unexpected/missing F1 job directory")
    count = sum(j["records"] for c in cases for j in c["jobs"].values())
    require(count == EXPECTED_ROWS, "Validated raw total differs from prescribed F1")
    for path, digest in context["initial_hashes"].items():
        verify_hash(path, digest, "assessment source anchor")
    verify_hash(marker_path, marker_hash, "completion marker")
    recheck_completed_artifacts(epoch, cases)
    recheck_snapshot(context)
    flips = [flip for case in cases for flip in case["sign_flips"]]
    numerical_flips = [flip for flip in flips if flip["scope"] == "finite numerical refinement"]
    model_flips = [flip for flip in flips if flip["scope"] == "model sensitivity"]
    headline = ("Exploratory scaling only; finite-refinement sign changes remain" if numerical_flips else
                "Exploratory scaling only; model-sensitivity sign changes remain" if model_flips else
                "Exploratory scaling only; convergence remains unproven")
    return dict(schema="recursive-f-independent-completion-assessment/1",
        headline=headline, sign_flips=flips, numerical_sign_flips=numerical_flips,
        model_sensitivity_sign_flips=model_flips,
        sign_change_counts=dict(numerical_refinement=len(numerical_flips), model_sensitivity=len(model_flips), total=len(flips)),
        sign_change_rule=SIGN_CHANGE_RULE, numerical_scope_limits=LIMITS,
        assessment_status="verified_measurements_for_exploration", global_convergence_certified=False,
        H_advantage_certified=False, source_revision=context["build"]["revision"], source_epoch=epoch.name,
        f1_root=str(root), epoch=str(epoch), build_receipt=str(build_path), build_receipt_sha256=build_sha256,
        source_pins_sha256=sha(epoch / "source_pins.json"), protocol_sha256=sha(root / "f1_protocol.json"),
        completion_marker=str(marker_path), completion_marker_sha256=marker_hash,
        binary_sha256=context["pins"]["binary_sha256"], input_sha256=context["pins"]["input_sha256"],
        physical_sha256=context["pins"]["physical_sha256"], engine_source_sha256=context["pins"]["engine_source_sha256"],
        validated_cases=len(cases), validated_jobs=len(job_ids), validated_records=count,
        planned_objective_comparisons=EXPECTED_COMPARISONS, deterministic_replay_checks=sum(len(c["deterministic_checks"]) for c in cases),
        boolean_semantics=BOOLEAN_SEMANTICS, cases=cases,
        assessor_sha256=sha(__file__))


def gate_document(report, report_path, report_sha256):
    require(report.get("assessment_status") == "verified_measurements_for_exploration", "Only a complete verified assessment may issue a gate")
    require((report.get("validated_cases"), report.get("validated_jobs"), report.get("validated_records")) ==
            (EXPECTED_CASES, EXPECTED_JOBS, EXPECTED_ROWS), "Cannot issue gate for partial coverage")
    require(report.get("deterministic_replay_checks") == 8, "Both block and worker invariance checks are required for all four small cases")
    require(report.get("global_convergence_certified") is False and report.get("H_advantage_certified") is False,
            "Exploratory gate may not certify convergence or H")
    require(valid_sha(report_sha256), "Assessment SHA required")
    first = next(c for c in report["cases"] if c["case_id"] == "F1-small-nominal-USA-d1")
    return dict(schema="recursive-f-exploratory-gate/1", gate_kind="exploratory_scaling_only",
        headline=report["headline"], sign_flips=report["sign_flips"], numerical_scope_limits=report["numerical_scope_limits"],
        numerical_sign_flips=report["numerical_sign_flips"], model_sensitivity_sign_flips=report["model_sensitivity_sign_flips"],
        sign_change_counts=report["sign_change_counts"], sign_change_rule=SIGN_CHANGE_RULE,
        smoke_passed=True, f1_passed=True, boolean_semantics=BOOLEAN_SEMANTICS,
        global_convergence_certified=False, H_advantage_certified=False,
        source_revision=report["source_revision"], source_epoch=report["source_epoch"],
        build_receipt_sha256=report["build_receipt_sha256"],
        **{key: report[key] for key in ("binary_sha256", "input_sha256", "physical_sha256", "engine_source_sha256")},
        smoke_evidence=dict(case_id=first["case_id"], evidence_sha256=first["evidence_sha256"],
                            scope="source-matched completed small-node raw/invariant checks"),
        f1_evidence=dict(completion_marker=report["completion_marker"], completion_marker_sha256=report["completion_marker_sha256"],
                         assessment=str(report_path), assessment_sha256=report_sha256,
                         cases=EXPECTED_CASES, jobs=EXPECTED_JOBS, records=EXPECTED_ROWS),
        assessment_sha256=report_sha256, assessor_sha256=report["assessor_sha256"],
        required_main_reporting="Keep uncertainty/error scope per comparison; no H winner without its separate preselected-final and same-target error criteria. This gate itself supports none.")


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def write_new_or_equal(path, value):
    path = Path(path)
    # Keep the headline/sign-change warnings before the detailed measurements.
    payload = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False).encode() + b"\n"
    if path.exists():
        require(read_json(path) == value, f"Refusing to overwrite a different preserved output: {path}")
        sync_directory(path.parent)
        return sha(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".assess-f1-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)  # Atomic, exclusive publication: no overwrite.
        except FileExistsError:
            require(read_json(path) == value, f"Another writer published a different output: {path}")
        sync_directory(path.parent)
    finally:
        os.unlink(temporary)
    return sha(path)


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--f1-root", type=Path, required=True)
    p.add_argument("--epoch", type=Path)
    p.add_argument("--build-receipt", type=Path, required=True)
    p.add_argument("--build-sha256", required=True, help="Trusted build-receipt SHA from the reviewed launch")
    p.add_argument("--output", type=Path, help="Scoped gate output, only written with --write-gate")
    p.add_argument("--report", type=Path, help="Full assessment; default <output>.assessment.json")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--write-gate", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--status", action="store_true")
    mode.add_argument("--plan", action="store_true")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        root, build_path = args.f1_root.resolve(), args.build_receipt.resolve()
        verify_hash(build_path, args.build_sha256, "trusted build receipt")
        if args.plan:
            print(json.dumps(dict(mode="plan", gate_issued=False, required_cases=required_case_ids(),
                jobs=EXPECTED_JOBS, records=EXPECTED_ROWS, boolean_semantics=BOOLEAN_SEMANTICS,
                global_convergence_certified=False, numerical_scope_limits=LIMITS), ensure_ascii=False))
            return 0
        epoch = choose_epoch(root, args.epoch)
        if args.status:
            result = readiness(root, epoch)
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result["ready_for_assessment"] else 3
        if args.write_gate:
            require(args.output is not None, "--write-gate requires --output")
        report = assess(root, epoch, build_path, args.build_sha256)
        result = dict(mode="write-gate" if args.write_gate else "dry-run", gate_issued=False,
                      assessment_status=report["assessment_status"], sign_flips=report["sign_flips"],
                      global_convergence_certified=False, H_advantage_certified=False,
                      validated_cases=EXPECTED_CASES, validated_jobs=EXPECTED_JOBS, validated_records=EXPECTED_ROWS)
        if args.write_gate:
            report_path = (args.report or Path(str(args.output) + ".assessment.json")).resolve()
            require(report_path != args.output.resolve(), "Gate and assessment need distinct files")
            require(not report_path.is_relative_to(build_path.parent) and not args.output.resolve().is_relative_to(build_path.parent),
                    "Assessment outputs must stay outside the frozen source snapshot")
            report_sha = write_new_or_equal(report_path, report)
            gate = gate_document(report, report_path, report_sha)
            gate_sha = write_new_or_equal(args.output.resolve(), gate)
            result.update(gate_issued=True, gate=str(args.output.resolve()), gate_sha256=gate_sha,
                          assessment=str(report_path), assessment_sha256=report_sha)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    except Pending as error:
        print(json.dumps(dict(status="pending", gate_issued=False, reason=str(error)), ensure_ascii=False))
        return 3
    except Exception as error:
        print(json.dumps(dict(status="blocked", gate_issued=False, reason=str(error), error_type=type(error).__name__), ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
