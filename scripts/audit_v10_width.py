#!/usr/bin/env python3
"""Measure political approximation effects on paired complete trajectories.

Small-node exact comparisons cover the *joint* approximation (pivotal power and
coup search), not merely primitive parity. Large-node permutation and nested
coup-ordering budgets measure partial convergence, not a rigorous error bound.
That limitation is retained in the audit; no winner certification is emitted.
"""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from versions.v10_width.engine import Config, Evaluator, METRICS
from versions.v10_coalition.politics import Rule
from scripts.run_v10_width_study import atomic, save_npz, now, summarize
from versions.v10.statistics_v10 import paired_mean_ci, paired_quantile_ci

FAMILIES = ('D', 'T', 'H')
INDEX = {name: index for index, name in enumerate(METRICS)}
POLICIES = (Rule(s=.5, r=.51, te=4), Rule(s=.3, purge=True, r=0., te=0),
            Rule(s=.67, r=.51, te=4, se=.3, tau=2))
REFERENCE = Rule(s=.67, r=.51, te=4)
AUTONOMY = np.asarray([[.5, .5, .5], [0., .5, .5], [.25, .5, .5]])
AUDIT_SEED = 15048258977233980701


def compare(raw, reference):
    result = {}
    for i, family in enumerate(FAMILIES):
        a, b = raw[i], reference[i]
        result[family] = dict(
            relative_mean_gdp_error=float((a[:, INDEX['gdp']].mean() - b[:, INDEX['gdp']].mean())
                                          / b[:, INDEX['gdp']].mean()),
            gdp_error=paired_mean_ci(a[:, INDEX['gdp']], b[:, INDEX['gdp']]),
            race_error=paired_mean_ci(a[:, INDEX['race_win']], b[:, INDEX['race_win']]),
            W_error=paired_mean_ci(a[:, INDEX['W']], b[:, INDEX['W']]),
            p5_error=paired_quantile_ci(a[:, INDEX['gdp']], b[:, INDEX['gdp']],
                                       q=.05, n_bootstrap=500, seed=20013))
    contrasts = {}
    for other in (0, 1):
        a = raw[2, :, INDEX['gdp']] - raw[other, :, INDEX['gdp']]
        b = reference[2, :, INDEX['gdp']] - reference[other, :, INDEX['gdp']]
        contrasts['H-' + FAMILIES[other]] = dict(
            reference_mean=float(b.mean()), approximate_mean=float(a.mean()),
            point_sign_preserved=bool(np.sign(a.mean()) == np.sign(b.mean())),
            error=paired_mean_ci(a, b))
    return dict(regimes=result, regime_difference_error=contrasts)


