#!/usr/bin/env python3
"""Full finite-class search for climate-contingent constitutions.

Static rules are a strict subset of the dynamic class. Every certificate is
sample- and class-specific; a larger action class need not improve Nash welfare.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
import subprocess
import time

import numpy as np

from .country_exhaustive import EPS, SIMPLE, Oracle, solve_general, solve_zero_sum
from .dynamic_country import DynamicCountryEvaluator
from .exhaustive import atomic_json
from .fast_country import ROOT
from versions.v8.politics import normalize_rule, rules as all_rules

COMPLEXITY = ["distinct_constitutions", "credit_near_dependency",
              "credit_request_levels", "funding_channels"]
POLITICAL_BASE = dict(initial=[5, 3, 2], grid=10, horizon=6,
                      influence=1., roi=1.6, recipient_bias=1.)


def dynamic_space(e):
    """Enumerate all logical rule/finance configurations, no unused mode genes.

    Finance tables are deduplicated by exact effective requests in far/near
    states; an unused foreign channel at zero borrowing is also collapsed.
    All rule labels are retained, even if a simulation never distinguishes them.
    """
    if not e.rules:
        raise ValueError("at least one institutional rule is required")
    pairs = [normalize_rule(rule) for rule in e.rules]
    groups = {}
    raw = 0
    for base, extra, foreign in itertools.product(*e.ref.GRID[4:]):
        rates = (float(np.clip(base, 0, 2)), float(np.clip(base + extra, 0, 2)))
        effective_foreign = float(foreign) if any(rates) else 0.
        for g in range(len(e.rules)):
            raw += 1
            signature = (g, rates, effective_foreign)
            row = (0., 0., 0., 0., float(base), float(extra), float(foreign), float(g))
            rank = (extra != 0, foreign != 0, base, extra, foreign, row)
            if signature not in groups:
                groups[signature] = [row, 0, rank]
            groups[signature][1] += 1
            if rank < groups[signature][2]:
                groups[signature][0] = row
                groups[signature][2] = rank
    rows, counts, complexity = [], [], []
    for (g, rates, foreign), (row, count, _) in sorted(groups.items()):
        channels = 0 if not any(rates) else 1 if foreign in (0., 1.) else 2
        rows.append(row)
        counts.append(count)
        complexity.append((len(set(pairs[g])), int(rates[0] != rates[1]),
                           len(set(rates)), channels))
    p = np.asarray(rows, dtype=np.float64)
    m = np.asarray(counts, dtype=np.int64)
    c = np.asarray(complexity, dtype=np.int64)
    if not len(p) or int(m.sum()) != raw:
        raise ArithmeticError("incomplete strategy enumeration")
    return p, m, c, raw


def static_rules():
    return [r for r in all_rules() if len(set(normalize_rule(r))) == 1]


def remap_profile(profile, source_rules, target_rules):
    """Keep a frozen physical policy; translate only its rule-table index."""
    lookup = {normalize_rule(r): i for i, r in enumerate(target_rules)}
    p = np.asarray(profile, dtype=np.float64).copy()
    if p.ndim != 2 or p.shape[1] != 8:
        raise ValueError("profile must have shape (countries, 8)")
    for row in p:
        gid = int(row[7])
        if gid != row[7] or not 0 <= gid < len(source_rules):
            raise ValueError("invalid source rule index")
        key = normalize_rule(source_rules[gid])
        if key not in lookup:
            raise ValueError("frozen baseline rule missing from comparison class")
        row[7] = lookup[key]
    return p


class DynamicOracle(Oracle):
    def describe(self, index):
        p = self.p[index]
        gid = int(p[7])
        rule = self.e.rules[gid]
        return dict(index=int(index), policy=p.tolist(), complexity=self.c[index].tolist(),
                    request_per_fund=[float(np.clip(p[4], 0, 2)),
                                      float(np.clip(p[4] + p[5], 0, 2))],
                    foreign_share=float(p[6]), rule=rule,
                    constant_rule=len(set(normalize_rule(rule))) == 1,
                    rule_cost=self.e.rule_cost)

    def _index_for_rule(self, gid):
        mask = ((self.p[:, 4] == 1.) & (self.p[:, 5] == 0.) &
                (self.p[:, 6] == 0.) & (self.p[:, 7] == gid))
        found = np.flatnonzero(mask)
        if not len(found):
            raise ValueError("baseline finance policy is unavailable")
        return int(found[0])

    def baseline(self):
        target = ((.51, 0.), (.51, 0.))
        gid = next((i for i, r in enumerate(self.e.rules)
                    if normalize_rule(r) == target), 0)
        return self._index_for_rule(gid)

    def seeds(self):
        # A small initial matrix does not restrict subsequent full responses.
        extremes = {((.51, 0.), (1., .5)), ((1., .5), (.51, 0.))}
        ids = [self.baseline()]
        for gid, rule in enumerate(self.e.rules):
            pair = normalize_rule(rule)
            if len(set(pair)) == 1 or pair in extremes:
                ids.append(self._index_for_rule(gid))
        return list(dict.fromkeys(ids))


def paired_comparison(e, selected_profile, baseline_profile):
    """Compare two frozen profiles on exactly the same fresh random paths."""
    r = e.outcomes(np.stack((selected_profile, baseline_profile)), pathwise=True)
    if r.shape[0] != 2 or r.shape[1] != e.paths or r.shape[2] != e.n:
        raise ArithmeticError("unexpected pathwise outcome shape")
    names = ("own", "final_gdp")
    result = dict(paths=e.paths, seed=e.seed, selection_frozen=True,
                  scope="Paired finite-sample profile comparison, not a population-wide optimality bound")
    for name, field in zip(names, (0, 2)):
        a, b = r[0, :, :, field], r[1, :, :, field]
        delta = a - b
        result[name] = dict(selected_mean=a.mean(axis=0).tolist(),
                            baseline_mean=b.mean(axis=0).tolist(),
                            mean_difference=delta.mean(axis=0).tolist(),
                            paired_standard_error=(delta.std(axis=0, ddof=1) / math.sqrt(e.paths)).tolist()
                            if e.paths > 1 else None)
    a, b = r[0, :, :, 2], r[1, :, :, 2]
    relative = a / b - 1.
    result["final_gdp"].update(
        ratio_of_means_minus_one=(a.mean(axis=0) / b.mean(axis=0) - 1.).tolist(),
        mean_pathwise_relative_difference=relative.mean(axis=0).tolist(),
        paired_relative_standard_error=(relative.std(axis=0, ddof=1) / math.sqrt(e.paths)).tolist()
        if e.paths > 1 else None)
    return result


def source_hashes():
    names = ["versions/v6/country_model.py", "versions/v7/economy.py",
             "versions/v7/politics.py", "versions/v8/politics.py",
             "solvers/fast_country.py", "solvers/country_kernel.cpp",
             "solvers/dynamic_country.py", "solvers/country_exhaustive.py",
             "solvers/exhaustive.py", "solvers/dynamic_exhaustive.py"]
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in names}


def run_family(out, *, n, rules, cost, objectives, paths, heldout_paths, seed,
               years, workers, rounds, env="base", political_base=None,
               nominal=True, baselines=None, on_case=None):
    """Cache model outcomes across objectives while retaining every scan."""
    political_base = dict(POLITICAL_BASE if political_base is None else political_base)
    out.mkdir(parents=True, exist_ok=False)
    e = DynamicCountryEvaluator(n, env, paths, seed, years, workers, rules=rules,
                               rule_cost=cost, political_base=political_base, nominal=nominal)
    fresh = DynamicCountryEvaluator(n, env, heldout_paths, seed + 991237, years,
                                   workers, rules=rules, rule_cost=cost,
                                   political_base=political_base, nominal=nominal)
    p, multiplicity, complexity, raw = dynamic_space(e)
    np.savez(out / "policy_space.npz", policies=p, multiplicity=multiplicity, complexity=complexity)
    manifest = dict(version="v8", countries=list(e.ref.COUNTRIES[:n]), paths=paths,
                    heldout_paths=heldout_paths, seed=seed, heldout_seed=fresh.seed, years=years,
                    workers=e.actual_workers, environment=env, nominal=nominal,
                    rules=e.rules, rule_cost=cost, political_base=political_base,
                    config=e.config, raw_policies_per_player=raw,
                    canonical_policies_per_player=len(p), epsilon=EPS,
                    simplicity_tolerance=SIMPLE, complexity=COMPLEXITY,
                    source_sha256=source_hashes(),
                    scope="Full declared rule/finance class on fixed finite samples")
    atomic_json(out / "manifest.json", manifest)
    training_cache, heldout_cache, results = {}, {}, {}
    for objective in objectives:
        case_out = out / objective
        case_out.mkdir()
        o = DynamicOracle(e, p, complexity, multiplicity, case_out / "training")
        h = DynamicOracle(fresh, p, complexity, multiplicity, case_out / "heldout")
        o.cache = training_cache
        h.cache = heldout_cache
        started = time.monotonic()
        solution = (solve_zero_sum(o, rounds) if n == 2 and objective == "relative"
                    else solve_general(o, objective, rounds))
        result = dict(solution=solution, objective=objective, countries=manifest["countries"],
                      version="v8", rule_cost=cost, raw_policies_per_player=raw,
                      canonical_policies_per_player=len(p), training_kernel_profiles=o.evaluations,
                      training_complete_scans=o.scans, paths=paths, heldout_paths=heldout_paths,
                      seed=seed, heldout_seed=fresh.seed, years=years,
                      selected_profile=None, selected_policies=None, heldout=None,
                      comparison_with_static=None)
        indices = solution.get("evaluation_profile")
        if indices is not None:
            selected = p[indices]
            result["selected_profile"] = selected.tolist()
            result["selected_policies"] = [o.describe(i) for i in indices]
            result["training_report"] = e.report(selected)
            check, _ = h.verify(indices, objective, "frozen-selected-profile")
            bound = check["sum_regret"] if n == 2 and objective == "relative" else check["max_regret"]
            result["heldout"] = dict(full_response=check, passed=bound <= EPS,
                                     bound=bound, bound_kind="sum_regret" if n == 2 and objective == "relative"
                                     else "max_regret", report=fresh.report(selected),
                                     selection_frozen=True,
                                     scope="All unilateral deviations on independent finite paths; not a population-wide proof")
            baseline = (baselines or {}).get(objective)
            if baseline and baseline.get("selected_profile") is not None:
                baseline_profile = remap_profile(baseline["selected_profile"], static_rules(), e.rules)
                result["comparison_with_static"] = paired_comparison(fresh, selected, baseline_profile)
        result.update(heldout_kernel_profiles=h.evaluations, heldout_complete_scans=h.scans,
                      elapsed_seconds=time.monotonic() - started)
        atomic_json(case_out / "result.json", result)
        results[objective] = result
        if on_case is not None:
            on_case(out.name + "/" + objective, result)
    return results


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--paths", type=int, default=1024)
    parser.add_argument("--heldout-paths", type=int, default=4096)
    parser.add_argument("--years", type=int, default=60)
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--rounds", type=int, default=12)
    parser.add_argument("--seed", type=int, default=20261211)
    parser.add_argument("--costs", nargs="+", type=float, default=[0., .02, .10])
    parser.add_argument("--countries", choices=["both", "2", "3"], default="both")
    parser.add_argument("--objective", choices=["both", "growth", "relative", "consumption"], default="both")
    parser.add_argument("--environment", default="base")
    parser.add_argument("--ppp", action="store_true")
    args = parser.parse_args(argv)
    if min(args.paths, args.heldout_paths, args.years, args.workers, args.rounds) < 1:
        parser.error("paths, heldout-paths, years, workers, and rounds must be positive")
    if (not args.costs or any(not math.isfinite(c) or not 0 <= c <= 1 for c in args.costs)
            or len(set(args.costs)) != len(args.costs)):
        parser.error("costs must be nonempty, distinct finite fractions in [0, 1]")
    return args


def cost_label(cost):
    return str(float(cost)).replace(".", "p").replace("-", "m")


def main(argv=None):
    args = parse_args(argv)
    ns = [2, 3] if args.countries == "both" else [int(args.countries)]
    objectives = ["relative", "growth"] if args.objective == "both" else [args.objective]
    total = len(ns) * len(objectives) * (1 + len(args.costs))
    args.out.mkdir(parents=True, exist_ok=False)
    commit = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    manifest = dict(version="v8", cases=total, country_counts=ns, objectives=objectives,
                    costs=args.costs, paths=args.paths, heldout_paths=args.heldout_paths,
                    years=args.years, seed=args.seed, workers=args.workers,
                    nominal=not args.ppp, environment=args.environment,
                    political_base=POLITICAL_BASE, commit=commit,
                    source_sha256=source_hashes(), complexity=COMPLEXITY,
                    scope="Static baseline versus all 81 precommitted climate-contingent rules")
    atomic_json(args.out / "manifest.json", manifest)
    done = []

    def completed(case, result):
        done.append(dict(case=case, **result))
        atomic_json(args.out / "summary.json", done)
        atomic_json(args.out / "progress.json", dict(completed=len(done), total=total,
                                                     last_case=case, status="running"))
        print(json.dumps(dict(case=case, completed=len(done), total=total,
                              training_status=result["solution"]["status"],
                              heldout_pass=(result["heldout"] or {}).get("passed"))), flush=True)

    common = dict(objectives=objectives, paths=args.paths, heldout_paths=args.heldout_paths,
                  seed=args.seed, years=args.years, workers=args.workers, rounds=args.rounds,
                  env=args.environment, nominal=not args.ppp, on_case=completed)
    for n in ns:
        atomic_json(args.out / "progress.json", dict(completed=len(done), total=total,
                                                     active=f"static-{n}", status="running"))
        baseline = run_family(args.out / f"static-{n}", n=n, rules=static_rules(), cost=0., **common)
        for cost in args.costs:
            name = f"dynamic-cost-{cost_label(cost)}-{n}"
            atomic_json(args.out / "progress.json", dict(completed=len(done), total=total,
                                                         active=name, status="running"))
            run_family(args.out / name, n=n, rules=all_rules(), cost=cost,
                       baselines=baseline, **common)
    atomic_json(args.out / "progress.json", dict(completed=len(done), total=total, status="finished"))
    atomic_json(args.out / "completed.json", dict(completed=len(done), total=total,
                                                  status="finished", all_cases_run=len(done) == total))


if __name__ == "__main__":
    main()
