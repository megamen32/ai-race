#!/usr/bin/env python3
"""Transplant v10 policy-execution paths into a separately specified resource stress test.

NPZ input keys: trace (paths,years,3,fields), optional trace_fields (Unicode
array), political_seed (scalar integer), objective (scalar string). If field
names are absent, versions.v10.engine.TRACE_FIELDS is the authoritative schema.
No pickled/object arrays are accepted. W_annual is verified against the original
current_actual/current_plan columns whenever those columns are present.

Example:
 python scripts/v10_russia_regime_bridge.py \
   --trace 6:D:out/v10/h6-D.npz --trace 6:T:out/v10/h6-T.npz \
   --trace 6:H:out/v10/h6-H.npz --out benchmarks/v10/russia/regime-bridge.json

This is not a calibrated continuation of the fiscal/physical v10 economy.
Its denominator and new resource shocks are deliberately different and explicit.
The selected source focal country's execution becomes the satellite FOLLOWER's
execution; by default source columns [1,2,0] map to [rival1,rival2,follower].
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import asdict
import hashlib
import itertools
import json
import math
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from versions.v10.russia import (
    RaceSpec, capacity_paths, evaluate_execution_paths, first_crossing,
    shock_paths, stock_paths,
)


def read_trace(path, horizon, regime):
    path = Path(path).resolve()
    if regime not in ('D', 'T', 'H') or horizon not in (6, 12, 24):
        raise ValueError('labels must be horizon 6/12/24 and regime D/T/H')
    with np.load(path, allow_pickle=False) as archive:
        if 'trace' not in archive:
            raise ValueError(f'{path}: NPZ needs a trace array')
        trace = np.asarray(archive['trace'], dtype=float)
        if trace.ndim == 5 and trace.shape[0] == 1:
            trace = trace[0]
        if 'trace_fields' in archive:
            fields = tuple(str(x) for x in archive['trace_fields'].tolist())
        else:
            from versions.v10.engine import TRACE_FIELDS
            fields = tuple(TRACE_FIELDS)
        seed_key = 'political_seed' if 'political_seed' in archive else 'seed' if 'seed' in archive else None
        seed = int(np.asarray(archive[seed_key]).item()) if seed_key else None
        objective = str(np.asarray(archive['objective']).item()) if 'objective' in archive else 'unspecified by source'
    if trace.ndim != 4 or trace.shape[2:] != (3, len(fields)) or min(trace.shape[:2]) < 1:
        raise ValueError(f'{path}: expected [paths, years, 3 countries, {len(fields)} fields], got {trace.shape}')
    if len(set(fields)) != len(fields) or 'W_annual' not in fields:
        raise ValueError(f'{path}: unique schema with W_annual is required')
    execution = trace[:, :, :, fields.index('W_annual')].copy()
    if not np.all(np.isfinite(execution)) or np.any((execution < 0) | (execution > 1)):
        raise ValueError(f'{path}: annual W must be finite and in [0,1]')
    macro_w = None
    verified_denominator = False
    if all(key in fields for key in ('current_actual', 'current_plan')):
        actual = trace[:, :, :, fields.index('current_actual')]
        plan = trace[:, :, :, fields.index('current_plan')]
        if not (np.all(np.isfinite(actual)) and np.all(np.isfinite(plan))) or np.any(actual < 0) or np.any(plan < 0):
            raise ValueError(f'{path}: original plans and actuals must be nonnegative and finite')
        annual = np.divide(np.minimum(actual, plan), plan, out=np.zeros_like(plan), where=plan > 0)
        if not np.allclose(execution, annual, rtol=0., atol=5e-12):
            raise ValueError(f'{path}: W_annual does not match min(actual,plan)/plan')
        numerator, denominator = np.minimum(actual, plan).sum(axis=1), plan.sum(axis=1)
        macro_w = np.divide(numerator, denominator, out=np.zeros_like(denominator), where=denominator > 0)
        verified_denominator = True
    return {'horizon': int(horizon), 'regime': regime, 'path': str(path),
            'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'execution': execution, 'macro_w': macro_w, 'political_seed': seed,
            'objective': objective, 'fields': fields, 'verified_denominator': verified_denominator}


def win_vector(spec, capacities, execution):
    crossing = []
    for country in range(3):
        fraction = 1. if country == 2 and spec.focus else 1 / spec.domains
        stock = stock_paths(capacities[:, :, country], execution[:, :, country], fraction, spec.depreciation)
        crossing.append(first_crossing(stock, spec.stock_threshold))
    crossing = np.stack(crossing, axis=1)
    return (crossing[:, 2] < np.min(crossing[:, :2], axis=1)) & (crossing[:, 2] <= spec.years)


def run_bridge(traces, *, sigma=.15, seed=404210, gap=5., domains=4,
               stock_threshold=5., depreciation=.03, focal_country=0):
    if not traces:
        raise ValueError('at least one trace required')
    labels = [(d['horizon'], d['regime']) for d in traces]
    if len(set(labels)) != len(labels):
        raise ValueError('one source trace per horizon/regime required')
    if focal_country not in (0, 1, 2):
        raise ValueError('source focal_country must be 0, 1 or 2')
    permutation = [i for i in range(3) if i != focal_country] + [focal_country]
    sizes = {}
    for data in traces:
        n, years, _ = data['execution'].shape
        sizes[years] = max(sizes.get(years, 0), n)
    shocks = {years: shock_paths(n, years, seed, sigma) for years, n in sizes.items()}
    rows, sources, vectors = [], [], {}
    for data in sorted(traces, key=lambda x: (x['horizon'], x['regime'])):
        n, years, _ = data['execution'].shape
        execution = data['execution'][:, :, permutation]
        macro_w = data['macro_w'][:, permutation] if data['macro_w'] is not None else None
        sources.append({k: data[k] for k in ['horizon', 'regime', 'path', 'sha256', 'political_seed', 'objective', 'verified_denominator']}
                       | {'shape': list(data['execution'].shape), 'fields': list(data['fields'])})
        for focus in [False, True]:
            spec = RaceSpec(years=years, initial_gap=gap, domains=domains, focus=focus,
                            stock_threshold=stock_threshold, depreciation=depreciation)
            capacities = capacity_paths(spec, shocks[years][:n])
            result = evaluate_execution_paths(spec, capacities, execution)
            weights = capacities.sum(axis=1)
            satellite_w = np.divide((capacities * execution).sum(axis=1), weights,
                                    out=np.zeros_like(weights), where=weights > 0)
            row = {'horizon': data['horizon'], 'regime': data['regime'], 'focus': focus,
                   'selection_objective': data['objective'], **result,
                   'original_macro_W_mean': macro_w.mean(axis=0).tolist() if macro_w is not None else None,
                   'satellite_capacity_weighted_W_mean': satellite_w.mean(axis=0).tolist(),
                   'annual_W_arithmetic_mean': execution.mean(axis=(0, 1)).tolist()}
            rows.append(row)
            vectors[(data['horizon'], data['regime'], focus)] = win_vector(spec, capacities, execution)
    comparisons = []
    for horizon in sorted({d['horizon'] for d in traces}):
        source = {d['regime']: d for d in traces if d['horizon'] == horizon}
        for first, second in itertools.combinations(sorted(source), 2):
            for focus in [False, True]:
                a, b = vectors[(horizon, first, focus)], vectors[(horizon, second, focus)]
                paired = (source[first]['political_seed'] is not None and
                          source[first]['political_seed'] == source[second]['political_seed'] and
                          source[first]['execution'].shape == source[second]['execution'].shape)
                row = {'horizon': horizon, 'first': first, 'second': second, 'focus': focus,
                       'delta_probability': float(a.mean() - b.mean()), 'paired': paired}
                if paired:
                    delta = a.astype(float) - b.astype(float)
                    # The paired difference lies in [-1,1]. A bounded Hoeffding
                    # interval remains valid when no discordant wins were seen,
                    # unlike a zero-width plug-in normal interval at that boundary.
                    error = math.sqrt(2 * math.log(40.) / len(delta))
                    row['paired_ci95_hoeffding'] = [max(-1., float(delta.mean()) - error), min(1., float(delta.mean()) + error)]
                    row['n_paired'] = len(delta)
                else:
                    row['paired_ci95_hoeffding'] = None
                    row['reason'] = 'source political seeds/shape were not verified equal; no paired precision claim'
                comparisons.append(row)
    assumptions = asdict(RaceSpec(initial_gap=gap, domains=domains, stock_threshold=stock_threshold,
                                 depreciation=depreciation))
    for field in ['years', 'rival_w', 'focus']:
        assumptions.pop(field)
    return {'scope': 'External policy-execution transplant into a separate satellite stress scenario; not calibrated or the same macroeconomic denominator',
            'denominator_warning': 'Source W=min(current funded actual, ramped compensated current plan)/plan. It is not physical capacity normalized. Here it is deliberately reinterpreted as a new abstract execution multiplier, with fresh satellite min(budget,chips,power) constraints.',
            'horizon_meaning': 'Elite project-valuation window in the source political run; not the satellite observation length',
            'country_order': ['USA label', 'CHN label', 'RUS label'],
            'source_focal_country': focal_country,
            'satellite_country_source_indices': permutation,
            'mapping': 'Selected source focal rule becomes follower; fixed source reference opponents become the two satellite rivals',
            'rule': 'same single-domain threshold; strictly earlier annual crossing; ties counted separately',
            'satellite_seed': int(seed), 'satellite_sigma': sigma,
            'resource_assumptions': assumptions, 'source_traces': sources,
            'rows': rows, 'regime_comparisons': comparisons,
            'confidence_scope': 'Wilson 95% marginal outcome intervals; conservative bounded Hoeffding difference intervals using paired observations only for verified common political seeds and shape; no multiple-testing correction'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trace', action='append', required=True, metavar='HORIZON:REGIME:NPZ')
    parser.add_argument('--out', default='benchmarks/v10/russia/regime-bridge.json')
    parser.add_argument('--sigma', type=float, default=.15)
    parser.add_argument('--seed', type=int, default=404210)
    parser.add_argument('--gap', type=float, default=5.)
    parser.add_argument('--domains', type=int, default=4)
    parser.add_argument('--stock-threshold', type=float, default=5.)
    parser.add_argument('--depreciation', type=float, default=.03)
    parser.add_argument('--focal-country', type=int, default=0, choices=(0, 1, 2))
    args = parser.parse_args()
    traces = []
    for value in args.trace:
        pieces = value.split(':', 2)
        if len(pieces) != 3:
            parser.error('--trace must be HORIZON:REGIME:NPZ')
        horizon, regime, path = pieces
        traces.append(read_trace(path, int(horizon), regime))
    result = run_bridge(traces, sigma=args.sigma, seed=args.seed, gap=args.gap,
                        domains=args.domains, stock_threshold=args.stock_threshold,
                        depreciation=args.depreciation, focal_country=args.focal_country)
    result['bridge_source_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    flat = [{k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v for k, v in row.items()} for row in result['rows']]
    with out.with_suffix('.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(flat[0]))
        writer.writeheader()
        writer.writerows(flat)
    print(json.dumps({'output': str(out), 'rows': len(result['rows']), 'source_traces': len(traces)}))


if __name__ == '__main__':
    main()
