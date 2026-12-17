#!/usr/bin/env python3
"""Reuse checked numeric receipts after an orchestration-only source change.

Every native byte and every scientific request must remain identical. The old
run is never modified. This does not permit reuse after a model, action grid,
input, draw stream, label set, horizon or executable change.
"""
from __future__ import annotations
import argparse
import gzip
import os
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
from versions.v11.engine import strict_json,object_sha256,file_sha256,_exclusive_lock,_atomic_json


def compatible_plans(old,new):
    if old.get('schema')!=new.get('schema') or old.get('schema') not in ('ai-race-v11/conditional-training-plan/1','ai-race-v11/value-training-plan/1'):
        raise ValueError('Matching numerical training plans required')
    # The complete request list includes order, identities, policy artifacts,
    # H, private-value sampling and every allowed institution/width.
    left={k:v for k,v in old.items() if k!='runner_sha256'}
    right={k:v for k,v in new.items() if k!='runner_sha256'}
    if left!=right:raise ValueError('Only orchestration source may change when reusing numerical receipts')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',required=True,type=Path)
    parser.add_argument('--destination',required=True,type=Path)
    args=parser.parse_args(argv)
    source,destination=args.source.resolve(),args.destination.resolve()
    if source==destination:raise ValueError('Keep the old run immutable')
    with _exclusive_lock(source/'run.lock'),_exclusive_lock(destination/'run.lock'):
        old=strict_json((source/'plan.json').read_bytes());new=strict_json((destination/'plan.json').read_bytes())
        compatible_plans(old,new)
        old_sha,new_sha=object_sha256(old),object_sha256(new)
        economic_path=ROOT/'versions/v11/inputs/economic-input.json'
        economic_sha=(new.get('frozen_economic_sha256') or new['input_sha256']['versions/v11/inputs/economic-input.json'])
        if file_sha256(economic_path)!=economic_sha:raise ValueError('Frozen economics changed')
        economic=strict_json(economic_path.read_bytes())
        if new['schema']=='ai-race-v11/conditional-training-plan/1':
            from run_v11_conditional_training import validate
        else:
            from run_v11_value_training import validate
        copied=[]
        for request in new['requests']:
            case=request['CaseID'];folder=source/'cases'/case;receipt_path=folder/'receipt.json'
            if not receipt_path.exists():continue
            receipt=strict_json(receipt_path.read_bytes());payload=folder/'result.json.gz'
            full=dict(request,Economic=economic)
            expected=dict(plan_sha256=old_sha,request_sha256=object_sha256(full),native_sha256=new['native']['native_sha256'],gzip_sha256=file_sha256(payload))
            if any(receipt.get(k)!=v for k,v in expected.items()):raise ValueError('Old receipt provenance differs: '+case)
            validate(full,strict_json(gzip.decompress(payload.read_bytes())))
            target=destination/'cases'/case;target.mkdir(parents=True,exist_ok=True)
            if (target/'receipt.json').exists():raise ValueError('Destination receipt already exists: '+case)
            for filename in ('result.json.gz','stderr.txt'):
                original=folder/filename
                if original.exists():shutil.copyfile(original,target/filename)
            rebound=dict(receipt,plan_sha256=new_sha,reused_source_plan_sha256=old_sha,
                reused_source_receipt_sha256=file_sha256(receipt_path))
            _atomic_json(target/'receipt.json',rebound)
            copied.append(dict(case_id=case,status=receipt['status'],gzip_sha256=receipt['gzip_sha256']))
        result=dict(schema='ai-race-v11/orchestration-only-reuse/1',source=str(source),destination=str(destination),
            old_plan_sha256=old_sha,new_plan_sha256=new_sha,native_sha256=new['native']['native_sha256'],
            copied=len(copied),cases=copied,scientific_valid=False)
        _atomic_json(destination/'orchestration-reuse.json',result)
        print('Reused',len(copied),'checked numerical receipts; all inputs and executable identical',flush=True)
    return 0


if __name__=='__main__':raise SystemExit(main())
