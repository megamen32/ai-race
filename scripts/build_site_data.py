#!/usr/bin/env python3
"""Export saved v9 research for the static site, using Python's standard library.

No model module is imported and no simulation is run. `--check` rebuilds the
expected bytes in memory, validates their sources and compares the saved export.
"""
from __future__ import annotations

import argparse
import ast
import csv
from fractions import Fraction
import hashlib
import itertools
import json
import math
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path("benchmarks/solver/project-valued-stable-20261212")
OUTPUT = Path("site/data/research.json")
HORIZONS = (6, 12, 24)
FEES = (0.0, 0.02, 0.1)
FEATURE_LABELS = {
    "constant": "Одно правило для всех проектов",
    "climate": "Обстановка сопротивления",
    "donor_largest": "Проект уменьшает контроль крупнейшего держателя",
    "hhi_reduces": "Контроль становится менее сосредоточенным",
}
CLASS_LABELS = {
    "constant": "Постоянные правила",
    "climate": "Правила по обстановке",
    "project": "Правила по проекту и контролю",
}
CLASS_SIZES = {"constant": 9, "climate": 81, "project": 225}


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


class Sources:
    def __init__(self) -> None:
        self.content: dict[str, bytes] = {}

    def read(self, path: Path | str) -> str:
        key = str(path)
        if key not in self.content:
            self.content[key] = (ROOT / key).read_bytes()
        return self.content[key].decode("utf-8")

    def model_source(self, path: str) -> str:
        # The published v9 experiment is frozen independently of the v10 engine.
        # Validate its exact source bytes against the recorded experiment.
        code = self.read(SOURCE / "provenance-source" / path)
        expected = self.data("cost-mechanism.json")["provenance.json"]["source_sha256"][path]
        require(sha256(code.encode()) == expected, f"Archived model source mismatch: {path}")
        return code

    def data(self, name: str) -> dict:
        return json.loads(self.read(SOURCE / name), parse_constant=self.bad_constant)

    @staticmethod
    def bad_constant(value: str):
        raise ValueError(f"Non-finite JSON constant: {value}")

    def manifest(self) -> list[dict]:
        return [{"path": name, "sha256": sha256(raw), "bytes": len(raw)}
                for name, raw in sorted(self.content.items())]


def assignment(tree: ast.AST, name: str) -> ast.AST:
    matches = [node.value for node in ast.walk(tree) if isinstance(node, ast.Assign)
               and any(isinstance(t, ast.Name) and t.id == name for t in node.targets)]
    require(len(matches) == 1, f"Expected one assignment to {name}")
    return matches[0]


def literal_dict_call(node: ast.AST) -> dict:
    require(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "dict" and not node.args, "Expected literal dict(...) configuration")
    result = {k.arg: ast.literal_eval(k.value) for k in node.keywords}
    require(None not in result, "Configuration unpacking is not supported")
    # Saved JSON uses lists where the Python declaration uses tuples.
    return json.loads(json.dumps(result, allow_nan=False))


def exact_fraction(obj: dict) -> Fraction:
    result = Fraction(int(obj["numerator"]), int(obj["denominator"]))
    require(isinstance(obj["numerator"], str) and isinstance(obj["denominator"], str),
            "Exact coefficients must keep string integers")
    require(float(result) == obj["decimal"], "Exact coefficient and decimal disagree")
    return result


def validate_fractions(value) -> int:
    if isinstance(value, dict):
        if {"numerator", "denominator", "decimal"} <= value.keys():
            exact_fraction(value)
            return 1
        return sum(validate_fractions(v) for v in value.values())
    if isinstance(value, list):
        return sum(validate_fractions(v) for v in value)
    return 0


