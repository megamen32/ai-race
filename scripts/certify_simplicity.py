#!/usr/bin/env python3
"""Independently audit a completed finite-sample simplicity certificate.

Reads saved exhaustive response arrays; never changes the running solver or
recomputes simulation payoffs. The numerical guard is a declared floating-point
margin, NOT a proved interval bound or a statistical confidence bound.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from solvers.policy_space import build_policy_space


def digest_json(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                    allow_nan=False).encode()).hexdigest()


def source_fingerprint():
    h = hashlib.sha256()
    for relative in ("versions/v5/optimize.py", "solvers/policy_space.py",
                     "solvers/kernel.cpp", "solvers/fast_v5.py", "solvers/exhaustive.py"):
        h.update(relative.encode())
        h.update((ROOT / relative).read_bytes())
    return h.hexdigest()


def file_sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path):
    return json.loads(path.read_text())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def close(actual, reported, guard, label):
    require(isinstance(reported, (int, float)) and math.isfinite(reported)
            and abs(float(actual) - reported) <= guard, label)


def checked_index(value, total):
    require(type(value) is int and 0 <= value < total, "Invalid policy index")
    return value


def checked_mixture(rows, space, guard):
    require(isinstance(rows, list) and bool(rows), "Empty mixture")
    indices, weights = [], []
    for row in rows:
        index = checked_index(row["index"], space.count)
        weight = float(row["weight"])
        require(math.isfinite(weight) and weight > 0, "Nonpositive or nonfinite mixture weight")
        require(np.array_equal(np.asarray(row["policy"]), space.policies[index]),
                "Mixture policy does not match canonical index")
        require(np.array_equal(np.asarray(row["complexity"]), space.complexity[index]),
                "Mixture complexity does not match policy space")
        indices.append(index)
        weights.append(weight)
    require(len(set(indices)) == len(indices), "Duplicate mixture indices")
    require(abs(sum(weights) - 1.) <= guard, "Mixture weights do not sum to one")
    return indices, weights


def read_complete_scan(directory, player, indices, weights, fingerprint, space):
    journal_path, scores_path = directory / "scan.json", directory / "scores.npy"
    journal = load_json(journal_path)
    expected = digest_json(dict(run=fingerprint, player=player, indices=indices,
                                weights=weights, total=space.count))
    require(journal.get("fingerprint") == expected, "Response fingerprint does not match its opponent mixture")
    require(journal.get("complete") is True and journal.get("completed") == space.count
            and journal.get("total") == space.count, "Partial response scan cannot certify anything")
    require(journal.get("raw_covered") == space.raw_count
            and journal.get("raw_total") == space.raw_count, "Incomplete raw-policy coverage")
    scores = np.load(scores_path, mmap_mode="r", allow_pickle=False)
    require(scores.shape == (space.count,) and scores.dtype == np.dtype("float64"),
            "Response array has wrong shape or dtype")
    require(bool(np.isfinite(scores).all()), "Nonfinite response payoff")
    evidence = dict(player=player, canonical_covered=space.count,
                    raw_covered=space.raw_count, fingerprint=expected,
                    scores_sha256=file_sha256(scores_path), journal_sha256=file_sha256(journal_path))
    return scores, evidence


def audit_simple_selection(record, scores, player, space, guard):
    index = checked_index(record["index"], space.count)
    delta = float(record["tolerance"])
    require(math.isfinite(delta) and delta >= 0, "Invalid simplicity tolerance")
    best = float(np.max(scores) if player == 0 else np.min(scores))
    losses = best - scores if player == 0 else scores - best
    # Independent selection check: successive vector filters, not the solver's
    # tuple-key minimum or its reported candidate/complexity information.
    eligible = losses <= delta
    require(bool(eligible[index]), "Selected simple policy lies outside its declared tolerance")
    require(bool(eligible.any()), "No eligible simple policy")
    minimal = eligible.copy()
    minimum_complexity = []
    for column in range(space.complexity.shape[1]):
        smallest = int(np.min(space.complexity[minimal, column]))
        minimum_complexity.append(smallest)
        minimal &= space.complexity[:, column] == smallest
    require(bool(minimal[index]), "Claimed simplest policy is not lexicographically minimal")
    require(np.array_equal(np.asarray(record["policy"]), space.policies[index]),
            "Simple policy does not match canonical index")
    require(record["complexity"] == minimum_complexity, "Reported complexity is false")
    close(scores[index], record["value"], guard, "Reported simple-response payoff differs")
    close(losses[index], record["loss_to_best_response"], guard, "Reported response loss differs")
    return dict(index=index, tolerance=delta, payoff=float(scores[index]),
                loss=float(losses[index]), complexity=minimum_complexity,
                eligible_count=int(eligible.sum()), minimum_complexity_count=int(minimal.sum()))


def verify(run, epsilon=1e-4, numerical_guard=1e-10, space=None):
    run = Path(run)
    require(math.isfinite(epsilon) and epsilon > 0, "epsilon must be finite and positive")
    require(math.isfinite(numerical_guard) and numerical_guard > 0, "guard must be finite and positive")
    manifest = load_json(run / "manifest.json")
    state = load_json(run / "state.json")
    fingerprint = manifest.get("fingerprint")
    settings = {key: value for key, value in manifest.items() if key != "fingerprint"}
    require(fingerprint == digest_json(settings), "Manifest fingerprint does not match its contents")
    require(state.get("fingerprint") == fingerprint, "Run state belongs to another manifest")
    require(state.get("status") == "certified_finite_sample", "Run is not finished with a full finite-sample certificate")
    require(manifest.get("code_sha256") == source_fingerprint(), "Frozen solver source fingerprint changed")
    if space is None:
        space = build_policy_space(manifest["env"])
    require(manifest.get("policy_space_sha256") == space.signature_sha256,
            "Policy-space/environment fingerprint differs")
    require(manifest.get("canonical_policies") == space.count
            and manifest.get("raw_policies") == space.raw_count, "Policy-space counts differ")
    require(manifest.get("complexity_names") == list(space.complexity_names), "Complexity definition differs")
    certificate = state.get("latest_full_certificate", state.get("latest_certificate"))
    require(isinstance(certificate, dict), "Missing latest full certificate")
    round_index = checked_index(certificate["round"], 10**9)
    directory = run / f"round-{round_index:04d}"
    require(digest_json(load_json(directory / "certificate.json")) == digest_json(certificate),
            "Latest certificate differs from its stored round")
    ia, x = checked_mixture(certificate["mix_A"], space, numerical_guard)
    ib, y = checked_mixture(certificate["mix_B"], space, numerical_guard)
    scores_a, evidence_a = read_complete_scan(directory / "response-A", 0, ib, y, fingerprint, space)
    scores_b, evidence_b = read_complete_scan(directory / "response-B", 1, ia, x, fingerprint, space)
    upper, lower = float(np.max(scores_a)), float(np.min(scores_b))
    gap = max(0., upper - lower)
    require(lower <= upper + numerical_guard, "Mixed response bounds cross")
    for name, actual in (("upper", upper), ("lower", lower), ("gap", gap)):
        close(actual, certificate[name], numerical_guard, "Reported mixed " + name + " differs from arrays")
    close(scores_a[checked_index(certificate["best_response_A"], space.count)], upper,
          numerical_guard, "Reported best A is not an extremum")
    close(scores_b[checked_index(certificate["best_response_B"], space.count)], lower,
          numerical_guard, "Reported best B is not an extremum")
    selected_a = audit_simple_selection(certificate["simplest_response_A"], scores_a, 0, space, numerical_guard)
    selected_b = audit_simple_selection(certificate["simplest_response_B"], scores_b, 1, space, numerical_guard)
    a, b = selected_a["index"], selected_b["index"]
    pair = load_json(run / "simple_pair.json")
    require(pair.get("status") in ("certified_finite_sample", "failed_bound"), "Pure-pair check is incomplete")
    require(pair.get("index_A") == a and pair.get("index_B") == b, "Pure check belongs to different simple policies")
    expected_pair = digest_json(dict(run=fingerprint, a=a, b=b, epsilon=pair["epsilon"]))
    require(pair.get("fingerprint") == expected_pair, "Pure-pair fingerprint differs")
    pure_a, evidence_pa = read_complete_scan(run / "simple-pair" / "response-A", 0, [b], [1.], fingerprint, space)
    pure_b, evidence_pb = read_complete_scan(run / "simple-pair" / "response-B", 1, [a], [1.], fingerprint, space)
    pure_upper, pure_lower = float(np.max(pure_a)), float(np.min(pure_b))
    pure_gap = max(0., pure_upper - pure_lower)
    require(pure_lower <= pure_upper + numerical_guard, "Pure response bounds cross")
    pair_value = float(pure_a[a])
    close(pair_value, float(pure_b[b]), numerical_guard, "The two pure scans disagree on their shared pair")
    for name, actual in (("value", pair_value), ("upper", pure_upper), ("lower", pure_lower),
                         ("pure_gap", pure_gap), ("unilateral_regret_A", max(0., pure_upper-pair_value)),
                         ("unilateral_regret_B", max(0., pair_value-pure_lower))):
        close(actual, pair[name], numerical_guard, "Reported pure " + name + " differs from arrays")
    conditions = dict(
        complete_coverage=True, source_and_environment_fingerprints_match=True,
        independently_verified_lexicographic_minima=True,
        candidate_set_A_contains_all_epsilon_secure_pure_policies=(selected_a["tolerance"] >= gap+epsilon+numerical_guard),
        candidate_set_B_contains_all_epsilon_secure_pure_policies=(selected_b["tolerance"] >= gap+epsilon+numerical_guard),
        chosen_pure_pair_is_epsilon_secure=(pure_gap <= epsilon-numerical_guard),
    )
    passed = all(conditions.values())
    return dict(
        schema=1, status="certified_finite_sample_simplicity" if passed else "not_certified",
        conditions=conditions, complete_coverage=True, fingerprint=fingerprint,
        source_sha256=manifest["code_sha256"], policy_space_sha256=space.signature_sha256,
        env=manifest["env"], paths=manifest["paths"], seed=manifest["seed"], years=manifest["years"],
        round=round_index, epsilon=epsilon, numerical_guard=numerical_guard,
        numerical_guard_is_proved_error_bound=False,
        numerical_interpretation="Floating-point certificate with declared guard; no interval-arithmetic proof",
        mixed_lower=lower, mixed_upper=upper, mixed_gap=gap,
        pure_lower=pure_lower, pure_upper=pure_upper, pure_gap=pure_gap,
        selected_A=selected_a, selected_B=selected_b,
        complexity_names=list(space.complexity_names), scans=[evidence_a, evidence_b, evidence_pa, evidence_pb],
        claim=("Componentwise least lexicographic complexity among all pure pairs in the declared finite game with total exploitability <= epsilon"
               if passed else None),
        scope="Complete declared finite v5 GRID, fixed Monte Carlo sample, pure strategies, declared lexicographic complexity",
        stochastic_population_certificate=False, all_societal_rules_certificate=False,
        all_mixed_equilibria_simplicity_certificate=False,
        verification="Audits stored exhaustive payoff arrays and journals; does not rerun simulation payoffs",
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--epsilon", type=float, default=1e-4)
    parser.add_argument("--numerical-guard", type=float, default=1e-10)
    args = parser.parse_args(argv)
    try:
        result = verify(args.run, args.epsilon, args.numerical_guard)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        result = dict(schema=1, status="not_certified", complete_coverage=False,
                      error=str(exc), stochastic_population_certificate=False)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.out.with_suffix(args.out.suffix + ".tmp")
    temporary.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    temporary.replace(args.out)
    print(json.dumps({key: result.get(key) for key in ("status", "pure_gap", "mixed_gap", "epsilon", "error")}, ensure_ascii=False))
    return 0 if result["status"] == "certified_finite_sample_simplicity" else 2


if __name__ == "__main__":
    raise SystemExit(main())
