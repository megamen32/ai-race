#!/usr/bin/env python3
"""Frozen-policy, paired evidence about the first loss after a course change.

This supplements the original fixed-turn report without changing its runner,
selection, source, or already-running experiments. The result is conditional
on the two declared schedules, not a universal critical number of turns.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from versions.v10.statistics_v10 import paired_mean_ci


def boundary_indices(course: np.ndarray) -> list[int]:
    """Last observed year of each course, including the initial course."""
    if course.ndim != 2 or not np.all(course == course[0]):
        raise ValueError('The fixed-turn crossing audit requires a shared deterministic schedule')
    count = np.cumsum(course[0]).astype(int)
    return [int(np.flatnonzero(count == k)[-1]) for k in range(int(count[-1]) + 1)]


def compare_boundaries(gdp: np.ndarray, course: np.ndarray, *, family_size: int = 34) -> dict:
    """gdp is [D/T/H, paths, years], all evaluated with common random numbers."""
    if gdp.ndim != 3 or gdp.shape[0] != 3 or gdp.shape[1:] != course.shape:
        raise ValueError('Expected paired D/T/H annual GDP and a matching course tape')
    boundaries = boundary_indices(course)
    rows = []
    for k, t in enumerate(boundaries):
        comparisons = {}
        for label, other in (('T-D', 0), ('T-H', 2)):
            a, b = gdp[1, :, t], gdp[other, :, t]
            comparisons[label] = dict(
                pointwise=paired_mean_ci(a, b),
                simultaneous=paired_mean_ci(a, b, family_size=family_size),
                relative_difference=float(a.mean()/b.mean()-1),
            )
        rows.append(dict(turn=k, year=t+1, comparisons=comparisons,
                         mean_gdp=dict(zip(('D','T','H'), map(float, gdp[:, :, t].mean(axis=1))))))
    first_losses = {}
    for label in ('T-D','T-H'):
        losses = [r for r in rows if r['comparisons'][label]['simultaneous']['upper'] < 0]
        first = losses[0] if losses else None
        wins_before = [r for r in rows if first and r['turn'] < first['turn']
                       and r['comparisons'][label]['simultaneous']['lower'] > 0]
        first_losses[label] = dict(
            first_confirmed_loss_turn=first['turn'] if first else None,
            first_confirmed_loss_year=first['year'] if first else None,
            confirmed_earlier_advantage=bool(wins_before),
            interpretation=('confirmed reversal within this schedule' if wins_before else
                            'loss observed without a confirmed earlier advantage' if first else
                            'no statistically confirmed loss in this schedule'),
        )
    return dict(boundaries=rows, first_losses=first_losses,
                simultaneous_family_size=family_size,
                observation='GDP in the last observed year of each course, before the next change')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--selection', type=Path, required=True)
    p.add_argument('--out', type=Path, default=Path('benchmarks/v10/turn-crossings'))
    p.add_argument('--paths', type=int, default=1024)
    p.add_argument('--workers', type=int, default=8)
    p.add_argument('--model', choices=('initial','coalition'), default='initial')
    a = p.parse_args()
    if a.model == 'initial':
        from versions.v10.engine import Config, Evaluator, METRICS, TRACE_FIELDS
        from versions.v10.politics import catalog
        from scripts.run_v10_study import REFERENCE, SEEDS, atomic
    else:
        from versions.v10_coalition.engine import Config, Evaluator, METRICS, TRACE_FIELDS
        from versions.v10_coalition.politics import catalog
        from scripts.run_v10_coalition_study import REFERENCE, SEEDS, atomic
    selection = json.loads(a.selection.read_text())
    cfg = Config(**selection['config'])
    chosen = selection['selected']['gdp']
    rules = catalog()
    # This is the same held-out extension used by the original turn experiment.
    seed = SEEDS['final'] ^ 0x5455524e
    a.out.mkdir(parents=True, exist_ok=True)
    summaries = []
    fields = ('gdp','R','current_actual','current_plan','course_change')
    for turns in (5,10):
        evaluator = Evaluator(replace(cfg, forced_turns=turns), paths=a.paths, seed=seed, workers=a.workers)
        raw, trace = evaluator.evaluate([[rules[chosen[f]['id']], REFERENCE, REFERENCE]
                                       for f in ('D','T','H')], trace=True)
        focal = np.take(trace[:, :, :, 0, :], [TRACE_FIELDS.index(f) for f in fields], axis=-1)
        course = focal[0, :, :, fields.index('course_change')]
        if not np.all(focal[:, :, :, fields.index('course_change')] == course):
            raise ArithmeticError('A political rule changed the exogenous turn schedule')
        npz = a.out / f'turns-{turns}.npz'
        np.savez_compressed(npz, annual=focal, fields=fields, final=raw[:, :, 0, :],
                            metrics=METRICS, families=('D','T','H'), seed=np.uint64(seed))
        summaries.append(dict(turns=turns, **compare_boundaries(focal[:, :, :, 0], course),
                              raw_file=npz.name, sha256=hashlib.sha256(npz.read_bytes()).hexdigest(),
                              manifest=evaluator.manifest()))
    atomic(a.out/'summary.json', dict(
        schema='v10-course-crossings-v1', model=a.model, paths=a.paths,
        frozen_selection_sha256=hashlib.sha256(a.selection.read_bytes()).hexdigest(),
        runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        rules={f:chosen[f]['rule'] for f in ('D','T','H')}, rows=summaries,
        scope='No reselection. Paired frozen policies and two fixed schedules. No universal turning-point claim.',
    ))
    print(json.dumps({'status':'completed','out':str(a.out)}))


if __name__ == '__main__':
    main()
