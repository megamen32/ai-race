#!/usr/bin/env python3
"""End-to-end NumPy portability audit with a frozen-input diagnostic.

Example:
  python scripts/check_v10_coalition_numerics.py --repo-root . \
    --python-a .venv-np126/bin/python --python-b .venv-np226/bin/python \
    --out benchmarks/v10-coalition/numerics

The main verdict compares independently generated native inputs and native
trajectories. Replaying a shared input bundle is a secondary diagnostic, never
a substitute for that end-to-end comparison. No profile is selected using
these outcomes and no production source or previous result is changed.
"""
from __future__ import annotations

import argparse
import ctypes
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import time

import numpy as np

EXPECTED_NUMPY = ("1.26.4", "2.2.6")
INPUT_RTOL, INPUT_ATOL = 1e-12, 1e-14
OUTPUT_RTOL, OUTPUT_ATOL = 1e-10, 1e-12
SEED = 0x5631304E554D4552
FLAGS = ("-O3", "-std=c++17", "-fPIC", "-shared", "-ffp-contract=off", "-fopenmp")
SOURCE_FILES = (
    "versions/v10_coalition/engine.py", "versions/v10_coalition/kernel.cpp", "versions/v10_coalition/politics.py",
    "versions/v10/engine.py", "versions/v10/kernel.cpp", "versions/v10/politics.py",
    "solvers/project_kernel.cpp", "solvers/fast_country.py", "solvers/country_kernel.cpp",
    "versions/v7/economy.py", "versions/v7/politics.py",
)
INPUT_NAMES = ("country", "constants", "targets", "growth", "supply", "gridcap", "config", "profiles", "seed", "paths")
BRANCH_FIELDS = ("coalition_mask", "accepted_mask", "compensation_target", "compensated_donor", "project_accepted", "project_executed", "purge_target", "purge_success", "coup_attempt", "ordinary_vote", "grant_requested", "leader_at_vote", "leader_before_power", "capture_ever", "emergency_expiry", "mode", "purge", "captured", "leader", "delegated", "course_change", "episode_age", "duration_ok", "hit_year")
DISCRETE_METRICS = ("capture", "unreturned", "purges", "purge_successes", "turns", "race_win", "hit_year",
                    "catastrophe", "delegations", "resistance", "turnover", "lag_events", "lag_censored",
                    "duration_success", "duration_exposure", "ossification_year")
SHOCK_CHANNELS = (0,1,3,4,8,11,12,30,31,32,33,34,35,40,*range(140,152))
NORMAL_SHOCK_CHANNELS = tuple(range(20, 26))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def write_json(path, value):
    path = Path(path);path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    temporary.replace(path)


def array_hash(array):
    value = np.ascontiguousarray(array)
    digest = hashlib.sha256(canonical_json({"dtype": value.dtype.str, "shape": value.shape}).encode())
    digest.update(value.tobytes(order="C"))
    return digest.hexdigest()


def arrays_hash(arrays):
    hashes = {key: array_hash(arrays[key]) for key in sorted(arrays)}
    return hashlib.sha256(canonical_json(hashes).encode()).hexdigest(), hashes


def sources(root):
    return {name: sha(root / name) for name in SOURCE_FILES}


def load_model(root):
    sys.path.insert(0, str(root))
    from versions.v10_coalition.engine import Config, Evaluator, METRICS, TRACE_FIELDS
    from versions.v10_coalition.politics import Rule
    return Config, Evaluator, METRICS, TRACE_FIELDS, Rule


def profiles_for(Rule):
    """Six preregistered rules; no outcome-dependent shortlist."""
    focal = [
        Rule(s=.5, r=.51, te=4),
        Rule(s=.8, r=.67, te=8),
        Rule(s=.3, r=0., te=0),
        Rule(s=.3, r=0., te=0, purge=True),
        Rule(s=.67, se=.3, tau=2, r=.51, te=4),
        Rule(s=.67, se=.3, tau=4, r=.51, purge=True, te=4),
    ]
    reference = Rule(s=.67, r=.51, te=4)
    return [[rule, reference, reference] for rule in focal]