def constitutions(sources: Sources, grid: int) -> list[dict]:
    tree = ast.parse(sources.model_source("versions/v9/politics.py"))
    node = assignment(tree, "CONSTITUTIONS")
    require(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "tuple" and len(node.args) == 1, "Unexpected constitution declaration")
    product = node.args[0]
    require(isinstance(product, ast.Call) and isinstance(product.func, ast.Attribute)
            and product.func.attr == "product" and len(product.args) == 2,
            "Unexpected constitution product")
    quorums, authorities = (ast.literal_eval(arg) for arg in product.args)
    pairs = list(itertools.product(quorums, authorities))
    require(len(pairs) == 9, "Expected nine constant constitutions")
    return [{"id": i, "quorum": q, "authority": a,
             "requiredVotes": math.ceil(q * grid - 1e-10), "totalVotes": grid}
            for i, (q, a) in enumerate(pairs)]


def rule_view(rule: dict, catalog: list[dict]) -> dict:
    feature, off, on = rule["feature"], rule["off"], rule["on"]
    require(feature in FEATURE_LABELS and type(off) is int and type(on) is int
            and 0 <= off < len(catalog) and 0 <= on < len(catalog), "Invalid saved rule")
    require(feature != "constant" or off == on, "A constant rule changed its constitution")
    return {"feature": feature, "label": FEATURE_LABELS[feature],
            "off": catalog[off], "on": catalog[on]}


def local_veto(sources: Sources) -> tuple[dict, int]:
    data = sources.data("local-veto.json")
    p = data["partition"]
    require(all(len(p[k]) == 4 and all(len(row) == 3 for row in p[k])
                for k in ("money", "power")), "Expected 4 outcomes by 3 players")
    require(len(data["cash_per_fund"]) == 4 and len(data["expected_transfer_per_fund"]) == 4,
            "Expected cash and transfer for all four outcomes")
    require(sorted(data["speaking_order"]) == list(range(3)), "Invalid speaking order")
    count = validate_fractions(data)
    best = data["public_best_mode"]
    vetoes = data["veto_groups"]
    require(len(vetoes) == 1, "The public local case must have one necessary holder")
    player = vetoes[0]["player"]
    money = exact_fraction(p["money"][best][player]) - exact_fraction(p["money"][3][player])
    power = exact_fraction(p["power"][best][player]) - exact_fraction(p["power"][3][player])
    boundary = exact_fraction(vetoes[0]["weakly_prefers_pause_region"]["lower"])
    require(power < 0 and -money / power == boundary, "Local veto boundary does not match coefficients")
    require(data["cash_per_fund"][best] == data["public_net_gain_per_fund"],
            "Local public-best value mismatch")
    # Preserve the published schema and every exact integer, including roots,
    # boundary outcomes and the finite partition used by the browser solver.
    return data, count


def shared_rules(summary: dict, catalog: list[dict], years: int) -> dict:
    cells = []
    for row in summary["coordination"]:
        if row["valuation"] != "macro":
            continue
        n = len(row["countries"])
        if n != 3 and not (n == 2 and row["horizon"] == 12 and row["fee"] == 0):
            continue
        result = row["validation"]["sum_final_gdp"]
        stats = result["aggregate"]
        baseline, delta, se = stats["baseline_mean"], stats["mean_difference"], stats["paired_standard_error"]
        require(baseline > 0 and se is not None and se >= 0, "Invalid paired comparison")
        require(math.isclose(stats["candidate_mean"] - baseline, delta, rel_tol=1e-12, abs_tol=1e-8),
                "Difference of means does not match the paired mean difference")
        cells.append({
            "horizon": row["horizon"], "fee": row["fee"], "countries": row["countries"], "n": n,
            "candidateMean": stats["candidate_mean"], "baselineMean": baseline,
            "difference": delta, "standardError": se,
            "gainPercent": 100 * delta / baseline,
            "ciPercent": [100 * (delta - 1.96 * se) / baseline, 100 * (delta + 1.96 * se) / baseline],
            "noise": delta != 0 and abs(delta) <= 1.96 * se,
            "selectedConstant": result["best_rule"]["feature"] == "constant",
            "bestRule": rule_view(result["best_rule"], catalog),
            "constantRule": rule_view(result["static_rule"], catalog),
            "selectionPaths": row["paths"], "heldoutPaths": row["heldout_paths"],
            "run": row["run"], "case": row["case"],
        })
    keys = [(c["n"], c["horizon"], c["fee"]) for c in cells]
    require(len(set(keys)) == len(keys), "Duplicate shared-rule comparison")
    require({k for k in keys if k[0] == 3} == {(3, h, f) for h in HORIZONS for f in FEES},
            "Missing three-country heatmap cell")
    cells.sort(key=lambda c: (-c["n"], c["horizon"], c["fee"]))
    return {
        "label": "Общее правило для всех стран", "simulationYears": years,
        "horizons": list(HORIZONS), "fees": list(FEES), "defaultN": 3,
        "defaultHorizon": 12, "defaultFee": 0,
        "objective": "Суммарный конечный ВВП", "unit": "млрд постоянных долларов 2025 года",
        "feeUnit": "Доля годового стратегического фонда",
        "candidateRules": CLASS_SIZES["project"], "constantRules": len(catalog),
        "scope": "Одно правило применяется во всех странах; сравниваются 225 вариантов общего правила.",
        "intervalDefinition": "Разница средних ± 1,96 парной стандартной ошибки, в процентах от среднего постоянного варианта.",
        "noiseDefinition": "Приближённый интервал включает ноль; малое отличие не отделяется от случайного шума.",
        "cells": cells,
    }


