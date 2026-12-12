#!/usr/bin/env python3
"""Independent v9 enumeration/array audit. Does not import any solver/model."""
from __future__ import annotations

import argparse
from collections import Counter
import itertools
import json
import math
from pathlib import Path
import sys

import numpy as np

if __package__:
    from .audit_dynamic import (AuditError, EPSILON, REPO, audit_scan_folder, near, read_json,
                               require, selected_regrets, verify_report, verify_sources)
else:
    from audit_dynamic import (AuditError, EPSILON, REPO, audit_scan_folder, near, read_json,
                               require, selected_regrets, verify_report, verify_sources)

import hashlib

SCOPE = ("Independent full rule-table/finance enumeration and saved-array checks for the declared v9 class. "
         "No resimulation, no proof over arbitrary state policies, no full macro Bellman solution, "
         "and no independent LP-bound or minimum-complexity proof.")
CRITERIA = {"sum_log_growth": "own", "sum_final_gdp": "gdp", "sum_consumption": "consumption"}
REQUIRED_SOURCE = "solvers/project_kernel.cpp"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def independent_table(rule, grid=10):
    """Reconstruct all legal states/projects; equal-largest ties are included."""
    require(set(rule) == {"feature", "off", "on"}, "Malformed institutional rule")
    feature, off, on = rule["feature"], rule["off"], rule["on"]
    require(type(off) is int and type(on) is int and 0 <= off < 9 and 0 <= on < 9,
            "Constitution ID outside declared grid")
    require(feature in ("constant", "climate", "donor_largest", "hhi_reduces"), "Unknown selector")
    require(feature != "constant" or off == on, "Constant rule has two different actions")
    states = [(a, b, grid-a-b) for a in range(1, grid-1) for b in range(1, grid-a)]
    projects = [(d, r) for d in range(3) for r in range(3) if d != r]
    table = np.empty((2, len(states), 6), dtype=np.int8)
    for z, s, r in itertools.product(range(2), range(len(states)), range(6)):
        w = states[s]; donor, recipient = projects[r]
        if feature == "constant": flag = False
        elif feature == "climate": flag = z == 1
        elif feature == "donor_largest": flag = w[donor] >= max(w)
        else:
            changed = list(w)
            if changed[donor] >= 2:
                changed[donor] -= 1; changed[recipient] += 1
            flag = sum(x*x for x in changed) < sum(x*x for x in w)
        table[z, s, r] = on if flag else off
    return table


def expected_rule_catalog(family):
    require(family in ("constant", "climate", "project"), "Unknown rule class")
    rules = [dict(feature="constant", off=i, on=i) for i in range(9)]
    features = [] if family == "constant" else ["climate"]
    if family == "project": features += ["donor_largest", "hhi_reduces"]
    rules += [dict(feature=f, off=a, on=b) for f in features for a in range(9) for b in range(9) if a != b]
    # Preserve the first complete table representative in generation order.
    result, seen = [], set()
    for rule in rules:
        signature = independent_table(rule).tobytes()
        if signature not in seen:
            result.append(rule); seen.add(signature)
    return result


def expected_rule_tables(family):
    return {independent_table(r).tobytes() for r in expected_rule_catalog(family)}


def verify_project_sources(digests, source_root, cache):
    require(isinstance(digests, dict) and REQUIRED_SOURCE in digests,
            "Required source hash missing: solvers/project_kernel.cpp")
    # Every declared file must match this explicit tree. No fallback to another
    # checkout, and no importing/executing code from the supplied source root.
    verify_sources(digests, source_root, cache)