def input_arrays(evaluator, profiles):
    result = {name: np.ascontiguousarray(getattr(evaluator, name)).copy()
              for name in ("country", "constants", "targets", "growth", "supply", "gridcap")}
    result.update(config=evaluator.cfg.vector().copy(),
                  profiles=np.ascontiguousarray([[rule.vector() for rule in profile] for profile in profiles], dtype=np.float64),
                  seed=np.asarray(evaluator.seed, dtype=np.uint64), paths=np.asarray(evaluator.paths, dtype=np.int64))
    return result


def compiler_info():
    requested = os.environ.get("CXX", "g++")
    compiler = shutil.which(requested) or requested
    resolved = Path(compiler).resolve()
    version = subprocess.check_output([str(resolved), "--version"], text=True)
    return {"executable": str(resolved), "binary_sha256": sha(resolved),
            "version": version, "version_sha256": hashlib.sha256(version.encode()).hexdigest(), "flags": list(FLAGS)}


def build_shock_probe(root, destination, compiler):
    """Probe uses the exact uniform/normal functions called by the frozen core."""
    wrapper = '#include "' + str(root / "versions/v10_coalition/kernel.cpp") + '"\n' + r'''
extern "C" void numerical_shocks_v10(uint64_t seed,int paths,int years,int countries,double*out) {
    const int channels[26]={0,1,3,4,8,11,12,30,31,32,33,34,35,40,140,141,142,143,144,145,146,147,148,149,150,151};
    size_t index=0;
    for(int path=0;path<paths;++path)for(int year=0;year<years;++year)for(int country=0;country<countries;++country){
        for(int channel:channels)out[index++]=v10::uniform(seed,path,year,country,channel);
        for(int channel=20;channel<=25;++channel)out[index++]=v10::normal(seed,path,year,country,channel);
    }
}
'''
    key = hashlib.sha256((wrapper + canonical_json(sources(root)) + canonical_json(compiler)).encode()).hexdigest()[:20]
    destination.mkdir(parents=True, exist_ok=True)
    source = destination / ("shock-probe-" + key + ".cpp")
    library = destination / ("shock-probe-" + key + ".so")
    if not library.exists():
        source.write_text(wrapper)
        handle, temporary = tempfile.mkstemp(suffix=".so", dir=destination);os.close(handle)
        try:
            subprocess.run([compiler["executable"], *FLAGS, str(source), "-o", temporary], check=True,
                           capture_output=True, text=True)
            os.replace(temporary, library)
        finally:
            Path(temporary).unlink(missing_ok=True)
    loaded = ctypes.CDLL(str(library))
    doubles = np.ctypeslib.ndpointer(dtype=np.float64, flags="C_CONTIGUOUS")
    loaded.numerical_shocks_v10.argtypes = [ctypes.c_uint64, ctypes.c_int, ctypes.c_int, ctypes.c_int, doubles]
    loaded.numerical_shocks_v10.restype = None
    return loaded, {"source_sha256": sha(source), "binary_sha256": sha(library), "path": str(library)}


