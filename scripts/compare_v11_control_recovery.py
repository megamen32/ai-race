#!/usr/bin/env python3
"""Compare every original and corrected Q5 request/result; no numerical rerun."""
from __future__ import annotations
import argparse
from collections import Counter
import csv
import gzip
import io
import json
from pathlib import Path
import re
import sys
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from versions.v11.engine import strict_json,object_sha256,file_sha256,_atomic_json,_atomic_bytes,_exclusive_lock
TIMING_KEYS=frozenset(('elapsed_seconds','duration_seconds','Seconds','seconds'))

def normalized(value):
    if isinstance(value,dict):return {k:normalized(v) for k,v in value.items() if k not in TIMING_KEYS}
    if isinstance(value,list):return [normalized(v) for v in value]
    return value

def read_payload(path):
    raw=gzip.decompress(Path(path).read_bytes())
    # First reject duplicates and nonfinite numbers with the common decoder.
    strict_json(raw)
    # Go serializes negative binary64 zero as "-0"; preserve that sign even
    # though the JSON token does not have a decimal point.
    return json.loads(raw,parse_int=lambda token: -0.0 if token=='-0' else int(token))

def fingerprint(value):
    return object_sha256(normalized(value))

def comparison_kind(old_status,new_status,same):
    if new_status!='complete':return 'new_failure' if old_status=='complete' else 'still_unresolved'
    if old_status!='complete':return 'recovered'
    return 'unchanged_complete' if same else 'changed_complete'

def source_pair(old,new):
    a=strict_json((old/'plan.json').read_bytes());b=strict_json((new/'plan.json').read_bytes())
    left={r['CaseID']:r for r in a['requests']};right={r['CaseID']:r for r in b['requests']}
    if len(left)!=len(a['requests']) or len(right)!=len(b['requests']) or left.keys()!=right.keys() or len(left)!=5760:
        raise ValueError('The complete original/corrected Q5 case set is required')
    if a.get('scientific_valid') is not False or b.get('scientific_valid') is not False:
        raise ValueError('Replay comparison is development evidence only')
    for key in left:
        if object_sha256(left[key])!=object_sha256(right[key]):
            raise ValueError('Changed original request: '+key)
    return a,b,left

def read_case(folder,case,plan,summary):
    path=folder/'cases'/case
    r=strict_json((path/'receipt.json').read_bytes())
    if (r['case_id']!=case or r['plan_sha256']!=summary['plan_sha256']
            or r['native_sha256']!=plan['native']['native_sha256']
            or r.get('scientific_valid') is not False):
        raise ValueError('Case receipt changed source or scope: '+case)
    if r['gzip_sha256']!=file_sha256(path/'result.json.gz'):
        raise ValueError('Case payload changed: '+case)
    return r,read_payload(path/'result.json.gz')

