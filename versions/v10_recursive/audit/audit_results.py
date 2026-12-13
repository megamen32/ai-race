#!/usr/bin/env python3
"""Independent Stage F result aggregation and paired-statistics auditor.

Engine-free API:
    analyze_records(records, *, country_order=..., comparisons=None,
                    selections=None, approximation_errors=None, ...)
    compare_approximations(reference_records, approximate_records, ...)

Input is JSON list / {records:[...]} / NDJSON, optionally gzip. Expected array
fields are gdp, gdp_ratio, hit_year, race, catastrophe, will, in the explicit
country_order. Independent units are (seed,path), never individual countries.

An explicit comparison is:
 {case_id, split:'final', objective:'gdp'|'race'|'p5'|'catastrophe',
  a:'profile-a', b:'profile-b', id:'optional-stable-comparison-id'}
All differences are oriented as benefit of A over B; catastrophe is risk(B)-risk(A).

Frozen selections are:
 {selection_split:'validation', evaluation_split:'final', by_case:{
   case_id:{gdp:{D:profile_id,T:profile_id,H:profile_id}, ...}}}
Final samples do not reselect finalists. Selection provenance fields are retained.

Error allowance mapping by comparison ID:
 {id:{absolute_error:0.01, units:'gdp_input_units'|'probability',
      scope:'same_target', case_id:'...', evidence:'...'}}
Small-model evidence never certifies a different large target. Missing allowance
does not mean zero error. A positive conclusion is limited to the measured
target error envelope and the declared search/interval coverage.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from collections.abc import Mapping, Sequence
import csv
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import sys

import numpy as np
import scipy

try:
    from .audit_statistics import mean_ci, paired_quantile_ci, paired_quantile_contrast_ci, wilson
    from .audit_observables import validate_observables, summarize_observables, SCHEMA as OBSERVABLES_SCHEMA
except ImportError:
    from audit_statistics import mean_ci, paired_quantile_ci, paired_quantile_contrast_ci, wilson
    from audit_observables import validate_observables, summarize_observables, SCHEMA as OBSERVABLES_SCHEMA

COUNTRIES = ("USA", "CHN", "DEU", "JPN", "IND", "RUS")
ARRAY_FIELDS = ("gdp", "gdp_ratio", "hit_year", "race", "catastrophe", "will")
ALL_ACTOR_FIELDS = ("gdp_all", "hit_year_all", "race_all")
OBJECTIVES = ("gdp", "race", "p5", "catastrophe")
DIAGNOSTICS = ("max_mass_error", "max_ledger_error", "max_chip_excess", "trade_net", "world_transfer_net", "parent_refund_deviation")
OPTIONAL_SCALARS = ("transfer_forecast_error", "transfer_settled", "parent_transfer_settled", "path_factor_average", "gate_covariance_gap", "world_factor_average", "unfunded_project_commits")


def verify_rule_catalog(catalog):
    """Classify plain rule records directly from handoff definitions."""
    result = {}
    counts = {"D": 0, "T": 0, "H": 0}
    for rule in catalog:
        identity = int(rule["id"])
        if identity in result:
            raise ValueError("duplicate rule ID in supplied catalog")
        if rule["s"] >= .5 and not rule["purge"] and rule["r"] > 0 and rule["te"] > 0 and rule["se"] == 0:
            family = "D"
        elif rule["s"] <= .5 and rule["r"] == 0 and rule["te"] == 0:
            family = "T"
        else:
            family = "H"
        if "family" in rule and rule["family"] != family:
            raise ValueError(f"rule {identity} has incorrectly labeled family")
        result[identity] = family
        counts[family] += 1
    return result, counts


def load_records(path: str | Path):
    path = Path(path)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as source:
        text = source.read()
    is_csv = path.name.endswith((".csv", ".csv.gz"))
    if is_csv:
        value = []
        for raw in csv.DictReader(io.StringIO(text)):
            row = {}
            for key, token in raw.items():
                if key in ("case_id", "profile_id", "split", "focal"):
                    row[key] = token
                else:
                    try:
                        row[key] = json.loads(token)
                    except (json.JSONDecodeError, TypeError):
                        row[key] = token
            value.append(row)
    else:
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            value = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(value, dict):
        if "records" in value:
            value = value["records"]
        elif "case_id" in value:
            value = [value]
        else:
            raise ValueError(f"{path}: JSON object must contain records")
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise ValueError(f"{path}: records must be JSON objects")
    return value


def _stable_seed(value, seed):
    digest = hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).digest()
    return (int.from_bytes(digest[:8], "little") ^ int(seed)) % (2 ** 64)


def _group_key(row):
    return str(row["case_id"]), str(row["split"]), str(row["profile_id"])


def _path_key(row):
    return int(row["seed"]), int(row["path"])


def _focal_index(row, country_order):
    focal = row["focal"]
    if isinstance(focal, int):
        if not 0 <= focal < len(country_order):
            raise ValueError("focal index outside supplied country order")
        return focal
    try:
        return list(country_order).index(focal)
    except ValueError as exc:
        raise ValueError(f"unknown focal country {focal!r}; explicit country_order required") from exc


def _validate(records, country_order, years=None, require_observables=False):
    if len(country_order) != 6 or set(country_order) != set(COUNTRIES):
        raise ValueError("country_order must contain the same six explicit countries exactly once")
    grouped = defaultdict(list)
    seen = set()
    profile_signatures = {}
    split_paths = defaultdict(lambda: defaultdict(set))
    for row in records:
        for key in ("case_id", "profile_id", "split", "seed", "path", "focal", "rule_ids"):
            if key not in row:
                raise ValueError(f"missing record field {key}")
        focal = _focal_index(row, country_order)
        profile_key = str(row["case_id"]), str(row["profile_id"])
        signature = focal, tuple(row["rule_ids"])
        if profile_key in profile_signatures and profile_signatures[profile_key] != signature:
            raise ValueError(f"{profile_key}: candidate identity/rules changed between sample splits")
        profile_signatures[profile_key] = signature
        key = _group_key(row) + _path_key(row)
        if key in seen:
            raise ValueError(f"duplicate independent path record: {key}")
        seen.add(key)
        for field in ARRAY_FIELDS:
            if field not in row or not isinstance(row[field], list) or len(row[field]) != len(country_order):
                raise ValueError(f"{key}: {field} must have six entries in country_order")
            if not all(isinstance(x, (int, float)) and math.isfinite(x) for x in row[field]):
                raise ValueError(f"{key}: nonfinite/nonnumeric {field}")
        if min(row["gdp"]) < 0 or min(row["gdp_ratio"]) < 0:
            raise ValueError(f"{key}: negative GDP")
        for field in ("race", "will"):
            if min(row[field]) < -1e-12 or max(row[field]) > 1 + 1e-12:
                raise ValueError(f"{key}: {field} outside [0,1]")
        if sum(row["race"]) > 1 + 1e-10:
            raise ValueError(f"{key}: six explicit race credits exceed one")
        present_all = [field in row for field in ALL_ACTOR_FIELDS]
        if any(present_all):
            if not all(present_all):
                raise ValueError(f"{key}: gdp_all/hit_year_all/race_all must be supplied together")
            size = len(row["gdp_all"])
            if size < 6 or any(not isinstance(row[field], list) or len(row[field]) != size for field in ALL_ACTOR_FIELDS):
                raise ValueError(f"{key}: inconsistent all-economic-actor array lengths")
            if not all(isinstance(value, (int, float)) and math.isfinite(value) for field in ALL_ACTOR_FIELDS for value in row[field]):
                raise ValueError(f"{key}: invalid all-economic-actor outcomes")
            for six, full in (("gdp", "gdp_all"), ("hit_year", "hit_year_all"), ("race", "race_all")):
                if row[six] != row[full][:6]:
                    raise ValueError(f"{key}: first six {full} values differ from explicit-country field")
            if min(row["gdp_all"]) < 0 or min(row["race_all"]) < -1e-12 or max(row["race_all"]) > 1 + 1e-12:
                raise ValueError(f"{key}: invalid all-actor GDP/race range")
            total_credit = math.fsum(row["race_all"])
            if not (math.isclose(total_credit, 0., abs_tol=1e-10) or math.isclose(total_credit, 1., abs_tol=1e-10)):
                raise ValueError(f"{key}: complete-world race credits must sum to zero or one")
            if "world_gdp" in row and not math.isclose(math.fsum(row["gdp_all"]), row["world_gdp"], rel_tol=1e-12, abs_tol=1e-9):
                raise ValueError(f"{key}: world_gdp differs from complete economic-actor GDP sum")
            horizon = row.get("years", years)
            if horizon is not None:
                if not isinstance(horizon, int) or horizon < 1:
                    raise ValueError("positive integer race horizon required")
                hit = row["hit_year_all"]
                if any(value != int(value) or value < 0 or value > horizon + 1 for value in hit):
                    raise ValueError(f"{key}: invalid hit-year/sentinel convention")
                first = min(hit)
                count = hit.count(first) if first <= horizon else 0
                expected = [1 / count if count and value == first else 0. for value in hit]
                if any(abs(a - b) > 1e-12 for a, b in zip(row["race_all"], expected)):
                    raise ValueError(f"{key}: race credit does not match first hit among ALL economic actors")
        if any(value not in (0, 1) for value in row["catastrophe"]):
            raise ValueError(f"{key}: catastrophe must be a binary path outcome")
        for field in ("world_gdp", "naive_product", "path_accounting_w", *DIAGNOSTICS, *OPTIONAL_SCALARS):
            if field in row and (not isinstance(row[field], (int, float)) or not math.isfinite(row[field])):
                raise ValueError(f"{key}: nonfinite/nonnumeric {field}")
        if all(field in row for field in ("path_factor_average", "gate_covariance_gap", "naive_product")):
            if not math.isclose(row["gate_covariance_gap"], row["path_factor_average"]-row["naive_product"], rel_tol=1e-10, abs_tol=1e-12):
                raise ValueError(f"{key}: gate_covariance_gap disagrees with path factor minus naive product")
        if "unfunded_project_commits" in row and (row["unfunded_project_commits"]<0 or row["unfunded_project_commits"]!=int(row["unfunded_project_commits"])):
            raise ValueError(f"{key}: unfunded_project_commits must be a nonnegative count")
        if "world_gdp" in row and row["world_gdp"] + 1e-7 * max(1., row["world_gdp"]) < sum(row["gdp"]):
            raise ValueError(f"{key}: world GDP excludes some explicit-country output or uses different units")
        if "level_w" in row and not all(math.isfinite(x) and -1e-12 <= x <= 1 + 1e-12 for x in row["level_w"]):
            raise ValueError(f"{key}: invalid local-level W")
        validate_observables(row,country_order=country_order,years=years,required=require_observables)
        grouped[_group_key(row)].append(row)
        split_paths[str(row["case_id"])][str(row["split"])].add(_path_key(row))
    for key, rows in grouped.items():
        if len({_focal_index(row, country_order) for row in rows}) != 1:
            raise ValueError(f"{key}: focal identity varies inside a candidate sample")
        if len({tuple(row["rule_ids"]) for row in rows}) != 1:
            raise ValueError(f"{key}: candidate rule vector changes across paths")
        if all("gdp_all" in row for row in rows) and len({len(row["gdp_all"]) for row in rows}) != 1:
            raise ValueError(f"{key}: physical actor set size changes across paths")
        rows.sort(key=_path_key)
    disjoint = []
    for case, splits in split_paths.items():
        names = sorted(splits)
        for i, first in enumerate(names):
            for second in names[i + 1:]:
                overlap = splits[first] & splits[second]
                if overlap:
                    raise ValueError(f"{case}: overlapping independent paths in {first}/{second}")
                disjoint.append({"case_id": case, "first": first, "second": second, "overlap": 0})
    return grouped, disjoint


def _array(rows, key, focal):
    return np.asarray([row[key][focal] for row in rows], dtype=np.float64)


def _summary(rows, country_order, alpha):
    focal = _focal_index(rows[0], country_order)
    n = len(rows)
    fields = {key: _array(rows, key, focal) for key in ARRAY_FIELDS}
    result = {
        "case_id": str(rows[0]["case_id"]), "split": str(rows[0]["split"]),
        "profile_id": str(rows[0]["profile_id"]), "focal": country_order[focal],
        "rule_ids": rows[0]["rule_ids"], "n": n,
        "seeds": sorted({int(row["seed"]) for row in rows}),
        "path_key_sha256": hashlib.sha256(json.dumps([_path_key(row) for row in rows], separators=(",", ":")).encode()).hexdigest(),
        "objective_scores": {
            "gdp": float(np.mean(fields["gdp"])),
            "race": float(np.mean(fields["race"])),
            "p5": float(np.quantile(fields["gdp"], .05, method="linear")),
            "catastrophe": -float(np.mean(fields["catastrophe"])),
        },
        "gdp_mean": float(np.mean(fields["gdp"])),
        "gdp_p5": float(np.quantile(fields["gdp"], .05, method="linear")),
        "gdp_ratio_mean": float(np.mean(fields["gdp_ratio"])),
        "gdp_ratio_p5": float(np.quantile(fields["gdp_ratio"], .05, method="linear")),
        "race_mean": float(np.mean(fields["race"])),
        "catastrophe_mean": float(np.mean(fields["catastrophe"])),
        "catastrophe_wilson": wilson(int(np.sum(fields["catastrophe"])), n, alpha=alpha),
        "W_mean": float(np.mean(fields["will"])),
        "p5_tail_observations_expected": n * .05,
        "country_outcomes": [],
    }
    for index, country in enumerate(country_order):
        data = {field: _array(rows, field, index) for field in ARRAY_FIELDS}
        result["country_outcomes"].append({
            "country": country, "gdp_mean": float(np.mean(data["gdp"])),
            "gdp_p5": float(np.quantile(data["gdp"], .05, method="linear")),
            "gdp_ratio_mean": float(np.mean(data["gdp_ratio"])),
            "race_mean": float(np.mean(data["race"])),
            "catastrophe_mean": float(np.mean(data["catastrophe"])),
            "W_mean": float(np.mean(data["will"])),
        })
    diagnostics = {}
    for field in ("world_capture", "world_emergency", "world_turnovers"):
        if all(field in row for row in rows):
            result[field + "_mean"] = float(np.mean([row[field] for row in rows]))
    if all("capture_nodes" in row for row in rows):
        result["focal_any_capture_frequency"] = float(np.mean([row["capture_nodes"][focal] > 0 for row in rows]))
        result["any_node_capture_frequency"] = float(np.mean([any(value > 0 for value in row["capture_nodes"]) or bool(row.get("world_capture", False)) for row in rows]))
        result["capture_scope_note"] = "finite-promise capture only; initially indefinite emergency power is not counted as capture"
    if all(all(field in row for field in ALL_ACTOR_FIELDS) for row in rows):
        result["world_race"] = {
            "all_actor_counts": sorted({len(row["gdp_all"]) for row in rows}),
            "explicit_six_credit_mean": float(np.mean([math.fsum(row["race_all"][:6]) for row in rows])),
            "other_economies_credit_mean": float(np.mean([math.fsum(row["race_all"][6:]) for row in rows])),
            "no_hit_frequency": float(np.mean([math.fsum(row["race_all"]) == 0 for row in rows])),
            "tie_frequency": float(np.mean([sum(credit > 0 for credit in row["race_all"]) > 1 for row in rows])),
        }
    for field in DIAGNOSTICS:
        if all(field in row for row in rows):
            diagnostics[field] = max(abs(float(row[field])) for row in rows)
    for field in ("world_gdp", "naive_product", "path_accounting_w", "trade_count", "elapsed_ms", *OPTIONAL_SCALARS):
        if all(field in row for row in rows):
            result[field + "_mean"] = float(np.mean([row[field] for row in rows]))
    if all("path_accounting_w" in row for row in rows):
        diagnostics["W_vs_path_accounting_max_error"] = max(abs(row["will"][focal] - row["path_accounting_w"]) for row in rows)
    if all("naive_product" in row and "path_factor_average" in row for row in rows):
        errors = [row["naive_product"] - row["path_factor_average"] for row in rows]
        diagnostics["naive_product_vs_path_factor_signed_mean_error"] = float(np.mean(errors))
        diagnostics["naive_product_vs_path_factor_max_path_error"] = max(abs(value) for value in errors)
        diagnostics["factor_scope"] = "plan-investment-weighted political gate/alignment factors; physical W has its separate budget/schedule denominator"
    elif all("naive_product" in row for row in rows):
        errors = [row["naive_product"] - row["will"][focal] for row in rows]
        diagnostics["naive_product_signed_mean_error"] = float(np.mean(errors))
        diagnostics["naive_product_max_path_error"] = max(abs(value) for value in errors)
        diagnostics["legacy_naive_scope"] = "legacy proxy has a different denominator from physical W; this difference alone does not test multilevel factorization"
    diagnostics["threshold_policy"] = "reported values only; physical/numerical tolerances must come from the run receipt"
    result["diagnostics"] = diagnostics
    observables=summarize_observables(rows,country_order=country_order)
    if observables is not None:
        result["observables"]=observables
    return result


def _comparison_id(item):
    return str(item.get("id", f"{item['case_id']}|{item.get('split', 'final')}|{item['objective']}|{item['a']}--{item['b']}"))


def compare_records(first, second, *, objective, country_order=COUNTRIES, alpha=.05,
                    bootstrap_repetitions=4000, bootstrap_seed=413063):
    a = {_path_key(row): row for row in first}
    b = {_path_key(row): row for row in second}
    if len(a) != len(first) or len(b) != len(second) or a.keys() != b.keys():
        raise ValueError("comparison requires unique, identical (seed,path) sets")
    if len(a) < 2:
        raise ValueError("paired inference needs at least two independent paths")
    keys = sorted(a)
    first, second = [a[key] for key in keys], [b[key] for key in keys]
    focal_a, focal_b = _focal_index(first[0], country_order), _focal_index(second[0], country_order)
    if focal_a != focal_b:
        raise ValueError("cannot silently compare different focal-country estimands")
    if objective not in OBJECTIVES:
        raise ValueError(f"unknown objective {objective}")
    field = "gdp" if objective in ("gdp", "p5") else objective
    av, bv = _array(first, field, focal_a), _array(second, field, focal_b)
    if objective == "p5":
        result = paired_quantile_ci(av, bv, q=.05, alpha=alpha, repetitions=bootstrap_repetitions, seed=bootstrap_seed)
        result["bootstrap_expected_draws_per_interval_tail"] = bootstrap_repetitions * alpha / 2
        result["bootstrap_resolution_insufficient"] = bootstrap_repetitions * alpha / 2 < 1
    elif objective == "catastrophe":
        result = mean_ci(bv, av, alpha=alpha, bound=(-1, 1))
    else:
        result = mean_ci(av, bv, alpha=alpha, bound=(-1, 1) if objective == "race" else None)
    result["orientation"] = "benefit of a over b; risk(b)-risk(a) for catastrophe"
    result["objective"] = objective
    result["units"] = "gdp_input_units" if objective in ("gdp", "p5") else "probability"
    return result


def _selection_comparisons(selections):
    if not selections:
        return [], None
    source_split = selections.get("selection_split")
    evaluation_split = selections.get("evaluation_split", "final")
    if source_split is None or source_split == evaluation_split:
        raise ValueError("frozen selections must name a distinct selection_split")
    items = []
    for case, goals in selections.get("by_case", {}).items():
        for objective, classes in goals.items():
            if objective not in OBJECTIVES:
                continue
            if set(classes) != {"D", "T", "H"}:
                raise ValueError("class selections need exactly D,T,H profiles")
            for pole in ("D", "T"):
                items.append({"case_id": case, "split": evaluation_split, "objective": objective,
                              "a": classes["H"], "b": classes[pole], "class_comparison": "H-" + pole,
                              "id": f"{case}|{evaluation_split}|{objective}|H-{pole}"})
    provenance = {key: value for key, value in selections.items() if key != "by_case"}
    provenance["audit_limit"] = "file metadata proves declared separation; chronological freeze additionally needs run receipt/hash provenance"
    return items, provenance


def _error_gate(comparison, allowance):
    if allowance is None:
        return {"verdict": "statistical_positive_error_unquantified" if comparison["lower"] > 0 else "advantage_not_established",
                "error_evidence_available": False, "supports_H_class_verdict": False}
    if isinstance(allowance, (int, float)):
        allowance = {"absolute_error": float(allowance), "scope": "unspecified"}
    error = allowance.get("absolute_error")
    if not isinstance(error, (int, float)) or not math.isfinite(error) or error < 0:
        raise ValueError("finite nonnegative measured absolute_error required")
    scope_matches = (allowance.get("scope") == "same_target" and allowance.get("case_id") == comparison["case_id"]
                     and allowance.get("units") == comparison["units"])
    margin = comparison["lower"] - error
    tail_ok = not comparison.get("tail_exploratory", False)
    resolution_ok = not comparison.get("bootstrap_resolution_insufficient", False)
    if scope_matches and margin > 0 and resolution_ok and tail_ok:
        verdict = "positive_beyond_measured_target_error"
    elif not scope_matches and comparison["lower"] > 0:
        verdict = "statistical_positive_error_scope_does_not_cover_target"
    elif not resolution_ok:
        verdict = "bootstrap_resolution_insufficient_for_requested_interval"
    elif not tail_ok:
        verdict = "tail_sample_exploratory"
    else:
        verdict = "advantage_not_established"
    return {"verdict": verdict, "error_evidence_available": True,
            "measured_absolute_error": error, "error_scope_matches_target": scope_matches,
            "lower_after_measured_error": margin, "error_evidence": allowance,
            "supports_H_class_verdict": verdict == "positive_beyond_measured_target_error",
            "limit": "measured target envelope is not a uniform accuracy proof over other structures"}


def analyze_records(records: Sequence[Mapping], *, country_order=COUNTRIES, comparisons=None,
                    selections=None, approximation_errors=None, planned_comparisons=None,
                    alpha=.05, bootstrap_repetitions=4000, bootstrap_seed=413063, receipt=None, rule_catalog=None, years=None):
    records = list(records)
    if not records:
        raise ValueError("no result records")
    if not 0 < alpha < 1:
        raise ValueError("0<alpha<1 required")
    if receipt and "years" in receipt:
        if years is not None and years != receipt["years"]:
            raise ValueError("supplied horizon differs from run receipt")
        years = receipt["years"]
    observable_schema=receipt.get("observables_schema") if receipt else None
    if observable_schema not in (None,OBSERVABLES_SCHEMA):
        raise ValueError("unsupported receipt observables_schema")
    grouped, disjoint = _validate(records, country_order, years=years,require_observables=observable_schema==OBSERVABLES_SCHEMA)
    if observable_schema==OBSERVABLES_SCHEMA and receipt.get("case",{}).get("world")=="hegemon":
        if any(row["split"] not in ("search","validation") and "annual_world_r" not in row for row in records):
            raise ValueError("new hegemon receipt requires annual_world_r outside search/validation")
    receipt_checks = []
    if receipt:
        if "country_order" in receipt and list(receipt["country_order"]) != list(country_order):
            raise ValueError("receipt country_order differs from the declared result order")
        if "world_actors" in receipt:
            identities = receipt["world_actors"]
            if list(identities[:6]) != list(country_order) or len(identities) != len(set(identities)):
                raise ValueError("receipt world actor identities are repeated or do not begin with the explicit six")
            if any("gdp_all" in row and len(row["gdp_all"]) != len(identities) for row in records):
                raise ValueError("all-actor result dimensions differ from the run receipt")
        if "tolerances" in receipt:
            for name, tolerance in receipt["tolerances"].items():
                field = {"mass": "max_mass_error", "ledger": "max_ledger_error", "chip": "max_chip_excess", "trade": "trade_net", "world_transfer": "world_transfer_net", "parent_refund":"parent_refund_deviation"}.get(name, name)
                if field in DIAGNOSTICS:
                    if not math.isfinite(tolerance) or tolerance < 0:
                        raise ValueError("receipt tolerances must be finite and nonnegative")
                    values = [abs(row[field]) for row in records if field in row]
                    if len(values) != len(records):
                        raise ValueError(f"receipt tolerance lacks raw values for {field}")
                    measured = max(values)
                    if measured > tolerance:
                        raise ValueError(f"{field}={measured} exceeds receipt tolerance {tolerance}")
                    receipt_checks.append({"field": field, "receipt_key": name, "measured": measured, "tolerance": tolerance, "passed": True})
                else:
                    receipt_checks.append({"receipt_key": name, "status": "not checked: no mapped raw diagnostic field"})
    summaries = [_summary(rows, country_order, alpha) for _, rows in sorted(grouped.items())]
    rule_families, class_counts = verify_rule_catalog(rule_catalog) if rule_catalog is not None else ({}, None)
    if rule_catalog is not None:
        for summary in summaries:
            try:
                summary["class_sequence"] = "".join(rule_families[int(identity)] for identity in summary["rule_ids"])
            except (KeyError, ValueError) as exc:
                raise ValueError("result contains a rule outside the supplied verified catalog") from exc
    rankings = defaultdict(dict)
    for key in sorted({(x[0], x[1]) for x in grouped}):
        subset = [row for row in summaries if (row["case_id"], row["split"]) == key]
        rankings[key[0]][key[1]] = {
            objective: [{"profile_id": row["profile_id"], "score": row["objective_scores"][objective]} for row in
                        sorted(subset, key=lambda x: (-x["objective_scores"][objective], x["profile_id"]))]
            for objective in OBJECTIVES
        }
    selected_items, selection_provenance = _selection_comparisons(selections)
    requested = list(comparisons or []) + selected_items
    ids = [_comparison_id(item) for item in requested]
    if len(ids) != len(set(ids)):
        raise ValueError("comparison IDs must be unique")
    if planned_comparisons is not None and (not isinstance(planned_comparisons, int) or planned_comparisons < len(requested) or planned_comparisons < 1):
        raise ValueError("planned_comparisons must cover every requested comparison")
    family_count = planned_comparisons if planned_comparisons is not None else max(len(requested), 1)
    adjusted_alpha = alpha / family_count
    errors = approximation_errors or {}
    results = []
    for item in requested:
        case, split = str(item["case_id"]), str(item.get("split", "final"))
        ka, kb = (case, split, str(item["a"])), (case, split, str(item["b"]))
        if ka not in grouped or kb not in grouped:
            raise ValueError(f"missing explicitly selected comparison sample: {ka} / {kb}")
        identifier = _comparison_id(item)
        result = compare_records(grouped[ka], grouped[kb], objective=item["objective"], country_order=country_order,
                                 alpha=adjusted_alpha, bootstrap_repetitions=bootstrap_repetitions,
                                 bootstrap_seed=_stable_seed(identifier, bootstrap_seed))
        result.update({"id": identifier, "case_id": case, "split": split, "a": str(item["a"]), "b": str(item["b"])})
        if "class_comparison" in item:
            result["class_comparison"] = item["class_comparison"]
            if rule_catalog is not None:
                expected_a, expected_b = item["class_comparison"].split("-")
                for rows, expected in ((grouped[ka], expected_a), (grouped[kb], expected_b)):
                    if any(rule_families[int(identity)] != expected for identity in rows[0]["rule_ids"]):
                        raise ValueError(f"frozen {expected} finalist contains a rule from a different operational class")
        result["decision"] = _error_gate(result, errors.get(identifier))
        results.append(result)
    h_claims = []
    selected_groups = defaultdict(dict)
    for result in results:
        if result.get("class_comparison") in ("H-D", "H-T"):
            selected_groups[(result["case_id"], result["split"], result["objective"])][result["class_comparison"]] = result
    for (case, split, objective), pairs in sorted(selected_groups.items()):
        both = set(pairs) == {"H-D", "H-T"}
        supported = both and all(row["decision"]["supports_H_class_verdict"] for row in pairs.values())
        h_claims.append({"case_id": case, "split": split, "objective": objective,
                         "both_poles_compared": both,
                         "verdict": "supported_within_measured_target_error_envelope" if supported else "H_advantage_not_established",
                         "scope": "preselected best-found candidates only; not a global-class optimum proof"})
    revision = receipt.get("revision", receipt.get("source_revision")) if receipt else None
    hexadecimal = lambda value,n: isinstance(value,str) and len(value)==n and all(c in "0123456789abcdef" for c in value.lower())
    revision_kind = "git_commit" if hexadecimal(revision,40) else ("source_content_hash" if isinstance(revision,str) and revision.startswith("source-") and hexadecimal(revision[7:],64) else "unverified_label")
    provenance = {
        "reported_revision": revision,
        "revision_is_pinned": revision_kind != "unverified_label",
        "revision_kind": revision_kind,
        "artifact_hashes_reported": {key: bool(receipt and receipt.get(key)) for key in ("input_sha256", "physical_sha256", "output_sha256")},
        "scope": "metadata presence only; content hashes must be checked against the actual artifacts; source pinning is separate from numeric/statistical checks",
    }
    return {
        "schema": "stage-f-independent-result-audit/1", "country_order": list(country_order),
        "record_count": len(records), "candidate_samples": len(grouped), "split_disjointness": disjoint,
        "runtime": {"python": sys.version.split()[0], "numpy": np.__version__, "scipy": scipy.__version__},
        "summaries": summaries, "rankings": dict(rankings), "comparisons": results, "H_claims": h_claims,
        "selection_provenance": selection_provenance,
        "receipt": receipt, "receipt_tolerance_checks": receipt_checks,
        "provenance_status": provenance,
        "verified_catalog_class_counts": class_counts,
        "all_actor_race_first_hit_audited": all(all(field in row for field in ALL_ACTOR_FIELDS) and row.get("years", years) is not None for row in records),
        "inference": {"family_alpha": alpha, "comparison_alpha": adjusted_alpha, "family_count": family_count,
                      "multiplicity": "Bonferroni over supplied planned comparison count" if planned_comparisons is not None else "local supplied comparisons only; no whole-study simultaneity claimed",
                      "independent_unit": "(seed,path); all country and paired-candidate outcomes stay together",
                      "p5": "paired percentile bootstrap; approximate and sensitive to tail sample size/resampling resolution",
                      "p5_tail_review_floor": "fewer than 50 expected observations below the estimated quantile is flagged exploratory; a prospective analysis convention, not a theorem guaranteeing accuracy above 50",
                      "rankings": "descriptive score order; final rankings do not change frozen finalists or certify a winner",
                      "risk_score": "negative catastrophe probability, so all ranking scores are maximized"},
    }


def compare_approximations(reference_records, approximate_records, *, country_order=COUNTRIES, years=None,
                           alpha=.05, planned_comparisons=None, bootstrap_repetitions=4000,
                           bootstrap_seed=413063, contrast_pairs=None, include_uncertainty=True):
    """Measure same-profile/same-path errors including class contrasts.

    Reference/approximate splits may have different labels, but stable case,
    profile, seed/path and focal identity must agree. Each input must contain
    just one split per case/profile so pairing is unambiguous. Contrast error
    intervals preserve the four-arm path pairing. Default multiplicity covers
    the four objectives of every returned contrast; a larger prospective count
    may be supplied. A finite refinement remains an empirical target envelope,
    never a proof of convergence to an exact large game.
    """
    rg, _ = _validate(list(reference_records), country_order, years=years)
    ag, _ = _validate(list(approximate_records), country_order, years=years)

    def collapse(groups):
        out = {}
        for (case, split, profile), rows in groups.items():
            key = case, profile
            if key in out:
                raise ValueError("approximation audit takes one split per case/profile")
            out[key] = rows
        return out

    reference, approximate = collapse(rg), collapse(ag)
    if reference.keys() != approximate.keys():
        raise ValueError("reference and approximate candidate sets differ")
    reports = []
    signed_errors = {}
    path_values = {}
    for (case, profile), rr in sorted(reference.items()):
        aa = approximate[(case, profile)]
        if [_path_key(x) for x in rr] != [_path_key(x) for x in aa]:
            raise ValueError("reference/approximate paths differ")
        if tuple(rr[0]["rule_ids"]) != tuple(aa[0]["rule_ids"]):
            raise ValueError("an approximation cannot change the evaluated policy")
        focal = _focal_index(rr[0], country_order)
        if focal != _focal_index(aa[0], country_order):
            raise ValueError("reference/approximate focal differs")
        report = {"case_id": case, "profile_id": profile, "n": len(rr), "focal": country_order[focal], "metrics": {}}
        error = {}
        path_values[(case, profile)] = {"paths": [_path_key(x) for x in rr], "fields": {}}
        for field in ("gdp", "gdp_ratio", "race", "catastrophe", "will"):
            x, y = _array(rr, field, focal), _array(aa, field, focal)
            delta = y - x
            path_values[(case, profile)]["fields"][field] = (x, y)
            report["metrics"][field] = {"signed_mean_error": float(np.mean(delta)),
                                        "max_path_absolute_error": float(np.max(np.abs(delta))),
                                        "mean_path_absolute_error": float(np.mean(np.abs(delta))),
                                        "different_paths": int(np.count_nonzero(delta))}
            if field in ("gdp", "race", "catastrophe"):
                error[field] = float(np.mean(delta))
            if field == "gdp":
                error["p5"] = float(np.quantile(y, .05, method="linear") - np.quantile(x, .05, method="linear"))
                report["metrics"]["p5"] = {"signed_error": error["p5"]}
            if field == "gdp_ratio":
                report["metrics"]["p5_ratio"] = {"signed_error": float(np.quantile(y, .05, method="linear") - np.quantile(x, .05, method="linear"))}
        if all("state_digest" in row for row in rr + aa):
            report["joint_state_digest_mismatches"] = sum(r["state_digest"] != a["state_digest"] for r, a in zip(rr, aa))
        report["diagnostic_errors"] = {}
        for field in ("world_gdp", "naive_product", "path_accounting_w", *DIAGNOSTICS, *OPTIONAL_SCALARS):
            if all(field in row for row in rr + aa):
                delta = np.asarray([a[field]-r[field] for r,a in zip(rr,aa)])
                report["diagnostic_errors"][field] = {"signed_mean_error":float(np.mean(delta)), "max_path_absolute_error":float(np.max(np.abs(delta)))}
        if all(all(field in row for field in ALL_ACTOR_FIELDS) for row in rr + aa):
            if any(len(r["gdp_all"]) != len(a["gdp_all"]) for r, a in zip(rr, aa)):
                raise ValueError("approximation changed the physical economic-actor count")
            report["all_economic_actors"] = {
                "max_GDP_absolute_error": max(abs(x - y) for r, a in zip(rr, aa) for x, y in zip(r["gdp_all"], a["gdp_all"])),
                "max_race_credit_error": max(abs(x - y) for r, a in zip(rr, aa) for x, y in zip(r["race_all"], a["race_all"])),
                "hit_year_mismatches": sum(x != y for r, a in zip(rr, aa) for x, y in zip(r["hit_year_all"], a["hit_year_all"])),
                "world_GDP_mean_error": float(np.mean([math.fsum(a["gdp_all"]) - math.fsum(r["gdp_all"]) for r, a in zip(rr, aa)])),
            }
        signed_errors[(case, profile)] = error
        reports.append(report)
    contrast_specs = []
    requested_pairs = None if contrast_pairs is None else {tuple(sorted(map(str,pair))) for pair in contrast_pairs}
    for case in sorted({key[0] for key in signed_errors}):
        profiles = sorted(profile for c, profile in signed_errors if c == case)
        for i, first in enumerate(profiles):
            for second in profiles[i + 1:]:
                if requested_pairs is None or tuple(sorted((first,second))) in requested_pairs:
                    contrast_specs.append((case,first,second))
    needed = 4*len(contrast_specs)
    if not 0 < alpha < 1:
        raise ValueError("approximation alpha must be between zero and one")
    multiplicity = max(1,needed) if planned_comparisons is None else planned_comparisons
    if type(multiplicity) is not int or multiplicity < max(1,needed):
        raise ValueError("planned approximation comparison count is smaller than the reported objective contrasts")
    adjusted_alpha = alpha/multiplicity
    contrasts = []
    for ci,(case,first,second) in enumerate(contrast_specs):
        entry = {"case_id":case,"a":first,"b":second,
                 "contrast_absolute_errors":{objective:abs(signed_errors[(case,first)][objective]-signed_errors[(case,second)][objective]) for objective in OBJECTIVES},
                 "contrast_error_intervals":{}}
        pa,pb = path_values[(case,first)],path_values[(case,second)]
        if include_uncertainty and pa["paths"] != pb["paths"]:
            raise ValueError("four-arm approximation contrasts require the same paths across policies")
        if include_uncertainty and len(pa["paths"]) >= 2:
            for objective in OBJECTIVES:
                field = "gdp" if objective == "p5" else objective
                ra,aa = pa["fields"][field]
                rb,ab = pb["fields"][field]
                if objective == "p5":
                    interval = paired_quantile_contrast_ci(aa,ra,ab,rb,alpha=adjusted_alpha,
                                      repetitions=bootstrap_repetitions,seed=bootstrap_seed+ci)
                else:
                    error_a,error_b = aa-ra,ab-rb
                    interval = mean_ci(error_a,error_b,alpha=adjusted_alpha,
                                       bound=(-2,2) if objective in ("race","catastrophe") else None)
                interval["absolute_upper_bound"] = max(abs(interval["lower"]),abs(interval["upper"]))
                interval["units"] = "gdp_input_units" if objective in ("gdp","p5") else "probability"
                interval["orientation"] = "approximate-minus-reference error for policy a minus that error for policy b; catastrophe uses risk probability"
                interval["eligible_for_error_allowance"] = not interval.get("tail_exploratory",False) and not interval.get("bootstrap_resolution_insufficient",False)
                interval["bound_scope"] = "paired statistical upper envelope for this finite precision refinement; not remaining error to an exact game"
                entry["contrast_error_intervals"][objective] = interval
        else:
            entry["uncertainty_unavailable"] = "disabled explicitly" if not include_uncertainty else "fewer than two paired paths"
        contrasts.append(entry)
    return {"schema": "stage-f-independent-approximation-audit/1", "profiles": reports,
            "contrasts": contrasts,
            "error_inference": {"familywise_alpha":alpha,"planned_objective_comparisons":multiplicity,
                                "reported_objective_comparisons":needed,"adjusted_alpha":adjusted_alpha,
                                "multiplicity":"Bonferroni","bootstrap_repetitions":bootstrap_repetitions,
                                "note":"GDP intervals are approximate Student; P5 intervals are approximate bootstrap and sparse tails cannot certify precision"},
            "scope": "measured paired samples at these exact structures/resources/policies; not a uniform bound for other trees",
            "state_note": "terminal outcome agreement alone does not establish joint intermediate-state distribution equality"}


def _read_json(path):
    return json.loads(Path(path).read_text()) if path else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    summarize = sub.add_parser("summarize")
    summarize.add_argument("--raw", nargs="+", required=True)
    summarize.add_argument("--comparisons")
    summarize.add_argument("--selections")
    summarize.add_argument("--errors")
    summarize.add_argument("--receipt")
    summarize.add_argument("--rule-catalog")
    summarize.add_argument("--planned-comparisons", type=int)
    summarize.add_argument("--alpha", type=float, default=.05)
    summarize.add_argument("--bootstrap-repetitions", type=int, default=4000)
    summarize.add_argument("--bootstrap-seed", type=int, default=413063)
    approximation = sub.add_parser("approximation")
    approximation.add_argument("--reference", nargs="+", required=True)
    approximation.add_argument("--approximate", nargs="+", required=True)
    for command in (summarize, approximation):
        command.add_argument("--country-order", default=",".join(COUNTRIES))
        command.add_argument("--years", type=int)
        command.add_argument("--output", type=Path)
    args = parser.parse_args()
    order = args.country_order.split(",")
    if args.command == "summarize":
        records = [row for path in args.raw for row in load_records(path)]
        comparisons = _read_json(args.comparisons)
        if isinstance(comparisons, dict):
            comparisons = comparisons["comparisons"]
        result = analyze_records(records, country_order=order, comparisons=comparisons,
                                 selections=_read_json(args.selections), approximation_errors=_read_json(args.errors),
                                 planned_comparisons=args.planned_comparisons, alpha=args.alpha,
                                 bootstrap_repetitions=args.bootstrap_repetitions, bootstrap_seed=args.bootstrap_seed,
                                 receipt=_read_json(args.receipt), rule_catalog=_read_json(args.rule_catalog), years=args.years)
        if len(args.raw) == 1 and result["receipt"] and result["receipt"].get("output_sha256"):
            path = Path(args.raw[0])
            opener = gzip.open if path.suffix == ".gz" else open
            with opener(path, "rb") as source:
                digest = hashlib.sha256()
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(chunk)
                actual_hash = digest.hexdigest()
            expected_hash = result["receipt"]["output_sha256"]
            if actual_hash != expected_hash:
                raise ValueError("uncompressed raw result bytes do not match receipt output_sha256")
            result["provenance_status"]["raw_output_hash_verified"] = actual_hash
    else:
        reference = [row for path in args.reference for row in load_records(path)]
        approximate = [row for path in args.approximate for row in load_records(path)]
        result = compare_approximations(reference, approximate, country_order=order, years=args.years)
    text = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