def prepare(args):
    root = args.repo_root.resolve()
    Config, Evaluator, _, _, Rule = load_model(root)
    profiles = profiles_for(Rule)
    bundle, configs, cases = {}, {}, []
    for horizon in args.horizons:
        config = Config(years=args.years, horizon=horizon, symmetric_countries=True, groups=args.groups)
        cases.append({"id": f"h{horizon}", "kind": "primary", "config": asdict(config)})
        configs[str(horizon)] = asdict(config)
    # This additional case is fixed before seeing comparison outcomes. It
    # exercises costly competence losses after successful purges while giving
    # control rents enough weight to make both contest outcomes observable.
    # It never replaces any of the three primary horizon cases.
    stress_horizon = 6
    stress = Config(years=args.years, horizon=stress_horizon, symmetric_countries=True,
                    groups=args.groups, control_weight=1., influence=10., office_value=0.,
                    chi=0., xi=.15)
    cases.append({"id": "purge-diagnostic-h6", "kind": "purge_diagnostic", "config": asdict(stress)})
    for case in cases:
        config = Config(**case["config"])
        evaluator = Evaluator(config, paths=args.paths, seed=SEED, workers=1)
        for name, value in input_arrays(evaluator, profiles).items():
            bundle[f"{case['id']}__{name}"] = value
    digest, array_hashes = arrays_hash(bundle)
    metadata = {
        "schema_version": 2, "kind": "frozen diagnostic inputs",
        "source_sha256": sources(root), "checker_sha256": sha(__file__),
        "prepared_with_numpy": np.__version__, "paths": args.paths, "years": args.years,
        "horizons": args.horizons, "seed": SEED, "n": 3,
        "profiles": [[rule.describe() for rule in profile] for profile in profiles],
        "configs": configs, "cases": cases, "groups": args.groups,
        "input_sha256": digest, "array_sha256": array_hashes,
        "note": "Inputs are frozen only for diagnostic replay. Main verdict uses independently constructed native inputs.",
    }
    bundle["metadata_json"] = np.asarray(canonical_json(metadata))
    args.bundle.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(args.bundle, **bundle)
    write_json(args.bundle.with_suffix(".json"), metadata)
    print(canonical_json({"stage": "prepared", "bundle": str(args.bundle), "input_sha256": digest}), flush=True)