def audit_space(folder, manifest):
    canonical_rules = expected_rule_catalog(manifest["rule_class"])
    wanted = {independent_table(r).tobytes() for r in canonical_rules}
    rules = manifest["rules"]
    tables = np.array([independent_table(r) for r in rules], dtype=np.int8)
    actual = [t.tobytes() for t in tables]
    require(len(actual) == len(set(actual)) and set(actual) == wanted,
            "Missing or duplicated complete institutional selection table")
    require(rules == canonical_rules, "Noncanonical institutional catalog ordering")
    finance = manifest["finance"]
    require(finance in ("fixed", "grid"), "Unknown financing class")
    triples = [(1., 0., 0.)] if finance == "fixed" else list(itertools.product(
        (0., .25, .5, 1.), (0., .25, .5, 1.), (0., .5, 1.)))
    fund = Counter(); representatives = {}
    for base, extra, foreign in triples:
        rates = (base, min(base + extra, 2.))
        key = rates, foreign if any(rates) else 0.
        fund[key] += 1
        rank = (extra != 0, foreign != 0, base, extra, foreign)
        if key not in representatives or rank < representatives[key][0]:
            representatives[key] = rank, (base, extra, foreign)
    expected = {(gid, rates, foreign): multiplicity for gid in range(len(rules))
                for (rates, foreign), multiplicity in fund.items()}
    count, raw = len(expected), len(rules) * len(triples)
    require(manifest["canonical_policies_per_player"] == count
            and manifest["raw_policies_per_player"] == raw, "Wrong class size")
    try:
        with np.load(folder / "policy_space.npz", allow_pickle=False) as data:
            p, mult, c, saved_tables = [data[k].copy() for k in ("policies", "multiplicity", "complexity", "rule_tables")]
    except (OSError, KeyError, ValueError) as exc:
        raise AuditError("Cannot read complete policy space") from exc
    require(p.shape == (count, 8) and mult.shape == (count,) and c.shape == (count, 5), "Wrong strategy array shape")
    require(np.array_equal(saved_tables, tables), "Stored rule selectors disagree with full reconstruction")
    require(np.isfinite(p).all() and np.isfinite(mult).all() and np.isfinite(c).all()
            and np.all(p[:, :4] == 0) and np.all(mult > 0) and np.all(mult == np.floor(mult))
            and int(mult.sum()) == raw, "Invalid strategy contents/multiplicity")
    ordered_keys = sorted(expected)
    canonical_rows = np.array([(0., 0., 0., 0., *representatives[(rates, foreign)][1], float(gid))
                               for gid, rates, foreign in ordered_keys], dtype=float)
    require(np.array_equal(p, canonical_rows), "Noncanonical policy row ordering or representative")
    require(np.array_equal(mult, [expected[key] for key in ordered_keys]), "Noncanonical multiplicity ordering")
    seen = {}
    for row, multiplicity, complexity in zip(p, mult, c):
        base, extra, foreign, gid = row[4:]
        require((base, extra, foreign) in triples and gid == int(gid) and 0 <= gid < len(rules),
                "Strategy outside declared rule/finance class")
        gid = int(gid); rates = (base, min(base + extra, 2.)); eff = foreign if any(rates) else 0.
        key = (gid, rates, eff)
        require(key not in seen, "Duplicated canonical strategy")
        seen[key] = int(multiplicity)
        distinct = len(np.unique(tables[gid])); channels = 0 if not any(rates) else 1 if eff in (0., 1.) else 2
        require(np.array_equal(complexity, [int(distinct > 1), distinct, int(rates[0] != rates[1]), len(set(rates)), channels]),
                "Incorrect strategy complexity")
    require(seen == expected, "Incomplete financial enumeration")
    return p, c, raw, tables


def load_array(path, digest, shape):
    require(path.is_file() and sha(path) == digest, f"Array hash mismatch: {path.name}")
    array = np.load(path, allow_pickle=False)
    require(array.shape == shape and np.isfinite(array).all(), f"Array shape/finiteness failed: {path.name}")
    return array


def expected_cases(manifest):
    require(manifest["version"] == "v9" and manifest["kind"] in ("equilibrium", "coordination"), "Unknown run kind")
    for field in ("valuations", "classes", "costs", "country_counts"):
        values = manifest[field]
        require(values and len(values) == len(set(values)), f"Empty/repeated run-grid field: {field}")
    require(set(manifest["valuations"]) <= {"constant", "macro"}
            and set(manifest["classes"]) <= {"constant", "climate", "project"}
            and set(manifest["country_counts"]) <= {2, 3}, "Invalid run-grid labels")
    require(all(math.isfinite(c) and 0 <= c <= 1 for c in manifest["costs"]), "Invalid costs")
    objectives = manifest["objectives"] if manifest["kind"] == "equilibrium" else [None]
    require(objectives and len(set(objectives)) == len(objectives), "Invalid objectives")
    if manifest["kind"] == "equilibrium":
        require(set(objectives) <= {"growth", "relative", "consumption"}, "Unknown objective")
    result = {}
    for valuation, cls, cost, n in itertools.product(manifest["valuations"], manifest["classes"],
                                                     manifest["costs"], manifest["country_counts"]):
        label = str(float(cost)).replace(".", "p").replace("-", "m")
        family = f"{valuation}-{cls}-cost-{label}-{n}"
        for objective in objectives:
            name = family if objective is None else family + "/" + objective
            result[name] = (family, valuation, cls, cost, n, objective)
    require(len(result) == manifest["cases"], "Manifest case count disagrees with its grid")
    return result


