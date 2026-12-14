#!/usr/bin/env python3
"""Resume a prescribed transition-domain experiment. Never a scientific run.

No LLM client, model worker, token, or network call is used. Only the pinned Go
binary runs. This deliberately does not call or unlock the scientific runner.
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from versions.v11.engine import (NativeEngine, build_native, encoded, file_sha256,
    object_sha256, strict_json, _atomic_bytes, _atomic_json, _immutable_json,
    _exclusive_lock)
from versions.v11.control_width import validate_control_path
from versions.v11.design import PowerRule

SCHEMA = 'ai-race-v11-prescribed-domain-probe/1'
NAMESPACE = 'ai-race-v11/component-domain-prescribed-release/1'


def requests():
    """Fixed discovery-only coverage, declared before any domain outcomes."""
    economic = strict_json((ROOT/'versions/v11/inputs/economic-input.json').read_bytes())
    worlds = strict_json((ROOT/'versions/v11/worlds.json').read_bytes())
    protocol = strict_json((ROOT/'versions/v11/protocol.json').read_bytes())
    policies = [p for p in protocol['reference_ensemble']['policies'] if p['rights_cell'] == 0]
    if {p['family'] for p in policies} != {'D','T','H'} or len(policies) != 3:
        raise ValueError('Frozen common-rights reference triple changed')
    result = []
    for world in sorted(worlds['populations']['discovery'], key=lambda x:x['id']):
        for width in (4,20):
            for policy in sorted(policies,key=lambda x:x['family']):
                parameters = dict(world['parameters'], compensation_cap_fraction=.1)
                result.append(dict(Schema=SCHEMA, CaseID=f"domain-{world['id']}-n{width}-{policy['family']}",
                    WorldID=world['id'],PathID='0',Width=width,Delay=8,
                    Rule={k:policy[k] for k in ('power','rights')},
                    Economic=economic,Parameters=parameters))
    if len(result) != 96:
        raise ValueError('The preregistered discovery support coverage is incomplete')
    return result


def validate(request, result):
    if result.get('schema') != SCHEMA or result.get('scientific') is not False or result.get('full_solver_benchmark') is not False:
        raise ValueError('Component output lost its explicit nonscientific scope')
    for source,target in [('CaseID','case_id'),('WorldID','world_id'),('PathID','path_id'),('Width','width')]:
        if result.get(target) != request[source]:
            raise ValueError('Component case identity changed')
    status = result.get('status')
    count = result.get('completed_years')
    if status not in ('complete','failed') or not isinstance(count,int) or not 0 <= count <= 60:
        raise ValueError('Missing actual completion/failure receipt')
    if (status == 'complete') != (count == 60) or (status == 'failed' and not result.get('failure')):
        raise ValueError('Component status hides incomplete years')
    control = validate_control_path(result['control_path'])
    fiscal = result['fiscal_path']
    for path in (control,fiscal):
        for key in ('case_id','world_id','path_id','status'):
            if path[key] != result[key]:
                raise ValueError('Actual observation identity/status mismatch')
        if path['namespace'] != NAMESPACE:
            raise ValueError('Planning or scientific observations mixed into support evidence')
    family=PowerRule(**request['Rule']['power']).family
    if control['initial_families'] != [family]*3 or fiscal['initial_families'] != [family]*3:
        raise ValueError('Assigned initial regime was relabelled')
    if control['initial_nominal_widths'] != [request['Width']]*3:
        raise ValueError('Assigned nominal width changed')
    if len(control['records']) != 3*(count+1):
        raise ValueError('Control observations do not cover the exact completed prefix')
    rows = fiscal['records']
    executed = len(rows)//3
    if len(rows)%3 or executed not in (count,count+1) or executed>60:
        raise ValueError('Fiscal observation prefix or failed-stage denominator is invalid')
    if status=='complete' and executed != 60:
        raise ValueError('Completed path has missing fiscal years')
    for index,row in enumerate(rows):
        if (row['year'],row['country']) != (index//3,index%3):
            raise ValueError('Fiscal years or countries were duplicated/dropped')
    return result


def run_case(request, native, folder, plan_sha, timeout):
    folder.mkdir(parents=True,exist_ok=True)
    payload, receipt = folder/'result.json.gz', folder/'receipt.json'
    request_sha = object_sha256(request)
    if receipt.exists():
        saved = strict_json(receipt.read_bytes())
        if saved.get('plan_sha256') != plan_sha or saved.get('request_sha256') != request_sha or saved.get('native_sha256') != native.sha256 or saved.get('gzip_sha256') != file_sha256(payload):
            raise ValueError('Saved component receipt or payload checksum differs')
        result = validate(request, strict_json(gzip.decompress(payload.read_bytes())))
        if saved.get('status') != result['status']:
            raise ValueError('Saved completion status differs from retained observations')
        return saved
    if file_sha256(native.path) != native.sha256:
        raise ValueError('Pinned native binary changed')
    environment = dict(os.environ,GOMAXPROCS='1')
    started = time.monotonic()
    process = subprocess.run([str(native.path),'audit-domain-path'],input=encoded(request),
        capture_output=True,env=environment,timeout=timeout,check=False)
    if process.returncode:
        raise RuntimeError(process.stderr.decode(errors='replace')[-4000:])
    result = validate(request,strict_json(process.stdout))
    compressed = gzip.compress(encoded(result),mtime=0)
    _atomic_bytes(payload,compressed)
    saved = dict(schema='ai-race-v11-domain-support-case/1',plan_sha256=plan_sha,
        request_sha256=request_sha,native_sha256=native.sha256,gzip_sha256=file_sha256(payload),
        case_id=request['CaseID'],status=result['status'],completed_years=result['completed_years'],
        failure=result.get('failure'),failure_year=result['failure_year'],
        elapsed_seconds=time.monotonic()-started,scientific_valid=False,
        full_solver_benchmark=False)
    _atomic_json(receipt,saved)
    return saved


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',required=True,type=Path)
    parser.add_argument('--workers',type=int,default=6)
    parser.add_argument('--timeout',type=int,default=21600)
    parser.add_argument('--go',default='/usr/bin/go')
    parser.add_argument('--native-bin',type=Path)
    args=parser.parse_args(argv)
    if not 1<=args.workers<=16 or not 1<=args.timeout<=21600:
        parser.error('Workers1..16 and per-path timeout<=21600 seconds required')
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
    with _exclusive_lock(out/'run.lock'):
        native=NativeEngine(args.native_bin) if args.native_bin else build_native(go=args.go)
        if native.identity["provenance"] != "verified_build_receipt":
            raise ValueError("A source-bound native build receipt is required")
        cases=requests()
        plan=dict(schema='ai-race-v11-domain-support-plan/1',scope='component support experiment, not full-solver benchmark or scientific sample',
            native=native.identity,runner_sha256=file_sha256(__file__),requests=cases,
            input_sha256={str(p.relative_to(ROOT)):file_sha256(p) for p in [ROOT/'versions/v11/worlds.json',ROOT/'versions/v11/inputs/economic-input.json',ROOT/'versions/v11/protocol.json']})
        _immutable_json(out/'plan.json',plan);plan_sha=object_sha256(plan)
        receipts=[]
        _atomic_json(out/'progress.json',dict(status='running',planned=len(cases),finished=0,scientific_valid=False,llm_workers=0))
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            work={pool.submit(run_case,r,native,out/'cases'/r['CaseID'],plan_sha,args.timeout):r for r in cases}
            for future in concurrent.futures.as_completed(work):
                receipts.append(future.result())
                progress=dict(status='running',planned=len(cases),finished=len(receipts),
                    component_failures=sum(r['status']=='failed' for r in receipts),
                    last=receipts[-1],scientific_valid=False,llm_workers=0)
                _atomic_json(out/'progress.json',progress)
                print(json.dumps({k:progress[k] for k in ('finished','planned','component_failures')},ensure_ascii=False),flush=True)
        receipts.sort(key=lambda r:r['case_id'])
        summary=dict(schema='ai-race-v11-domain-support-summary/1',status='component_completed',
            plan_sha256=plan_sha,planned=len(cases),finished=len(receipts),
            complete_paths=sum(r['status']=='complete' for r in receipts),
            failed_paths=sum(r['status']=='failed' for r in receipts),receipts=receipts,
            scientific_valid=False,full_solver_benchmark=False,llm_workers=0)
        _atomic_json(out/'summary.json',summary)
        _atomic_json(out/'progress.json',{k:v for k,v in summary.items() if k!='receipts'})
        print(json.dumps({k:v for k,v in summary.items() if k!='receipts'}),flush=True)
    return 0


if __name__=='__main__':
    raise SystemExit(main())
