#!/usr/bin/env python3
"""Resume independent conditional private-utility training, without LLM workers."""
from __future__ import annotations
import argparse
import concurrent.futures
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'scripts'))
from versions.v11.engine import NativeEngine,build_native,encoded,file_sha256,object_sha256,strict_json,_atomic_bytes,_atomic_json,_immutable_json,_exclusive_lock
from run_v11_value_training import requests as continuation_requests

SCHEMA='ai-race-v11/conditional-training/1'

def model_index(folder,kind):
    report=strict_json((folder/('report.json' if kind=='continuation' else 'policies-index.json')).read_bytes())
    entries=report['artifacts'] if kind=='continuation' else report['policies']
    result={}
    for item in entries:
        key=item['horizon'],item['split'];path=(folder/item['path']).resolve()
        if key in result or file_sha256(path)!=item['sha256']:raise ValueError('Duplicate or changed frozen numerical model')
        result[key]=dict(Path=str(path),SHA256=item['sha256'])
    if set(result)!={(h,s) for h in (6,12,24) for s in ('fit0','fit1')}:raise ValueError('Both independent fits at every registered horizon are required')
    return result

def validate(request,result):
    if result.get('Schema')!=SCHEMA or any(result.get(k) is not False for k in ('Scientific','PosteriorCalibrated','FullSolverBenchmark')):raise ValueError('Conditional training was promoted to a scientific result')
    for key in ('CaseID','WorldID','PathID','Split','Width','Iteration'):
        if result.get(key)!=request[key]:raise ValueError('Conditional training identity changed: '+key)
    if result.get('EffectiveWidths')!=request['Widths']:raise ValueError('Conditional training changed the frozen rival widths')
    if result.get('Status') not in ('complete','failed'):raise ValueError('Missing conditional training completion or failed prefix')
    if result['Status']=='complete':
        if result['CompletedYears']!=max(request['ObservationYears'])+1 or not result['Rows']:raise ValueError('Conditional training root prefix is incomplete')
        if len(result['Rows'])!=sum(result['CapturedByStage'].values()):raise ValueError('Conditional training row denominator changed')
        for row in result['Rows']:
            if row['Scale']<1 or len(row['BaseFeatures'])!=len(result['BaseFeatureNames']) or len(row['PairedGains'])!=request['PathsPerLabel']:raise ValueError('Invalid conditional paired labels or features')
            if row['Baseline']['Namespace']!=row['Action']['Namespace'] or row['Baseline']['InformationKey']!=row['Action']['InformationKey']:raise ValueError('Conditional alternatives lost their common information/future events')
    elif not result.get('Failure'):raise ValueError('Failed conditional path lacks its reason')
    return result

def run_case(request,native,folder,plan_sha,timeout):
    folder.mkdir(parents=True,exist_ok=True);payload=folder/'result.json.gz';receipt=folder/'receipt.json'
    request_sha=object_sha256(request)
    if receipt.exists():
        saved=strict_json(receipt.read_bytes())
        expected=dict(plan_sha256=plan_sha,request_sha256=request_sha,native_sha256=native.sha256,gzip_sha256=file_sha256(payload))
        if any(saved.get(k)!=v for k,v in expected.items()):raise ValueError('Saved conditional provenance or content changed')
        validate(request,strict_json(gzip.decompress(payload.read_bytes())))
        return saved
    if file_sha256(native.path)!=native.sha256:raise ValueError('Frozen native executable changed')
    started=time.monotonic()
    process=subprocess.run([str(native.path),'train-conditional-path'],input=encoded(request),capture_output=True,env=dict(os.environ,GOMAXPROCS='1'),timeout=timeout)
    _atomic_bytes(folder/'stderr.txt',process.stderr)
    try:result=validate(request,strict_json(process.stdout))
    except Exception:
        _atomic_bytes(folder/'invalid-output.bin',process.stdout);raise
    if (process.returncode==0)!=(result['Status']=='complete'):raise ValueError('Native conditional exit status contradicts its receipt')
    _atomic_bytes(payload,gzip.compress(encoded(result),mtime=0))
    saved=dict(schema='ai-race-v11/conditional-training-case/1',plan_sha256=plan_sha,request_sha256=request_sha,native_sha256=native.sha256,gzip_sha256=file_sha256(payload),case_id=request['CaseID'],world_id=request['WorldID'],split=request['Split'],width=request['Width'],horizon=result['BehavioralHorizon'],iteration=request['Iteration'],status=result['Status'],failure=result['Failure'],rows=len(result.get('Rows') or []),captured_by_stage=result['CapturedByStage'],elapsed_seconds=time.monotonic()-started,scientific_valid=False)
    _atomic_json(receipt,saved);return saved

