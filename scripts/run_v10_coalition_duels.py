#!/usr/bin/env python3
"""Frozen D/T/H duels and independently checked unilateral deviations.

Pure Nash labels refer ONLY to the empirical 3x3 reduced game. Neighborhood
searches are heuristic. Even a full-catalog search followed by testing a few
finalists is not a population-wide Nash certificate.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, fields
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import sys
import time

import numpy as np

FAMILIES = ("D", "T", "H")
PAYOFF_METRICS = ("gdp", "race_win", "catastrophe")
ALIASES = {
    "gdp": "gdp", "mean_gdp": "gdp", "gdp_mean": "gdp", "expected_gdp": "gdp",
    "race": "race", "race_win": "race", "win_probability": "race",
    "p5": "p5", "gdp_p5": "p5", "gdp_p05": "p5", "p05": "p5", "q05": "p5",
    "catastrophe": "catastrophe", "catastrophe_probability": "catastrophe", "risk": "catastrophe",
}
SCOPE = ("Two symmetric model economies with country-0 economic inputs. Selected institutional rules "
         "were frozen in the main experiment against a fixed reference opponent. The 3x3 matrices "
         "allow both players to choose among these finalists. Pure Nash is an empirical reduced-game "
         "label only; extended tests check frozen candidate deviations, not all population deviations.")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, data):
    path = Path(path); temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    os.replace(temporary, path)


def seed_splits(selection, selection_sha, master_seed):
    """Domain-separated seeds, distinct from all recorded main-experiment seeds."""
    excluded = set()
    def collect(value):
        if isinstance(value, dict):
            for item in value.values(): collect(item)
        elif isinstance(value, (tuple, list)):
            for item in value: collect(item)
        elif isinstance(value, int) and not isinstance(value, bool): excluded.add(value)
    collect(selection.get("seeds", {}))
    answer = {}
    for purpose in ("search", "validation", "final", "bootstrap"):
        nonce = 0
        while True:
            material = f"v10-coalition-duels:{master_seed}:{selection_sha}:{purpose}:{nonce}".encode()
            value = int.from_bytes(hashlib.sha256(material).digest()[:8], "little")
            if value not in excluded:
                break
            nonce += 1
        answer[purpose] = value; excluded.add(value)
    return answer


def utility_scores(payoffs, objective):
    """Input [profiles, paths, players, (GDP,race,catastrophe)]; higher is better."""
    values = np.asarray(payoffs, dtype=float)
    if values.ndim != 4 or values.shape[2:] != (2, 3) or not np.isfinite(values).all():
        raise ValueError("finite payoff tensor [profiles,paths,2,3] required")
    if objective == "gdp": return values[:, :, :, 0].mean(axis=1)
    if objective == "race": return values[:, :, :, 1].mean(axis=1)
    if objective == "p5": return np.quantile(values[:, :, :, 0], .05, axis=1, method="linear")
    if objective == "catastrophe": return -values[:, :, :, 2].mean(axis=1)
    raise ValueError("unknown objective: " + objective)


def rank_candidates(scores, ids, top_k, tolerance=1e-10):
    """A predeclared absolute tie tolerance, then smallest canonical catalog ID."""
    scores = np.asarray(scores, dtype=float)
    if scores.ndim != 1 or len(scores) != len(ids) or not np.isfinite(scores).all():
        raise ValueError("one finite score per candidate required")
    if len(set(ids)) != len(ids) or top_k < 1 or tolerance < 0:
        raise ValueError("unique candidate IDs and nonnegative tolerance required")
    remaining = list(range(len(ids))); ranked = []
    while remaining and len(ranked) < top_k:
        best = max(scores[index] for index in remaining)
        tied = [index for index in remaining if best - scores[index] <= tolerance]
        winner = min(tied, key=lambda index: int(ids[index]))
        ranked.append(winner); remaining.remove(winner)
    return ranked


def empirical_nash(matrix, tolerance=1e-10):
    """No profitable unilateral move within the finite SAMPLE payoff matrix."""
    values = np.asarray(matrix, dtype=float)
    if values.ndim != 3 or values.shape[2] != 2 or not np.isfinite(values).all():
        raise ValueError("finite row x column x 2 matrix required")
    result = []
    for row in range(values.shape[0]):
        for column in range(values.shape[1]):
            regrets = [float(values[:, column, 0].max() - values[row, column, 0]),
                       float(values[row, :, 1].max() - values[row, column, 1])]
            if max(regrets) <= tolerance:
                result.append({"row": row, "column": column, "sample_regrets": regrets})
    return result


class Intervals:
    """Paired uncertainty; bootstrap path indices shared across all profiles."""
    def __init__(self, payoffs, n_bootstrap, seed, family_size, paired_mean_ci):
        self.payoffs = payoffs; self.n_bootstrap = n_bootstrap; self.seed = seed
        self.family_size = family_size; self.paired_mean_ci = paired_mean_ci
        self.cache = {}

    def quantile_bootstrap(self, profile, player):
        key = (profile, player)
        if key not in self.cache:
            values = self.payoffs[profile, :, player, 0]
            rng = np.random.default_rng(self.seed)
            draws = np.empty(self.n_bootstrap)
            for start in range(0, self.n_bootstrap, 128):
                size = min(128, self.n_bootstrap - start)
                indices = rng.integers(0, len(values), size=(size, len(values)))
                draws[start:start + size] = np.quantile(values[indices], .05, axis=1, method="linear")
            self.cache[key] = draws
        return self.cache[key]

    def one(self, candidate, baseline, player, objective, family_size):
        n = self.payoffs.shape[1]; alpha = .05 / family_size
        field = {"gdp": 0, "p5": 0, "race": 1, "catastrophe": 2}[objective]
        a = self.payoffs[candidate, :, player, field]
        b = self.payoffs[baseline, :, player, field]
        if objective == "catastrophe": a, b = -a, -b
        if candidate == baseline:
            return {"estimate": 0., "lower": 0., "upper": 0., "n": n,
                    "method": "identical_strategy", "decisive": True,
                    "family_size": family_size, "effective_alpha": alpha}
        if objective == "gdp":
            row = self.paired_mean_ci(a, b, family_size=family_size)
            return dict(row, decisive=True)
        if objective in ("race", "catastrophe"):
            # Each paired difference lies in [-1,1]. Unlike a zero-variance t
            # interval this remains nondegenerate when no rare event occurs.
            difference = a - b
            if np.any(np.abs(difference) > 1 + 1e-12):
                raise ValueError("bounded objective outside [0,1]")
            estimate = float(difference.mean())
            width = math.sqrt(2 * math.log(2 / alpha) / n)
            return {"estimate": estimate, "lower": max(-1., estimate - width),
                    "upper": min(1., estimate + width), "n": n,
                    "method": "paired_bounded_hoeffding", "decisive": True,
                    "family_size": family_size, "effective_alpha": alpha}
        differences = self.quantile_bootstrap(candidate, player) - self.quantile_bootstrap(baseline, player)
        lower, upper = np.quantile(differences, [alpha / 2, 1 - alpha / 2])
        tail_resamples = self.n_bootstrap * alpha / 2
        observations_per_tail = n * .05
        # Reporting convention fixed before the production map: 256 paths
        # imply only 12.8 observations in this tail and remain exploratory.
        adequate = tail_resamples >= 10 and observations_per_tail >= 20
        return {"estimate": float(np.quantile(a, .05) - np.quantile(b, .05)),
                "lower": float(lower), "upper": float(upper), "n": n,
                "method": "paired_percentile_bootstrap_difference_of_quantiles",
                "n_bootstrap": self.n_bootstrap, "expected_resamples_per_tail": tail_resamples,
                "expected_observations_per_tail": observations_per_tail,
                "minimum_tail_observations_for_decisive_report": 20,
                "exploratory": not adequate,
                "decisive": adequate, "family_size": family_size, "effective_alpha": alpha,
                "warning": None if adequate else "Fewer than 20 expected tail observations or 10 bootstrap replicates in the requested tail; exploratory interval"}

    def compare(self, candidate, baseline, player, objective):
        pointwise = self.one(candidate, baseline, player, objective, 1)
        familywise = self.one(candidate, baseline, player, objective, self.family_size)
        return {"pointwise": pointwise, "familywise": familywise,
                "pointwise_profitable": bool(pointwise["decisive"] and pointwise["lower"] > 0),
                "familywise_profitable": bool(familywise["decisive"] and familywise["lower"] > 0)}


def load_api(root):
    sys.path.insert(0, str(root))
    from versions.v10_coalition.engine import Config, Evaluator, METRICS
    from versions.v10_coalition.politics import Rule, catalog, neighbors
    from versions.v10.statistics_v10 import paired_mean_ci
    import versions.v10_coalition.engine as engine
    if not Path(engine.__file__).resolve().is_relative_to(root):
        raise RuntimeError("Wrong v10 source root imported")
    return Config, Evaluator, METRICS, Rule, catalog, neighbors, paired_mean_ci


def parse_selection(selection, Rule, rules):
    lookup = {rule: i for i, rule in enumerate(rules)}
    allowed = {f.name for f in fields(Rule)}
    objectives = {}
    for key, chosen in selection["selected"].items():
        if key not in ALIASES:
            raise ValueError("Unknown selected objective: " + key)
        objective = ALIASES[key]
        if objective in objectives: raise ValueError("Duplicate aliased objective")
        row = {}
        for family in FAMILIES:
            entry = chosen[family]; described = entry["rule"]
            if set(described) - allowed - {"family"}:
                raise ValueError("Unrecognized rule coordinate")
            rule = Rule(**{k: v for k, v in described.items() if k in allowed})
            if rule.family != family: raise ValueError("Selected D/T/H class disagrees with rule")
            catalog_id = lookup[rule]
            if isinstance(entry["id"], int) and entry["id"] != catalog_id:
                raise ValueError("Selected rule ID differs from canonical catalog")
            row[family] = {"id": catalog_id, "selection_id": entry["id"], "rule": rule.describe()}
        objectives[objective] = row
    if not objectives:
        raise ValueError("At least one frozen objective is required")
    return objectives


def evaluate_batches(evaluator, pairs, rules, metric_indices, batch_size):
    pairs = sorted(set(pairs)); arrays = []
    for start in range(0, len(pairs), batch_size):
        batch = pairs[start:start + batch_size]
        raw = evaluator.evaluate([[rules[left], rules[right]] for left, right in batch])
        arrays.append(np.take(raw, metric_indices, axis=-1))
    return pairs, np.concatenate(arrays, axis=0)


def run_case(selection_file, out, args, api, total_family_size):
    Config, Evaluator, METRICS, Rule, catalog, neighbors, paired_mean_ci = api
    started = time.monotonic(); selection = json.loads(selection_file.read_text())
    selection_sha = sha(selection_file); rules = catalog()
    selected = parse_selection(selection, Rule, rules)
    config_data = dict(selection["config"])
    symmetry_override = config_data.get("symmetric_countries") is not True
    config_data["symmetric_countries"] = True
    config = Config(**config_data)
    seeds = seed_splits(selection, selection_sha, args.seed)
    parameters = {k: getattr(args, k) for k in ("search_paths", "validation_paths", "final_paths",
                   "top_k", "full_deviations", "reduced_only", "bootstrap", "workers", "batch_size", "tie_tolerance")}
    deviation_class = ("three_frozen_strategies" if args.reduced_only else
                       "full_finite_catalog" if args.full_deviations else
                       "union_of_one_coordinate_neighbors_of_frozen_D_T_H")
    stage_scope = {
        "matrix_strategy_class": "three_frozen_D_T_H_finalists_per_objective",
        "deviation_candidate_class": deviation_class,
        "wider_than_reduced_game": not args.reduced_only,
        "all_catalog_rules_scanned_on_search": bool(args.full_deviations),
        "all_catalog_rules_checked_on_final": False,
        "pure_nash_scope": "empirical_reduced_3_by_3_game_only",
        "population_equilibrium_proven": False,
        "local_deviation_search_performed": not args.reduced_only and not args.full_deviations,
    }
    search_eval = Evaluator(config, paths=args.search_paths, seed=seeds["search"], workers=args.workers, n=2)
    manifest = search_eval.manifest()
    numerical_runtime = {"python": sys.version, "numpy": np.__version__, "platform": platform.platform(),
        "libc": platform.libc_ver(), "kernel_binary_sha256": sha(search_eval.lib._name),
        "runner_sha256": sha(__file__)}
    fingerprint = hashlib.sha256(json.dumps({"selection": selection_sha, "config": config_data,
        "parameters": parameters, "seeds": seeds, "source": manifest["source_sha256"],
        "family_size": total_family_size, "runtime": numerical_runtime}, sort_keys=True).encode()).hexdigest()
    result_file = out / "result.json"
    if result_file.exists():
        old = json.loads(result_file.read_text())
        if args.resume and old.get("fingerprint") == fingerprint:
            return old
        raise FileExistsError("Existing duel result has different inputs or --resume is absent: " + str(out))
    out.mkdir(parents=True, exist_ok=True)
    initial_manifest = {"scope": SCOPE, "selection_file": str(selection_file), "selection_sha256": selection_sha,
        "fingerprint": fingerprint, "parameters": parameters, "seeds": seeds, "config": config_data,
        "symmetric_override": symmetry_override, "selected": selected, "source": manifest,
        "numerical_runtime": numerical_runtime,
        "players": ["symmetric_economy_0", "symmetric_economy_1"],
        "multiple_testing_family_size": total_family_size,
        "stage_scope": stage_scope,
        "tie_rule": "highest utility; smallest canonical rule ID within declared absolute tolerance",
        "deviation_search": deviation_class,
        "search_is_population_best_response_certificate": False}
    write_json(out / "manifest.json", initial_manifest)
    contexts = []; matrix_pairs = {}; search_pairs = set(); pools = {}
    for objective, choices in selected.items():
        ids = [choices[f]["id"] for f in FAMILIES]
        matrix_pairs[objective] = [[(left, right) for right in ids] for left in ids]
        pool = set(range(len(rules))) if args.full_deviations else set(ids)
        if not args.full_deviations and not args.reduced_only:
            for rule_id in ids: pool.update(neighbors(rules[rule_id], rules))
        pool = sorted(pool); pools[objective] = pool
        for player in (0, 1):
            for opponent_family, opponent in zip(FAMILIES, ids):
                pairs = [(r, opponent) if player == 0 else (opponent, r) for r in pool]
                contexts.append({"objective": objective, "player": player, "opponent_family": opponent_family,
                                 "opponent": opponent, "pool": pool, "pairs": pairs})
                search_pairs.update(pairs)
    metric_indices = [METRICS.index(name) for name in PAYOFF_METRICS]
    write_json(out / "progress.json", {"phase": "search", "profiles": len(search_pairs)})
    search_pairs, search_values = evaluate_batches(search_eval, search_pairs, rules, metric_indices, args.batch_size)
    search_lookup = {pair: i for i, pair in enumerate(search_pairs)}
    search_scores = {key: utility_scores(search_values, key) for key in selected}
    np.savez_compressed(out / "search-scores.npz", profile_rule_ids=np.asarray(search_pairs),
                        **{key: value for key, value in search_scores.items()})
    validation_pairs = set()
    for context in contexts:
        scores = [search_scores[context["objective"]][search_lookup[pair], context["player"]]
                  for pair in context["pairs"]]
        ranked = rank_candidates(scores, context["pool"], args.top_k, args.tie_tolerance)
        context["shortlist_ids"] = [context["pool"][i] for i in ranked]
        context["shortlist_pairs"] = [context["pairs"][i] for i in ranked]
        context["shortlist_search_scores"] = [float(scores[i]) for i in ranked]
        validation_pairs.update(context["shortlist_pairs"])
    del search_values
    validation_eval = Evaluator(config, paths=args.validation_paths, seed=seeds["validation"], workers=args.workers, n=2)
    write_json(out / "progress.json", {"phase": "validation", "profiles": len(validation_pairs)})
    validation_pairs, validation_values = evaluate_batches(validation_eval, validation_pairs, rules, metric_indices, args.batch_size)
    validation_lookup = {pair: i for i, pair in enumerate(validation_pairs)}
    validation_scores = {key: utility_scores(validation_values, key) for key in selected}
    frozen = []; final_pairs = {pair for rows in matrix_pairs.values() for row in rows for pair in row}
    for context in contexts:
        scores = [validation_scores[context["objective"]][validation_lookup[pair], context["player"]]
                  for pair in context["shortlist_pairs"]]
        index = rank_candidates(scores, context["shortlist_ids"], 1, args.tie_tolerance)[0]
        pair = context["shortlist_pairs"][index]
        row = {key: context[key] for key in ("objective", "player", "opponent_family", "opponent",
                                           "shortlist_ids", "shortlist_search_scores")}
        row.update(candidate_id=context["shortlist_ids"][index], candidate_rule=rules[context["shortlist_ids"][index]].describe(),
                   candidate_pair=list(pair), validation_scores=list(map(float, scores)),
                   search_pool_size=len(context["pool"]), selection_frozen=True)
        frozen.append(row); final_pairs.add(pair)
    # This file is committed to disk before any final-sample outcomes exist.
    write_json(out / "duel-selection.json", {"selection_frozen": True, "seeds": seeds,
               "pools": pools, "deviations": frozen, "matrix_pairs": matrix_pairs,
               "stage_scope": stage_scope,
               "fingerprint": fingerprint, "final_outcomes_observed": False})
    np.savez_compressed(out / "validation-scores.npz", profile_rule_ids=np.asarray(validation_pairs),
                        **{key: value for key, value in validation_scores.items()})
    del validation_values
    final_eval = Evaluator(config, paths=args.final_paths, seed=seeds["final"], workers=args.workers, n=2)
    write_json(out / "progress.json", {"phase": "final", "profiles": len(final_pairs)})
    final_pairs, final_values = evaluate_batches(final_eval, final_pairs, rules, metric_indices, args.batch_size)
    final_lookup = {pair: i for i, pair in enumerate(final_pairs)}
    final_scores = {key: utility_scores(final_values, key) for key in selected}
    np.savez_compressed(out / "final-payoffs.npz", profile_rule_ids=np.asarray(final_pairs),
                        metrics=np.asarray(PAYOFF_METRICS), payoffs=final_values)
    ci = Intervals(final_values, args.bootstrap, seeds["bootstrap"], total_family_size, paired_mean_ci)
    frozen_lookup = {(row["objective"], row["player"], row["opponent_family"]): row for row in frozen}
    matrices = {}; deviations = []; matrix_csv = []
    for objective in selected:
        table = np.empty((3, 3, 2))
        for i, row in enumerate(matrix_pairs[objective]):
            for j, pair in enumerate(row):
                table[i, j] = final_scores[objective][final_lookup[pair]]
                for player in (0, 1):
                    raw = float(table[i, j, player]) * (-1 if objective == "catastrophe" else 1)
                    matrix_csv.append({"objective": objective, "row": FAMILIES[i], "column": FAMILIES[j],
                        "player": player, "rule0": pair[0], "rule1": pair[1], "metric_value": raw,
                        "utility": float(table[i, j, player])})
        equilibria = empirical_nash(table, args.tie_tolerance)
        for equilibrium in equilibria:
            equilibrium["families"] = [FAMILIES[equilibrium["row"]], FAMILIES[equilibrium["column"]]]
        matrices[objective] = {"row_strategy": list(FAMILIES), "column_strategy": list(FAMILIES),
            "player0_utility": table[:, :, 0].tolist(), "player1_utility": table[:, :, 1].tolist(),
            "utility_direction": "minus catastrophe probability" if objective == "catastrophe" else "maximize stated objective",
            "empirical_pure_nash": equilibria,
            "nash_scope": "Only these three strategies and these finite final-sample payoffs; not a global or population equilibrium"}
        for i, row in enumerate(matrix_pairs[objective]):
            for j, base_pair in enumerate(row):
                base_index = final_lookup[base_pair]
                for player in (0, 1):
                    current_family = FAMILIES[i if player == 0 else j]
                    opponent_family = FAMILIES[j if player == 0 else i]
                    proposals = []
                    for alternative in FAMILIES:
                        if alternative == current_family: continue
                        rule_id = selected[objective][alternative]["id"]
                        pair = (rule_id, base_pair[1]) if player == 0 else (base_pair[0], rule_id)
                        proposals.append(("reduced_three_strategies", alternative, rule_id, pair))
                    extended = frozen_lookup[(objective, player, opponent_family)]
                    finalist_scope = ("reduced_game_selected_response" if args.reduced_only else
                                      "full_catalog_finalist" if args.full_deviations else "heuristic_local_finalist")
                    proposals.append((finalist_scope,
                                      None, extended["candidate_id"], tuple(extended["candidate_pair"])))
                    for scope, alternative, rule_id, pair in proposals:
                        interval = ci.compare(final_lookup[pair], base_index, player, objective)
                        deviations.append({"objective": objective, "current_families": [FAMILIES[i], FAMILIES[j]],
                            "current_profile": list(base_pair), "player": player, "scope": scope,
                            "alternative_family": alternative, "alternative_rule": rule_id,
                            "alternative_profile": list(pair), "no_change": pair == base_pair, **interval})
    # Verify a long run did not silently mix code revisions between its splits.
    if final_eval.manifest()["source_sha256"] != manifest["source_sha256"]:
        raise RuntimeError("Model sources changed during duel splits; use a new output directory")
    result = {"status": "finished", "fingerprint": fingerprint, "scope": SCOPE,
        "selection_sha256": selection_sha, "config": config_data, "selected": selected,
        "seeds": seeds, "parameters": parameters, "matrices": matrices, "frozen_deviations": frozen,
        "stage_scope": stage_scope,
        "candidate_counts_by_objective": {key: len(pool) for key, pool in pools.items()},
        "p5_reporting": {"expected_tail_observations": args.final_paths * .05,
            "minimum_for_decisive_report": 20, "exploratory_by_path_count": args.final_paths * .05 < 20,
            "familywise_bootstrap_resolution_may_impose_additional_limit": True},
        "deviations": deviations, "family_size": total_family_size,
        "pointwise_profitable_deviations": sum(row["pointwise_profitable"] for row in deviations),
        "familywise_profitable_deviations": sum(row["familywise_profitable"] for row in deviations),
        "global_nash_proven": False, "population_best_responses_proven": False,
        "evaluated_profiles": {"search": len(search_pairs), "validation": len(validation_pairs), "final": len(final_pairs)},
        "elapsed_seconds": time.monotonic() - started,
        "artifact_sha256": {name: sha(out / name) for name in ("manifest.json", "duel-selection.json",
                 "search-scores.npz", "validation-scores.npz", "final-payoffs.npz")}}
    with (out / "matrices.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(matrix_csv[0])); writer.writeheader(); writer.writerows(matrix_csv)
    flat = [{"objective": r["objective"], "row": r["current_families"][0], "column": r["current_families"][1],
             "player": r["player"], "scope": r["scope"], "alternative_rule": r["alternative_rule"],
             "estimate": r["pointwise"]["estimate"], "lower": r["pointwise"]["lower"], "upper": r["pointwise"]["upper"],
             "family_lower": r["familywise"]["lower"], "family_upper": r["familywise"]["upper"],
             "pointwise_profitable": r["pointwise_profitable"], "familywise_profitable": r["familywise_profitable"],
             "decisive_tail": r["pointwise"]["decisive"]} for r in deviations]
    with (out / "deviations.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(flat[0])); writer.writeheader(); writer.writerows(flat)
    write_json(result_file, result); write_json(out / "progress.json", {"phase": "finished"})
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--selection", type=Path, action="append")
    parser.add_argument("--selection-root", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--search-paths", type=int, default=8)
    parser.add_argument("--validation-paths", type=int, default=16)
    parser.add_argument("--final-paths", type=int, default=64)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--bootstrap", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=20261212)
    search_scope = parser.add_mutually_exclusive_group()
    search_scope.add_argument("--full-deviations", action="store_true")
    search_scope.add_argument("--reduced-only", action="store_true",
                             help="Only the three frozen rules; no wider-theta deviation check")
    parser.add_argument("--tie-tolerance", type=float, default=1e-10)
    parser.add_argument("--family-cases", type=int, help="Predeclared total map cases when running them in separate invocations")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    if min(args.search_paths, args.validation_paths, args.final_paths) < 2 or min(args.workers, args.batch_size, args.top_k) < 1:
        parser.error("At least two paths per split and positive worker/batch/top-k counts required")
    if args.bootstrap < 20 or not math.isfinite(args.tie_tolerance) or args.tie_tolerance < 0:
        parser.error("At least 20 bootstrap draws and nonnegative finite tie tolerance required")
    if args.family_cases is not None and args.family_cases < 1:
        parser.error("family-cases must be positive")
    if bool(args.selection) == bool(args.selection_root):
        parser.error("Specify either repeated --selection or --selection-root")
    files = sorted({p.resolve() for p in (args.selection or args.selection_root.rglob("selection.json"))})
    if not files or any(not p.is_file() for p in files): parser.error("No selection files found")
    api = load_api(args.source_root.resolve())
    objectives_per_case = [len(json.loads(p.read_text())["selected"]) for p in files]
    cases = args.family_cases or len(files)
    if cases < len(files): parser.error("family-cases cannot be smaller than supplied case count")
    # 36 reduced + 18 frozen extended deviations per objective and case.
    family_size = 54 * max(objectives_per_case) * cases
    args.out.mkdir(parents=True, exist_ok=args.resume)
    summaries = []
    for number, selection in enumerate(files):
        key = selection.parent.name + "-" + sha(selection)[:10]
        print(json.dumps({"phase": "case", "completed": number, "total": len(files), "case": key}), flush=True)
        result = run_case(selection, args.out / key, args, api, family_size)
        summaries.append({"case": key, "selection": str(selection), "config": result["config"],
                          "matrices": result["matrices"], "elapsed_seconds": result["elapsed_seconds"],
                          "stage_scope": result["stage_scope"], "p5_reporting": result["p5_reporting"],
                          "familywise_profitable_deviations": result["familywise_profitable_deviations"],
                          "pointwise_profitable_deviations": result["pointwise_profitable_deviations"],
                          "evaluated_profiles": result["evaluated_profiles"]})
        write_json(args.out / "summary.json", {"scope": SCOPE, "family_size": family_size,
                   "completed_cases": len(summaries), "planned_cases": len(files), "cases": summaries})
    print(json.dumps({"status": "finished", "cases": len(summaries), "family_size": family_size}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
