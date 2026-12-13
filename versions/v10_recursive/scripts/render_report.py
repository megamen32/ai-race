#!/usr/bin/env python3
"""Package completed Stage F evidence. This script never imports an engine.

Inputs are a frozen study root (or epoch), optional independent F1 roots, and
the matching numerical input files. Outputs are canonical JSON, CSV, Russian
Markdown, exact-data SVG plots, evidence receipts, and a static publication page.
Only completed, hash-verified cases contribute outcome numbers. Missing cases
remain visible in the prospective coverage table. Run --self-test for synthetic
temporary-file checks; those fixtures are never published as study outcomes.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime
import gzip
import hashlib
import html
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import textwrap

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "recursive-f-publication/1"
COUNTRIES = ("USA", "CHN", "DEU", "JPN", "IND", "RUS")
OBJECTIVES = ("gdp", "race", "p5", "catastrophe")
STAGES = ("f2", "f3", "f4")
STAGE_RU = {"f2": "Перенос прежних правил", "f3": "Повторный поиск", "f4": "Структура и смешанные правила"}
GOAL_RU = {"gdp": "Средний ВВП", "race": "Зачёт первого достижения порога",
           "p5": "Нижний 5%-квантиль ВВП", "catastrophe": "Вероятность катастрофы"}
COUNTRY_RU = dict(zip(COUNTRIES, ("США", "Китай", "Германия", "Япония", "Индия", "Россия")))
GROUP_RU = {"interest": "по интересам", "random": "случайная", "mixed": "смешанная"}
STATUS_RU = {"completed": "Завершено", "not_started": "Нет завершённого расчёта",
             "running": "В работе", "prepared": "Подготовлено", "failed": "Ошибка, не завершено",
             "interrupted": "Прервано", "incomplete": "Не завершено"}
VERDICT_RU = {
    "positive_beyond_measured_target_error": "Преимущество выходит за измеренную ошибку этого уточнения",
    "statistical_positive_error_unquantified": "Положительный интервал; ошибка приближения не ограничена",
    "statistical_positive_error_scope_does_not_cover_target": "Положительный интервал; оценка ошибки не покрывает весь сценарий",
    "bootstrap_resolution_insufficient_for_requested_interval": "Недостаточно повторов bootstrap для требуемого интервала",
    "tail_sample_exploratory": "Слишком мало наблюдений в нижнем хвосте",
    "advantage_not_established": "Преимущество не установлено",
}
COLORS = {"D": "#2563eb", "T": "#b76c15", "H": "#7c3aed", "mixed": "#0f766e"}
PINS = ("binary_sha256", "engine_source_sha256", "input_sha256", "physical_sha256", "rules_sha256")
REPOSITORY = "https://github.com/megamen32/ai-race"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical(value))


def child(root, name):
    value = Path(name)
    if value.is_absolute() or ".." in value.parts:
        raise ValueError(f"unsafe artifact path: {name}")
    path = (root/value).resolve()
    if root.resolve() not in path.parents and path != root.resolve():
        raise ValueError("artifact escaped its evidence directory")
    return path


def verify(path, expected, label=None):
    if not isinstance(expected, str) or len(expected) != 64 or sha(path) != expected:
        raise ValueError(f"SHA256 mismatch or missing hash: {label or path}")
    return expected


def slug(value):
    # Stable, short paths independent of arbitrary case labels.
    prefix = "".join(c if c.isascii() and (c.isalnum() or c in "-_") else "-" for c in value)[:70]
    return prefix + "-" + hashlib.sha256(value.encode()).hexdigest()[:10]


def number(value, digits=3):
    if value is None:
        return "—"
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("nonfinite publication number")
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")


def metric_value(summary, objective):
    return summary[{"gdp": "gdp_mean", "race": "race_mean", "p5": "gdp_p5", "catastrophe": "catastrophe_mean"}[objective]]


def shown(value, objective):
    return number(value*100, 2)+"%" if objective in ("race", "catastrophe") else number(value, 2)


def difference(value, objective):
    return number(value*100, 3)+" п.п." if objective in ("race", "catastrophe") else number(value, 3)


def case_label(case):
    world = "независимые страны" if case["world"] == "independent" else "мировой лидер " + COUNTRY_RU.get(case["world_leader"], case["world_leader"])
    parts = [f"d={case['depth']}", GROUP_RU.get(case["grouping"], case["grouping"]), f"ветвей {case['width']}", world]
    for field, base, label in (("coverage", .8, "явное покрытие"), ("interest_correlation", .2, "корреляция"),
                               ("missing_players", 32, "микроэкономик пропуска"), ("trades", 0, "частных сделок")):
        if case.get(field, base) != base:
            parts.append(f"{label} {case[field]:g}")
    if case.get("equal_votes"):
        parts.append("равные голоса")
    if case.get("cost_per_stage"):
        parts.append("издержки на каждом уровне")
    for field, base, label in (("gdp_resource_model", "empirical", "закон ВВП"),
                               ("wealth_resource_model", "empirical", "закон Forbes"),
                               ("residual_response", "adaptive", "реакция остатка")):
        if case.get(field, base) != base:
            parts.append(label+" "+case[field])
    return " · ".join(parts)


def rule_text(rule):
    return (f"{rule['family']}{rule['id']}: s={rule['s']:g}; purge={int(rule['purge'])}; "
            f"r={rule['r']:g}; te={rule['te']}; se={rule['se']:g}; tau={rule['tau']}; {rule['trigger']}")


def ordered_choices(selected):
    return [(family, selected[family]) for family in ("D", "T", "H", "mixed") if family in selected]


def sensitivity_kind(item):
    tags = set(item.get("tags", []))
    if tags & {"coverage_same_game"}:
        return "numerical_representation"
    if tags & {"depth_grouping_factorial", "width_factorial", "cost_per_stage", "cross_branch_transactions",
               "interest_correlation", "missing_mass_microplayers", "separate_resource_vote_weights",
               "synthetic_gdp_fitted_law", "synthetic_wealth_fitted_law", "residual_response_control", "world_leader_control"}:
        return "model_sensitivity"
    return "primary"


def locate(path, protocol_name, epoch=None):
    path = Path(path).resolve()
    if (path/"source_pins.json").is_file() and (path/"results").is_dir():
        selected, top = path, path.parent.parent
    else:
        top = path
        if epoch:
            selected = child(top/"epochs", epoch)
        elif (top/"active_epoch.json").is_file():
            selected = child(top/"epochs", read_json(top/"active_epoch.json")["epoch"])
        else:
            candidates = sorted(p for p in (top/"epochs").glob("*") if (p/"source_pins.json").is_file())
            if len(candidates) != 1:
                raise ValueError(f"select one source epoch explicitly: {top}")
            selected = candidates[0]
    protocol = top/protocol_name
    if not protocol.is_file():
        raise ValueError(f"frozen protocol missing: {protocol}")
    return top, selected, protocol


class Evidence:
    def __init__(self, path, *, protocol_name="protocol.json", epoch=None, allow_synthetic=False):
        self.top, self.epoch, protocol_path = locate(path, protocol_name, epoch)
        self.protocol_path = protocol_path
        self.protocol = read_json(protocol_path)
        self.pins_path = self.epoch/"source_pins.json"
        self.pins = read_json(self.pins_path)
        self.synthetic = bool(self.pins.get("synthetic_fixture") or self.protocol.get("synthetic_fixture"))
        if self.synthetic and not allow_synthetic:
            raise ValueError("synthetic fixtures cannot be packaged as publication results")
        self.jobs = {}
        self.artifacts = {}
        self.remember(protocol_path, "protocol.json")
        self.remember(self.pins_path, "source_pins.json")

    def remember(self, path, public_name):
        path = Path(path)
        self.artifacts[public_name] = dict(path=path, sha256=sha(path), bytes=path.stat().st_size)
        return public_name

    def job(self, identity):
        if identity in self.jobs:
            return self.jobs[identity]
        directory = child(self.epoch/"jobs", identity)
        receipt_path = directory/"receipt.json"
        receipt = read_json(receipt_path)
        if receipt.get("status") != "completed" or receipt.get("id") != identity:
            raise ValueError(f"outcomes require a completed job receipt: {identity}")
        semantic = receipt["semantic"]
        if semantic.get("execution_epoch") != self.epoch.name:
            raise ValueError("job belongs to another source epoch")
        for key in PINS:
            if receipt["source_pins"].get(key) != self.pins.get(key):
                raise ValueError(f"job and epoch differ in {key}")
        spec_path = directory/f"job.attempt{receipt['attempt']}.json"
        verify(spec_path, receipt["job_sha256"])
        spec = read_json(spec_path)
        engine = receipt["engine_receipt"]
        for field in ("case", "profiles", "paths", "years", "seed", "split", "workers"):
            if spec[field] != engine.get(field) or semantic.get(field) != spec[field]:
                raise ValueError(f"sealed job metadata mismatch: {identity}/{field}")
        for field in ("input_sha256", "physical_sha256"):
            if engine.get(field) != self.pins.get(field):
                raise ValueError("engine input hash differs from epoch")
        raw = child(directory, receipt["raw_gzip"])
        verify(raw, receipt["raw_gzip_sha256"])
        engine_path = child(directory, raw.name.removesuffix(".gz")+".receipt.json")
        verify(engine_path, receipt["engine_receipt_sha256"])
        if read_json(engine_path) != engine:
            raise ValueError("embedded and saved engine receipts differ")
        digest, records = hashlib.sha256(), 0
        with gzip.open(raw, "rb") as source:
            for line in source:
                digest.update(line)
                if line.strip():
                    records += 1
        if digest.hexdigest() != receipt["raw_sha256"] or digest.hexdigest() != engine["output_sha256"]:
            raise ValueError("sealed raw data do not match uncompressed SHA")
        if records != receipt["records"] or records != engine["records"] or records != spec["paths"]*len(spec["profiles"]):
            raise ValueError("sealed job record count differs")
        prefix = "jobs/"+slug(identity)+"/"
        self.remember(receipt_path, prefix+"receipt.json")
        self.remember(spec_path, prefix+"job.json")
        self.remember(engine_path, prefix+"engine-receipt.json")
        result = dict(id=identity, receipt=receipt, spec=spec, raw=raw, public_prefix=prefix)
        self.jobs[identity] = result
        return result

    def incomplete_status(self, stage, case_id):
        statuses = []
        for path in (self.epoch/"jobs").glob("*/receipt.json"):
            receipt = read_json(path)
            semantic = receipt.get("semantic", {})
            if semantic.get("stage") == stage and semantic.get("case", {}).get("id") == case_id:
                statuses.append(receipt.get("status", "incomplete"))
        for status in ("failed", "running", "prepared", "interrupted"):
            if status in statuses:
                return status
        return "incomplete" if statuses else "not_started"

    def case(self, stage, item, rules):
        identity = item["id"]
        directory = child(self.epoch/"results"/stage, identity)
        complete_path = directory/"complete.json"
        base = dict(key=stage+"|"+identity, id=identity, stage=stage, stage_label=STAGE_RU[stage],
                    case=item["case"], label=case_label(item["case"]), tags=item.get("tags", []),
                    aliases=item.get("aliases", []), sensitivity_kind=sensitivity_kind(item),
                    planned_class_sequences=item.get("class_sequences", []))
        if not complete_path.is_file():
            return dict(base, status=self.incomplete_status(stage, identity))
        complete = read_json(complete_path)
        if complete.get("status") != "completed":
            return dict(base, status="incomplete")
        if complete.get("source_epoch") != self.epoch.name or complete.get("case_id") != identity or complete.get("stage") != stage:
            raise ValueError("case completion identity differs from its protocol")
        prefix = "cases/"+slug(stage+"-"+identity)+"/"
        self.remember(complete_path, prefix+"complete.json")
        for name, key in (("selection.json", "selection_sha256"), ("audit.json", "audit_sha256"),
                          ("approximation.json", "approximation_sha256"), ("approximation_allowances.json", "approximation_allowances_sha256")):
            verify(directory/name, complete[key])
            self.remember(directory/name, prefix+name)
        selection = read_json(directory/"selection.json")
        audit = read_json(directory/"audit.json")
        approximation = read_json(directory/"approximation.json")
        allowances = read_json(directory/"approximation_allowances.json")
        final = self.job(complete["final_job"])
        if final["spec"]["split"] != "final" or final["spec"]["case"] != item["case"] or final["receipt"]["semantic"]["stage"] != stage:
            raise ValueError("completed case references another final experiment")
        if final["receipt"]["semantic"].get("context", {}).get("selection_sha256") != complete["selection_sha256"]:
            raise ValueError("final job was not tied to this frozen selection")
        frozen_utc, started_utc = selection.get("frozen_utc"), final["receipt"].get("started_utc")
        if frozen_utc and started_utc and datetime.fromisoformat(frozen_utc) > datetime.fromisoformat(started_utc):
            raise ValueError("selection timestamp follows final execution")
        if audit.get("receipt", {}).get("output_sha256") != final["receipt"]["engine_receipt"]["output_sha256"]:
            raise ValueError("saved audit refers to another raw final sample")
        if audit.get("selection_provenance", {}).get("selection_file_sha256") != complete["selection_sha256"]:
            raise ValueError("audit does not attest the frozen selection")
        if not audit.get("all_actor_race_first_hit_audited"):
            raise ValueError("publication requires all-economic-actor first-hit auditing")
        linked = list(selection.get("search_jobs", []))
        if selection.get("validation_job"):
            linked.append(selection["validation_job"])
        for field in ("reference_job", "approximate_job"):
            if approximation.get(field):
                linked.append(approximation[field])
        for identity_job in linked:
            linked_job = self.job(identity_job)
            if linked_job["spec"]["case"]["id"] != identity:
                raise ValueError("selection or approximation links another case")
        summaries = [row for row in audit["summaries"] if row["split"] == "final"]
        expected = {p["id"]: p["rule_ids"] for p in final["spec"]["profiles"]}
        if {s["profile_id"] for s in summaries} != expected.keys():
            raise ValueError("final audit profile coverage differs from sealed final job")
        profiles = {}
        for summary in summaries:
            if summary["case_id"] != identity or summary["rule_ids"] != expected[summary["profile_id"]] or summary["n"] != final["spec"]["paths"]:
                raise ValueError("final summary differs from frozen path/policy identity")
            vector = [rules[int(rule_id)] for rule_id in summary["rule_ids"]]
            sequence = "".join(rule["family"] for rule in vector)
            if summary.get("class_sequence") not in (None, sequence):
                raise ValueError("audited class sequence differs from catalogue")
            if final["receipt"]["engine_receipt"].get("observables_schema"):
                observed = summary.get("observables", {})
                if observed.get("schema") != final["receipt"]["engine_receipt"]["observables_schema"] or observed.get("annual_trace_paths") != summary["n"]:
                    raise ValueError("new-schema final receipt lacks complete audited annual observations")
            profiles[summary["profile_id"]] = dict(summary, class_sequence=sequence, rules=vector)
        goals = {}
        for objective in OBJECTIVES:
            choices = selection["by_case"][identity][objective]
            if set(choices) != {"D", "T", "H"}:
                raise ValueError("frozen class selections must contain D/T/H")
            shown_choices = dict(choices)
            if selection.get("mixed_best_found", {}).get(objective):
                shown_choices["mixed"] = selection["mixed_best_found"][objective]
            for family, profile_id in shown_choices.items():
                if profile_id not in profiles:
                    raise ValueError("frozen objective finalist absent from final sample")
                if family != "mixed" and set(profiles[profile_id]["class_sequence"]) != {family}:
                    raise ValueError("mixed composition was assigned to a pure family")
            comparisons = []
            for comparison in audit["comparisons"]:
                if comparison["objective"] != objective:
                    continue
                allowance = allowances.get(comparison["id"])
                comparisons.append(dict(comparison, approximation_allowance=allowance,
                                        verdict_label=VERDICT_RU.get(comparison.get("decision", {}).get("verdict"), "Требуется чтение аудита")))
            goals[objective] = dict(selected=shown_choices, comparisons=comparisons,
                                   claims=[claim for claim in audit.get("H_claims", []) if claim["objective"] == objective])
        validation = {row["profile_id"]: row for row in audit["summaries"] if row["split"] == "validation"}
        matrix = []
        for sequence, choices in sorted(selection.get("mixed_by_sequence", {}).items()):
            cells = {}
            for objective, profile_id in choices.items():
                if profile_id not in validation:
                    raise ValueError("class matrix lacks its validation sample")
                summary = validation[profile_id]
                cells[objective] = dict(profile_id=profile_id, value=metric_value(summary, objective), n=summary["n"],
                                        final_evaluated=profile_id in profiles, rule_ids=summary["rule_ids"])
            matrix.append(dict(sequence=sequence, objectives=cells, search=selection.get("search_completeness", {}).get(sequence)))
        return dict(base, status="completed", completed_utc=complete.get("completed_utc"), years=final["spec"]["years"],
                    final_paths=final["spec"]["paths"], profiles=profiles, objectives=goals, validation_matrix=matrix,
                    search=dict(method=selection.get("method", selection.get("experiment")),
                                selection_split=selection["selection_split"], evaluation_split=selection["evaluation_split"],
                                mixed_finalists=selection.get("mixed_finalists"), completeness=selection.get("search_completeness", {}),
                                evaluated_profiles=len(selection.get("search_candidate_profiles", {})),
                                parameter_beams=selection.get("parameter_beams", {}),
                                candidate_counts=Counter(row["split"] for row in audit["summaries"])),
                    numerical_precision=dict(current={key:item["case"].get(key) for key in
                        ("pivotal_samples", "action_candidates", "coup_grid", "block_size", "exact_limit", "force_approx", "nonlinear_subproject_values")},
                        refinement_error_inference=approximation.get("error_inference"), finite_refinement_only=True),
                    inference=audit["inference"], provenance_status=audit.get("provenance_status"),
                    evidence=dict(prefix=prefix, final_job=final["id"], complete_sha256=sha(complete_path),
                                  selection_sha256=complete["selection_sha256"], audit_sha256=complete["audit_sha256"]),
                    _all_summaries=audit["summaries"])


def load_f1(path, allow_synthetic=False, rules=None):
    evidence = Evidence(path, protocol_name="f1_protocol.json", allow_synthetic=allow_synthetic)
    planned = {item["id"]: item for item in evidence.protocol["cases"]}
    marker = evidence.epoch/"results/f1/complete.json"
    output = dict(epoch=evidence.epoch.name, source_pins=evidence.pins, protocol_sha256=sha(evidence.protocol_path),
                  planned_cases=len(planned), completed_cases=0, measurement_completed=False,
                  scientific_gate_issued=False, cases=[], notes=dict(scope=evidence.protocol.get("large_scope"),
                  exact_scope=evidence.protocol.get("exact_scope"), noise_scope=evidence.protocol.get("noise_scope")))
    if not marker.is_file():
        return output, evidence
    complete = read_json(marker)
    if complete.get("status") != "measurement_completed":
        return output, evidence
    if complete.get("source_epoch") != evidence.epoch.name:
        raise ValueError("F1 completion marker belongs to another epoch")
    evidence.remember(marker, "complete.json")
    for item in complete["cases"]:
        identity = item["case_id"]
        if identity not in planned:
            raise ValueError("F1 completion lies outside its frozen protocol")
        source = child(evidence.epoch/"results/f1", identity)/"evidence.json"
        verify(source, item["evidence_sha256"])
        result = read_json(source)
        if not result.get("completed") or result.get("source_epoch") != evidence.epoch.name:
            raise ValueError("F1 case lacks completed measurement evidence")
        if any(not check.get("exact_output_agreement") for check in result.get("deterministic_checks", {}).values()):
            raise ValueError("failed F1 deterministic equality cannot be reported completed")
        if set(result["jobs"]) != set(planned[identity]["arms"]):
            raise ValueError("F1 completed evidence omits a planned arm")
        arm_points = {}
        prefix = "cases/"+slug(identity)+"/"
        for arm, job_id in result["jobs"].items():
            job = evidence.job(job_id)
            if job["spec"]["case"]["id"] != identity:
                raise ValueError("F1 job identity differs")
            summary_path = source.parent/(arm+"-summary.json")
            if not summary_path.is_file():
                raise ValueError("completed F1 case lacks its saved arm summary: "+arm)
            saved = read_json(summary_path)
            if saved.get("receipt",{}).get("output_sha256") != job["receipt"]["raw_sha256"] or not saved.get("all_actor_race_first_hit_audited"):
                raise ValueError("F1 arm summary does not attest its completed raw sample")
            expected = {p["id"]:p["rule_ids"] for p in job["spec"]["profiles"]}
            rows = {s["profile_id"]:s for s in saved["summaries"]}
            if set(rows) != set(expected) or any(s["case_id"] != identity or s["n"] != job["spec"]["paths"] or s["rule_ids"] != expected[key] for key,s in rows.items()):
                raise ValueError("F1 arm summary profiles or path counts differ from receipt")
            evidence.remember(summary_path,prefix+arm+"-summary.json")
            arm_points[arm] = {key:dict(objective_scores=s["objective_scores"],rule_ids=s["rule_ids"],n=s["n"],
                class_sequence="".join(rules[r]["family"] for r in s["rule_ids"]) if rules else s.get("class_sequence")) for key,s in rows.items()}
        point_contrasts = []
        if result["kind"] != "model_sensitivity":
            for pair, report in result["comparison_reports"].items():
                reference, approximate = pair.split("--",1)
                for contrast in report.get("contrasts",[]):
                    a,b = contrast["a"],contrast["b"]
                    for goal in OBJECTIVES:
                        ref = arm_points[reference][a]["objective_scores"][goal]-arm_points[reference][b]["objective_scores"][goal]
                        approx = arm_points[approximate][a]["objective_scores"][goal]-arm_points[approximate][b]["objective_scores"][goal]
                        epsilon = 1e-10*max(1., *(abs(arm_points[arm][p]["objective_scores"][goal]) for arm in (reference,approximate) for p in (a,b)))
                        error = contrast["contrast_absolute_errors"][goal]
                        if not math.isclose(abs(approx-ref),error,rel_tol=1e-8,abs_tol=1e-8):
                            raise ValueError("F1 saved point contrasts disagree with measured refinement errors")
                        point_contrasts.append(dict(pair=pair,reference_arm=reference,approximate_arm=approximate,a=a,b=b,
                            a_rule_ids=arm_points[reference][a]["rule_ids"],b_rule_ids=arm_points[reference][b]["rule_ids"],
                            a_sequence=arm_points[reference][a]["class_sequence"],b_sequence=arm_points[reference][b]["class_sequence"],
                            objective=goal,n=arm_points[reference][a]["n"],reference_difference=ref,approximate_difference=approx,
                            sign_changed=(ref>epsilon and approx < -epsilon) or (ref < -epsilon and approx>epsilon),
                            tie_epsilon=epsilon,sign_change_rule="opposite strict signs, both absolute contrasts exceed 1e-10*max(1,abs(reference_score_a),abs(reference_score_b),abs(compared_score_a),abs(compared_score_b))",
                            zero_vs_nonzero=(abs(ref)<=epsilon)!=(abs(approx)<=epsilon),
                            error_interval=contrast.get("contrast_error_intervals",{}).get(goal)))
        evidence.remember(source, prefix+"evidence.json")
        output["cases"].append(dict(result, case=planned[identity]["case"],
                                     evidence_sha256=item["evidence_sha256"], evidence_path=prefix+"evidence.json",
                                     arm_point_summaries=arm_points,point_contrasts=point_contrasts,
                                     point_sign_changes=sum(r["sign_changed"] for r in point_contrasts)))
    output.update(completed_cases=len(output["cases"]), measurement_completed=True,
                  full_requested_scope=len(output["cases"]) == len(planned))
    return output, evidence


def f1_limitations(sources):
    cases = [case for source in sources for case in source["cases"] if case["kind"]!="model_sensitivity"]
    scopes = {}
    changes = []
    for case in cases:
        scope = scopes.setdefault(case["error_scope"],dict(cases=0,point_contrasts=0,strict_sign_changes=0,zero_vs_nonzero=0))
        scope["cases"]+=1;scope["point_contrasts"]+=len(case["point_contrasts"])
        scope["strict_sign_changes"]+=case["point_sign_changes"]
        scope["zero_vs_nonzero"]+=sum(row["zero_vs_nonzero"] for row in case["point_contrasts"])
        changes.extend(dict(case_id=case["case_id"],kind=case["kind"],error_scope=case["error_scope"],**row)
                       for row in case["point_contrasts"] if row["sign_changed"])
    return dict(numerical_cases=len(cases),by_scope=scopes,strict_point_sign_changes=len(changes),changes=changes,
        interpretation="descriptive opposite point signs beyond the preserved 1e-10 score-scale tie tolerance; not significance tests or empirical-case claims",
        scaling_permission="permission for an exploratory map is not universal convergence certification; completed measurement is not all accuracy checks passed")


def execution_gate(path, main_evidence, f1_public, sources, build_path):
    """Verify the scoped permission chain against the exact published F1 jobs."""
    if path is None or not Path(path).is_file():
        return None
    gate_path = Path(path).resolve()
    gate = read_json(gate_path)
    if gate.get("schema") != "recursive-f-exploratory-gate/1" or gate.get("gate_kind") != "exploratory_scaling_only":
        raise ValueError("publication gate must explicitly permit exploratory scaling only")
    if gate.get("global_convergence_certified") is not False or gate.get("H_advantage_certified") is not False:
        raise ValueError("exploratory gate may not certify convergence or H")
    if any(gate.get(key) is not True or not isinstance(gate.get("boolean_semantics",{}).get(key),str) or not gate["boolean_semantics"][key] for key in ("smoke_passed","f1_passed")):
        raise ValueError("gate must preserve the limited meanings of its legacy pass booleans")
    if main_evidence is None:
        raise ValueError("a study source is required to validate its execution gate")
    for key in ("binary_sha256","engine_source_sha256","input_sha256","physical_sha256"):
        if gate.get(key) != main_evidence.pins.get(key):
            raise ValueError("execution gate and main study differ in "+key)
    if build_path is None:
        raise ValueError("gate validation requires --build-receipt")
    verify(build_path,gate.get("build_receipt_sha256"),"gate build attestation")
    if read_json(build_path).get("revision") != gate.get("source_revision"):
        raise ValueError("gate names another executed source revision")
    reference = gate.get("f1_evidence",{})
    assessment_path = Path(reference.get("assessment", ""))
    if not assessment_path.is_absolute():
        assessment_path = gate_path.parent/assessment_path
    assessment_sha = gate.get("assessment_sha256")
    if reference.get("assessment_sha256") != assessment_sha:
        raise ValueError("gate assessment hashes disagree")
    verify(assessment_path,assessment_sha,"F1 execution assessment")
    assessment = read_json(assessment_path)
    if assessment.get("schema") != "recursive-f-independent-completion-assessment/1" or assessment.get("assessment_status") != "verified_measurements_for_exploration":
        raise ValueError("gate assessment is not a completed exploratory measurement assessment")
    if assessment.get("global_convergence_certified") is not False or assessment.get("H_advantage_certified") is not False:
        raise ValueError("gate assessment overstates the exploratory permission")
    if assessment.get("boolean_semantics") != gate.get("boolean_semantics"):
        raise ValueError("gate and assessment disagree about the meanings of legacy pass booleans")
    for key in ("source_revision","source_epoch","build_receipt_sha256","binary_sha256","engine_source_sha256","input_sha256","physical_sha256","assessor_sha256"):
        if assessment.get(key) != gate.get(key):
            raise ValueError("gate/assessment mismatch: "+key)
    if (assessment.get("validated_cases"),assessment.get("validated_jobs"),assessment.get("validated_records")) != (12,46,8640) or (reference.get("cases"),reference.get("jobs"),reference.get("records")) != (12,46,8640):
        raise ValueError("gate does not attest the complete prescribed F1 scope")
    public = next((value for value in f1_public if value["epoch"]==gate["source_epoch"]),None)
    source = next((value for label,value in sources if label.startswith("f1-") and value.epoch.name==gate["source_epoch"]),None)
    if public is None or source is None or not public.get("measurement_completed") or not public.get("full_requested_scope") or public.get("completed_cases") != 12 or not public.get("matches_main_engine_inputs"):
        raise ValueError("execution gate lacks the full matching F1 evidence in this publication")
    marker = source.epoch/"results/f1/complete.json"
    verify(marker,reference.get("completion_marker_sha256"),"gate F1 completion marker")
    verify(marker,assessment.get("completion_marker_sha256"),"assessment F1 completion marker")
    verify(source.pins_path,assessment.get("source_pins_sha256"),"assessment source pins")
    verify(source.protocol_path,assessment.get("protocol_sha256"),"assessment protocol")
    cases = {item["case_id"]:item for item in public["cases"]}
    reported = assessment.get("cases",[])
    if len(reported)!=12 or {item["case_id"] for item in reported} != set(cases):
        raise ValueError("assessment case inventory differs from published F1")
    job_ids = set()
    for item in reported:
        if item.get("evidence_sha256") != cases[item["case_id"]]["evidence_sha256"]:
            raise ValueError("assessment case evidence changed before publication")
        for job_report in item["jobs"].values():
            identity = job_report["job_id"];job=source.job(identity);job_ids.add(identity)
            verify(source.epoch/"jobs"/identity/"receipt.json",job_report.get("receipt_sha256"),"assessed F1 job receipt")
            for key in ("raw_sha256","raw_gzip_sha256","engine_receipt_sha256","job_sha256","records"):
                if job_report.get(key) != job["receipt"].get(key):
                    raise ValueError("assessment job hash/count differs: "+key)
    if len(job_ids)!=46 or job_ids!=set(source.jobs) or sum(source.jobs[key]["receipt"]["records"] for key in job_ids)!=8640:
        raise ValueError("assessment job inventory differs from published F1")
    return dict(gate=gate,assessment=assessment,gate_path=gate_path,assessment_path=assessment_path.resolve(),
                gate_sha256=sha(gate_path),assessment_sha256=assessment_sha)


def csv_write(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        for row in rows:
            values = {}
            for key, value in row.items():
                if isinstance(value, (dict, list, tuple)):
                    value = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
                    value = "'"+value
                values[key] = value
            writer.writerow(values)


def table_rows(publication):
    coverage, finalists, all_profiles, countries, contrasts, search = [], [], [], [], [], []
    courses, annual, durations = [], [], []
    for case in publication["cases"]:
        common = dict(stage=case["stage"], case_id=case["id"], gdp_measure=case["case"]["gdp_measure"],
                      focal=case["case"]["focal"], depth=case["case"]["depth"], grouping=case["case"]["grouping"],
                      world=case["case"]["world"], world_leader=case["case"]["world_leader"])
        coverage.append(dict(common, status=case["status"], sensitivity_kind=case["sensitivity_kind"], aliases=case["aliases"]))
        if case["status"] != "completed":
            continue
        for summary in case["profiles"].values():
            base = dict(common, profile_id=summary["profile_id"], rule_ids=summary["rule_ids"],
                        class_sequence=summary["class_sequence"], n=summary["n"])
            all_profiles.append(dict(base, **{key:summary.get(key) for key in ("gdp_mean", "gdp_p5", "gdp_ratio_mean", "race_mean", "catastrophe_mean", "W_mean")}))
            for country in summary["country_outcomes"]:
                countries.append(dict(base, **country))
            observed = summary.get("observables")
            if observed:
                for country in observed["countries"]:
                    courses.append(dict(base, **country, interval_status=observed["interval_status"]))
                for year, gdp in enumerate(observed.get("annual_focal_gdp_mean", [])):
                    annual.append(dict(base, year=year+1, focal_gdp_mean=gdp,
                        actual_mean=observed["annual_actual_mean"][year], plan_mean=observed["annual_plan_mean"][year],
                        readiness_mean=observed["annual_readiness_mean"][year], r_by_level_mean=observed["annual_r_by_level_mean"][year],
                        world_r_mean=observed.get("annual_world_r_mean", [None]*case["years"])[year],
                        interval_status=observed["interval_status"]))
                if observed.get("annual_trace_paths"):
                    events = observed["focal_lag80_events_by_duration"]
                    censors = observed["focal_lag80_censors_by_duration"]
                    for duration in sorted(set(events)|set(censors), key=int):
                        durations.append(dict(base, duration_years=int(duration), events=events.get(duration, 0),
                            right_censored=censors.get(duration, 0), country=observed["focal"],
                            interpretation="descriptive counts; censor duration is not a completed lag; paths are sampling units"))
        for objective, values in case["objectives"].items():
            for family, profile_id in ordered_choices(values["selected"]):
                summary = case["profiles"][profile_id]
                finalists.append(dict(common, objective=objective, family=family, profile_id=profile_id,
                    class_sequence=summary["class_sequence"], rule_ids=summary["rule_ids"], n=summary["n"],
                    value=metric_value(summary, objective), rules=" | ".join(rule_text(rule) for rule in summary["rules"])))
            for result in values["comparisons"]:
                allowance = result.get("approximation_allowance") or {}
                interval = allowance.get("evidence", {}).get("error_interval", {})
                contrasts.append(dict(common, objective=objective, comparison_id=result["id"], a=result["a"], b=result["b"],
                    difference=result["difference"], lower=result["lower"], upper=result["upper"], alpha=result["alpha"],
                    n=result["n"], units=result["units"], method=result["method"],
                    error_upper_bound=allowance.get("absolute_error"), error_scope=allowance.get("scope"),
                    error_point=allowance.get("evidence", {}).get("point_absolute_error"),
                    error_interval_lower=interval.get("lower"), error_interval_upper=interval.get("upper"),
                    error_eligible=interval.get("eligible_for_error_allowance"),
                    tail_exploratory=result.get("tail_exploratory", False),
                    bootstrap_resolution_insufficient=result.get("bootstrap_resolution_insufficient", False),
                    lower_after_error=result.get("decision", {}).get("lower_after_measured_error"),
                    verdict=result.get("decision", {}).get("verdict")))
        for summary in case.get("_all_summaries", []):
            if summary["split"] in ("search", "validation"):
                search.append(dict(common, split=summary["split"], profile_id=summary["profile_id"], class_sequence=summary.get("class_sequence"),
                    rule_ids=summary["rule_ids"], n=summary["n"], **summary["objective_scores"]))
    return dict(coverage=coverage, selected_profiles=finalists, final_profiles=all_profiles,
                country_outcomes=countries, comparisons=contrasts, search_validation=search,
                course_metrics=courses, annual_trajectories=annual, lag80_durations=durations)


def plot_case(case, objective, destination, synthetic=False, mobile=False):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter, MaxNLocator
    from matplotlib.patches import Rectangle
    plt.rcParams.update({"font.family":"DejaVu Sans", "svg.fonttype":"none", "svg.hashsalt":case["key"]+objective+str(mobile),
                         "axes.spines.top":False, "axes.spines.right":False, "font.size":10})
    values = case["objectives"][objective]
    choices = ordered_choices(values["selected"])
    comparisons = values["comparisons"]
    height = 3.1 + .58*max(2, len(comparisons))
    fig, axes = plt.subplots(2, 1, figsize=(5.0, height+1.8) if mobile else (9.0, height),
                             gridspec_kw={"height_ratios":[1.25, max(1.1, len(comparisons)*.37)]})
    points = [metric_value(case["profiles"][profile_id], objective) for _,profile_id in choices]
    factor = 100 if objective in ("race", "catastrophe") else 1
    labels = [("Смешанное" if family == "mixed" else family)+" · "+case["profiles"][profile_id]["class_sequence"] for family,profile_id in choices]
    axes[0].barh(range(len(points)), [value*factor for value in points], color=[COLORS[family] for family,_ in choices], height=.58)
    axes[0].set_yticks(range(len(labels)), labels)
    axes[0].invert_yaxis()
    axes[0].set_xlabel("Средний зачёт гонки, %" if objective == "race" else ("Доля траекторий, %" if factor == 100 else "Млрд, общая шкала модели"))
    title = GOAL_RU[objective]+(" · меньше лучше" if objective == "catastrophe" else " · больше лучше")
    axes[0].set_title("\n".join(textwrap.wrap(title,35)) if mobile else title, loc="left", fontweight="bold")
    upper = max(points or [0])*factor
    axes[0].set_xlim(0, upper*1.22 if upper > 0 else 1)
    for index, value in enumerate(points):
        axes[0].text(value*factor+max(upper,1)*.012, index, shown(value, objective), va="center", fontsize=9)
    axes[0].grid(axis="x", alpha=.17)
    axes[0].set_axisbelow(True)
    ax = axes[1]
    ax.axvline(0, color="#607083", linewidth=1)
    names = []
    for index, row in enumerate(comparisons):
        name = row.get("class_comparison") or (case["profiles"][row["a"]]["class_sequence"]+" − "+case["profiles"][row["b"]]["class_sequence"])
        names.append(name)
        x, lo, hi = (row[key]*factor for key in ("difference", "lower", "upper"))
        allowance = row.get("approximation_allowance") or {}
        bound = allowance.get("absolute_error")
        if bound is not None:
            ax.add_patch(Rectangle((-bound*factor, index-.28), 2*bound*factor, .56,
                                  facecolor="#e8e4f1", edgecolor="none", zorder=0))
        color = "#0f766e" if row.get("decision", {}).get("supports_H_class_verdict") else "#44536a"
        ax.hlines(index, lo, hi, color=color, linewidth=1.8)
        ax.plot([lo,hi], [index,index], "|", color=color, markersize=8)
        ax.plot(x, index, "o", color=color, markersize=5)
        ax.update_datalim([(lo,index), (hi,index)])
    if not comparisons:
        ax.text(.5,.5,"Нет сохранённых парных сравнений",transform=ax.transAxes,ha="center")
    ax.set_yticks(range(len(names)), names)
    ax.invert_yaxis()
    ax.autoscale_view()
    ax.set_xlabel(("Выигрыш первого над вторым, п.п." if factor == 100 else "Выигрыш первого над вторым, млрд"))
    ax.set_title("Парные интервалы\nс поправкой на множественные сравнения" if mobile else "Парные интервалы с поправкой на множественные сравнения", loc="left", fontsize=10)
    ax.grid(axis="x", alpha=.17)
    ax.set_axisbelow(True)
    for axis in axes:
        axis.xaxis.set_major_formatter(FuncFormatter(lambda value, _: number(value, 1)))
        if mobile:
            axis.xaxis.set_major_locator(MaxNLocator(3))
    measure = "номинальные доли" if case["case"]["gdp_measure"] == "nominal" else "доли ППС"
    fig.suptitle(f"{case['stage'].upper()} · {COUNTRY_RU[case['case']['focal']]} · d={case['case']['depth']}"+("\n" if mobile else " · ")+measure, x=.02, ha="left", fontsize=12)
    foot = "Заливка: ± верхняя оценка ошибки конечного уточнения. Она не доказывает точность всей большой игры.\nВерхние столбцы — точечные оценки; интервалы относятся только к нижним парным разностям."
    if synthetic:
        foot = "СИНТЕТИЧЕСКАЯ ПРОВЕРКА. НЕ РЕЗУЛЬТАТЫ ИССЛЕДОВАНИЯ.\n"+foot
    if mobile:
        foot = "\n".join("\n".join(textwrap.wrap(line,61)) for line in foot.split("\n"))
    fig.text(.02,.012,foot,fontsize=8,color="#526077")
    fig.tight_layout(rect=(0,.16 if mobile else .08,1,.91 if mobile else .95))
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, format="svg", metadata={"Date":None, "Creator":"Stage F completed-receipt report",
                    "Description":json.dumps({"case":case["key"],"objective":objective,"selection_sha256":case["evidence"]["selection_sha256"]},ensure_ascii=False)})
    plt.close(fig)


def plot_observables(case, summary, destination, synthetic=False, mobile=False):
    """Saved path means only. This plot does not manufacture inferential bands."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter, MaxNLocator
    observed = summary["observables"]
    plt.rcParams.update({"font.family":"DejaVu Sans", "svg.fonttype":"none",
        "svg.hashsalt":case["key"]+summary["profile_id"]+"observables"+str(mobile),
        "axes.spines.top":False, "axes.spines.right":False, "font.size":9})
    fig, grid = plt.subplots(4, 1, figsize=(5, 11.6)) if mobile else plt.subplots(2, 2, figsize=(9.2, 7.1))
    axes = list(grid.flat)
    years = list(range(1, len(observed["annual_focal_gdp_mean"])+1))
    r = observed["annual_r_by_level_mean"]
    level_colors = ("#2563eb", "#0f766e", "#b76c15", "#7c3aed")
    for level in range(len(r[0])):
        axes[0].plot(years, [row[level] for row in r], color=level_colors[level%4], linewidth=1.5, label=f"Уровень {level+1}")
    if "annual_world_r_mean" in observed:
        axes[0].plot(years, observed["annual_world_r_mean"], color="#17243a", linestyle="--", linewidth=1.5, label="Мировой узел")
    axes[0].set_title("R по уровням в конце года", loc="left", fontweight="bold")
    axes[0].set_ylim(0, 1.03);axes[0].legend(frameon=False, fontsize=8, ncol=2)
    axes[1].plot(years, observed["annual_readiness_mean"], color="#7c3aed", linewidth=1.7)
    axes[1].axhline(.8, color="#7c3aed", alpha=.4, linestyle=":", linewidth=1)
    axes[1].set_title("Готовность до изменения власти", loc="left", fontweight="bold")
    axes[1].set_ylim(0, 1.03)
    axes[2].plot(years, observed["annual_focal_gdp_mean"], color="#2563eb", linewidth=1.7)
    axes[2].set_title("Средний ВВП фокальной страны", loc="left", fontweight="bold")
    axes[2].set_ylabel("Млрд, общая шкала")
    axes[3].plot(years, observed["annual_plan_mean"], color="#748196", linewidth=1.5, linestyle="--", label="План")
    axes[3].plot(years, observed["annual_actual_mean"], color="#0f766e", linewidth=1.7, label="Доставлено")
    axes[3].set_title("План и фактическое исполнение", loc="left", fontweight="bold")
    axes[3].legend(frameon=False, fontsize=8);axes[3].set_ylabel("Общая шкала ресурсов")
    for ax in axes:
        ax.set_xlim(1, max(years));ax.set_xlabel("Год")
        ax.xaxis.set_major_locator(MaxNLocator(5, integer=True));ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _:number(value, 1)))
        ax.grid(alpha=.16);ax.set_axisbelow(True)
    title = f"{case['stage'].upper()} · {case['case']['focal']} · {summary['class_sequence']} · {summary['n']} траекторий"
    fig.suptitle(title, x=.03, ha="left", fontsize=12)
    foot = "Описательные средние по полным траекториям. Доверительные интервалы не вычислены.\nЛиния 0,8 — порог отдельного события Lag80, а не событие на средней траектории."
    if synthetic:
        foot = "СИНТЕТИЧЕСКАЯ ПРОВЕРКА. НЕ РЕЗУЛЬТАТЫ ИССЛЕДОВАНИЯ.\n"+foot
    if mobile:
        foot = "\n".join("\n".join(textwrap.wrap(line, 60)) for line in foot.split("\n"))
    fig.text(.03, .014, foot, fontsize=8, color="#526077")
    fig.tight_layout(rect=(0, .09 if mobile else .085, 1, .95))
    destination.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destination, format="svg", metadata={"Date":None, "Creator":"Stage F completed-receipt report",
        "Description":json.dumps({"case":case["key"], "profile":summary["profile_id"], "observables_schema":observed["schema"],
            "source_audit_sha256":case["evidence"]["audit_sha256"], "intervals":"not computed"}, ensure_ascii=False)})
    plt.close(fig)