def worker(args):
    started = time.monotonic()
    root, destination = args.repo_root.resolve(), args.out.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    Config, Evaluator, metrics, trace_fields, Rule = load_model(root)
    profiles = profiles_for(Rule)
    with np.load(args.bundle.resolve(), allow_pickle=False) as archive:
        frozen = {key: archive[key].copy() for key in archive.files if key != "metadata_json"}
        design = json.loads(str(archive["metadata_json"].item()))
    initial_sources = sources(root)
    if initial_sources != design["source_sha256"]:
        raise ValueError("Core source changed after input preparation")
    if sha(__file__) != design["checker_sha256"]:
        raise ValueError("Checker source changed after input preparation")
    digest, _ = arrays_hash(frozen)
    if digest != design["input_sha256"]:
        raise ValueError("Frozen input bundle does not match its SHA-256 manifest")
    compiler = compiler_info()
    probe, probe_metadata = build_shock_probe(root, destination.parent / "compiled", compiler)
    shock = np.empty((design["paths"], design["years"], design["n"],
                      len(SHOCK_CHANNELS)+len(NORMAL_SHOCK_CHANNELS)), dtype=np.float64)
    probe.numerical_shocks_v10(design["seed"], design["paths"], design["years"], design["n"], shock)
    outputs = {"shock_values": shock}
    native_inputs, actual_frozen_inputs = {}, {}
    native_outcomes, native_traces, frozen_outcomes, frozen_traces = [], [], [], []
    model_libraries = []
    for case in design["cases"]:
        case_id = case["id"]
        config = Config(**case["config"])
        evaluator = Evaluator(config, paths=design["paths"], seed=design["seed"], workers=args.workers)
        model_libraries.append({"case": case_id, "horizon": config.horizon, "path": str(evaluator.lib._name),
                                "sha256": sha(evaluator.lib._name)})
        own = input_arrays(evaluator, profiles)
        for name, value in own.items():
            native_inputs[f"{case_id}__{name}"] = value
        raw, trace = evaluator.evaluate(profiles, trace=True)
        native_outcomes.append(raw);native_traces.append(trace)
        print(canonical_json({"stage": "native", "numpy": np.__version__, "case": case_id, "horizon": config.horizon,
                              "workers": args.workers, "seconds": round(time.monotonic() - started, 2)}), flush=True)
        # Only the diagnostic replay receives common NumPy-produced arrays.
        for name in ("country", "constants", "targets", "growth", "supply", "gridcap"):
            setattr(evaluator, name, np.ascontiguousarray(frozen[f"{case_id}__{name}"]).copy())
        for name, value in input_arrays(evaluator, profiles).items():
            actual_frozen_inputs[f"{case_id}__{name}"] = value
        raw, trace = evaluator.evaluate(profiles, trace=True)
        frozen_outcomes.append(raw);frozen_traces.append(trace)
    outputs.update(native_outcomes=np.stack(native_outcomes), native_traces=np.stack(native_traces),
                   frozen_outcomes=np.stack(frozen_outcomes), frozen_traces=np.stack(frozen_traces))
    for group, values in (("native_input", native_inputs), ("frozen_input", actual_frozen_inputs)):
        outputs.update({group + "__" + key: value for key, value in values.items()})
    branch_positions = [trace_fields.index(field) for field in BRANCH_FIELDS]
    control_positions = [trace_fields.index("control" + str(i)) for i in range(6)]
    for kind in ("native", "frozen"):
        trace = outputs[kind + "_traces"]
        outputs[kind + "_branches"] = trace[..., branch_positions]
        outputs[kind + "_controls"] = trace[..., control_positions]
        outputs[kind + "_alignment"] = trace[..., trace_fields.index("alignment")]
        outputs[kind + "_discrete_outcomes"] = outputs[kind + "_outcomes"][..., [metrics.index(field) for field in DISCRETE_METRICS]]
    if sources(root) != initial_sources:
        raise ValueError("Core source changed while the worker was running")
    native_hash, native_array_hashes = arrays_hash(native_inputs)
    frozen_hash, frozen_array_hashes = arrays_hash(actual_frozen_inputs)
    if frozen_hash != design["input_sha256"]:
        raise ValueError("Actual diagnostic inputs differ from the frozen bundle")
    native_trace = outputs["native_traces"]
    native_metrics = outputs["native_outcomes"]
    modes, mode_counts = np.unique(native_trace[..., trace_fields.index("mode")], return_counts=True)
    case_coverage = []
    for case, history in zip(design["cases"], native_trace):
        purges = int(history[..., trace_fields.index("purge")].sum())
        successes = int(history[..., trace_fields.index("purge_success")].sum())
        case_coverage.append({"case": case["id"], "kind": case["kind"],
            "purges": purges, "purge_successes": successes, "purge_failures": purges-successes,
            "grants": int(history[..., trace_fields.index("grant_requested")].sum()),
            "coups": int(history[..., trace_fields.index("coup_attempt")].sum()),
            "projects_executed": int(history[..., trace_fields.index("project_executed")].sum())})
    metadata = {
        "schema_version": 2, "status": "worker_completed", "comparison_performed": False,
        "runtime": {"python_executable": sys.executable, "python_binary": str(Path(sys.executable).resolve()),
                    "prefix": sys.prefix, "base_prefix": sys.base_prefix, "python_version": sys.version,
                    "numpy": np.__version__, "platform": platform.platform(), "libc": platform.libc_ver()},
        "compiler": compiler, "probe": probe_metadata, "model_libraries": model_libraries,
        "source_sha256": initial_sources, "checker_sha256": sha(__file__),
        "design": design, "workers": args.workers,
        "native_input_sha256": native_hash, "native_array_sha256": native_array_hashes,
        "frozen_input_sha256": frozen_hash, "frozen_array_sha256": frozen_array_hashes,
        "shock_sha256": array_hash(shock), "shock_channels": list(SHOCK_CHANNELS) + [f"normal(channel={c})" for c in NORMAL_SHOCK_CHANNELS],
        "metrics": list(metrics), "trace_fields": list(trace_fields), "branch_fields": list(BRANCH_FIELDS),
        "coverage": {"mode_counts": {str(int(mode)): int(count) for mode, count in zip(modes, mode_counts)},
                     "purges": int(native_trace[..., trace_fields.index("purge")].sum()),
                     "purge_successes": int(native_trace[..., trace_fields.index("purge_success")].sum()),
                     "paths_with_capture_ever": int(native_metrics[..., metrics.index("capture")].sum()),
                     "delegations": int(native_metrics[..., metrics.index("delegations")].sum()),
                     "per_case": case_coverage,
                     "meaning": "Observed branches only. Numerical equality does not establish coverage of any unobserved branch."},
        "seconds": time.monotonic() - started,
    }
    outputs["metadata_json"] = np.asarray(canonical_json(metadata))
    np.savez_compressed(destination, **outputs)
    metadata["artifact_sha256"] = sha(destination)
    metadata["artifact"] = str(destination)
    write_json(destination.with_suffix(".json"), metadata)
    print(canonical_json({"stage": "worker_completed", "numpy": np.__version__, "artifact": str(destination),
                          "native_input_sha256": native_hash, "shock_sha256": metadata["shock_sha256"]}), flush=True)


