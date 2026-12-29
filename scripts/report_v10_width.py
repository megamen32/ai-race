#!/usr/bin/env python3
"""Export the one-level width study without promoting exploratory maxima.

The source pilot and independent confirmation remain separate. This report
does not select policies or widths, repair missing inference, or reinterpret
finite numerical refinement as a bound on the exact political game.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
FAMILIES = ("D", "T", "H")
WIDTHS = (2, 3, 4, 6, 8, 12, 20)
COLORS = {"D": "#2166ac", "T": "#d97706", "H": "#7b3294", "T_perfect": "#a21d33"}
LABELS = {"D": "D", "T": "T", "H": "H", "T_perfect": "T: только её лидер p = 1"}
COHORTS = {
    "baseline": "Базовый сценарий",
    "no_imitation": "Подражание выключено",
    "matched_zero": "У всех автономия 0",
    "matched_half": "У всех автономия 0,5",
    "fixed_leader_share": "Начальная доля лидера 0,3",
    "perfect_leader_T": "Полное доверие только у лидера T",
}
PILOT_FIELDS = (
    "case", "width", "family", "trust_mean", "trust_concentration", "imitation_eta",
    "autonomy_mode", "initial_leader_share", "leader_perfect_all_countries", "rule_id",
    "validation_score", "mean_gdp", "p5_gdp", "W", "win_probability", "reach_probability",
    "catastrophe", "final_paths", "mean_final_trust", "max_fiscal_error",
    "max_control_sum_error", "max_budget_slice_error", "turn_lag_rmst", "turn_lag_censored_fraction",
)


def load(path):
    return json.loads(Path(path).read_text())


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_completion(directory):
    receipt = load(Path(directory) / "completed.json")
    if receipt.get("status") != "completed":
        raise ValueError(f"Not a completed source: {directory}")
    for name, expected in receipt.get("files_sha256", {}).items():
        path = Path(directory) / name
        if not path.is_file() or sha(path) != expected:
            raise ValueError(f"Source artifact checksum mismatch: {path}")


def verify_confirmation_evidence(folder, manifest, summary):
    """Check actual cases/policies against the frozen plan before exporting.

    Saved summary counters are claims, not evidence that a copied directory
    contains its refinements. Reuse the runner's receipt, protocol, NPZ path
    identity and frozen-policy checks without evaluating the model. The
    runner's status covers primary cases only; publication_status below also
    requires every planned refinement and never promotes an explicit partial.
    """
    from scripts.confirm_v10_width import load_cases

    folder = Path(folder)
    cases = {case["key"]: case for case in manifest["cases"]}
    if len(cases) != len(manifest["cases"]):
        raise ValueError("Duplicate case identity in confirmation manifest")
    verified, refined_policies = {}, set()
    for collection, refinement, planned_key, completed_key in (
            ("cases", False, "planned_cases", "completed_cases"),
            ("audit", True, "planned_refinement_cases", "completed_refinement_cases")):
        planned = {key: case for key, case in cases.items()
                   if not refinement or case["width"] > case["config"]["exact_limit"]}
        arrays, results = load_cases(folder, manifest, refinement=refinement)
        available = {result["case"] for result in results}
        expected_policies = {(key, family) for key in available if key in planned
                             for family in planned[key]["families"]}
        if not available <= planned.keys() or set(arrays) != expected_policies:
            raise ValueError(f"Unexpected or incomplete frozen policies in {collection}")
        if (summary.get(planned_key) != len(planned)
                or summary.get(completed_key) != len(available)):
            raise ValueError(f"Saved {collection} completion counts disagree with manifest/source receipts")
        if not refinement and summary.get("status") == "completed" and available != planned.keys():
            raise ValueError("Completed confirmation is missing planned primary cases")
        paths = manifest["audit"]["paths"] if refinement else manifest["paths"]
        for result in results:
            case = planned[result["case"]]
            directory = folder / collection / case["key"]
            protocol = load(directory / "protocol.json")
            config = dict(case["config"])
            if refinement:
                config.update({key: manifest["audit"][key]
                               for key in ("shapley_samples", "coup_orderings")})
            if (protocol.get("config") != config or protocol.get("paths") != paths
                    or protocol.get("seed") != manifest["seed"]):
                raise ValueError(f"Source protocol differs from frozen configuration: {directory}")
            expected = dict(case=case["key"], cohort=case["cohort"], width=case["width"],
                            paths=paths, seed=manifest["seed"], refinement=refinement)
            if (any(result.get(key) != value for key, value in expected.items())
                    or set(result.get("families", {})) != set(case["families"])):
                raise ValueError(f"Source result differs from frozen cases/policies: {directory}")
            for family, selected in case["families"].items():
                observed = result["families"][family]
                if observed.get("rule_id") != selected["id"] or observed.get("rule") != selected["rule"]:
                    raise ValueError(f"Source result names a different frozen policy: {directory}/{family}")
        verified[collection] = [folder / collection / key for key in sorted(available)]
        if refinement:
            refined_policies = set(arrays)
    for comparison in summary.get("comparisons", []):
        if str(comparison.get("numerical_scope", "")).startswith("finite_joint_refinement"):
            for side in ("left", "right"):
                key, family = comparison[f"{side}_case"], comparison[f"{side}_family"]
                case = cases[key]
                if (case["width"] > case["config"]["exact_limit"]
                        and (key, family) not in refined_policies):
                    raise ValueError(f"Finite-refinement claim lacks its source: {key}/{family}")
    expected_refinements = sum(case["width"] > case["config"]["exact_limit"] for case in cases.values())
    verified["publication_status"] = (
        "completed" if summary.get("status") == "completed"
        and len(verified["cases"]) == len(cases)
        and len(verified["audit"]) == expected_refinements else "partial")
    return verified


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def write_csv(path, rows, fields=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if fields is None:
        fields = sorted({key for row in rows for key in row})
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def number(value, decimals=0):
    if value is None:
        return "нет данных"
    return f"{value:,.{decimals}f}".replace(",", " ").replace(".", ",")


def difference_percent(row):
    denominator = row.get("mean_b")
    return 100 * row["estimate"] / denominator if denominator else None


def numerical_status(row):
    scope = row.get("numerical_scope")
    if scope == "exact_small_node_primitives":
        return "точные примитивы малого узла"
    if scope == "refinement_missing":
        return "уточнение не завершено"
    if row.get("finite_refinement_robust") is True:
        return "знак сохранён при конечном уточнении"
    return "устойчивость знака не установлена"


def relative(path, report):
    return Path(os.path.relpath(path, Path(report).parent)).as_posix()


def read_pilot(folder):
    folder = Path(folder)
    manifest = load(folder / "manifest.json")
    rows, choices, hashes = [], {}, {}
    for path in sorted((folder / "cases").glob("*/result.json")):
        if not (path.parent / "completed.json").exists():
            continue
        verify_completion(path.parent)
        result = load(path)
        cfg = result["config"]
        hashes[str(path.relative_to(folder))] = sha(path)
        for family, metrics in result["objectives"]["gdp"]["regimes"].items():
            selected = result["selection"]["selected"]["gdp"][family]
            row = dict(
                case=result["case"], width=cfg["actors"], family=family,
                trust_mean=cfg["trust_mean"], trust_concentration=cfg["trust_concentration"],
                imitation_eta=cfg["imitation_eta"], autonomy_mode=result["autonomy_mode"],
                initial_leader_share=cfg.get("initial_leader_share", -1),
                leader_perfect_all_countries=cfg.get("leader_perfect", False),
                rule_id=selected["id"], validation_score=selected["validation_score"],
                final_paths=result["paths"]["final"], mean_final_trust=metrics.get("trust_mean"),
                turn_lag_rmst=metrics.get("turn_lag", {}).get("rmst"),
                turn_lag_censored_fraction=metrics.get("turn_lag", {}).get("censored_fraction"),
            )
            for key in PILOT_FIELDS:
                if key not in row:
                    row[key] = metrics.get(key)
            rows.append(row)
            # Only the unmodified institutional factorial map belongs here.
            expected = (f"n{cfg['actors']}-p{cfg['trust_mean']:g}-k{cfg['trust_concentration']:g}"
                        f"-eta{cfg['imitation_eta']:g}-institutional")
            if result["case"] == expected:
                key = (family, cfg["trust_mean"], cfg["trust_concentration"], cfg["imitation_eta"])
                choices.setdefault(key, []).append(row)
    map_rows = []
    for (family, mean, concentration, eta), candidates in sorted(choices.items()):
        best = min(candidates, key=lambda row: (-row["validation_score"], row["width"]))
        map_rows.append(dict(family=family, trust_mean=mean, trust_concentration=concentration,
                            imitation_eta=eta, validation_selected_width=best["width"],
                            tested_widths=sorted(row["width"] for row in candidates),
                            final_mean_gdp=best["mean_gdp"],
                            claim="exploratory validation choice; no optimal-width claim"))
    return manifest, rows, map_rows, hashes


def read_confirmation(folder):
    folder = Path(folder)
    summary = load(folder / "summary.json")
    manifest = load(folder / "manifest.json")
    sources = verify_confirmation_evidence(folder, manifest, summary)
    summary = dict(summary, primary_status=summary.get("primary_status", summary.get("status")),
                   status=sources["publication_status"])
    rows, hashes = [], {}
    for directory in sources["cases"]:
        path = directory / "result.json"
        result = load(path)
        hashes[str(path.relative_to(folder))] = sha(path)
        arrays = None
        array_path = path.parent / "final-paths.npz"
        if array_path.exists():
            with np.load(array_path, allow_pickle=False) as saved:
                if all(key in saved for key in ("focal", "families", "metrics")):
                    arrays = (saved["focal"].copy(), saved["families"].tolist(), saved["metrics"].tolist())
            hashes[str(array_path.relative_to(folder))] = sha(array_path)
        for family, metrics in result["families"].items():
            row = dict(case=result["case"], cohort=result["cohort"], width=result["width"],
                       family=family, paths=result["paths"], rule_id=metrics["rule_id"])
            for key, value in metrics.items():
                if isinstance(value, (str, int, float, bool)) or value is None:
                    row[key] = value
            # These marginal intervals are descriptive graphics, not the paired
            # simultaneous intervals used for the primary scientific verdict.
            row["descriptive_mean_ci_lower"] = None
            row["descriptive_mean_ci_upper"] = None
            if arrays is not None:
                raw, families, fields = arrays
                values = raw[families.index(family), :, fields.index("gdp")]
                if len(values) >= 2:
                    from versions.v10.statistics_v10 import student_t_quantile
                    half = student_t_quantile(.975, len(values) - 1) * float(values.std(ddof=1)) / math.sqrt(len(values))
                    row["descriptive_mean_ci_lower"] = float(values.mean()) - half
                    row["descriptive_mean_ci_upper"] = float(values.mean()) + half
            rows.append(row)
    comparisons = summary.get("comparisons", [])
    if not comparisons and (folder / "comparisons.csv").exists():
        with (folder / "comparisons.csv").open(newline="") as stream:
            comparisons = list(csv.DictReader(stream))
        for item in comparisons:
            for key in ("estimate", "lower", "upper", "stderr", "mean_a", "mean_b"):
                if item.get(key) not in (None, ""):
                    item[key] = float(item[key])
            for key in ("left_width", "right_width", "n"):
                if item.get(key) not in (None, ""):
                    item[key] = int(item[key])
            for key in ("finite_refinement_robust",):
                if item.get(key) in ("True", "False", "true", "false"):
                    item[key] = item[key].lower() == "true"
    return manifest, summary, rows, comparisons, hashes


def plotting():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 11, "axes.spines.top": False,
        "axes.spines.right": False, "axes.grid": True, "grid.alpha": .17,
        "svg.fonttype": "none", "figure.facecolor": "white", "savefig.facecolor": "white",
    })
    return plt


def save_figure(fig, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    paths = []
    for suffix in (".svg", ".png"):
        path = destination.with_suffix(suffix)
        fig.savefig(path, dpi=180, bbox_inches="tight")
        paths.append(path)
    return paths


def line(ax, rows, family, label=None, color=None, linestyle="-"):
    selected = sorted((row for row in rows if row["family"] == family), key=lambda row: row["width"])
    if not selected:
        return
    x = [row["width"] for row in selected]
    y = np.asarray([row["mean_gdp"] / 1000 for row in selected])
    ax.plot(x, y, marker="o", markersize=4, linewidth=1.8,
            color=color or COLORS[family], label=label or LABELS[family], linestyle=linestyle)
    if all(row.get("descriptive_mean_ci_lower") is not None for row in selected):
        lower = np.asarray([row["descriptive_mean_ci_lower"] / 1000 for row in selected])
        upper = np.asarray([row["descriptive_mean_ci_upper"] / 1000 for row in selected])
        ax.errorbar(x, y, yerr=np.vstack((y - lower, upper - y)), fmt="none", capsize=2,
                    linewidth=.8, color=color or COLORS[family], alpha=.55)


def confirmation_figures(rows, destination):
    plt = plotting()
    paths = []
    baseline = [row for row in rows if row["cohort"] == "baseline"]
    perfect = [row for row in rows if row["cohort"] == "perfect_leader_T"]
    if baseline:
        fig, ax = plt.subplots(figsize=(10.5, 5.5))
        for family in FAMILIES:
            line(ax, baseline, family)
        if perfect:
            line(ax, perfect, "T", LABELS["T_perfect"], COLORS["T_perfect"], "--")
        ax.set(xticks=WIDTHS, xlabel="Число групп, включая лидера", ylabel="Конечный ВВП, тыс. модельных единиц")
        ax.set_title("Ширина одного уровня и доверяющий ИИ лидер", loc="left", pad=15, fontweight="bold")
        ax.legend(frameon=False, loc="best")
        fig.text(.125, -.015, "Точки: средние; усики: описательные 95% интервалы средних.\n"
                 "Парные одновременные интервалы и численная чувствительность приведены в таблицах.", fontsize=9, color="#555555")
        fig.tight_layout()
        paths.extend(save_figure(fig, destination / "width-gdp-confirmation"))
        plt.close(fig)
    panels = [(key, [row for row in rows if row["cohort"] == key])
              for key in ("baseline", "matched_zero", "matched_half")]
    if any(values for _, values in panels):
        fig, axes = plt.subplots(1, 3, figsize=(13.5, 4.7), sharey=True)
        for ax, (key, values) in zip(axes, panels):
            for family in FAMILIES:
                line(ax, values, family)
            ax.set(xticks=(2, 6, 12, 20), xlabel="Число групп")
            ax.set_title(COHORTS[key], fontsize=11, loc="left")
        axes[0].set_ylabel("Конечный ВВП, тыс. модельных единиц")
        axes[0].legend(frameon=False)
        fig.suptitle("Как результат зависит от автономии групп", x=.07, ha="left", fontweight="bold")
        fig.text(.07, -.005, "Средние и описательные 95% интервалы. Самостоятельный бюджет задан явно; суммарный ресурс неизменен.", fontsize=9, color="#555555")
        fig.tight_layout()
        paths.extend(save_figure(fig, destination / "width-autonomy-controls"))
        plt.close(fig)
    return paths


def pilot_map_figure(rows, destination):
    if not rows:
        return []
    plt = plotting()
    grid_rows = [(p, k) for p in (.2, .5, .8) for k in (2., 20.)]
    etas = (0., .1, .3)
    fig, axes = plt.subplots(1, 3, figsize=(11.5, 5.4), sharey=True)
    for ax, family in zip(axes, FAMILIES):
        data = np.full((len(grid_rows), len(etas)), np.nan)
        for row in rows:
            if row["family"] == family and tuple(row["tested_widths"]) == WIDTHS:
                data[grid_rows.index((row["trust_mean"], row["trust_concentration"])),
                     etas.index(row["imitation_eta"])] = row["validation_selected_width"]
        im = ax.imshow(data, vmin=2, vmax=20, cmap="cividis", aspect="auto")
        for (i, j), value in np.ndenumerate(data):
            if np.isfinite(value):
                ax.text(j, i, str(int(value)), ha="center", va="center",
                        color="white" if value < 10 else "#222222", fontweight="bold")
        ax.set(xticks=range(3), xticklabels=("0", "0,1", "0,3"), xlabel="Скорость подражания η",
               yticks=range(6), yticklabels=[f"p = {p:g}, κ = {int(k)}" for p, k in grid_rows])
        ax.set_title(family, loc="left", fontweight="bold")
        ax.grid(False)
    fig.suptitle("Предварительная карта: ширина, выбранная на validation", x=.09, ha="left", fontweight="bold")
    fig.text(.09, -.005, "Меньшая κ означает больший разброс доверия. Числа не являются доказанными оптимумами.\n"
             "Сетка n: 2, 3, 4, 6, 8, 12, 20. Политики и ширина выбраны до прежней финальной выборки.", fontsize=9, color="#555555")
    fig.tight_layout(rect=(0, .03, 1, .95))
    paths = save_figure(fig, destination / "width-trust-exploratory-map")
    plt.close(fig)
    return paths


def oriented_contrast(comparisons, cohort, family, left, right):
    for row in comparisons:
        if row.get("kind") != "within_class_width" or row.get("cohort") != cohort:
            continue
        if row.get("left_family") != family or row.get("right_family") != family:
            continue
        pair = (int(row["left_width"]), int(row["right_width"]))
        if pair == (left, right):
            return float(row["lower"]), float(row["upper"]), row
        if pair == (right, left):
            return -float(row["upper"]), -float(row["lower"]), row
    return None


def interior_checks(summary, comparisons):
    results = []
    for item in summary.get("width_confidence_sets", []):
        n = item.get("validation_selected_width")
        widths = item.get("tested_widths", [])
        if n is None or not widths:
            continue
        interior = min(widths) < n < max(widths)
        checks = [oriented_contrast(comparisons, item["cohort"], item["family"], n, edge)
                  for edge in (min(widths), max(widths))] if interior else []
        results.append(dict(cohort=item["cohort"], family=item["family"], selected_width=n,
                            interior_candidate=interior,
                            statistically_above_both_edges=bool(checks and all(c is not None and c[0] > 0 for c in checks)),
                            finite_refinement_supported=bool(checks and all(c is not None and c[0] > 0
                                and c[2].get("finite_refinement_robust") is True for c in checks)),
                            claim="finite tested grid and frozen policies; adjacent integers not tested"))
    return results


def markdown(report, *, pilot_manifest, pilot_rows, confirmation_summary, confirmation_rows,
             comparisons, interior, outputs, figures):
    summary = confirmation_summary
    primary_complete = summary.get("primary_status", summary.get("status")) == "completed"
    refinement_complete = summary.get("completed_refinement_cases", 0) == summary.get("planned_refinement_cases", 0)
    complete = summary.get("status") == "completed" and primary_complete and refinement_complete
    paths = summary.get("paths")
    family_size = summary.get("primary_family_size")
    pilot_cases = len({row["case"] for row in pilot_rows})
    csets = summary.get("width_confidence_sets", [])
    status = ("Независимая оценка и запланированное численное уточнение завершены" if complete else
              "Основная независимая оценка завершена; численное уточнение ещё не завершено" if primary_complete and not refinement_complete else
              "Независимая проверка ещё не завершена")
    lines = ["# AI Race: ширина одного политического уровня", "", f"**{status}.**",
             "", "Этот расчёт проверяет механизм, которого не было в PR №16: доверие групп к ИИ, "
             "самостоятельное исполнение на части собственного ресурса и подражание наблюдаемому результату. "
             "Физическая глубина равна одному. Во всех сравнениях сохраняется полный ресурс.", "",
             "## Статус доказательств", "",
             f"Предварительная карта содержит {pilot_cases} завершённых точек. "
             f"Бюджет поиска: {pilot_manifest.get('args', {}).get('search_paths', '?')} траекторий "
             "на исследованную политику. Бюджет проверки короткого списка: "
             f"{pilot_manifest.get('args', {}).get('validation_paths', '?')} траектории на кандидата. "
             f"Прежняя финальная оценка: {pilot_manifest.get('args', {}).get('final_paths', '?')} "
             "траекторий только для выбранных правил. "
             "Эта карта остаётся исследовательской.", "",
             f"Независимая серия использует **{paths} новых траекторий** для каждой заранее выбранной политики. "
             "Правила и кандидаты ширины заморожены по прежнему validation. "
             f"Единственная основная метрика: ожидаемый конечный ВВП. Семейство из **{family_size}** "
             "сравнений объявлено до новых результатов. Парные интервалы используют поправку Бонферрони; "
             "это приближение Стьюдента для средних, а не распределительно свободная гарантия.", "",
             f"Общий статистический бюджет ошибки {number(100 * summary.get('alpha', .05), 1)}% разделён: "
             f"{number(100 * summary.get('alpha_effect', .025), 1)}% для семейства основных эффектов и "
             f"{number(100 * summary.get('alpha_refinement', .025), 1)}% для семейства изменений при уточнении. "
             "Этот бюджет относится к GDP-сравнениям и не распространяет подтверждение на все дополнительные метрики.", "",
             "Численные уточнения проверяют выбранные политики, включая разности между ширинами. "
             "Устойчивость при конечном повышении точности не является доказанной границей ошибки "
             "относительно полной большой игры. W, гонка до порога, нижний хвост и вероятность катастрофы "
             "приведены как дополнительные описательные показатели.", "",
             "## Какие ширины пока нельзя исключить", "",
             "Множество ниже содержит ширины, которые не проиграли другой проверенной ширине "
             "по одновременным статистическим интервалам. Оно относится к найденным и замороженным "
             "правилам при указанном решателе. Это не множество глобальных оптимумов класса. "
             "Последний столбец учитывает измеренное конечное уточнение, которое не является "
             "строгой границей ошибки полной игры; до завершения уточнения он не публикуется.", "",
             "| Условия | Класс | Выбор validation | Не исключены статистически | Не исключены после конечного уточнения |",
             "| --- | --- | ---: | --- | --- |"]
    for item in csets:
        if not item.get("complete", False):
            retained = "незавершённое сравнение"
            finite_retained = "нет полного сравнения"
        else:
            retained = ", ".join(str(n) for n in item.get("statistical_set", [])) or "нет значений"
            finite_retained = (", ".join(str(n) for n in item.get("finite_refinement_supported_set", [])) or "нет значений"
                               if refinement_complete else "уточнение не завершено")
        lines.append(f"| {COHORTS.get(item['cohort'], item['cohort'])} | {item['family']} | "
                     f"{item.get('validation_selected_width', '?')} | {retained} | {finite_retained} |")
    if not csets:
        lines.append("| Результаты ещё не рассчитаны | | | | |")
    verified = [row for row in interior if row["statistically_above_both_edges"]]
    refined = [row for row in verified if row["finite_refinement_supported"]]
    lines += ["", f"На внутренней точке сетки выбор validation статистически превосходит оба края "
              f"в {len(verified)} сравнениях «условия × класс». Из них {len(refined)} также проходят "
              "записанный контроль конечного численного уточнения. "
              "Соседние целые n ещё не проверены; уникальный оптимум между узлами сетки не заявляется.", ""]
    if complete:
        interior_sets = [item for item in csets if item.get("complete")
            and item.get("finite_refinement_supported_set")
            and all(min(item["tested_widths"]) < n < max(item["tested_widths"])
                    for n in item["finite_refinement_supported_set"])]
        lines += [f"Отдельно, число сочетаний «условия × класс» с целиком внутренним набором "
                  f"кандидатов по совместным сравнениям всей сетки равно {len(interior_sets)}. "
                  "Это другой критерий: он использует все заранее объявленные парные сравнения, "
                  "а не только ширину, выбранную на validation. Поэтому внутренний набор в последнем "
                  "столбце совместим с неуспехом проверки заранее выбранного n.", ""]
    core_figure = figures / "width-gdp-confirmation.svg"
    if core_figure.exists():
        lines += [f"![Средний ВВП и ширина]({relative(core_figure, report)})", ""]
    lines += ["## Лидер вертикали полностью доверяет ИИ", "",
              "Новая контрольная серия включает p_L = 1 только у действующего лидера проверяемой "
              "экономики с правилом T. Типы и правила двух соперников сохраняются. "
              "Политические интересы лидера, страх потери контроля и саботаж продолжают действовать. "
              "Правило T берётся из базового поиска, поэтому это вмешательство в механизм, "
              "а не новый поиск лучшей T при изменённом доверии.", "",
              "Старый контроль `perfect-leader` делал доверяющими всех лидеров, включая соперников. "
              "Он сохраняется как отдельная исследовательская чувствительность и не подменяет этот опыт.", "",
              "| Сравнение | Выбор ширины | Разность средних, % | Одновременный интервал, ВВП | Численная проверка |",
              "| --- | --- | ---: | --- | --- |"]
    perfect_rows = [row for row in comparisons if row.get("kind") == "perfect_selected_width"]
    perfect_rows += [row for row in comparisons if row.get("kind") == "perfect_same_width"
                     and row.get("left_family") == "T" and row.get("right_family") == "D"
                     and row.get("left_width") == row.get("right_width") == 6]
    for row in perfect_rows:
        left_perfect = ", p_L=1" if str(row["left_case"]).startswith("perfect_leader_T") else ""
        right_perfect = ", p_L=1" if str(row["right_case"]).startswith("perfect_leader_T") else ""
        label = (f"{row['left_family']} (n={row['left_width']}{left_perfect}) − "
                 f"{row['right_family']} (n={row['right_width']}{right_perfect})")
        choice = "одинаковое n" if row["kind"] == "perfect_same_width" else "выбор validation"
        lines.append(f"| {label} | {choice} | {number(difference_percent(row), 3)} | "
                     f"[{number(row['lower'])}; {number(row['upper'])}] | {numerical_status(row)} |")
    if not perfect_rows:
        lines.append("| Сравнения ещё не рассчитаны | | | | |")
    lines += ["", "Проценты показывают точечную разность средних относительно правой конфигурации; "
              "одновременные интервалы даны в модельных единицах ВВП."]
    lines += ["", "## Зависимость от автономии и подражания", "",
              "В базовом сценарии автономная доля бюджета равна D = 0,5; T = 0; H = 0,25. "
              "Это предположение модели. Контроли дают всем нулевую либо одинаковую автономию 0,5, "
              "выключают подражание и сохраняют начальный контроль лидера 0,3. "
              "Поэтому различие классов следует читать вместе с этими параметрами.", ""]
    autonomy_rows = {row["cohort"]: row for row in comparisons
                     if row.get("kind") == "selected_width_regime"
                     and row.get("left_family") == "D" and row.get("right_family") == "T"}
    lines += ["| Условия | n у D / n у T | Разность D−T, % | Одновременный интервал, ВВП | Численная проверка |",
              "| --- | --- | ---: | --- | --- |"]
    for cohort in ("baseline", "no_imitation", "matched_zero", "matched_half", "fixed_leader_share"):
        row = autonomy_rows.get(cohort)
        if row is None:
            lines.append(f"| {COHORTS[cohort]} | ещё не рассчитано | | | |")
            continue
        lines.append(f"| {COHORTS[cohort]} | {row['left_width']} / {row['right_width']} | "
                     f"{number(difference_percent(row), 3)} | [{number(row['lower'])}; {number(row['upper'])}] | "
                     f"{numerical_status(row)} |")
    explanation = []
    matched = autonomy_rows.get("matched_half")
    if matched is not None and matched["lower"] <= 0 <= matched["upper"]:
        explanation.append("При одинаковой автономии 0,5 различие выбранных конфигураций D и T статистически не установлено.")
    baseline, no_imitation = autonomy_rows.get("baseline"), autonomy_rows.get("no_imitation")
    if baseline is not None and no_imitation is not None:
        explanation.append(
            f"При выключенном подражании точечная разность D−T равна {number(difference_percent(no_imitation), 3)}%, "
            f"в базовой серии {number(difference_percent(baseline), 3)}%. "
            "Правила и ширины в этих сериях выбирались отдельно; сравнение точечных процентов "
            "не является парным тестом причинного эффекта подражания.")
    if explanation:
        lines += ["", " ".join(explanation), ""]
    else:
        lines += [""]
    autonomy_figure = figures / "width-autonomy-controls.svg"
    if autonomy_figure.exists():
        lines += [f"![Контроли автономии]({relative(autonomy_figure, report)})", ""]
    lines += ["## Широкая предварительная карта", "",
              "Среднее доверие p = 0,2 / 0,5 / 0,8; концентрация бета-распределения κ = 2 / 20; "
              "скорость подражания η = 0 / 0,1 / 0,3. Меньшая κ означает больший разброс доверия "
              "при одинаковом среднем. На карте указана ширина, выбранная на validation. "
              "Она показывает направления для проверки и не доказывает превосходство соответствующего n.", ""]
    map_figure = figures / "width-trust-exploratory-map.svg"
    if map_figure.exists():
        lines += [f"![Предварительная карта доверия]({relative(map_figure, report)})", ""]
    lines += ["## Аналитический смысл и ограничения", "",
              "Для независимых одинаковых типов шанс хотя бы одного последователя равен "
              "1 − (1 − p)^n. При фиксированном полном ресурсе ожидаемая доля ресурса у сторонников "
              "ИИ всё равно равна p. Взвешенная масса несогласных тоже не обязана расти с n. "
              "Поэтому конечный внутренний максимум не следует из одной формулы открытия. "
              "Он может возникнуть только из конкретной динамики согласования, исполнения и обучения.", "",
              "Поиск политик ограничен выборкой конечного каталога. Технический прогноз не решает "
              "полную будущую игру обучения. Сигнал подражания является модельной атрибуцией результата; "
              "стоимость наблюдения и дополнительный шум маленьких экспериментов отдельно не калиброваны. "
              "Исследование синтетическое, с тремя одинаковыми начальными экономиками. Оно не является "
              "эмпирическим прогнозом США или Китая и не заменяет этапы Forbes, физических деревьев и межветвевых сделок. "
              "Изменение n меняет ширину всех трёх модельных экономик; две эталонные политики остаются фиксированными. "
              "Поэтому сравнение n включает изменение политической ширины соперников, а не только проверяемой страны.", "",
              "## Файлы и воспроизведение", "",
              f"- [Сводка и контрольные суммы]({relative(outputs / 'publication.json', report)}).",
              f"- [Независимые результаты по политикам]({relative(outputs / 'confirmation-metrics.csv', report)}).",
              f"- [Все основные парные сравнения]({relative(outputs / 'confirmation-comparisons.csv', report)}).",
              f"- [Множества ширин и проверка внутренних кандидатов]({relative(outputs / 'width-inference.json', report)}).",
              f"- [Предварительные результаты всех точек]({relative(outputs / 'pilot-metrics.csv', report)}).",
              f"- [Замороженные входы независимой серии]({relative(outputs / 'pilot-inputs', report)}).",
              f"- [Полные независимые траектории и проверки]({relative(outputs / 'confirmation-run', report)}).",
              "- [Постановка и протокол](v10-width-protocol.md).", "",
              "Независимую серию можно воспроизвести из опубликованных входов в новом каталоге:", "",
              "```bash", "python scripts/confirm_v10_width.py \\",
              "  --source versions/v10_width/results/pilot-inputs \\",
              "  --out out/v10-width-reproduced --mode all --workers 32", "```", "",
              "Следующая команда заново строит также широкую предварительную карту. Для неё необходим "
              "сохранённый исходный каталог всех 196 точек на server-44; в репозиторий включены компактные "
              "результаты этой карты и минимальные входы независимой серии:", "",
              "```bash", "out/venv-v10-width/bin/python scripts/report_v10_width.py \\",
              "  --pilot out/v10-width-20261213 \\",
              "  --confirmation out/v10-width-confirmation-20261213", "```", ""]
    Path(report).parent.mkdir(parents=True, exist_ok=True)
    Path(report).write_text("\n".join(lines))


def copy_reproduction_inputs(pilot, confirmation, manifest, destination, compatibility=None, *,
                             allow_partial=False):
    """Preserve exactly the inputs used by freeze_panel, plus completed paths."""
    sources = verify_confirmation_evidence(confirmation, manifest, load(confirmation / "summary.json"))
    if sources["publication_status"] != "completed" and not allow_partial:
        raise ValueError("Incomplete confirmation/refinement requires explicit allow_partial=True")
    input_root = destination / "pilot-inputs"
    input_root.mkdir(parents=True, exist_ok=True)
    source_files = manifest.get("source_files_sha256", {})
    for name, expected in source_files.items():
        source = pilot / name
        if not source.is_file() or sha(source) != expected:
            raise ValueError(f"Frozen pilot input mismatch: {source}")
        target = input_root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    raw_root = destination / "confirmation-run"
    raw_root.mkdir(parents=True, exist_ok=True)
    for name in ("manifest.json", "summary.json", "comparisons.csv"):
        if (confirmation / name).is_file():
            shutil.copyfile(confirmation / name, raw_root / name)
    for collection in ("cases", "audit"):
        for directory in sources[collection]:
            target = raw_root / collection / directory.name
            target.mkdir(parents=True, exist_ok=True)
            for name in ("protocol.json", "final-paths.npz", "result.json", "completed.json"):
                shutil.copyfile(directory / name, target / name)
    if compatibility is not None:
        if not compatibility.is_file():
            raise FileNotFoundError(compatibility)
        shutil.copyfile(compatibility, destination / "source-compatibility.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", type=Path, required=True)
    parser.add_argument("--confirmation", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "versions/v10_width/results")
    parser.add_argument("--figures", type=Path, default=ROOT / "docs/figures/v10-width")
    parser.add_argument("--report", type=Path, default=ROOT / "docs/v10-width-results.md")
    parser.add_argument("--compatibility", type=Path, help="Optional exact compatibility receipt for the additive leader-control extension")
    parser.add_argument("--allow-partial", action="store_true", help="Label an incomplete confirmation; never claim it completed")
    args = parser.parse_args()
    pmanifest, prows, map_rows, phashes = read_pilot(args.pilot)
    cmanifest, summary, crows, comparisons, chashes = read_confirmation(args.confirmation)
    if summary.get("status") != "completed" and not args.allow_partial:
        parser.error("confirmation is incomplete; pass --allow-partial only for a labelled interim report")
    refinement_complete = summary.get("completed_refinement_cases", 0) == summary.get("planned_refinement_cases", 0)
    if not refinement_complete and not args.allow_partial:
        parser.error("planned numerical refinement is incomplete; use --allow-partial for a labelled interim report")
    if summary.get("primary_status", summary.get("status")) == "completed":
        if len({row["case"] for row in crows}) != summary.get("planned_cases"):
            parser.error("completed confirmation summary disagrees with available case files")
        if len(comparisons) != summary.get("primary_family_size"):
            parser.error("completed confirmation has missing primary comparisons")
    args.out.mkdir(parents=True, exist_ok=True)
    write_csv(args.out / "pilot-metrics.csv", prows, PILOT_FIELDS)
    write_csv(args.out / "pilot-width-map.csv", [dict(row, tested_widths=" ".join(map(str, row["tested_widths"]))) for row in map_rows])
    write_csv(args.out / "confirmation-metrics.csv", crows)
    write_csv(args.out / "confirmation-comparisons.csv", comparisons)
    interior = interior_checks(summary, comparisons)
    atomic(args.out / "width-inference.json", dict(
        primary_family_size=summary.get("primary_family_size"),
        width_confidence_sets=summary.get("width_confidence_sets", []), interior_checks=interior,
        limits="Frozen rules and finite tested grid; finite refinement is not a rigorous error bound."))
    copy_reproduction_inputs(args.pilot, args.confirmation, cmanifest, args.out, args.compatibility,
                             allow_partial=args.allow_partial)
    # Keep frozen provenance and the source summary with the compact export.
    for source, name in ((args.confirmation / "manifest.json", "confirmation-manifest.json"),
                         (args.confirmation / "summary.json", "confirmation-summary.json"),
                         (args.pilot / "manifest.json", "pilot-manifest.json")):
        shutil.copyfile(source, args.out / name)
    figures = confirmation_figures(crows, args.figures)
    figures += pilot_map_figure(map_rows, args.figures)
    markdown(args.report, pilot_manifest=pmanifest, pilot_rows=prows,
             confirmation_summary=summary, confirmation_rows=crows, comparisons=comparisons,
             interior=interior, outputs=args.out, figures=args.figures)
    atomic(args.out / "publication.json", dict(
        status="completed" if summary.get("status") == "completed" and refinement_complete else "partial",
        scope="Synthetic single political level; GDP-only independent confirmation of frozen policies",
        pilot_cases=len({row["case"] for row in prows}), confirmation_cases=len({row["case"] for row in crows}),
        confirmation_paths=summary.get("paths"), primary_family_size=summary.get("primary_family_size"),
        pilot_git_head=pmanifest.get("git_head"), confirmation_git_head=cmanifest.get("runtime", {}).get("git_head"),
        report_script_sha256=sha(__file__), source_pilot_result_sha256=phashes,
        source_confirmation_result_sha256=chashes,
        exported_sha256={path.relative_to(args.out).as_posix(): sha(path) for path in sorted(args.out.rglob("*")) if path.is_file() and path.name != "publication.json"},
        figures_sha256={path.name: sha(path) for path in figures}, report_sha256=sha(args.report),
        limitations=["Heuristic policy search", "Intermediate integer widths not tested",
                     "Finite numerical refinement is not an exact-game error bound",
                     "The pilot map is exploratory", "W, race and tails are descriptive"]
    ))
    print(json.dumps(dict(report=str(args.report), exported=str(args.out), figures=len(figures),
                         pilot_cases=len({row["case"] for row in prows}),
                         confirmation_cases=len({row["case"] for row in crows})), ensure_ascii=False))


if __name__ == "__main__":
    main()