def run(out, *, paths=32, workers=4, years=20, horizon=6, samples=(128, 512, 2048),
        small_widths=(4, 6), wide_widths=(8, 12, 20), coup_budgets=(2, 8, 32)):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    started = time.monotonic()
    base = Config(years=years, horizon=horizon, trust_mean=.5, trust_concentration=2., imitation_eta=.1)
    source = Evaluator(base, paths=paths, seed=AUDIT_SEED, workers=workers).manifest()
    protocol = dict(seed=AUDIT_SEED, paths=paths, years=years, horizon=horizon,
                    samples=samples, small_widths=small_widths, wide_widths=wide_widths,
                    coup_budgets=coup_budgets,
                    source_sha256=source['source_sha256'], policies=[r.describe() for r in POLICIES])
    atomic(out / 'protocol.json', protocol)

    def evaluate(cfg, label):
        atomic(out / 'progress.json', dict(status='running', current=label, updated=now(),
                                           elapsed_seconds=time.monotonic() - started))
        print(json.dumps(dict(event='audit_start', case=label, at=now())), flush=True)
        evaluator = Evaluator(cfg, paths=paths, seed=AUDIT_SEED, workers=workers)
        raw = evaluator.evaluate([[rule, REFERENCE, REFERENCE] for rule in POLICIES],
                                 autonomy=AUTONOMY)[:, :, 0, :]
        save_npz(out / (label + '.npz'), focal=raw, metrics=METRICS)
        return raw

    for actors in small_widths:
        exact = evaluate(replace(base, actors=actors, exact_limit=6), f'n{actors}-exact')
        for count in samples:
            approximate = evaluate(replace(base, actors=actors, exact_limit=2, shapley_samples=count),
                                   f'n{actors}-forced-approx-{count}')
            rows.append(dict(actors=actors, samples=count, reference='exact small-node process',
                             **compare(approximate, exact)))
            atomic(out / 'partial.json', dict(rows=rows, protocol=protocol))
        coup = {budget: evaluate(replace(base, actors=actors, exact_limit=2,
                                 shapley_samples=max(samples), coup_orderings=budget),
                                 f'n{actors}-coup-{budget}') for budget in coup_budgets}
        for budget, raw in coup.items():
            rows.append(dict(actors=actors, coup_orderings=budget, samples=max(samples),
                             reference='exact small-node process', **compare(raw, exact)))
        atomic(out / 'partial.json', dict(rows=rows, protocol=protocol))
    for actors in wide_widths:
        raw = {count: evaluate(replace(base, actors=actors, shapley_samples=count),
                               f'n{actors}-sampled-{count}') for count in samples}
        reference = raw[max(samples)]
        for count in samples:
            if count == max(samples):
                continue
            rows.append(dict(actors=actors, samples=count, reference=f'{max(samples)} permutation samples',
                             **compare(raw[count], reference)))
            atomic(out / 'partial.json', dict(rows=rows, protocol=protocol))
        coup = {budget: evaluate(replace(base, actors=actors,
                                 shapley_samples=max(samples), coup_orderings=budget),
                                 f'n{actors}-coup-{budget}') for budget in coup_budgets}
        for budget, raw in coup.items():
            if budget == max(coup_budgets):
                continue
            rows.append(dict(actors=actors, coup_orderings=budget, samples=max(samples),
                             reference=f'{max(coup_budgets)} coup orderings; structural convergence only',
                             **compare(raw, coup[max(coup_budgets)])))
        atomic(out / 'partial.json', dict(rows=rows, protocol=protocol))
    result = dict(status='completed', protocol=protocol, rows=rows,
        seconds=time.monotonic() - started,
        certified=False,
        limits=[
            'Small-node trajectory comparisons measure sampling and bounded-coup approximation together.',
            'Wide-node permutation and nested coup-ordering sensitivity measure partial convergence, not a rigorous error bound.',
            'Audit policies are representatives, not the later validation-selected policies.',
            'Audit horizon/sample are explicit; no global or 60-year superiority is certified from shorter controls.',
        ])
    atomic(out / 'audit.json', result)
    atomic(out / 'progress.json', dict(status='completed', updated=now(), seconds=result['seconds']))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--paths', type=int, default=32)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--years', type=int, default=20)
    parser.add_argument('--horizon', type=int, default=6)
    parser.add_argument('--samples', type=int, nargs='+', default=[128, 512, 2048])
    parser.add_argument('--small-widths', type=int, nargs='*', default=[4, 6])
    parser.add_argument('--wide-widths', type=int, nargs='*', default=[8, 12, 20])
    parser.add_argument('--coup-budgets', type=int, nargs='+', default=[2, 8, 32])
    args = parser.parse_args()
    if args.paths < 2 or not args.samples or min(args.samples) < 8:
        parser.error('at least two paths and eight permutation samples required')
    run(args.out, paths=args.paths, workers=args.workers, years=args.years, horizon=args.horizon,
        samples=tuple(args.samples), small_widths=tuple(args.small_widths), wide_widths=tuple(args.wide_widths),
        coup_budgets=tuple(args.coup_budgets))


if __name__ == '__main__':
    main()