def thresholds(sources: Sources, mechanism: dict) -> dict:
    rows = []
    raw = sources.read(SOURCE / "threshold-values.csv")
    index = {(r["environment"], r["horizon"], r["country"], r["mode"], r["research_offset"]): r
             for r in mechanism["threshold_values"]}
    numeric = {"research_offset", "accumulated_research", "expected_net_pv_per_fund",
               "successful_net_pv_per_fund", "expected_transfer_per_fund", "productive_probability"}
    for saved in csv.DictReader(raw.splitlines()):
        if saved["country"] != "USA" or saved["mode"] != "compensated":
            continue
        row = {k: (int(v) if k == "horizon" else float(v) if k in numeric else v)
               for k, v in saved.items()}
        key = row["environment"], row["horizon"], row["country"], row["mode"], row["research_offset"]
        require(index.get(key) == row, "CSV and mechanism.json differ for a threshold point")
        rows.append({"environment": row["environment"], "horizon": row["horizon"],
                     "offset": row["research_offset"], "research": row["accumulated_research"],
                     "value": row["expected_net_pv_per_fund"],
                     "successValue": row["successful_net_pv_per_fund"],
                     "transfer": row["expected_transfer_per_fund"],
                     "productiveProbability": row["productive_probability"]})
    offsets = sorted({row["offset"] for row in rows})
    keys = [(r["environment"], r["horizon"], r["offset"]) for r in rows]
    expected = set(itertools.product(("base", "no_jumps"), HORIZONS, offsets))
    require(len(set(keys)) == len(keys) and set(keys) == expected, "Incomplete threshold grid")
    require(-1.0 in offsets and all(x < 0 for x in offsets), "Expected points below the first threshold")
    rows.sort(key=lambda r: (r["environment"], r["horizon"], r["offset"]))
    return {
        "label": "Цена одного проекта около технологического порога",
        "country": "USA", "mode": "compensated", "modeLabel": "С компенсацией держателю",
        "defaults": {"offset": -1.0, "horizon": 12}, "offsets": offsets, "horizons": list(HORIZONS),
        "environmentLabels": {"base": "Со скачками", "no_jumps": "Без скачков"},
        "unit": "Годовой стратегический фонд до заимствований",
        "valueDefinition": "Добавочное потребление относительно паузы, с учётом времени, затрат и вероятности исполнения.",
        "offsetDefinition": "Расстояние до первого порога, в единицах накопленных исследований.",
        "scope": "Искусственно выбранные состояния модели США с одинаковыми ресурсами в обоих вариантах.",
        "forecast": "В дальнейшем выполняется одна и та же техническая программа; стоимость активов на конце окна не начисляется.",
        "rows": rows,
    }