def compare(old,new,out):
    old_plan,new_plan,requests=source_pair(old,new)
    left=strict_json((old/'summary.json').read_bytes());right=strict_json((new/'summary.json').read_bytes())
    for plan,summary in [(old_plan,left),(new_plan,right)]:
        if (summary.get('scientific_valid') is not False or summary['plan_sha256']!=object_sha256(plan)
                or summary['planned']!=5760 or summary['finished']!=5760):
            raise ValueError('Every original and corrected request must have a disposition')
    economic=strict_json((ROOT/'versions/v11/inputs/economic-input.json').read_bytes())
    rows=[];groups={};counts=Counter();old_failed=new_failed=0
    for i,case in enumerate(sorted(requests),1):
        a,b=read_case(old,case,old_plan,left);c,d=read_case(new,case,new_plan,right)
        expected_request=object_sha256(dict(requests[case],Economic=economic))
        if a['request_sha256']!=expected_request or c['request_sha256']!=expected_request:
            raise ValueError('Original exact request was changed: '+case)
        fa,fb=fingerprint(b),fingerprint(d)
        kind=comparison_kind(a['status'],c['status'],fa==fb)
        old_failed+=a['status']!='complete';new_failed+=c['status']!='complete'
        q=requests[case];match=re.search(r'-(D|T|H)-r[0-9]+-',case)
        if not match:raise ValueError('Missing initial regime identity: '+case)
        row=dict(case_id=case,world=q['WorldID'],width=q['Width'],regime=match.group(1),split=q['Split'],
            disposition=kind,request_sha256=a['request_sha256'],old_payload_sha256=a['gzip_sha256'],
            new_payload_sha256=c['gzip_sha256'],old_non_timing_sha256=fa,new_non_timing_sha256=fb)
        rows.append(row);counts[kind]+=1
        key=(row['world'],row['width'],row['regime'],row['split'])
        groups.setdefault(key,Counter())[kind]+=1
        if i%100==0:_atomic_json(out/'progress.json',dict(status='comparing_preserved_results',
            compared=i,planned=5760,scientific_valid=False,llm_workers=0))
    if old_failed!=left['failed'] or new_failed!=right['failed']:raise ValueError('Failed case denominator changed')
    payload=b''.join(json.dumps(row,sort_keys=True,separators=(',',':')).encode()+b'\n' for row in rows)
    _atomic_bytes(out/'case-comparisons.jsonl.gz',gzip.compress(payload,mtime=0))
    buffer=io.StringIO();fields=['case_id','world','width','regime','split','disposition']
    writer=csv.DictWriter(buffer,fieldnames=fields);writer.writeheader()
    for row in rows:
        if row['disposition']!='unchanged_complete':writer.writerow({k:row[k] for k in fields})
    _atomic_bytes(out/'changed-cases.csv',buffer.getvalue().encode())
    summary=dict(schema='ai-race-v11/control-recovery-cohort-comparison/1',status='all_cases_compared',
        paired_requests=5760,changed_request_payloads=0,old_failed=old_failed,new_failed=new_failed,
        dispositions=dict(counts),old_plan_sha256=object_sha256(old_plan),new_plan_sha256=object_sha256(new_plan),
        old_native_sha256=old_plan['native']['native_sha256'],new_native_sha256=new_plan['native']['native_sha256'],
        case_comparisons_sha256=file_sha256(out/'case-comparisons.jsonl.gz'),
        changed_cases_sha256=file_sha256(out/'changed-cases.csv'),
        by_scenario=[dict(world=k[0],width=k[1],regime=k[2],split=k[3],dispositions=dict(v)) for k,v in sorted(groups.items())],
        scientific_valid=False,llm_workers=0,
        scope='Complete numerical recovery cohort. A changed label is not a regime effect or independent scientific observation.')
    _atomic_json(out/'summary.json',summary)
    _atomic_json(out/'progress.json',dict(status=summary['status'],paired_requests=5760,dispositions=dict(counts),
        scientific_valid=False,llm_workers=0))
    return summary

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--old',type=Path,required=True);p.add_argument('--new',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--wait',action='store_true')
    a=p.parse_args(argv);out=a.out.resolve();out.mkdir(parents=True,exist_ok=True)
    with _exclusive_lock(out/'observer.lock'):
        while not (a.new/'summary.json').exists():
            _atomic_json(out/'progress.json',dict(status='waiting_for_corrected_Q5',updated_unix=time.time(),scientific_valid=False,llm_workers=0))
            pipeline=a.new.parent.parent/'progress.json'
            if pipeline.exists() and strict_json(pipeline.read_bytes()).get('status')=='blocked_by_recorded_numerical_failure':
                _atomic_json(out/'progress.json',dict(status='source_pipeline_failed',scientific_valid=False,llm_workers=0));return 2
            if not a.wait:return 0
            time.sleep(20)
        try:
            result=compare(a.old.resolve(),a.new.resolve(),out)
        except (OSError,ValueError,KeyError,TypeError) as error:
            _atomic_json(out/'progress.json',dict(status='blocked_by_recorded_audit_failure',failure=str(error),scientific_valid=False,llm_workers=0))
            raise
        print(json.dumps({k:result[k] for k in ('status','paired_requests','old_failed','new_failed','dispositions')}),flush=True)
    return 0
if __name__=='__main__':raise SystemExit(main())
