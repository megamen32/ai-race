#!/usr/bin/env python3
"""Independently audit stored dynamic-rule scans, without rerunning the model."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import itertools
import json
import math
from pathlib import Path
import sys

import numpy as np

REPO = Path(__file__).resolve().parents[1]
EPSILON = 1e-4
SCOPE = ("Integrity and selected-profile regret audit of stored finite-sample arrays. "
         "No model resimulation, population-wide guarantee, global welfare proof, "
         "or independent certification of LP bounds/minimum complexity.")


class AuditError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise AuditError(message)


def read_json(path):
    def reject(value):
        raise AuditError(f"Non-finite JSON value in {path}: {value}")
    try:
        return json.loads(path.read_text(), parse_constant=reject)
    except (OSError, ValueError) as exc:
        raise AuditError(f"Cannot read {path}: {exc}") from exc


def near(actual, expected, label):
    a, b = np.asarray(actual, dtype=float), np.asarray(expected, dtype=float)
    require(a.shape == b.shape and np.isfinite(a).all() and np.isfinite(b).all()
            and np.allclose(a, b, rtol=1e-10, atol=1e-12), f"Mismatched {label}")


def rule_key(rule):
    try:
        return tuple((float(rule[z]["quorum"]), float(rule[z]["authority"]))
                     for z in ("calm", "resistance"))
    except (KeyError, TypeError, ValueError) as exc:
        raise AuditError("Malformed institutional rule") from exc


def verify_sources(digests, repo, cache):
    require(isinstance(digests, dict) and bool(digests), "Empty source hash manifest")
    for name, digest in digests.items():
        path = (repo / name).resolve()
        require(path.is_relative_to(repo.resolve()), f"Source path outside repository: {name}")
        require(isinstance(digest, str) and len(digest) == 64, f"Invalid source digest: {name}")
        if name not in cache:
            try:
                cache[name] = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError as exc:
                raise AuditError(f"Missing frozen source: {name}") from exc
        require(cache[name] == digest, f"Source differs from frozen run: {name}")


def expected_cases(manifest):
    ns, objectives, costs = (manifest[k] for k in ("country_counts", "objectives", "costs"))
    require(ns and len(set(ns)) == len(ns) and all(type(n) is int and n in (2, 3) for n in ns),
            "Invalid country-count grid")
    require(objectives and len(set(objectives)) == len(objectives)
            and set(objectives) <= {"relative", "growth", "consumption"}, "Invalid objective grid")
    require(costs and len(set(costs)) == len(costs)
            and all(isinstance(c, (int, float)) and math.isfinite(c) and 0 <= c <= 1 for c in costs),
            "Invalid rule-cost grid")
    cases = {}
    for n in ns:
        families = [(f"static-{n}", 0., True)]
        families += [("dynamic-cost-" + str(float(c)).replace(".", "p").replace("-", "m") + f"-{n}",
                      float(c), False) for c in costs]
        for family, cost, static in families:
            for objective in objectives:
                cases[family + "/" + objective] = (family, n, objective, cost, static)
    require(len(cases) == manifest["cases"], "Manifest case count does not match its parameter grid")
    return cases


def audit_space(folder, manifest, static):
    rules = [rule_key(r) for r in manifest["rules"]]
    constitutions = list(itertools.product((.51, .67, 1.), (0., .25, .5)))
    expected_rules = {(a, b) for a, b in itertools.product(constitutions, repeat=2)
                      if not static or a == b}
    require(len(rules) == len(set(rules)) and set(rules) == expected_rules,
            f"Missing or duplicated institutional rules: {folder.name}")
    count, raw = len(rules) * 46, len(rules) * 48
    require(manifest["canonical_policies_per_player"] == count
            and manifest["raw_policies_per_player"] == raw, "Wrong declared policy counts")
    try:
        with np.load(folder / "policy_space.npz", allow_pickle=False) as data:
            p, mult, complexity = [data[k].copy() for k in ("policies", "multiplicity", "complexity")]
    except (OSError, ValueError, KeyError) as exc:
        raise AuditError(f"Cannot read policy space: {folder}") from exc
    require(p.shape == (count, 8) and mult.shape == (count,) and complexity.shape == (count, 4),
            "Wrong policy-space shape")
    require(np.isfinite(p).all() and np.isfinite(mult).all() and np.isfinite(complexity).all(),
            "Non-finite policy space")
    require(np.all(p[:, :4] == 0) and np.all(mult > 0) and np.all(mult == np.floor(mult))
            and int(mult.sum()) == raw, "Invalid unused modes or multiplicities")
    finance = Counter()
    for base, extra, foreign in itertools.product((0., .25, .5, 1.), (0., .25, .5, 1.), (0., .5, 1.)):
        rates = (base, min(base + extra, 2.))
        finance[(rates, foreign if any(rates) else 0.)] += 1
    expected = {(g, rates, foreign): multiplicity for g in range(len(rules))
                for (rates, foreign), multiplicity in finance.items()}
    observed = {}
    for row, multiplicity, recorded_complexity in zip(p, mult, complexity):
        base, extra, foreign, gid = row[4:]
        require(base in (0., .25, .5, 1.) and extra in (0., .25, .5, 1.)
                and foreign in (0., .5, 1.) and gid == int(gid) and 0 <= gid < len(rules),
                "Policy row is outside declared grid")
        g = int(gid)
        rates = (base, min(base + extra, 2.))
        effective_foreign = foreign if any(rates) else 0.
        key = (g, rates, effective_foreign)
        require(key not in observed, "Duplicated canonical strategy")
        observed[key] = int(multiplicity)
        channels = 0 if not any(rates) else 1 if effective_foreign in (0., 1.) else 2
        wanted = [len(set(rules[g])), int(rates[0] != rates[1]), len(set(rates)), channels]
        require(np.array_equal(recorded_complexity, wanted), "Wrong strategy complexity")
    require(observed == expected, "Strategy enumeration does not cover the full declared class")
    return p, raw


def audit_scan(path, *, count, raw, n, objective):
    """Hash and validate one complete unilateral-response array."""
    metadata = read_json(path)
    data_path = path.with_suffix(".npy")
    try:
        digest = hashlib.sha256(data_path.read_bytes()).hexdigest()
        scores = np.load(data_path, allow_pickle=False)
    except (OSError, ValueError) as exc:
        raise AuditError(f"Missing or invalid response array: {data_path}") from exc
    require(metadata.get("sha256") == digest, f"Response-array digest mismatch: {path.name}")
    require(scores.shape == (count,) and np.isfinite(scores).all(), f"Invalid response array: {path.name}")
    require(metadata.get("completed") == count and metadata.get("raw_covered") == raw,
            f"Incomplete response scan: {path.name}")
    require(metadata.get("objective") == objective, f"Wrong scan objective: {path.name}")
    player, profile = metadata.get("player"), metadata.get("profile")
    require(type(player) is int and 0 <= player < n, f"Invalid scan player: {path.name}")
    require(isinstance(profile, list) and len(profile) == n
            and all(type(i) is int and 0 <= i < count for i in profile),
            f"Invalid scan profile: {path.name}")
    return dict(metadata=metadata, scores=scores, path=path.name)


def audit_scan_folder(folder, *, count, raw, n, objective, expected_count):
    paths = sorted(folder.glob("scan-*.json"))
    require(len(paths) == expected_count, f"Missing scans in {folder}")
    require({p.stem for p in paths} == {p.stem for p in folder.glob("scan-*.npy")},
            f"Missing or orphan response arrays in {folder}")
    return [audit_scan(p, count=count, raw=raw, n=n, objective=objective) for p in paths]


def selected_regrets(scans, profile):
    """Recompute payoffs and regret from arrays, including all repeated matches."""
    values, regrets, best = [], [], []
    for player, index in enumerate(profile):
        matching = [s for s in scans if s["metadata"]["profile"] == profile
                    and s["metadata"]["player"] == player]
        require(bool(matching), f"Missing selected-profile response for player {player}")
        scores = matching[0]["scores"]
        require(all(np.array_equal(s["scores"], scores) for s in matching),
                f"Conflicting repeated responses for player {player}")
        value = float(scores[index])
        values.append(value)
        regrets.append(max(0., float(scores.max()) - value))
        best.append(int(scores.argmax()))
    return dict(profile=profile, value=values, regrets=regrets, max_regret=max(regrets),
                sum_regret=sum(regrets), best_indices=best)


def verify_report(recorded, computed, label):
    require(recorded.get("profile") == computed["profile"], f"Wrong reported profile: {label}")
    require(recorded.get("complete_scans") is True, f"Incomplete certificate: {label}")
    require(recorded.get("epsilon") == EPSILON, f"Wrong certificate tolerance: {label}")
    for key in ("value", "regrets", "max_regret", "sum_regret"):
        near(recorded[key], computed[key], label + ":" + key)
    require(recorded["best_indices"] == computed["best_indices"], f"Wrong best response: {label}")


def audit_run(run, repo=REPO):
    manifest = read_json(run / "manifest.json")
    completion = read_json(run / "completed.json")
    summary = read_json(run / "summary.json")
    expected = expected_cases(manifest)
    require(isinstance(summary, list) and len(summary) == len(expected), "Incomplete run summary")
    names = [row["case"] for row in summary]
    require(len(set(names)) == len(names) and set(names) == set(expected), "Missing or duplicated cases")
    require(completion.get("status") == "finished" and completion.get("all_cases_run") is True
            and completion.get("completed") == completion.get("total") == len(expected),
            "Run completion record is incomplete")
    present = {str(f.parent.relative_to(run)) for f in run.glob("*/*/result.json")}
    require(present == set(expected), "Missing or unexpected case result files")
    source_cache = {}
    verify_sources(manifest["source_sha256"], repo, source_cache)
    families, rows, skipped = {}, [], []
    total_scans = 0
    for summary_row in summary:
        name = summary_row["case"]
        family, n, objective, cost, static = expected[name]
        if family not in families:
            fm = read_json(run / family / "manifest.json")
            require(fm["source_sha256"] == manifest["source_sha256"], "Sources changed during run")
            verify_sources(fm["source_sha256"], repo, source_cache)
            require(fm["version"] == "v8" and len(fm["countries"]) == n
                    and fm["rule_cost"] == cost and fm["epsilon"] == EPSILON, "Wrong family configuration")
            for key in ("paths", "heldout_paths", "seed", "years", "nominal", "environment", "political_base"):
                require(fm[key] == manifest[key], f"Root/family configuration mismatch: {key}")
            require(fm["heldout_seed"] == manifest["seed"] + 991237, "Wrong held-out seed")
            p, raw = audit_space(run / family, fm, static)
            families[family] = fm, p, raw
        fm, policies, raw = families[family]
        count = len(policies)
        result = read_json(run / name / "result.json")
        require(result == {k: v for k, v in summary_row.items() if k != "case"},
                f"Summary/result discrepancy: {name}")
        require(result["objective"] == objective and result["countries"] == fm["countries"]
                and result["rule_cost"] == cost and result["canonical_policies_per_player"] == count
                and result["raw_policies_per_player"] == raw, f"Wrong case configuration: {name}")
        scans = {}
        for phase in ("training", "heldout"):
            scans[phase] = audit_scan_folder(run / name / phase, count=count, raw=raw, n=n,
                                            objective=objective,
                                            expected_count=result[phase + "_complete_scans"])
            total_scans += len(scans[phase])
        solution = result["solution"]
        profile = solution.get("evaluation_profile")
        if profile is None:
            require(result.get("selected_profile") is None and result.get("heldout") is None,
                    f"Unselected case carries selected-profile proof: {name}")
            skipped.append(name)
            rows.append(dict(case=name, selected_profile_certified=False,
                             reason="No selected pure profile", training_status=solution["status"]))
            continue
        require(isinstance(profile, list) and len(profile) == n
                and all(type(i) is int and 0 <= i < count for i in profile), "Invalid selected profile")
        require(np.array_equal(np.asarray(result["selected_profile"]), policies[profile]),
                f"Selected policy differs from its stored index: {name}")
        training = selected_regrets(scans["training"], profile)
        verification = [solution[k] for k in ("simple", "equilibrium")
                        if isinstance(solution.get(k), dict) and solution[k].get("profile") == profile]
        require(bool(verification), f"Missing selected-profile training certificate: {name}")
        for v in verification:
            verify_report(v, training, name + ":training")
        heldout = selected_regrets(scans["heldout"], profile)
        recorded = result["heldout"]
        verify_report(recorded["full_response"], heldout, name + ":heldout")
        kind = "sum_regret" if n == 2 and objective == "relative" else "max_regret"
        near(recorded["bound"], heldout[kind], name + ":heldout_bound")
        require(recorded["bound_kind"] == kind and recorded["selection_frozen"] is True,
                "Wrong held-out bound or unfrozen selection")
        heldout_pass = heldout[kind] <= EPSILON
        require(recorded["passed"] is heldout_pass, f"Incorrect held-out pass flag: {name}")
        expected_status = ("certified_finite_sample" if kind == "sum_regret"
                           else "pure_nash_certified_finite_sample")
        require(solution["status"] == expected_status, f"Incorrect selected-profile status: {name}")
        require(training[kind] <= EPSILON, f"Training profile exceeds certificate tolerance: {name}")
        rows.append(dict(case=name, selected_profile_certified=heldout_pass, selected_indices=profile,
                         training_regrets=training["regrets"], heldout_regrets=heldout["regrets"],
                         bound_kind=kind, heldout_pass=heldout_pass,
                         training_scans=len(scans["training"]), heldout_scans=len(scans["heldout"])))
    all_certified = not skipped and all(r["selected_profile_certified"] for r in rows)
    return dict(integrity_passed=True, all_cases_certified=all_certified, cases=len(rows),
                expected_cases=len(expected), full_scan_arrays_checked=total_scans,
                families_checked=len(families), source_files_checked=len(source_cache),
                skipped_cases=skipped, epsilon=EPSILON, results=rows, scope=SCOPE)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=REPO)
    args = parser.parse_args(argv)
    try:
        report = audit_run(args.run, args.repo)
    except (AuditError, KeyError, TypeError, ValueError, OSError) as exc:
        report = dict(integrity_passed=False, all_cases_certified=False, error=str(exc), scope=SCOPE)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.out.with_suffix(args.out.suffix + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    temporary.replace(args.out)
    print(json.dumps({k: v for k, v in report.items() if k not in ("results", "scope")}, ensure_ascii=False))
    return 0 if report["integrity_passed"] and report["all_cases_certified"] else 2


if __name__ == "__main__":
    sys.exit(main())