def array_comparison(left, right, *, exact=False, rtol=OUTPUT_RTOL, atol=OUTPUT_ATOL):
    if left.shape != right.shape or left.dtype != right.dtype:
        return {"passed": False, "shape_a": list(left.shape), "shape_b": list(right.shape),
                "dtype_a": str(left.dtype), "dtype_b": str(right.dtype), "reason": "shape or dtype mismatch"}
    if not np.all(np.isfinite(left)) or not np.all(np.isfinite(right)):
        return {"passed": False, "reason": "nonfinite values"}
    equal = np.array_equal(left, right)
    difference = np.abs(left.astype(np.float64) - right.astype(np.float64))
    maximum = float(difference.max()) if difference.size else 0.0
    denominator = np.maximum(np.maximum(np.abs(left.astype(np.float64)), np.abs(right.astype(np.float64))), 1e-300)
    relative = float((difference / denominator).max()) if difference.size else 0.0
    result = {"passed": bool(equal if exact else np.allclose(left, right, rtol=rtol, atol=atol)),
              "byte_equal": array_hash(left) == array_hash(right), "array_equal": bool(equal),
              "different_elements": int(np.count_nonzero(left != right)), "elements": int(left.size),
              "max_absolute_difference": maximum, "max_relative_difference": relative,
              "comparison": "exact" if exact else "allclose", "rtol": 0 if exact else rtol, "atol": 0 if exact else atol}
    if not result["passed"] and difference.size:
        mismatch = (left != right) if exact else ~np.isclose(left, right, rtol=rtol, atol=atol)
        first = tuple(int(i) for i in np.argwhere(mismatch)[0])
        result.update(first_mismatch_index=list(first), value_a=float(left[first]), value_b=float(right[first]))
    return result