def risk_diagnostic(sources: Sources, cost: dict, catalog: list[dict]) -> dict:
    p = cost["paired-summary.json"]
    counts = {name: p[key] for name, key in (("positive", "positive_paths"),
              ("negative", "negative_paths"), ("unchanged", "unchanged_paths"))}
    require(sum(counts.values()) == p["paths"], "Risk outcome counts do not sum to paths")
    require(all(type(x) is int and x >= 0 for x in counts.values()), "Risk counts must be nonnegative integers")
    # Read the recorded diagnostic's equality threshold without running it.
    path = "scripts/project_cost_mechanism.py"
    code = sources.model_source(path)
    require(sha256(code.encode()) == cost["provenance.json"]["source_sha256"][path],
            "Risk diagnostic source differs from its saved provenance")
    tree = ast.parse(code)
    found = [node.value for node in ast.walk(tree) if isinstance(node, ast.keyword) and node.arg == "unchanged_paths"]
    require(len(found) == 1, "Missing unchanged-path definition")
    comparisons = [node for node in ast.walk(found[0]) if isinstance(node, ast.Compare)]
    require(len(comparisons) == 1 and len(comparisons[0].comparators) == 1,
            "Unexpected unchanged-path comparison")
    tolerance = ast.literal_eval(comparisons[0].comparators[0])
    require(tolerance > 0, "Invalid unchanged-path tolerance")
    baseline, candidate = p["aggregate_mean_final_gdp"]
    delta, se = p["paired_mean_final_gdp_difference"], p["paired_standard_error"]
    require(math.isclose(candidate - baseline, delta, rel_tol=1e-12, abs_tol=1e-8), "Risk mean difference mismatch")
    return {
        "label": "Средний выигрыш и отдельные траектории",
        "comparison": "Цена смены правила повышается при одном и том же заранее выбранном правиле.",
        "costs": p["costs"], "horizon": p["forecast_horizon"], "simulationYears": p["years"],
        "paths": p["paths"], "seed": p["seed"], "counts": counts,
        "percentages": {key: 100 * value / p["paths"] for key, value in counts.items()},
        "unchangedTolerance": tolerance, "baselineMean": baseline, "candidateMean": candidate,
        "difference": delta, "standardError": se, "meanGainPercent": 100 * delta / baseline,
        "ciPercent": [100 * (delta - 1.96 * se) / baseline, 100 * (delta + 1.96 * se) / baseline],
        "rule": rule_view(p["rule"], catalog), "countries": ["USA", "CHN", "RUS"],
        "outcome": "Суммарный конечный ВВП трёх модельных стран",
        "interpretation": "Положительное среднее может складываться из редких крупных выигрышей и множества небольших потерь.",
    }


