#!/usr/bin/env python3
"""Paired on-policy H/2H and independent-continuation development diagnostics.

Each native rollout observes H-fit0, H-fit1 and2H-fit0 on one unchanged future
event prefix. No calibrated posterior or scientific solver is asserted here.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
import gzip
import math
import os
from pathlib import Path
import sys
import time

import numpy as np
from scipy.stats import t

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
from versions.v11.engine import (NativeEngine,file_sha256,object_sha256,strict_json,
    _atomic_json,_immutable_json,_exclusive_lock)
from run_v11_value_training import requests as training_requests,INPUTS
from run_v11_conditional_training import model_index,run_case
from run_v11_numeric_pipeline import completed_stage, verified_prior_audits

CHECKPOINTS=('H_fit0','H_fit1','2H_fit0')


def requests(policies,continuations,iteration,paths,futures,years=(0,10,20,40,59)):
    if not 1<=paths<=128 or not 2<=futures<=4096 or not 1<=iteration<=20:raise ValueError('Explicit bounded root and future samples required')
    if list(years)!=[0,10,20,40,59]:raise ValueError('Registered diagnostic observation years changed')
    all_training=training_requests(paths)
    worlds={h:min(r['WorldID'] for r in all_training if r['Parameters']['H']==h) for h in (6,12,24)}
    chosen=[r for r in all_training if r['Split']=='holdout' and '-r2-' in r['CaseID'] and r['WorldID']==worlds[int(r['Parameters']['H'])]]
    output=[]
    for root in chosen:
        h=int(root['Parameters']['H']);stem=root['CaseID'].replace('holdout-','audit-')+f'-iteration{iteration:02d}'
        for year in years:
            output.append(dict(Schema='ai-race-v11/conditional-training/1',CaseID=stem+f'-y{year}',
                SamplingID=stem,WorldID=root['WorldID'],PathID=root['PathID'],Split='audit',
                Width=root['Width'],Widths=root['Widths'],Rule=root['Rule'],Institutions=root['Institutions'],
                Economic=root['Economic'],Parameters=root['Parameters'],Iteration=iteration,
                CandidatesPerStage=2,PathsPerLabel=futures,MaxValueCalls=10000000,ObservationYears=[year],
                FuturePolicy=dict(Kind='conditional_private_value_v1',Artifact=policies[h,'fit0']),
                Continuation=continuations[h,'fit0'],AlternativeContinuation=continuations[h,'fit1'],
                DoubleHorizon=True,AuditCheckpoints=True))
    if len(output)!=90*paths:raise ValueError('Checkpoint diagnostic coverage changed')
    return output


def checkpoint_differences(row,horizon,paths):
    """Keep signed paired future observations, with no pseudo-independent rows."""
    def values(branch):
        items=branch['Checkpoints']
        if len(items)!=3 or {r['Name'] for r in items}!=set(CHECKPOINTS):raise ValueError('Missing or duplicated checkpoint')
        result={}
        for item in items:
            expected=horizon*(2 if item['Name']=='2H_fit0' else 1)
            if item['Horizon']!=expected:raise ValueError('Forecast checkpoint changed behavioral H')
            x=np.asarray(item['PathValues'],dtype=float);terminal=np.asarray(item['TerminalValues'],dtype=float)
            if x.shape!=(paths,) or terminal.shape!=(paths,) or not np.isfinite(x).all() or not np.isfinite(terminal).all():
                raise ValueError('Incomplete or nonfinite paired checkpoint')
            result[item['Name']]=x
        if not np.array_equal(result['2H_fit0'],np.asarray(branch['PathValues'])):
            raise ValueError('Long checkpoint does not reproduce the actual2H rollout')
        return result
    base,action=values(row['Baseline']),values(row['Action'])
    scale=max(1.,abs(float(np.mean(base['H_fit0']))))
    result=[]
    for name in ('H_fit1','2H_fit0'):
        for target,delta in (
            ('baseline',base[name]-base['H_fit0']),
            ('candidate',action[name]-action['H_fit0']),
            ('paired_gain',(action[name]-base[name])-(action['H_fit0']-base['H_fit0']))):
            result.append(dict(comparison=name,target=target,relative_changes=(delta/scale).tolist(),scale=scale))
    return result


def summarize(run,plan,receipts):
    requests_by_id={r['CaseID']:r for r in plan['requests']};checks=[];states=set();stages={}
    failures=[r for r in receipts if r['status']!='complete']
    for receipt in receipts:
        if receipt['status']!='complete':continue
        path=run/'cases'/receipt['case_id']/'result.json.gz'
        if file_sha256(path)!=receipt['gzip_sha256']:raise ValueError('Checkpoint output changed')
        result=strict_json(gzip.decompress(path.read_bytes()));request=requests_by_id[receipt['case_id']]
        for row in result['Rows']:
            key=row['Key'];states.add((result['WorldID'],result['PathID'],key['InformationKey']))
            stage=key['Stage'];stages[stage]=stages.get(stage,0)+1
            for item in checkpoint_differences(row,result['BehavioralHorizon'],request['PathsPerLabel']):
                checks.append(dict(case_id=receipt['case_id'],stage=stage,information_key=key['InformationKey'],candidate_id=key['CandidateID'],**item))
    comparisons=max(1,len(checks))
    for row in checks:
        x=np.asarray(row['relative_changes']);n=len(x);mean=float(np.mean(x));se=float(np.std(x,ddof=1)/math.sqrt(n))
        radius=abs(mean)+float(t.ppf(1-.01/(2*comparisons),n-1))*se
        row.update(mean_relative_change=mean,standard_error=se,simultaneous_upper_absolute_change=radius,
            sampled_precision_passed=radius<=.005,future_paths=n)
    return dict(schema='ai-race-v11/checkpoint-audit-summary/1',planned=len(requests_by_id),finished=len(receipts),
        failed=len(failures),failures=failures,unique_permitted_information_states=len(states),stage_rows=stages,
        comparisons=comparisons,checks=checks,sampled_precision_passed=not failures and bool(checks) and all(r['sampled_precision_passed'] for r in checks),
        scientific_valid=False,posterior_calibrated=False,full_solver_benchmark=False,
        limitations=['Generative latent roots are not posterior samples conditional on one information set.',
            'This preliminary reference-policy sample is not the128-path/64-state audit of selected scientific finalists.',
            'Conditional forecast accuracy and actual GDP-contrast refinement remain separate requirements.'])


def run_iteration(pipeline,out,native,iteration,paths,futures,workers,timeout):
    qfolder=pipeline/f'iteration-{iteration:02d}'/'conditional';vfolder=pipeline/f'iteration-{iteration:02d}'/'continuation'
    qfit,vfit=completed_stage(qfolder,'conditional'),completed_stage(vfolder,'continuation')
    if qfit is None or vfit is None:raise ValueError('Complete policy and its independently fitted continuations required')
    cases=requests(model_index(qfolder/'fits','policy'),model_index(vfolder/'fits','continuation'),iteration,paths,futures)
    plan=dict(schema='ai-race-v11/checkpoint-audit-plan/1',native=native.identity,iteration=iteration,
        root_paths=paths,future_paths=futures,conditional_fit=qfit,continuation_fit=vfit,
        requests=[{k:v for k,v in r.items() if k!='Economic'} for r in cases],
        source_sha256={p:file_sha256(ROOT/p) for p in ('scripts/run_v11_checkpoint_audits.py',
            'scripts/run_v11_value_training.py','scripts/run_v11_conditional_training.py','scripts/run_v11_numeric_pipeline.py')},
        input_sha256={**INPUTS,'versions/v11/protocol.json':file_sha256(ROOT/'versions/v11/protocol.json')},
        scientific_valid=False,posterior_calibrated=False,llm_workers=0)
    out.mkdir(parents=True,exist_ok=True)
    with _exclusive_lock(out/'run.lock'):
        _immutable_json(out/'plan.json',plan);digest=object_sha256(plan);receipts=[]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            jobs={pool.submit(run_case,r,native,out/'cases'/r['CaseID'],digest,timeout):r for r in cases}
            for future in as_completed(jobs):
                request=jobs[future]
                try:receipt=future.result()
                except Exception as error:
                    receipt=dict(case_id=request['CaseID'],status='transport_incomplete',failure=str(error),scientific_valid=False)
                    _atomic_json(out/'cases'/request['CaseID']/'transport-failure.json',receipt)
                receipts.append(receipt)
                _atomic_json(out/'progress.json',dict(status='running',finished=len(receipts),planned=len(cases),
                    failed=sum(r['status']!='complete' for r in receipts),last=receipt,scientific_valid=False,llm_workers=0))
        result=summarize(out,plan,receipts);result['plan_sha256']=digest
        _atomic_json(out/'summary.json',result)
        _atomic_json(out/'progress.json',{k:v for k,v in result.items() if k not in ('checks','failures')})
        return result


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pipeline-run',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--native-bin',type=Path,required=True);p.add_argument('--paths',type=int,default=1)
    p.add_argument('--future-paths',type=int,default=4);p.add_argument('--workers',type=int,default=4)
    p.add_argument('--iterations',type=int,default=20);p.add_argument('--timeout',type=int,default=21600)
    p.add_argument('--start-iteration',type=int,default=1,help='Resume after source-bound completed audit iterations')
    a=p.parse_args(argv)
    if not 1<=a.paths<=128 or not 2<=a.future_paths<=4096 or not 1<=a.workers<=16 or not 1<=a.start_iteration<=a.iterations<=20 or not 1<=a.timeout<=21600:p.error('Invalid numerical work bounds')
    out=a.out.resolve();out.mkdir(parents=True,exist_ok=True);pipeline=a.pipeline_run.resolve();native=NativeEngine(a.native_bin)
    if native.identity['provenance']!='verified_build_receipt':raise ValueError('Source-bound executable required')
    with _exclusive_lock(out/'supervisor.lock'):
        prior=verified_prior_audits(out,a.start_iteration)
        _immutable_json(out/'supervisor-plan.json',dict(schema='ai-race-v11/checkpoint-audit-supervisor/1',
            pipeline=str(pipeline),native=native.identity,paths=a.paths,future_paths=a.future_paths,iterations=a.iterations,
            start_iteration=a.start_iteration,retained_iterations=prior,
            source_sha256=file_sha256(__file__),scientific_valid=False,llm_workers=0))
        for iteration in range(a.start_iteration,a.iterations+1):
            while any(completed_stage(pipeline/f'iteration-{iteration:02d}'/kind,kind) is None for kind in ('conditional','continuation')):
                _atomic_json(out/'progress.json',dict(status='waiting_for_policy_and_continuation',iteration=iteration,
                    updated_unix=time.time(),scientific_valid=False,llm_workers=0))
                path=pipeline/'progress.json'
                if path.exists() and strict_json(path.read_bytes()).get('status')=='blocked_by_recorded_numerical_failure':
                    _atomic_json(out/'progress.json',dict(status='source_pipeline_failed',iteration=iteration,source_progress=str(path),scientific_valid=False,llm_workers=0));return 2
                time.sleep(20)
            result=run_iteration(pipeline,out/f'iteration-{iteration:02d}',native,iteration,a.paths,a.future_paths,a.workers,a.timeout)
            _atomic_json(out/'progress.json',dict(status='iteration_checkpoints_complete',iteration=iteration,
                planned=result['planned'],finished=result['finished'],failed=result['failed'],scientific_valid=False,llm_workers=0))
        _atomic_json(out/'progress.json',dict(status='all_iteration_checkpoints_complete',scientific_valid=False,llm_workers=0))
    return 0


if __name__=='__main__':raise SystemExit(main())