def markdown_report(publication):
    lines = ["# AI Race: результаты рекурсивного этапа F", ""]
    if publication["synthetic_fixture"]:
        lines += ["**СИНТЕТИЧЕСКАЯ ПРОВЕРКА ФОРМАТА. Это не результаты исследования.**", ""]
    coverage = publication["coverage"]
    lines += [f"Включены **{coverage['completed']} из {coverage['planned']}** запланированных пар «этап × сценарий» с завершёнными и проверенными квитанциями.",
              f"План содержит {coverage['unique_cases_planned']} уникальных сценариев; все предусмотренные этапы завершены для {coverage['unique_cases_all_stages_completed']} из них.",
              "Незавершённые расчёты перечислены в охвате; их промежуточные исходы в выводы не включены.",
              "", "[Полная модель](model.md) · [Канонические данные](data/publication.json) · [Парные сравнения CSV](data/comparisons.csv) · [Охват CSV](data/coverage.csv)", ""]
    f1 = publication["f1_limitations"]
    lines += ["## Сначала: предел численной определённости", ""]
    if f1["strict_point_sign_changes"]:
        lines += [f"**В завершённых F1-измерениях обнаружено {f1['strict_point_sign_changes']} смен знака точечного политического контраста при изменении вычислительного приближения.** Это число пар «профили × цель × сопоставление точностей», а не число независимых научных подтверждений.",
                  "Такие точечные смены не заменяют широкие скорректированные интервалы ошибки. Малый точный эталон описывает только малый сценарий; он не доказывает ни победителя, ни ошибку конкретного эмпирического сценария.", "",
                  "| Область F1 | Сценариев | Контрастов целей | Смен знака | Числ. равенство ↔ различие |", "| --- | ---: | ---: | ---: | ---: |"]
        for scope,row in f1["by_scope"].items():
            lines.append(f"| {scope} | {row['cases']} | {row['point_contrasts']} | {row['strict_sign_changes']} | {row['zero_vs_nonzero']} |")
    elif f1["numerical_cases"]:
        lines += ["В переданных завершённых F1-выборках строгая смена знака точечного контраста не обнаружена. Это не сертификат сходимости или равномерной точности большой игры."]
    else:
        lines += ["Завершённое и хешированное свидетельство F1 ещё не включено. Численная точность большой игры этой сборкой не подтверждается."]
    lines += ["Допуск к описательной серии сценариев не означает, что все проверки точности пройдены. Согласование полного и приближённого динамического дерева и сходимость большой игры остаются не подтверждены. Неустановленное преимущество не означает поражения класса. Измерение, воспроизводимость вычислительных блоков, конечное уточнение и доказательство сходимости — разные утверждения.",
              "Смена знака учитывается только когда обе противоположные разности превосходят порог численного равенства 10⁻¹⁰ × max(1, абсолютные оценки двух политик в двух ветках). Это тот же критерий, что в независимой оценке F1.",
              "[Все точечные F1-контрасты и флаги смены знака CSV](data/f1_point_contrasts.csv).", "",
              "## Как читать результаты", "",
              "F2 проверяет перенос прежних GDP-правил D563, T0 и H75. F3 повторно ищет правила отдельно по четырём целям. F4 проверяет структуру и смешанные последовательности. Поиск эвристический; речь идёт о лучших найденных и заранее зафиксированных кандидатах.",
              "Катастрофа показана как положительная вероятность риска, которую нужно уменьшать. В парных разностях положительный знак всегда означает выигрыш первого кандидата; для риска это риск второго минус риск первого.",
              "В гонке ничьи делят единичный зачёт поровну. Показатель race — средний зачёт первого достижения порога, а не вероятность оказаться одним из нескольких победителей без такого деления.",
              "Численная точность, доля явного представления и политические правила — разные настройки. Глубина, группировка, корреляция, ресурсный закон, модель остатка и мировой лидер меняют модельный сценарий.",
              "Интервалы и оценки ошибки взяты из сохранённого независимого аудита. Нулевое наблюдаемое расхождение не объявляется нулевой истинной ошибкой. Уточнение 64/8 → 256/32 не даёт равномерной границы для всей большой игры.",
              "GDP-интервалы Student и интервалы P5 bootstrap приближённые. Нехватка наблюдений в хвосте или разрешения bootstrap сохраняет статус неопределённости; она не превращается в победу.",
              "Годовые ряды R, готовности, ВВП и исполнения — описательные средние по полным траекториям. Lag80 разделяет достигнутые события и правое цензурирование; D4 сохраняет явный знаменатель подходящих эпизодов. Новые интервалы для эпизодов не создаются.",
              "", "## Охват", "", "| Этап | Завершено | В плане | Полный охват |", "| --- | ---: | ---: | --- |"]
    for stage in STAGES:
        row = coverage["stages"][stage]
        lines.append(f"| {stage.upper()} — {STAGE_RU[stage]} | {row['completed']} | {row['planned']} | {'да' if row['full'] else 'нет'} |")
    lines += ["", f"Уровень значимости двух основных семейств: {publication['protocol'].get('inferential_alpha', {})}.",
              "Это бюджет для совместного вывода об эффекте и ошибке уточнения, с оговорками о применимости интервалов.", ""]
    for stage in STAGES:
        lines += [f"## {stage.upper()}. {STAGE_RU[stage]}", ""]
        cases = [case for case in publication["cases"] if case["stage"] == stage and case["status"] == "completed"]
        if not cases:
            lines += ["Нет завершённых сценариев с полным набором проверенных артефактов.", ""]
        else:
            claims = [claim for case in cases for goal in case["objectives"].values() for claim in goal["claims"]]
            supported = sum(claim.get("verdict") == "supported_within_measured_target_error_envelope" for claim in claims)
            p5_rows = [row for case in cases for row in case["objectives"]["p5"]["comparisons"]]
            unresolved_p5 = sum(row.get("tail_exploratory",False) or row.get("bootstrap_resolution_insufficient",False) or not row.get("decision",{}).get("error_scope_matches_target",False) for row in p5_rows)
            lines += [f"1. Завершены {len(cases)} сценариев этого этапа; численные исходы остальных в выводы не включены.",
                      f"2. H проходит оба сохранённых сравнения с полюсами в {supported} из {len(claims)} проверок «сценарий × цель». Это относится только к зафиксированным лучшим найденным кандидатам и измеренной области ошибки.",
                      f"3. В {unresolved_p5} из {len(p5_rows)} парных проверок P5 остаётся ограничение хвостовой выборки, разрешения bootstrap или области ошибки. Межсценарийные различия здесь описательны: новые интервалы для них не пересчитываются.", ""]
        for case in cases:
            lines += [f"### {case['id']}", "", case["label"]+".", "",
                      f"Фокус: **{COUNTRY_RU[case['case']['focal']]}**. Горизонт {case['years']} лет; {case['final_paths']} финальных траекторий на политику.",
                      "", "| Цель | Семейство | Последовательность / ID | Оценка цели |", "| --- | --- | --- | ---: |"]
            for goal, result in case["objectives"].items():
                for family, identity in ordered_choices(result["selected"]):
                    summary = case["profiles"][identity]
                    lines.append(f"| {GOAL_RU[goal]} | {family} | {summary['class_sequence']} / {', '.join(map(str, summary['rule_ids']))} | {shown(metric_value(summary,goal),goal)} |")
            lines += ["", "#### Парные выводы", "", "| Цель и сравнение | Разность | Скорректированный интервал | Верхняя ошибка уточнения | Статус |",
                      "| --- | ---: | --- | ---: | --- |"]
            for goal, result in case["objectives"].items():
                for row in result["comparisons"]:
                    label = row.get("class_comparison") or (case["profiles"][row["a"]]["class_sequence"]+" − "+case["profiles"][row["b"]]["class_sequence"])
                    allowance = row.get("approximation_allowance") or {}
                    bound = allowance.get("absolute_error")
                    lines.append(f"| {GOAL_RU[goal]}: {label} | {difference(row['difference'],goal)} | [{difference(row['lower'],goal)}; {difference(row['upper'],goal)}] | {difference(bound,goal) if bound is not None else 'не ограничена'} | {row['verdict_label']} |")
            lines += ["", "#### Зафиксированные правила", ""]
            for profile_id, summary in sorted(case["profiles"].items()):
                lines.append(f"- **{profile_id} ({summary['class_sequence']})** — "+" / ".join(rule_text(rule) for rule in summary["rules"]))
            lines += ["", "#### Исходы остальных стран", "",
                      "Точечные оценки одной общей мировой траектории; это не отдельный поиск лучших правил каждой страны.",
                      "", "| Политика | Страна | Средний ВВП | P5 ВВП | Первой к порогу | Катастрофа | W |",
                      "| --- | --- | ---: | ---: | ---: | ---: | ---: |"]
            for summary in case["profiles"].values():
                for row in summary["country_outcomes"]:
                    lines.append(f"| {summary['profile_id']} | {COUNTRY_RU[row['country']]} | {number(row['gdp_mean'],2)} | {number(row['gdp_p5'],2)} | {shown(row['race_mean'],'race')} | {shown(row['catastrophe_mean'],'catastrophe')} | {number(row['W_mean'],3)} |")
            observed_profiles = [s for s in case["profiles"].values() if s.get("observables")]
            lines += ["", "#### Курсы, готовность и R", ""]
            if not observed_profiles:
                lines += ["Этот сохранённый результат не содержит нового набора наблюдаемых course-r-v1. Отсутствующие ряды и эпизоды не заменены нулями.", ""]
            else:
                lines += ["Lag80 исключает начальный курс. Поворот без достижения готовности 0,8 до следующего курса или конца горизонта цензурирован. Средний завершённый лаг условен на наблюдённых событиях и не оценивает среднее время всех поворотов.",
                          "D4 проверяет положительное финансируемое исполнение во всех первых четырёх годах эпизода длиной не менее четырёх лет; начальный эпизод может учитываться. Более короткие эпизоды цензурированы. При нулевом знаменателе доля не определена.",
                          "Показаны описательные агрегаты. Интервалы для них не вычислены; будущая оценка неопределённости должна пересэмплировать полные траектории, а не зависимые эпизоды.",
                          "", "| Профиль | События Lag80 | Цензурированы | Средний завершённый лаг, лет | D4: успех / подходящие | Доля D4 | Короткие эпизоды |",
                          "| --- | ---: | ---: | ---: | --- | ---: | ---: |"]
                for summary in observed_profiles:
                    obs = summary["observables"];c = obs["focal_course"]
                    fraction = c["d4_pooled_success_fraction"]
                    lines.append(f"| {summary['profile_id']} | {c['lag80_events']} | {c['lag80_censored']} | {number(c['lag80_completed_event_mean_years'],2)} | {c['d4_success']} / {c['d4_eligible']} | {shown(fraction,'race') if fraction is not None else 'не определена'} | {c['d4_censored']} |")
                lines += ["", "[Все страны и знаменатели CSV](data/course_metrics.csv) · [Годовые средние CSV](data/annual_trajectories.csv) · [События и цензурирования по длительности CSV](data/lag80_durations.csv)", ""]
                for summary in observed_profiles:
                    if summary.get("observables_chart"):
                        lines += [f"![Годовые средние: {summary['profile_id']}]({summary['observables_chart']})", ""]
            if case["validation_matrix"]:
                lines += ["", f"Матрица поиска и validation содержит {len(case['validation_matrix'])} последовательностей; финальный набор содержит {len(case['profiles'])} уникальных профилей.",
                          "Все ячейки validation доступны в JSON/CSV. Пропущенная финальная ячейка не означает нулевой результат и не становится финальным кандидатом по итоговому рангу.", ""]
            for goal in OBJECTIVES:
                lines += [f"![{GOAL_RU[goal]} — {case['id']}]({case['charts'][goal]})", ""]
    lines += ["## F1: численные измерения и модельные чувствительности", ""]
    if not publication["f1"]:
        lines += ["Завершённая квитанция независимого F1 не передана этой сборке.", ""]
    for source in publication["f1"]:
        lines += [f"Эпоха {source['epoch']}: завершено {source['completed_cases']} из {source['planned_cases']} запланированных измерений.",
                  "**Завершение измерений не равно автоматическому прохождению научного допуска F1.**", ""]
        for case in source["cases"]:
            lines += [f"- {case['case_id']}: {case['kind']}; область ошибки — {case['error_scope']}; "
                      f"{case['measured_paths_per_profile']} траекторий на профиль. Блоки/повторы: "
                      f"{'точное совпадение сохранённых выходов' if case.get('deterministic_checks') else 'не заявлено этим измерением'}."]
            changed=[row for row in case.get("point_contrasts",[]) if row["sign_changed"]]
            if changed:
                lines += ["", "| Цель / профили | Сопоставление | Контраст эталонной ветки | Контраст приближённой ветки |", "| --- | --- | ---: | ---: |"]
                for row in changed:
                    lines.append(f"| {GOAL_RU[row['objective']]}: {row['a_sequence']} − {row['b_sequence']} | {row['pair']} | {difference(row['reference_difference'],row['objective'])} | {difference(row['approximate_difference'],row['objective'])} |")
                lines += ["", "Таблица описательна, с сохранённой областью F1 выше; это не финальная оценка эмпирических случаев и не тест значимости смены знака.", ""]
        lines += [""]
    lines += ["## Пропуски и ограничения", "",
              "Оценки основаны на фиксированной ресурсной модели, а не на измеренной иерархии политической власти. Все акторы Forbes сохраняются; непокрытая мировым GDP наблюдениями масса явно отделена.",
              "Физическое W имеет собственный знаменатель плана и инвестиций. Произведение средних политических факторов и среднее их произведения — отдельная диагностика зависимости; их нельзя подменять физическим W.",
              "Активная чрезвычайная власть на последнем году не является долей всех лет. Захват означает состоявшийся отказ от конечного обещания; изначально бессрочная чрезвычайная власть отдельно не записывается как такой захват.",
              "Даже положительный результат относится к конкретным ресурсам, структуре, поисковому бюджету и измеренному уточнению. Незавершённый или чувствительный к произвольной структуре сценарий не подтверждает универсального победителя.", "",
              "## Происхождение и воспроизведение", "",
              "| Артефакт | SHA256 / идентификатор |", "| --- | --- |"]
    for key, value in publication["provenance"].items():
        if isinstance(value, str):
            lines.append(f"| {key} | {value} |")
    raw_files = [row for row in publication["evidence_files"] if "raw_included" in row]
    raw_count = sum(row["raw_included"] for row in raw_files)
    lines += ["", f"Сырые NDJSON.gz: включены {raw_count} из {len(raw_files)} использованных завершённых заданий. [Индекс сырых файлов](data/raw_files.csv) содержит адрес каждого файла, размер и SHA256 сжатого и исходного потока.",
              "[Манифест файлов и хешей](manifest.json). Квитанции и первичные файлы позволяют проверить численные источники каждого графика.",
              "Рендерер не исполняет модель и не пересчитывает статистический вывод в браузере.", ""]
    return "\n".join(lines)