def execution_metrics(cost: dict, catalog: list[dict]) -> dict:
    p = cost["paired-summary.json"]
    zero = p["costs"].index(0)
    means = dict(zip(p["metrics"], p["means_by_cost"][zero][0]))
    observations = p["paths"] * p["years"]
    specs = [
        ("blockedPositive", "Выгодные предложения заблокированы", "positive_value_blocked_fraction", "positive_value_fraction",
         "Годы с выгодным предложением, когда выбрана пауза", "Все годы с выгодным предложением"),
        ("largestExecuted", "Проекты крупнейших держателей исполнены", "largest_donor_executed_fraction", "largest_donor_fraction",
         "Исполненные проекты, уменьшающие контроль крупнейшего держателя", "Все предложения, уменьшающие контроль крупнейшего держателя"),
    ]
    metrics = []
    for ident, label, top, bottom, top_label, bottom_label in specs:
        raw_n, raw_d = means[top] * observations, means[bottom] * observations
        n, d = round(raw_n), round(raw_d)
        require(abs(raw_n - n) < 1e-6 and abs(raw_d - d) < 1e-6 and 0 <= n <= d,
                "Saved fractions do not reconstruct integer event counts")
        metrics.append({
            "id": ident, "label": label, "numerator": n, "denominator": d,
            "percent": 100 * n / d, "unit": "события за год страны",
            "numeratorMeaning": top_label, "denominatorMeaning": bottom_label,
            "sourceMetricNumerator": top, "sourceMetricDenominator": bottom,
            "sourceMeanNumerator": means[top], "sourceMeanDenominator": means[bottom],
            "countReconstruction": {"observations": observations, "tolerance": 1e-6,
                                    "residuals": [raw_n - n, raw_d - d]},
        })
    metrics[1]["note"] = "В неисполненные входят отказ и технический срыв после согласия."
    metrics.append({
        "id": "fundInvested", "label": "Доступный фонд дошёл до вложений",
        "numerator": means["J"], "denominator": means["B"],
        "percent": 100 * means["J"] / means["B"],
        "unit": "млрд постоянных долларов 2025 года, в среднем на траекторию",
        "numeratorMeaning": "Суммарные продуктивные вложения J за весь прогон",
        "denominatorMeaning": "Суммарный доступный фонд B с новым кредитом и за вычетом обслуживания долга",
        "sourceMetricNumerator": "J", "sourceMetricDenominator": "B",
        "note": "B = исходный фонд + новый кредит − обслуживание долга. Процент равен отношению сумм.",
    })
    return {
        "label": "Три разных препятствия", "country": "USA", "horizon": p["forecast_horizon"],
        "fee": 0, "paths": p["paths"], "simulationYears": p["years"],
        "rule": rule_view(p["rule"], catalog), "metrics": metrics,
        "scope": "Счётчики относятся к модели США в бесплатном варианте отдельного парного эксперимента.",
    }


def technology(sources: Sources, cost: dict, mechanism: dict, threshold: dict) -> dict:
    path = "versions/v7/economy.py"
    code = sources.model_source(path)
    digest = sha256(code.encode())
    require(digest == cost["provenance.json"]["source_sha256"][path]
            == mechanism["source_sha256"][path], "Economy source does not match saved configuration provenance")
    tree = ast.parse(code)
    config = literal_dict_call(assignment(tree, "BASE"))
    require(config == cost["provenance.json"]["config"], "Saved economy config differs from the declared BASE")
    env = ast.literal_eval(assignment(tree, "ENV"))
    frontier = assignment(tree, "Fstar")
    expected = ast.parse('1 + .1*I + sum(g*(I >= j+1) for j,g in enumerate(c["jumps"]))', mode="eval").body
    require(ast.dump(frontier) == ast.dump(expected), "Frontier expression changed; review the site formula")
    target = assignment(tree, "targets")
    require(isinstance(target, ast.BinOp) and isinstance(target.right, ast.Call), "Unexpected research targets")
    intelligence_thresholds = ast.literal_eval(target.right.args[0])
    scale = config["research_scale"]
    targets = [scale * math.expm1(i) for i in intelligence_thresholds]
    for row in threshold["rows"]:
        require(math.isclose(row["research"] - row["offset"], targets[0], rel_tol=1e-14),
                "Threshold table does not use the verified first research target")
    return {
        "label": "Интеллект растёт с убывающей отдачей",
        "researchScale": scale, "smoothBase": frontier.left.left.value,
        "smoothSlope": frontier.left.right.left.value,
        "jumps": config["jumps"], "noJumps": list(env["no_jumps"]["jumps"]),
        "intelligenceThresholds": intelligence_thresholds, "thresholds": targets,
        "intelligenceFormula": "ln(1 + исследования / researchScale)",
        "frontierFormula": "smoothBase + smoothSlope × интеллект + достигнутые скачки",
        "researchUnit": "млн эквивалентных ускоритель-лет",
        "frontierLabel": "Доступная производительность",
        "jumpMeaning": "Каждый пройденный порог добавляет свой скачок к доступной производительности.",
        "defaultResearch": targets[0] + threshold["defaults"]["offset"],
        "researchRange": [0, targets[-1] * 1.1],
        "annualFundFractionOfGDP": config["fund"], "discount": config["discount"],
        "scope": "Логарифм и размеры скачков заданы как допущения модели.",
    }