def main(argv=None):
    from v11_conditional_completion import unresolved_holdout_cases
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',required=True,type=Path);parser.add_argument('--continuation-dir',required=True,type=Path)
    parser.add_argument('--policy-dir',type=Path);parser.add_argument('--native-bin',type=Path)
    parser.add_argument('--iteration',type=int,required=True);parser.add_argument('--paths',type=int,default=1)
    parser.add_argument('--years',type=int,nargs='+',default=[0,10,20,40,59]);parser.add_argument('--candidates-per-stage',type=int,default=2)
    parser.add_argument('--paths-per-label',type=int,default=1);parser.add_argument('--max-value-calls',type=int,default=10000000)
    parser.add_argument('--years-per-job',type=int,default=1,help='Split numerical training by root-year blocks; preserve all requested root years')
    parser.add_argument('--workers',type=int,default=16);parser.add_argument('--timeout',type=int,default=21600)
    parser.add_argument('--double-horizon',action='store_true');parser.add_argument('--fit-after',action='store_true')
    parser.add_argument('--prepare-only',action='store_true')
    parser.add_argument('--allow-unresolved-holdout',action='store_true')
    parser.add_argument('--bootstrap-provider',choices=['bootstrap_indifference_v1','bootstrap_exploration_v1'],default='bootstrap_indifference_v1')
    parser.add_argument('--case-limit',type=int,help='Explicit development integration prefix; never scientific confirmation')
    args=parser.parse_args(argv)
    if not 1<=args.iteration<=20 or not 1<=args.paths<=128 or not 1<=args.workers<=64 or not 1<=args.timeout<=21600:parser.error('Invalid fixed numerical work bounds')
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
    with _exclusive_lock(out/'run.lock'):
        native=NativeEngine(args.native_bin) if args.native_bin else build_native(go='/usr/bin/go')
        if native.identity['provenance']!='verified_build_receipt':raise ValueError('Verified source-bound numerical executable required')
        continuation=model_index(args.continuation_dir.resolve(),'continuation')
        policies=model_index(args.policy_dir.resolve(),'policy') if args.policy_dir else None
        if (args.iteration==1)!=(policies is None):raise ValueError('Only iteration1 starts from the declared bootstrap policy')
        if not 1<=args.years_per_job<=len(args.years):raise ValueError('Invalid root-year block size')
        if len(set(args.years))!=len(args.years) or any(y<0 or y>120 for y in args.years):raise ValueError('Distinct registered development root years required')
        root_years=sorted(args.years);cases=[]
        for old in continuation_requests(args.paths):
            h=int(old['Parameters']['H']);fold=old['Split'] if old['Split']!='holdout' else 'fit0'
            provider=dict(Kind='conditional_private_value_v1',Artifact=policies[(h,'fit0')]) if policies else dict(Kind=args.bootstrap_provider)
            for start in range(0,len(root_years),args.years_per_job):
                selected=root_years[start:start+args.years_per_job]
                case=old['CaseID']+'-y'+str(selected[0])+'to'+str(selected[-1])
                cases.append(dict(Schema=SCHEMA,CaseID=case,SamplingID=old['CaseID'],WorldID=old['WorldID'],PathID=old['PathID'],Split=old['Split'],Width=old['Width'],Widths=old['Widths'],Institutions=old['Institutions'],Iteration=args.iteration,Rule=old['Rule'],Economic=old['Economic'],Parameters=old['Parameters'],ObservationYears=selected,CandidatesPerStage=args.candidates_per_stage,PathsPerLabel=args.paths_per_label,MaxValueCalls=args.max_value_calls,FuturePolicy=provider,Continuation=continuation[(h,fold)],DoubleHorizon=args.double_horizon))
        if args.case_limit is not None:
            if args.case_limit<1:raise ValueError('Nonempty fixed integration prefix required')
            cases=cases[:args.case_limit]
        plan=dict(schema='ai-race-v11/conditional-training-plan/1',scope='development conditional private-utility fitting',native=native.identity,runner_sha256=file_sha256(__file__),iteration=args.iteration,requests=[{k:v for k,v in r.items() if k!='Economic'} for r in cases],frozen_economic_sha256=file_sha256(ROOT/'versions/v11/inputs/economic-input.json'),integration_case_limit=args.case_limit,scientific_valid=False)
        _immutable_json(out/'plan.json',plan);plan_sha=object_sha256(plan)
        if args.prepare_only:
            print(json.dumps(dict(status='prepared',plan_sha256=plan_sha,planned=len(cases),scientific_valid=False)),flush=True)
            return 0
        completed=[]
        _atomic_json(out/'progress.json',dict(status='running',finished=0,planned=len(cases),failed=0,llm_workers=0,scientific_valid=False))
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            pending={pool.submit(run_case,r,native,out/'cases'/r['CaseID'],plan_sha,args.timeout):r for r in cases}
            for future in concurrent.futures.as_completed(pending):
                try:receipt=future.result()
                except Exception as error:
                    receipt=dict(case_id=pending[future]['CaseID'],status='transport_incomplete',failure=str(error),scientific_valid=False)
                    _atomic_json(out/'cases'/receipt['case_id']/'transport-failure.json',receipt)
                completed.append(receipt)
                progress=dict(status='running',finished=len(completed),planned=len(cases),failed=sum(r['status']!='complete' for r in completed),last=receipt,llm_workers=0,scientific_valid=False)
                _atomic_json(out/'progress.json',progress);print(json.dumps(progress,sort_keys=True),flush=True)
        completed.sort(key=lambda r:r['case_id']);failed=sum(r['status']!='complete' for r in completed)
        summary=dict(schema='ai-race-v11/conditional-training-summary/1',status='training_failed' if failed else 'conditional_labels_complete',plan_sha256=plan_sha,finished=len(completed),planned=len(cases),failed=failed,receipts=completed,llm_workers=0,scientific_valid=False)
        _atomic_json(out/'summary.json',summary);_atomic_json(out/'progress.json',{k:v for k,v in summary.items() if k!='receipts'})
        if failed:
            if not args.allow_unresolved_holdout or not args.fit_after:return 2
            unresolved_holdout_cases(plan,summary,allow=True)
        if args.fit_after:
            command=[sys.executable,str(ROOT/'scripts/fit_v11_conditional.py'),'--run',str(out),'--out',str(out/'fits'),'--native-bin',str(native.path)]
            if args.allow_unresolved_holdout:command.append('--allow-unresolved-holdout')
            subprocess.run(command,check=True)
    return 0

if __name__=='__main__':raise SystemExit(main())
