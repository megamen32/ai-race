#!/usr/bin/env python3
"""Bounded stdlib-only regression for the actual recursive physical C++ source.

Default install location: versions/v10_recursive/tests/physics_exact/.
Only a preserved C++ translation unit/header are duplicated, not the Go engine.
No trajectory simulations, parameter selection, or scientific gate decisions.
"""
import argparse
import ctypes
import hashlib
import json
import math
from pathlib import Path
import subprocess
import tempfile
import time

HERE=Path(__file__).resolve().parent
DP=ctypes.POINTER(ctypes.c_double)
IP=ctypes.POINTER(ctypes.c_int)
PINNED={
    'physics.cpp':'1935bb27c4b24e4109324dcf4ae48742640d238e87d8b0d780db3e052ab17a5a',
    'physics.h':'412ac19478cba5781e85ef09ceaec85efc38719bc24bdfa18f9422f205e88b0f',
}
REVISION='2ad06a83c6fc78a2d7aac9dfe73139a835b60058'

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def run(command,timeout=120):
    result=subprocess.run(command,check=True,text=True,capture_output=True,timeout=timeout)
    return result.stdout

def load_valuation(path):
    library=ctypes.CDLL(str(path))
    fn=library.f_physical_values_delivery
    fn.restype=ctypes.c_int
    fn.argtypes=[ctypes.c_int]*5+[ctypes.c_double]*4+[DP]*8+[IP,DP,DP,ctypes.c_double,DP]
    return library,fn

def darr(values):
    return (ctypes.c_double*len(values))(*values)