def equilibrium(summary: dict) -> dict:
    cases = []
    tolerances = set()
    if 'equilibrium_epsilon' in summary:
        tolerances.add(summary['equilibrium_epsilon'])
    pattern = re.compile(r"^(constant|macro)-(constant|climate|project)-cost-(\d+p\d+)-(\d+)/(relative|growth)$")
    for row in summary["equilibria"]:
        match = pattern.fullmatch(row["case"])
        require(match is not None, f"Unknown equilibrium case: {row['case']}")
        valuation, family, fee, n, objective = match.groups()
        if 'solution' in row:
            solution = row['solution']
            validation = row.get('heldout')
            response = validation['full_response'] if validation else {}
            if 'epsilon' in response:
                tolerances.add(response['epsilon'])
            training_status = solution['status']
            training_gap = solution.get('global_gap', solution.get('equilibrium', {}).get('max_regret'))
            heldout_gap = validation['bound'] if validation else None
            heldout_passed = validation['passed'] if validation else None
            regrets = response.get('regrets')
            require(not validation or validation['selection_frozen'], 'Independent validation refitted its profile')
        else:
            training_status, training_gap = row['solution_status'], row['solution_gap']
            heldout_gap, heldout_passed = row['heldout_bound'], row['heldout_passed']
            regrets = row['regrets']
        cases.append({
            "case": row["case"], "valuation": valuation, "ruleClass": family,
            "n": int(n), "objective": objective, "fee": float(fee.replace("p", ".")),
            "trainingStatus": training_status, "trainingGap": training_gap,
            "heldoutGap": heldout_gap, "heldoutPassed": heldout_passed,
            "regrets": regrets,
        })
    expected_cases = {(valuation, family, n, objective)
                      for valuation in ('constant', 'macro')
                      for family in CLASS_SIZES for n in (2, 3)
                      for objective in ('growth', 'relative')}
    require(len(cases) == len(expected_cases)
            and {(r['valuation'], r['ruleClass'], r['n'], r['objective']) for r in cases} == expected_cases,
            'The public equilibrium panel requires all 24 declared cases')
    classes = []
    for family, size in CLASS_SIZES.items():
        selected = [r for r in cases if r["ruleClass"] == family]
        classes.append({"id": family, "label": CLASS_LABELS[family], "rules": size,
                        "cases": len(selected), "confirmed": sum(r["heldoutPassed"] is True for r in selected),
                        "pureNotPassed": sum(r["heldoutPassed"] is False for r in selected),
                        "pureUnavailable": sum(r["heldoutPassed"] is None for r in selected)})
    mixtures = [{"case": row["case"], "paths": row["paths"], "selectionFrozen": row["selection_frozen"],
                 "gap": row["statistics"]["global_gap"], "regrets": row["statistics"]["regrets"],
                 "epsilon": row["statistics"]["epsilon"], "passed": row["statistics"]["passed"]}
                for row in summary["mixture_results"]]
    tolerances.update(row['epsilon'] for row in mixtures)
    require(len(tolerances) == 1, "Expected one documented equilibrium tolerance")
    tolerance = tolerances.pop()
    require(math.isfinite(tolerance) and tolerance >= 0, 'Invalid equilibrium tolerance')
    require(all(row['selectionFrozen'] and row['passed'] == (row['gap'] <= tolerance)
                for row in mixtures), 'Mixed validation classification mismatch')
    require(all(row["heldoutPassed"] == (row["heldoutGap"] <= tolerance)
                for row in cases if row["heldoutGap"] is not None), "Heldout classification mismatch")
    return {
        "label": "Хочет ли отдельная страна сменить стратегию", "epsilon": tolerance,
        "classes": classes, "cases": cases, "mixtures": mixtures,
        "mixtureStatus": summary.get('mixture_status', 'finished' if mixtures else 'no_genuine_mixtures_selected'),
        "valuationLabels": {"macro": "По ценности проекта", "constant": "Постоянная отдача"},
        "objectiveLabels": {"growth": "Собственный рост", "relative": "Относительный результат"},
        "gapDefinition": "Выгода лучшего одностороннего отклонения на новой выборке, в единицах целевой функции.",
        "mixtureGapDefinition": "Общий разрыв смешанной стратегии; проверка хранится отдельно от проверки чистых стратегий.",
        "scope": "Неподтверждённая устойчивость найденной стратегии оставляет существование других равновесий открытым.",
    }


