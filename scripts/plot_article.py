#!/usr/bin/env python3
"""Draw article figures from saved v9 results; never execute the model.

Run from the repository root: python scripts/plot_article.py
The JSON receipt preserves exact source hashes, selections and derived values.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from fractions import Fraction
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.ticker import FuncFormatter
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "benchmarks/solver/project-valued-stable-20261212"
DEFAULT_OUTPUT = ROOT / "docs/figures/article-v9-stable"
PURPLE = "#6841C5"
GREEN = "#148465"
INK = "#242332"
MUTED = "#5C6270"
GRID = "#E7E8EE"
HORIZONS = (6, 12, 24)
FEES = (0.0, 0.02, 0.1)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def relative(path: Path) -> str:
    return str(path.resolve().relative_to(ROOT))


def ru(value: float, digits: int = 2, signed: bool = False) -> str:
    text = f"{value:+.{digits}f}" if signed else f"{value:.{digits}f}"
    return text.replace(".", ",").replace("-", "−")


def rational(value: dict) -> Fraction:
    result = Fraction(int(value["numerator"]), int(value["denominator"]))
    if float(result) != value["decimal"]:
        raise ValueError("Stored decimal does not match the rational coefficient")
    return result


def rational_receipt(value: Fraction) -> dict:
    return {
        "numerator": str(value.numerator),
        "denominator": str(value.denominator),
        "decimal": float(value),
    }


def style() -> None:
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "font.size": 16,
        "text.color": INK,
        "axes.labelcolor": INK,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.spines.left": False,
        "axes.spines.bottom": False,
        "axes.unicode_minus": True,
        "svg.fonttype": "none",
        "svg.hashsalt": "ai-race-article-v9",
    })


def header(fig, title: str, subtitle: str) -> None:
    fig.text(0.10, 0.96, title, va="top", fontsize=28,
             fontweight="bold", linespacing=1.12)
    fig.text(0.10, 0.835, subtitle, va="top", fontsize=15.5, color=MUTED)


def plain_axes(ax) -> None:
    ax.set_axisbelow(True)
    ax.grid(axis="y", color=GRID, linewidth=1)
    ax.tick_params(length=0, pad=9)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda x, _: ru(x, 1)))


def save(fig, output: Path, stem: str, title: str, description: str) -> list[Path]:
    paths = [output / f"{stem}.png", output / f"{stem}.svg"]
    fig.savefig(paths[0], dpi=200, metadata={"Software": "ai-race/scripts/plot_article.py"})
    fig.savefig(paths[1], metadata={
        "Date": None,
        "Creator": "ai-race/scripts/plot_article.py",
        "Title": title,
        "Description": description,
    })
    plt.close(fig)
    return paths


def local_veto(data: dict, output: Path) -> tuple[dict, list[Path]]:
    mode = data["public_best_mode"]
    vetoes = [v for v in data["veto_groups"] if v["unilateral_veto"]]
    if len(vetoes) != 1:
        raise ValueError("Expected one necessary resource holder in the local example")
    veto = vetoes[0]
    player = veto["player"]
    pause = 3
    partition = data["partition"]
    intercept = rational(partition["money"][mode][player]) - rational(partition["money"][pause][player])
    slope = rational(partition["power"][mode][player]) - rational(partition["power"][pause][player])
    crossing = -intercept / slope
    if slope >= 0 or crossing != rational(veto["weakly_prefers_pause_region"]["lower"]):
        raise ValueError("The plotted crossing must equal the exact veto boundary")
    gain = data["public_net_gain_per_fund"]
    reference = data["influence_reference"]
    reference_utility = float(intercept) + reference * float(slope)
    expected = data["private_utility_vs_pause_at_reference"][mode][player]
    if not np.isclose(reference_utility, expected, rtol=0, atol=1e-14):
        raise ValueError("Private-utility coefficients fail the stored reference check")

    fig = plt.figure(figsize=(9, 8.6))
    header(fig, "Стране выгодно.\nДержателю ресурса нет.",
           f"Один проект, фиксированный прогноз на {data['forecast']['horizon']} лет")
    fig.text(0.14, 0.762, "Выигрыш к паузе, в единицах годового фонда", fontsize=14.7, color=MUTED)
    ax = fig.add_axes((0.14, 0.285, 0.81, 0.45))
    plain_axes(ax)
    x = np.linspace(0, 1.55, 250)
    ax.axvspan(float(crossing), x[-1], color=PURPLE, alpha=0.055)
    ax.axhline(0, color="#8E919C", linewidth=1.2)
    ax.plot(x, np.full_like(x, gain), color=GREEN, linewidth=3.8)
    ax.plot(x, float(intercept) + float(slope) * x, color=PURPLE, linewidth=3.8)
    ax.axvline(float(crossing), color=PURPLE, linestyle=(0, (3, 4)), linewidth=1.5, alpha=0.8)
    ax.scatter([float(crossing)], [0], color=PURPLE, s=75, zorder=5)
    ax.text(0.035, gain + 0.058, f"Обществу: {ru(gain, 3, True)} фонда",
            color=GREEN, fontsize=18, fontweight="bold")
    ax.text(0.035, -0.265,
            f"Держателю:\n≈ {ru(float(intercept), 3)} − {ru(abs(float(slope)), 3)} × λ",
            color=PURPLE, fontsize=17, linespacing=1.35)
    ax.annotate(f"Порог отказа\nλ = {ru(float(crossing), 3)}",
                xy=(float(crossing), 0), xytext=(1.03, 0.23),
                fontsize=17, color=PURPLE, linespacing=1.3,
                arrowprops={"arrowstyle": "-", "color": PURPLE, "lw": 1.1})
    ax.text(1.05, -0.36, "Выгоднее\nотказаться", color=PURPLE, fontsize=16)
    ax.set(xlim=(0, x[-1]), ylim=(-0.43, 0.9), xticks=[0, 0.5, 1, 1.5], yticks=[-0.4, 0, 0.4, 0.8])
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: ru(v, 1)))
    ax.set_xlabel("Насколько дорог контроль для держателя: λ", fontsize=16, labelpad=15)
    fig.text(0.10, 0.115,
             "Полезность выражена денежным эквивалентом\nпри фиксированном прогнозе.",
             fontsize=13.8, color=MUTED, linespacing=1.45)
    total = sum(data["control"])
    fig.text(0.10, 0.035,
             f"У держателя {veto['control_units']} из {total} единиц контроля. Для решения нужны {veto['required_units']}.",
             fontsize=13.8, color=MUTED)
    receipt = {
        "country": data["country"], "scenario": data["scenario"],
        "mode": mode, "mode_name": data["public_best_mode_name"],
        "player": player, "control_units": veto["control_units"],
        "required_units": veto["required_units"],
        "public_value_per_fund": gain,
        "private_utility_vs_pause": "intercept + slope * lambda",
        "intercept": rational_receipt(intercept), "slope": rational_receipt(slope),
        "veto_boundary": rational_receipt(crossing),
        "lambda_at_boundary": "The fixed tie convention selects the compensated project at the boundary; pause above it.",
        "reference_lambda": reference, "private_value_at_reference": reference_utility,
        "forecast": data["forecast"],
        "unit": "Monetary-equivalent utility divided by the current unborrowed annual strategic fund; all differences are versus pause.",
        "precision": "Exact rational differences of stored binary-float coefficients; underlying macro forecast is numerical.",
    }
    paths = save(fig, output, "local-veto", "Общественная выгода и частный отказ",
                 "Общественная ценность проекта и денежный эквивалент полезности необходимого держателя ресурса при фиксированном прогнозе.")
    return receipt, paths


def rule_gains(data: dict, output: Path) -> tuple[dict, list[Path]]:
    rows = {}
    for row in data["coordination"]:
        if row["valuation"] == "macro" and row["countries"] == ["USA", "CHN", "RUS"]:
            key = row["horizon"], row["fee"]
            if key in rows:
                raise ValueError(f"Duplicate coordination cell: {key}")
            rows[key] = row
    if set(rows) != {(h, f) for h in HORIZONS for f in FEES}:
        raise ValueError("Expected exactly the nine requested coordination cells")
    matrix = np.zeros((3, 3))
    cells = []
    for i, horizon in enumerate(HORIZONS):
        for j, fee in enumerate(FEES):
            row = rows[horizon, fee]
            aggregate = row["validation"]["sum_final_gdp"]["aggregate"]
            mean, baseline = aggregate["mean_difference"], aggregate["baseline_mean"]
            se = aggregate["paired_standard_error"]
            pct = 100 * mean / baseline
            noise = mean != 0 and se is not None and abs(mean) <= 1.96 * se
            matrix[i, j] = pct
            cells.append({
                "horizon": horizon, "rule_change_fee_fraction_of_fund": fee,
                "countries": row["countries"], "selection_paths": row["paths"],
                "heldout_paths": row["heldout_paths"],
                "candidate_mean": aggregate["candidate_mean"], "baseline_mean": baseline,
                "paired_mean_difference": mean, "paired_standard_error": se,
                "gain_percent": pct,
                "approximate_difference_interval_as_baseline_percent": None if se is None else
                    [100 * (mean - 1.96 * se) / baseline, 100 * (mean + 1.96 * se) / baseline],
                "indistinguishable_from_zero_by_1_96_se": noise,
            })
    if not np.isfinite(matrix).all():
        raise ValueError("Non-finite heatmap value")
    fig = plt.figure(figsize=(9, 8.6))
    header(fig, "Когда гибкие правила\nдают больше", "Итоговый ВВП трёх модельных стран, через 60 лет")
    fig.text(0.57, 0.768, "Цена смены правила, % годового фонда", fontsize=14.7,
             ha="center", color=MUTED)
    fig.text(0.082, 0.712, "Окно\nоценки", fontsize=14.7, color=MUTED,
             ha="left", va="top", linespacing=1.35)
    ax = fig.add_axes((0.25, 0.275, 0.69, 0.43))
    cmap = LinearSegmentedColormap.from_list("article_v9_gain", ["#F6F3FC", "#B69CE7", PURPLE])
    ax.imshow(matrix, cmap=cmap, vmin=0, vmax=10, aspect="auto")
    ax.set_xticks(range(3), [f"{round(fee * 100)}%" for fee in FEES], fontsize=19)
    ax.set_yticks(range(3), ["6 лет", "12 лет", "24 года"], fontsize=18)
    ax.xaxis.tick_top()
    ax.tick_params(length=0, pad=14)
    for cell in cells:
        i, j = HORIZONS.index(cell["horizon"]), FEES.index(cell["rule_change_fee_fraction_of_fund"])
        value = cell["gain_percent"]
        label = "0%" if value == 0 else ru(value, 3 if abs(value) < 0.1 else 2, True) + "%"
        if cell["indistinguishable_from_zero_by_1_96_se"]:
            label += "*"
        ax.text(j, i, label, ha="center", va="center", fontsize=25, fontweight="bold",
                color="white" if value >= 6 else INK)
    for edge in (0.5, 1.5):
        ax.axhline(edge, color="white", linewidth=5)
        ax.axvline(edge, color="white", linewidth=5)
    noisy = [c for c in cells if c["indistinguishable_from_zero_by_1_96_se"]]
    if len(noisy) != 1:
        raise ValueError("Expected one nonzero difference indistinguishable from noise")
    fig.text(0.10, 0.188,
             f"{ru(noisy[0]['gain_percent'], 3, True)}%* неотличимы от случайного шума.\n"
             "0%: поиск выбрал постоянное правило.",
             fontsize=14.8, color=MUTED, linespacing=1.45)
    counts = {(r["paths"], r["heldout_paths"]) for r in rows.values()}
    if len(counts) != 1:
        raise ValueError("Selection/validation sample sizes differ across the heatmap")
    selection, heldout = counts.pop()
    fig.text(0.10, 0.058,
             f"Лучшее из 225 общих правил против лучшего из 9 постоянных.\n"
             f"Выбор: {selection} траекторий. Проверка: {heldout:,} новых.".replace(",", " "),
             fontsize=13.4, color=MUTED, linespacing=1.45)
    receipt = {
        "statistic": "100 * heldout paired mean difference / heldout constant-rule baseline mean",
        "objective": "sum_final_gdp", "valuation": "macro", "simulation_years": 60,
        "comparison": "Best common rule among 225 candidates versus best common constant rule among 9, selected on training paths then held fixed on heldout paths.",
        "scope": "Same rule in all three countries; not all joint profiles and not a Nash certificate.",
        "design_metadata_source": "README.md in the input directory",
        "horizons": list(HORIZONS), "fee_fractions": list(FEES),
        "noise_criterion": "Nonzero mean difference has abs(mean_difference) <= 1.96 * paired_standard_error.",
        "cells": cells,
    }
    paths = save(fig, output, "rule-gains", "Преимущество общих условных правил",
                 "Независимая проверка выбранных общих правил. Проценты прироста суммарного конечного ВВП относительно постоянного общего правила.")
    return receipt, paths


def technology_threshold(csv_path: Path, mechanism: dict, output: Path) -> tuple[dict, list[Path]]:
    chosen = {}
    with csv_path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            if row["country"] != "USA" or row["mode"] != "compensated" or float(row["research_offset"]) != -1:
                continue
            key = row["environment"], int(row["horizon"])
            if key in chosen:
                raise ValueError(f"Duplicate threshold row: {key}")
            row = {k: (int(v) if k == "horizon" else float(v)
                       if k in {"research_offset", "accumulated_research", "expected_net_pv_per_fund",
                                "successful_net_pv_per_fund", "expected_transfer_per_fund", "productive_probability"}
                       else v) for k, v in row.items()}
            matched = [r for r in mechanism["threshold_values"]
                       if r["environment"] == row["environment"] and r["horizon"] == row["horizon"]
                       and r["country"] == row["country"] and r["research_offset"] == row["research_offset"]
                       and r["mode"] == row["mode"]]
            if matched != [row]:
                raise ValueError("CSV threshold values must exactly match mechanism.json")
            chosen[key] = row
    expected = {(e, h) for e in ("base", "no_jumps") for h in HORIZONS}
    if set(chosen) != expected:
        raise ValueError("Expected six threshold rows at offset=-1 in compensated mode")
    values = {e: [chosen[e, h]["expected_net_pv_per_fund"] for h in HORIZONS]
              for e in ("base", "no_jumps")}
    fig = plt.figure(figsize=(9, 8.6))
    header(fig, "Технологические скачки\nменяют цену проекта", "Те же начальные ресурсы, со скачками и без них")
    fig.text(0.14, 0.762, "Чистая ценность, в единицах годового фонда", fontsize=14.7, color=MUTED)
    ax = fig.add_axes((0.14, 0.285, 0.81, 0.45))
    plain_axes(ax)
    x = np.arange(len(HORIZONS))
    for env, dx, color, label in (("base", -0.19, PURPLE, "Со скачками"),
                                   ("no_jumps", 0.19, GREEN, "Без скачков")):
        bars = ax.bar(x + dx, values[env], width=0.33, color=color, label=label, zorder=3)
        for bar, value in zip(bars, values[env]):
            ax.text(bar.get_x() + bar.get_width() / 2,
                    value + (0.18 if value >= 0 else -0.18), ru(value, 2, True),
                    ha="center", va="bottom" if value >= 0 else "top", color=color,
                    fontsize=18, fontweight="bold")
    ax.axhline(0, color="#9697A0", linewidth=1.2, zorder=2)
    ax.set(xticks=x, xticklabels=["6 лет", "12 лет", "24 года"], ylim=(-1.5, 11),
           yticks=[0, 2, 4, 6, 8, 10], xlim=(-0.65, 2.65))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: ru(value, 0)))
    ax.tick_params(axis="x", labelsize=18)
    ax.set_xlabel("На сколько лет смотрит оценка проекта", fontsize=16, labelpad=15)
    ax.legend(loc="upper left", ncol=2, fontsize=15.5, frameon=False,
              handlelength=1, columnspacing=1.7, borderaxespad=0.5)
    fig.text(0.10, 0.115,
             "До первого порога не хватает 1 модельной единицы исследований.\n"
             "Один проект с компенсацией; учтены затраты и шанс исполнения.",
             fontsize=13.4, color=MUTED, linespacing=1.45)
    fig.text(0.10, 0.035, "Искусственно выбранное состояние модели США.",
             fontsize=13.2, color=MUTED)
    receipt = {
        "selection": {"country": "USA", "mode": "compensated", "research_offset": -1.0},
        "unit": mechanism["unit"], "statistic": "expected_net_pv_per_fund",
        "forecast": mechanism["forecast"], "scope": mechanism["scope"],
        "threshold_sweep": mechanism["threshold_sweep"],
        "all_selected_csv_rows_exactly_match_mechanism_json": True,
        "rows": [chosen[e, h] for e in ("base", "no_jumps") for h in HORIZONS],
        "jump_contribution_per_fund": [values["base"][i] - values["no_jumps"][i] for i in range(3)],
    }
    paths = save(fig, output, "technology-threshold", "Как технологические скачки меняют ценность проекта",
                 "Ожидаемая чистая ценность компенсированного проекта в одной и той же модельной точке за единицу исследований до первого порога.")
    return receipt, paths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    source, output = args.input.resolve(), args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    names = ["local-veto.json", "summary.json", "mechanism.json", "threshold-values.csv", "README.md"]
    sources = [{"path": relative(source / name), "sha256": sha256(source / name)} for name in names]
    veto = json.loads((source / "local-veto.json").read_text())
    summary = json.loads((source / "summary.json").read_text())
    mechanism = json.loads((source / "mechanism.json").read_text())
    style()
    figures, files = {}, []
    for name, result in (
        ("local_veto", local_veto(veto, output)),
        ("rule_gains", rule_gains(summary, output)),
        ("technology_threshold", technology_threshold(source / "threshold-values.csv", mechanism, output)),
    ):
        figures[name], created = result
        files.extend(created)
    manifest = {
        "schema": "ai-race.article-v9.figures.v1",
        "reproduce": "python scripts/plot_article.py",
        "script": {"path": relative(Path(__file__)), "sha256": sha256(Path(__file__))},
        "runtime": {"python": sys.version.split()[0], "matplotlib": matplotlib.__version__,
                    "numpy": np.__version__, "font": "DejaVu Sans"},
        "method": "Replot saved data only. No model evaluation or simulation.",
        "model_source_commit": summary["model_source_commit"],
        "sources": sources, "figures": figures,
        "artifacts": [{"path": relative(path), "sha256": sha256(path)} for path in files],
    }
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"output": relative(output), "files": [p.name for p in files] + ["manifest.json"],
                      "veto_boundary": figures["local_veto"]["veto_boundary"]["decimal"],
                      "all_threshold_rows_verified": True}, ensure_ascii=False))


if __name__ == "__main__":
    main()
