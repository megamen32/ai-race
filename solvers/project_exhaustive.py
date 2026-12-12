#!/usr/bin/env python3
"""Finite v9 rule search with fixed financing or an explicitly enabled grid.

Political decisions use one current project valuation and an influence-only
continuation proxy. This is not a full macroeconomic Bellman solution.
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
from .dynamic_exhaustive import POLITICAL_BASE, cost_label
from .exhaustive import atomic_json
from .fast_country import ROOT

COMPLEXITY = ["institutional_conditions", "distinct_constitutions", "credit_near_dependency",
              "credit_request_levels", "funding_channels"]
SCOPE = ("All unilateral deviations in the declared finite rule/finance class on fixed samples; "
         "not all arbitrary state policies, not all joint profiles, and not full macroeconomic rationality")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_hashes():
    names = ["versions/v6/country_model.py", "versions/v7/economy.py", "versions/v7/politics.py",
             "versions/v8/politics.py", "versions/v9/politics.py", "solvers/fast_country.py",
             "solvers/country_kernel.cpp", "solvers/country_exhaustive.py", "solvers/exhaustive.py",
             "solvers/dynamic_country.py", "solvers/dynamic_exhaustive.py",
             "solvers/project_country.py", "solvers/project_economy.py",
             "solvers/project_exhaustive.py", "solvers/project_coordination.py"]
    names += [str(p.relative_to(ROOT)) for pattern in ("project*.py", "project*.cpp", "project*.hpp")
              for p in (ROOT / "solvers").glob(pattern)]
    # Numerical helpers are part of the executed model, not just its front door.
    names += [str(p.relative_to(ROOT)) for p in (ROOT / "versions/v9").glob("*.py")]
    return {name: sha(ROOT / name) for name in sorted(set(names))}


def catalog(family):
    from versions.v9.politics import rule_catalog
    return rule_catalog(family=family, grid=10)


def selection_tables(rules, grid=10):
    """Explicit tables used for strategy identity, never observed-path pruning."""
    states = np.array([(a, b, grid-a-b) for a in range(1, grid-1)
                       for b in range(1, grid-a)], dtype=int)
    projects = list(itertools.permutations(range(3), 2))
    out = np.empty((len(rules), 2, len(states), len(projects)), dtype=np.int8)
    for gid, rule in enumerate(rules):
        feature, off, on = rule["feature"], int(rule["off"]), int(rule["on"])
        if not 0 <= off < 9 or not 0 <= on < 9:
            raise ValueError("invalid constitution ID")
        for z in range(2):
            for s, w in enumerate(states):
                for r, (donor, recipient) in enumerate(projects):
                    if feature == "constant": flag = False
                    elif feature == "climate": flag = bool(z)
                    elif feature == "donor_largest": flag = w[donor] == w.max()
                    elif feature == "hhi_reduces":
                        nw = w.copy()
                        if nw[donor] > 1:
                            nw[donor] -= 1; nw[recipient] += 1
                        flag = int(nw @ nw) < int(w @ w)
                    else: raise ValueError("unknown institutional feature")
                    out[gid, z, s, r] = on if flag else off
    return out


def project_space(rules, finance="fixed"):
    if not rules or finance not in ("fixed", "grid"):
        raise ValueError("nonempty rules and explicit finance class required")
    tables = selection_tables(rules)
    if len({x.tobytes() for x in tables}) != len(tables):
        raise ValueError("institutional catalog contains duplicate selection tables")
    triples = [(1., 0., 0.)] if finance == "fixed" else list(itertools.product(
        (0., .25, .5, 1.), (0., .25, .5, 1.), (0., .5, 1.)))
    groups = {}; raw = 0
    for base, extra, foreign in triples:
        rates = (base, min(base + extra, 2.))
        effective = foreign if any(rates) else 0.
        for gid in range(len(rules)):
            raw += 1
            key = gid, rates, effective
            row = (0., 0., 0., 0., base, extra, foreign, float(gid))
            rank = (extra != 0, foreign != 0, base, extra, foreign)
            if key not in groups: groups[key] = [row, 0, rank]
            groups[key][1] += 1
            if rank < groups[key][2]: groups[key][0], groups[key][2] = row, rank
    p, multiplicity, complexity = [], [], []
    for (gid, rates, foreign), (row, count, _) in sorted(groups.items()):
        distinct = len(np.unique(tables[gid]))
        channels = 0 if not any(rates) else 1 if foreign in (0., 1.) else 2
        p.append(row); multiplicity.append(count)
        complexity.append((int(distinct > 1), distinct, int(rates[0] != rates[1]), len(set(rates)), channels))
    return (np.asarray(p, dtype=float), np.asarray(multiplicity, dtype=np.int64),
            np.asarray(complexity, dtype=np.int64), raw, tables)


class ProjectOracle(Oracle):
    def describe(self, index):
        p = self.p[index]; gid = int(p[7]); rule = self.e.rules[gid]
        return dict(index=int(index), policy=p.tolist(), complexity=self.c[index].tolist(),
                    rule=rule, constant_rule=rule["off"] == rule["on"],
                    request_per_fund=[float(p[4]), float(min(p[4] + p[5], 2.))],
                    foreign_share=float(p[6]), valuation=self.e.valuation, rule_cost=self.e.rule_cost)

    def _index(self, gid):
        found = np.flatnonzero((self.p[:, 4] == 1) & (self.p[:, 5] == 0)
                               & (self.p[:, 6] == 0) & (self.p[:, 7] == gid))
        if not len(found): raise ValueError("baseline finance unavailable")
        return int(found[0])

    def baseline(self):
        gid = next((g for g, r in enumerate(self.e.rules) if r["off"] == r["on"] == 0), 0)
        return self._index(gid)

    def seeds(self):
        chosen = [self.baseline()]
        for gid, r in enumerate(self.e.rules):
            if r["off"] == r["on"] or (r["feature"] == "climate" and (r["off"], r["on"]) in ((0, 8), (8, 0))):
                chosen.append(self._index(gid))
        return list(dict.fromkeys(chosen))


def build_evaluator(*, n, rule_class, valuation, cost, paths, seed, years, workers,
                    env="base", nominal=True, forecast_horizon=12, forecast_credit=True):
    from .project_country import ProjectCountryEvaluator
    return ProjectCountryEvaluator(n=n, env=env, paths=paths, seed=seed, years=years, workers=workers,
                                   rules=catalog(rule_class), rule_cost=cost,
                                   political_base=POLITICAL_BASE, nominal=nominal, valuation=valuation,
                                   forecast_horizon=forecast_horizon, forecast_credit=forecast_credit)


def family_name(valuation, rule_class, cost, n):
    return f"{valuation}-{rule_class}-cost-{cost_label(cost)}-{n}"


def paired_pathwise(a, b, metrics):
    if a.shape != b.shape or a.ndim != 3 or not len(a):
        raise ValueError("paired outcomes must have equal path/country/metric shape")
    result = {}
    for name in ("own", "consumption", "gdp"):
        field = list(metrics).index(name); x, y = a[:, :, field], b[:, :, field]; d = x - y
        result[name] = dict(candidate_mean=x.mean(axis=0).tolist(), baseline_mean=y.mean(axis=0).tolist(),
                            mean_difference=d.mean(axis=0).tolist(),
                            paired_standard_error=(d.std(axis=0, ddof=1) / math.sqrt(len(d))).tolist()
                            if len(d) > 1 else None)
        if name == "gdp":
            result[name]["ratio_of_means_minus_one"] = (x.mean(axis=0) / y.mean(axis=0) - 1).tolist()
    return dict(metrics=result, paths=len(a), selection_frozen=True,
                scope="Paired independent-path comparison of frozen selected profiles; no joint optimum claim")


def run_family(out, *, n, rule_class, valuation, cost, finance, objectives,
               paths, heldout_paths, seed, years, workers, rounds, chunk=64,
               env="base", nominal=True, forecast_horizon=12, forecast_credit=True, on_case=None):
    if not objectives or set(objectives) - {"growth", "relative", "consumption"}:
        raise ValueError("nonempty valid objective class required")
    out = Path(out); out.mkdir(parents=True, exist_ok=False)
    settings = dict(n=n, rule_class=rule_class, valuation=valuation, cost=cost, seed=seed, years=years,
                    workers=workers, env=env, nominal=nominal, forecast_horizon=forecast_horizon,
                    forecast_credit=forecast_credit)
    e = build_evaluator(paths=paths, **settings)
    fresh = build_evaluator(paths=heldout_paths, **dict(settings, seed=seed + 991237))
    metrics = list(e.metrics)
    if metrics[:3] != ["own", "consumption", "gdp"]: raise ValueError("Oracle metric contract changed")
    p, mult, complexity, raw, tables = project_space(e.rules, finance)
    np.savez(out / "policy_space.npz", policies=p, multiplicity=mult, complexity=complexity,
             rule_tables=tables)
    manifest = dict(version="v9", kind="equilibrium", rule_class=rule_class, valuation=valuation, rule_cost=cost, finance=finance,
                    countries=list(e.ref.COUNTRIES[:n]), paths=paths, heldout_paths=heldout_paths,
                    seed=seed, heldout_seed=fresh.seed, years=years, workers=e.actual_workers,
                    environment=env, nominal=nominal, rules=e.rules, config=e.config,
                    political_base=POLITICAL_BASE, forecast_spec=e.forecast_spec, metrics=metrics,
                    forecast_horizon=forecast_horizon, forecast_credit=forecast_credit,
                    canonical_policies_per_player=len(p), raw_policies_per_player=raw,
                    epsilon=EPS, simplicity_tolerance=SIMPLE, complexity=COMPLEXITY,
                    source_sha256=source_hashes(), scope=SCOPE)
    atomic_json(out / "manifest.json", manifest)
    train_cache, heldout_cache, results = {}, {}, {}
    for objective in objectives:
        case = out / objective; case.mkdir()
        o = ProjectOracle(e, p, complexity, mult, case / "training", chunk)
        h = ProjectOracle(fresh, p, complexity, mult, case / "heldout", chunk)
        o.cache, h.cache = train_cache, heldout_cache
        started = time.monotonic()
        solution = (solve_zero_sum(o, rounds) if n == 2 and objective == "relative"
                    else solve_general(o, objective, rounds))
        row = dict(version="v9", objective=objective, countries=manifest["countries"], valuation=valuation,
                   rule_class=rule_class, rule_cost=cost, finance=finance, solution=solution,
                   canonical_policies_per_player=len(p), raw_policies_per_player=raw,
                   selected_profile=None, selected_policies=None, heldout=None,
                   paths=paths, heldout_paths=heldout_paths, seed=seed, heldout_seed=fresh.seed,
                   years=years, metrics=metrics)
        indices = solution.get("evaluation_profile")
        if indices is not None:
            selected = p[indices]
            row.update(selected_profile=selected.tolist(), selected_policies=[o.describe(i) for i in indices],
                       training_report=e.report(selected))
            check, _ = h.verify(indices, objective, "frozen-selected-profile")
            kind = "sum_regret" if n == 2 and objective == "relative" else "max_regret"
            pathwise = fresh.outcomes(selected, pathwise=True)[0]
            np.save(case / "heldout-selected.npy", pathwise, allow_pickle=False)
            row["heldout"] = dict(full_response=check, bound_kind=kind, bound=check[kind],
                                  passed=check[kind] <= EPS, report=fresh.report(selected), selection_frozen=True,
                                  outcomes_file="heldout-selected.npy", outcomes_sha256=sha(case / "heldout-selected.npy"),
                                  scope="All unilateral deviations on independent finite paths, not a population-wide proof")
        row.update(training_kernel_profiles=o.evaluations, heldout_kernel_profiles=h.evaluations,
                   training_complete_scans=o.scans, heldout_complete_scans=h.scans,
                   elapsed_seconds=time.monotonic() - started)
        atomic_json(case / "result.json", row); results[objective] = row
        if on_case: on_case(out.name + "/" + objective, row)
    return results


def parse_args(argv=None, coordination=False):
    description = ("Exhaustive shared-rule agreements in a finite v9 class; not all joint policies or Nash."
                   if coordination else __doc__)
    a = argparse.ArgumentParser(description=description)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--classes", nargs="+", choices=["constant", "climate", "project"], default=["constant", "climate", "project"])
    a.add_argument("--valuations", nargs="+", choices=["constant", "macro"], default=["constant", "macro"])
    a.add_argument("--costs", nargs="+", type=float, default=[0.])
    a.add_argument("--finance", choices=["fixed", "grid"], default="fixed")
    a.add_argument("--countries", choices=["both", "2", "3"], default="both")
    if not coordination:
        a.add_argument("--objective", choices=["both", "relative", "growth", "consumption"], default="both")
    else:
        a.set_defaults(objective="both", rounds=12)
    for name, value in (("paths", 1024), ("heldout-paths", 4096), ("years", 60), ("workers", 16),
                        ("rounds", 12), ("chunk", 64), ("forecast-horizon", 12)):
        if not coordination or name != "rounds":
            a.add_argument("--" + name, type=int, default=value)
    a.add_argument("--seed", type=int, default=20261211)
    a.add_argument("--environment", default="base")
    a.add_argument("--ppp", action="store_true")
    a.add_argument("--no-forecast-credit", action="store_true")
    args = a.parse_args(argv)
    from .fast_country import load_reference
    if args.environment not in load_reference("v7").ENV:
        a.error("unknown environment: " + args.environment)
    if min(getattr(args, x) for x in ("paths", "heldout_paths", "years", "workers", "rounds", "chunk", "forecast_horizon")) < 1:
        a.error("numeric run sizes and horizons must be positive")
    for values in (args.classes, args.valuations, args.costs):
        if not values or len(set(values)) != len(values): a.error("case-grid values must be nonempty and unique")
    if any(not math.isfinite(c) or not 0 <= c <= 1 for c in args.costs): a.error("costs must be finite fractions in [0,1]")
    return args


def run_manifest(args, kind, cases):
    return dict(version="v9", kind=kind, cases=cases, classes=args.classes, valuations=args.valuations,
                costs=args.costs, finance=args.finance, country_counts=[2, 3] if args.countries == "both" else [int(args.countries)],
                objectives=["relative", "growth"] if args.objective == "both" else [args.objective],
                paths=args.paths, heldout_paths=args.heldout_paths, years=args.years, seed=args.seed,
                workers=args.workers, environment=args.environment, nominal=not args.ppp,
                forecast_horizon=args.forecast_horizon, forecast_credit=not args.no_forecast_credit,
                political_base=POLITICAL_BASE, epsilon=EPS, complexity=COMPLEXITY,
                source_sha256=source_hashes(),
                commit=subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip(),
                scope=SCOPE)


def family_grid(args):
    ns = [2, 3] if args.countries == "both" else [int(args.countries)]
    return list(itertools.product(args.valuations, args.classes, args.costs, ns))


def add_comparisons(root, summary):
    """Use stored fresh paths; no reselection and no cross-valuation replay."""
    index = {(r["valuation"], r["rule_class"], r["rule_cost"], len(r["countries"]), r["objective"]): r
             for r in summary if r.get("heldout")}
    comparisons = []
    for key, row in index.items():
        valuation, cls, cost, n, objective = key
        candidates = []
        if cls != "constant": candidates.append((valuation, "constant", cost, n, objective))
        if valuation == "macro": candidates.append(("constant", cls, cost, n, objective))
        for basekey in candidates:
            if basekey not in index: continue
            base = index[basekey]
            for f in ("heldout_seed", "heldout_paths", "years", "countries", "metrics"):
                if row[f] != base[f]: raise ValueError("incompatible paired ablation")
            a = np.load(root / row["case"] / row["heldout"]["outcomes_file"], allow_pickle=False)
            b = np.load(root / base["case"] / base["heldout"]["outcomes_file"], allow_pickle=False)
            comparisons.append(dict(candidate=row["case"], baseline=base["case"],
                                    **paired_pathwise(a, b, row["metrics"])))
    atomic_json(root / "paired-comparisons.json", comparisons)


def main(argv=None):
    args = parse_args(argv); grid = family_grid(args)
    objectives = ["relative", "growth"] if args.objective == "both" else [args.objective]
    total = len(grid) * len(objectives)
    args.out.mkdir(parents=True, exist_ok=False)
    atomic_json(args.out / "manifest.json", run_manifest(args, "equilibrium", total))
    done = []
    def completed(case, row):
        done.append(dict(case=case, **row))
        atomic_json(args.out / "summary.json", done)
        atomic_json(args.out / "progress.json", dict(status="running", completed=len(done), total=total, last_case=case))
    for valuation, cls, cost, n in grid:
        name = family_name(valuation, cls, cost, n)
        atomic_json(args.out / "progress.json", dict(status="running", completed=len(done), total=total, active=name))
        run_family(args.out / name, n=n, rule_class=cls, valuation=valuation, cost=cost, finance=args.finance,
                   objectives=objectives, paths=args.paths, heldout_paths=args.heldout_paths, seed=args.seed,
                   years=args.years, workers=args.workers, rounds=args.rounds, chunk=args.chunk,
                   env=args.environment, nominal=not args.ppp, forecast_horizon=args.forecast_horizon,
                   forecast_credit=not args.no_forecast_credit, on_case=completed)
    add_comparisons(args.out, done)
    finish = dict(status="finished", completed=len(done), total=total, all_cases_run=len(done) == total)
    atomic_json(args.out / "progress.json", finish); atomic_json(args.out / "completed.json", finish)


if __name__ == "__main__": main()
