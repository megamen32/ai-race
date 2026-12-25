#!/usr/bin/env python3
"""Decision audit of a fitted v11 conditional policy (amendment 2026-12-25).

For a fixed, deterministic set of holdout roots of one conditional iteration
this re-evaluates every paired (baseline, candidate) label with K paired paths
(common random numbers) and compares the fitted gain model with that mean:

* decision regret: the utility lost by choosing between baseline and candidate
  by the sign of the fitted gain instead of the true (K-path) mean gain,
  divided by the row scale max(1,|Potential|);
* noise-corrected RMSE of the fitted gain and of the zero predictor;
* sign agreement where the K-path mean is at least 2 standard errors from 0.

The gate is the protocol G3 threshold read as a decision quantity: the
simultaneous upper bound of mean regret over independent (world, path)
clusters must be <= 0.005 at every horizon. This is a development audit on
visited roots for a pairwise choice, not a certificate over all actions.

Every case is saved after it finishes (cases/<id>/result.json.gz plus
receipt.json) and a rerun resumes. No LLM workers, no scientific claim.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import gzip
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
import scipy.stats

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from versions.v11.engine import (NativeEngine, encoded, file_sha256, object_sha256,  # noqa: E402
    strict_json, _atomic_bytes, _atomic_json)
from fit_v11_continuation import exported_predictions  # noqa: E402
from run_v11_conditional_training import validate  # noqa: E402

SCHEMA = 'ai-race-v11/decision-audit/1'
THRESHOLD = 0.005


def select_cases(plan, per_horizon, width, years):
    """Deterministic holdout roots: sorted case ids, one per (world, year)."""
    chosen = {6: [], 12: [], 24: []}
    seen = set()
    for request in sorted(plan['requests'], key=lambda r: r['CaseID']):
        h = int(request['Parameters']['H'])
        year = request['ObservationYears'][0]
        if request['Split'] != 'holdout' or request['Width'] != width or year not in years:
            continue
        key = (h, request['WorldID'], request['PathID'], year)
        if key in seen or len(chosen[h]) >= per_horizon:
            continue
        seen.add(key)
        chosen[h].append(request)
    return [r for h in (6, 12, 24) for r in chosen[h]]


def run_case(request, native, folder, timeout):
    folder.mkdir(parents=True, exist_ok=True)
    payload, receipt = folder / 'result.json.gz', folder / 'receipt.json'
    request_sha = object_sha256(request)
    if receipt.exists():
        saved = strict_json(receipt.read_bytes())
        if saved.get('request_sha256') != request_sha or saved.get('gzip_sha256') != file_sha256(payload):
            raise ValueError('Saved audit case changed: ' + request['CaseID'])
        return saved
    started = time.monotonic()
    process = subprocess.run([str(native.path), 'train-conditional-path'], input=encoded(request),
        capture_output=True, env=dict(os.environ, GOMAXPROCS='1'), timeout=timeout)
    result = validate(request, strict_json(process.stdout))
    _atomic_bytes(payload, gzip.compress(encoded(result), mtime=0))
    saved = dict(schema=SCHEMA + '/case', case_id=request['CaseID'], request_sha256=request_sha,
        native_sha256=native.sha256, gzip_sha256=file_sha256(payload), status=result['Status'],
        rows=len(result.get('Rows') or []), elapsed_seconds=time.monotonic() - started)
    _atomic_json(receipt, saved)
    return saved


def cluster_bound(values, clusters, comparisons):
    totals = {}
    for v, c in zip(values, clusters):
        totals.setdefault(c, []).append(float(v))
    means = np.asarray([np.mean(v) for _, v in sorted(totals.items())])
    mean = float(np.mean(means)) if len(means) else None
    if len(means) < 2:
        return dict(clusters=len(means), mean=mean, upper=None)
    se = float(np.std(means, ddof=1) / math.sqrt(len(means)))
    critical = float(scipy.stats.t.ppf(1 - .05 / (2 * comparisons), len(means) - 1))
    return dict(clusters=len(means), mean=mean, standard_error=se, upper=mean + critical * se)


def analyse(cases_dir, selected, policies):
    rows = []
    for request in selected:
        value = strict_json(gzip.decompress((cases_dir / request['CaseID'] / 'result.json.gz').read_bytes()))
        if value['Status'] != 'complete':
            continue
        h = value['BehavioralHorizon']
        for row in value['Rows']:
            gains = np.asarray(row['PairedGains']) / row['Scale']
            if np.all(gains == 0):  # candidate equals baseline: no decision
                continue
            xa = np.asarray([row['BaseFeatures'] + row['ActionFeatures']], dtype=np.float32)
            xz = np.asarray([row['BaseFeatures'] + row['BaselineActionFeatures']], dtype=np.float32)
            item = dict(h=h, cluster=(value['WorldID'], value['PathID']), mean=float(gains.mean()),
                se=float(gains.std(ddof=1) / math.sqrt(len(gains))), single=float(gains[0]))
            for split, policy in policies[h].items():
                forest = policy['Stages'][row['Key']['Stage']]['Gain']
                item[split] = float(exported_predictions(forest, xa)[0] - exported_predictions(forest, xz)[0])
            rows.append(item)
    summary = {}
    groups = {f'H{h}': [r for r in rows if r['h'] == h] for h in (6, 12, 24)}
    comparisons = 2 * len(groups)
    for name, group in groups.items():
        if not group:
            summary[name] = dict(rows=0, decision_gate_passed=False)
            continue
        tg = np.asarray([r['mean'] for r in group]); se = np.asarray([r['se'] for r in group])
        out = dict(rows=len(group), label_mean_se_median=float(np.median(se)),
            mean_abs_true_gain=float(np.mean(np.abs(tg))))
        zero_regret = np.maximum(0, tg)
        out['regret_always_baseline'] = cluster_bound(zero_regret, [r['cluster'] for r in group], comparisons)
        passed = True
        for split in ('fit0', 'fit1'):
            pg = np.asarray([r[split] for r in group])
            regret = np.where(pg > 0, np.maximum(0, -tg), np.maximum(0, tg))
            mse = float(np.mean((pg - tg) ** 2)); noise = float(np.mean(se ** 2))
            significant = np.abs(tg) > 2 * se
            bound = cluster_bound(regret, [r['cluster'] for r in group], comparisons)
            ok = bound['upper'] is not None and bound['upper'] <= THRESHOLD
            passed = passed and ok
            out[split] = dict(regret=bound, regret_gate_passed=ok,
                noise_corrected_rmse=math.sqrt(max(0.0, mse - noise)),
                zero_predictor_noise_corrected_rmse=math.sqrt(max(0.0, float(np.mean(tg ** 2)) - noise)),
                correlation_with_mean=float(np.corrcoef(pg, tg)[0, 1]) if len(group) > 2 else None,
                significant_rows=int(significant.sum()),
                sign_agreement_significant=float(np.mean(np.sign(pg[significant]) == np.sign(tg[significant]))) if significant.any() else None)
        out['decision_gate_passed'] = passed
        summary[name] = out
    return rows, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--conditional-run', required=True, type=Path)
    parser.add_argument('--native-bin', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--paths-per-label', type=int, default=32)
    parser.add_argument('--cases-per-horizon', type=int, default=16)
    parser.add_argument('--width', type=int, default=4)
    parser.add_argument('--years', type=int, nargs='+', default=[0, 20, 40])
    parser.add_argument('--workers', type=int, default=16)
    parser.add_argument('--timeout', type=int, default=21600)
    args = parser.parse_args(argv)
    run = args.conditional_run.resolve(); out = args.out.resolve(); out.mkdir(parents=True, exist_ok=True)
    native = NativeEngine(args.native_bin)
    plan = strict_json((run / 'plan.json').read_bytes())
    economic = strict_json((ROOT / 'versions/v11/inputs/economic-input.json').read_bytes())
    if file_sha256(ROOT / 'versions/v11/inputs/economic-input.json') != plan['frozen_economic_sha256']:
        raise ValueError('Economic input differs from the audited plan')
    selected = []
    for request in select_cases(plan, args.cases_per_horizon, args.width, set(args.years)):
        audit = dict(request, Economic=economic, PathsPerLabel=args.paths_per_label,
            CaseID=request['CaseID'] + f'-audit-k{args.paths_per_label}')
        selected.append(audit)
    index = strict_json((run / 'fits' / 'policies-index.json').read_bytes())
    policies = {6: {}, 12: {}, 24: {}}
    for item in index['policies']:
        path = run / 'fits' / item['path']
        if file_sha256(path) != item['sha256']:
            raise ValueError('Fitted policy changed after publication')
        policies[item['horizon']][item['split']] = json.loads(gzip.decompress(path.read_bytes()))
    _atomic_json(out / 'audit-plan.json', dict(schema=SCHEMA + '/plan', conditional_run=str(run),
        policies_index_sha256=file_sha256(run / 'fits' / 'policies-index.json'),
        native_sha256=native.sha256, paths_per_label=args.paths_per_label, threshold=THRESHOLD,
        cases=[r['CaseID'] for r in selected], scientific_valid=False))
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(run_case, r, native, out / 'cases' / r['CaseID'], args.timeout): r for r in selected}
        for future in concurrent.futures.as_completed(futures):
            future.result(); done += 1
            _atomic_json(out / 'progress.json', dict(finished=done, planned=len(selected)))
    names = {r['CaseID']: r for r in selected}
    rows, summary = analyse(out / 'cases', [names[c] for c in names], policies)
    report = dict(schema=SCHEMA, scope='development decision audit on visited holdout roots; pairwise baseline/candidate choice',
        scientific_valid=False, conditional_run=str(run), iteration=plan['iteration'],
        paths_per_label=args.paths_per_label, threshold=THRESHOLD, cases=len(selected), rows=len(rows),
        horizons=summary, decision_gate_passed=all(v.get('decision_gate_passed') for v in summary.values()))
    _atomic_json(out / 'report.json', report)
    print(json.dumps({k: v for k, v in report.items() if k != 'horizons'}), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
