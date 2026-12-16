import concurrent.futures,gzip,json,os,struct,subprocess,sys,time
from pathlib import Path
ROOT=Path('/home/roomhacker/worktrees/ai-race/v10-f-width-20261213')
OUT=ROOT/'out/v11-production-development-20261216/information-boundary'
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from versions.v11.engine import build_native,encoded,file_sha256,object_sha256,_atomic_json,_atomic_bytes,strict_json
ENV=dict(os.environ,GOMAXPROCS='8',CGO_ENABLED='0',GOPROXY='off',GOSUMDB='off',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1')
start=time.time()
os.environ['GOMAXPROCS']='4'
test_receipt=strict_json((OUT/'native-tests.json').read_bytes())
assert test_receipt['exit_code']==0 and not test_receipt['failed']
native=build_native(go='/usr/bin/go')
_atomic_json(OUT/'native.json',dict(path=str(native.path),**native.identity))
env=dict(ENV,GOMAXPROCS='1')
def normalized(x):
 if isinstance(x,dict):return {k:normalized(v) for k,v in x.items() if k not in ('Seconds','seconds','YearSeconds')}
 if isinstance(x,list):return [normalized(v) for v in x]
 if isinstance(x,float):return ('float64',struct.pack('!d',x).hex())
 return x
def run(command,request,stem,old,expected_equal):
 begun=time.time()
 saved=OUT/(stem+'.receipt.json')
 if saved.exists():
  old_receipt=strict_json(saved.read_bytes())
  if old_receipt['exit_code']==0 and old_receipt['native_sha256']==native.sha256 and old_receipt['request_sha256']==object_sha256(request):return old_receipt
 process=subprocess.run([str(native.path),command],input=encoded(request),capture_output=True,env=env,timeout=1800)
 _atomic_bytes(OUT/(stem+'.stderr.txt'),process.stderr)
 _atomic_bytes(OUT/(stem+'.json.gz'),gzip.compress(process.stdout,mtime=0))
 result=strict_json(process.stdout)
 equal=normalized(result)==normalized(old)
 row=dict(command=command,request_sha256=file_sha256(OUT/(stem+'.request.json')),native_sha256=native.sha256,exit_code=process.returncode,elapsed=time.time()-begun,bitwise_equal_excluding_timings=equal,expected_equal=expected_equal)
 if command=='train-conditional-path':
  if len(result.get('Rows') or [])!=len(old.get('Rows') or []):raise ValueError('conditional denominator changed')
  changes=[]
  for a,b in zip(old['Rows'],result['Rows']):
   if normalized(a['Key'])!=normalized(b['Key']) or normalized(a['BaseFeatures'])!=normalized(b['BaseFeatures']):raise ValueError('root information changed')
   changes.append(dict(key=a['Key'],old_gain=a['Gain'],new_gain=b['Gain'],old_baseline=a['BaselineValue'],new_baseline=b['BaselineValue'],changed=normalized(a)!=normalized(b)))
  row['changed_rows']=sum(x['changed'] for x in changes);row['rows']=len(changes)
  _atomic_json(OUT/(stem+'.changes.json'),changes)
 _atomic_json(OUT/(stem+'.receipt.json'),row)
 if process.returncode or (expected_equal and not equal):raise ValueError('compatibility replay failed: '+stem)
 return row
jobs=[]
profile=ROOT/'out/v11-production-development-20261216/profile-baseline'
request=strict_json((profile/'request.json').read_bytes());old=strict_json((profile/'result.json').read_bytes())
jobs.append(('run-evaluated-path',request,'actual-sixty-year',old,True))
vroot=ROOT/'out/v11-numerical-supervision-anchor-20261216/pipeline/iteration-03/continuation'
plan=strict_json((vroot/'plan.json').read_bytes())
chosen=next(r for r in plan['requests'] if r['Width']==20 and r['Parameters']['H']==24 and r['Split']=='fit0' and '-D-r0-' in r['CaseID'])
chosen['Economic']=strict_json((ROOT/'versions/v11/inputs/economic-input.json').read_bytes())
original_receipt=strict_json((vroot/'cases'/chosen['CaseID']/'receipt.json').read_bytes())
assert object_sha256(chosen)==original_receipt['request_sha256']
old=strict_json(gzip.decompress((vroot/'cases'/chosen['CaseID']/'result.json.gz').read_bytes()))
jobs.append(('train-value-path',chosen,'infinite-training-path',old,True))
qroot=ROOT/'out/v11-numerical-supervision-anchor-20261216/pipeline/iteration-04/conditional'
plan=strict_json((qroot/'plan.json').read_bytes())
for suffix in ['fit0-d006-n20-T-r2-p00000-focal-y0to0','fit1-d006-n4-T-r0-p00000-focal-y10to10']:
 request=next(r for r in plan['requests'] if r['CaseID']==suffix)
 request['Economic']=strict_json((ROOT/'versions/v11/inputs/economic-input.json').read_bytes())
 original_receipt=strict_json((qroot/'cases'/suffix/'receipt.json').read_bytes())
 assert object_sha256(request)==original_receipt['request_sha256']
 old=strict_json(gzip.decompress((qroot/'cases'/suffix/'result.json.gz').read_bytes()))
 jobs.append(('train-conditional-path',request,'conditional-'+str(len(jobs)),old,False))
for command,request,stem,old,equal in jobs:_atomic_json(OUT/(stem+'.request.json'),request)
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
 receipts=list(pool.map(lambda job:run(*job),jobs))
_atomic_json(OUT/'replay-summary.json',dict(scientific_valid=False,native=native.identity,tests=test_receipt,replays=receipts,total_seconds=time.time()-start))
