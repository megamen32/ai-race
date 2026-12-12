#!/usr/bin/env python3
"""Freeze v9 training mixtures and exhaust every fresh-sample best response.

Default invocation validates available genuine mixed two-player relative cases.
--include-pure also processes one-by-one supports, explicitly labelled pure.
--audit checks a completed validation artifact without importing the simulator.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
import shutil
import sys
import time

import numpy as np

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
from scripts.audit_dynamic import AuditError, EPSILON, near, read_json, require, verify_sources
from scripts.audit_project import audit_space

SCOPE = ("All deviations against every positive-weight opponent support strategy on one independent finite sample. "
         "Training probabilities are frozen, never refitted on held-out paths. This is not a pure-policy, "
         "population-wide, or arbitrary-policy optimality proof. Mixtures independently randomize over "
         "whole country policies before the simulated race, not over annual actions.")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def json_form(value):
    # Original configs contain tuples; JSON manifests necessarily contain lists.
    return json.loads(json.dumps(value, allow_nan=False))


def write_json(path, data):
    path = Path(path); tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    tmp.replace(path)


def parse_mixture(solution, count):
    raw = solution.get("mixture")
    require(isinstance(raw, list) and len(raw) == 4, "Missing two-player product mixture")
    supports, weights, excluded = [], [], []
    for indices, probs in ((raw[0], raw[1]), (raw[2], raw[3])):
        require(isinstance(indices, list) and isinstance(probs, list) and len(indices) == len(probs)
                and len(indices) > 0 and len(set(indices)) == len(indices), "Invalid or repeated support indices")
        require(all(type(i) is int and 0 <= i < count for i in indices), "Support index outside strategy class")
        w = np.asarray(probs, dtype=float)
        require(np.isfinite(w).all() and np.all(w >= 0), "Non-finite or negative mixture probability")
        require(abs(math.fsum(map(float, w)) - 1.) <= 1e-12, "Mixture weights do not sum to one")
        active = w > 0  # No positive-probability threshold is permitted here.
        require(active.any(), "Empty positive support")
        supports.append([i for i, use in zip(indices, active) if use])
        weights.append([float(p) for p in w[active]])
        excluded.append(int((~active).sum()))
    return dict(supports=supports, weights=weights, exact_zero_entries_removed=excluded,
                classification="pure_support" if all(len(x) == 1 for x in supports) else "mixed_support",
                weight_sums=[math.fsum(w) for w in weights], renormalized=False,
                scope="All strictly positive training weights retained exactly as stored")


def discover(run, include_pure=False, selected_cases=None, repo=REPO):
    require(run.is_dir(), "Training run directory does not exist")
    root = read_json(run / "manifest.json")
    require(root.get("version") == "v9" and root.get("kind") == "equilibrium", "Expected a v9 equilibrium run")
    paths = sorted(run.glob("*/*/result.json")); require(paths, "No completed case results are available")
    requested = set(selected_cases or []); available = set(); cases = []; pure_skipped = []; source_cache = {}
    for path in paths:
        name = str(path.parent.relative_to(run)); available.add(name)
        if requested and name not in requested: continue
        result = read_json(path)
        if result.get("objective") != "relative" or len(result.get("countries", [])) != 2: continue
        solution = result.get("solution", {})
        if solution.get("status") != "certified_finite_sample" or not solution.get("mixture"): continue
        fm = read_json(path.parent.parent / "manifest.json")
        require(fm.get("version") == "v9" and len(fm["countries"]) == 2, "Wrong family for mixed case")
        verify_sources(fm["source_sha256"], repo, source_cache)
        policies, _, raw, _ = audit_space(path.parent.parent, fm)
        mixture = parse_mixture(solution, len(policies))
        if mixture["classification"] == "pure_support" and not include_pure:
            pure_skipped.append(name); continue
        require(result["valuation"] == fm["valuation"] and result["rule_class"] == fm["rule_class"]
                and result["finance"] == fm["finance"] and result["rule_cost"] == fm["rule_cost"],
                "Training result/family configuration mismatch")
        require(solution["global_gap"] <= EPSILON, "Training mixture is not certified at the declared tolerance")
        cases.append(dict(name=name, path=path, family=path.parent.parent, manifest=fm,
                          result=result, mixture=mixture, policies=policies, raw=raw))
    require(not requested or requested <= available, "Requested cases are not completed/available")
    require(cases, "No eligible mixed cases; --include-pure permits degenerate supports")
    return root, cases, dict(available_completed_cases=sorted(available), skipped_pure_cases=pure_skipped,
                            whole_training_run_finished=(run / "completed.json").is_file())


def make_evaluator(manifest, paths, seed, workers):
    from solvers.project_country import ProjectCountryEvaluator
    return ProjectCountryEvaluator(n=2, rules=manifest["rules"], political_base=manifest["political_base"],
                                   valuation=manifest["valuation"], rule_cost=manifest["rule_cost"],
                                   paths=paths, seed=seed, years=manifest["years"], workers=workers,
                                   env=manifest["config"], nominal=manifest["nominal"],
                                   forecast_horizon=manifest["forecast_horizon"], forecast_credit=manifest["forecast_credit"])


def weighted_sum(arrays, weights):
    """Accumulate every component; never prune a small probability."""
    x = np.asarray(arrays, dtype=np.longdouble)
    w = np.asarray(weights, dtype=np.longdouble)
    return np.asarray(np.sum(x * w[:, None], axis=0, dtype=np.longdouble), dtype=float)


def bounds_from_arrays(a, b, value):
    upper, lower = float(np.max(a)), -float(np.max(b))
    require(lower <= value + 1e-10 and value <= upper + 1e-10 and lower <= upper + 1e-10,
            "Mixture value lies outside full-response bounds")
    return dict(value=float(value), lower=lower, upper=upper, global_gap=max(0., upper-lower),
                regrets=[max(0., upper-value), max(0., value-lower)],
                best_indices=[int(np.argmax(a)), int(np.argmax(b))], epsilon=EPSILON,
                passed=max(0., upper-lower) <= EPSILON)


def validate_case(case, out, *, paths=None, workers=16, chunk=32, seed=None, evaluator_factory=make_evaluator):
    fm, policies, mixture = case["manifest"], case["policies"], case["mixture"]
    count, raw = len(policies), case["raw"]
    paths = fm["heldout_paths"] if paths is None else paths
    seed = fm["heldout_seed"] if seed is None else seed
    require(paths > 0 and workers > 0 and chunk > 0, "Positive validation sizes are required")
    require(seed != fm["seed"], "Held-out seed must differ from the training seed")
    e = evaluator_factory(fm, paths, seed, workers)
    require(json_form(e.rules) == fm["rules"] and list(e.metrics) == fm["metrics"]
            and json_form(e.config) == fm["config"] and json_form(e.forecast_spec) == fm["forecast_spec"],
            "Rebuilt evaluator differs from frozen training configuration")
    if hasattr(e, "political_base"):
        require(json_form(e.political_base) == fm["political_base"], "Rebuilt political settings differ")
    out.mkdir(parents=True, exist_ok=False)
    # Snapshot exact inputs, so later completed training cases cannot alter this audit.
    shutil.copyfile(case["path"], out / "training-result.json")
    shutil.copyfile(case["family"] / "manifest.json", out / "training-manifest.json")
    shutil.copyfile(case["family"] / "policy_space.npz", out / "policy_space.npz")
    manifest = dict(version="v9-mixture-validation", case=case["name"], paths=paths, seed=seed,
                    training_seed=fm["seed"], years=fm["years"], workers=e.actual_workers, chunk=chunk,
                    metrics=list(e.metrics), canonical_policies_per_player=count, raw_policies_per_player=raw,
                    frozen_mixture=mixture, evaluator_forecast_spec=e.forecast_spec,
                    input_sha256={f: sha(out/f) for f in ("training-result.json", "training-manifest.json", "policy_space.npz")},
                    source_sha256=fm["source_sha256"], validator_sha256=sha(Path(__file__)), scope=SCOPE)
    write_json(out / "manifest.json", manifest)
    with np.load(out / "policy_space.npz", allow_pickle=False) as data:
        multiplicity = data["multiplicity"].copy()
    started = time.monotonic(); supports, weights = mixture["supports"], mixture["weights"]
    components = [[], []]; scan_records = []; kernel_profiles = 0
    for player in range(2):
        opponent = 1-player
        for component, opponent_index in enumerate(supports[opponent]):
            scores = np.empty(count)
            for lo in range(0, count, chunk):
                hi = min(count, lo+chunk)
                ids = np.empty((hi-lo, 2), dtype=int)
                ids[:, player] = np.arange(lo, hi); ids[:, opponent] = opponent_index
                outcomes = e.outcomes(policies[ids])
                scores[lo:hi] = outcomes[:, player, 0] - outcomes[:, opponent, 0]
                kernel_profiles += hi-lo
                progress = dict(phase="full_response", player=player, component=component,
                                support_components=len(supports[opponent]), done=hi, total=count,
                                raw_covered=int(multiplicity[:hi].sum()),
                                elapsed_seconds=time.monotonic()-started)
                write_json(out / "progress.json", progress)
                print(json.dumps(progress), flush=True)
            stem = f"response-{player}-component-{component:04d}"
            np.save(out / (stem + ".npy"), scores, allow_pickle=False)
            metadata = dict(player=player, opponent_player=opponent, opponent_index=opponent_index,
                            component=component, opponent_weight=weights[opponent][component], objective="relative",
                            completed=count, raw_covered=raw, sha256=sha(out/(stem+".npy")))
            write_json(out / (stem + ".json"), metadata)
            scan_records.append(stem); components[player].append(scores)
    weighted = [weighted_sum(components[player], weights[1-player]) for player in range(2)]
    for player in range(2): np.save(out / f"weighted-response-{player}.npy", weighted[player], allow_pickle=False)
    pairs = list(itertools.product(supports[0], supports[1]))
    support_outcomes = np.empty((len(supports[0]), len(supports[1]), 2, len(e.metrics)))
    support_flat = support_outcomes.reshape(len(pairs), 2, len(e.metrics))
    mixture_path = np.zeros(paths, dtype=np.longdouble)
    product_weights = [np.longdouble(a)*np.longdouble(b) for a in weights[0] for b in weights[1]]
    for lo in range(0, len(pairs), chunk):
        hi = min(len(pairs), lo+chunk)
        x = e.outcomes(policies[np.asarray(pairs[lo:hi])], pathwise=True)
        support_flat[lo:hi] = x.mean(axis=1)
        relative = np.asarray(x[:, :, 0, 0]-x[:, :, 1, 0], dtype=np.longdouble)
        mixture_path += np.sum(relative*np.asarray(product_weights[lo:hi])[:, None], axis=0, dtype=np.longdouble)
        kernel_profiles += hi-lo
    matrix = support_outcomes[:, :, 0, 0] - support_outcomes[:, :, 1, 0]
    value = math.fsum(float(w)*float(v) for w, v in zip(product_weights, matrix.ravel()))
    np.save(out / "support-outcomes.npy", support_outcomes, allow_pickle=False)
    np.save(out / "support-payoffs.npy", matrix, allow_pickle=False)
    np.save(out / "mixture-pathwise-payoff.npy", np.asarray(mixture_path, dtype=float), allow_pickle=False)
    near(value, np.mean(mixture_path), "mixture mean from independent paths")
    statistics = bounds_from_arrays(*weighted, value)
    files = [stem+".npy" for stem in scan_records] + ["weighted-response-0.npy", "weighted-response-1.npy",
              "support-outcomes.npy", "support-payoffs.npy", "mixture-pathwise-payoff.npy"]
    result = dict(status="finished", case=case["name"], classification=mixture["classification"],
                  frozen_mixture=mixture, statistics=statistics, complete_scans=len(scan_records),
                  support_profiles=len(pairs), kernel_profiles=kernel_profiles,
                  value_standard_error=float(np.std(mixture_path, ddof=1)/math.sqrt(paths)) if paths > 1 else None,
                  standard_error_scope="Monte Carlo error of the mixture value, with strategy randomization integrated exactly",
                  selection_frozen=True, paths=paths, seed=seed,
                  files_sha256={name: sha(out/name) for name in files},
                  elapsed_seconds=time.monotonic()-started, scope=SCOPE)
    write_json(out / "result.json", result)
    write_json(out / "progress.json", dict(status="finished", complete_scans=len(scan_records)))
    return result


def audit_case(out, repo=REPO):
    m, result = read_json(out/"manifest.json"), read_json(out/"result.json")
    require(m["version"] == "v9-mixture-validation" and result["status"] == "finished", "Incomplete mixed-validation case")
    for name in ("training-result.json", "training-manifest.json", "policy_space.npz"):
        require(sha(out/name) == m["input_sha256"][name], f"Frozen input hash mismatch: {name}")
    source, fm = read_json(out/"training-result.json"), read_json(out/"training-manifest.json")
    verify_sources(m["source_sha256"], repo, {})
    require(m["source_sha256"] == fm["source_sha256"], "Input source manifests disagree")
    p, _, raw, _ = audit_space(out, fm); count = len(p)
    frozen = parse_mixture(source["solution"], count)
    require(m["frozen_mixture"] == result["frozen_mixture"] == frozen, "Heldout probabilities were changed or truncated")
    require(m["seed"] != fm["seed"] and result["seed"] == m["seed"] and result["paths"] == m["paths"], "Wrong heldout sample")
    require(result["selection_frozen"] is True and result["classification"] == frozen["classification"], "False mixture classification")
    supports, weights = frozen["supports"], frozen["weights"]
    components = [[], []]; expected_stems = set()
    for player in range(2):
        for component, index in enumerate(supports[1-player]):
            stem = f"response-{player}-component-{component:04d}"; expected_stems.add(stem)
            metadata = read_json(out/(stem+".json")); path = out/(stem+".npy")
            require(metadata["player"] == player and metadata["opponent_player"] == 1-player
                    and metadata["component"] == component and metadata["opponent_index"] == index
                    and metadata["opponent_weight"] == weights[1-player][component]
                    and metadata["completed"] == count and metadata["raw_covered"] == raw
                    and metadata["objective"] == "relative", "Incomplete or mismatched response component")
            require(sha(path) == metadata["sha256"] == result["files_sha256"][path.name], "Response component hash mismatch")
            vector = np.load(path, allow_pickle=False)
            require(vector.shape == (count,) and np.isfinite(vector).all(), "Invalid full-response vector")
            components[player].append(vector)
    require({p.stem for p in out.glob("response-*-component-*.json")} == expected_stems
            and {p.stem for p in out.glob("response-*-component-*.npy")} == expected_stems,
            "Missing or unexpected response component")
    require(result["complete_scans"] == len(expected_stems), "Wrong completed component count")
    extras = {"weighted-response-0.npy", "weighted-response-1.npy", "support-outcomes.npy", "support-payoffs.npy", "mixture-pathwise-payoff.npy"}
    require(set(result["files_sha256"]) == {stem+".npy" for stem in expected_stems} | extras, "Incomplete result digest list")
    for name in extras: require(sha(out/name) == result["files_sha256"][name], f"Output hash mismatch: {name}")
    weighted = []
    for player in range(2):
        # Independent scalar summation, not the validator's vectorized helper.
        expected = np.array([math.fsum(float(w)*float(v[i]) for w, v in zip(weights[1-player], components[player]))
                             for i in range(count)])
        recorded = np.load(out/f"weighted-response-{player}.npy", allow_pickle=False)
        near(recorded, expected, "weighted responses include every positive support component")
        weighted.append(recorded)
    shape = (len(supports[0]), len(supports[1])); outcomes = np.load(out/"support-outcomes.npy", allow_pickle=False)
    require(outcomes.shape == (*shape, 2, len(m["metrics"])) and np.isfinite(outcomes).all(), "Wrong support outcome tensor")
    matrix = np.load(out/"support-payoffs.npy", allow_pickle=False)
    near(matrix, outcomes[:, :, 0, 0]-outcomes[:, :, 1, 0], "support relative payoffs")
    for j in range(len(supports[1])): near(components[0][j][supports[0]], matrix[:, j], "A support/response consistency")
    for i in range(len(supports[0])): near(components[1][i][supports[1]], -matrix[i, :], "B support/response consistency")
    value = math.fsum(weights[0][i]*weights[1][j]*float(matrix[i, j])
                      for i, j in itertools.product(range(shape[0]), range(shape[1])))
    near(value, math.fsum(w*float(weighted[0][i]) for i, w in zip(supports[0], weights[0])), "mixture value from A responses")
    near(value, -math.fsum(w*float(weighted[1][i]) for i, w in zip(supports[1], weights[1])), "mixture value from B responses")
    upper, lower = float(max(weighted[0])), -float(max(weighted[1]))
    require(lower <= value+1e-10 and value <= upper+1e-10 and lower <= upper+1e-10, "Crossing mixture bounds")
    expected_stats = dict(value=value, lower=lower, upper=upper, global_gap=max(0., upper-lower),
                          regrets=[max(0., upper-value), max(0., value-lower)])
    for key, expected in expected_stats.items(): near(result["statistics"][key], expected, key)
    require(result["statistics"]["epsilon"] == EPSILON
            and result["statistics"]["passed"] is (expected_stats["global_gap"] <= EPSILON)
            and result["statistics"]["best_indices"] == [int(x.argmax()) for x in weighted], "Wrong finite-sample certificate")
    pathwise = np.load(out/"mixture-pathwise-payoff.npy", allow_pickle=False)
    require(pathwise.shape == (m["paths"],) and np.isfinite(pathwise).all(), "Wrong mixture pathwise values")
    near(pathwise.mean(), value, "pathwise mixture mean")
    if len(pathwise) > 1: near(result["value_standard_error"], pathwise.std(ddof=1)/math.sqrt(len(pathwise)), "mixture value SE")
    else: require(result["value_standard_error"] is None, "SE unavailable for one path")
    require(result["support_profiles"] == shape[0]*shape[1], "Missing support profiles")
    return dict(case=m["case"], integrity_passed=True, passed=expected_stats["global_gap"] <= EPSILON,
                classification=frozen["classification"], support_sizes=list(shape),
                complete_scans=len(expected_stems), **expected_stats, scope=SCOPE)


def audit_run(run, repo=REPO):
    m, complete, summary = read_json(run/"manifest.json"), read_json(run/"completed.json"), read_json(run/"summary.json")
    require(m["version"] == "v9-mixture-validation" and complete["status"] == "finished"
            and complete["completed"] == complete["total"] == len(m["cases"]), "Incomplete validation run")
    require(len(summary) == len(m["cases"]) and {r["case"] for r in summary} == set(m["cases"]), "Missing or duplicated case results")
    require({str(p.parent.relative_to(run)) for p in run.glob("*/*/result.json")} == set(m["cases"]), "Missing validation case files")
    results = []
    for row in summary:
        stored = read_json(run/row["case"]/"result.json")
        require(stored == row, "Validation summary/result mismatch")
        results.append(audit_case(run/row["case"], repo))
    return dict(integrity_passed=True, all_cases_certified=all(r["passed"] for r in results), cases=len(results),
                mixed_cases=sum(r["classification"] == "mixed_support" for r in results),
                pure_support_cases=sum(r["classification"] == "pure_support" for r in results), results=results, scope=SCOPE)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True); parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--paths", type=int); parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--chunk", type=int, default=32); parser.add_argument("--seed", type=int)
    parser.add_argument("--cases", nargs="+"); parser.add_argument("--include-pure", action="store_true")
    parser.add_argument("--audit", action="store_true"); parser.add_argument("--repo", type=Path, default=REPO)
    args = parser.parse_args(argv)
    if args.audit:
        try: report = audit_run(args.run, args.repo)
        except (AuditError, OSError, ValueError, TypeError, KeyError) as exc:
            report = dict(integrity_passed=False, all_cases_certified=False, error=str(exc), scope=SCOPE)
        args.out.parent.mkdir(parents=True, exist_ok=True); write_json(args.out, report)
        print(json.dumps({k: v for k, v in report.items() if k != "results"}, ensure_ascii=False))
        return 0 if report["integrity_passed"] and report["all_cases_certified"] else 2
    if args.repo.resolve() != REPO.resolve():
        parser.error("a different --repo source tree is supported only with --audit; "
                     "run calculations from the checkout matching the training source hashes")
    if min(args.workers, args.chunk, args.paths if args.paths is not None else 1) < 1:
        parser.error("paths/workers/chunk must be positive")
    try: root, cases, snapshot = discover(args.run, args.include_pure, args.cases, args.repo)
    except (AuditError, OSError, ValueError, KeyError, TypeError) as exc: parser.error(str(exc))
    args.out.mkdir(parents=True, exist_ok=False)
    manifest = dict(version="v9-mixture-validation", cases=[c["name"] for c in cases],
                    training_run_manifest_sha256=sha(args.run/"manifest.json"), input_snapshot=snapshot,
                    validator_sha256=sha(Path(__file__)), paths_override=args.paths, seed_override=args.seed,
                    include_pure=args.include_pure, scope=SCOPE)
    write_json(args.out/"manifest.json", manifest); done = []
    for case in cases:
        write_json(args.out/"progress.json", dict(status="running", completed=len(done), total=len(cases), active=case["name"]))
        row = validate_case(case, args.out/case["name"], paths=args.paths, seed=args.seed,
                            workers=args.workers, chunk=args.chunk)
        done.append(row); write_json(args.out/"summary.json", done)
    finish = dict(status="finished", completed=len(done), total=len(cases))
    write_json(args.out/"progress.json", finish); write_json(args.out/"completed.json", finish)
    report = audit_run(args.out, args.repo); write_json(args.out/"independent-audit.json", report)
    print(json.dumps({k: v for k, v in report.items() if k != "results"}, ensure_ascii=False))
    return 0 if report["all_cases_certified"] else 2


if __name__ == "__main__": sys.exit(main())