def public_model_text(text, revision):
    """Resolve repository-relative source citations in a public Markdown copy."""
    if "../versions/v10_recursive/" not in text and "](v10-recursive-coverage.md)" not in text:
        return text
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("a full frozen checkout revision is needed for public model source links")
    base = REPOSITORY+"/blob/"+revision+"/"
    text = text.replace("../versions/v10_recursive/", base+"versions/v10_recursive/")
    return text.replace("](v10-recursive-coverage.md)", "](report.md)")


def package(args, *, allow_synthetic=False):
    inputs = read_json(args.data)
    catalog = read_json(args.rules)
    rules = {int(rule["id"]): rule for rule in catalog}
    sources, cases, protocol, pins = [], [], {}, {}
    synthetic = False
    if args.study:
        source = Evidence(args.study, epoch=args.epoch, allow_synthetic=allow_synthetic)
        sources.append(("study", source))
        protocol, pins = source.protocol, source.pins
        synthetic = source.synthetic
        for key, path in (("input_sha256", args.data), ("rules_sha256", args.rules), ("physical_sha256", args.physical)):
            verify(path, pins[key])
        for item in protocol["cases"]:
            for stage in STAGES:
                if stage in item["phases"]:
                    cases.append(source.case(stage, item, rules))
    f1 = []
    for index, path in enumerate(args.f1):
        result, source = load_f1(path, allow_synthetic=allow_synthetic, rules=rules)
        synthetic |= source.synthetic
        sources.append((f"f1-{index+1}", source))
        result["matches_main_engine_inputs"] = bool(pins) and all(result["source_pins"].get(key) == pins.get(key) for key in ("binary_sha256", "engine_source_sha256", "input_sha256", "physical_sha256"))
        f1.append(result)
    if not sources:
        raise ValueError("provide a frozen study or independent F1 evidence")
    if not pins:
        pins = sources[0][1].pins
        for key,path in (("input_sha256",args.data),("rules_sha256",args.rules),("physical_sha256",args.physical)):
            verify(path,pins[key])
    coverage = dict(planned=len(cases), completed=sum(case["status"] == "completed" for case in cases), stages={})
    unique = {case["id"] for case in cases}
    coverage["unique_cases_planned"] = len(unique)
    coverage["unique_cases_all_stages_completed"] = sum(all(c["status"]=="completed" for c in cases if c["id"]==identity) for identity in unique)
    for stage in STAGES:
        rows = [case for case in cases if case["stage"] == stage]
        count = sum(case["status"] == "completed" for case in rows)
        coverage["stages"][stage] = dict(planned=len(rows), completed=count, full=bool(rows) and count == len(rows))
    main_source = next((source for label,source in sources if label=="study"),None)
    gate_path = getattr(args,"gates",None) or (main_source.top/"gates.json" if main_source else None)
    if getattr(args,"gates",None) and not Path(args.gates).is_file():
        raise ValueError("explicit execution gate file does not exist")
    gate_evidence = execution_gate(gate_path,main_source,f1,sources,getattr(args,"build",None))
    if getattr(args, "require_complete", False):
        if not args.study or coverage["planned"] != 144 or coverage["unique_cases_planned"] != 86 or coverage["completed"] != 144 or not all(row["full"] for row in coverage["stages"].values()):
            raise ValueError("publication requires all 144 stage-case results from the full 86-case frozen protocol")
        if not f1 or not all(source["measurement_completed"] and source.get("full_requested_scope") and source["matches_main_engine_inputs"] for source in f1):
            raise ValueError("publication requires full completed F1 evidence matching the executed engine and inputs")
        if not getattr(args, "build", None):
            raise ValueError("complete publication requires the matching --build-receipt")
        if not args.include_raw:
            raise ValueError("complete publication requires all used completed raw gzip files")
        if gate_evidence is None:
            raise ValueError("complete publication requires the actual scoped study/gates.json execution gate")
    publication = dict(schema=SCHEMA, synthetic_fixture=synthetic, country_order=list(COUNTRIES),
        objectives=list(OBJECTIVES), cases=sorted(cases,key=lambda case:case["key"]), coverage=coverage, f1=f1,
        f1_limitations=f1_limitations(f1),protocol=protocol,
        provenance=dict(source_base=pins.get("source_base"), checkout_revision=pins.get("actual_checkout_revision"),
            **{key:pins.get(key) for key in (*PINS,"orchestrator_sha256")},
            source_pins_sha256=sha(sources[0][1].pins_path), protocol_sha256=sha(sources[0][1].protocol_path),
            renderer_sha256=sha(__file__), source_epoch=sources[0][1].epoch.name),
        labels=dict(stages=STAGE_RU,objectives=GOAL_RU,countries=COUNTRY_RU,statuses=STATUS_RU),
        semantics=dict(gdp_units="billions in the common physical-model scale; PPP is a resource-share scenario",
            risk_display="positive catastrophe probability; minimized; stored objective score is its negative",
            race_display="mean first-hit race credit; simultaneous first hits share one credit equally",
            comparison_orientation="benefit of a over b; catastrophe means risk(b)-risk(a)",
            numerical_sensitivity="precision, computational blocks and coverage in the same game",
            model_sensitivity="depth, grouping, correlation, resource laws, residual response, votes and world identity",
            inference="saved adjusted intervals and decisions; no reranking or browser inference",
            world_emergency="active at final horizon, not fraction of years",
            capture="ever finite-promise capture, not initial indefinite authority",
            W="physical plan/investment denominator, separate from political factor covariance",
            R="R_n=sum_i(c_i*K_i), K=entrenchment; end-year node values aggregated by resource mass per physical level; world level separate",
            Lag80="initial course excluded; next oracle change/horizon right-censor; completed-event mean conditional on observed events",
            D4="stable episodes length>=4; positive funded delivery in all first4 years; initial may count; shorter episodes censored",
            observable_intervals="not computed; a valid resampling unit is the complete path, never individual dependent episodes"),
        empirical=dict(country_order=inputs["country_order"], actors=inputs["total_forbes_actors"],
            gdp={key:{field:value[field] for field in ("n_observed","official_world_total_exact","observed_q","observed_rest_q","missing_q")} for key,value in inputs["gdp"].items()}),
        links=dict(model="model.md",report="report.md",data="data/publication.json",manifest="manifest.json",
                   tables={name:"data/"+name+".csv" for name in ("coverage","selected_profiles","final_profiles","country_outcomes","comparisons","search_validation","f1_comparisons","f1_point_contrasts","course_metrics","annual_trajectories","lag80_durations","raw_files")}))
    publication["observable_coverage"] = dict(final_profiles=sum(len(c.get("profiles",{})) for c in cases),
        profiles_with_course_metrics=sum(bool(s.get("observables")) for c in cases for s in c.get("profiles",{}).values()),
        profiles_with_annual_traces=sum(bool(s.get("observables",{}).get("annual_trace_paths")) for c in cases for s in c.get("profiles",{}).values()))
    publication["provenance"]["execution_gate_status"] = "not provided"
    if gate_evidence:
        gate = gate_evidence["gate"]
        publication["execution_gate"] = dict(gate_kind=gate["gate_kind"],global_convergence_certified=False,H_advantage_certified=False,
            boolean_semantics=gate["boolean_semantics"],source_revision=gate["source_revision"],source_epoch=gate["source_epoch"],
            f1_passed_semantics=gate["boolean_semantics"]["f1_passed"],assessor_sha256=gate["assessor_sha256"])
        publication["provenance"].update(execution_gate_status="exploratory_scaling_only; global_convergence_certified=false",
            execution_gate_sha256=gate_evidence["gate_sha256"],execution_gate_path="evidence/execution-gate.json",
            f1_assessment_sha256=gate_evidence["assessment_sha256"],f1_assessment_path="evidence/f1-assessment.json")
        publication["links"].update(execution_gate="evidence/execution-gate.json",f1_assessment="evidence/f1-assessment.json")
    output = Path(args.output).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="recursive-report-",dir=output.parent) as temp:
        staging = Path(temp)
        tables = table_rows(publication)
        for name, rows in tables.items():
            fields = list(dict.fromkeys(key for row in rows for key in row)) if rows else {"coverage":["stage","case_id","status"], "comparisons":["stage","case_id","objective","difference","lower","upper"]}.get(name,["stage","case_id","profile_id"])
            csv_write(staging/"data"/(name+".csv"), fields, rows)
        f1_rows = []
        for source in f1:
            for case in source["cases"]:
                for pair, report in case["comparison_reports"].items():
                    for row in report.get("contrasts", []):
                        for objective in OBJECTIVES:
                            interval = row.get("contrast_error_intervals", {}).get(objective, {})
                            f1_rows.append(dict(epoch=source["epoch"],case_id=case["case_id"],kind=case["kind"],
                                scope=case["error_scope"],pair=pair,a=row["a"],b=row["b"],objective=objective,
                                point_error=row["contrast_absolute_errors"][objective],upper_error=interval.get("absolute_upper_bound"),
                                lower=interval.get("lower"),upper=interval.get("upper"),eligible=interval.get("eligible_for_error_allowance"),
                                method=interval.get("method"),tail_exploratory=interval.get("tail_exploratory"),
                                bootstrap_resolution_insufficient=interval.get("bootstrap_resolution_insufficient")))
                    if case["kind"] == "model_sensitivity":
                        for profile_id, goals in report.get("profiles", {}).items():
                            for objective, interval in goals.items():
                                f1_rows.append(dict(epoch=source["epoch"],case_id=case["case_id"],kind=case["kind"],
                                    scope=case["error_scope"],pair=pair,a=profile_id,b=profile_id,objective=objective,
                                    point_error=None,upper_error=None,lower=interval["lower"],upper=interval["upper"],
                                    difference=interval["difference"],eligible=False,method=interval["method"],
                                    tail_exploratory=interval.get("tail_exploratory"),
                                    bootstrap_resolution_insufficient=interval.get("bootstrap_resolution_insufficient")))
        fields = sorted({key for row in f1_rows for key in row}) or ["epoch","case_id","kind","scope","pair","objective"]
        csv_write(staging/"data/f1_comparisons.csv",fields,f1_rows)
        f1_points = [dict(epoch=source["epoch"],case_id=case["case_id"],kind=case["kind"],error_scope=case["error_scope"],**row)
                     for source in f1 for case in source["cases"] for row in case.get("point_contrasts",[])]
        csv_write(staging/"data/f1_point_contrasts.csv",list(dict.fromkeys(key for row in f1_points for key in row)) or ["epoch","case_id","kind","error_scope","objective","reference_difference","approximate_difference","sign_changed"],f1_points)
        for case in publication["cases"]:
            if case["status"] != "completed":
                continue
            case["charts"], case["charts_mobile"] = {}, {}
            for goal in OBJECTIVES:
                name = "charts/"+slug(case["key"])+"-"+goal+".svg"
                plot_case(case,goal,staging/name,synthetic=synthetic)
                case["charts"][goal] = name
                mobile_name = name.removesuffix(".svg")+"-mobile.svg"
                plot_case(case,goal,staging/mobile_name,synthetic=synthetic,mobile=True)
                case["charts_mobile"][goal] = mobile_name
            for summary in case["profiles"].values():
                if summary.get("observables",{}).get("annual_trace_paths"):
                    name = "charts/"+slug(case["key"]+"-"+summary["profile_id"])+"-annual.svg"
                    mobile_name = name.removesuffix(".svg")+"-mobile.svg"
                    plot_observables(case,summary,staging/name,synthetic=synthetic)
                    plot_observables(case,summary,staging/mobile_name,synthetic=synthetic,mobile=True)
                    summary["observables_chart"], summary["observables_chart_mobile"] = name, mobile_name
            case.pop("_all_summaries",None)
        provenance_files = []
        for label, source in sources:
            for public_name, item in sorted(source.artifacts.items()):
                destination = staging/"evidence"/label/public_name
                destination.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(item["path"],destination)
                verify(destination,item["sha256"])
                provenance_files.append(dict(source=label,path=str(destination.relative_to(staging)),sha256=item["sha256"],bytes=item["bytes"]))
            for job in source.jobs.values():
                receipt = job["receipt"]
                raw_name = "evidence/"+label+"/"+job["public_prefix"]+job["raw"].name
                if args.include_raw:
                    destination = staging/raw_name
                    destination.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(job["raw"],destination)
                    verify(destination,receipt["raw_gzip_sha256"])
                provenance_files.append(dict(source=label,path=raw_name if args.include_raw else None,
                    job=job["id"],compressed_sha256=receipt["raw_gzip_sha256"],uncompressed_sha256=receipt["raw_sha256"],
                    bytes=job["raw"].stat().st_size,records=receipt["records"],raw_included=args.include_raw))
        if gate_evidence:
            for label,key in (("execution-gate","gate"),("f1-assessment","assessment")):
                path = gate_evidence[key+"_path"];name="evidence/"+label+".json"
                (staging/"evidence").mkdir(exist_ok=True)
                shutil.copyfile(path,staging/name)
                verify(staging/name,gate_evidence[key+"_sha256"],"copied execution evidence")
                provenance_files.append(dict(source="execution_gate",path=name,sha256=gate_evidence[key+"_sha256"],bytes=path.stat().st_size))
        publication["evidence_files"] = provenance_files
        raw_rows = [item for item in provenance_files if "raw_included" in item]
        csv_write(staging/"data/raw_files.csv", ["source","job","path","records","bytes","compressed_sha256","uncompressed_sha256","raw_included"], raw_rows)
        build_path = getattr(args, "build", None)
        publication["provenance"]["build_attestation_status"] = "not provided"
        if build_path:
            build = read_json(build_path)
            for key in ("binary_sha256", "engine_source_sha256", "input_sha256", "physical_sha256"):
                if build.get(key) != pins.get(key):
                    raise ValueError("build attestation and executed evidence differ in "+key)
            if not isinstance(build.get("revision"),str) or not re.fullmatch(r"[0-9a-f]{40}",build["revision"]):
                raise ValueError("build attestation lacks a full executed source revision")
            for label, source in sources:
                if label == "study" or all(source.pins.get(key)==pins.get(key) for key in PINS):
                    if any(job["receipt"]["engine_receipt"].get("revision") != build["revision"] for job in source.jobs.values()):
                        raise ValueError("completed job revision differs from matching build attestation")
            shutil.copyfile(build_path, staging/"evidence/build.json")
            publication["provenance"].update(build_attestation_status="matching binary/source/input/revision hashes",
                build_attestation_sha256=sha(build_path), build_attestation_path="evidence/build.json",
                executed_revision=build["revision"])
        for name,path in (("empirical.json",args.data),("rules.json",args.rules),("physical_reference.json",args.physical)):
            shutil.copyfile(path,staging/"data"/name)
        model = Path(args.model).resolve()
        if not model.is_file():
            raise ValueError("provide the saved mathematical model document with --model")
        executed_revision = publication["provenance"].get("executed_revision") or pins.get("actual_checkout_revision")
        (staging/"model.md").write_text(public_model_text(model.read_text(encoding="utf-8"),executed_revision),encoding="utf-8")
        publication["provenance"]["model_source_document_sha256"] = sha(model)
        publication["provenance"]["model_public_document_sha256"] = sha(staging/"model.md")
        asset_version = executed_revision or publication["provenance"]["source_epoch"]
        publication["asset_version"] = asset_version
        for name in ("index.html","recursive.js","recursive.css"):
            (staging/name).write_text((ROOT/"site"/name).read_text(encoding="utf-8").replace("__ASSET_VERSION__",asset_version),encoding="utf-8")
        (staging/"report.md").write_text(markdown_report(publication),encoding="utf-8")
        write_json(staging/"data/publication.json",publication)
        manifest = dict(schema="recursive-f-publication-manifest/1",synthetic_fixture=synthetic,
            source_epoch=publication["provenance"]["source_epoch"],renderer_sha256=sha(__file__),
            cases_completed=coverage["completed"],cases_planned=coverage["planned"],
            files={str(path.relative_to(staging)):dict(sha256=sha(path),bytes=path.stat().st_size)
                   for path in sorted(staging.rglob("*")) if path.is_file()})
        write_json(staging/"manifest.json",manifest)
        if output.exists():
            if not (output/"manifest.json").is_file():
                raise ValueError("output exists without a report manifest; choose a fresh publication directory")
            if (output/"manifest.json").read_bytes() == (staging/"manifest.json").read_bytes():
                return publication
            # Existing publication remains intact until every new artifact is built.
            previous = output.with_name(output.name+".previous")
            if previous.exists():
                raise ValueError("preserved previous publication exists; choose a fresh output directory")
            os.replace(output,previous)
            try:
                os.replace(staging,output)
            except BaseException:
                os.replace(previous,output)
                raise
        else:
            os.replace(staging,output)
    return publication


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study",type=Path)
    parser.add_argument("--epoch")
    parser.add_argument("--f1",action="append",type=Path,default=[])
    parser.add_argument("--output",type=Path)
    parser.add_argument("--data",type=Path,default=ROOT/"inputs/empirical.json")
    parser.add_argument("--rules",type=Path,default=ROOT/"inputs/rules.json")
    parser.add_argument("--physical",type=Path,default=ROOT/"inputs/physical_reference.json")
    parser.add_argument("--model",type=Path,default=ROOT/"docs/v10-recursive-model.md")
    parser.add_argument("--build","--build-receipt",dest="build",type=Path,help="matching build.json attestation; verified and included when supplied")
    parser.add_argument("--gates",type=Path,help="actual scoped execution gate; default <study>/gates.json")
    parser.add_argument("--require-complete",action="store_true",help="require all144 stage-cases, full matching F1, and build attestation before publication")
    parser.add_argument("--include-raw",action=argparse.BooleanOptionalAction,default=True,help="include every used completed raw gzip (default: yes)")
    parser.add_argument("--self-test",action="store_true",help="temporary synthetic fixtures only; no model execution")
    args = parser.parse_args(argv)
    if args.self_test:
        self_test()
        return 0
    if args.output is None:
        parser.error("--output is required")
    publication = package(args)
    print(json.dumps(dict(output=str(args.output.resolve()),completed_cases=publication["coverage"]["completed"],
                          planned_cases=publication["coverage"]["planned"],f1_sources=len(publication["f1"]),
                          manifest_sha256=sha(args.output/"manifest.json")),ensure_ascii=False))
    return 0