def fixture(ref,n,debt,previous,year=7,horizon=12):
    cfg,constants=ref['config'],ref['constants']
    base=ref['country'][0]
    total_gdp=111669.432109121
    weights=list(range(1,n+1));denominator=sum(weights)
    country=[]
    for weight in weights:
        y=total_gdp*(weight/denominator);scale=y/base[0]
        country.append([y,1,base[2]*scale,base[3]*scale,base[4]*scale,base[5],1,1,base[8],base[9]*scale])
    times=year+horizon+1
    supply0=cfg['supply0']*total_gdp/sum(c[0] for c in ref['country'])
    supply=[supply0*math.exp(cfg['supply_growth']*t) for t in range(times)]
    growth=[math.exp(cfg['base_growth']*t) for t in range(times)]
    gridcap=[cfg['energy_share']*c[9]*math.exp(cfg['grid_growth']*t)/cfg['energy_intensity'] for t in range(times) for c in country]
    policy=[[0,0,0,0,1,.2,(j%4)/4,0] for j in range(n)]
    stocks=[[c[2],c[3],c[4],0,1,0,debt*c[0]*constants[0]/(constants[6]+constants[5])] for c in country]
    alignment=[(j%5)/4 for j in range(n)]
    skill=[.7+.15*(j%3) for j in range(n)]
    memory=[(j+previous)%3 for j in range(n)];memory[n//3]=previous
    arrays=[darr(constants),darr(sum(country,[])),darr(supply),darr(growth),darr(gridcap),darr(ref['targets']),darr(sum(policy,[])),darr(sum(stocks,[]))]
    return dict(n=n,year=year,horizon=horizon,focal=n//3,discount=cfg['discount'],arrays=arrays,
                previous=(ctypes.c_int*n)(*memory),alignment=darr(alignment),skill=darr(skill))

def evaluate(fn,f,grant,delivery):
    out=(ctypes.c_double*20)()
    status=fn(f['n'],f['year'],f['horizon'],f['focal'],int(grant),f['discount'],.25,.02,.02,
              *f['arrays'],f['previous'],f['alignment'],f['skill'],delivery,out)
    return status,bytes(out)

def valuation_checks(baseline,enabled,ref):
    checks=0;statuses={}
    for n in (1,3,232):
        for horizon in (1,12):
            for debt in (0,.9,1.05):
                for previous in (0,1,2):
                    f=fixture(ref,n,debt,previous,horizon=horizon)
                    for grant in (False,True):
                        for delivery in (0,.35,1):
                            a=evaluate(baseline,f,grant,delivery)
                            b=evaluate(enabled,f,grant,delivery)
                            if a!=b:
                                raise AssertionError(('physical branch status/bytes changed',n,horizon,debt,previous,grant,delivery,a[0],b[0]))
                            checks+=1;statuses[str(a[0])]=statuses.get(str(a[0]),0)+1
    f=fixture(ref,232,.4,1)
    for delivery in (-.1,1.1,math.nan,math.inf):
        a=evaluate(baseline,f,False,delivery);b=evaluate(enabled,f,False,delivery)
        if a!=b or a[0]!=9:
            raise AssertionError('invalid delivery rejection or output bytes changed')
        checks+=1;statuses[str(a[0])]=statuses.get(str(a[0]),0)+1
    if not all(statuses.get(key) for key in ('0','1','9')):
        raise AssertionError('valuation tests omitted success, physical failure, or invalid-input paths')
    return dict(checks=checks,status_counts=statuses,comparison='status plus all20 output doubles byte-for-byte, including partial failure outputs')

def main():
    root=HERE.parents[1]
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate',type=Path,default=root/'engine'/'physics.cpp')
    parser.add_argument('--header',type=Path)
    parser.add_argument('--physical-reference',type=Path,default=root/'inputs'/'physical_reference.json')
    parser.add_argument('--compiler',default='g++')
    parser.add_argument('--market-fixtures',type=int,default=1000)
    parser.add_argument('--expect-market-default',type=int,choices=(0,1),default=1,
                        help='0 is only for the pre-adoption isolated source; normal CI requires1')
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if not 100<=args.market_fixtures<=1000000:
        parser.error('--market-fixtures must be100..1000000')
    candidate=args.candidate.resolve()
    header=(args.header or candidate.with_name('physics.h')).resolve()
    physical=args.physical_reference.resolve()
    if header.name!='physics.h':
        raise ValueError('--header must identify the physics.h actually included by the source')
    for path in (candidate,header,physical):
        if not path.is_file():raise FileNotFoundError(path)
    frozen=HERE/'frozen'
    manifest=json.loads((frozen/'manifest.json').read_text())
    if manifest!={'revision':REVISION,'files':PINNED}:
        raise AssertionError('preserved baseline manifest changed')
    for name,value in PINNED.items():
        if sha(frozen/name)!=value:raise AssertionError('preserved baseline changed: '+name)
    before={'candidate':sha(candidate),'header':sha(header),'physical_reference':sha(physical)}
    test_sources={'harness':sha(HERE/'regression.cpp'),'runner':sha(__file__)}
    flags=['-O3','-std=c++17','-ffp-contract=off']
    # Check the ordinary source default separately from explicit comparison flags.
    macros=run([args.compiler,'-std=c++17','-I',str(header.parent),'-E','-dM',str(candidate)])
    definitions=dict(line.split(maxsplit=2)[1:] for line in macros.splitlines() if line.startswith('#define ') and len(line.split(maxsplit=2))==3)
    default=definitions.get('F_MARKET_ANALYTIC')
    if default!=str(args.expect_market_default):
        raise AssertionError(f'ordinary source market default is{default!r}, expected{args.expect_market_default}; CI must exercise the adopted default')
    memo_default=definitions.get('F_EXACT_CONTINUATION_MEMO')
    if memo_default!='1':
        raise AssertionError('ordinary source must enable the adopted exact continuation memo')
    explicit=['-DF_MARKET_ANALYTIC=1','-DF_EXACT_CONTINUATION_MEMO=1']
    started=time.monotonic()
    with tempfile.TemporaryDirectory(prefix='recursive-exact-') as name:
        build=Path(name)
        source=(frozen/'physics.cpp').read_text()
        begin=source.index('inline double demand(');end=source.index('constexpr int PMETRICS=',begin)
        (build/'baseline_market.inc').write_text('namespace frozen_market {\n'+source[begin:end]+'}\n')
        (build/'candidate_source.inc').write_text('#include '+json.dumps(str(candidate),ensure_ascii=False)+'\n')
        harness=build/'regression'
        run([args.compiler,*flags,*explicit,'-DF_MARKET_INSTRUMENT=1','-I',str(build),'-I',str(header.parent),str(HERE/'regression.cpp'),'-o',str(harness)])
        market=json.loads(run([str(harness),str(args.market_fixtures)]))
        oldlib=build/'baseline.so';newlib=build/'enabled.so'
        run([args.compiler,*flags,'-shared','-fPIC',str(frozen/'physics.cpp'),'-o',str(oldlib)])
        run([args.compiler,*flags,*explicit,'-shared','-fPIC','-I',str(header.parent),str(candidate),'-o',str(newlib)])
        old_handle,old_fn=load_valuation(oldlib);new_handle,new_fn=load_valuation(newlib)
        valuation=valuation_checks(old_fn,new_fn,json.loads(physical.read_text()))
    after={'candidate':sha(candidate),'header':sha(header),'physical_reference':sha(physical)}
    if before!=after:raise AssertionError('source or physical reference changed during checks')
    if test_sources!={'harness':sha(HERE/'regression.cpp'),'runner':sha(__file__)}:
        raise AssertionError('regression source changed during checks')
    report=dict(schema='recursive-f-portable-exact-regression/1',status='passed',
        source_sha256=before,baseline_revision=REVISION,baseline_sha256=PINNED,
        compiler=run([args.compiler,'--version']).splitlines()[0],compiler_flags=flags,
        source_market_default=int(default),source_continuation_memo_default=int(memo_default),enabled_compile_flags=explicit,
        harness_sha256=test_sources['harness'],runner_sha256=test_sources['runner'],
        market=market,valuation=valuation,elapsed_seconds=time.monotonic()-started,
        scope='physical C++ regression only; no scientific trajectories, F1 convergence claims, or gate migration')
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print(json.dumps(report,indent=2,allow_nan=False))

if __name__=='__main__':main()
