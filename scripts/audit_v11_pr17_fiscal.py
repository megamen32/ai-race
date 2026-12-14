#!/usr/bin/env python3
"""Audit preserved PR17 evidence and the amended domestic funding boundary.

No policy search, resampling, or v10-versus-v11 political comparison occurs here.
The saved C++ trace is the independent expected value for the funding comparison.
The optional C++ replay additionally checks that actual archived paths are
reproducible, including all trace columns and saved focal metrics. Native Go
physical-step parity has its own immutable pre-amendment fixtures and is not
inferred from this narrower boundary comparison.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FISCAL_RULE = "domestic_senior_cash_arrears_v1"
FAMILIES = ("D", "T", "H")
FUNDING_FIELDS = (
    "gross_output", "ordinary_investment", "base_budget", "LD_before",
    "new_domestic_credit", "domestic_service", "net_budget", "LD_after",
)
REQUIRED_FIELDS = FUNDING_FIELDS + ("LE_before", "LE_after", "new_external_credit", "external_service")
ERROR_PATTERN = re.compile(
    r"negative.?fund|negative.?net.?budget|state/accounting invariant failed|ArithmeticError|Traceback",
    re.IGNORECASE,
)
DEFAULT_REPLAY_CASES = tuple(f"n{n}-p0.5-k2-eta0.1-institutional" for n in (2, 4, 20))


def load(path):
    return json.loads(Path(path).read_text())


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                                    allow_nan=False) + "\n")
    temporary.replace(path)


def safe_output(out, sources):
    out = Path(out).resolve()
    for source in sources:
        source = Path(source).resolve()
        if out == source or source in out.parents:
            raise ValueError(f"Audit output must not modify an input archive: {out}")
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"Use a new empty audit directory: {out}")
    return out


def bit_difference(actual, expected):
    a, b = np.asarray(actual), np.asarray(expected)
    if a.shape != b.shape or a.dtype != np.dtype("float64") or b.dtype != np.dtype("float64"):
        raise ValueError("Bit comparison requires matching float64 arrays")
    positions = np.argwhere(a.view(np.uint64) != b.view(np.uint64))
    first = None
    if len(positions):
        index = tuple(int(i) for i in positions[0])
        first = dict(index=list(index), actual=float(a[index]), expected=float(b[index]),
                     actual_bits=f"{int(a.view(np.uint64)[index]):016x}",
                     expected_bits=f"{int(b.view(np.uint64)[index]):016x}")
    return dict(compared=int(a.size), different=int(len(positions)), first=first)


def validate_trace(trace, fields, protocol, rule_id, selected_id):
    fields = [str(x) for x in fields]
    if len(set(fields)) != len(fields) or not set(REQUIRED_FIELDS) <= set(fields):
        raise ValueError("Missing or duplicate archived fiscal trace fields")
    expected_shape = (protocol["trace_paths"], protocol["config"]["years"], 3, len(fields))
    if trace.shape != expected_shape or trace.dtype != np.dtype("float64"):
        raise ValueError(f"Unexpected archived trace shape/type: {trace.shape}, {trace.dtype}")
    if not np.isfinite(trace).all():
        raise ValueError("Nonfinite archived trace")
    if int(rule_id) != int(selected_id):
        raise ValueError("Archived trace is not the selected GDP policy")
    return {name: index for index, name in enumerate(fields)}


def initial_country_families(focal, reference):
    if focal not in FAMILIES or reference not in FAMILIES:
        raise ValueError("Unknown assigned policy family")
    return focal, reference, reference


def summarize_budget(budget):
    negative, material = budget < 0, budget < -1e-8
    return dict(country_years=int(budget.size), negative=int(negative.sum()),
                below_legacy_width_guard=int(material.sum()),
                path_country_any_negative=int(negative.any(axis=1).sum()),
                profile_paths_any_negative=int(negative.any(axis=(1, 2)).sum()),
                minimum=float(budget.min()))


def scan_attempts(roots):
    logs, uncompleted, json_statuses, seen = [], [], [], set()
    for root in sorted({Path(x).resolve() for x in roots}):
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path in seen:
                continue
            seen.add(path)
            if path.suffix in (".log", ".txt", ".err", ".out") or path.name.startswith("stderr"):
                lines = path.read_text(errors="replace").splitlines()
                matches = [dict(line=i, text=line[:1000]) for i, line in enumerate(lines, 1)
                           if ERROR_PATTERN.search(line)]
                logs.append(dict(path=str(path), sha256=sha(path), lines=len(lines),
                                 error_matches=matches))
            if path.name == "protocol.json" and path.parent.parent.name in ("cases", "audit"):
                if not (path.parent / "completed.json").exists():
                    uncompleted.append(str(path.parent))
            if path.suffix == ".json" and path.name in ("progress.json", "partial.json", "audit.json", "completed.json"):
                data = load(path)
                # These are retained observations, not a complete job scheduler history.
                failures = {k: v for k, v in data.items()
                            if k in ("error", "exception", "failed", "failure", "status")}
                if failures:
                    json_statuses.append(dict(path=str(path), sha256=sha(path), observed=failures))
    return dict(logs=logs, missing_case_completion=uncompleted, observed_json_statuses=json_statuses,
                log_error_matches=sum(len(item["error_matches"]) for item in logs),
                scope="Retained files only; deleted, unlogged or inaccessible attempts cannot be ruled out.")


def legacy_guards():
    entries = []
    for relative, expression in (
            ("versions/v10_width/kernel.cpp", "r.B[j]<-1e-8"),
            ("solvers/project_kernel.cpp", "r.B[j]<-1e-9"),
            ("versions/v10_width/engine.py", "raise ArithmeticError")):
        path = ROOT / relative
        lines = [dict(line=i, text=line.strip()) for i, line in enumerate(path.read_text().splitlines(), 1)
                 if expression in line]
        if not lines:
            raise ValueError(f"Expected historical rejection guard missing: {relative}")
        entries.append(dict(source=relative, sha256=sha(path), matches=lines))
    return dict(guards=entries,
                interpretation="These original guards abort an evaluation; they do not pay deficits or create arrears.")


def inherited_rates(economic):
    """The unchanged v7/PR17 debt-cap expression, verified against replay constants."""
    return (float(economic["rd"]), float(economic["amort"]),
            min(.10, .8 * economic["fund"] / (economic["amort"] + max(economic["rd"], economic["re"]))))


def funding_rows(trace, index, rates):
    # This is data extraction only: expected S, B and L' are saved C++ outputs,
    # never recomputed by Python or by the function under test.
    flat = trace.reshape(-1, trace.shape[-1])
    rows = np.empty((len(flat), 11), dtype="<f8")
    for column, field in enumerate(FUNDING_FIELDS[:5]):
        rows[:, column] = flat[:, index[field]]
    rows[:, 5:8] = rates
    for column, field in enumerate(FUNDING_FIELDS[5:], 8):
        rows[:, column] = flat[:, index[field]]
    return rows


def scan_pilot(pilot, row_sink=None):
    pilot = Path(pilot)
    manifest = load(pilot / "manifest.json")
    cases = manifest["cases"]
    if len({c["id"] for c in cases}) != len(cases):
        raise ValueError("Duplicate pilot case identity")
    expected_dirs = {c["id"] for c in cases}
    actual_dirs = {p.name for p in (pilot / "cases").iterdir() if p.is_dir()}
    if expected_dirs != actual_dirs:
        raise ValueError("Pilot directories differ from its frozen manifest")
    files, evidence, profiles, initial = {}, [], {}, {}
    total_rows, seed = 0, None
    max_external = 0.
    for case in sorted(cases, key=lambda x: x["id"]):
        directory = pilot / "cases" / case["id"]
        protocol, selection, result, completed = [load(directory / name) for name in
            ("protocol.json", "selection.json", "result.json", "completed.json")]
        if completed.get("status") != "completed" or not selection.get("selection_frozen"):
            raise ValueError(f"Incomplete/unfrozen pilot evidence: {directory}")
        if protocol["config"] != case["config"] or protocol["autonomy_mode"] != case["autonomy_mode"]:
            raise ValueError(f"Pilot case differs from manifest: {directory}")
        if result["config"] != protocol["config"] or selection["seeds"] != protocol["seeds"]:
            raise ValueError(f"Pilot source configuration/seed mismatch: {directory}")
        current_seed = int(protocol["seeds"]["final"])
        if not 0 <= current_seed < 2**64 or (seed is not None and seed != current_seed):
            raise ValueError("Pilot final seed mismatch")
        seed = current_seed
        for name in ("protocol.json", "selection.json", "result.json", "completed.json", "final-paths.npz"):
            files[str(directory / name)] = sha(directory / name)
        if files[str(directory / "final-paths.npz")] != result["final_sha256"]:
            raise ValueError(f"Archived final checksum mismatch: {directory}")
        with np.load(directory / "final-paths.npz", allow_pickle=False) as final:
            if int(final["seed"]) != seed or not np.isfinite(final["focal"]).all():
                raise ValueError(f"Invalid final seed or metrics: {directory}")
            final_ids = {int(x) for x in final["ids"]}
        rates = inherited_rates(result["manifest"]["economic_config"])
        for family in FAMILIES:
            path = directory / f"trace-{family}.npz"
            selected = selection["selected"]["gdp"][family]
            if selected["rule"]["family"] != family or int(selected["id"]) not in final_ids:
                raise ValueError("Saved GDP selection family/id mismatch")
            with np.load(path, allow_pickle=False) as saved:
                trace = saved["trace"]
                index = validate_trace(trace, saved["fields"], protocol, saved["rule_id"], selected["id"])
            external = max(float(np.max(np.abs(trace[..., index[name]])))
                           for name in ("LE_before", "LE_after", "new_external_credit", "external_service"))
            max_external = max(max_external, external)
            if row_sink is not None and external != 0:
                raise ValueError("Domestic-only parity cannot silently absorb external debt/credit")
            budget = trace[..., index["net_budget"]]
            counts = summarize_budget(budget)
            where = tuple(int(i) for i in np.unravel_index(int(budget.argmin()), budget.shape))
            item = dict(case=case["id"], focal_profile_family=family,
                        assigned_country_families=initial_country_families(family, selection["reference"]["family"]),
                        rule_id=int(selected["id"]), rule=selected["rule"],
                        trace_path=str(path), trace_sha256=sha(path), shape=list(trace.shape),
                        final_seed=str(seed), paths=int(trace.shape[0]),
                        row_offset=total_rows, country_years=counts["country_years"],
                        budget=counts, minimum_location=dict(path=where[0], year_index=where[1], country=where[2]),
                        rates=dict(zip(("interest", "amortization", "debt_cap_ratio"), rates)))
            evidence.append(item)
            group = profiles.setdefault(family, Counter())
            for name in ("country_years", "negative", "below_legacy_width_guard", "path_country_any_negative", "profile_paths_any_negative"):
                group[name] += counts[name]
            group["trace_files"] += 1
            group["profile_paths"] += trace.shape[0]
            for country, assigned in enumerate(item["assigned_country_families"]):
                group = initial.setdefault(assigned, Counter())
                b = budget[:, :, country]
                group["country_years"] += int(b.size)
                group["negative"] += int((b < 0).sum())
                group["country_paths"] += len(b)
                group["country_paths_any_negative"] += int((b < 0).any(axis=1).sum())
            if row_sink is not None:
                row_sink(funding_rows(trace, index, rates))
            total_rows += counts["country_years"]
    minimum = min(evidence, key=lambda item: item["budget"]["minimum"])
    return dict(schema="ai-race-pr17-archived-fiscal-audit/1", source=str(pilot.resolve()),
                manifest_sha256=sha(pilot / "manifest.json"), manifest_git_head=manifest.get("git_head"),
                final_seed=str(seed), cases=len(cases), trace_files=len(evidence),
                country_years=total_rows, max_absolute_external_debt_or_flow=max_external,
                focal_profile_groups=profiles, initial_assigned_country_groups=initial,
                minimum=dict(case=minimum["case"], focal_profile_family=minimum["focal_profile_family"],
                             value=minimum["budget"]["minimum"], **minimum["minimum_location"]),
                input_sha256=files, traces=evidence,
                scope="Direct annual scan of saved trace prefixes; current effective political classes are not inferred from initial labels.")


GO_AUDIT_MAIN = r'''
package main
import("bufio";"encoding/binary";"encoding/json";"fmt";"io";"math";"os")
func main(){
 reader:=bufio.NewReaderSize(os.Stdin,1<<20)
 counts:=map[string]uint64{}
 first:=[]map[string]interface{}{}
 record:=func(row uint64,field string,actual,expected float64){
  counts[field+"_different_bits"]++
  if len(first)<12 {first=append(first,map[string]interface{}{"row":row,"field":field,"actual":actual,"expected":expected,"actual_bits":fmt.Sprintf("%016x",math.Float64bits(actual)),"expected_bits":fmt.Sprintf("%016x",math.Float64bits(expected))})}
 }
 var raw [88]byte
 for {
  _,err:=io.ReadFull(reader,raw[:]);if err==io.EOF{break};if err!=nil{fmt.Fprintln(os.Stderr,err);os.Exit(2)}
  var x [11]float64;for i:=range x{x[i]=math.Float64frombits(binary.LittleEndian.Uint64(raw[8*i:8*i+8]))}
  row:=counts["rows"];counts["rows"]++
  fixed:=x[4]
  r,err:=CalculateDomesticFunding(DomesticFundingInput{GDP:x[0],OrdinaryInvestment:x[1],BaseProjectBudget:x[2],Principal:x[3],InterestRate:x[5],AmortizationRate:x[6],DebtCapRatio:x[7],LoanRequest:1,ExecuteShare:1,FixedNewBorrowing:&fixed})
  if err!=nil{counts["errors"]++;if len(first)<12{first=append(first,map[string]interface{}{"row":row,"error":err.Error()})};continue}
  if r.Activated{counts["activated"]++}
  if x[9]<0{counts["historical_negative_rows_require_counterfactual_path_replay"]++;continue}
  counts["nondeficit_rows"]++
  if !r.LegacyBranch||r.Activated||r.ArrearsAfter!=0||r.Levy!=0{counts["wrong_nondeficit_branch"]++}
  for _,pair:=range []struct{name string;actual,expected float64}{
   {"service_paid",r.ServicePaid,x[8]}, {"raw_project_budget",r.ProjectBudgetBeforeLevy,x[9]},
   {"project_budget",r.ProjectBudget,x[9]}, {"principal_after",r.PrincipalAfter,x[10]}, {"new_borrowing",r.NewBorrowing,x[4]},
  }{counts[pair.name+"_compared"]++;if math.Float64bits(pair.actual)!=math.Float64bits(pair.expected){record(row,pair.name,pair.actual,pair.expected)}}
 }
 controls:=[]map[string]interface{}{}
 controlOK:=true
 for _,principal:=range []float64{20,1000}{
  zero:=0.;r,err:=CalculateDomesticFunding(DomesticFundingInput{GDP:100,OrdinaryInvestment:20,BaseProjectBudget:2,Principal:principal,InterestRate:.04,AmortizationRate:.12,DebtCapRatio:.1,LoanRequest:1,ExecuteShare:1,FixedNewBorrowing:&zero})
  expectedPaid:=math.Min(.16*principal,80.);expectedArrears:=.16*principal-expectedPaid
  ok:=err==nil&&r.Activated&&!r.LegacyBranch&&r.ProjectBudget==0&&r.Levy>0&&math.Abs(r.ServicePaid-expectedPaid)<1e-12&&math.Abs(r.ArrearsAfter-expectedArrears)<1e-12
  controls=append(controls,map[string]interface{}{"principal":principal,"passed":ok,"receipt":r,"scope":"Synthetic component input; no scientific path incidence"});controlOK=controlOK&&ok
 }
 success:=controlOK&&counts["errors"]==0&&counts["wrong_nondeficit_branch"]==0&&counts["historical_negative_rows_require_counterfactual_path_replay"]==0
 for k,v:=range counts{if len(k)>=15&&k[len(k)-15:]=="_different_bits"&&v>0{success=false}}
 result:=map[string]interface{}{"schema":"ai-race-pr17-funding-boundary-parity/1","contract":DomesticFundingContract,"passed":success,"counts":counts,"first_mismatches":first,"positive_controls":controls,"scope":"Saved independent C++ fiscal outputs versus amended Go funding on identical saved aggregate financing action; not full political-path parity"}
 if err:=json.NewEncoder(os.Stdout).Encode(result);err!=nil{fmt.Fprintln(os.Stderr,err);os.Exit(2)}
 if !success{os.Exit(1)}
}
'''


def build_funding_auditor(out, go):
    version = subprocess.run([go, "version"], capture_output=True, text=True, check=True).stdout.strip()
    if not re.match(r"go version go\d+\.\d+", version):
        raise ValueError("The selected executable is not the Go compiler")
    build = out / "native-funding-build"
    build.mkdir()
    sources = {}
    for path in sorted((ROOT / "versions/v11/native").glob("*.go")):
        if path.name == "main.go" or path.name.endswith("_test.go"):
            continue
        payload = path.read_bytes()
        sources[str(path.relative_to(ROOT))] = hashlib.sha256(payload).hexdigest()
        (build / path.name).write_bytes(payload)
    shutil.copyfile(ROOT / "versions/v11/native/go.mod", build / "go.mod")
    (build / "audit_main.go").write_text(GO_AUDIT_MAIN)
    binary = build / "funding-audit"
    env = dict(os.environ, GOTOOLCHAIN="local", GOPROXY="off", GOSUMDB="off")
    subprocess.run([go, "build", "-o", str(binary), "."], cwd=build, env=env, check=True,
                   capture_output=True, text=True)
    info = subprocess.check_output([go, "env", "GOOS", "GOARCH", "GOVERSION"], env=env, text=True).splitlines()
    return binary, dict(compiler=version, compiler_executable=shutil.which(go) or go,
                        environment=dict(zip(("GOOS", "GOARCH", "GOVERSION"), info)),
                        flags=["build", "-o", "funding-audit", "."], source_sha256=sources,
                        driver_sha256=sha(build / "audit_main.go"), binary_sha256=sha(binary))


def audit_confirmation(folder):
    from scripts.report_v10_width import verify_confirmation_evidence
    manifest, summary = load(folder / "manifest.json"), load(folder / "summary.json")
    verified = verify_confirmation_evidence(folder, manifest, summary)
    if verified["publication_status"] != "completed":
        raise ValueError("Confirmation/refinement archive is incomplete")
    groups = {}
    for name in ("cases", "audit"):
        paths = 0
        for directory in verified[name]:
            with np.load(directory / "final-paths.npz", allow_pickle=False) as data:
                paths += int(np.prod(data["focal"].shape[:2]))
        groups[name] = dict(completed_cases=len(verified[name]), focal_policy_paths=paths)
    return dict(manifest_sha256=sha(folder / "manifest.json"), summary_sha256=sha(folder / "summary.json"),
                seed=str(manifest["seed"]), runtime=manifest.get("runtime"), coverage=groups,
                annual_traces_available=False,
                scope="Receipt-validated completed outputs; legacy guards exclude material negative budgets on evaluated steps, but no direct annual strict-negative count is available here.")


def cpp_replay(pilot, cases, workers):
    from versions.v10_width.engine import Config, Evaluator, METRICS, TRACE_FIELDS, source_hashes
    from versions.v10_coalition.politics import Rule
    current = source_hashes()
    manifest = load(pilot / "manifest.json")
    expected = manifest.get("source_sha256", {})
    if not expected:
        raise ValueError("Original pilot runtime source hashes missing")
    if current != expected:
        raise ValueError("Frozen legacy replay sources differ from the original pilot manifest")
    compiler = os.environ.get("CXX", "g++")
    compiler_version = subprocess.check_output([compiler, "--version"], text=True)
    records, binaries = [], {}
    declared = {item["id"]: item for item in manifest["cases"]}
    for case in cases:
        directory = pilot / "cases" / case
        protocol, selection = load(directory / "protocol.json"), load(directory / "selection.json")
        if (case not in declared or protocol["config"] != declared[case]["config"]
                or load(directory / "completed.json").get("status") != "completed"
                or load(directory / "result.json")["final_sha256"] != sha(directory / "final-paths.npz")):
            raise ValueError("Selected replay case is not intact completed pilot evidence")
        evaluator = Evaluator(Config(**protocol["config"]), paths=protocol["trace_paths"],
                              seed=int(protocol["seeds"]["final"]), workers=workers)
        rates = inherited_rates(load(directory / "result.json")["manifest"]["economic_config"])
        if tuple(evaluator.constants[[4, 6, 8]]) != rates:
            raise ValueError("Inherited saved economic rates do not match compiled replay inputs")
        binaries[str(evaluator.lib._name)] = sha(evaluator.lib._name)
        def rule(data):
            return Rule(**{k: v for k, v in data.items() if k != "family"})
        reference = rule(selection["reference"])
        for family in FAMILIES:
            selected = selection["selected"]["gdp"][family]
            mode = protocol["autonomy_mode"]
            if mode == "institutional":
                autonomy = [[protocol["autonomy_mapping"][family],
                             protocol["autonomy_mapping"][reference.family],
                             protocol["autonomy_mapping"][reference.family]]]
            else:
                autonomy = np.full((1, 3), {"matched-zero": 0., "matched-half": .5}[mode])
            raw, trace = evaluator.trace([rule(selected["rule"]), reference, reference], autonomy=autonomy)
            with np.load(directory / f"trace-{family}.npz", allow_pickle=False) as saved:
                validate_trace(saved["trace"], saved["fields"], protocol, saved["rule_id"], selected["id"])
                if list(saved["fields"]) != list(TRACE_FIELDS):
                    raise ValueError("Legacy trace ABI differs")
                trace_compare = bit_difference(trace, saved["trace"])
            with np.load(directory / "final-paths.npz", allow_pickle=False) as saved:
                if list(saved["metrics"]) != list(METRICS):
                    raise ValueError("Legacy metric ABI differs")
                if int(saved["seed"]) != evaluator.seed:
                    raise ValueError("Archived final seed differs from the replay seed")
                pos = list(saved["ids"]).index(selected["id"])
                metric_compare = bit_difference(raw[:, 0, :], saved["focal"][pos, :evaluator.paths])
            records.append(dict(case=case, family=family, rule_id=selected["id"],
                                seed=str(evaluator.seed), paths=evaluator.paths, years=evaluator.cfg.years,
                                trace=trace_compare, focal_metrics=metric_compare,
                                input_sha256={name: sha(directory / name) for name in
                                    ("protocol.json", "selection.json", "completed.json", "result.json",
                                     "final-paths.npz", f"trace-{family}.npz")}))
    return dict(passed=all(not r["trace"]["different"] and not r["focal_metrics"]["different"] for r in records),
                profiles=records, source_sha256=current, original_pilot_git_head=manifest["git_head"],
                original_pilot_manifest_sha256=sha(pilot / "manifest.json"),
                compiler=compiler, compiler_version=compiler_version,
                flags=["-O3", "-std=c++17", "-fPIC", "-shared", "-ffp-contract=off", "-fopenmp"],
                binaries_sha256=binaries,
                scope="Actual archived pilot path prefixes replayed through the real compiled legacy C++ engine; selected widths only, with unchanged actions/rules/seeds.")


def extract_snapshot(payload, directory):
    """Restore regular tracked files only, never links or paths outside output."""
    directory = Path(directory).resolve()
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as archive:
        members = archive.getmembers()
        for member in members:
            path = (directory / member.name).resolve()
            if (not member.name or Path(member.name).is_absolute()
                    or directory not in path.parents or not (member.isdir() or member.isfile())):
                raise ValueError("Unsafe or nonregular path in frozen Git snapshot")
        for member in members:
            path = directory / member.name
            if member.isdir():
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(archive.extractfile(member).read())
    return sum(member.isfile() for member in members)


def isolated_cpp_replay(pilot, cases, workers, out):
    """Run the actual archived revision; never relax hashes to fit current code.

    Later PR18 changed natural_adopt/persistence. That is a legitimate later
    scientific change, but cannot be smuggled into a PR17 reproducibility test.
    The historical Git snapshot has no checkout metadata and is not a worktree.
    """
    pilot = pilot.resolve()
    manifest = load(pilot / "manifest.json")
    commit, expected = manifest["git_head"], manifest["source_sha256"]
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Original pilot must identify an exact Git commit")
    snapshot = out / "frozen-pilot-source"
    snapshot.mkdir()
    before = {name: sha(ROOT / name) for name in expected}
    payload = subprocess.check_output(["git", "archive", "--format=tar", commit], cwd=ROOT)
    restored = extract_snapshot(payload, snapshot)
    actual = {name: sha(snapshot / name) for name in expected}
    if actual != expected:
        raise ValueError("Historical Git blobs do not reproduce the original pilot source hashes")
    tree = subprocess.check_output(["git", "rev-parse", commit + "^{tree}"], cwd=ROOT, text=True).strip()
    command = [sys.executable, str(Path(__file__).resolve()), "--pilot", str(pilot),
               "--mode", "replay", "--out", str(out), "--workers", str(workers),
               "--replay-worker-root", str(snapshot)]
    for case in cases:
        command.extend(("--replay-case", case))
    process = subprocess.run(command, capture_output=True, text=True)
    if process.returncode not in (0, 1) or not process.stdout.strip():
        raise RuntimeError(f"Frozen C++ replay failed: {process.stderr}")
    replay = json.loads(process.stdout)
    after = {name: sha(ROOT / name) for name in expected}
    if before != after:
        raise ValueError("Canonical legacy source changed during isolated replay")
    replay["restoration"] = dict(git_commit=commit, git_tree=tree, tracked_files=restored,
                                  archive_sha256=hashlib.sha256(payload).hexdigest(),
                                  source_sha256=actual, snapshot=str(snapshot),
                                  canonical_source_sha256=before, canonical_sources_unchanged=True,
                                  audit_worker_sha256=sha(__file__), worker_exit_code=process.returncode,
                                  method="Read historical Git blobs into an isolated ordinary directory; no checkout, reset or canonical-source edit.")
    return replay


def main(argv=None):
    global ROOT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", type=Path, required=True)
    parser.add_argument("--confirmation", type=Path)
    parser.add_argument("--attempt-root", type=Path, action="append", default=[])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mode", choices=("scan", "funding", "replay", "all"), default="all")
    parser.add_argument("--go", default="go")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--replay-case", action="append")
    parser.add_argument("--replay-worker-root", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.workers < 1:
        parser.error("--workers must be positive")
    if args.replay_worker_root is not None:
        ROOT = args.replay_worker_root.resolve()
        sys.path.insert(0, str(ROOT))
        replay = cpp_replay(args.pilot, args.replay_case or DEFAULT_REPLAY_CASES, args.workers)
        print(json.dumps(replay, allow_nan=False))
        return 0 if replay["passed"] else 1
    attempt_roots = args.attempt_root or [p for p in args.pilot.parent.iterdir() if p.is_dir()
        and (p.name.startswith("v10-width-") or p.name.startswith("pr17-fixes-"))]
    sources = [args.pilot] + attempt_roots + ([args.confirmation] if args.confirmation else [])
    out = safe_output(args.out, sources)
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    if args.mode == "replay":
        replay = isolated_cpp_replay(args.pilot, args.replay_case or DEFAULT_REPLAY_CASES, args.workers, out)
        atomic(out / "cpp-archived-replay.json", replay)
        receipt = dict(schema="ai-race-v11-pr17-fiscal-compatibility/1", fiscal_rule_id=FISCAL_RULE,
                       audit_mode="replay_only", passed=replay["passed"], seconds=time.monotonic()-started,
                       script_sha256=sha(__file__), cpp_replay_run=True, native_boundary_run=False,
                       full_trace_scan_repeated=False,
                       evidence={"cpp-archived-replay.json": sha(out / "cpp-archived-replay.json")},
                       scope="Only selected archived C++ path prefixes. Existing historical/funding evidence remains a separate unchanged audit.")
        atomic(out / "completed.json", receipt)
        print(json.dumps(receipt))
        return 0 if replay["passed"] else 1
    process, native = None, None
    try:
        if args.mode in ("funding", "all"):
            binary, native = build_funding_auditor(out, args.go)
            process = subprocess.Popen([str(binary)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE)
        row_sink = (lambda rows: process.stdin.write(rows.tobytes(order="C"))) if process else None
        historical = scan_pilot(args.pilot, row_sink)
        atomic(out / "historical-traces.json", historical)
        attempts = scan_attempts(sources)
        atomic(out / "retained-attempts.json", attempts)
        atomic(out / "legacy-rejection-guards.json", legacy_guards())
        funding = None
        if process:
            process.stdin.close()
            process.stdin = None
            stdout, stderr = process.communicate()
            if not stdout:
                raise RuntimeError(f"Funding auditor failed: {stderr.decode(errors='replace')}")
            funding = json.loads(stdout)
            funding["build"] = native
            funding["exit_code"] = process.returncode
            funding["stderr"] = stderr.decode(errors="replace")
            if funding["counts"]["rows"] != historical["country_years"]:
                raise ValueError("Native funding audit did not receive every archived row")
            atomic(out / "funding-boundary-parity.json", funding)
        confirmation = audit_confirmation(args.confirmation) if args.confirmation else None
        if confirmation:
            atomic(out / "confirmation-coverage.json", confirmation)
        replay = None
        if args.mode == "all":
            replay = isolated_cpp_replay(args.pilot, args.replay_case or DEFAULT_REPLAY_CASES, args.workers, out)
            atomic(out / "cpp-archived-replay.json", replay)
        deficits = sum(row["negative"] for row in historical["focal_profile_groups"].values())
        history_review_required = bool(attempts["log_error_matches"] or attempts["missing_case_completion"])
        passed = (deficits == 0 and not history_review_required
                  and (funding is None or funding["passed"]) and (replay is None or replay["passed"]))
        receipt = dict(schema="ai-race-v11-pr17-fiscal-compatibility/1", fiscal_rule_id=FISCAL_RULE,
                       audit_mode=args.mode, passed=passed, seconds=time.monotonic() - started,
                       script_sha256=sha(__file__), native_boundary_run=funding is not None,
                       cpp_replay_run=replay is not None, country_years=historical["country_years"],
                       historical_strict_negative_rows=deficits, retained_error_matches=attempts["log_error_matches"],
                       historical_attempts_require_review=history_review_required,
                       retained_uncompleted_cases=attempts["missing_case_completion"],
                       evidence={p.name: sha(p) for p in sorted(out.glob("*.json"))},
                       historical_interpretation="No handled-deficit outputs found in retained completed PR17 traces" if deficits == 0 else "Historical negative rows found; counterfactual path replay required",
                       limitations=["Saved trace prefixes are not every path ever evaluated.",
                                    "Unavailable/deleted failed attempts cannot be reconstructed.",
                                    "Funding-boundary parity is not full v11 political or physical-path parity.",
                                    "This audit does not certify full solver readiness, scientific gates or D/T/H rankings."])
        atomic(out / "completed.json", receipt)
        print(json.dumps({k: receipt[k] for k in ("passed", "audit_mode", "country_years", "historical_strict_negative_rows", "retained_error_matches", "seconds")}))
        return 0 if passed else 1
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()


if __name__ == "__main__":
    raise SystemExit(main())