def self_test():
    from types import SimpleNamespace
    with tempfile.TemporaryDirectory(prefix="stage-f-report-synthetic-") as temp:
        test_execution_gate(Path(temp)/"gate-unit")
        fixture = make_synthetic_fixture(Path(temp))
        args = SimpleNamespace(study=fixture["study"],epoch=None,f1=[fixture["f1"]],
            output=Path(temp)/"publication-one",data=ROOT/"inputs/empirical.json",rules=ROOT/"inputs/rules.json",
            physical=ROOT/"inputs/physical_reference.json",model=fixture["model"],include_raw=True,build=fixture["build"])
        try:
            package(args)
        except ValueError as error:
            assert "synthetic" in str(error)
        else:
            raise AssertionError("synthetic outcomes accepted for ordinary publication")
        publication = package(args,allow_synthetic=True)
        assert publication["coverage"]["planned"] == 4
        assert publication["coverage"]["completed"] == 2
        assert publication["f1"][0]["measurement_completed"]
        assert not publication["f1"][0]["scientific_gate_issued"]
        assert publication["f1_limitations"]["strict_point_sign_changes"] > 0
        incomplete = [case for case in publication["cases"] if case["status"] != "completed"]
        assert len(incomplete) == 2 and all("profiles" not in case for case in incomplete)
        structural = next(case for case in publication["cases"] if case["stage"] == "f4")
        assert len(structural["validation_matrix"]) == 9
        assert len(structural["profiles"]) == 4
        assert any(not cell["final_evaluated"] for row in structural["validation_matrix"] for cell in row["objectives"].values())
        assert any(row["tail_exploratory"] for case in publication["cases"] if case["status"]=="completed"
                   for row in case["objectives"]["p5"]["comparisons"])
        assert publication["observable_coverage"] == dict(final_profiles=7,profiles_with_course_metrics=7,profiles_with_annual_traces=7)
        assert any(s["observables"]["focal_course"]["d4_pooled_success_fraction"] is None
                   for c in publication["cases"] for s in c.get("profiles",{}).values())
        assert any("annual_world_r_mean" in s["observables"] for s in structural["profiles"].values())
        assert all(row["path"] for row in publication["evidence_files"] if "raw_included" in row)
        assert publication["provenance"]["build_attestation_status"].startswith("matching")
        public_model = (args.output/"model.md").read_text()
        assert "../versions/" not in public_model and "/blob/"+"f"*40+"/versions/v10_recursive/engine/main.go" in public_model
        assert "[Охват](report.md)" in public_model and "v10-recursive-coverage.md" not in public_model
        assert "__ASSET_VERSION__" not in (args.output/"index.html").read_text()
        manifest = read_json(args.output/"manifest.json")
        assert manifest["synthetic_fixture"]
        assert len([name for name in manifest["files"] if name.endswith(".svg")]) == 30
        for name, metadata in manifest["files"].items():
            verify(args.output/name,metadata["sha256"])
        first = args.output
        args.output = Path(temp)/"publication-two"
        package(args,allow_synthetic=True)
        assert (first/"data/publication.json").read_bytes() == (args.output/"data/publication.json").read_bytes()
        assert (first/"manifest.json").read_bytes() == (args.output/"manifest.json").read_bytes()
        assert "СИНТЕТИЧЕСКАЯ ПРОВЕРКА" in (first/"report.md").read_text()
        assert "Финальный результат пока не опубликован" in (first/"recursive.js").read_text()
        marker = next((fixture["study"]/"epochs/synthetic-fixture/results/f2").glob("*/complete.json"))
        original = marker.read_bytes()
        bad = read_json(marker);bad["audit_sha256"] = "0"*64;write_json(marker,bad)
        try:
            Evidence(fixture["study"],allow_synthetic=True).case("f2",read_json(fixture["study"]/"protocol.json")["cases"][0],
                {row["id"]:row for row in read_json(ROOT/"inputs/rules.json")})
        except ValueError:
            pass
        else:
            raise AssertionError("corrupted completed evidence accepted")
        marker.write_bytes(original)
        source = Evidence(fixture["study"],allow_synthetic=True)
        raw = next((source.epoch/"jobs").glob("*/raw.attempt1.ndjson.gz"))
        original_raw = raw.read_bytes();raw.write_bytes(original_raw+b"corrupt")
        try:
            source.job(raw.parent.name)
        except ValueError:
            pass
        else:
            raise AssertionError("corrupted sealed raw accepted")
        print(json.dumps(dict(self_test="passed",synthetic=True,model_simulations=0,
            checks=["synthetic publication rejection","completed-only coverage","no partial outcome leakage",
                    "nine validation sequences versus four frozen final profiles","F1 measurement is not a gate",
                    "P5 uncertainty preserved","all output hashes","deterministic JSON/SVG package",
                    "Lag80 censoring and undefined D4 preserved","annual R/world-R means only",
                    "F1 point sign changes scoped before main conclusions",
                    "scoped gate/assessment chain rejects overclaim, partial coverage and mutation",
                    "all completed raw gzip included","build attestation and public model link rewrites",
                    "corrupt audit rejection","corrupt raw rejection"]),ensure_ascii=False))


