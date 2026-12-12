"""Replay frozen selected graph comparisons; never repeat policy selection.

Example:
  python scripts/replay_project_graphs.py --raw /path/ai-race-project-v9 \
      --out out/replay --workers 2 --case n3-h6-cost0 --case risk

Numerical drift is reported, not silently accepted as exact reproduction.
Environment differences are evidence, not a reason to refuse a comparison.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from solvers.project_country import ProjectCountryEvaluator
from solvers.project_coordination import paired_aggregate, shared_profiles

CASES = {}
for _h in (6, 12, 24):
    for _fee, _token in ((0., "0p0"), (.02, "0p02"), (.1, "0p1")):
        _folder = "coordination-256" if (_h, _fee) == (12, 0.) else f"robustness-h{_h}"
        CASES[f"n3-h{_h}-cost{_fee:g}"] = (
            f"{_folder}-20261212/macro-project-cost-{_token}-3", 3, _h, _fee)
CASES["n2-h12-cost0"] = (
    "coordination-256-20261212/macro-project-cost-0p0-2", 2, 12, 0.)


def read_json(path):
    return json.loads(path.read_text())


def save_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def array_digest(value):
    return hashlib.sha256(np.ascontiguousarray(value).tobytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def json_form(value):
    # Manifests encode Python tuples as JSON arrays.
    return json.loads(json.dumps(value))


def paired(candidate, baseline):
    result = paired_aggregate(candidate, baseline, 2)
    denominator = result["baseline_mean"]
    require(denominator > 0, "Nonpositive reference GDP")
    result["gain_percent"] = 100 * result["mean_difference"] / denominator
    result["ci_percent"] = [
        100 * (result["mean_difference"] + sign * 1.96 * result["paired_standard_error"]) / denominator
        for sign in (-1, 1)
    ]
    return result


def compare_arrays(current, original, metrics):
    require(current.shape == original.shape, "Outcome shape changed")
    require(np.isfinite(current).all() and np.isfinite(original).all(), "Nonfinite outcomes")
    delta = current - original
    return dict(
        shape=list(current.shape), exact=bool(np.array_equal(current, original)),
        allclose_rtol_1e_10_atol_1e_10=bool(np.allclose(current, original, rtol=1e-10, atol=1e-10)),
        maximum_absolute_difference=float(np.max(np.abs(delta))),
        gdp_maximum_absolute_difference=float(np.max(np.abs(delta[..., 2]))),
        gdp_paths_changed=[int(np.count_nonzero(np.any(np.abs(row[:, :, 2]) > 1e-6, axis=1))) for row in delta],
        metric_maximum_absolute_difference={name: float(np.max(np.abs(delta[..., i]))) for i, name in enumerate(metrics)},
        current_outcome_sha256=array_digest(current), original_outcome_sha256=array_digest(original),
    )


def metric_order_matches(current, recorded):
    rename = {"mean_control_transition_probability": "mean_productive_execution_probability"}
    return [rename.get(name, name) for name in current] == [rename.get(name, name) for name in recorded]


def replay_shared(key, raw, workers):
    relative, n, horizon, fee = CASES[key]
    base = raw / relative
    manifest = read_json(base / "manifest.json")
    result = read_json(base / "result.json")
    heldout = read_json(base / "heldout-indices.json")
    require(len(manifest["countries"]) == n and manifest["forecast_horizon"] == horizon
            and manifest["rule_cost"] == fee, "Case does not match manifest")
    require(manifest["valuation"] == "macro" and manifest["rule_class"] == "project", "Wrong model family")
    require(manifest["heldout_paths"] == heldout["paths"] == 4096
            and manifest["heldout_seed"] == heldout["seed"]
            and heldout["selection_frozen"] is True, "Heldout input metadata disagrees")
    selection = result["heldout"]["sum_final_gdp"]
    selected = [selection["best_index"], selection["static_index"]]
    with np.load(base / "policy_space.npz", allow_pickle=False) as space:
        policies = space["policies"][selected].copy()
        saved_selectors = space["rule_tables"].copy()
        policy_count = len(space["policies"])
    require(policy_count == manifest["canonical_policies_per_player"], "Policy catalog size disagrees")
    all_original = np.load(base / "heldout-selected.npy", mmap_mode="r", allow_pickle=False)
    original = np.stack([all_original[heldout["indices"].index(index)] for index in selected])
    settings = dict(n=n, env=manifest["environment"], paths=manifest["heldout_paths"],
                    seed=manifest["heldout_seed"], years=manifest["years"], workers=workers,
                    rules=manifest["rules"], rule_cost=fee, political_base=manifest["political_base"],
                    nominal=manifest["nominal"], valuation=manifest["valuation"],
                    forecast_horizon=horizon, forecast_credit=manifest["forecast_credit"])
    evaluator = ProjectCountryEvaluator(**settings)
    require(json_form(evaluator.config) == manifest["config"], "Economic configuration changed")
    require(evaluator.rules == manifest["rules"], "Rule catalog changed")
    require(np.array_equal(evaluator.politics.selectors, saved_selectors), "Rule selectors changed")
    require(evaluator.forecast_spec == manifest["forecast_spec"], "Forecast specification changed")
    require(metric_order_matches(evaluator.metrics, manifest["metrics"]), "Metric order changed")
    current = evaluator.outcomes(shared_profiles(policies, n), pathwise=True)
    return dict(
        case=key, source_directory=relative, catalog_size=len(evaluator.rules),
        selected_indices=selected, selected_rules=[manifest["rules"][int(p[7])] for p in policies],
        settings={k: v for k, v in settings.items() if k != "rules"},
        input_files_sha256={name: digest(base / name) for name in
                            ("manifest.json", "result.json", "policy_space.npz", "heldout-indices.json", "heldout-selected.npy")},
        recorded_source_sha256=manifest["source_sha256"],
        checks=dict(config=True, catalog=True, selectors=True, forecast=True, metrics=True, heldout_metadata=True),
        original=paired(original[0], original[1]), reproduced=paired(current[0], current[1]),
        comparison=compare_arrays(current, original, evaluator.metrics),
    )


def execution_metrics(means, metrics, observations):
    values = dict(zip(metrics, means[0]))  # Published display is the USA.
    result = {}
    for name, top, bottom in (
        ("blocked_positive", "positive_value_blocked_fraction", "positive_value_fraction"),
        ("largest_donor_executed", "largest_donor_executed_fraction", "largest_donor_fraction"),
    ):
        numerator, denominator = round(values[top] * observations), round(values[bottom] * observations)
        require(abs(values[top] * observations - numerator) < 1e-6
                and abs(values[bottom] * observations - denominator) < 1e-6, "Counts are not integral")
        result[name] = dict(numerator=numerator, denominator=denominator, percent=100 * numerator / denominator)
    result["fund_invested"] = dict(numerator=values["J"], denominator=values["B"], percent=100 * values["J"] / values["B"])
    return result


def replay_risk(raw, workers):
    base = raw / "cost-mechanism-h6-20261212"
    saved = read_json(base / "paired-summary.json")
    provenance = read_json(base / "provenance.json")
    require(saved["paths"] == 4096 and saved["costs"] == [0, .1], "Unexpected fixed-fee experiment")
    values, hashes = [], []
    for fee in saved["costs"]:
        evaluator = ProjectCountryEvaluator(n=3, paths=saved["paths"], seed=saved["seed"], years=saved["years"],
            workers=workers, rules=[saved["rule"]], rule_cost=fee, forecast_horizon=saved["forecast_horizon"])
        require(json_form(evaluator.config) == provenance["config"], "Risk economic configuration changed")
        require(evaluator.forecast_spec == provenance["forecast"], "Risk forecast changed")
        require(metric_order_matches(evaluator.metrics, saved["metrics"]), "Risk metric order changed")
        current_hashes = {key: array_digest(getattr(evaluator, key)) for key in ("initial", "tape", "projects", "country")}
        for key in ("initial", "tape", "projects"):
            require(current_hashes[key] == provenance["random_sha256"][key], f"Risk {key} random input changed")
        require(current_hashes["country"] == provenance["country_sha256"], "Risk country inputs changed")
        current_hashes["power_values"] = array_digest(evaluator.politics.power_values)
        current_hashes["power_values_matches_recorded"] = current_hashes["power_values"] == provenance["power_values_sha256"]
        hashes.append(current_hashes)
        values.append(evaluator.outcomes(np.asarray(saved["finance_policy"], dtype=float), pathwise=True)[0])
    current = np.stack(values)
    original = np.stack([np.load(base / name, allow_pickle=False) for name in ("paths-cost0.npy", "paths-cost_high.npy")])
    def counts(data):
        difference = data[1, :, :, 2].sum(axis=1) - data[0, :, :, 2].sum(axis=1)
        return dict(positive=int((difference > 1e-8).sum()), negative=int((difference < -1e-8).sum()),
                    unchanged=int((np.abs(difference) <= 1e-8).sum()))
    require(counts(original) == dict(positive=saved["positive_paths"], negative=saved["negative_paths"],
                                   unchanged=saved["unchanged_paths"]), "Archived risk counts disagree with paths")
    observations = saved["paths"] * saved["years"]
    return dict(case="risk", source_directory=str(base.relative_to(raw)), catalog_size=1,
        settings={k: saved[k] for k in ("paths", "seed", "years", "forecast_horizon", "costs", "rule", "finance_policy")},
        input_files_sha256={name: digest(base / name) for name in
                            ("paired-summary.json", "provenance.json", "paths-cost0.npy", "paths-cost_high.npy")},
        recorded_provenance=provenance, input_hashes=hashes,
        original=paired(original[1], original[0]), reproduced=paired(current[1], current[0]),
        original_counts=counts(original), reproduced_counts=counts(current), unchanged_tolerance=1e-8,
        original_execution_metrics=execution_metrics(original[0].mean(axis=0), evaluator.metrics, observations),
        reproduced_execution_metrics=execution_metrics(current[0].mean(axis=0), evaluator.metrics, observations),
        comparison=compare_arrays(current, original, evaluator.metrics))


def runtime_metadata(raw):
    compiler = os.environ.get("CXX", "g++")
    packages = {}
    for package in ("numpy", "scipy"):
        try:
            packages[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            packages[package] = None
    files = ["scripts/replay_project_graphs.py", "solvers/project_country.py", "solvers/project_kernel.cpp",
             "solvers/project_economy.py", "solvers/project_coordination.py", "solvers/fast_country.py",
             "versions/v9/politics.py", "versions/v8/politics.py", "versions/v7/economy.py", "versions/v7/politics.py",
             "versions/v6/country_model.py"]
    result = dict(python=sys.version, platform=platform.platform(), packages=packages,
        compiler=subprocess.check_output([compiler, "--version"], text=True).splitlines()[0],
        source_sha256={name: digest(ROOT / name) for name in files})
    try:
        result["git_commit"] = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        result["git_commit"] = None
    reference = raw / "cost-mechanism-h6-20261212/provenance.json"
    if reference.is_file():
        saved = read_json(reference)
        result["recorded_environment_source"] = str(reference.relative_to(raw))
        result["recorded_environment"] = {key: saved[key] for key in ("python_version", "numpy_version", "compiler")}
        result["environment_mismatches"] = {
            "python": sys.version != saved["python_version"],
            "numpy": packages["numpy"] != saved["numpy_version"],
            "compiler": result["compiler"] != saved["compiler"],
        }
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", required=True, type=Path, help="Extracted ai-race-project-v9 directory")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--case", action="append", choices=[*CASES, "risk"], help="Repeat for several cases; default is all")
    args = parser.parse_args(argv)
    if args.workers < 1:
        parser.error("--workers must be positive")
    raw = args.raw.resolve()
    require(raw.is_dir(), "--raw must be an extracted release directory")
    args.out.mkdir(parents=True, exist_ok=True)
    metadata = runtime_metadata(raw)
    metadata.update(scope="Frozen selected comparisons only; no training search or renewed optimality certification.",
                    confidence_interval="Paired normal approximation, 1.96 SE, each comparison's baseline mean as denominator; not model or runtime uncertainty.",
                    raw_directory=str(raw), workers=args.workers)
    save_json(args.out / "metadata.json", metadata)
    summaries = []
    for key in dict.fromkeys(args.case or [*CASES, "risk"]):
        started = time.monotonic()
        result = replay_risk(raw, args.workers) if key == "risk" else replay_shared(key, raw, args.workers)
        result["seconds"] = time.monotonic() - started
        save_json(args.out / f"{key}.json", result)
        summary = {k: result[k] for k in ("case", "original", "reproduced", "seconds")}
        summary["gdp_paths_changed"] = result["comparison"]["gdp_paths_changed"]
        if key == "risk":
            summary.update(original_counts=result["original_counts"], reproduced_counts=result["reproduced_counts"])
        summaries.append(summary)
        save_json(args.out / "summary.json", summaries)
        print(json.dumps(summary, allow_nan=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
