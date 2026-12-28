#!/usr/bin/env python3
"""Scientific figure made from the frozen CSV, with no recomputed simulations."""

import csv
from pathlib import Path
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np


def main():
    root = Path(__file__).resolve().parents[1]
    source = root / 'benchmarks/v10/russia/frontier.csv'
    rows = list(csv.DictReader(source.open()))
    rows = [r for r in rows if float(r['target_probability']) == .5]
    output = root / 'docs/figures/v10'
    output.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 10, 'svg.fonttype': 'none'})
    fig, axes = plt.subplots(1, 3, figsize=(13.2, 4.7), constrained_layout=True)
    gaps = [2., 3., 5., 8., 12.]
    rivals = [.2, .4, .6, .8]
    last = None
    for ax, focus in zip(axes[:2], [False, True]):
        matrix = np.full((len(gaps), len(rivals)), np.nan)
        for r in rows:
            if (r['focus'] == str(focus) and float(r['chips']) == float(r['power']) == 1.):
                matrix[gaps.index(float(r['initial_gap'])), rivals.index(float(r['rival_w']))] = (
                    float(r['w_point']) if r['w_point'] else np.nan)
        last = paint(ax, matrix, rivals, [int(g) for g in gaps])
        ax.set_title('Распределение между 4 целями' if not focus else 'Концентрация на 1 цели', pad=12)
        ax.set_xlabel('W обоих соперников')
        ax.set_ylabel('Начальный разрыв ресурсов')
    inputs = [.3, .6, 1.]
    matrix = np.full((3, 3), np.nan)
    for r in rows:
        if r['focus'] == 'True' and float(r['initial_gap']) == 5. and float(r['rival_w']) == .6:
            matrix[inputs.index(float(r['power'])), inputs.index(float(r['chips']))] = (
                float(r['w_point']) if r['w_point'] else np.nan)
    last = paint(axes[2], matrix, inputs, inputs)
    axes[2].set_title('Ограничения при разрыве 5×', pad=12)
    axes[2].set_xlabel('Доступ к чипам')
    axes[2].set_ylabel('Доступ к электричеству')
    fig.colorbar(last, ax=axes, label='Оценка минимального W для шанса 50%', shrink=.75)
    fig.suptitle('Одна и та же узкая цель: карта условных порогов', fontsize=15)
    fig.text(.01, -.025, 'Синтетический сценарий, не прогноз России. ×: W > 1. Шоки и интервалы: frontier.csv; правило ничьей строгое.', fontsize=9)
    fig.savefig(output / 'russia-frontier.svg', bbox_inches='tight')
    fig.savefig(output / 'russia-frontier.png', dpi=180, bbox_inches='tight')
    print(str(output / 'russia-frontier.svg'))


def paint(ax, values, xs, ys):
    cmap = plt.get_cmap('viridis').copy()
    cmap.set_bad('#ececec')
    image = ax.imshow(values, cmap=cmap, vmin=0., vmax=1., aspect='auto')
    ax.set_xticks(range(len(xs)), [str(x) for x in xs])
    ax.set_yticks(range(len(ys)), [str(y) for y in ys])
    for y in range(len(ys)):
        for x in range(len(xs)):
            value = values[y, x]
            label = '×' if np.isnan(value) else f'{value:.2f}'
            ax.text(x, y, label, ha='center', va='center', color='#333' if np.isnan(value) or value > .65 else 'white', fontsize=10)
    return image


if __name__ == '__main__':
    main()
