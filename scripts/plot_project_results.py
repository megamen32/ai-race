#!/usr/bin/env python3
"""Plot the frozen project-institution experiment; never rerank held-out data."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
import numpy as np


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("plot already exists")
    results = json.loads(args.input.read_text())
    horizons, costs = [6, 12, 24], [0., .02, .10]
    values = np.full((3, 3), np.nan)
    uncertain = np.zeros((3, 3), dtype=bool)
    for row in results["coordination"]:
        if row["valuation"] != "macro" or len(row["countries"]) != 3:
            continue
        aggregate = row["validation"]["sum_final_gdp"]["aggregate"]
        cell = horizons.index(row["horizon"]), costs.index(row["fee"])
        values[cell] = 100*aggregate["mean_difference"]/aggregate["baseline_mean"]
        se = aggregate["paired_standard_error"]
        uncertain[cell] = (values[cell] != 0 and se is not None
                           and abs(aggregate["mean_difference"]) <= 1.96*se)
    if not np.isfinite(values).all():
        raise ValueError("All nine predeclared cells are required")
    fig, ax = plt.subplots(figsize=(10.8, 5.4), facecolor="white")
    colors = LinearSegmentedColormap.from_list("project_gain", ["#f0edf7", "#bca1ef", "#6340a6"])
    ax.imshow(values, cmap=colors, vmin=0, vmax=10, aspect="auto")
    ax.set_xticks(range(3), ["Бесплатно", "2% бюджета проекта", "10% бюджета проекта"])
    ax.set_yticks(range(3), ["Оценка на 6 лет", "Оценка на 12 лет", "Оценка на 24 года"])
    ax.tick_params(length=0, labelsize=11, pad=10)
    for spine in ax.spines.values():
        spine.set_visible(False)
    for i, j in np.ndindex(values.shape):
        value = values[i, j]
        decimals = 3 if abs(value) < .1 else 2
        label = "0%" if value == 0 else f"{value:+.{decimals}f}%"
        if uncertain[i, j]:
            label += "*"
        ax.text(j, i, label.replace(".", ","), ha="center", va="center",
                fontsize=21, fontweight="bold", color="white" if value > 5 else "#32214b")
    ax.set_title("Когда условные правила дают больше выпуска", fontsize=18, loc="left", pad=48)
    fig.text(.233, .835, "Плата за изменение действующего правила", fontsize=11, color="#5a5168")
    fig.text(.03, .14, "Преимущество по суммарному конечному ВВП трёх модельных стран.\n"
             "Сравнение с лучшим постоянным общим правилом при том же окне оценки.", fontsize=10)
    fig.text(.03, .055, "225 правил · выбор на 256 траекториях · проверка на 4 096 новых · экономика на 60 лет\n"
             "0%: выбрано постоянное правило.  * Разница не отделяется от случайного шума.",
             fontsize=9, color="#625a6c")
    fig.subplots_adjust(left=.23, right=.97, top=.79, bottom=.26)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out, dpi=170, facecolor=fig.get_facecolor())
    plt.close(fig)


if __name__ == "__main__":
    main()
