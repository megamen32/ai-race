#!/usr/bin/env python3
"""Durable numerical policy iteration. No LLM, hidden gate override or final-result claim.

Every child stage is resumable and source-bound. A finished stage starts its
dependent successor in this process, including after a machine restart.
Scientific search is never launched from a development accuracy report.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from versions.v11.engine import (NativeEngine, file_sha256, object_sha256,
    strict_json, _atomic_json, _immutable_json, _exclusive_lock)


def completed_stage(folder: Path, report_kind: str):
    summary_path = folder / 'summary.json'
    if not summary_path.exists():
        return None
    summary = strict_json(summary_path.read_bytes())
    if summary['failed'] or summary['finished'] != summary['planned']:
        raise ValueError(f'Incomplete numerical denominator in {folder}: {summary["failed"]} failures')
    report_path = folder / 'fits' / 'report.json'
    if not report_path.exists():
        return None
    report = strict_json(report_path.read_bytes())
    expected = f'ai-race-v11/{report_kind}-fit-report/1'
    if report['schema'] != expected or report['scientific_valid'] is not False:
        raise ValueError('Invalid numerical stage scope or report type')
    if report['training_manifest_sha256'] != summary['plan_sha256']:
        raise ValueError('Fitted report differs from its complete training manifest')
    return dict(directory=str(folder), report_sha256=file_sha256(report_path),
        summary_sha256=file_sha256(summary_path), planned=summary['planned'],
        finished=summary['finished'], failed=summary['failed'],
        independent_holdout_precision_passed=report['independent_holdout_precision_passed'],
        scientific_valid=False)


def run_child(command, folder, kind, state, progress_path):
    already = completed_stage(folder, kind)
    if already:
        return already
    folder.mkdir(parents=True, exist_ok=True)
    state.update(status='running', current_directory=str(folder),
        current_stage=kind, command=command, updated_unix=time.time())
    _atomic_json(progress_path, state)
    with (folder / 'stage.log').open('ab', buffering=0) as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
            env=dict(os.environ, GOMAXPROCS='1', OPENBLAS_NUM_THREADS='1',
                OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', PYTHONUNBUFFERED='1'))
        state['child_pid'] = process.pid
        _atomic_json(progress_path, state)
        code = process.wait()
    state.pop('child_pid', None)
    if code:
        raise RuntimeError(f'Numerical {kind} stage exited {code}; all case receipts retained in {folder}')
    receipt = completed_stage(folder, kind)
    if receipt is None:
        raise RuntimeError('Child exited without complete labels and fitted artifacts')
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--initial-continuation-run', required=True, type=Path)
    parser.add_argument('--native-bin', required=True, type=Path)
    parser.add_argument('--workers', type=int, default=32)
    parser.add_argument('--paths', type=int, default=1)
    parser.add_argument('--iterations', type=int, default=20)
    parser.add_argument('--candidates-per-stage', type=int, default=2)
    parser.add_argument('--paths-per-label', type=int, default=1)
    args = parser.parse_args(argv)
    if not 1 <= args.workers <= 32 or not 1 <= args.paths <= 64 or not 1 <= args.iterations <= 20:
        parser.error('Numerical worker, sample or policy-iteration bound is invalid')
    if not 1 <= args.candidates_per_stage <= 16 or not 1 <= args.paths_per_label <= 4096:
        parser.error('Conditional label work bound is invalid')
    out = args.out.resolve(); out.mkdir(parents=True, exist_ok=True)
    initial = args.initial_continuation_run.resolve()
    native = NativeEngine(args.native_bin)
    if native.identity['provenance'] != 'verified_build_receipt':
        raise ValueError('A source-bound frozen native executable is required')
    plan = dict(schema='ai-race-v11/numerical-pipeline-plan/1',
        initial_continuation_run=str(initial), native=native.identity,
        paths_per_cell=args.paths, iterations=args.iterations,
        candidates_per_stage=args.candidates_per_stage, paths_per_label=args.paths_per_label,
        root_years=[0,10,20,40,59], reporting_years=60,
        scientific_valid=False, llm_workers=0,
        scripts={name:file_sha256(ROOT/'scripts'/name) for name in (
            'run_v11_numeric_pipeline.py','run_v11_value_training.py',
            'fit_v11_continuation.py','run_v11_conditional_training.py','fit_v11_conditional.py')},
        purpose='Policy evaluation and improvement before independent solver eligibility audits',
        final_gate='Development models cannot authorize a scientific benchmark, pilot, search or final run')
    with _exclusive_lock(out/'pipeline.lock'):
        _immutable_json(out/'plan.json', plan)
        progress_path = out/'progress.json'
        state = dict(schema='ai-race-v11/numerical-pipeline-progress/1',
            plan_sha256=object_sha256(plan), scientific_valid=False,
            llm_workers=0, status='waiting_for_initial_fit', completed_stages=[])
        _atomic_json(progress_path, state)
        try:
            # Waiting is ordinary process supervision, with no model/token use.
            while True:
                receipt = completed_stage(initial, 'continuation')
                if receipt:
                    break
                state['updated_unix'] = time.time()
                _atomic_json(progress_path, state)
                time.sleep(20)
            state['completed_stages'].append(dict(stage='initial_continuation', **receipt))
            continuation_dir = initial/'fits'
            policy_dir = None
            for iteration in range(1, args.iterations+1):
                state['iteration'] = iteration
                qfolder = out/f'iteration-{iteration:02d}'/'conditional'
                command = [sys.executable, str(ROOT/'scripts/run_v11_conditional_training.py'),
                    '--out',str(qfolder),'--native-bin',str(native.path),
                    '--continuation-dir',str(continuation_dir),
                    '--iteration',str(iteration),'--paths',str(args.paths),
                    '--workers',str(args.workers),'--candidates-per-stage',str(args.candidates_per_stage),
                    '--paths-per-label',str(args.paths_per_label),'--years-per-job','1','--fit-after']
                if policy_dir:
                    command += ['--policy-dir',str(policy_dir)]
                receipt = run_child(command,qfolder,'conditional',state,progress_path)
                state['completed_stages'].append(dict(iteration=iteration,stage='conditional',**receipt))
                policy_dir = qfolder/'fits'
                vfolder = out/f'iteration-{iteration:02d}'/'continuation'
                command = [sys.executable,str(ROOT/'scripts/run_v11_value_training.py'),
                    '--out',str(vfolder),'--native-bin',str(native.path),
                    '--policy-dir',str(policy_dir),'--iteration',str(iteration),
                    '--paths',str(args.paths),'--workers',str(args.workers),'--fit-after']
                receipt = run_child(command,vfolder,'continuation',state,progress_path)
                state['completed_stages'].append(dict(iteration=iteration,stage='continuation',**receipt))
                continuation_dir = vfolder/'fits'
            # A policy-iteration cap is an unresolved numerical outcome, never
            # a convergence certificate. Separate visited-state/H2/refinement
            # evidence is required before promoting any fitted policy.
            state.update(status='development_iteration_limit_reached',
                next_required='independent on-policy conditional, H/2H, deviation and refinement audits',
                policy_directory=str(policy_dir), continuation_directory=str(continuation_dir))
            _atomic_json(out/'summary.json',state)
            _atomic_json(progress_path,state)
            return 0
        except Exception as error:
            state.update(status='blocked_by_recorded_numerical_failure',failure=str(error),updated_unix=time.time())
            _atomic_json(progress_path,state)
            raise


if __name__ == '__main__':
    raise SystemExit(main())
