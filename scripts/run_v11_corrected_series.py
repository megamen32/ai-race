#!/usr/bin/env python3
"""Corrected-label v11 development series with a decision audit per iteration.

Amendment 2026-12-25 (docs/v11-amendment-decision-audit-20261225.md):
* warm start from the finished extended series' iteration-20 policy and
  continuation;
* four more policy-improvement steps, numbered 17..20 inside this new series
  so that the native per-series iteration cap of 20 is untouched; together
  with the earlier series this is 24 improvement steps, stated openly;
* every conditional label is the mean of K paired paths (default 4);
* after each conditional fit, run_v11_decision_audit.py re-evaluates fixed
  holdout roots with 32 paired paths and reports decision regret.

Before the series it audits the earlier iteration 20 with the same tool, as
the reference point. Everything resumes after a restart: finished cases,
fits and audits are skipped. No LLM workers and no scientific claim.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def audit(conditional, out, native, workers, paths):
    if (out / 'report.json').exists():
        return
    subprocess.run([sys.executable, str(ROOT / 'scripts/run_v11_decision_audit.py'),
        '--conditional-run', str(conditional), '--native-bin', str(native), '--out', str(out),
        '--workers', str(workers), '--paths-per-label', str(paths)], check=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--previous-pipeline', required=True, type=Path)
    parser.add_argument('--native-bin', required=True, type=Path)
    parser.add_argument('--workers', type=int, default=56)
    parser.add_argument('--audit-workers', type=int, default=16)
    parser.add_argument('--paths-per-label', type=int, default=4)
    parser.add_argument('--audit-paths', type=int, default=32)
    parser.add_argument('--first-iteration', type=int, default=17)
    parser.add_argument('--last-iteration', type=int, default=20)
    args = parser.parse_args(argv)
    out = args.out.resolve(); out.mkdir(parents=True, exist_ok=True)
    prev = args.previous_pipeline.resolve()
    reference = prev / 'iteration-20'
    audit(reference / 'conditional', out / 'audit-reference-iteration-20', args.native_bin,
        args.audit_workers, args.audit_paths)
    pipeline = out / 'pipeline'
    command = [sys.executable, str(ROOT / 'scripts/run_v11_numeric_pipeline.py'), '--out', str(pipeline),
        '--initial-continuation-run', str(reference / 'continuation'),
        '--warm-start-policy-run', str(reference / 'conditional'),
        '--start-iteration', str(args.first_iteration), '--iterations', str(args.last_iteration),
        '--native-bin', str(args.native_bin), '--workers', str(args.workers), '--paths', '1',
        '--paths-per-label', str(args.paths_per_label)]
    process = subprocess.Popen(command)
    audited = set()
    while True:
        code = process.poll()
        for iteration in range(args.first_iteration, args.last_iteration + 1):
            fits = pipeline / f'iteration-{iteration:02d}' / 'conditional'
            if iteration in audited or not (fits / 'fits' / 'policies-index.json').exists():
                continue
            audit(fits, out / f'audit-iteration-{iteration:02d}', args.native_bin,
                args.audit_workers, args.audit_paths)
            audited.add(iteration)
        if code is not None:
            if code:
                raise SystemExit(code)
            if len(audited) == args.last_iteration - args.first_iteration + 1:
                break
        time.sleep(60)
    reports = {}
    for path in sorted(out.glob('audit-*/report.json')):
        reports[path.parent.name] = json.loads(path.read_text())
    (out / 'series-summary.json').write_text(json.dumps(dict(
        schema='ai-race-v11/corrected-series-summary/1', scientific_valid=False,
        audits={k: dict(decision_gate_passed=v['decision_gate_passed'],
            horizons={h: {s: v['horizons'][h].get(s, {}).get('regret') for s in ('fit0', 'fit1')}
                for h in v['horizons']}) for k, v in reports.items()}), indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
