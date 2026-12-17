#!/usr/bin/env python3
"""Resume independent numerical continuation training; no model agents.

This prepares bootstrap policy-value labels, not a power pilot, regime search
or scientific confirmation. Scientific gates remain separate and mandatory.
"""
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
from versions.v11.engine import (NativeEngine,build_native,encoded,file_sha256,
    object_sha256,strict_json,_atomic_bytes,_atomic_json,_immutable_json,_exclusive_lock)

SCHEMA='ai-race-v11/continuation-training/1'
OBSERVATION_YEARS=[0,1,2,4,6,10,15,20,30,40,50,59,65,72,83,95,107,120]
INPUTS={
    'versions/v11/inputs/economic-input.json':'3b8fa10a033454716d9c467972e05df0f05293efde67503a9835010d08d24dbe',
    'versions/v11/worlds.json':'2b1880883cb523e4a42746471d221cb495c7364722848bbd2269bf4043a017d3',
}

def requests(paths):
    for name,digest in INPUTS.items():
        if file_sha256(ROOT/name)!=digest:raise ValueError('Frozen input changed: '+name)
    economic=strict_json((ROOT/'versions/v11/inputs/economic-input.json').read_bytes())
    worlds=strict_json((ROOT/'versions/v11/worlds.json').read_bytes())
    protocol=strict_json((ROOT/'versions/v11/protocol.json').read_bytes())
    policies=protocol['reference_ensemble']['policies']
    rival=dict(power=protocol['dimensions']['reference_power'],rights=protocol['dimensions']['reference_rights'])
    rival_widths=protocol['dimensions']['reference_actors']
    if rival_widths!=[4,4]:raise ValueError('Frozen rival widths changed')
    if len(policies)!=12 or {p['family'] for p in policies}!={'D','T','H'}:raise ValueError('Frozen reference ensemble changed')
    result=[]
    for split in ('fit0','fit1','holdout'):
        for world in sorted(worlds['populations']['discovery'],key=lambda r:r['id']):
            for width in (4,20):
                for policy in sorted(policies,key=lambda p:(p['rights_cell'],p['family'])):
                    for path in range(paths):
                        case=f"{split}-{world['id']}-n{width}-{policy['family']}-r{policy['rights_cell']}-p{path:05}-focal"
                        result.append(dict(Schema=SCHEMA,CaseID=case,WorldID=world['id'],PathID=str(path),Split=split,
                            Width=width,Rule={k:policy[k] for k in ('power','rights')},Economic=economic,
                            Widths=[width,*rival_widths],Institutions=[{k:policy[k] for k in ('power','rights')},rival,rival],
                            Parameters=dict(world['parameters'],compensation_cap_fraction=.1),
                            ObservationYears=OBSERVATION_YEARS,Provider='bootstrap_indifference_v1'))
    return result

def validate(request,result):
    if result.get('Schema')!=SCHEMA or any(result.get(k) is not False for k in ('Scientific','FullSolverBenchmark','PosteriorCalibrated')):
        raise ValueError('Training scope was promoted to scientific inference')
    for name in ('CaseID','WorldID','PathID','Split','Width'):
        if result.get(name)!=request[name]:raise ValueError('Training identity changed: '+name)
    if result.get('EffectiveWidths')!=request['Widths']:raise ValueError('Training changed the frozen rival widths')
    suffix={'bootstrap_indifference_v1':'bootstrap-v1','bootstrap_exploration_v1':'exploration-v1'}.get(request['Provider'])
    if suffix is None:suffix='conditional-iteration'+str(request['Iteration'])
    expected='ai-race-v11/numeric-training/continuation/'+request['Split']+'/'+suffix
    if result.get('Namespace')!=expected:raise ValueError('Independent training namespace changed')
    if result.get('Status') not in ('complete','failed'):raise ValueError('Missing completed or failed training prefix')
    if result['Status']=='complete':
        if result['CompletedYears']<=max(request['ObservationYears']):raise ValueError('Training ended before a requested observation')
        rows=result.get('Rows') or []
        if len(rows)!=3*len(request['ObservationYears']):raise ValueError('Training observations were lost')
        if [(r['Year'],r['Country']) for r in rows]!=[(y,c) for y in sorted(request['ObservationYears']) for c in range(3)]:raise ValueError('Training row order or denominator changed')
        for row in rows:
            if len(row['Features'])!=len(result['FeatureNames']) or row['ResidualScale']<1:raise ValueError('Invalid conditional-value features or scale')
        if result['Tail']['BoundAtDecision']>1e-6:raise ValueError('Infinite-tail omission error exceeded the registered bound')
    elif not result.get('Failure'):raise ValueError('Failed training path has no reason')
    return result