def compare(worker_a, worker_b, output):
    with np.load(worker_a, allow_pickle=False) as archive:
        a = {key: archive[key].copy() for key in archive.files if key != "metadata_json"}
        meta_a = json.loads(str(archive["metadata_json"].item()))
    with np.load(worker_b, allow_pickle=False) as archive:
        b = {key: archive[key].copy() for key in archive.files if key != "metadata_json"}
        meta_b = json.loads(str(archive["metadata_json"].item()))
    design_a, design_b = meta_a["design"], meta_b["design"]
    versions = [meta_a["runtime"]["numpy"], meta_b["runtime"]["numpy"]]
    gates = {
        "expected_distinct_numpy_versions": sorted(versions) == sorted(EXPECTED_NUMPY),
        "same_source_hashes": meta_a["source_sha256"] == meta_b["source_sha256"] == design_a["source_sha256"],
        "same_checker_source": meta_a["checker_sha256"] == meta_b["checker_sha256"] == design_a["checker_sha256"],
        "same_experiment_design": design_a == design_b,
        "minimum_32_paths": design_a["paths"] >= 32,
        "minimum_60_years": design_a["years"] >= 60,
        "required_horizons": {6, 12, 24}.issubset(set(design_a["horizons"])),
        "required_primary_horizon_cases": {6, 12, 24}.issubset({case["config"]["horizon"] for case in design_a["cases"] if case["kind"] == "primary"}),
        "preregistered_purge_diagnostic_present": any(case["kind"] == "purge_diagnostic" for case in design_a["cases"]),
        "required_six_fixed_profiles": len(design_a["profiles"]) == 6,
        "different_required_worker_counts": {meta_a["workers"], meta_b["workers"]} == {2, 4},
        "same_fields": meta_a["metrics"] == meta_b["metrics"] and meta_a["trace_fields"] == meta_b["trace_fields"],
        "same_compiler_binary": meta_a["compiler"]["binary_sha256"] == meta_b["compiler"]["binary_sha256"],
        "same_compiler_flags": meta_a["compiler"]["flags"] == meta_b["compiler"]["flags"],
        "same_counter_shocks_hash": meta_a["shock_sha256"] == meta_b["shock_sha256"],
        "same_actual_frozen_inputs_hash": meta_a["frozen_input_sha256"] == meta_b["frozen_input_sha256"] == design_a["input_sha256"],
    }
    comparisons = {}
    input_results = {}
    keys_a = {key for key in a if key.startswith("native_input__")}
    keys_b = {key for key in b if key.startswith("native_input__")}
    gates["same_native_input_fields"] = keys_a == keys_b
    for key in sorted(keys_a & keys_b):
        result = array_comparison(a[key], b[key], exact=a[key].dtype.kind in "biu", rtol=INPUT_RTOL, atol=INPUT_ATOL)
        input_results[key.removeprefix("native_input__")] = result
    gates["native_inputs_numerically_equivalent"] = bool(input_results) and all(row["passed"] for row in input_results.values())
    for kind in ("native", "frozen"):
        for field in ("branches", "controls", "alignment", "discrete_outcomes", "outcomes", "traces"):
            key = kind + "_" + field
            comparisons[key] = array_comparison(a[key], b[key], exact=field in ("branches", "controls", "alignment", "discrete_outcomes"))
    comparisons["actual_counter_shocks"] = array_comparison(a["shock_values"], b["shock_values"], exact=True)
    gates["native_decisions_and_outcomes_match"] = all(value["passed"] for key, value in comparisons.items() if key.startswith("native_"))
    gates["frozen_diagnostic_matches"] = all(value["passed"] for key, value in comparisons.items() if key.startswith("frozen_"))
    gates["actual_counter_shocks_match"] = comparisons["actual_counter_shocks"]["passed"]
    passed = all(gates.values())
    byte_differences = [name for name, result in input_results.items() if not result.get("byte_equal")]
    report = {
        "schema_version": 2, "passed": passed,
        "verdict": "passed" if passed else "failed_or_incomplete",
        "scope": "Independent native NumPy input construction and full trajectories are the main test; shared frozen inputs are a diagnostic only.",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "expected_numpy": list(EXPECTED_NUMPY), "actual_numpy": versions,
        "gates": gates, "failed_gates": [key for key, value in gates.items() if not value],
        "native_inputs": {"byte_equal": not byte_differences, "byte_mismatch_arrays": byte_differences,
                          "numerically_equivalent": gates["native_inputs_numerically_equivalent"],
                          "input_rtol": INPUT_RTOL, "input_atol": INPUT_ATOL, "arrays": input_results},
        "comparisons": comparisons,
        "tolerances": {"decisions_controls_alignment": "exact", "outcome_rtol": OUTPUT_RTOL, "outcome_atol": OUTPUT_ATOL},
        "design": design_a, "runtime_a": meta_a["runtime"], "runtime_b": meta_b["runtime"],
        "compiler_a": meta_a["compiler"], "compiler_b": meta_b["compiler"],
        "probe_a": meta_a["probe"], "probe_b": meta_b["probe"],
        "compiled_models_a": meta_a["model_libraries"], "compiled_models_b": meta_b["model_libraries"],
        "coverage_a": meta_a["coverage"], "coverage_b": meta_b["coverage"],
        "coverage_scope": "Primary cases retain all six fixed profiles at every requested horizon. A separate preregistered control-rent stress case checks additional purge outcomes. Passing certifies equality on observed trajectories, not branches absent from coverage.",
        "artifacts": {"a": str(Path(worker_a).resolve()), "a_sha256": sha(worker_a),
                      "b": str(Path(worker_b).resolve()), "b_sha256": sha(worker_b)},
        "no_reselection": True,
    }
    write_json(output, report)
    print(canonical_json({"stage": "compared", "passed": passed, "failed_gates": report["failed_gates"],
                          "native_input_byte_mismatches": byte_differences, "report": str(output)}), flush=True)
    return passed


