#!/usr/bin/env python3
"""Exhaustive shared-rule agreements for v9, not arbitrary joint strategies."""
from __future__ import annotations

import json
import math
from pathlib import Path
import time

import numpy as np

from .exhaustive import atomic_json
from .project_exhaustive import (COMPLEXITY, POLITICAL_BASE, build_evaluator, family_grid, family_name,
                                 paired_pathwise, parse_args, project_space, run_manifest, sha, source_hashes)

CRITERIA = {"sum_log_growth": "own", "sum_final_gdp": "gdp", "sum_consumption": "consumption"}
SCOPE = ("Exhaustive identical rule-and-finance agreements (s,s[,s]) in the declared finite class; "
         "not all independent joint policies and not an equilibrium/stability proof")


def shared_profiles(policies, n):
    p = np.asarray(policies, dtype=float)
    if p.ndim != 2 or p.shape[1] != 8 or n not in (2, 3): raise ValueError("bad shared-policy shape")
    return np.repeat(p[:, None, :], n, axis=1)


def best_indices(outcomes, policies, complexity, rule_tables, metrics):
    x = np.asarray(outcomes)
    if x.ndim != 3 or len(x) != len(policies) or not np.isfinite(x).all():
        raise ValueError("complete finite outcome tensor required")
    static = np.array([len(np.unique(t)) == 1 for t in rule_tables])[np.asarray(policies)[:, 7].astype(int)]
    if not static.any(): raise ValueError("constant-rule comparator is missing")
    answer = {}
    for criterion, metric in CRITERIA.items():
        scores = x[:, :, list(metrics).index(metric)].sum(axis=1)
        def winner(mask):
            eligible = np.flatnonzero(mask); top = scores[eligible].max()
            ties = eligible[scores[eligible] == top]
            return int(min(ties, key=lambda i: (*map(int, complexity[i]), i)))
        a = winner(np.ones(len(scores), dtype=bool)); b = winner(static)
        answer[criterion] = dict(best_index=a, static_index=b,
                                 best_training_score=float(scores[a]), static_training_score=float(scores[b]),
                                 training_gain=float(scores[a] - scores[b]), metric=metric)
    return answer


def paired_aggregate(a, b, field):
    d = a[:, :, field].sum(axis=1) - b[:, :, field].sum(axis=1)
    return dict(candidate_mean=float(a[:, :, field].sum(axis=1).mean()),
                baseline_mean=float(b[:, :, field].sum(axis=1).mean()),
                mean_difference=float(d.mean()),
                paired_standard_error=float(d.std(ddof=1) / math.sqrt(len(d))) if len(d) > 1 else None)