def audit_equilibrium(folder, result, manifest, policies, raw):
    for key in ("paths", "heldout_paths", "seed", "heldout_seed", "years", "metrics"):
        require(result.get(key) == manifest[key], f"Case/family sample configuration mismatch: {key}")
    n = len(manifest["countries"]); count = len(policies); objective = result["objective"]
    scans = {phase: audit_scan_folder(folder / phase, count=count, raw=raw, n=n, objective=objective,
                                      expected_count=result[phase + "_complete_scans"])
             for phase in ("training", "heldout")}
    profile = result["solution"].get("evaluation_profile")
    summary = dict(scans=sum(len(v) for v in scans.values()))
    if profile is None:
        require(result.get("selected_profile") is None and result.get("heldout") is None,
                "Case without selected profile carries a certificate")
        return dict(**summary, certified=False, reason="No selected pure profile")
    require(isinstance(profile, list) and len(profile) == n
            and all(type(i) is int and 0 <= i < count for i in profile), "Invalid selected profile")
    require(np.array_equal(result["selected_profile"], policies[profile]), "Selected policy/index mismatch")
    training = selected_regrets(scans["training"], profile)
    heldout = selected_regrets(scans["heldout"], profile)
    records = [result["solution"][k] for k in ("simple", "equilibrium")
               if isinstance(result["solution"].get(k), dict) and result["solution"][k].get("profile") == profile]
    require(records, "Missing matching training proof")
    for record in records: verify_report(record, training, "training")
    verify_report(result["heldout"]["full_response"], heldout, "heldout")
    kind = "sum_regret" if n == 2 and objective == "relative" else "max_regret"
    require(training[kind] <= EPSILON, "Selected training profile exceeds tolerance")
    expected_status = "certified_finite_sample" if kind == "sum_regret" else "pure_nash_certified_finite_sample"
    require(result["solution"]["status"] == expected_status, "Incorrect equilibrium label")
    h = result["heldout"]; passed = heldout[kind] <= EPSILON
    require(h["passed"] is passed and h["bound_kind"] == kind and h["selection_frozen"] is True,
            "Incorrect held-out certification flag")
    near(h["bound"], heldout[kind], "heldout bound")
    require(h["outcomes_file"] == "heldout-selected.npy", "Unexpected selected-outcomes path")
    metrics = manifest["metrics"]
    x = load_array(folder / h["outcomes_file"], h["outcomes_sha256"], (manifest["heldout_paths"], n, len(metrics)))
    mean = x.mean(axis=0)
    own = mean[:, metrics.index("own")]
    payoff = (mean[:, metrics.index("consumption")] if objective == "consumption" else own
              if objective == "growth" else own - (own.sum() - own) / (n - 1))
    near(payoff, heldout["value"], "pathwise selected payoff")
    return dict(**summary, certified=passed, selected_indices=profile,
                training_regrets=training["regrets"], heldout_regrets=heldout["regrets"])


