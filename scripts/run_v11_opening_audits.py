#!/usr/bin/env python3
"""Independent exact-opening conditional-value diagnostics; no scientific promotion.

Every fixed information set has 128 posterior/future draws. Chunking does not
change those draws. Later histories, selected policies and infinite-tail
accuracy remain separate gates; a passed opening comparison cannot open them.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
import gzip
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import time

import numpy as np
from scipy.stats import t

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from versions.v11.engine import (NativeEngine,encoded,file_sha256,object_sha256,
    strict_json,_atomic_bytes,_atomic_json,_immutable_json,_exclusive_lock)
from run_v11_value_training import requests as training_requests,INPUTS
from run_v11_conditional_training import model_index
from run_v11_numeric_pipeline import completed_stage

SCHEMA='ai-race-v11/opening-conditional-audit/1'
DRAW_COUNT=128
SEED='886402173'
CHECKPOINTS=('HFit0','HFit1','DoubleHFit0')


def requests(policies,continuations,iteration,chunk):
    if not 1<=iteration<=20 or not 1<=chunk<=16:
        raise ValueError('Declared iteration and bounded draw chunks required')
    roots=training_requests(1)
    worlds={h:min(r['WorldID'] for r in roots if r['Parameters']['H']==h)
            for h in (6,12,24)}
    roots=[r for r in roots if r['Split']=='holdout' and '-r2-' in r['CaseID']
           and r['WorldID']==worlds[int(r['Parameters']['H'])]]
    if len(roots)!=18:
        raise ValueError('Opening diagnostic must cover all 3 classes, 3 horizons and 2 widths')
    entries=[]
    for root in sorted(roots,key=lambda r:r['CaseID']):
        h=int(root['Parameters']['H'])
        root_id=root['CaseID'].replace('holdout-','opening-')+f'-i{iteration:02d}-c0'
        for start in range(0,DRAW_COUNT,chunk):
            request=dict(Schema=SCHEMA,Scope='component_audit',
                CaseID=root_id+f'-draw{start:03d}',WorldID=root['WorldID'],
                RootPathID=root['PathID'],Seed=SEED,DrawStart=str(start),
                Draws=min(chunk,DRAW_COUNT-start),Country=0,MaxValueCalls=10000000,
                Widths=root['Widths'],Policies=root['Institutions'],
                Economic=root['Economic'],Parameters=root['Parameters'],
                PredictionPolicy=dict(Kind='conditional_private_value_v1',Artifact=policies[h,'fit0']),
                FuturePolicy=dict(Kind='conditional_private_value_v1',Artifact=policies[h,'fit0']),
                ContinuationFit0=continuations[h,'fit0'],
                ContinuationFit1=continuations[h,'fit1'])
            entries.append(dict(root_id=root_id,request=request))
    return entries


def validate(request,result):
    if result.get('Schema')!=SCHEMA or result.get('Status') not in ('complete','failed'):
        raise ValueError('Unrecognized opening audit result')
    for key in ('Scientific','FullHistoryPosteriorCalibrated','FullSolverBenchmark'):
        if result.get(key) is not False:
            raise ValueError('An opening component was promoted beyond its scope')
    for key in ('CaseID','WorldID','RootPathID'):
        if result.get(key)!=request[key]:
            raise ValueError('Opening audit identity changed: '+key)
    if result['Status']=='failed':
        if not result.get('Failure'):
            raise ValueError('Failed opening audit omitted its cause')
        return result
    for result_key,request_key in (('RequestedDraws','Draws'),('DrawStart','DrawStart'),
                                  ('Seed','Seed'),('Country','Country')):
        if result.get(result_key)!=request[request_key]:
            raise ValueError('Opening audit changed its frozen draw configuration')
    rows=result.get('Draws') or []
    expected=[str(i) for i in range(int(request['DrawStart']),int(request['DrawStart'])+request['Draws'])]
    if result.get('CompletedDraws')!=request['Draws'] or [r['DrawID'] for r in rows]!=expected:
        raise ValueError('Opening draw denominator or ordering changed')
    if result.get('RootPosterior')!='exact_opening_independent_joint_type_law':
        raise ValueError('Opening audit used another root distribution')
    actions=result['Actions']
    ids=[a['ID'] for a in actions]
    if not 1<=len(ids)<=5 or len(set(ids))!=len(ids) or actions[0]['Name']!='retain':
        raise ValueError('Fixed opening action catalog changed')
    for row in rows:
        if [a['ID'] for a in row['Actions']]!=ids:
            raise ValueError('A draw omitted a paired candidate')
        for action in row['Actions']:
            for key in ('PredictedValue',*CHECKPOINTS):
                value=action.get(key)
                if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
                    raise ValueError('Nonfinite conditional audit value')
    return result



def execution_failure(request,kind,detail):
    """Retain a failed requested case without pretending the native emitted it."""
    return dict(Schema=SCHEMA,Scope='opening conditional component audit',
        CaseID=request['CaseID'],WorldID=request['WorldID'],RootPathID=request['RootPathID'],
        Status='failed',Failure=detail,FailureOrigin=kind,
        EmittedBy='python_opening_supervisor',Scientific=False,
        FullHistoryPosteriorCalibrated=False,FullSolverBenchmark=False,
        CompletedDraws=0,RequestedDraws=request['Draws'],Draws=[],
        DrawStart=request['DrawStart'],Seed=request['Seed'],Country=request['Country'])

def run_case(entry,native,folder,plan_sha,timeout):
    request=entry['request']
    folder.mkdir(parents=True,exist_ok=True)
    _immutable_json(folder/'request.json',request)
    payload=folder/'result.json.gz'
    receipt=folder/'receipt.json'
    binding=dict(plan_sha256=plan_sha,request_sha256=object_sha256(request),
                 native_sha256=native.sha256)
    if receipt.exists():
        saved=strict_json(receipt.read_bytes())
        if any(saved.get(k)!=v for k,v in binding.items()) or saved.get('gzip_sha256')!=file_sha256(payload):
            raise ValueError('Saved opening receipt or payload changed')
        result=validate(request,strict_json(gzip.decompress(payload.read_bytes())))
        if saved.get('status')!=result['Status']:
            raise ValueError('Saved opening completion changed')
        return saved
    if file_sha256(native.path)!=native.sha256:
        raise ValueError('Frozen executable changed')
    started=time.monotonic()
    try:
        process=subprocess.run([str(native.path),'audit-opening-conditional'],input=encoded(request),
            capture_output=True,env=dict(os.environ,GOMAXPROCS='1'),timeout=timeout)
    except subprocess.TimeoutExpired as error:
        _atomic_bytes(folder/'partial-output.bin',error.stdout or b'')
        _atomic_bytes(folder/'stderr.txt',error.stderr or b'')
        result=execution_failure(request,'timeout',f'Exceeded the declared {timeout}-second case limit')
    except OSError as error:
        _atomic_bytes(folder/'stderr.txt',str(error).encode())
        result=execution_failure(request,'launch_error',str(error))
    else:
        _atomic_bytes(folder/'stderr.txt',process.stderr)
        try:
            result=validate(request,strict_json(process.stdout))
            if (process.returncode==0)!=(result['Status']=='complete'):
                raise ValueError('Opening process status disagrees with its output')
        except (ValueError,TypeError,KeyError,AttributeError,IndexError) as error:
            _atomic_bytes(folder/'invalid-output.bin',process.stdout)
            result=execution_failure(request,'invalid_native_output',
                f'Exit {process.returncode}; {type(error).__name__}: {error}')
    validate(request,result)
    _atomic_bytes(payload,gzip.compress(encoded(result),mtime=0))
    saved=dict(schema='ai-race-v11/opening-audit-case/1',**binding,
        gzip_sha256=file_sha256(payload),case_id=request['CaseID'],root_id=entry['root_id'],
        status=result['Status'],failure=result.get('Failure',''),
        failure_origin=result.get('FailureOrigin','native'),
        completed_draws=result.get('CompletedDraws',0),requested_draws=request['Draws'],
        elapsed_seconds=time.monotonic()-started,scientific_valid=False)
    _atomic_json(receipt,saved)
    return saved


def paired_checks(results,comparisons,alpha):
    """Intervals use independent posterior/future draws, not actions as samples."""
    if not results or comparisons<1 or not 0<alpha<1:
        raise ValueError('A complete fixed family is required')
    first=results[0]
    rows={}
    for result in results:
        if result['InformationKey']!=first['InformationKey'] or result['Actions']!=first['Actions']:
            raise ValueError('Chunking changed the information set or action catalog')
        if result['PredictionPolicyID']!=first['PredictionPolicyID'] or result['FuturePolicyID']!=first['FuturePolicyID']:
            raise ValueError('Chunking mixed numerical policies')
        for row in result['Draws']:
            if row['DrawID'] in rows:
                raise ValueError('Duplicate posterior draw')
            rows[row['DrawID']]=row
    if set(rows)!={str(i) for i in range(DRAW_COUNT)}:
        raise ValueError('The fixed 128-draw denominator is incomplete')
    ordered=[rows[str(i)] for i in range(DRAW_COUNT)]
    array=np.asarray([[[a[k] for k in ('PredictedValue',*CHECKPOINTS)] for a in r['Actions']]
                      for r in ordered],dtype=np.float64)
    if not np.isfinite(array).all():
        raise ValueError('Nonfinite posterior audit sample')
    for action in range(array.shape[1]):
        bits={struct.pack('!d',float(x)) for x in array[:,action,0]}
        if len(bits)!=1:
            raise ValueError('An information-only forecast changed with hidden posterior draw')
    critical=float(t.ppf(1-alpha/(2*comparisons),DRAW_COUNT-1))
    baseline=array[:,0,1]
    reference_mean=float(np.mean(baseline))
    reference_se=float(np.std(baseline,ddof=1)/math.sqrt(DRAW_COUNT))
    # A lower simultaneous confidence bound on |V0| avoids understating an
    # error by dividing by a noisy, fortuitously inflated sampled value.
    scale=max(1.,abs(reference_mean)-critical*reference_se)
    checks=[]
    def add(action,target,delta):
        mean=float(np.mean(delta))
        se=float(np.std(delta,ddof=1)/math.sqrt(DRAW_COUNT))
        upper=(abs(mean)+critical*se)/scale
        checks.append(dict(action_id=first['Actions'][action]['ID'],
            action_name=first['Actions'][action]['Name'],comparison=target,
            posterior_draws=DRAW_COUNT,mean_change=mean,standard_error=se,
            conservative_private_value_scale=scale,
            simultaneous_upper_relative_change=upper,
            sampled_error_within_tolerance=upper<=.005))
    for a in range(array.shape[1]):
        add(a,'forecast_minus_H_fit0',array[:,a,0]-array[:,a,1])
        add(a,'H_fit1_minus_H_fit0',array[:,a,2]-array[:,a,1])
        add(a,'2H_fit0_minus_H_fit0',array[:,a,3]-array[:,a,1])
        if a:
            gains=array[:,a,:]-array[:,0,:]
            add(a,'forecast_gain_minus_H_fit0_gain',gains[:,0]-gains[:,1])
            add(a,'H_fit1_gain_minus_H_fit0_gain',gains[:,2]-gains[:,1])
            add(a,'2H_fit0_gain_minus_H_fit0_gain',gains[:,3]-gains[:,1])
    return dict(information_key=first['InformationKey'],country=first['Country'],
        actor=first['Actor'],policy_horizon=first['PolicyHorizon'],
        posterior_draws=DRAW_COUNT,reference_mean=reference_mean,
        reference_standard_error=reference_se,
        checks=checks,unresolved_future_policy_steps=sum(a['UnresolvedPolicySteps'] for r in ordered for a in r['Actions']))


def summarize(out,plan,receipts):
    wanted={x['request']['CaseID']:x for x in plan['entries']}
    if set(wanted)!={r['case_id'] for r in receipts} or len(receipts)!=len(wanted):
        raise ValueError('Opening case denominator changed')
    failures=[r for r in receipts if r['status']!='complete']
    groups={}
    for receipt in receipts:
        path=out/'cases'/receipt['case_id']/'result.json.gz'
        if file_sha256(path)!=receipt['gzip_sha256']:
            raise ValueError('Opening payload changed before aggregation')
        result=validate(wanted[receipt['case_id']]['request'],strict_json(gzip.decompress(path.read_bytes())))
        groups.setdefault(receipt['root_id'],[]).append(result)
    roots=[]
    for key,results in sorted(groups.items()):
        if all(r['Status']=='complete' for r in results):
            roots.append(dict(root_id=key,**paired_checks(results,plan['comparisons_bound'],plan['family_alpha'])))
    checks=[check for root in roots for check in root['checks']]
    report=dict(schema='ai-race-v11/opening-audit-report/1',plan_sha256=object_sha256(plan),
        status='failed' if failures else 'complete',scientific_valid=False,llm_workers=0,
        planned_cases=len(wanted),completed_cases=len(receipts)-len(failures),failed_cases=failures,
        planned_information_sets=18,complete_information_sets=len(roots),draws_per_information_set=DRAW_COUNT,
        comparisons_bound=plan['comparisons_bound'],family_alpha=plan['family_alpha'],
        sampled_precision_passed=not failures and len(roots)==18 and bool(checks) and all(c['sampled_error_within_tolerance'] for c in checks),
        roots=roots,limitations=[
            'Only the initial incumbent rights information set is conditioned exactly; later selected histories are not certified.',
            'The 18 fixed roots cover three discovery worlds, D/T/H and widths 4/20, with focal country 0 and rights cell r2.',
            'These are fixed diagnostic actions, not the 512-action deviation search.',
            'Monte Carlo t intervals are sampling diagnostics, not distribution-free bounds.',
            'Continuation errors and all scientific eligibility gates remain separate; no automatic promotion.'])
    _atomic_json(out/'report.json',report)
    _atomic_json(out/'summary.json',dict(status=report['status'],planned=len(wanted),finished=len(receipts),
        failed=len(failures),plan_sha256=object_sha256(plan),receipts=receipts,scientific_valid=False))
    return report


def run_iteration(pipeline,out,native,iteration,chunk,workers,timeout,looks):
    q=pipeline/f'iteration-{iteration:02d}'/'conditional'
    v=pipeline/f'iteration-{iteration:02d}'/'continuation'
    qreceipt=completed_stage(q,'conditional')
    vreceipt=completed_stage(v,'continuation')
    if qreceipt is None or vreceipt is None:
        raise ValueError('Both complete source-bound policy and continuation are required')
    entries=requests(model_index(q/'fits','conditional'),model_index(v/'fits','continuation'),iteration,chunk)
    plan=dict(schema='ai-race-v11/opening-audit-plan/1',iteration=iteration,native=native.identity,
        policy=qreceipt,continuation=vreceipt,entries=entries,comparisons_bound=18*(3*5+3*4)+18,
        family_alpha=.01/looks,draws=DRAW_COUNT,chunk=chunk,script_sha256=file_sha256(__file__),
        source_inputs={name:file_sha256(ROOT/name) for name in INPUTS},
        scientific_valid=False,llm_workers=0)
    out.mkdir(parents=True,exist_ok=True)
    with _exclusive_lock(out/'run.lock'):
        _immutable_json(out/'plan.json',plan)
        digest=object_sha256(plan)
        receipts=[]
        _atomic_json(out/'progress.json',dict(status='running',finished=0,planned=len(entries),
            failed=0,scientific_valid=False,llm_workers=0,updated_unix=time.time()))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            jobs={pool.submit(run_case,e,native,out/'cases'/e['request']['CaseID'],digest,timeout):e for e in entries}
            for job in as_completed(jobs):
                receipt=job.result()
                receipts.append(receipt)
                _atomic_json(out/'progress.json',dict(status='running',finished=len(receipts),planned=len(entries),
                    failed=sum(r['status']!='complete' for r in receipts),last=receipt,
                    scientific_valid=False,llm_workers=0,updated_unix=time.time()))
        receipts.sort(key=lambda r:r['case_id'])
        result=summarize(out,plan,receipts)
        _atomic_json(out/'progress.json',dict(status=result['status'],finished=len(receipts),planned=len(entries),
            failed=len(result['failed_cases']),scientific_valid=False,llm_workers=0,updated_unix=time.time()))
        return result



def audit_family_looks(iterations,declared=None):
    looks=len(iterations) if declared is None else declared
    if isinstance(looks,bool) or not isinstance(looks,int) or not len(iterations)<=looks<=20:
        raise ValueError('Retained earlier looks cannot reduce the registered comparison family')
    return looks

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pipeline-run',required=True,type=Path)
    parser.add_argument('--out',required=True,type=Path)
    parser.add_argument('--native-bin',required=True,type=Path)
    parser.add_argument('--iterations',nargs='+',type=int,default=[4,20])
    parser.add_argument('--family-looks',type=int,help='Total declared looks including separately retained earlier audits')
    parser.add_argument('--workers',type=int,default=8)
    parser.add_argument('--chunk',type=int,default=8)
    parser.add_argument('--timeout',type=int,default=21600)
    args=parser.parse_args(argv)
    if (not 1<=args.workers<=32 or not 1<=args.chunk<=16 or not 1<=args.timeout<=21600 or
        args.iterations!=sorted(set(args.iterations)) or any(not 1<=i<=20 for i in args.iterations)):
        parser.error('Invalid immutable diagnostic work bounds')
    try:
        looks=audit_family_looks(args.iterations,args.family_looks)
    except ValueError as error:
        parser.error(str(error))
    pipeline=args.pipeline_run.resolve();out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
    native=NativeEngine(args.native_bin)
    if native.identity['provenance']!='verified_build_receipt':
        raise ValueError('Source-bound native binary required')
    with _exclusive_lock(out/'supervisor.lock'):
        _immutable_json(out/'schedule.json',dict(pipeline=str(pipeline),iterations=args.iterations,
            draws=DRAW_COUNT,chunk=args.chunk,native=native.identity,family_looks=looks,
            script_sha256=file_sha256(__file__),scientific_valid=False,llm_workers=0))
        iteration=None
        try:
            for iteration in args.iterations:
                while any(completed_stage(pipeline/f'iteration-{iteration:02d}'/stage,stage) is None
                          for stage in ('conditional','continuation')):
                    _atomic_json(out/'progress.json',dict(status='waiting_for_policy_and_continuation',iteration=iteration,
                        scientific_valid=False,llm_workers=0,updated_unix=time.time()))
                    state=pipeline/'progress.json'
                    if state.exists() and strict_json(state.read_bytes()).get('status')=='blocked_by_recorded_numerical_failure':
                        raise RuntimeError('Source numerical pipeline failed; no substituted model')
                    time.sleep(20)
                report=run_iteration(pipeline,out/f'iteration-{iteration:02d}',native,iteration,
                                     args.chunk,args.workers,args.timeout,looks)
                _atomic_json(out/'progress.json',dict(status='iteration_complete',iteration=iteration,
                    sampled_precision_passed=report['sampled_precision_passed'],
                    scientific_valid=False,llm_workers=0,updated_unix=time.time()))
                if report['failed_cases']:
                    raise RuntimeError('Recorded opening audit failures retained')
            _atomic_json(out/'progress.json',dict(status='all_declared_opening_audits_complete',
                scientific_valid=False,llm_workers=0,updated_unix=time.time()))
        except Exception as error:
            _atomic_json(out/'progress.json',dict(status='blocked_by_recorded_audit_failure',
                iteration=iteration,failure=str(error),scientific_valid=False,llm_workers=0,
                updated_unix=time.time()))
            raise
    return 0

if __name__=='__main__':
    raise SystemExit(main())