def run_case(out, *, n, rule_class, valuation, cost, finance, paths, heldout_paths, seed,
             years, workers, chunk=64, env="base", nominal=True, forecast_horizon=12, forecast_credit=True):
    out = Path(out); out.mkdir(parents=True, exist_ok=False); started = time.monotonic()
    settings = dict(n=n, rule_class=rule_class, valuation=valuation, cost=cost, seed=seed, years=years,
                    workers=workers, env=env, nominal=nominal, forecast_horizon=forecast_horizon,
                    forecast_credit=forecast_credit)
    e = build_evaluator(paths=paths, **settings)
    p, mult, complexity, raw, tables = project_space(e.rules, finance)
    metrics = list(e.metrics)
    np.savez(out / "policy_space.npz", policies=p, multiplicity=mult, complexity=complexity, rule_tables=tables)
    manifest = dict(version="v9", kind="coordination", rule_class=rule_class, valuation=valuation,
                    rule_cost=cost, finance=finance, countries=list(e.ref.COUNTRIES[:n]), paths=paths,
                    heldout_paths=heldout_paths, seed=seed, heldout_seed=seed + 991237, years=years,
                    workers=e.actual_workers, environment=env, nominal=nominal, config=e.config,
                    rules=e.rules, political_base=POLITICAL_BASE, forecast_spec=e.forecast_spec, metrics=metrics,
                    forecast_horizon=forecast_horizon, forecast_credit=forecast_credit,
                    canonical_policies_per_player=len(p), raw_policies_per_player=raw,
                    complexity=COMPLEXITY, criteria=CRITERIA, source_sha256=source_hashes(), scope=SCOPE)
    atomic_json(out / "manifest.json", manifest)
    training = np.lib.format.open_memmap(out / "training-outcomes.npy", mode="w+", dtype=np.float64,
                                        shape=(len(p), n, len(metrics)))
    training[:] = np.nan
    for lo in range(0, len(p), chunk):
        hi = min(len(p), lo + chunk)
        training[lo:hi] = e.outcomes(shared_profiles(p[lo:hi], n)); training.flush()
        progress = dict(phase="full_shared_sweep", completed=hi, total=len(p),
                        profiles_per_second=hi / max(time.monotonic() - started, 1e-9))
        atomic_json(out / "progress.json", progress); print(json.dumps(progress), flush=True)
    selections = best_indices(training, p, complexity, tables, metrics)
    atomic_json(out / "training-selections.json", selections)
    # Freeze all selected indices before constructing/evaluating held-out paths.
    ids = sorted({v[k] for v in selections.values() for k in ("best_index", "static_index")})
    fresh = build_evaluator(paths=heldout_paths, **dict(settings, seed=seed + 991237))
    heldout = fresh.outcomes(shared_profiles(p[ids], n), pathwise=True)
    np.save(out / "heldout-selected.npy", heldout, allow_pickle=False)
    atomic_json(out / "heldout-indices.json", dict(indices=ids, seed=fresh.seed, paths=heldout_paths,
                                                  selection_frozen=True))
    lookup = {gid: heldout[i] for i, gid in enumerate(ids)}
    validation = {}
    for criterion, row in selections.items():
        a, b = lookup[row["best_index"]], lookup[row["static_index"]]
        validation[criterion] = dict(best_index=row["best_index"], static_index=row["static_index"],
                                    aggregate=paired_aggregate(a, b, metrics.index(row["metric"])),
                                    **paired_pathwise(a, b, metrics))
    files = ["policy_space.npz", "training-outcomes.npy", "training-selections.json",
             "heldout-selected.npy", "heldout-indices.json"]
    result = dict(status="finished", version="v9", rule_class=rule_class, valuation=valuation,
                  rule_cost=cost, finance=finance, countries=manifest["countries"],
                  completed_strategies=len(p), raw_strategies=raw, training=selections, heldout=validation,
                  files_sha256={f: sha(out / f) for f in files}, elapsed_seconds=time.monotonic() - started,
                  scope=SCOPE)
    atomic_json(out / "result.json", result)
    atomic_json(out / "progress.json", dict(status="finished", completed=len(p), total=len(p)))
    return result


def main(argv=None):
    args = parse_args(argv, coordination=True); grid = family_grid(args)
    args.out.mkdir(parents=True, exist_ok=False)
    manifest = run_manifest(args, "coordination", len(grid)); manifest.update(criteria=CRITERIA, scope=SCOPE)
    atomic_json(args.out / "manifest.json", manifest); done = []
    for valuation, cls, cost, n in grid:
        name = family_name(valuation, cls, cost, n)
        atomic_json(args.out / "progress.json", dict(status="running", completed=len(done), total=len(grid), active=name))
        row = run_case(args.out / name, n=n, rule_class=cls, valuation=valuation, cost=cost, finance=args.finance,
                       paths=args.paths, heldout_paths=args.heldout_paths, seed=args.seed, years=args.years,
                       workers=args.workers, chunk=args.chunk, env=args.environment, nominal=not args.ppp,
                       forecast_horizon=args.forecast_horizon, forecast_credit=not args.no_forecast_credit)
        done.append(dict(case=name, **row)); atomic_json(args.out / "summary.json", done)
    finish = dict(status="finished", completed=len(done), total=len(grid), all_cases_run=len(done) == len(grid))
    atomic_json(args.out / "progress.json", finish); atomic_json(args.out / "completed.json", finish)


if __name__ == "__main__": main()