def test_execution_gate(root):
    """Manifest-only unit fixtures. No trajectories or publishable outcomes."""
    from types import SimpleNamespace
    root=Path(root);epoch=root/"f1/epochs/unit-epoch";epoch.mkdir(parents=True)
    digest=lambda text:hashlib.sha256(text.encode()).hexdigest()
    pins={key:digest(key) for key in ("binary_sha256","engine_source_sha256","input_sha256","physical_sha256")}
    build=root/"build.json";write_json(build,dict(revision="f"*40,**pins))
    pin_path=epoch/"source_pins.json";protocol=root/"f1/f1_protocol.json";marker=epoch/"results/f1/complete.json"
    write_json(pin_path,pins);write_json(protocol,{"unit_fixture":True});write_json(marker,{"unit_fixture":True,"status":"measurement_completed"})
    jobs={};cases=[];counter=0
    for ci in range(12):
        report_jobs={}
        for ji in range(4 if ci<10 else 3):
            counter+=1;identity=f"unit-job-{counter}"
            receipt={key:digest(identity+key) for key in ("raw_sha256","raw_gzip_sha256","engine_receipt_sha256","job_sha256")}
            receipt["records"]=180 if counter==46 else 188
            path=epoch/"jobs"/identity/"receipt.json";write_json(path,receipt)
            jobs[identity]={"receipt":receipt}
            report_jobs[str(ji)]=dict(job_id=identity,receipt_sha256=sha(path),**receipt)
        cases.append(dict(case_id=f"unit-case-{ci}",evidence_sha256=digest(str(ci)),jobs=report_jobs))
    semantics=dict(smoke_passed="exploratory measurement checks only",f1_passed="exploratory scaling only; convergence not certified")
    common=dict(source_revision="f"*40,source_epoch=epoch.name,build_receipt_sha256=sha(build),assessor_sha256=digest("unit-assessor"),
        global_convergence_certified=False,H_advantage_certified=False,boolean_semantics=semantics,**pins)
    assessment=dict(schema="recursive-f-independent-completion-assessment/1",assessment_status="verified_measurements_for_exploration",
        validated_cases=12,validated_jobs=46,validated_records=8640,completion_marker_sha256=sha(marker),source_pins_sha256=sha(pin_path),
        protocol_sha256=sha(protocol),cases=cases,**common)
    report_path=root/"assessment.json";write_json(report_path,assessment)
    gate=dict(schema="recursive-f-exploratory-gate/1",gate_kind="exploratory_scaling_only",smoke_passed=True,f1_passed=True,
        assessment_sha256=sha(report_path),f1_evidence=dict(assessment=str(report_path),assessment_sha256=sha(report_path),
        cases=12,jobs=46,records=8640,completion_marker_sha256=sha(marker)),**common)
    gate_path=root/"gates.json";write_json(gate_path,gate)
    source=SimpleNamespace(epoch=epoch,pins_path=pin_path,protocol_path=protocol,jobs=jobs,job=lambda identity:jobs[identity])
    public=[dict(epoch=epoch.name,measurement_completed=True,full_requested_scope=True,completed_cases=12,matches_main_engine_inputs=True,cases=cases)]
    invoke=lambda:execution_gate(gate_path,SimpleNamespace(pins=pins),public,[("f1-1",source)],build)
    checked=invoke();assert checked["gate"]["global_convergence_certified"] is False
    for field,value in (("global_convergence_certified",True),("gate_kind","all_accuracy_passed")):
        write_json(gate_path,dict(gate,**{field:value}))
        try:invoke()
        except ValueError:pass
        else:raise AssertionError("overclaiming execution gate accepted")
    write_json(gate_path,gate)
    public[0]["completed_cases"]=11
    try:invoke()
    except ValueError:pass
    else:raise AssertionError("partial F1 gate accepted")
    public[0]["completed_cases"]=12
    original=report_path.read_bytes();report_path.write_bytes(original+b" ")
    try:invoke()
    except ValueError:pass
    else:raise AssertionError("changed assessment accepted")
    report_path.write_bytes(original)
    receipt_path=epoch/"jobs/unit-job-1/receipt.json";receipt_path.write_bytes(receipt_path.read_bytes()+b" ")
    try:invoke()
    except ValueError:pass
    else:raise AssertionError("changed assessed job receipt accepted")


