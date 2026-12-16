#!/usr/bin/env python3
"""Durable numerical policy iteration. No LLM, hidden gate override or final-result claim.

Every child stage is resumable and source-bound. A finished stage starts its
dependent successor in this process, including after a machine restart.
Scientific search is never launched from a development accuracy report.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from v11_conditional_completion import check_unresolved_report, unresolved_holdout_cases
from versions.v11.engine import (NativeEngine, file_sha256, object_sha256,
    strict_json, _atomic_json, _immutable_json, _exclusive_lock)


def completed_stage(folder: Path, report_kind: str):
    summary_path = folder / 'summary.json'
    if not summary_path.exists():
        return None
    summary = strict_json(summary_path.read_bytes())
    if summary['finished'] != summary['planned'] or (summary['failed'] and report_kind!='conditional'):
        raise ValueError(f'Incomplete numerical denominator in {folder}: {summary["failed"]} failures')
    report_path = folder / 'fits' / 'report.json'
    if not report_path.exists():
        if summary['failed']:
            try:
                plan=strict_json((folder/'plan.json').read_bytes())
            except (OSError,ValueError) as error:
                raise ValueError('Missing source manifest for failed holdout') from error
            unresolved_holdout_cases(plan,summary,allow=True)
            # Complete training is still being fitted. Observers wait; their
            # parent loop independently checks for a failed source pipeline.
            # No completed model or precision certificate is returned here.
        return None
    # report.json precedes policies-index.json in the conditional fitter.
    # Hold a shared fit lock while verifying the complete publication, so
    # neither that window nor a resumed fit can expose a partial model set.
    with (folder/'fits'/'fit.lock').open('a+b') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_SH|fcntl.LOCK_NB)
        except BlockingIOError:
            return None
        return _completed_fit(folder,report_kind,summary,report_path)


def _completed_fit(folder,report_kind,summary,report_path):
    report = strict_json(report_path.read_bytes())
    expected = f'ai-race-v11/{report_kind}-fit-report/1'
    if report['schema'] != expected or report['scientific_valid'] is not False:
        raise ValueError('Invalid numerical stage scope or report type')
    if report['training_manifest_sha256'] != summary['plan_sha256']:
        raise ValueError('Fitted report differs from its complete training manifest')
    unresolved=[]
    if summary['failed']:
        unresolved=check_unresolved_report(folder,summary,report)
    if report_kind=='conditional':
        index_path=folder/'fits'/'policies-index.json'
        if not index_path.exists():
            return None
        index=strict_json(index_path.read_bytes())
        if (index.get('schema')!='ai-race-v11/conditional-policy-index/1'
                or index.get('scientific_valid') is not False
                or index.get('training_manifest_sha256')!=summary['plan_sha256']
                or index.get('report_sha256')!=file_sha256(report_path)):
            raise ValueError('Conditional policy index differs from its completed fit report')
        entries=index['policies']
    else:
        entries=report['artifacts']
    if len(entries)!=6 or {(r['horizon'],r['split']) for r in entries}!={(h,s) for h in (6,12,24) for s in ('fit0','fit1')}:
        raise ValueError('Complete independent model set at every registered horizon required')
    for item in entries:
        name=item['path']
        if not isinstance(name,str) or Path(name).name!=name:
            raise ValueError('Model artifact must be a file within its fit directory')
        artifact=folder/'fits'/name
        if not artifact.is_file() or file_sha256(artifact)!=item['sha256']:
            raise ValueError('Published numerical model is missing or changed')
    return dict(directory=str(folder), report_sha256=file_sha256(report_path),
        summary_sha256=file_sha256(folder/'summary.json'), planned=summary['planned'],
        finished=summary['finished'], failed=summary['failed'],
        independent_holdout_precision_passed=report['independent_holdout_precision_passed'],
        unresolved_holdout_case_ids=[r['case_id'] for r in unresolved],
        scientific_valid=False)



def verified_prior_audits(out: Path, first_iteration: int):
    """Bind retained completed audit iterations without rewriting their native provenance."""
    prior = []
    for iteration in range(1, first_iteration):
        folder = out/f'iteration-{iteration:02d}'
        plan = strict_json((folder/'plan.json').read_bytes())
        summary = strict_json((folder/'summary.json').read_bytes())
        digest = object_sha256(plan)
        requests = plan['requests']
        ids = [r['CaseID'] for r in requests]
        if (len(set(ids)) != len(ids) or summary.get('scientific_valid') is not False
                or summary.get('plan_sha256') != digest or summary.get('failed') != 0
                or summary.get('finished') != len(ids) or summary.get('planned') != len(ids)):
            raise ValueError(f'Cannot resume past incomplete or changed audit iteration {iteration}')
        native_sha = plan['native']['native_sha256']
        for case in ids:
            if not isinstance(case,str) or Path(case).name != case:
                raise ValueError('Audit case must be a basename')
            case_dir = folder/'cases'/case
            receipt = strict_json((case_dir/'receipt.json').read_bytes())
            if (receipt.get('status') != 'complete' or receipt.get('case_id') != case
                    or receipt.get('plan_sha256') != digest
                    or receipt.get('native_sha256') != native_sha
                    or receipt.get('gzip_sha256') != file_sha256(case_dir/'result.json.gz')):
                raise ValueError(f'Retained audit case changed: {case}')
        prior.append(dict(iteration=iteration,directory=str(folder.resolve()),
            plan_sha256=digest,summary_sha256=file_sha256(folder/'summary.json'),
            native_sha256=native_sha,finished=len(ids)))
    return prior


def run_child(command, folder, kind, state, progress_path):
    already = completed_stage(folder, kind)
    if already:
        return already
    folder.mkdir(parents=True, exist_ok=True)
    for key in ('stage_progress','last_case_id','last_path_update_unix','fitted_artifacts_written','substage'):
        state.pop(key,None)
    state.update(status='running', current_directory=str(folder),
        current_stage=kind, command=command, updated_unix=time.time())
    _atomic_json(progress_path, state)
    with (folder / 'stage.log').open('ab', buffering=0) as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
            env=dict(os.environ, GOMAXPROCS='1', OPENBLAS_NUM_THREADS='1',
                OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', PYTHONUNBUFFERED='1'))
        state['child_pid'] = process.pid
        _atomic_json(progress_path, state)
        while True:
            try:
                code = process.wait(timeout=15)
                break
            except subprocess.TimeoutExpired:
                # The stage can take hours. Keep the parent status alive and
                # expose its actual child denominator instead of an old timestamp.
                child_path = folder/'progress.json'
                child = strict_json(child_path.read_bytes()) if child_path.exists() else {}
                state.update(updated_unix=time.time(), heartbeat_unix=time.time(),
                    child_process_alive=True,
                    stage_progress={k:child[k] for k in ('status','finished','planned','failed') if k in child},
                    substage='fitting' if (folder/'summary.json').exists() else 'trajectories')
                if child_path.exists():
                    state['last_path_update_unix'] = child_path.stat().st_mtime
                if isinstance(child.get('last'),dict):
                    state['last_case_id'] = child['last'].get('case_id')
                if state['substage']=='fitting':
                    state['fitted_artifacts_written'] = len(list((folder/'fits').glob('H*.json.gz')))
                _atomic_json(progress_path, state)
    state.pop('child_pid', None)
    state.pop('child_process_alive', None)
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
    parser.add_argument('--start-iteration', type=int, default=1)
    parser.add_argument('--warm-start-policy-run', type=Path)
    parser.add_argument('--candidates-per-stage', type=int, default=2)
    parser.add_argument('--paths-per-label', type=int, default=1)
    args = parser.parse_args(argv)
    if not 1 <= args.workers <= 64 or not 1 <= args.paths <= 64 or not 1 <= args.iterations <= 20:
        parser.error('Numerical worker, sample or policy-iteration bound is invalid')
    if not 1 <= args.candidates_per_stage <= 16 or not 1 <= args.paths_per_label <= 4096:
        parser.error('Conditional label work bound is invalid')
    if not 1 <= args.start_iteration <= args.iterations:
        parser.error('Start iteration must be within the original 20-iteration cap')
    if (args.start_iteration > 1) != (args.warm_start_policy_run is not None):
        parser.error('A later start requires an explicit frozen starting policy; iteration 1 uses bootstrap')
    out = args.out.resolve(); out.mkdir(parents=True, exist_ok=True)
    initial = args.initial_continuation_run.resolve()
    native = NativeEngine(args.native_bin)
    if native.identity['provenance'] != 'verified_build_receipt':
        raise ValueError('A source-bound frozen native executable is required')
    plan = dict(schema='ai-race-v11/numerical-pipeline-plan/1',
        initial_continuation_run=str(initial), native=native.identity,
        paths_per_cell=args.paths, iterations=args.iterations, start_iteration=args.start_iteration,
        warm_start_policy_run=str(args.warm_start_policy_run.resolve()) if args.warm_start_policy_run else None,
        warm_start_scope='Starting strategy only; earlier conditional labels are not reused or certified',
        candidates_per_stage=args.candidates_per_stage, paths_per_label=args.paths_per_label,
        root_years=[0,10,20,40,59], reporting_years=60,
        scientific_valid=False, llm_workers=0,
        scripts={name:file_sha256(ROOT/'scripts'/name) for name in (
            'run_v11_numeric_pipeline.py','run_v11_value_training.py',
            'fit_v11_continuation.py','run_v11_conditional_training.py','fit_v11_conditional.py','v11_feature_rows.py','v11_conditional_completion.py')},
        purpose='Policy evaluation and improvement before independent solver eligibility audits',
        unresolved_holdout_handling='Complete fit0/fit1 may continue development; every failed holdout remains unresolved and forces all eligibility flags off',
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
            if args.warm_start_policy_run:
                warm_run=args.warm_start_policy_run.resolve()
                warm_receipt=completed_stage(warm_run,'conditional')
                if warm_receipt is None:
                    raise ValueError('Frozen starting policy is incomplete')
                policy_dir=warm_run/'fits'
                state['starting_policy']=dict(scope='strategy initialization only',
                    earlier_labels_reused=False,source=str(warm_run),receipt=warm_receipt)
            for iteration in range(args.start_iteration, args.iterations+1):
                state['iteration'] = iteration
                qfolder = out/f'iteration-{iteration:02d}'/'conditional'
                command = [sys.executable, str(ROOT/'scripts/run_v11_conditional_training.py'),
                    '--out',str(qfolder),'--native-bin',str(native.path),
                    '--continuation-dir',str(continuation_dir),
                    '--iteration',str(iteration),'--paths',str(args.paths),
                    '--workers',str(args.workers),'--candidates-per-stage',str(args.candidates_per_stage),
                    '--paths-per-label',str(args.paths_per_label),'--years-per-job','1','--fit-after','--allow-unresolved-holdout']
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
