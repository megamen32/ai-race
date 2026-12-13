#!/usr/bin/env python3
"""Plan v11 from archived paired paths; never execute a research simulation.

The power calculation is a normal approximation using v10 variance. It is an
initial budget, not evidence that an unimplemented v11 solver has that variance
or throughput. A separate v11 pilot must lock the final run plan.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np
from scipy.stats import chi2, norm

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def normal_sample_size(sd, effect, *, alpha, family_size, power):
    if not math.isfinite(sd) or sd < 0 or not math.isfinite(effect) or effect <= 0:
        raise ValueError("Positive finite effect and nonnegative finite standard deviation required")
    if not 0 < alpha < 1 or not 0.5 < power < 1:
        raise ValueError("Invalid alpha or target power")
    if isinstance(family_size, bool) or int(family_size) != family_size or family_size < 1:
        raise ValueError("Family size must be a positive integer")
    if sd == 0:
        return None  # An observed constant sample is not a variance certificate.
    z = norm.ppf(1 - alpha / (2 * family_size)) + norm.ppf(power)
    return max(2, math.ceil((float(z) * sd / effect) ** 2))


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def write_csv(path, rows):
    if not rows:
        raise ValueError("Empty planning evidence")
    fields = list(rows[0])
    with Path(path).open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_archived_case(base, key, expected, hashes):
    if key not in expected:
        raise ValueError(f"Unknown source case {key}")
    folder = base / "cases" / key
    receipt = json.loads((folder / "completed.json").read_text())
    if receipt.get("status") != "completed":
        raise ValueError(f"Incomplete archived case {key}")
    required = {"protocol.json", "result.json", "final-paths.npz"}
    if not required.issubset(receipt.get("files_sha256", {})):
        raise ValueError(f"Missing source hashes {key}")
    for name in sorted(required):
        source = folder / name
        actual = sha(source)
        if actual != receipt["files_sha256"][name]:
            raise ValueError(f"Source checksum mismatch {key}/{name}")
        hashes[str(source.relative_to(base))] = actual
    result = json.loads((folder / "result.json").read_text())
    with np.load(folder / "final-paths.npz", allow_pickle=False) as arrays:
        metrics = arrays["metrics"].tolist()
        index = metrics.index("gdp")
        families = arrays["families"].tolist()
        values = {family: arrays["focal"][i, :, index].copy()
                  for i, family in enumerate(families)}
        identities = arrays["path_indices"].copy()
        seed = int(arrays["seed"])
    if len(identities) != result["paths"] or seed != int(result["seed"]):
        raise ValueError(f"Path identity mismatch in {key}")
    if set(families) != set(expected[key]["families"]):
        raise ValueError(f"Frozen family mismatch in {key}")
    if not all(np.isfinite(v).all() for v in values.values()):
        raise ValueError(f"Nonfinite archived outcome in {key}")
    return values, identities, seed, result


def quantiles(values):
    a = np.asarray(values, dtype=float)
    return {name: float(np.quantile(a, q))
            for name, q in [("min", 0), ("median", .5), ("p90", .9), ("p95", .95), ("max", 1)]}


def validate_frozen_world_binding(protocol_bytes, frozen_bytes):
    """Accept a documented non-world amendment without regenerating inputs.

    The historical protocol hash alone is insufficient: every prior, draw,
    namespace, anchor and prefix must reproduce from the amended protocol.
    This function performs input-only arithmetic and never writes worlds.
    """
    from scripts import freeze_v11_design as freeze

    protocol = json.loads(protocol_bytes)
    frozen = json.loads(frozen_bytes)
    current_hash = hashlib.sha256(protocol_bytes).hexdigest()
    frozen_hash = hashlib.sha256(frozen_bytes).hexdigest()
    generator_hash = sha(freeze.__file__)
    if frozen.get("generator_sha256") != generator_hash:
        raise ValueError("Frozen worlds refer to a different generator")
    amended = frozen.get("protocol_sha256") != current_hash
    if amended:
        receipt = protocol.get("pre_run_amendments", {})
        required = {
            "preserved_world_protocol_sha256": frozen.get("protocol_sha256"),
            "preserved_world_generator_sha256": generator_hash,
            "preserved_worlds_sha256": frozen_hash,
            "preserved_parameter_priors_sha256": frozen.get("parameter_priors_sha256"),
            "preserved_population_sha256": frozen.get("population_sha256"),
            "primary_distribution_unchanged": True,
            "frozen_world_file_must_not_be_rewritten": True,
        }
        if any(receipt.get(key) != value for key, value in required.items()):
            raise ValueError("Incomplete or inconsistent preserved-world amendment")
    regenerated = freeze.build_manifest(protocol_bytes)
    ignored = {"protocol_sha256", "numpy_version"}
    old_inputs = {key: value for key, value in frozen.items() if key not in ignored}
    new_inputs = {key: value for key, value in regenerated.items() if key not in ignored}
    if old_inputs != new_inputs:
        raise ValueError("Amended protocol changes frozen worlds, priors, anchors or streams")
    return dict(
        mode="preserved_inputs_after_explicit_amendment" if amended else "exact_protocol_hash",
        current_protocol_sha256=current_hash,
        original_world_protocol_sha256=frozen["protocol_sha256"],
        world_generator_sha256=generator_hash,
        frozen_worlds_sha256=frozen_hash,
        parameter_priors_sha256=frozen["parameter_priors_sha256"],
        population_sha256=frozen["population_sha256"],
        all_frozen_input_fields_reproduced=True,
        frozen_files_written=False,
    )


def analyze(base, destination, effect_fraction=.01):
    from versions.v11.design import catalog_summary, stage_budgets

    if not 0 < effect_fraction < 1:
        raise ValueError("Effect fraction must be in (0,1)")
    base = Path(base)
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    manifest_path = base / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    expected = {case["key"]: case for case in manifest["cases"]}
    with (base / "comparisons.csv").open() as stream:
        comparisons = list(csv.DictReader(stream))
    if len(comparisons) != manifest["primary_family_size"]:
        raise ValueError("Incomplete archived contrast family")
    hashes = {"manifest.json": sha(manifest_path), "comparisons.csv": sha(base / "comparisons.csv")}
    cache = {key: read_archived_case(base, key, expected, hashes) for key in expected}
    protocol_path = ROOT / "versions/v11/protocol.json"
    protocol_bytes = protocol_path.read_bytes()
    protocol = json.loads(protocol_bytes)
    inference = protocol["inference"]
    worlds_path = ROOT / "versions/v11/worlds.json"
    frozen_bytes = worlds_path.read_bytes()
    frozen = json.loads(frozen_bytes)
    world_binding = validate_frozen_world_binding(protocol_bytes, frozen_bytes)
    expected_checksum = f"{sha(worlds_path)}  {worlds_path.name}\n"
    if Path(str(worlds_path) + ".sha256").read_text() != expected_checksum:
        raise ValueError("Frozen world checksum differs")
    if frozen["width_confirmation_count"] != protocol["width_panel"]["confirmation_world_count"]:
        raise ValueError("Width-panel budget does not match the frozen input stratum")
    scenarios = [
        ("single", 1, inference["alpha_effect"]),
        ("primary_64_worlds", inference["primary_family_size"], inference["alpha_effect"]),
        ("secondary_reserve", inference["secondary_family_cap"], inference["alpha_secondary_hypotheses"]),
    ]
    records = []
    validation_error = 0.
    for contrast in comparisons:
        left, right = cache[contrast["left_case"]], cache[contrast["right_case"]]
        if left[2] != right[2] or not np.array_equal(left[1], right[1]):
            raise ValueError("Unpaired archived paths")
        a = left[0][contrast["left_family"]]
        b = right[0][contrast["right_family"]]
        differences = a - b
        n = len(differences)
        sd = float(np.std(differences, ddof=1))
        mean_b = float(np.mean(b))
        if mean_b <= 0 or n != int(contrast["n"]):
            raise ValueError("Invalid archived reference scale")
        discrepancy = abs(sd / math.sqrt(n) - float(contrast["stderr"]))
        validation_error = max(validation_error, discrepancy)
        if discrepancy > 1e-8:
            raise ValueError("Archived paired stderr does not reproduce")
        # A Gaussian variance approximation, explicitly not a robust bound.
        sd_upper = sd * math.sqrt((n - 1) / float(chi2.ppf(.05, n - 1)))
        effect = effect_fraction * mean_b
        row = dict(comparison_id=contrast["comparison_id"], kind=contrast["kind"],
                   cohort=contrast["cohort"], left_width=int(contrast["left_width"]),
                   right_width=int(contrast["right_width"]), source_pairs=n,
                   reference_gdp=mean_b, target_absolute_effect=effect,
                   paired_sd=sd, paired_sd_upper95_gaussian=sd_upper,
                   source_seed=str(left[2]))
        for label, m, alpha in scenarios:
            for power in [.8, .9]:
                row[f"{label}_n{int(power*100)}"] = normal_sample_size(
                    sd, effect, alpha=alpha, family_size=m, power=power)
                row[f"{label}_n{int(power*100)}_variance_upper"] = normal_sample_size(
                    sd_upper, effect, alpha=alpha, family_size=m, power=power)
        records.append(row)
    write_csv(destination / "paired-power.csv", records)
    timing_rows = []
    for key, (_, _, _, result) in cache.items():
        denominator = result["paths"] * len(result["families"])
        timing_rows.append(dict(case=key, width=result["width"],
                                paths_per_policy=result["paths"], policies=len(result["families"]),
                                workers=result["workers"], elapsed_seconds=result["seconds"],
                                wall_seconds_per_policy_path=result["seconds"] / denominator))
    write_csv(destination / "archived-throughput.csv", timing_rows)
    timing = {str(width): quantiles([r["wall_seconds_per_policy_path"] for r in timing_rows
                                     if r["width"] == width])
              for width in sorted({r["width"] for r in timing_rows})}
    power_summary = {}
    for label, m, alpha in scenarios:
        power_summary[label] = {"family_size": m, "family_alpha": alpha}
        for power in [80, 90]:
            for suffix in ["", "_variance_upper"]:
                field = f"{label}_n{power}{suffix}"
                valid = [r[field] for r in records if r[field] is not None]
                power_summary[label][field] = quantiles(valid) if valid else None
    maximum = max(r["secondary_reserve_n90_variance_upper"] or 0 for r in records)
    initial_paths = max(2048, 2 ** math.ceil(math.log2(max(2, maximum))))
    primary_maximum = max(r["primary_64_worlds_n90_variance_upper"] or 0 for r in records)
    primary_initial_paths = max(2048, 2 ** math.ceil(math.log2(max(2, primary_maximum))))
    panels_path = ROOT / protocol["secondary_panels_manifest"]["path"]
    if sha(panels_path) != protocol["secondary_panels_manifest"]["sha256"]:
        raise ValueError("Secondary panel manifest differs from the frozen design")
    panels = json.loads(panels_path.read_text())
    if sum(p["contrast_slots"] for p in panels["panels"]) != panels["total_contrast_slots"]:
        raise ValueError("Secondary contrast accounting mismatch")
    if panels["total_contrast_slots"] > panels["inference_family_cap"]:
        raise ValueError("Secondary contrast family exceeds its declared reserve")
    budgets = []
    rate = timing["4"]["median"]
    for worlds in [16, 32, 64]:
        for n_final in sorted({2048, 4096, 8192, initial_paths}):
            stages = stage_budgets(worlds, n_final)
            total = worlds * (26880 + 12288 + 15 * n_final)
            discovery = protocol["additional_budget_reservations"]["discovery_plus_robust_selection_without_final"]
            with_robust = total + discovery + worlds * n_final
            robust_extension = 4 * worlds * max(0, initial_paths - n_final)
            reference_paths = 12 * worlds * n_final
            calibration_paths = protocol["calibration_budget"]["total_trajectories"]
            budgets.append(dict(worlds=worlds, final_paths=n_final,
                                counts=stages, upper_trajectory_slots=total,
                                legacy_reference_hours=total * rate / 3600,
                                with_discovery_and_robust_at_primary_N=with_robust,
                                robust_secondary_extension=robust_extension,
                                with_discovery_and_secondary_powered_robust=with_robust + robust_extension,
                                legacy_reference_hours_including_secondary_powered_robust=(with_robust + robust_extension)*rate/3600,
                                paired_failure_reference_trajectories=reference_paths,
                                independent_calibration_trajectories=calibration_paths,
                                full_base_with_reference_and_calibration=with_robust+robust_extension+reference_paths+calibration_paths,
                                full_base_legacy_reference_hours=(with_robust+robust_extension+reference_paths+calibration_paths)*rate/3600,
                                v11_wall_hours=None))
    report = dict(
        schema="ai-race-v11-preflight/1", status="planning-only",
        source_kind="published v10-width independent confirmation; no v11 outcomes",
        source_execution_commit=manifest.get("runtime", {}).get("git_head"),
        source_contrasts=len(records), source_cases=len(cache),
        source_pairs_per_policy=manifest["paths"], source_workers=sorted({r["workers"] for r in timing_rows}),
        source_stderr_max_discrepancy=validation_error,
        effect_fraction=effect_fraction,
        power_method="two-sided normal approximation with Bonferroni; SD from paired archived GDP differences",
        variance_upper_method="one-sided95 chi-square approximation under Gaussian differences; not a distribution-free bound",
        reference_scale="1% of each archived right-policy mean is a planning proxy; v11 freezes an independent reference ensemble",
        power=power_summary,
        initial_budget_paths=initial_paths,
        initial_primary_budget_paths=primary_initial_paths,
        initial_secondary_budget_paths=initial_paths,
        allocation_note="Primary and secondary families may lock different N using independent pilot variances; the larger reserve is not imposed on every primary policy.",
        final_v11_paths_locked=False,
        final_lock_rule="independent v11 variance pilot, same formula, power90, round up to power of2, cap32768; otherwise unresolved gate",
        zero_variance_contrasts=sum(r["paired_sd"] == 0 for r in records),
        catalog=catalog_summary(),
        archived_throughput_by_width=timing,
        main_stage_budgets=budgets,
        secondary_budget=dict(
            manifest_sha256=sha(panels_path), family_cap=panels["inference_family_cap"],
            declared_contrast_slots=panels["total_contrast_slots"],
            full_policy_slots=panels["total_policy_slots"],
            continuation_branch_slots=panels["total_continuation_branch_slots"],
            common_N_planning_proxy=initial_paths,
            full_trajectory_slots_at_proxy_N=panels["total_policy_slots"]*initial_paths,
            continuation_branches_at_proxy_N=panels["total_continuation_branch_slots"]*initial_paths,
            additional_search_validation_paths=panels["total_search_validation_paths"],
            scope="Reserve only; each panel locks its own independent-pilot N. Branch horizons, calibration, C probes, continuation fitting, audits and selected reoptimization remain separately charged."),
        archived_primary_seconds=sum(r["elapsed_seconds"] for r in timing_rows),
        runtime_scope="measured past40-worker v10 run; reference scale only, not a v11 forecast or guaranteed lower bound",
        v11_runtime_measured=False,
        source_sha256=hashes,
        design_protocol_sha256=sha(protocol_path),
        frozen_world_binding=world_binding,
        frozen_worlds_sha256=sha(worlds_path),
        frozen_world_counts={name: len(values) for name, values in frozen["populations"].items()},
        analysis_script_sha256=sha(__file__),
        limitations=[
            "New endogenous decisions may change both variance and runtime substantially.",
            "Archived timing contains scheduling/parallel overhead and is not single-core CPU cost.",
            "Primary catalog and game solver are planning objects, not a completed v11 engine.",
            "Normal power approximation does not establish exact power for heavy tails or rare events.",
            "Final policy/width selection remains independent of final outcomes.",
        ],
    )
    write_json(destination / "preflight.json", report)
    return {k: report[k] for k in ["status", "source_contrasts", "source_cases",
                                   "source_stderr_max_discrepancy", "initial_budget_paths",
                                   "initial_primary_budget_paths", "initial_secondary_budget_paths",
                                   "final_v11_paths_locked", "v11_runtime_measured"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "versions/v10_width/results/confirmation-run")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--effect-fraction", type=float, default=.01)
    args = parser.parse_args()
    print(json.dumps(analyze(args.source, args.out, args.effect_fraction), ensure_ascii=False))


if __name__ == "__main__":
    main()