def build() -> dict:
    sources = Sources()
    veto, exact_count = local_veto(sources)
    summary = sources.data("summary.json")
    mechanism = sources.data("mechanism.json")
    cost = sources.data("cost-mechanism.json")
    readme = sources.read(SOURCE / "README.md")
    match = re.search(r"сама экономика моделируется (\d+) лет", readme)
    require(match is not None, "Missing documented shared-rule simulation horizon")
    years = int(match.group(1))
    require(years == cost["paired-summary.json"]["years"], "Different documented simulation lengths")
    catalog = constitutions(sources, sum(veto["control"]))
    threshold = thresholds(sources, mechanism)
    result = {
        "schemaVersion": 1,
        "metadata": {
            "title": "Гонка ИИ: кто может выполнить выгодный план",
            "model": "v9", "sourceCommit": summary["model_source_commit"],
            "numericalVersion": summary.get('numerical_version', 'historical-binary64'),
            "sourceTreeSha256": summary.get('source_tree_sha256'),
            "researchSource": str(SOURCE),
            "studyDate": "2026-12-12", "language": "ru",
            "countryLabels": {"USA": "США", "CHN": "Китай", "RUS": "Россия"},
            "modeLabels": ["Распределённо", "С компенсацией", "Через координатора", "Пауза"],
            "controlMeaning": "Распоряжение ресурсами", "moneyUnit": "Годовой стратегический фонд",
            "scope": "Страны и группы представлены упрощённой моделью. Политические доли условны.",
            "method": "Интерактивная иллюстрация сохранённых расчётов.",
        },
        "veto": veto,
        "sharedRules": shared_rules(summary, catalog, years),
        "threshold": threshold,
        "risk": risk_diagnostic(sources, cost, catalog),
        "execution": execution_metrics(cost, catalog),
        "technology": technology(sources, cost, mechanism, threshold),
        "equilibrium": equilibrium(summary),
    }
    script = Path(__file__).resolve()
    result["provenance"] = {
        "exporter": {"path": str(script.relative_to(ROOT)), "sha256": sha256(script.read_bytes())},
        "sources": sources.manifest(), "command": "python scripts/build_site_data.py",
        "checkCommand": "python scripts/build_site_data.py --check",
        "checks": {"exactFractionObjects": exact_count,
                   "localVetoPreserved": result["veto"] == sources.data("local-veto.json"),
                   "thresholdCsvMatchesJson": True, "economyMatchesRecordedConfig": True,
                   "integerEventCountsReconstructed": True},
        "noNewSimulations": True,
    }
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="validate sources and compare the saved export without writing")
    args = parser.parse_args(argv)
    try:
        data = build()
        text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        require("\u2014" not in text, "Export contains a long dash U+2014")
        raw = text.encode("utf-8")
        output = ROOT / OUTPUT
        if args.check:
            if not output.exists() or output.read_bytes() != raw:
                print(f"FAIL: {OUTPUT} is stale; run python scripts/build_site_data.py", file=sys.stderr)
                return 1
        else:
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(raw)
        print(json.dumps({"status": "PASS", "mode": "check" if args.check else "write",
                          "file": str(OUTPUT), "bytes": len(raw), "sha256": sha256(raw),
                          "sharedCells": len(data["sharedRules"]["cells"]),
                          "thresholdRows": len(data["threshold"]["rows"]),
                          "exactFractions": data["provenance"]["checks"]["exactFractionObjects"]}, ensure_ascii=False))
        return 0
    except (KeyError, ValueError, TypeError, OSError, SyntaxError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