def run_case(request,native,folder,plan_sha,timeout):
    folder.mkdir(parents=True,exist_ok=True)
    payload,receipt=folder/'result.json.gz',folder/'receipt.json'
    request_sha=object_sha256(request)
    if receipt.exists():
        saved=strict_json(receipt.read_bytes())
        if any(saved.get(k)!=v for k,v in dict(plan_sha256=plan_sha,request_sha256=request_sha,native_sha256=native.sha256,gzip_sha256=file_sha256(payload)).items()):raise ValueError('Saved training provenance or checksum changed')
        validate(request,strict_json(gzip.decompress(payload.read_bytes())))
        return saved
    if file_sha256(native.path)!=native.sha256:raise ValueError('Pinned native binary changed')
    started=time.monotonic()
    process=subprocess.run([str(native.path),'train-value-path'],input=encoded(request),capture_output=True,
        env=dict(os.environ,GOMAXPROCS='1'),timeout=timeout,check=False)
    _atomic_bytes(folder/'stderr.txt',process.stderr)
    try:result=validate(request,strict_json(process.stdout))
    except Exception:
        _atomic_bytes(folder/'invalid-output.bin',process.stdout)
        raise
    if (process.returncode==0)!=(result['Status']=='complete'):raise ValueError('Native exit code contradicts its training receipt')
    _atomic_bytes(payload,gzip.compress(encoded(result),mtime=0))
    saved=dict(schema='ai-race-v11/value-training-case/1',plan_sha256=plan_sha,request_sha256=request_sha,
        native_sha256=native.sha256,gzip_sha256=file_sha256(payload),case_id=request['CaseID'],split=request['Split'],
        world_id=request['WorldID'],width=request['Width'],horizon=result['BehavioralHorizon'],
        status=result['Status'],completed_years=result['CompletedYears'],failure=result.get('Failure'),
        rows=len(result.get('Rows') or []),elapsed_seconds=time.monotonic()-started,scientific_valid=False)
    _atomic_json(receipt,saved)
    return saved

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',required=True,type=Path)
    parser.add_argument('--native-bin',type=Path)
    parser.add_argument('--paths',type=int,default=1)
    parser.add_argument('--workers',type=int,default=16)
    parser.add_argument('--timeout',type=int,default=21600)
    parser.add_argument('--go',default='/usr/bin/go')
    parser.add_argument('--fit-after',action='store_true')
    parser.add_argument('--prepare-only',action='store_true')
    parser.add_argument('--policy-dir',type=Path)
    parser.add_argument('--iteration',type=int,default=0)
    parser.add_argument('--bootstrap-provider',choices=['bootstrap_indifference_v1','bootstrap_exploration_v1'],default='bootstrap_indifference_v1')
    args=parser.parse_args(argv)
    if not 1<=args.paths<=64 or not 1<=args.workers<=64 or not 1<=args.timeout<=21600:parser.error('Invalid fixed training work bounds')
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
    with _exclusive_lock(out/'run.lock'):
        native=NativeEngine(args.native_bin) if args.native_bin else build_native(go=args.go)
        if native.identity['provenance']!='verified_build_receipt':raise ValueError('Verified source-bound native build required')
        cases=requests(args.paths)
        for request in cases:request['Provider']=args.bootstrap_provider
        if args.policy_dir:
            if not 1<=args.iteration<=20:raise ValueError('Explicit fitted-policy iteration required')
            from run_v11_conditional_training import model_index
            policies=model_index(args.policy_dir.resolve(),'policy')
            for request in cases:
                request['Provider']='conditional_private_value_v1'
                request['Iteration']=args.iteration
                request['PolicySource']=dict(Kind='conditional_private_value_v1',Artifact=policies[(int(request['Parameters']['H']),'fit0')])
        elif args.iteration:raise ValueError('Bootstrap continuation has iteration0')
        # Store shared inputs once; the exact reconstructed per-case request is
        # independently hashed in every durable receipt.
        plan=dict(schema='ai-race-v11/value-training-plan/1',scope='independent bootstrap development, not scientific confirmation',
            native=native.identity,runner_sha256=file_sha256(__file__),paths_per_cell=args.paths,observation_years=OBSERVATION_YEARS,
            input_sha256={**INPUTS,'versions/v11/protocol.json':file_sha256(ROOT/'versions/v11/protocol.json')},
            requests=[{k:v for k,v in request.items() if k!='Economic'} for request in cases])
        _immutable_json(out/'plan.json',plan);plan_sha=object_sha256(plan)
        if args.prepare_only:
            print(json.dumps(dict(status='prepared',plan_sha256=plan_sha,planned=len(cases),scientific_valid=False)),flush=True)
            return 0
        completed=[]
        _atomic_json(out/'progress.json',dict(status='running',planned=len(cases),finished=0,llm_workers=0,scientific_valid=False))
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            pending={pool.submit(run_case,r,native,out/'cases'/r['CaseID'],plan_sha,args.timeout):r for r in cases}
            for future in concurrent.futures.as_completed(pending):
                try:receipt=future.result()
                except Exception as error:
                    request=pending[future]
                    receipt=dict(case_id=request['CaseID'],status='transport_incomplete',failure=str(error),scientific_valid=False)
                    _atomic_json(out/'cases'/request['CaseID']/'transport-failure.json',receipt)
                completed.append(receipt)
                progress=dict(status='running',planned=len(cases),finished=len(completed),failed=sum(r['status']!='complete' for r in completed),
                    last=completed[-1],llm_workers=0,scientific_valid=False)
                _atomic_json(out/'progress.json',progress)
                print(json.dumps({k:progress[k] for k in ('finished','planned','failed','last')},sort_keys=True),flush=True)
        completed.sort(key=lambda r:r['case_id'])
        failed=sum(r['status']!='complete' for r in completed)
        summary=dict(schema='ai-race-v11/value-training-summary/1',status='training_failed' if failed else 'bootstrap_labels_complete',
            plan_sha256=plan_sha,planned=len(cases),finished=len(completed),failed=failed,receipts=completed,llm_workers=0,scientific_valid=False)
        _atomic_json(out/'summary.json',summary)
        _atomic_json(out/'progress.json',{k:v for k,v in summary.items() if k!='receipts'})
        if failed:return 2
        if args.fit_after:
            subprocess.run([sys.executable,str(ROOT/'scripts/fit_v11_continuation.py'),'--run',str(out),'--out',str(out/'fits'),'--native-bin',str(native.path)],check=True)
        return 0

if __name__=='__main__':raise SystemExit(main())
