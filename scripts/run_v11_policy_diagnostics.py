#!/usr/bin/env python3
"""Resume paired60-year learned-policy diagnostics after each fitted iteration.

Ordinary numerical supervision only. These development checks never authorize
scientific search, substitute for the240-path full-solver benchmark, or lock N.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
from versions.v11.engine import (NativeEngine,encoded,file_sha256,object_sha256,
    strict_json,_atomic_bytes,_atomic_json,_immutable_json,_exclusive_lock,
    validate_fiscal_metrics,FISCAL_RULE_ID)
from versions.v11.control_width import validate_control_path
from run_v11_value_training import requests as training_requests,INPUTS
from run_v11_conditional_training import model_index
from run_v11_numeric_pipeline import completed_stage, verified_prior_audits
from report_v11_policy_diagnostics import publish as publish_diagnostics

VARIANTS=('fit0','fit1','action_refinement')


def requests(models,iteration,paths):
    if not 1<=iteration<=20 or not 1<=paths<=128:raise ValueError('Explicit bounded diagnostic sample required')
    training=training_requests(1)
    representatives={h:min(r['WorldID'] for r in training if r['Parameters']['H']==h) for h in (6,12,24)}
    chosen=[r for r in training if r['Split']=='holdout' and '-r2-' in r['CaseID'] and r['WorldID']==representatives[int(r['Parameters']['H'])]]
    if len(chosen)!=18:raise ValueError('Diagnostic world/horizon/class/width coverage changed')
    output=[]
    for source in chosen:
        h=int(source['Parameters']['H']);stem=source['CaseID'].replace('holdout-','').replace('-p00000-focal','')
        for path in range(paths):
            for variant in VARIANTS:
                fit='fit1' if variant=='fit1' else 'fit0'
                output.append(dict(Schema='ai-race-v11/evaluated-path/1',Scope='development',
                    CaseID=f'iteration{iteration:02d}-{stem}-p{path:05d}-{variant}',
                    WorldID=source['WorldID'],PathID=str(path),Seed='20261214',
                    Namespace=f'ai-race-v11/numeric-policy-diagnostics/iteration{iteration}',
                    Years=60,Widths=source['Widths'],Policies=source['Institutions'],
                    Economic=source['Economic'],Parameters=source['Parameters'],
                    Policy=dict(Kind='conditional_private_value_v1',Artifact=models[h,fit]),
                    MechanismMask=63,OffTrust=0.,LeaderPerfect=False,LeaderPerfectCountry=-1,
                    Audit=variant=='action_refinement',AmendmentFinalists=[]))
    return output


def validate(request,result):
    if result.get('schema')!='ai-race-v11/evaluated-path/1' or result.get('scientific') is not False or result.get('full_solver_benchmark') is not False:
        raise ValueError('A development diagnostic was misclassified')
    for key in ('CaseID','WorldID','PathID','Seed','Namespace'):
        wire={'CaseID':'case_id','WorldID':'world_id','PathID':'path_id','Seed':'seed','Namespace':'namespace'}[key]
        if result.get(wire)!=request[key]:raise ValueError('Diagnostic identity differs: '+key)
    if result.get('event_namespace')!=request['Namespace']+'/seed/'+request['Seed']:
        raise ValueError('Diagnostic event stream or canonical seed changed')
    if result.get('status') not in ('complete','failed'):raise ValueError('Diagnostic has no completion/failure status')
    if result['status']=='failed' and not result.get('failure'):raise ValueError('Missing failed-path reason')
    years=result.get('years',[])
    if [r['year'] for r in years]!=list(range(result['completed_years']+1)):
        raise ValueError('Actual reporting endpoints omitted or duplicated')
    if result['status']=='complete' and (result['completed_years']!=60 or len(years)!=61):
        raise ValueError('Complete path does not include all60 years')
    control=validate_control_path(result['control_path'])
    for field in ('case_id','world_id','path_id','namespace','status'):
        if control[field]!=result[field]:raise ValueError('Control observations differ from actual path')
    if control['initial_nominal_widths']!=request['Widths']:raise ValueError('Focal/rival width changed')
    checked=dict(status='complete' if result['status']=='complete' else 'gate_failed',
        diagnostics=dict(fiscal_rule=FISCAL_RULE_ID,engine_scope='full_model'),metrics=[result['metrics']])
    validate_fiscal_metrics(dict(policies=request['Policies'],fiscal_rule=FISCAL_RULE_ID),checked)
    return result


def run_case(request,native,folder,plan_sha,timeout):
    folder.mkdir(parents=True,exist_ok=True);payload=folder/'result.json.gz';receipt=folder/'receipt.json'
    identity=dict(plan_sha256=plan_sha,request_sha256=object_sha256(request),native_sha256=native.sha256)
    if receipt.exists():
        old=strict_json(receipt.read_bytes())
        if any(old.get(k)!=v for k,v in identity.items()) or old['gzip_sha256']!=file_sha256(payload):
            raise ValueError('Saved diagnostic receipt/payload/source changed')
        validate(request,strict_json(gzip.decompress(payload.read_bytes())))
        return old
    if file_sha256(native.path)!=native.sha256:raise ValueError('Frozen native executable changed')
    started=time.monotonic()
    process=subprocess.run([str(native.path),'run-evaluated-path'],input=encoded(request),
        capture_output=True,timeout=timeout,env=dict(os.environ,GOMAXPROCS='1'))
    _atomic_bytes(folder/'stderr.txt',process.stderr)
    try:result=validate(request,strict_json(process.stdout))
    except Exception:
        _atomic_bytes(folder/'invalid-output.bin',process.stdout);raise
    if (process.returncode==0)!=(result['status']=='complete'):raise ValueError('Diagnostic exit status contradicts result')
    _atomic_bytes(payload,gzip.compress(encoded(result),mtime=0))
    receipt=dict(schema='ai-race-v11/policy-diagnostic-case/1',**identity,case_id=request['CaseID'],
        gzip_sha256=file_sha256(payload),status=result['status'],failure=result.get('failure'),
        completed_years=result['completed_years'],elapsed_seconds=time.monotonic()-started,
        scientific_valid=False,full_solver_benchmark=False)
    if result['status']=='complete':
        receipt['final_gdp']=result['years'][-1]['gdp']
        receipt['unresolved_iteration_years']=result['metrics']['unresolved_iteration_years']
    _atomic_json(folder/'receipt.json',receipt);return receipt


def run_iteration(qfolder,out,native,iteration,paths,workers,timeout):
    fit=completed_stage(qfolder,'conditional')
    if fit is None:raise ValueError('Complete conditional labels and fitted models required')
    models=model_index(qfolder/'fits','policy');cases=requests(models,iteration,paths)
    plan=dict(schema='ai-race-v11/policy-diagnostics-plan/1',native=native.identity,
        iteration=iteration,paths_per_cell=paths,variants=list(VARIANTS),fit=fit,
        input_sha256={**INPUTS,'versions/v11/protocol.json':file_sha256(ROOT/'versions/v11/protocol.json')},
        source_sha256={p:file_sha256(ROOT/p) for p in ('scripts/run_v11_policy_diagnostics.py',
            'scripts/run_v11_value_training.py','scripts/run_v11_conditional_training.py',
            'scripts/run_v11_numeric_pipeline.py','scripts/report_v11_policy_diagnostics.py',
            'versions/v11/engine.py','versions/v11/control_width.py')},
        requests=[{k:v for k,v in r.items() if k!='Economic'} for r in cases],
        scientific_valid=False,full_solver_benchmark=False,
        scope='paired development sensitivity, complete60-year outcomes and actual control/fiscal paths')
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
                    failed=sum(r['status']!='complete' for r in receipts),last=receipt,llm_workers=0,scientific_valid=False))
        lookup={r['case_id']:r for r in receipts};pairs=[]
        for request in cases:
            if not request['CaseID'].endswith('-fit0'):continue
            stem=request['CaseID'][:-len('-fit0')];base=lookup[stem+'-fit0']
            for variant in ('fit1','action_refinement'):
                changed=lookup[stem+'-'+variant]
                row=dict(case=stem,variant=variant,world_id=request['WorldID'],width=request['Widths'][0],
                    horizon=request['Parameters']['H'],status='paired' if base['status']==changed['status']=='complete' else 'unresolved')
                if row['status']=='paired':
                    row.update(base_gdp=base['final_gdp'][0],changed_gdp=changed['final_gdp'][0],
                        paired_change=changed['final_gdp'][0]-base['final_gdp'][0],
                        base_unresolved_years=base['unresolved_iteration_years'],
                        changed_unresolved_years=changed['unresolved_iteration_years'])
                pairs.append(row)
        summary=dict(schema='ai-race-v11/policy-diagnostics-summary/1',plan_sha256=digest,
            status='diagnostics_complete',planned=len(cases),finished=len(receipts),
            failed=sum(r['status']!='complete' for r in receipts),receipts=sorted(receipts,key=lambda r:r['case_id']),
            paired_sensitivities=pairs,scientific_valid=False,full_solver_benchmark=False,llm_workers=0,
            scope='development only; no independent reference scale, power, numerical eligibility or regime superiority claim')
        _atomic_json(out/'summary.json',summary)
        _atomic_json(out/'progress.json',{k:v for k,v in summary.items() if k not in ('receipts','paired_sensitivities')})
        publish_diagnostics(out,out/'control-report',plot=True)
        return summary


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--pipeline-run',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--native-bin',type=Path,required=True);p.add_argument('--paths',type=int,default=1)
    p.add_argument('--workers',type=int,default=4);p.add_argument('--iterations',type=int,default=20)
    p.add_argument('--timeout',type=int,default=21600)
    p.add_argument('--start-iteration',type=int,default=1,help='Resume after source-bound completed audit iterations')
    a=p.parse_args(argv)
    if not 1<=a.paths<=128 or not 1<=a.workers<=16 or not 1<=a.start_iteration<=a.iterations<=20 or not 1<=a.timeout<=21600:p.error('Invalid diagnostic work bounds')
    out=a.out.resolve();out.mkdir(parents=True,exist_ok=True);pipeline=a.pipeline_run.resolve()
    native=NativeEngine(a.native_bin)
    if native.identity['provenance']!='verified_build_receipt':raise ValueError('Source-bound native executable required')
    with _exclusive_lock(out/'supervisor.lock'):
        prior=verified_prior_audits(out,a.start_iteration)
        _immutable_json(out/'supervisor-plan.json',dict(schema='ai-race-v11/policy-diagnostics-supervisor/1',
            pipeline=str(pipeline),native=native.identity,paths=a.paths,iterations=a.iterations,
            start_iteration=a.start_iteration,retained_iterations=prior,
            script_sha256=file_sha256(__file__),scientific_valid=False,llm_workers=0))
        for iteration in range(a.start_iteration,a.iterations+1):
            qfolder=pipeline/f'iteration-{iteration:02d}'/'conditional'
            while completed_stage(qfolder,'conditional') is None:
                _atomic_json(out/'progress.json',dict(status='waiting_for_fitted_policy',iteration=iteration,
                    source=str(qfolder),updated_unix=time.time(),scientific_valid=False,llm_workers=0))
                state=pipeline/'progress.json'
                if state.exists() and strict_json(state.read_bytes()).get('status')=='blocked_by_recorded_numerical_failure':
                    _atomic_json(out/'progress.json',dict(status='source_pipeline_failed',iteration=iteration,
                        source_progress=str(state),scientific_valid=False,llm_workers=0))
                    return 2
                time.sleep(20)
            result=run_iteration(qfolder,out/f'iteration-{iteration:02d}',native,iteration,a.paths,a.workers,a.timeout)
            _atomic_json(out/'progress.json',dict(status='iteration_diagnostics_complete',iteration=iteration,
                planned=result['planned'],finished=result['finished'],failed=result['failed'],scientific_valid=False,llm_workers=0))
        _atomic_json(out/'progress.json',dict(status='all_iteration_diagnostics_complete',iterations=a.iterations,
            scientific_valid=False,llm_workers=0))
    return 0


if __name__=='__main__':raise SystemExit(main())