def make_synthetic_fixture(base):
    """Test data only: fixed hand-written arithmetic, no model or search runs."""
    import itertools
    sys.path.insert(0,str(ROOT/"audit"))
    import audit_results as audit
    data, catalog = read_json(ROOT/"inputs/empirical.json"), read_json(ROOT/"inputs/rules.json")
    base = Path(base)
    study = base/"synthetic-study"
    epoch = study/"epochs/synthetic-fixture"
    pins = dict(synthetic_fixture=True,source_base="a5a36afa8c7f3a60197a9d0d7ee02e0312b1c333",
        actual_checkout_revision="f"*40,binary_sha256=hashlib.sha256(b"synthetic-not-an-engine").hexdigest(),
        engine_source_sha256=hashlib.sha256(b"synthetic-not-model-source").hexdigest(),
        input_sha256=sha(ROOT/"inputs/empirical.json"),physical_sha256=sha(ROOT/"inputs/physical_reference.json"),
        rules_sha256=sha(ROOT/"inputs/rules.json"),orchestrator_sha256=sha(ROOT/"scripts/run_study.py"))
    write_json(epoch/"source_pins.json",pins)
    write_json(study/"active_epoch.json",dict(epoch=epoch.name))
    template = dict(gdp_measure="nominal",focal="USA",depth=1,width=5,grouping="interest",world="independent",
        world_leader="largest",country_leader="weighted",equal_votes=False,coverage=.8,interest_correlation=.2,
        missing_players=32,pivotal_samples=64,action_candidates=8,coup_grid=9,block_size=64,exact_limit=6,
        force_approx=False,nonlinear_subproject_values=False,cost_per_stage=False,small_actors=0,trades=0,
        course_rate=.25,gdp_resource_model="empirical",wealth_resource_model="empirical",residual_response="adaptive",
        trace_state_digest=False)
    first = dict(template,id="synthetic-nominal-USA-d1")
    second = dict(template,id="synthetic-nominal-USA-d2-mixed",depth=2,grouping="mixed",world="hegemon",world_leader="USA")
    third = dict(template,id="synthetic-ppp-USA-incomplete",gdp_measure="ppp")
    items = [dict(id=first["id"],case=first,phases=["f2","f3"],tags=["primary"],aliases=[],class_sequences=["D","T","H"]),
             dict(id=second["id"],case=second,phases=["f4"],tags=["depth_grouping_factorial"],aliases=[],
                  class_sequences=["".join(x) for x in itertools.product("DTH",repeat=2)]),
             dict(id=third["id"],case=third,phases=["f2"],tags=["primary"],aliases=[],class_sequences=["D","T","H"])]
    protocol = dict(schema="recursive-f-study-v1",synthetic_fixture=True,cases=items,planned_comparisons=100,
                    inferential_alpha=dict(combined=.05,final_effect_family=.025,refinement_error_family=.025))
    write_json(study/"protocol.json",protocol)
    sequence_rules = {"D":563,"T":0,"H":75}
    profile = lambda ids:dict(id="p-"+"-".join(f"{x:04d}" for x in ids),rule_ids=ids)

    def job(where,stage,case,profiles,paths,split,seed,selection_hash=None,shift=0):
        identity = stage+"-"+split+"-"+slug(case["id"])
        directory = where/"jobs"/identity
        directory.mkdir(parents=True,exist_ok=True)
        raw = directory/"raw.attempt1.ndjson"
        spec = dict(case=case,profiles=profiles,paths=paths,years=60,seed=seed,split=split,workers=1,
                    data=str(ROOT/"inputs/empirical.json"),physical=str(ROOT/"inputs/physical_reference.json"),output=str(raw))
        write_json(directory/"job.attempt1.json",spec)
        semantic = {key:spec[key] for key in ("case","profiles","paths","years","seed","split","workers")}
        semantic.update(stage=stage,execution_epoch=where.name,context={"selection_sha256":selection_hash} if selection_hash else {})
        actor_ids = list(COUNTRIES)+data["gdp"][case["gdp_measure"]]["rest"]["iso3"]+[f"MISSING-{x:03d}" for x in range(32)]
        rows = []
        for candidate in profiles:
            offset = sum({563:0,0:4,75:7}[rule] for rule in candidate["rule_ids"])
            for path in range(paths):
                sample_shift = shift.get(candidate["rule_ids"][0],0) if isinstance(shift,dict) else shift
                gdp = [100*(j+1)+offset*(1+j*.1)+path+sample_shift for j in range(6)]
                all_gdp = gdp+[1.+j*.001 for j in range(len(actor_ids)-6)]
                hit = [61]*len(actor_ids);race=[0.]*len(actor_ids)
                if path%4 == 0:
                    hit[0]=20;race[0]=1.
                row = dict(case_id=case["id"],profile_id=candidate["id"],split=split,seed=seed,path=path,
                    focal=case["focal"],rule_ids=candidate["rule_ids"],years=60,gdp=gdp,
                    gdp_ratio=[gdp[j]/(100*(j+1)) for j in range(6)],hit_year=hit[:6],race=race[:6],
                    catastrophe=[int(path==1 and j==0 and offset<3) for j in range(6)],will=[.5]*6,
                    world_gdp=math.fsum(all_gdp),gdp_all=all_gdp,hit_year_all=hit,race_all=race,
                    level_w=[.5] if case["depth"]==1 else [.8,.625],naive_product=.5,path_accounting_w=.5,
                    path_factor_average=.5,gate_covariance_gap=0.,max_mass_error=0.,max_ledger_error=0.,
                    max_chip_excess=0.,trade_net=0.,world_transfer_net=0.,parent_refund_deviation=0.,
                    capture_nodes=[0]*6,emergency_nodes=[0]*6,turnovers=[0]*6,world_capture=False,
                    world_emergency=False,world_turnovers=0,trade_count=0,elapsed_ms=0.)
                # Hand-built observable fixture, not a physical or political simulation.
                boundaries = list(range(61)) if offset == 0 else [0,4,8,10,60]
                readiness = [0.]*60;episodes=[]
                counters=dict(lag80_events=0,lag80_censored=0,lag80_observed_years=0,lag80_event_years=0,
                    d4_eligible=0,d4_success=0,d4_censored=0)
                for course_id,(start,end) in enumerate(zip(boundaries,boundaries[1:])):
                    initial=course_id==0;duration=end-start
                    event=not initial and (path+course_id)%3!=0
                    lag=min(2,duration) if event else (duration if not initial else 0)
                    for year in range(start,end):
                        readiness[year] = .85 if event and year-start+1>=lag else .4
                    episode=dict(course_id=course_id,start_year=start,end_year=end,years=duration,initial=initial,
                        end_reason="horizon" if end==60 else "oracle_change",lag80_eligible=not initial,
                        lag80_event=event,lag80_censored=not initial and not event,lag80_years=lag,
                        d4_eligible=duration>=4,d4_success=duration>=4,d4_censored=duration<4)
                    episodes.append(episode)
                    counters["lag80_events"]+=event;counters["lag80_censored"]+=episode["lag80_censored"]
                    counters["lag80_observed_years"]+=lag;counters["lag80_event_years"]+=lag if event else 0
                    for name in ("d4_eligible","d4_success","d4_censored"):
                        counters[name]+=episode[name]
                row["course_metrics"]=[dict(counters) for _ in COUNTRIES]
                if split not in ("search","validation"):
                    focal=COUNTRIES.index(case["focal"])
                    row["course_metrics"][focal]["episodes"]=episodes
                    initial_gdp=100*(focal+1)
                    annual_gdp=[initial_gdp+(gdp[focal]-initial_gdp)*(year+1)/60 for year in range(60)]
                    if row["catastrophe"][focal]:
                        annual_gdp[0]=initial_gdp*.7
                    row.update(annual_focal_gdp=annual_gdp,annual_actual=[1.]*60,annual_plan=[2.]*60,
                        annual_readiness=readiness,
                        annual_r_by_level=[[.2+.6*((year+path+level)%60)/59 for level in range(case["depth"])] for year in range(60)])
                    if case["world"]=="hegemon":
                        row["annual_world_r"]=[.4+.3*year/59 for year in range(60)]
                rows.append(row)
        payload = b"".join(canonical(row) for row in rows)
        zipped = raw.with_suffix(raw.suffix+".gz")
        with zipped.open("wb") as target:
            with gzip.GzipFile(filename="",fileobj=target,mode="wb",mtime=0) as stream:
                stream.write(payload)
        engine = {key:spec[key] for key in ("case","profiles","paths","years","seed","split","workers")}
        engine.update(records=len(rows),seconds=.01,revision="f"*40,input_sha256=pins["input_sha256"],
            physical_sha256=pins["physical_sha256"],output_sha256=hashlib.sha256(payload).hexdigest(),
            country_order=list(COUNTRIES),world_actors=actor_ids,observables_schema="course-r-v1",
            tolerances=dict(mass=1e-10,ledger=1e-8,chip=1e-7))
        engine_path = Path(str(raw)+".receipt.json");write_json(engine_path,engine)
        receipt = dict(id=identity,status="completed",attempt=1,semantic=semantic,source_pins=pins,
            job_sha256=sha(directory/"job.attempt1.json"),started_utc="2026-01-02T00:00:00+00:00",
            completed_utc="2026-01-02T00:01:00+00:00",seconds=.01,engine_receipt=engine,
            engine_receipt_sha256=sha(engine_path),raw_gzip=zipped.name,raw_gzip_sha256=sha(zipped),
            raw_sha256=engine["output_sha256"],records=len(rows),resources=dict(peak_rss_kb=100))
        write_json(directory/"receipt.json",receipt)
        if split.startswith("f1_"):
            write_json(where/"results/f1"/case["id"]/(split.removeprefix("f1_")+"-summary.json"),
                audit.analyze_records(rows,receipt=engine,rule_catalog=catalog,years=60,bootstrap_repetitions=100))
        return rows,receipt

    def complete_case(stage,item):
        case,depth = item["case"],item["case"]["depth"]
        pure = {family:profile([rule]*depth) for family,rule in sequence_rules.items()}
        all_candidates = [profile([sequence_rules[f] for f in seq]) for seq in item["class_sequences"]]
        search_rows=[];validation_rows=[];search_jobs=[];validation_job=None
        if stage != "f2":
            search_rows,sr=job(epoch,stage,case,all_candidates,4,"search",11)
            validation_rows,vr=job(epoch,stage,case,all_candidates,4,"validation",12)
            search_jobs=[sr["id"]];validation_job=vr["id"]
        selections={goal:{family:p["id"] for family,p in pure.items()} for goal in OBJECTIVES}
        mixed = profile([563,75]) if depth==2 else None
        selection=dict(selection_split="historical_gdp_transfer" if stage=="f2" else "validation",evaluation_split="final",
            by_case={case["id"]:selections},frozen_utc="2026-01-01T00:00:00+00:00",search_jobs=search_jobs,
            validation_job=validation_job,search_candidate_profiles={p["id"]:p["rule_ids"] for p in all_candidates} if stage!="f2" else {},
            search_completeness={seq:dict(evaluated_profiles=1,finite_class_space=100,fraction=.01) for seq in item["class_sequences"]} if stage!="f2" else {},
            mixed_by_sequence={seq:{goal:p["id"] for goal in OBJECTIVES} for seq,p in zip(item["class_sequences"],all_candidates)} if depth==2 else {},
            mixed_best_found={goal:mixed["id"] for goal in OBJECTIVES} if mixed else {},
            mixed_finalists="best-per-objective",method="synthetic fixture; not a search")
        directory = epoch/"results"/stage/case["id"]
        write_json(directory/"selection.json",selection)
        frozen_hash=sha(directory/"selection.json")
        final_profiles=list(pure.values())+([mixed] if mixed else [])
        final_rows,fr=job(epoch,stage,case,final_profiles,8,"final",13,selection_hash=frozen_hash)
        coarse,cr=job(epoch,stage,case,final_profiles,4,"precision_base",14,selection_hash=frozen_hash)
        refined,rr=job(epoch,stage,dict(case,pivotal_samples=256,action_candidates=32),final_profiles,4,"precision_refined",14,selection_hash=frozen_hash,shift=.1)
        approx=audit.compare_approximations(refined,coarse,planned_comparisons=100,bootstrap_repetitions=100,alpha=.025)
        approx.update(reference_job=rr["id"],approximate_job=cr["id"],selection_sha256=frozen_hash)
        write_json(directory/"approximation.json",approx)
        allowances={}
        extras=[]
        for goal in OBJECTIVES:
            for family in ("D","T"):
                identity=case["id"]+"|final|"+goal+"|H-"+family
                allowances[identity]=dict(absolute_error=.2,units="gdp_input_units" if goal in ("gdp","p5") else "probability",
                    scope="partial_target_error",case_id=case["id"],
                    evidence=dict(point_absolute_error=0.,error_interval=dict(lower=-.2,upper=.2,absolute_upper_bound=.2,
                        eligible_for_error_allowance=goal!="p5",method="synthetic fixture interval")))
            if mixed:
                for family,p in pure.items():
                    extras.append(dict(case_id=case["id"],split="final",objective=goal,a=mixed["id"],b=p["id"],
                        id=case["id"]+"|final|"+goal+"|mixed-best-"+family))
        write_json(directory/"approximation_allowances.json",allowances)
        summary=audit.analyze_records(search_rows+validation_rows+final_rows,receipt=fr["engine_receipt"],rule_catalog=catalog,years=60,
            selections=dict(selection,selection_file_sha256=frozen_hash),comparisons=extras,approximation_errors=allowances,
            planned_comparisons=100,bootstrap_repetitions=100,alpha=.025)
        write_json(directory/"audit.json",summary)
        marker=dict(status="completed",stage=stage,case_id=case["id"],source_epoch=epoch.name,final_job=fr["id"],
            completed_utc="2026-01-02T00:02:00+00:00")
        for name,key in (("selection.json","selection_sha256"),("audit.json","audit_sha256"),("approximation.json","approximation_sha256"),("approximation_allowances.json","approximation_allowances_sha256")):
            marker[key]=sha(directory/name)
        write_json(directory/"complete.json",marker)
    complete_case("f2",items[0]);complete_case("f4",items[1])
    write_json(epoch/"jobs/unfinished-fixture/receipt.json",dict(status="failed",semantic=dict(stage="f2",case=third)))
    # A sealed final sample without a case completion must not leak its outcomes.
    job(epoch,"f3",first,[profile([563])],2,"final",16,selection_hash="0"*64)
    f1 = base/"synthetic-f1";f1_epoch=f1/"epochs/synthetic-f1-fixture"
    write_json(f1_epoch/"source_pins.json",pins)
    f1_case=dict(template,id="F1-synthetic-large-d1")
    f1_profiles=[profile([x]) for x in sequence_rules.values()]
    write_json(f1/"f1_protocol.json",dict(synthetic_fixture=True,cases=[dict(id=f1_case["id"],case=f1_case,arms=dict(coarse64={},refined256={}))],
        large_scope="synthetic measurement fixture, not study evidence",exact_scope="not claimed",noise_scope="not numerical error"))
    coarse,cr=job(f1_epoch,"f1",f1_case,f1_profiles,4,"f1_coarse64",20)
    refined,rr=job(f1_epoch,"f1",dict(f1_case,pivotal_samples=256),f1_profiles,4,"f1_refined256",20,shift={0:0.,75:-20.,563:0.})
    result=dict(case_id=f1_case["id"],kind="large_precision",error_scope="same_measured_target_refinement",
        comparison_reports={"refined256--coarse64":audit.compare_approximations(refined,coarse,bootstrap_repetitions=100)},
        deterministic_checks={},jobs=dict(coarse64=cr["id"],refined256=rr["id"]),
        measured_paths_per_profile=4,source_epoch=f1_epoch.name,source_revision="f"*40,completed=True,automatic_scientific_gate=False)
    casepath=f1_epoch/"results/f1"/f1_case["id"]/"evidence.json";write_json(casepath,result)
    write_json(f1_epoch/"results/f1/complete.json",dict(status="measurement_completed",source_epoch=f1_epoch.name,
        cases=[dict(case_id=f1_case["id"],evidence_sha256=sha(casepath))]))
    model=base/"synthetic-model.md";model.write_text("# Синтетическая проверка\n\nНе математическая спецификация и не результаты исследования.\n\n[Тест ссылки](../versions/v10_recursive/engine/main.go)\n\n[Охват](v10-recursive-coverage.md)\n")
    build=base/"synthetic-build.json"
    write_json(build,dict(revision=pins["actual_checkout_revision"],**{key:pins[key] for key in ("binary_sha256","engine_source_sha256","input_sha256","physical_sha256")}))
    return dict(study=study,f1=f1,model=model,build=build)


if __name__ == "__main__":
    raise SystemExit(main())
