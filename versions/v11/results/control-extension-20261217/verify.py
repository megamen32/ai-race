#!/usr/bin/env python3
"""Read-only verification of the preserved numerical repair evidence."""
from pathlib import Path
import gzip,hashlib,json,struct,sys
BASE=Path(__file__).resolve().parent
ROOT=BASE.parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from versions.v11.engine import object_sha256
from run_v11_conditional_training import validate as validate_conditional
from run_v11_policy_diagnostics import validate as validate_path
TIMING={'elapsed_seconds','duration_seconds','Seconds','seconds'}
def read(path):
    raw=path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix=='.gz' else raw)
def compare(a,b):
    if type(a) is not type(b):raise ValueError('Changed JSON type')
    if isinstance(a,float):
        if struct.pack('>d',a)!=struct.pack('>d',b):raise ValueError('Changed binary64 value')
        return 1
    if isinstance(a,dict):
        ka=set(a)-TIMING;kb=set(b)-TIMING
        if ka!=kb:raise ValueError('Changed non-timing keys')
        return sum(compare(a[k],b[k]) for k in sorted(ka))
    if isinstance(a,list):
        if len(a)!=len(b):raise ValueError('Changed list denominator')
        return sum(compare(x,y) for x,y in zip(a,b))
    if a!=b:raise ValueError('Changed non-timing value')
    return 0
def verify():
    manifest=read(BASE/'manifest.json')
    for item in manifest['files']:
        p=BASE/item['path']
        if hashlib.sha256(p.read_bytes()).hexdigest()!=item['sha256']:
            raise ValueError('Changed evidence: '+item['path'])
    results=[]
    for item in manifest['cases']:
        folder=BASE/item['directory'];request=read(folder/'request.json.gz')
        result=read(folder/'result.json.gz');old=read(folder/'previous-result.json.gz')
        if object_sha256(request)!=item['request_sha256']:raise ValueError('Changed exact original request')
        receipt=read(folder/'receipt.json')
        if receipt['exit_code'] or receipt['native_sha256']!=manifest['native_sha256']:
            raise ValueError('Replay execution/source mismatch')
        row=dict(name=item['name'],case_id=item['case_id'],status='passed')
        if item['kind']=='unchanged':
            validate_path(request,result)
            if result['status']!='complete':raise ValueError('Incomplete 60-year replay')
            row['binary64_values_identical']=compare(old,result)
            row['country_endpoints']=len(result['control_path']['records'])
        else:
            validate_conditional(request,result)
            if old['Status']!='failed' or result['Status']!='complete':
                raise ValueError('Original failure was not recovered')
            row['complete_paired_labels']=len(result['Rows'])
            row['root_completed_years']=result['CompletedYears']
        results.append(row)
    if len(results)!=6:raise ValueError('Six exact-request replays required')
    checks=read(BASE/'checks.json')
    if not checks['passed'] or any(r['exit_code'] for r in checks['results']):
        raise ValueError('Component checks did not pass')
    return dict(schema='ai-race-v11/control-extension-verification/1',passed=True,
        native_sha256=manifest['native_sha256'],
        manifest_sha256=hashlib.sha256((BASE/'manifest.json').read_bytes()).hexdigest(),
        results=results,scientific_valid=False,
        scope='Numerical domain repair and exact unchanged-range replays, not conditional-value precision or scientific confirmation')
if __name__=='__main__':print(json.dumps(verify(),sort_keys=True,indent=2))
