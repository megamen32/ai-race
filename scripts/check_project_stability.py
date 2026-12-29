#!/usr/bin/env python3
"""Reproduce the same v9 decision problems in different numerical runtimes.

Each probe visits all 225 declared shared rules on fixed random tapes. Compare
requires identical numerical inputs, political policies and event counts;
continuous economic outputs may differ only by a reported roundoff bound.
This is a finite regression experiment, not a proof about every macro state.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CASES = ((3, 6, 0.), (3, 6, .1), (3, 12, 0.),
         (3, 12, .02), (3, 24, 0.), (2, 12, 0.))
EVENT_METRICS = (
    'acceptance', 'execution_probability', 'pause_fraction',
    'control_changes_per_path', 'rule_changes_per_path', 'central_fraction',
    'positive_value_fraction', 'positive_value_blocked_fraction',
    'largest_donor_fraction', 'largest_donor_executed_fraction',
    'near_threshold_fraction', 'milestone1_reached_probability',
    'milestone2_reached_probability', 'milestone3_reached_probability',
)


def write_json(path, value):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    tmp.replace(path)


def fingerprint(array):
    import numpy as np
    a = np.asarray(array)
    h = hashlib.sha256()
    h.update(json.dumps({'shape': a.shape, 'dtype': a.dtype.str}, sort_keys=True).encode())
    if a.dtype.hasobject:
        # Python integers must not be hashed through their process addresses.
        for value in a.flat:
            raw = str(value).encode()
            h.update(len(raw).to_bytes(8, 'big'))
            h.update(raw)
    else:
        h.update(np.ascontiguousarray(a).tobytes())
    return {'shape': list(a.shape), 'dtype': a.dtype.str, 'sha256': h.hexdigest()}


def probe(out, paths=16, years=60, workers=4):
    import numpy as np
    from solvers.project_exhaustive import build_evaluator, project_space, source_hashes
    from solvers.project_coordination import shared_profiles

    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    compiler = os.environ.get('CXX', 'g++')
    report = dict(schema=1, status='running', paths=paths, years=years,
                  seed=20261211, cases=[], source_sha256=source_hashes(),
                  runtime=dict(python=sys.version, numpy=np.__version__,
                               scipy=importlib.metadata.version('scipy'),
                               machine=platform.machine(), libc=platform.libc_ver(),
                               compiler=subprocess.check_output([compiler, '--version'], text=True).splitlines()[0]))
    write_json(out / 'report.json', report)
    started = time.monotonic()
    for n, horizon, fee in CASES:
        if source_hashes() != report['source_sha256']:
            raise ValueError('Model source changed during the numerical probe')
        name = f'n{n}-h{horizon}-fee{fee:g}'
        e = build_evaluator(n=n, rule_class='project', valuation='macro', cost=fee,
                            paths=paths, seed=report['seed'], years=years, workers=workers,
                            env='base', nominal=True, forecast_horizon=horizon, forecast_credit=True)
        policies, _, _, _, tables = project_space(e.rules, 'fixed')
        inputs = {f'e.{key}': getattr(e, key) for key in (
            'constants', 'country', 'supply', 'growth', 'gridcap', 'weights', 'targets',
            'initial', 'tape', 'projects', 'model_settings', 'project_pairs')}
        inputs['policies'] = policies
        inputs['rule_tables'] = tables
        for key, value in vars(e.politics).items():
            if isinstance(value, np.ndarray):
                inputs[f'politics.{key}'] = value
        signatures = {k: fingerprint(v) for k, v in sorted(inputs.items())}
        np.savez_compressed(out / (name + '-inputs.npz'),
                            **{k: v for k, v in inputs.items() if not np.asarray(v).dtype.hasobject})
        audited = e.audit_outcomes(shared_profiles(policies, n))
        outcomes = audited['outcomes']
        decisions = audited['decisions']
        np.save(out / (name + '-outcomes.npy'), outcomes, allow_pickle=False)
        np.save(out / (name + '-decisions.npy'), decisions, allow_pickle=False)
        row = dict(name=name, n=n, horizon=horizon, fee=fee, rules=len(policies),
                   metrics=list(e.metrics), inputs=signatures, outcomes=fingerprint(outcomes),
                   decision_channels=['mode', 'control_before', 'project', 'constitution'],
                   decisions=fingerprint(decisions),
                   exact_denominators={key: str(getattr(e.politics, key)) for key in (
                       'power_denominator', 'exact_gain_denominator')},
                   numerical_contract=getattr(e, 'numerical_contract', None),
                   precision_stats=getattr(e, 'precision_stats', None))
        report['cases'].append(row)
        report['elapsed_seconds'] = time.monotonic() - started
        write_json(out / 'report.json', report)
        print(json.dumps({'case': name, 'completed': len(report['cases']),
                          'total': len(CASES), 'elapsed_seconds': report['elapsed_seconds']}), flush=True)
    if source_hashes() != report['source_sha256']:
        raise ValueError('Model source changed during the numerical probe')
    report['status'] = 'finished'
    write_json(out / 'report.json', report)
    return report


def compare(left, right, out):
    import numpy as np
    left, right = Path(left), Path(right)
    a, b = [json.loads((root / 'report.json').read_text()) for root in (left, right)]
    for key in ('schema', 'paths', 'years', 'seed', 'source_sha256'):
        if a[key] != b[key]:
            raise ValueError(f'Cannot compare different experiments: {key}')
    if a['status'] != 'finished' or b['status'] != 'finished':
        raise ValueError('Both probes must have finished')
    if [r['name'] for r in a['cases']] != [r['name'] for r in b['cases']]:
        raise ValueError('Case lists differ')
    report = dict(schema=1, left_runtime=a['runtime'], right_runtime=b['runtime'],
                  scope='Finite cross-runtime regression; exact political comparisons and fixed-tape trajectories',
                  continuous_rtol=1e-12, continuous_atol=1e-9, cases=[])
    for ar, br in zip(a['cases'], b['cases']):
        if ar['metrics'] != br['metrics']:
            raise ValueError('Metric schemas differ')
        for key in ('exact_denominators', 'numerical_contract', 'decision_channels'):
            if ar.get(key) != br.get(key):
                raise ValueError(f'Numerical contracts differ: {key}')
        changed = sorted(k for k in set(ar['inputs']) | set(br['inputs'])
                         if ar['inputs'].get(k) != br['inputs'].get(k))
        x, y = [np.load(root / (ar['name'] + '-outcomes.npy'), allow_pickle=False)
                for root in (left, right)]
        decisions = []
        for root, row, values in ((left, ar, x), (right, br, y)):
            if fingerprint(values) != row['outcomes']:
                raise ValueError(f'Outcome checksum mismatch: {root / row["name"]}')
            tape = np.load(root / (row['name'] + '-decisions.npy'), allow_pickle=False)
            if fingerprint(tape) != row['decisions']:
                raise ValueError(f'Decision checksum mismatch: {root / row["name"]}')
            decisions.append(tape)
            with np.load(root / (row['name'] + '-inputs.npz'), allow_pickle=False) as saved:
                expected = {key for key, value in row['inputs'].items()
                            if not np.dtype(value['dtype']).hasobject}
                if set(saved.files) != expected:
                    raise ValueError('Saved numerical input list differs from manifest')
                for key in saved.files:
                    if fingerprint(saved[key]) != row['inputs'][key]:
                        raise ValueError(f'Input checksum mismatch: {root / row["name"]}/{key}')
        if x.shape != y.shape or not np.isfinite(x).all() or not np.isfinite(y).all():
            raise ValueError('Invalid or different outcome shapes')
        discrete = [ar['metrics'].index(k) for k in EVENT_METRICS]
        row = dict(name=ar['name'], changed_inputs=changed,
                   decision_sequences_identical=bool(np.array_equal(*decisions)),
                   event_counts_identical=bool(np.array_equal(x[..., discrete], y[..., discrete])),
                   outcomes_identical=bool(np.array_equal(x, y)),
                   continuous_within_roundoff=bool(np.allclose(x, y, rtol=report['continuous_rtol'],
                                                             atol=report['continuous_atol'])),
                   different_values=int(np.count_nonzero(x != y)), values=int(x.size),
                   max_absolute_difference=float(np.max(np.abs(x-y))),
                   max_scaled_difference=float(np.max(np.abs(x-y)/np.maximum(1., np.abs(x)))))
        row['passed'] = (not changed and row['decision_sequences_identical']
                         and row['event_counts_identical'] and row['continuous_within_roundoff'])
        report['cases'].append(row)
    report['passed'] = all(r['passed'] for r in report['cases'])
    write_json(out, report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    p = commands.add_parser('probe')
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--paths', type=int, default=16)
    p.add_argument('--years', type=int, default=60)
    p.add_argument('--workers', type=int, default=4)
    c = commands.add_parser('compare')
    c.add_argument('left', type=Path)
    c.add_argument('right', type=Path)
    c.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == 'probe':
        if min(args.paths, args.years, args.workers) < 1:
            parser.error('Probe sizes must be positive')
        probe(args.out, args.paths, args.years, args.workers)
        return 0
    report = compare(args.left, args.right, args.out)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