def audit_coordination(folder, result, manifest, policies, complexity, tables):
    n, count, metrics = len(manifest["countries"]), len(policies), manifest["metrics"]
    require(result["completed_strategies"] == count, "Incomplete shared-policy sweep")
    files = {"policy_space.npz", "training-outcomes.npy", "training-selections.json", "heldout-selected.npy", "heldout-indices.json"}
    require(set(result["files_sha256"]) == files, "Missing coordination file digests")
    for name in files: require(sha(folder / name) == result["files_sha256"][name], f"File digest mismatch: {name}")
    x = load_array(folder / "training-outcomes.npy", result["files_sha256"]["training-outcomes.npy"], (count, n, len(metrics)))
    selections = read_json(folder / "training-selections.json")
    require(selections == result["training"] and set(selections) == set(CRITERIA), "Wrong frozen selection records")
    static = np.array([len(np.unique(t)) == 1 for t in tables])[policies[:, 7].astype(int)]
    ids = set()
    for criterion, metric in CRITERIA.items():
        scores = x[:, :, metrics.index(metric)].sum(axis=1)
        winners = []
        for mask in (np.ones(count, dtype=bool), static):
            eligible = np.flatnonzero(mask); top = scores[eligible].max(); tied = eligible[scores[eligible] == top]
            winners.append(int(min(tied, key=lambda i: (*map(int, complexity[i]), i))))
        a, b = winners; row = selections[criterion]
        require([row["best_index"], row["static_index"]] == winners and row["metric"] == metric,
                "Frozen coordination choice is not maximal in its declared class")
        near([row["best_training_score"], row["static_training_score"], row["training_gain"]],
             [scores[a], scores[b], scores[a]-scores[b]], "training shared scores")
        ids.update(winners)
    indices = read_json(folder / "heldout-indices.json")
    require(indices["indices"] == sorted(ids) and indices["selection_frozen"] is True
            and indices["paths"] == manifest["heldout_paths"] and indices["seed"] == manifest["heldout_seed"],
            "Heldout indices do not match frozen choices")
    h = load_array(folder / "heldout-selected.npy", result["files_sha256"]["heldout-selected.npy"],
                   (len(ids), manifest["heldout_paths"], n, len(metrics)))
    lookup = {gid: h[i] for i, gid in enumerate(sorted(ids))}
    for criterion, row in selections.items():
        a, b = lookup[row["best_index"]], lookup[row["static_index"]]
        validation = result["heldout"][criterion]
        require(validation["best_index"] == row["best_index"] and validation["static_index"] == row["static_index"],
                "Heldout coordination profile changed")
        check_paired(a, b, metrics, validation)
        field = metrics.index(CRITERIA[criterion]); x, y = a[:, :, field].sum(axis=1), b[:, :, field].sum(axis=1)
        d = x-y; record = validation["aggregate"]
        near([record["candidate_mean"], record["baseline_mean"], record["mean_difference"]], [x.mean(), y.mean(), d.mean()], "aggregate paired means")
        if len(d) > 1: near(record["paired_standard_error"], d.std(ddof=1)/math.sqrt(len(d)), "aggregate paired SE")
        else: require(record["paired_standard_error"] is None, "SE unavailable with one path")
    return dict(certified=True, strategies_checked=count, frozen_choices=len(ids),
                certificate_type="shared-policy training maxima and frozen paired validation; not Nash")


def check_paired(a, b, metrics, recorded):
    require(a.shape == b.shape and recorded["selection_frozen"] is True and recorded["paths"] == len(a),
            "Invalid paired comparison configuration")
    require(set(recorded["metrics"]) == {"own", "consumption", "gdp"}, "Incomplete paired metrics")
    for name in ("own", "consumption", "gdp"):
        field = metrics.index(name); x, y = a[:, :, field], b[:, :, field]; d = x-y; r = recorded["metrics"][name]
        near(r["candidate_mean"], x.mean(axis=0), "paired candidate mean")
        near(r["baseline_mean"], y.mean(axis=0), "paired baseline mean")
        near(r["mean_difference"], d.mean(axis=0), "paired difference")
        if len(d) > 1: near(r["paired_standard_error"], d.std(axis=0, ddof=1)/math.sqrt(len(d)), "paired SE")
        else: require(r["paired_standard_error"] is None, "One-path SE must be absent")
        if name == "gdp": near(r["ratio_of_means_minus_one"], x.mean(axis=0)/y.mean(axis=0)-1, "paired GDP ratio")


