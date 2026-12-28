#!/usr/bin/env python3
"""Reproduce the v10 stage-E domain frontier and honest heldout checks."""

from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, replace
import hashlib
import itertools
import json
import math
from pathlib import Path
import platform
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np

from versions.v10.russia import (
    RaceSpec, capacity_paths, catch_up_time, critical_w, evaluate_w,
    gdp_critical_w, required_w, shock_paths,
)


def encoded(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n'


def upward_grid(value, step=.001):
    if value is None:
        return None
    result = math.ceil(value / step) * step
    return min(1., result) if result <= 1. + 1e-12 else None


def quantile_certificate(search, validation, final, target):
    """Point estimate on search; uniform-DKW upper W on validation; untouched final.

    DKW is simultaneous over all candidate W in this cell, so choosing the
    smallest passing W on validation does not invalidate its coverage. Across
    cells the bands are marginal and are not advertised as a joint map certificate.
    """
    search_eps = math.sqrt(math.log(40.) / (2 * len(search)))
    val_eps = math.sqrt(math.log(40.) / (2 * len(validation)))
    point = required_w(search, target)
    lower = 0. if target <= search_eps else required_w(search, target - search_eps)
    upper = required_w(search, min(1., target + search_eps))
    guarded = upward_grid(required_w(validation, min(1., target + val_eps)))
    return {'target_probability': target, 'w_point': point,
            'w_dkw95_low': lower, 'w_dkw95_high': upper,
            'w_validation_guarded': guarded,
            'final_at_point': evaluate_w(final, point),
            'final_at_guarded': evaluate_w(final, guarded),
            'final_at_w1': evaluate_w(final, 1.)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', default='benchmarks/v10/russia')
    parser.add_argument('--search', type=int, default=2048)
    parser.add_argument('--validation', type=int, default=4096)
    parser.add_argument('--final', type=int, default=8192)
    parser.add_argument('--sigma', type=float, default=.15)
    parser.add_argument('--quick', action='store_true')
    parser.add_argument('--skip-gdp', action='store_true')
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    spec = RaceSpec()
    seeds = {'search': 101210, 'validation': 202210, 'final': 303210}
    counts = {'search': args.search, 'validation': args.validation, 'final': args.final}
    shocks = {k: shock_paths(counts[k], spec.years, seeds[k], args.sigma) for k in seeds}
    grid = {'initial_gap': [2., 3., 5., 8., 12.], 'rival_w': [.2, .4, .6, .8],
            'chips': [.3, .6, 1.], 'power': [.3, .6, 1.], 'focus': [False, True]}
    if args.quick:
        grid = {'initial_gap': [5.], 'rival_w': [.6], 'chips': [.6, 1.],
                'power': [.6, 1.], 'focus': [False, True]}
    targets = [.05, .25, .50]
    cases = []
    rows = []
    selected_gdp = []
    for cell, values in enumerate(itertools.product(*grid.values())):
        params = dict(zip(grid, values))
        current = replace(spec, **params)
        capacities = {k: capacity_paths(current, shocks[k]) for k in seeds}
        bounds = {k: critical_w(current, capacities[k]) for k in seeds}
        estimates = [quantile_certificate(bounds['search'], bounds['validation'], bounds['final'], p) for p in targets]
        cases.append({'cell': cell, 'parameters': params, 'estimates': estimates})
        for result in estimates:
            guard = result['final_at_guarded']
            row = {'cell': cell, **params, **{k: result[k] for k in [
                'target_probability', 'w_point', 'w_dkw95_low', 'w_dkw95_high', 'w_validation_guarded']},
                'final_probability_at_point': result['final_at_point']['probability'],
                'final_probability_at_guarded': guard['probability'],
                'final_ci95_low': guard['ci95'][0] if guard['ci95'] else None,
                'final_ci95_high': guard['ci95'][1] if guard['ci95'] else None,
                'final_probability_at_w1': result['final_at_w1']['probability']}
            rows.append(row)
        # A separate alternative objective for a small declared slice, not all cells.
        if not args.skip_gdp and params['rival_w'] == .6 and params['chips'] == params['power'] == 1.:
            gdp_bounds = {k: gdp_critical_w(current, capacities[k]) for k in seeds}
            selected_gdp.append({'parameters': params, 'objective': 'overtake both total outputs at some year <=60',
                'estimates': [quantile_certificate(gdp_bounds['search'], gdp_bounds['validation'], gdp_bounds['final'], p) for p in targets]})
        if cell % 20 == 0:
            print(f'completed {cell + 1} cells in {time.monotonic() - started:.1f}s', flush=True)
    analytical = {'resource_catchup_100_20_3_10_real_years': catch_up_time(100, 20, .03, .10),
                  'resource_catchup_first_whole_year': math.ceil(catch_up_time(100, 20, .03, .10)),
                  'resource_gap_year0': 80., 'resource_gap_year1': 100 * 1.03 - 20 * 1.10,
                  'instantaneous_condition': 'W_R/W_L > (R_L*f_L)/(R_R*f_R), with equal input conversion; not a dynamic impossibility theorem',
                  'unlimited_horizon_equal_growth': 'The resource/W ratio is constant only when growth rates and constraints are equal.'}
    manifest = {'status': 'completed', 'model': 'v10 stage E satellite, uncalibrated',
                'defaults': asdict(spec), 'grid': grid, 'cells': len(cases), 'targets': targets,
                'seeds': seeds, 'paths': counts, 'shock_sigma': args.sigma,
                'shock_persistence': .65, 'shock_common_share': .5,
                'split_policy': 'search quantiles; validation DKW uniform upper W rounded upward to .001; final never tunes W',
                'ci_scope': '95% marginal per cell; not a simultaneous certificate over the grid',
                'victory': 'strictly earlier annual crossing of the SAME domain stock threshold; annual ties are not wins',
                'domain_stock_threshold': spec.stock_threshold,
                'domain_capability_threshold': math.log1p(spec.stock_threshold),
                'gdp_diagnostic': {'slice': 'all gaps, rivalW=.6, chips=power=1, both focus policies',
                                   'ai_productivity': .02, 'feedback_to_resource_paths': False,
                                   'bisection_absolute_w_error': 2. ** -34},
                'software': {'python': platform.python_version(), 'numpy': np.__version__},
                'source_hashes': {str(p.relative_to(Path(__file__).resolve().parents[1])): hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in [Path(__file__).resolve(), Path(__file__).resolve().parents[1] / 'versions/v10/russia.py']},
                'runtime_seconds': round(time.monotonic() - started, 3)}
    (out / 'manifest.json').write_text(encoded(manifest))
    (out / 'frontier.json').write_text(encoded({'manifest': 'manifest.json', 'analytical_checks': analytical, 'cases': cases}))
    (out / 'gdp-diagnostic.json').write_text(encoded({'assumptions': manifest['gdp_diagnostic'], 'cases': selected_gdp}))
    with (out / 'frontier.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(encoded({'cells': len(cases), 'rows': len(rows), 'runtime_seconds': manifest['runtime_seconds'],
                   'analytical_checks': analytical}))


if __name__ == '__main__':
    main()