def driver(args):
    output = args.out.resolve();output.mkdir(parents=True, exist_ok=True)
    script, root = Path(__file__).resolve(), args.repo_root.resolve()
    bundle = output / "frozen-inputs.npz"
    # Keep venv executable symlinks intact: resolving them would invoke the
    # base interpreter and silently discard the selected NumPy environment.
    python_a, python_b = str(Path(args.python_a).absolute()), str(Path(args.python_b).absolute())
    command = [python_a, str(script), "--prepare-inputs", "--repo-root", str(root), "--bundle", str(bundle),
               "--paths", str(args.paths), "--groups", str(args.groups), "--years", str(args.years), "--horizons", *map(str, args.horizons)]
    subprocess.run(command, check=True)
    logs, processes = [], []
    try:
        for label, executable, workers in (("a", python_a, 2), ("b", python_b, 4)):
            log = (output / ("worker-" + label + ".log")).open("w")
            logs.append(log)
            command = [executable, str(script), "--worker", "--repo-root", str(root), "--bundle", str(bundle),
                       "--workers", str(workers), "--out", str(output / ("worker-" + label + ".npz"))]
            processes.append((label, subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)))
        failures = []
        for label, process in processes:
            code = process.wait()
            if code:
                failures.append({"worker": label, "exit_code": code, "log": str(output / ("worker-" + label + ".log"))})
        if failures:
            report = {"passed": False, "verdict": "worker_failed", "failures": failures}
            write_json(output / "report.json", report)
            print(canonical_json(report), flush=True)
            return False
    finally:
        # A failed second launch or interrupted driver must not leave the
        # first audit worker consuming CPU in the background.
        for _, process in processes:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        for log in logs:
            log.close()
    return compare(output / "worker-a.npz", output / "worker-b.npz", output / "report.json")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--prepare-inputs", action="store_true")
    modes.add_argument("--worker", action="store_true")
    modes.add_argument("--compare", nargs=2, metavar=("WORKER_A_NPZ", "WORKER_B_NPZ"))
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--out", type=Path, default=Path("benchmarks/v10-coalition/numerics"))
    parser.add_argument("--bundle", type=Path, default=Path("benchmarks/v10-coalition/numerics/frozen-inputs.npz"))
    parser.add_argument("--python-a")
    parser.add_argument("--python-b")
    parser.add_argument("--groups", type=int, choices=(3,5), default=3)
    parser.add_argument("--paths", type=int, default=32)
    parser.add_argument("--years", type=int, default=60)
    parser.add_argument("--horizons", type=int, nargs="+", default=[6, 12, 24])
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args(argv)
    if args.paths < 1 or args.years < 1 or args.workers < 1 or any(h < 1 for h in args.horizons) or len(set(args.horizons)) != len(args.horizons):
        parser.error("positive paths/years/workers and distinct positive horizons required")
    args.bundle = args.bundle.resolve()
    try:
        if args.prepare_inputs:
            prepare(args);return 0
        if args.worker:
            if args.out.suffix != ".npz":parser.error("--worker --out must name an .npz artifact")
            worker(args);return 0
        if args.compare:
            if args.out.suffix != ".json":parser.error("--compare --out must name a .json report")
            return 0 if compare(*args.compare, args.out) else 1
        if not args.python_a or not args.python_b:
            parser.error("comparison driver requires --python-a and --python-b")
        return 0 if driver(args) else 1
    except Exception as error:
        if not args.worker and not args.prepare_inputs:
            path = args.out if args.out.suffix == ".json" else args.out / "report.json"
            write_json(path, {"passed": False, "verdict": "audit_error", "error": type(error).__name__, "message": str(error)})
        print(canonical_json({"status": "error", "type": type(error).__name__, "message": str(error)}), file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