def audit_run(run, repo=REPO, *, source_root=None):
    source_root = Path(repo if source_root is None else source_root).resolve()
    require(source_root.is_dir(), "Source root must be an existing directory")
    manifest = read_json(run / "manifest.json"); expected = expected_cases(manifest)
    summary = read_json(run / "summary.json"); finish = read_json(run / "completed.json")
    require(len(summary) == len(expected) and finish.get("status") == "finished" and finish.get("all_cases_run") is True
            and finish.get("completed") == finish.get("total") == len(expected), "Incomplete root run")
    names = [r["case"] for r in summary]
    require(len(names) == len(set(names)) and set(names) == set(expected), "Missing or duplicated cases")
    pattern = "*/*/result.json" if manifest["kind"] == "equilibrium" else "*/result.json"
    require({str(p.parent.relative_to(run)) for p in run.glob(pattern)} == set(expected), "Missing or unexpected case files")
    cache = {}; verify_project_sources(manifest["source_sha256"], source_root, cache)
    families, rows, by_name = {}, [], {}
    for summary_row in summary:
        name = summary_row["case"]; family, valuation, cls, cost, n, objective = expected[name]
        if family not in families:
            folder = run / family; fm = read_json(folder / "manifest.json")
            require(fm["version"] == "v9" and fm["kind"] == manifest["kind"]
                    and fm["valuation"] == valuation and fm["rule_class"] == cls and fm["rule_cost"] == cost
                    and fm["countries"] == ["USA", "CHN", "RUS"][:n], "Incorrect family label/configuration")
            require(fm["source_sha256"] == manifest["source_sha256"], "Frozen sources changed during run")
            verify_project_sources(fm["source_sha256"], source_root, cache)
            for key in ("finance", "paths", "heldout_paths", "seed", "years", "nominal", "environment", "political_base", "forecast_horizon", "forecast_credit"):
                require(fm[key] == manifest[key], f"Family/root configuration mismatch: {key}")
            require(fm["heldout_seed"] == manifest["seed"] + 991237, "Wrong independent seed")
            p, c, raw, tables = audit_space(folder, fm)
            families[family] = fm, p, c, raw, tables
        fm, p, c, raw, tables = families[family]
        result = read_json(run / name / "result.json")
        require(result == {k: v for k, v in summary_row.items() if k != "case"}, "Summary/result mismatch")
        for key in ("valuation", "rule_class", "rule_cost", "finance", "countries"):
            require(result[key] == fm[key], f"Case configuration mismatch: {key}")
        if manifest["kind"] == "equilibrium":
            require(result["objective"] == objective, "Wrong case objective")
            outcome = audit_equilibrium(run / name, result, fm, p, raw)
        else: outcome = audit_coordination(run / name, result, fm, p, c, tables)
        rows.append(dict(case=name, **outcome)); by_name[name] = result
    pairs_checked = 0
    if manifest["kind"] == "equilibrium":
        index = {(r["valuation"], r["rule_class"], r["rule_cost"], len(r["countries"]), r["objective"]): r
                 for r in summary if r.get("heldout")}
        expected_pairs = set()
        for key, row in index.items():
            valuation, cls, cost, n, objective = key
            for candidate in ((valuation, "constant", cost, n, objective), ("constant", cls, cost, n, objective)):
                if candidate != key and candidate in index:
                    expected_pairs.add((row["case"], index[candidate]["case"]))
        pairs = read_json(run / "paired-comparisons.json")
        actual_pairs = [(p["candidate"], p["baseline"]) for p in pairs]
        require(len(actual_pairs) == len(set(actual_pairs)) and set(actual_pairs) == expected_pairs, "Missing/duplicated paired ablations")
        for pair in pairs:
            a, b = by_name[pair["candidate"]], by_name[pair["baseline"]]
            require(a["metrics"] == b["metrics"], "Paired metrics differ")
            x = np.load(run / pair["candidate"] / a["heldout"]["outcomes_file"], allow_pickle=False)
            y = np.load(run / pair["baseline"] / b["heldout"]["outcomes_file"], allow_pickle=False)
            check_paired(x, y, a["metrics"], pair); pairs_checked += 1
    return dict(integrity_passed=True, all_cases_certified=all(r["certified"] for r in rows),
                kind=manifest["kind"], cases=len(rows), source_files_checked=len(cache),
                source_root=str(source_root),
                families_checked=len(families), paired_comparisons_checked=pairs_checked,
                skipped_cases=[r["case"] for r in rows if r.get("reason") == "No selected pure profile"],
                uncertified_cases=[r["case"] for r in rows if not r["certified"]], results=rows, scope=SCOPE)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True); parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source-root", "--repo", dest="source_root", type=Path, default=REPO,
                        help="Frozen model source tree: every declared hash must match; no code is imported from it")
    args = parser.parse_args(argv)
    try: result = audit_run(args.run, source_root=args.source_root)
    except (AuditError, OSError, KeyError, ValueError, TypeError) as exc:
        result = dict(integrity_passed=False, all_cases_certified=False, error=str(exc), scope=SCOPE)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(args.out.suffix + ".tmp")
    tmp.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"); tmp.replace(args.out)
    print(json.dumps({k: v for k, v in result.items() if k not in ("results", "scope")}, ensure_ascii=False))
    return 0 if result["integrity_passed"] and result["all_cases_certified"] else 2


if __name__ == "__main__": sys.exit(main())
