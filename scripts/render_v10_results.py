#!/usr/bin/env python3
"""Render v10 study artifacts without inventing or extrapolating missing cells."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys

import numpy as np

FAMILIES = ("D", "T", "H")
OBJECTIVES = ("gdp", "race", "p5", "catastrophe")
TITLES = {"gdp": "Ожидаемый конечный ВВП", "race": "Вероятность первым достичь порога ИИ",
          "p5": "5-й перцентиль ВВП", "catastrophe": "Вероятность катастрофы"}
COLORS = {"D": "#356b9c", "T": "#b9554b", "H": "#27806b"}
STRESS_VARIANTS = {
    "contested-turnover": {
        "label": "Оспариваемая обычная смена власти и отзыв",
        "description": "Единоличный лидер может сопротивляться плановой смене и обычному отзыву; используется отдельный вариант ядра.",
        "contested_ordinary_sole_leader_turnover": True,
        "exogenous_approval_alpha_one": False,
    },
    "no-extra-gate": {
        "label": "Без дополнительного внешнего одобрения",
        "description": "После политического решения дополнительная вероятность допуска α установлена в 1; вероятность исполнения сохраняется.",
        "contested_ordinary_sole_leader_turnover": False,
        "exogenous_approval_alpha_one": True,
    },
    "both": {
        "label": "Оба изменения одновременно",
        "description": "Обычная смена и отзыв оспариваются, дополнительный внешний этап одобрения отключён: α=1.",
        "contested_ordinary_sole_leader_turnover": True,
        "exogenous_approval_alpha_one": True,
    },
}
STRESS_SCOPE_NOTE = (
    "Это отдельные повторно оптимизированные варианты допущений. Основное ядро и основная карта остаются замороженными. "
    "Используются собственные найденные финалисты, а при оспариваемой смене — отдельный сгенерированный исходник; "
    "при α=1 меняются фактически переданные константы. Эти три опыта не входят в число точек основной карты."
)
BASE_ASSUMPTIONS = (
    "В основном ядре обычная плановая смена единоличного лидера и обычный отзыв выполняются автоматически; "
    "сопротивление возврату делегированных полномочий моделируется отдельно. После политического решения "
    "сохраняется дополнительная экзогенная вероятность одобрения α."
)


def read_json(path):
    return json.loads(Path(path).read_text()) if Path(path).exists() else None


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def numeric_score(row, objective):
    if objective == "catastrophe":
        value = row.get("catastrophe", {}).get("estimate")
        return -value if finite(value) else None
    key = {"gdp": "mean_gdp", "race": "win_probability", "p5": "p5_gdp"}[objective]
    return row.get(key) if finite(row.get(key)) else None


def numerical_leader(objective_data, objective="gdp"):
    rows = objective_data.get("regimes", {})
    scored = [(numeric_score(rows.get(f, {}), objective), f) for f in FAMILIES]
    scored = [(score, f) for score, f in scored if score is not None]
    if len(scored) != 3:
        return None
    best = max(score for score, _ in scored)
    tied = [f for score, f in scored if abs(score - best) <= 1e-10 * max(1.0, abs(best))]
    return "/".join(tied)


def hybrid_confirmed(objective_data, simultaneous=False):
    differences = objective_data.get("H_minus", {})
    for other in ("D", "T"):
        interval = differences.get(other, {})
        if simultaneous:
            interval = interval.get("simultaneous", {})
        if not finite(interval.get("lower")) or interval["lower"] <= 0:
            return False
    return True


def rule_kind(rule):
    """H denotes an operational residual class, not necessarily delegation."""
    decision, a, tau, te, qr = (rule.get("decision"), rule.get("a", 0), rule.get("tau", 0),
                                rule.get("te", 0), rule.get("qr", 0))
    if decision == "leader":
        constraints = []
        if te:
            constraints.append(f"смена каждые {te} лет")
        if qr:
            constraints.append(f"отзыв при доле {qr:g}")
        return "Единоличное решение + " + ", ".join(constraints) if constraints else "Несменяемый единоличный лидер"
    if a:
        return (f"Временное делегирование: a={a:g}, срок {tau} лет" if tau else
                f"Бессрочное делегирование: a={a:g}")
    return "Голосование с правом чистки" if rule.get("purge") else (
        "Голосование с плановой сменой" if te else "Голосование без плановой смены")


def rule_details(rule):
    def value(key, empty):
        return str(rule[key]) if rule.get(key) else empty
    return (f"q={rule.get('q', '—')}; a={rule.get('a', '—')}; τ={value('tau', '∞')}; "
            f"qᵣ={value('qr', 'нет')}; чистки={'да' if rule.get('purge') else 'нет'}; "
            f"Tₑ={value('te', 'нет')}; триггер={rule.get('trigger', '—')}")


def compact_case(row, source):
    required = ("case", "config", "objectives")
    if not all(key in row for key in required):
        raise ValueError(f"Incomplete case schema in {source}")
    objectives = {}
    for objective, result in row["objectives"].items():
        if objective not in OBJECTIVES:
            continue
        for family in FAMILIES:
            data = result.get("regimes", {}).get(family)
            if not isinstance(data, dict) or not isinstance(data.get("rule"), dict):
                raise ValueError(f"Missing regime {family} in {source}/{objective}")
        item = dict(result)
        item["numerical_leader"] = numerical_leader(result, objective)
        item["hybrid_wins_pointwise"] = hybrid_confirmed(result)
        item["hybrid_wins_familywise"] = None if objective == "p5" else hybrid_confirmed(result, True)
        item["regimes"] = {family: dict(data, kind=rule_kind(data["rule"]), details=rule_details(data["rule"]))
                           for family, data in result["regimes"].items() if family in FAMILIES}
        objectives[objective] = item
    return {"id": row["case"], "config": row["config"], "objectives": objectives,
            "paths": row.get("paths", {}), "search": {
                key: row.get("search", {}).get(key) for key in
                ("searched", "catalog", "search_kind", "selection_frozen", "reference", "objective_context")},
            "source": source,
            "source_scope": "main-study",
            "provenance": {key: row.get("manifest", {}).get(key) for key in
                           ("source_sha256", "assumption_stress", "closure_changes", "actual_constants")}}


def sensitivity_notice(baseline, ablations):
    if baseline is None:
        return None
    base = baseline.get("objectives", {}).get("gdp", {})
    base_leader = numerical_leader(base)
    changed = []
    for case in ablations:
        if case["id"] not in ("control-only", "decision-only"):
            continue
        alternative = case["objectives"].get("gdp", {})
        leader = numerical_leader(alternative)
        if leader and base_leader and (leader != base_leader or hybrid_confirmed(alternative) != hybrid_confirmed(base)):
            changed.append(f"вес {case['config'].get('control_weight', '—')}: {leader}")
    if not changed:
        return None
    return ("Результат чувствителен к определению влияния: изменение веса контроля ресурсов меняет "
            f"численного лидера или подтверждение преимущества H. Базовый лидер: {base_leader}; " + "; ".join(changed) + ".")


def hybrid_verdict(result):
    if hybrid_confirmed(result):
        return "H превосходит оба полюса"
    if any(finite(result.get("H_minus", {}).get(f, {}).get("upper")) and
           result["H_minus"][f]["upper"] < 0 for f in ("D", "T")):
        return "H уступает хотя бы одному полюсу"
    return "превосходство H не подтверждено"


def stress_comparison(baseline, case):
    """Compare statements from separate experiments, not paired effect sizes."""
    if baseline is None:
        return {"available": False, "reason": "Нет базового результата для сравнения."}
    if case.get("provenance_checks", {}).get("same_frozen_kernel") is False:
        return {"available": False, "reason": "Хеш исходного замороженного ядра отличается от базового опыта."}
    results = {}
    for objective in OBJECTIVES:
        base = baseline.get("objectives", {}).get(objective)
        alternative = case.get("objectives", {}).get(objective)
        if not base or not alternative:
            continue
        results[objective] = {
            "baseline_verdict": hybrid_verdict(base), "variant_verdict": hybrid_verdict(alternative),
            "baseline_hybrid_confirmed": hybrid_confirmed(base),
            "variant_hybrid_confirmed": hybrid_confirmed(alternative),
            "hybrid_confirmation_changed": hybrid_confirmed(base) != hybrid_confirmed(alternative),
            "baseline_leader": numerical_leader(base, objective),
            "variant_leader": numerical_leader(alternative, objective),
            "numerical_leader_changed": numerical_leader(base, objective) != numerical_leader(alternative, objective),
        }
    return {"available": bool(results), "objectives": results}


def load_assumption_stress(folder, baseline):
    rows, sources, warnings = [], [], []
    for label, expected in STRESS_VARIANTS.items():
        path = folder / label / "result.json"
        if not path.exists():
            continue
        source = f"benchmarks/v10/assumption-stress/{label}/result.json"
        row = compact_case(read_json(path), source)
        if row["id"] != label:
            raise ValueError(f"Stress variant ID does not match its directory: {path}")
        provenance = row["provenance"]
        declared = provenance.get("closure_changes") or {}
        source_hashes = provenance.get("source_sha256") or {}
        original_hash = source_hashes.get("versions/v10/kernel.cpp")
        base_hash = ((baseline or {}).get("provenance", {}).get("source_sha256") or {}).get("versions/v10/kernel.cpp")
        actual = provenance.get("actual_constants")
        checks = {
            "declared_variant_matches": provenance.get("assumption_stress") == label,
            "declared_changes_match": all(declared.get(key) is expected[key] for key in
                ("contested_ordinary_sole_leader_turnover", "exogenous_approval_alpha_one")),
            "driver_source_recorded": bool(source_hashes.get("scripts/v10_assumption_stress.py")),
            "separate_generated_kernel_recorded": bool(source_hashes.get("generated_contested_kernel"))
                if expected["contested_ordinary_sole_leader_turnover"] else True,
            "actual_alpha_is_one": isinstance(actual, list) and len(actual) >= 25 and
                all(finite(value) and value == 1 for value in actual[19:25])
                if expected["exogenous_approval_alpha_one"] else True,
            "same_frozen_kernel": original_hash == base_hash if original_hash and base_hash else None,
        }
        if any(value is False for value in checks.values()):
            warnings.append(f"Манифест {label} не подтверждает все заявленные изменения или связь с базовым ядром; происхождение требует проверки.")
        row.update(source_scope="assumption-stress", label=expected["label"], description=expected["description"],
                   provenance_checks=checks, provenance_verified=all(value is True for value in checks.values()))
        row["comparison_with_baseline"] = stress_comparison(baseline, row)
        rows.append(row)
        sources.append({"path": source, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "scope": "assumption-stress"})
    missing = [label for label in STRESS_VARIANTS if not any(row["id"] == label for row in rows)]
    if missing:
        warnings.append("Проверки автоматической обычной смены власти/отзыва и дополнительного допуска α ещё неполны: " + ", ".join(missing) + ".")
    changes = []
    for row in rows:
        if not row["provenance_verified"]:
            continue
        change = row["comparison_with_baseline"].get("objectives", {}).get("gdp", {})
        if change.get("hybrid_confirmation_changed") or change.get("numerical_leader_changed"):
            changes.append(f"{row['label']}: {change['baseline_verdict']} → {change['variant_verdict']}; "
                           f"численный лидер {change['baseline_leader']} → {change['variant_leader']}")
    notice = ("Вывод по среднему ВВП зависит от допущений об обычной смене власти/отзыве и дополнительном одобрении α. "
              + " ".join(changes) + ". Это отдельные опыты с повторным поиском правил.") if changes else None
    return {"cases": rows, "missing_variants": missing, "warnings": warnings, "notice": notice,
            "expected_variants": list(STRESS_VARIANTS), "scope_note": STRESS_SCOPE_NOTE,
            "base_assumptions": BASE_ASSUMPTIONS,
            "complete": not missing and all(row["provenance_verified"] for row in rows), "sources": sources}


def crossing_evidence(raw, expected_model, expected_selection_sha256=None):
    """Derive first losses from simultaneous intervals, not a visual crossing.

    A negative first observation is not evidence that an earlier advantage
    was reversed.  Both reports use this same conservative reading.
    """
    if raw.get("schema") != "v10-course-crossings-v1" or raw.get("model") != expected_model:
        raise ValueError("Неверная спецификация проверки поворотов")
    if expected_selection_sha256 and raw.get("frozen_selection_sha256") != expected_selection_sha256:
        raise ValueError("Проверка поворотов относится к другим замороженным правилам")
    rows = []
    for schedule in raw.get("rows", []):
        boundaries = sorted(schedule.get("boundaries", []), key=lambda r: r["turn"])
        if not boundaries:
            raise ValueError("Отсутствуют интервалы на границах курсов")
        if [b["turn"] for b in boundaries] != list(range(schedule["turns"]+1)):
            raise ValueError("Отсутствует часть запланированных границ курсов")
        family_size = schedule.get("simultaneous_family_size")
        if not isinstance(family_size, int) or family_size < 34:
            raise ValueError("Не подтверждена поправка на все 34 сравнения поворотов")
        for label in ("T-D", "T-H"):
            values = []
            for boundary in boundaries:
                interval = boundary.get("comparisons", {}).get(label, {}).get("simultaneous", {})
                if not all(finite(interval.get(k)) for k in ("estimate", "lower", "upper")) or interval["lower"] > interval["upper"]:
                    raise ValueError("Неполный одновременный интервал поворота")
                if interval.get("family_size") != family_size:
                    raise ValueError("Размер семейства интервальной оценки не совпадает")
                values.append((boundary, interval))
            first = next(((b, ci) for b, ci in values if ci["upper"] < 0), None)
            earlier = next(((b, ci) for b, ci in values if first and b["turn"] < first[0]["turn"] and ci["lower"] > 0), None)
            conclusion = ("Подтверждена смена преимущества в этом расписании" if earlier else
                          "Проигрыш без подтверждённого прежнего преимущества" if first else
                          "Подтверждённого проигрыша в этом расписании нет")
            rows.append(dict(turns=schedule["turns"], comparison=label,
                first_loss_turn=first[0]["turn"] if first else None,
                first_loss_year=first[0]["year"] if first else None,
                first_loss_interval=first[1] if first else None,
                confirmed_earlier_advantage=bool(earlier),
                earlier_advantage_turn=earlier[0]["turn"] if earlier else None,
                conclusion=conclusion, family_size=family_size,
                final_interval=values[-1][1]))
    if sorted(r["turns"] for r in rows) != [5, 5, 10, 10]:
        raise ValueError("Ожидались полные расписания с пятью и десятью поворотами")
    reversals = sum(r["confirmed_earlier_advantage"] for r in rows)
    return dict(model=expected_model, paths=raw.get("paths"), rows=rows,
                frozen_selection_sha256=raw.get("frozen_selection_sha256"),
                summary=f"Парная проверка первого поворота завершена: {raw.get('paths', '—')} траекторий, "
                f"34 одновременных сравнения. Подтверждённых смен прежнего преимущества: {reversals} из 4 парных расписаний. "
                "Первый проигрыш и потеря ранее доказанного преимущества различаются; универсальный критический номер поворота не установлен.")


def crossing_markdown(evidence):
    if not evidence or not evidence.get("rows"):
        return []
    lines = ["", "| Смен курса | Сравнение | Первый подтверждённый проигрыш T | Преимущество перед первым проигрышем | Одновременный интервал в момент проигрыша | Вывод |",
             "|---|---|---|---|---|---|"]
    for row in evidence["rows"]:
        turn = row["first_loss_turn"]
        moment = ("не наблюдался" if turn is None else
                  f"до первого поворота, год {row['first_loss_year']}" if turn == 0 else
                  f"после поворота {turn}, год {row['first_loss_year']}")
        earlier = "не применимо" if turn is None else "да" if row['confirmed_earlier_advantage'] else "нет"
        lines.append(f"| {row['turns']} | {row['comparison']} | {moment} | {earlier} | "
                     f"{interval_text(row['first_loss_interval']) if row['first_loss_interval'] else 'не применимо'} | {row['conclusion']} |")
    lines += ["", "Наблюдения сделаны в последний год каждого курса. Нулевой номер означает исходный курс до первой смены. "
              "Интервалы относятся к двум заданным расписаниям и заранее замороженным правилам.", ""]
    return lines


def load_supporting_checks(v10_root, repo_url, overrides=None):
    """Keep independent validation artifacts outside the main result grid."""
    overrides = overrides or {}
    definitions = {
        "duels_baseline": ("Базовая дуэль D/T/H", ("duels-baseline/summary.json", "duels/baseline/summary.json")),
        "duels_map": ("Дуэли по карте условий", ("duels-map/summary.json", "duels/map/summary.json")),
        "regime_bridge": ("Перенос исполнения в сценарий догоняющего", ("russia/regime-bridge.json",)),
        "legacy": ("Исторический контроль v9", ("legacy-control/summary.json", "legacy/summary.json")),
        "numerics": ("Численная проверка двух NumPy", ("numerics/report.json",)),
        "turn_crossings": ("Парная проверка первого проигрыша после смен курса", ("turn-crossings/summary.json",)),
    }
    checks = {}
    for key, (label, candidates) in definitions.items():
        explicit = overrides.get(key)
        paths = [Path(explicit)] if explicit else [v10_root / candidate for candidate in candidates]
        path = next((path for path in paths if path.is_file()), None)
        expected = f"benchmarks/v10/{candidates[0]}"
        if path is None:
            checks[key] = {"label": label, "available": False, "status": "pending",
                           "summary": "Результат ещё не загружен.", "source": expected,
                           "url": f"{repo_url}/blob/main/{expected}"}
            continue
        raw = read_json(path)
        try:
            source = "benchmarks/v10/" + path.relative_to(v10_root).as_posix()
        except ValueError:
            source = expected
        item = {"label": label, "available": True, "source": source,
                "url": f"{repo_url}/blob/main/{source}", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        if key.startswith("duels_"):
            rows = raw.get("cases", [])
            completed = raw.get("completed_cases", len(rows))
            planned = raw.get("planned_cases")
            item.update(status="reported" if planned is not None and completed == planned else "partial",
                        completed_cases=completed, planned_cases=planned, cases=rows,
                        pointwise_profitable_deviations=sum(row.get("pointwise_profitable_deviations", 0) for row in rows),
                        familywise_profitable_deviations=sum(row.get("familywise_profitable_deviations", 0) for row in rows),
                        family_size=raw.get("family_size"), scope=raw.get("scope"),
                        summary=f"Загружено {completed}" + (f" из {planned}" if planned is not None else "") +
                        " дуэлей. Эмпирическая матрица трёх стратегий не доказывает глобальное равновесие.")
        elif key == "regime_bridge":
            item.update(status="reported", rows=raw.get("rows", []), scope=raw.get("scope"),
                        denominator_warning=raw.get("denominator_warning"),
                        regime_comparisons=raw.get("regime_comparisons", []),
                        summary=f"{len(raw.get('rows', []))} сценариев переноса. Это отдельная модель с другим знаменателем W, без калибровки реальных стран.")
        elif key == "turn_crossings":
            selection = v10_root / "study/cases/l0.25-b1-s0.15-h12/selection.json"
            selected_hash = hashlib.sha256(selection.read_bytes()).hexdigest() if selection.exists() else None
            try:
                evidence = crossing_evidence(raw, "initial", selected_hash)
                item.update(status="reported", **evidence)
            except (ValueError, KeyError, TypeError) as error:
                item.update(status="failed_or_incomplete", summary=str(error), rows=[])
        elif key == "legacy":
            rows = raw.get("results", [])
            matches = sum(row.get("verdict") == "bitwise_match" for row in rows)
            full = sum(row.get("full_replay") is True for row in rows)
            item.update(status="reported" if rows else "partial", results=rows,
                        summary=f"Побитовое совпадение: {matches}/{len(rows)}; полный повтор архивных траекторий: {full}/{len(rows)}. "
                                "Сведение v10 к v9 этим не доказано.")
        else:
            item.update(status="passed" if raw.get("passed") is True else "failed_or_incomplete",
                        passed=raw.get("passed") is True, actual_numpy=raw.get("actual_numpy", []),
                        failed_gates=raw.get("failed_gates", []), gates=raw.get("gates", {}),
                        comparisons=raw.get("comparisons", {}), native_inputs=raw.get("native_inputs", {}),
                        summary=("Проверка пройдена." if raw.get("passed") is True else "Проверка не пройдена или не завершена.") +
                        " Фактические NumPy: " + (", ".join(raw.get("actual_numpy", [])) or "не указаны") + ".")
        checks[key] = item
    return checks


def load_dataset(study, repo_url, math_doc, stress_root=None, supporting_paths=None):
    study = Path(study)
    manifest = read_json(study / "manifest.json") or {}
    summary = read_json(study / "summary.json") or {}
    sources = []
    cases, ablations = [], []
    for category, dest in (("cases", cases), ("ablations", ablations)):
        for path in sorted((study / category).glob("*/result.json")):
            source = f"benchmarks/v10/study/{category}/{path.parent.name}/result.json"
            dest.append(compact_case(read_json(path), source))
            sources.append({"path": source, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
    baseline = next((case for case in cases if case["id"] == "l0.25-b1-s0.15-h12"), None)
    if baseline is None:
        baseline = next((case for case in cases if case["search"].get("searched") == case["search"].get("catalog")
                         and case["search"].get("catalog") is not None), None)
    expected = len(manifest["grid"]) if isinstance(manifest.get("grid"), list) else None
    warnings = []
    if not cases:
        warnings.append("Результаты расчётов пока отсутствуют. Числа и победители не подставлены.")
    elif expected is not None and len(cases) != expected:
        warnings.append(f"Карта неполная: загружено {len(cases)} из {expected} предусмотренных точек.")
    if summary and summary.get("cells") != len(cases):
        warnings.append("summary.json расходится с числом файлов результатов; использованы непосредственно cases/*/result.json.")
    sensitivity = sensitivity_notice(baseline, ablations)
    stresses = load_assumption_stress(Path(stress_root) if stress_root else study.parent / "assumption-stress", baseline)
    supporting = load_supporting_checks(study.parent, repo_url, supporting_paths)
    warnings.extend(stresses["warnings"])
    sources.extend(stresses["sources"])
    if not all(any(a["id"] == key for a in ablations) for key in ("control-only", "decision-only")):
        warnings.append("Полная проверка чувствительности к весу контроля ресурсов ещё не загружена.")
    result = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "specification_scope": "initial-v10-specification",
        "scope": "Расчёты исходной спецификации v10. Одна страна выбирает режим против двух фиксированных соперников; начальные экономики одинаковы.",
        "caveat": "D, T и H — операциональные классы правил. Они не измеряют гражданские права и не прогнозируют реальные страны.",
        "search_note": "Полный конечный каталог перебирается только в базовом сценарии. Карта использует эвристический поиск; результаты — лучшие найденные правила, без доказательства глобального оптимума.",
        "statistics_note": "Финалисты фиксируются на search/validation до финальной выборки. Победа H требует положительной нижней границы обоих парных интервалов H−D и H−T. Отдельно показана поправка Bonferroni для всей карты; интервалы P5 только поточечные.",
        "completed_cells": len(cases), "expected_cells": expected,
        "baseline_id": baseline["id"] if baseline else None,
        "sensitivity_notice": sensitivity, "assumption_stress_notice": stresses["notice"],
        "prominent_notices": [notice for notice in (sensitivity, stresses["notice"]) if notice],
        "warnings": warnings, "manifest": manifest,
        "cases": cases, "ablations": ablations,
        "assumption_stress": {key: value for key, value in stresses.items() if key not in ("sources", "warnings")},
        "supporting_checks": supporting,
        "fixed_turn_crossing_status": supporting["turn_crossings"]["summary"] if supporting["turn_crossings"]["available"] else "Парное установление первого поворота, после которого T проигрывает D, ещё не представлено. Визуальное пересечение средних не заменяет такой проверки.",
        "turn_crossings": supporting["turn_crossings"],
        "turns": read_json(study / "fixed-turns.json"),
        "purges": read_json(study / "purge-costs.json"),
        "sources": sources,
        "links": {
            "repository": repo_url,
            "math": f"{repo_url}/blob/main/{math_doc}",
            "report": f"{repo_url}/blob/main/docs/v10-results.md",
            "russia": f"{repo_url}/blob/main/docs/v10-russia.md",
            "raw": f"{repo_url}/tree/main/benchmarks/v10/study",
            "assumption_stress": f"{repo_url}/tree/main/benchmarks/v10/assumption-stress",
            "duels": f"{repo_url}/blob/main/docs/v10-duels.md",
            "archive": "../",
        },
        "figures": [],
    }
    return result


def fmt(value, digits=3):
    return f"{value:.{digits}f}" if finite(value) else "—"


def pct(value, digits=1):
    return f"{100 * value:.{digits}f}%" if finite(value) else "—"


def interval_text(interval, probability=False):
    multiplier = 100 if probability else 1
    unit = " п. п." if probability else " ед."
    if not all(finite(interval.get(k)) for k in ("estimate", "lower", "upper")):
        return "нет интервала"
    return (f"{interval['estimate'] * multiplier:+.3f} [{interval['lower'] * multiplier:+.3f}; "
            f"{interval['upper'] * multiplier:+.3f}]{unit}")


def render_markdown(data):
    baseline = next((case for case in data["cases"] if case["id"] == data["baseline_id"]), None)
    lines = []
    notices = data.get("prominent_notices", [data["sensitivity_notice"]] if data["sensitivity_notice"] else [])
    for notice in notices:
        lines += ["**" + notice + "**", ""]
    lines += ["# AI Race v10: результаты исходной спецификации", "", data["scope"], "", data["caveat"], "",
              "> **Условия основного расчёта.** " + BASE_ASSUMPTIONS, ""]
    for warning in data["warnings"]:
        lines += ["> " + warning, ""]
    lines += [data["search_note"], "", data["statistics_note"], "",
              "## Базовый сценарий и три класса правил", ""]
    if baseline:
        cfg = baseline["config"]
        lines += [f"λ={cfg.get('course_rate')}; β={cfg.get('beta')}; σ={cfg.get('sigma')}; "
                  f"окно оценки {cfg.get('horizon')} лет; моделирование {cfg.get('years')} лет. "
                  f"Траектории: поиск {baseline['paths'].get('search', '—')}, проверка "
                  f"{baseline['paths'].get('validation', '—')}, финал {baseline['paths'].get('final', '—')}.", "",
                  "Первая цель — ожидаемый конечный ВВП. Численный лидер в таблице не заменяет доверительный интервал.", "",
                  "| Класс | Средний ВВП | Рост к старту | P5 ВВП | W | Захват | Найденное правило |",
                  "|---|---:|---:|---:|---:|---:|---|"]
        base_objective = baseline["objectives"].get("gdp", {})
        for family, row in base_objective.get("regimes", {}).items():
            lines.append(f"| {family} | {fmt(row.get('mean_gdp'))} | {fmt(row.get('growth'))}× | "
                         f"{fmt(row.get('p5_gdp'))} | {fmt(row.get('W'))} | {pct(row.get('capture'))} | {row['kind']} |")
        lines += ["", "### Что именно означает найденный H", ""]
        h = base_objective.get("regimes", {}).get("H", {})
        if h:
            lines += ["**" + h["kind"] + ".** " + h["details"] + ".", ""]
            if h["rule"].get("decision") == "leader":
                lines += ["Это режим единоличного решения с указанными ограничениями срока или отзыва. "
                          "Его преимущество само по себе не подтверждает гипотезу временного делегирования.", ""]
        lines += ["### Все цели оптимизированы отдельно", "",
                  "| Цель | Численный лидер среди финалистов | H против D: оценка и 95% ДИ | H против T: оценка и 95% ДИ | H лучше обоих |",
                  "|---|---|---|---|---|"]
        for objective in OBJECTIVES:
            row = baseline["objectives"].get(objective)
            if not row:
                continue
            yes = "да" if row["hybrid_wins_pointwise"] else "не подтверждено"
            lines.append(f"| {TITLES[objective]} | {row['numerical_leader'] or '—'} | "
                         f"{interval_text(row.get('H_minus', {}).get('D', {}), objective in ('race', 'catastrophe'))} | "
                         f"{interval_text(row.get('H_minus', {}).get('T', {}), objective in ('race', 'catastrophe'))} | {yes} |")
        lines += ["", "В строке катастрофы положительная разница означает меньший риск у H: P(катастрофа у соперника) − P(катастрофа у H). "
                  "P5 — нижний перцентиль распределения выпуска, а не доверительная граница среднего. "
                  "Для каждой цели используются собственные финалисты.", "",
                  "### Параметры всех финалистов", ""]
        for objective in OBJECTIVES:
            row = baseline["objectives"].get(objective, {})
            for family, regime in row.get("regimes", {}).items():
                lines.append(f"- **{TITLES[objective]}, {family}, ID {regime.get('id', '—')}:** {regime['details']}.")
        lines += [""]
    else:
        lines += ["Базовый завершённый результат ещё не найден. Числа не восстановлены из старых версий.", ""]
    observed = len(data["cases"])
    pointwise = sum(hybrid_confirmed(c["objectives"].get("gdp", {})) for c in data["cases"])
    familywise = sum(hybrid_confirmed(c["objectives"].get("gdp", {}), True) for c in data["cases"])
    lines += ["## Карта условий", "",
              f"Загружено **{observed}** точек" + (f" из **{data['expected_cells']}** предусмотренных." if data["expected_cells"] is not None else "."), ""]
    if observed:
        lines += [f"По среднему ВВП H превосходит оба полюса с положительными поточечными границами в "
                  f"**{pointwise}/{observed}** точках ({100 * pointwise / observed:.1f}%). "
                  f"После поправки Bonferroni: **{familywise}/{observed}** ({100 * familywise / observed:.1f}%).", "",
                  "Знаменатель — только загруженные точки. Доля не является вероятностью встретить такой режим в реальном мире. "
                  "Цвет карты показывает наибольшую финальную оценку среди заранее выбранных финалистов; «*» обозначает поточечное подтверждение H, «**» — подтверждение с поправкой на карту.", ""]
    lines += ["## Серия из пяти и десяти перестроек", ""]
    lines += ["> " + data.get("fixed_turn_crossing_status", "Парная оценка первого пересечения T/D ещё не представлена."), ""]
    lines += crossing_markdown(data.get("turn_crossings"))
    turns = data.get("turns")
    if turns:
        lines += ["В этих опытах правила зафиксированы по базовому поиску и повторно не подбираются.", "",
                  "| Повороты | Класс | Средний ВВП | W | Захват | Цензурированные лаги | RMST лага |",
                  "|---:|---|---:|---:|---:|---:|---:|"]
        for row in turns.get("rows", []):
            if row.get("family") not in FAMILIES:
                continue
            lag = row.get("lag", {})
            lines.append(f"| {row['turns']} | {row['family']} | {fmt(row.get('mean_gdp'))} | {fmt(row.get('W'))} | "
                         f"{pct(row.get('capture'))} | {lag.get('censored', '—')}/{lag.get('n', '—')} | "
                         f"{fmt(lag.get('rmst'))} лет, до {fmt(lag.get('horizon_used'), 1)} |")
        lines += ["", "Незавершённые перестройки цензурируются при новой смене курса или завершении наблюдения. "
                  "RMST — ограниченное среднее время до завершения 80% перестройки на явно указанном доступном горизонте. "
                  "Для разных горизонтов RMST нельзя напрямую ранжировать режимы.", ""]
    else:
        lines += ["Файл серии перестроек пока отсутствует.", ""]
    lines += ["## Когда право на чистку окупается", ""]
    purges = data.get("purges")
    if purges:
        rows = purges.get("rows", [])
        positive = sum(row.get("paired_gdp", {}).get("lower", -math.inf) > 0 for row in rows)
        negative = sum(row.get("paired_gdp", {}).get("upper", math.inf) < 0 for row in rows)
        lines += [f"В парном сравнении одного и того же постоянного единоличного режима с доступной чисткой и без неё "
                  f"положительная граница выигрыша получена в {positive}/{len(rows)} сценариях; "
                  f"отрицательная верхняя граница — в {negative}/{len(rows)}. Интервалы в этом отдельном опыте поточечные.", "",
                  "| m | Потеря выпуска χ | Потеря компетентности ξ | Чисток за траекторию | Δ ВВП и 95% ДИ |",
                  "|---:|---:|---:|---:|---|"]
        for row in rows:
            lines.append(f"| {row.get('m')} | {pct(row.get('chi'))} | {pct(row.get('xi'))} | "
                         f"{fmt(row.get('with_purge', {}).get('purges'))} | {interval_text(row.get('paired_gdp', {}))} |")
        lines += [""]
    else:
        lines += ["Файл сетки цены чисток пока отсутствует.", ""]
    lines += ["## Чувствительность к допущениям", "",
              "| Контрольный опыт | Численный лидер по ВВП | H − D, 95% ДИ | H − T, 95% ДИ |",
              "|---|---|---|---|"]
    for case in data["ablations"]:
        row = case["objectives"].get("gdp", {})
        lines.append(f"| {case['id']} | {row.get('numerical_leader', '—')} | "
                     f"{interval_text(row.get('H_minus', {}).get('D', {}))} | {interval_text(row.get('H_minus', {}).get('T', {}))} |")
    if not data["ablations"]:
        lines.append("| Данные ещё не загружены | — | — | — |")
    lines += ["", "### Обычная смена власти, отзыв и дополнительное одобрение α", "", BASE_ASSUMPTIONS, "", STRESS_SCOPE_NOTE, "",
              "Интервалы ниже поточечные. Изменение подтверждения H не обязательно означает доказанную победу другого класса: "
              "неопределённый результат отделён от отрицательного интервала. Поправки разных семейств тестов не объединяются.", "",
              "| Вариант допущений | Вердикт H по ВВП | Численный лидер | H − D, 95% ДИ | H − T, 95% ДИ | Происхождение |",
              "|---|---|---|---|---|---|"]
    stress_data = data.get("assumption_stress", {})
    stress_cases = {case["id"]: case for case in stress_data.get("cases", [])}
    for label, definition in STRESS_VARIANTS.items():
        case = stress_cases.get(label)
        if case is None:
            lines.append(f"| {definition['label']} | Результат ещё не загружен | — | — | — | — |")
            continue
        row = case["objectives"].get("gdp", {})
        verified = "манифест проверен" if case.get("provenance_verified") else "требуется проверка манифеста"
        lines.append(f"| {definition['label']} | {hybrid_verdict(row)} | {row.get('numerical_leader', '—')} | "
                     f"{interval_text(row.get('H_minus', {}).get('D', {}))} | "
                     f"{interval_text(row.get('H_minus', {}).get('T', {}))} | {verified} |")
    for case in stress_cases.values():
        h = case["objectives"].get("gdp", {}).get("regimes", {}).get("H", {})
        generated = (case.get("provenance", {}).get("source_sha256") or {}).get("generated_contested_kernel")
        lines += ["", f"**{case['label']}.** {case['description']} "
                  f"Найденный H: {h.get('kind', 'не указан')}. "
                  f"[Результат и исходники](../{case['source']}); финальных траекторий: {case['paths'].get('final', '—')}. "
                  + (f"SHA-256 отдельного ядра: `{generated}`." if generated else "Числа основного ядра не перезаписываются.")]
    lines += ["", "## Независимые проверки и связанные расчёты", "",
              "| Проверка | Статус | Что известно | Источник |",
              "|---|---|---|---|"]
    checks = data.get("supporting_checks", {})
    for item in checks.values():
        status = {"pending": "ожидается", "partial": "частично", "reported": "результат загружен",
                  "passed": "пройдена", "failed_or_incomplete": "не пройдена / не завершена"}.get(item["status"], item["status"])
        lines.append(f"| {item['label']} | {status} | {item['summary']} | [JSON](../{item['source']}) |")
    duel = checks.get("duels_baseline", {})
    if duel.get("available"):
        lines += ["", f"Базовая дуэль: {duel.get('pointwise_profitable_deviations', '—')} выгодных отклонений "
                  f"по поточечным интервалам, {duel.get('familywise_profitable_deviations', '—')} после поправки. "
                  "Это отклонения в проверенном наборе; отсутствие найденного отклонения не доказывает глобальное равновесие.", ""]
        for case in duel.get("cases", []):
            matrix = case.get("matrices", {}).get("gdp", {})
            first, second = matrix.get("player0_utility"), matrix.get("player1_utility")
            if first and second:
                lines += ["Матрица ожидаемого ВВП: в ячейке выпуск первого / второго игрока.", "",
                          "| Первый / второй | D | T | H |", "|---|---:|---:|---:|"]
                for i, family in enumerate(FAMILIES):
                    lines.append("| " + family + " | " + " | ".join(f"{fmt(first[i][j])} / {fmt(second[i][j])}" for j in range(3)) + " |")
                lines += [""]
    duel_map = checks.get("duels_map", {})
    if duel_map.get("available"):
        scopes = sorted({case.get("stage_scope", {}).get("deviation_candidate_class", "не указан") for case in duel_map.get("cases", [])})
        lines += ["", "Карта дуэлей. Область поиска отклонений: " + ", ".join(scopes) + ". "
                  f"Выгодных отклонений: {duel_map.get('pointwise_profitable_deviations', '—')} поточечных, "
                  f"{duel_map.get('familywise_profitable_deviations', '—')} с поправкой. "
                  "Если область равна `three_frozen_strategies`, проверены только переключения внутри D/T/H, без расширенного перебора θ.", ""]
    bridge = checks.get("regime_bridge", {})
    if bridge.get("available"):
        lines += ["", "### Отдельный сценарий догоняющего: перенос исполнения", "",
                  "Исполнение из политического прогона переносится как условный множитель в другую модель с ограничениями "
                  "бюджета, чипов и электричества. Знаменатель W меняется; это не единый калиброванный макроэкономический прогноз.", "",
                  "| Окно элит | Режим | Стратегия | Условная вероятность победы [95% ДИ] | Траекторий |",
                  "|---:|---|---|---|---:|"]
        for row in bridge.get("rows", []):
            bounds = row.get("ci95") or []
            interval = f" [{pct(bounds[0], 2)}; {pct(bounds[1], 2)}]" if len(bounds) == 2 else " [нет интервала]"
            lines.append(f"| {row.get('horizon', '—')} | {row.get('regime', '—')} | "
                         f"{'концентрация' if row.get('focus') else 'распределение'} | "
                         f"{pct(row.get('probability'), 2)}{interval} | {row.get('n', '—')} |")
        lines += [""]
    legacy = checks.get("legacy", {})
    if legacy.get("available"):
        lines += ["", "### Исторический контроль v9", "",
                  "| Опыт | Архивный выигрыш | Повторный выигрыш | Полный повтор | Совпадение |",
                  "|---|---:|---:|---|---|"]
        for row in legacy.get("results", []):
            case = row.get("case", {})
            case_id = case.get("id", "—") if isinstance(case, dict) else str(case)
            lines.append(f"| {case_id} | {fmt(row.get('archive_full_comparison', {}).get('gain_percent'))}% | "
                         f"{fmt(row.get('replayed_comparison', {}).get('gain_percent'))}% | "
                         f"{'да' if row.get('full_replay') else 'нет'} | {row.get('verdict', 'не указан')} |")
        lines += ["", "Изменение среды и дрейф чисел показываются явно. Этот повтор не является доказательством сведения v10 к v9.", ""]
    numerics = checks.get("numerics", {})
    if numerics.get("available"):
        lines += ["", "### Два окружения NumPy", "", numerics["summary"], "",
                  "Главная проверка — независимо построенные входы NumPy и полные траектории; общий замороженный вход служит диагностикой. "
                  "Побайтовые различия входов, точность решений и экономических исходов записаны отдельно.", ""]
        if numerics.get("failed_gates"):
            lines += ["Невыполненные условия: " + ", ".join(numerics["failed_gates"]) + ".", ""]
    lines += ["", "## Рисунки", ""]
    for name in data["figures"]:
        lines += [f"![{name}](figures/v10/{name}.png)", ""]
    if not data["figures"]:
        lines += ["Рисунки не построены: нет достаточных исходных данных или выбран --skip-figures.", ""]
    lines += ["## Проверяемость и границы вывода", "",
              "1. Это конечный перебор институциональных правил с ограниченным прогнозом действий. Полная динамическая игра по Беллману не решена.",
              "2. Основное сравнение — ответ одной страны на два фиксированных эталонных режима. Оно не является равновесием свободного выбора всех стран; дуэли и отклонения проверяются отдельно.",
              "3. Вероятности условны относительно параметров, стартовых ресурсов и генератора шоков. Реальные W США и Китая этим опытом не измерены.",
              "4. H включает и временное делегирование, и единоличное решение со сменой, и другие сочетания. Победа H не доказывает конкретный вариант из статьи.",
              "5. Старые результаты v9 сохранены. Повторение исторического кода проверяет происхождение прежних чисел, но не доказывает, что v10 сводится к v9 занулением новых параметров.", "",
              "Воспроизведение отчёта после расчётов:", "", "```bash",
              "python scripts/render_v10_results.py --study benchmarks/v10/study --repo-root .",
              "```", "",
              f"Источники: [математическая спецификация]({data['links']['math']}), [условия для России](v10-russia.md), "
              "[исходные результаты](../benchmarks/v10/study/), [код расчёта](../scripts/run_v10_study.py). "
              "Параметры, независимые seeds, число траекторий и SHA-256 исходников находятся в manifest/protocol/result JSON каждого опыта.", ""]
    return "\n".join(lines)


def render_figures(data, study, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap, TwoSlopeNorm
    from matplotlib.patches import Patch
    destination.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.spines.top": False,
                         "axes.spines.right": False, "svg.fonttype": "none"})
    names = []

    def save(fig, name):
        fig.savefig(destination / f"{name}.png", dpi=180, bbox_inches="tight")
        fig.savefig(destination / f"{name}.svg", bbox_inches="tight")
        plt.close(fig)
        names.append(name)

    if data["cases"]:
        horizons = sorted({c["config"]["horizon"] for c in data["cases"]})
        sigmas = sorted({c["config"]["sigma"] for c in data["cases"]})
        lambdas = sorted({c["config"]["course_rate"] for c in data["cases"]})
        betas = sorted({c["config"]["beta"] for c in data["cases"]})
        fig, axes = plt.subplots(len(sigmas), len(horizons), figsize=(4 * len(horizons), 3.2 * len(sigmas)), squeeze=False)
        for si, sigma in enumerate(sigmas):
            for hi, horizon in enumerate(horizons):
                ax = axes[si, hi]
                matrix = np.full((len(betas), len(lambdas)), np.nan)
                for case in data["cases"]:
                    cfg = case["config"]
                    if cfg["sigma"] != sigma or cfg["horizon"] != horizon:
                        continue
                    row = case["objectives"].get("gdp", {})
                    leader = row.get("numerical_leader")
                    b, l = betas.index(cfg["beta"]), lambdas.index(cfg["course_rate"])
                    matrix[b, l] = FAMILIES.index(leader) if leader in FAMILIES else 3
                    marker = "**" if row.get("hybrid_wins_familywise") else "*" if row.get("hybrid_wins_pointwise") else ""
                    ax.text(l, b, (leader or "—") + marker, ha="center", va="center", color="white" if leader in FAMILIES else "#222", fontweight="bold")
                ax.imshow(matrix, origin="lower", aspect="auto", vmin=-.5, vmax=3.5,
                          cmap=ListedColormap([COLORS[f] for f in FAMILIES] + ["#dddddd"]))
                for b in range(len(betas)):
                    for l in range(len(lambdas)):
                        if np.isnan(matrix[b, l]):
                            ax.text(l, b, "—", ha="center", va="center", color="#666")
                ax.set(xticks=range(len(lambdas)), xticklabels=[f"{x:g}" for x in lambdas],
                       yticks=range(len(betas)), yticklabels=[f"{x:g}" for x in betas],
                       xlabel="Интенсивность смены курса λ", ylabel="Сила саботажа β",
                       title=f"Окно {horizon} лет; σ={sigma:g}")
        fig.suptitle("Наибольший средний ВВП среди заранее выбранных финалистов\n* H превосходит оба полюса по парным ДИ; ** с поправкой на всю карту", y=1.02)
        fig.legend(handles=[Patch(color=COLORS[f], label=f) for f in FAMILIES], loc="lower center", ncol=3, bbox_to_anchor=(.5, -.03))
        fig.tight_layout()
        save(fig, "regime-map-gdp")
    baseline = next((case for case in data["cases"] if case["id"] == data["baseline_id"]), None)
    if baseline:
        path = study / "cases" / baseline["id"] / "final-paths.npz"
        if path.exists():
            with np.load(path, allow_pickle=False) as raw:
                ids = raw["ids"].tolist()
                metrics = raw["metrics"].tolist()
                values = raw["focal"]
                fig, ax = plt.subplots(figsize=(7.8, 4.5))
                for f, row in baseline["objectives"]["gdp"]["regimes"].items():
                    x = np.sort(values[ids.index(row["id"]), :, metrics.index("gdp")])
                    ax.step(x, np.arange(1, len(x) + 1) / len(x), where="post", color=COLORS[f], label=f)
                    ax.scatter([np.quantile(x, .05)], [.05], color=COLORS[f], s=30)
                ax.set(xlabel="Конечный ВВП, единицы модели", ylabel="Доля траекторий с ВВП не выше x", ylim=(0, 1),
                       title="Полное эмпирическое распределение: базовые финалисты по среднему ВВП")
                ax.legend(title="Класс");ax.grid(alpha=.15)
                save(fig, "baseline-gdp-distribution")
    turns = data.get("turns")
    if turns:
        rows = [r for r in turns.get("rows", []) if r.get("family") in FAMILIES and r.get("annual")]
        turn_counts = sorted({r["turns"] for r in rows})
        if turn_counts:
            fig, axes = plt.subplots(len(turn_counts), 3, figsize=(13, 3.4 * len(turn_counts)), squeeze=False)
            for index, count in enumerate(turn_counts):
                for row in rows:
                    if row["turns"] != count:
                        continue
                    family = row["family"]
                    for col, field in enumerate(("gdp", "R")):
                        y = row["annual"].get(field, [])
                        axes[index, col].plot(np.arange(1, len(y) + 1), y, color=COLORS[family], label=family)
                    per_turn = row.get("per_turn", [])
                    axes[index, 2].plot([p["turn"] for p in per_turn], [p["W"] for p in per_turn], marker="o", ms=3, color=COLORS[family], label=family)
                for col, label in enumerate(("Средний ВВП", "Среднее окостенение R", "Исполнение текущего курса W")):
                    axes[index, col].set(title=f"{count} поворотов · {label}", xlabel="Год" if col < 2 else "Номер курса", ylabel=label)
                    axes[index, col].grid(alpha=.15)
                axes[index, 0].legend()
            fig.tight_layout()
            save(fig, "fixed-turns")
    purges = data.get("purges")
    if purges and purges.get("rows"):
        rows = purges["rows"]
        ms = sorted({r["m"] for r in rows});chis = sorted({r["chi"] for r in rows});xis = sorted({r["xi"] for r in rows})
        relative = [100 * r["paired_gdp"]["estimate"] / r["without_purge"]["mean_gdp"] for r in rows]
        extent = max(.01, max(abs(x) for x in relative))
        fig, axes = plt.subplots(1, len(ms), figsize=(4.3 * len(ms), 3.8), squeeze=False)
        for mi, m in enumerate(ms):
            matrix = np.full((len(xis), len(chis)), np.nan)
            for r in rows:
                if r["m"] != m:
                    continue
                xi, chi = xis.index(r["xi"]), chis.index(r["chi"])
                value = 100 * r["paired_gdp"]["estimate"] / r["without_purge"]["mean_gdp"]
                matrix[xi, chi] = value
                proven = r["paired_gdp"]["lower"] > 0 or r["paired_gdp"]["upper"] < 0
                axes[0, mi].text(chi, xi, f"{value:+.2f}%" + ("*" if proven else ""), ha="center", va="center", color="#222", fontsize=8)
            image = axes[0, mi].imshow(matrix, origin="lower", aspect="auto", cmap="RdBu", norm=TwoSlopeNorm(0, -extent, extent))
            axes[0, mi].set(title=f"Сила конфликта m={m:g}", xlabel="Разовая потеря выпуска χ", ylabel="Потеря компетентности ξ",
                            xticks=range(len(chis)), xticklabels=[pct(x) for x in chis], yticks=range(len(xis)), yticklabels=[pct(x) for x in xis])
        fig.suptitle("Изменение среднего ВВП от права на чистку; * парный поточечный ДИ не содержит ноль")
        fig.colorbar(image, ax=axes.ravel().tolist(), label="Изменение ВВП, %", shrink=.7)
        save(fig, "purge-cost-grid")
    return names


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, default=Path("benchmarks/v10/study"))
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--site", type=Path, help="Default: <repo-root>/v10-site")
    parser.add_argument("--repo-url", default="https://github.com/megamen32/ai-race")
    parser.add_argument("--math-doc", default="docs/v10-model.md")
    parser.add_argument("--assumption-stress", type=Path, help="Default: sibling assumption-stress directory")
    parser.add_argument("--duels-baseline", type=Path, help="Override baseline duels summary.json")
    parser.add_argument("--duels-map", type=Path, help="Override map duels summary.json")
    parser.add_argument("--regime-bridge", type=Path, help="Override regime-bridge.json")
    parser.add_argument("--legacy-summary", type=Path, help="Override legacy-control/summary.json")
    parser.add_argument("--numerics-report", type=Path, help="Override numerics/report.json")
    parser.add_argument("--skip-figures", action="store_true")
    args = parser.parse_args(argv)
    study = args.study.resolve();root = args.repo_root.resolve()
    site = args.site.resolve() if args.site else root / "v10-site"
    supporting_paths = {"duels_baseline": args.duels_baseline, "duels_map": args.duels_map,
                        "regime_bridge": args.regime_bridge, "legacy": args.legacy_summary, "numerics": args.numerics_report}
    data = load_dataset(study, args.repo_url.rstrip("/"), args.math_doc, args.assumption_stress, supporting_paths)
    if not args.skip_figures:
        data["figures"] = render_figures(data, study, root / "docs/figures/v10")
    doc = root / "docs/v10-results.md";doc.parent.mkdir(parents=True, exist_ok=True)
    doc.write_text(render_markdown(data))
    site.mkdir(parents=True, exist_ok=True)
    (site / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(json.dumps({"cases": data["completed_cells"], "expected": data["expected_cells"],
                      "figures": data["figures"], "report": str(doc), "dataset": str(site / "data.json")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
