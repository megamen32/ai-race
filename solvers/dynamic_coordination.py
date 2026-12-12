#!/usr/bin/env python3
"""Exhaustive shared-policy agreements, distinct from unilateral Nash checks.

Every country uses the same rule and financing policy, while its resources,
political state and realized decisions remain country-specific. The sweep
covers this symmetric agreement class, not all independent joint policies.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import time

import numpy as np

from .dynamic_country import DynamicCountryEvaluator, DYNAMIC_METRICS
from .dynamic_exhaustive import (COMPLEXITY, POLITICAL_BASE, cost_label,
                                 dynamic_space, remap_profile, source_hashes)
from .exhaustive import atomic_json
from .fast_country import ROOT
from versions.v8.politics import normalize_rule, rules as all_rules

CRITERIA = {
    "sum_log_growth": dict(field=0, units="sum of discounted log GDP ratios",
                           weighting="equal country weights"),
    "sum_final_gdp": dict(field=2, units="billion constant 2025 US dollars",
                          weighting="sum of economic output; larger economies have larger weight"),
}
SCOPE = ("All identical rule-and-finance agreements (s,s[,s]) in the declared finite class; "
         "not a global optimum over independent country policies or a Nash certificate")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def static_mask(policies, rules):
    p = np.asarray(policies)
    if p.ndim != 2 or p.shape[1] != 8:
        raise ValueError("policies must have shape (strategies, 8)")
    ids = p[:, 7].astype(int)
    if np.any(ids != p[:, 7]) or np.any(ids < 0) or np.any(ids >= len(rules)):
        raise ValueError("invalid rule index")
    constant = np.array([len(set(normalize_rule(rule))) == 1 for rule in rules])
    return constant[ids]


def social_scores(outcomes, criterion):
    """Sum countries, retaining any profile/path leading dimensions."""
    x = np.asarray(outcomes, dtype=float)
    if x.ndim < 2 or x.shape[-1] != len(DYNAMIC_METRICS) or not np.isfinite(x).all():
        raise ValueError("finite country outcomes with all dynamic metrics required")
    if criterion not in CRITERIA:
        raise ValueError("unknown social criterion")
    return x[..., CRITERIA[criterion]["field"]].sum(axis=-1)


def select_training(outcomes, policies, complexity, rules):
    """Exact floating-score maxima; simplify only exact ties, never near ties."""
    x, p, c = np.asarray(outcomes), np.asarray(policies), np.asarray(complexity)
    if x.ndim != 3 or x.shape[0] != len(p) or c.shape[0] != len(p):
        raise ValueError("training shapes do not match")
    mask = static_mask(p, rules)
    if not mask.any():
        raise ValueError("the comparison class must contain a constant rule")

    def best(scores, eligible):
        idx = np.flatnonzero(eligible)
        top = float(scores[idx].max())
        tied = idx[scores[idx] == top]
        return int(min(tied, key=lambda i: (*map(int, c[i]), int(i))))

    result = {}
    for criterion, definition in CRITERIA.items():
        scores = social_scores(x, criterion)
        i = best(scores, np.ones(len(p), dtype=bool))
        j = best(scores, mask)
        result[criterion] = dict(best_index=i, static_index=j,
                                 best_training_score=float(scores[i]),
                                 static_training_score=float(scores[j]),
                                 training_gain=float(scores[i] - scores[j]),
                                 definition=definition)
    return result


def paired_summary(candidate, baseline, criterion):
    """SE of each aggregate paired difference, preserving country covariance."""
    a, b = np.asarray(candidate, dtype=float), np.asarray(baseline, dtype=float)
    if a.shape != b.shape or a.ndim != 3 or not len(a):
        raise ValueError("paired outcomes must have equal (paths, countries, metrics) shapes")
    sa, sb = social_scores(a, criterion), social_scores(b, criterion)
    field = CRITERIA[criterion]["field"]
    ca, cb = a[:, :, field], b[:, :, field]
    delta, country_delta = sa - sb, ca - cb
    paths = len(a)
    return dict(
        paths=paths, criterion=criterion, definition=CRITERIA[criterion],
        aggregate=dict(candidate_mean=float(sa.mean()), baseline_mean=float(sb.mean()),
                       mean_difference=float(delta.mean()),
                       paired_standard_error=float(delta.std(ddof=1)/math.sqrt(paths)) if paths > 1 else None),
        per_country=dict(candidate_mean=ca.mean(axis=0).tolist(), baseline_mean=cb.mean(axis=0).tolist(),
                         mean_difference=country_delta.mean(axis=0).tolist(),
                         paired_standard_error=(country_delta.std(axis=0, ddof=1)/math.sqrt(paths)).tolist()
                         if paths > 1 else None),
        selection_frozen=True,
        scope="Paired fresh-sample comparison; no heldout reselection or population-wide optimality claim")


def shared_profiles(policies, n):
    p = np.asarray(policies, dtype=float)
    if p.ndim != 2 or p.shape[1] != 8 or n not in (2, 3):
        raise ValueError("invalid shared policies/country count")
    return np.repeat(p[:, None, :], n, axis=1)


def scan_shared(evaluator, policies, out, chunk=256, on_progress=None):
    """Persist every score in a bounded batch sweep, with explicit completion."""
    if chunk < 1:
        raise ValueError("chunk must be positive")
    out = Path(out)
    dest = out / "training-outcomes.npy"
    scores = np.lib.format.open_memmap(dest, mode="w+", dtype=np.float64,
                                      shape=(len(policies), evaluator.n, len(DYNAMIC_METRICS)))
    scores[:] = np.nan
    started = time.monotonic()
    for lo in range(0, len(policies), chunk):
        hi = min(len(policies), lo + chunk)
        scores[lo:hi] = evaluator.outcomes(shared_profiles(policies[lo:hi], evaluator.n))
        scores.flush()
        progress = dict(phase="training_full_sweep", completed=hi, total=len(policies),
                        profiles_per_second=hi/max(time.monotonic()-started, 1e-9))
        atomic_json(out / "progress.json", progress)
        if on_progress is not None:
            on_progress(progress)
    if not np.isfinite(scores).all():
        raise ArithmeticError("incomplete or nonfinite shared-policy sweep")
    return scores


def validate_frozen(fresh, policies, selections, out):
    """Evaluate only previously selected indices; never search heldout paths."""
    indices = sorted({int(row[key]) for row in selections.values()
                      for key in ("best_index", "static_index")})
    if any(i < 0 or i >= len(policies) for i in indices):
        raise ValueError("frozen selection outside strategy space")
    profile = shared_profiles(np.asarray(policies)[indices], fresh.n)
    outcomes = fresh.outcomes(profile, pathwise=True)
    if outcomes.shape != (len(indices), fresh.paths, fresh.n, len(DYNAMIC_METRICS)):
        raise ArithmeticError("unexpected heldout shape")
    out = Path(out)
    np.save(out / "heldout-selected.npy", outcomes, allow_pickle=False)
    atomic_json(out / "heldout-selected-indices.json", dict(indices=indices, seed=fresh.seed,
                                                           paths=fresh.paths, selection_frozen=True))
    by_index = {i: outcomes[k] for k, i in enumerate(indices)}
    results = {}
    for criterion, row in selections.items():
        i, j = row["best_index"], row["static_index"]
        results[criterion] = dict(best_index=i, static_index=j,
                                 **paired_summary(by_index[i], by_index[j], criterion))
    return results, by_index


def equilibrium_comparisons(root, *, n, cost, env, nominal, years, fresh,
                           policies, selections, selected_outcomes, out):
    """Read an available frozen equilibrium snapshot; do not wait or reselect."""
    if root is None:
        return None
    family = Path(root) / f"dynamic-cost-{cost_label(cost)}-{n}"
    manifest_path = family / "manifest.json"
    if not manifest_path.is_file():
        return dict(status="not_ready", source=str(family))
    manifest = json.loads(manifest_path.read_text())
    checks = (manifest.get("environment") == env, manifest.get("nominal") == nominal,
              manifest.get("years") == years, manifest.get("rule_cost") == cost,
              manifest.get("political_base") == POLITICAL_BASE,
              len(manifest.get("countries", [])) == n)
    current_hashes = source_hashes()
    source_ok = all(manifest.get("source_sha256", {}).get(k) == v for k, v in current_hashes.items())
    if not all(checks) or not source_ok:
        return dict(status="incompatible", source=str(family),
                    reason="equilibrium model/configuration/source hashes differ")
    result = dict(status="snapshot", source=str(family), objectives={})
    for objective in ("relative", "growth", "consumption"):
        path = family / objective / "result.json"
        if not path.is_file():
            result["objectives"][objective] = dict(status="not_ready")
            continue
        row = json.loads(path.read_text())
        if row.get("selected_profile") is None:
            result["objectives"][objective] = dict(status="no_selected_pure_profile")
            continue
        profile = remap_profile(row["selected_profile"], manifest["rules"], fresh.rules)
        if profile.shape != (n, 8):
            raise ValueError("equilibrium profile has wrong country count")
        eq = fresh.outcomes(profile, pathwise=True)[0]
        name = f"heldout-equilibrium-{objective}.npy"
        np.save(Path(out) / name, eq, allow_pickle=False)
        comparisons = {criterion: paired_summary(selected_outcomes[choice["best_index"]], eq, criterion)
                       for criterion, choice in selections.items()}
        result["objectives"][objective] = dict(
            status="compared", equilibrium_objective=objective,
            source_result_sha256=sha256(path), equilibrium_policy=profile.tolist(),
            outcomes_file=name, outcomes_sha256=sha256(Path(out)/name), comparisons=comparisons,
            scope="Comparison with frozen equilibrium candidate; shared agreement is not certified stable")
    return result


def run_case(out, *, n, cost, paths, heldout_paths, seed, years, workers,
             env="base", nominal=True, chunk=256, equilibria=None, on_progress=None):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    e = DynamicCountryEvaluator(n=n, env=env, paths=paths, seed=seed, years=years,
                               workers=workers, rule_cost=cost, political_base=POLITICAL_BASE,
                               nominal=nominal)
    p, multiplicity, complexity, raw = dynamic_space(e)
    mask = static_mask(p, e.rules)
    if len(p) != 3726 or int(mask.sum()) != 414:
        raise ArithmeticError("unexpected shared strategy class; review the declared enumeration")
    np.savez(out / "policy-space.npz", policies=p, multiplicity=multiplicity,
             complexity=complexity, constant_rule=mask)
    hashes = source_hashes()
    hashes["solvers/dynamic_coordination.py"] = sha256(Path(__file__))
    manifest = dict(countries=list(e.ref.COUNTRIES[:n]), paths=paths, heldout_paths=heldout_paths,
                    seed=seed, heldout_seed=seed+991237, years=years, workers=e.actual_workers,
                    environment=env, nominal=nominal, rule_cost=cost, rules=e.rules,
                    political_base=POLITICAL_BASE, metrics=list(DYNAMIC_METRICS),
                    strategies=len(p), static_strategies=int(mask.sum()), raw_strategies=raw,
                    criteria=CRITERIA, complexity=COMPLEXITY,
                    tie_break="Maximum floating score; exact ties use lexicographic complexity then index",
                    source_sha256=hashes, scope=SCOPE)
    atomic_json(out / "manifest.json", manifest)
    training = scan_shared(e, p, out, chunk, on_progress)
    selections = select_training(training, p, complexity, e.rules)
    # Freeze and persist both decisions BEFORE requesting any heldout outcomes.
    atomic_json(out / "training-selections.json", selections)
    atomic_json(out / "progress.json", dict(phase="frozen_heldout", completed=len(p), total=len(p)))
    fresh = DynamicCountryEvaluator(n=n, env=env, paths=heldout_paths, seed=seed+991237,
                                   years=years, workers=workers, rule_cost=cost,
                                   political_base=POLITICAL_BASE, nominal=nominal)
    heldout, selected_outcomes = validate_frozen(fresh, p, selections, out)
    for criterion, row in selections.items():
        for label, key in (("best", "best_index"), ("static", "static_index")):
            i = row[key]
            row[label] = dict(index=i, policy=p[i].tolist(), rule=e.rules[int(p[i, 7])],
                              constant_rule=bool(mask[i]), complexity=complexity[i].tolist(),
                              per_country_training_outcomes=training[i].tolist())
    comparison = equilibrium_comparisons(
        equilibria, n=n, cost=cost, env=env, nominal=nominal, years=years,
        fresh=fresh, policies=p, selections=selections,
        selected_outcomes=selected_outcomes, out=out)
    files = ("policy-space.npz", "training-outcomes.npy", "training-selections.json",
             "heldout-selected.npy", "heldout-selected-indices.json")
    result = dict(status="finished", countries=manifest["countries"], rule_cost=cost,
                  completed_strategies=len(p), static_strategies=int(mask.sum()),
                  training=selections, heldout=heldout, equilibrium_comparison=comparison,
                  files_sha256={f: sha256(out/f) for f in files},
                  elapsed_seconds=time.monotonic()-started, scope=SCOPE)
    atomic_json(out / "result.json", result)
    atomic_json(out / "progress.json", dict(status="finished", completed=len(p), total=len(p)))
    return result


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--paths", type=int, default=1024)
    parser.add_argument("--heldout-paths", type=int, default=4096)
    parser.add_argument("--years", type=int, default=60)
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--seed", type=int, default=20261211)
    parser.add_argument("--costs", nargs="+", type=float, default=[0., .02, .10])
    parser.add_argument("--countries", choices=["both", "2", "3"], default="both")
    parser.add_argument("--environment", default="base")
    parser.add_argument("--ppp", action="store_true")
    parser.add_argument("--chunk", type=int, default=256)
    parser.add_argument("--equilibria", type=Path)
    args = parser.parse_args(argv)
    if min(args.paths, args.heldout_paths, args.years, args.workers, args.chunk) < 1:
        parser.error("paths, heldout-paths, years, workers and chunk must be positive")
    if not args.costs or len(set(args.costs)) != len(args.costs) or any(
            not math.isfinite(c) or not 0 <= c <= 1 for c in args.costs):
        parser.error("costs must be nonempty, distinct finite fractions in [0, 1]")
    return args


def main(argv=None):
    args = parse_args(argv)
    ns = [2, 3] if args.countries == "both" else [int(args.countries)]
    total = len(ns)*len(args.costs)
    args.out.mkdir(parents=True, exist_ok=False)
    hashes = source_hashes()
    hashes["solvers/dynamic_coordination.py"] = sha256(Path(__file__))
    commit = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    atomic_json(args.out/"manifest.json", dict(
        cases=total, country_counts=ns, costs=args.costs, paths=args.paths,
        heldout_paths=args.heldout_paths, seed=args.seed, years=args.years,
        workers=args.workers, criteria=CRITERIA, commit=commit,
        source_sha256=hashes, scope=SCOPE))
    done = []
    for n in ns:
        for cost in args.costs:
            name = f"coordination-cost-{cost_label(cost)}-{n}"

            def progress(row):
                data = dict(status="running", completed_cases=len(done), total_cases=total,
                            active_case=name, **row)
                atomic_json(args.out/"progress.json", data)
                print(json.dumps(data, allow_nan=False), flush=True)

            progress(dict(phase="building_political_tables", completed=0, total=3726))
            result = run_case(args.out/name, n=n, cost=cost, paths=args.paths,
                              heldout_paths=args.heldout_paths, seed=args.seed, years=args.years,
                              workers=args.workers, env=args.environment, nominal=not args.ppp,
                              chunk=args.chunk, equilibria=args.equilibria, on_progress=progress)
            done.append(dict(case=name, **result))
            atomic_json(args.out/"summary.json", done)
    completion = dict(status="finished", completed_cases=len(done), total_cases=total,
                      all_cases_run=len(done)==total)
    atomic_json(args.out/"progress.json", completion)
    atomic_json(args.out/"completed.json", completion)


if __name__ == "__main__":
    main()
