#!/usr/bin/env python3
"""Matched-input timing: old report vs compiled economy, no compilation time."""
import argparse,json,random,time,sys,statistics
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from solvers.fast_country import CountryEvaluator
from solvers.country_exhaustive import constitutions
def main():
 p=argparse.ArgumentParser();p.add_argument("--out",type=Path,required=True)
 p.add_argument("--workers",type=int,default=8);p.add_argument("--pairs",type=int,default=12)
 p.add_argument("--paths",type=int,default=256);a=p.parse_args()
 rng=random.Random(44);rows=[]
 for version in ("v6","v7"):
  for n in (2,3):
   settings=constitutions()[1:2] if version=="v7" else None
   e=CountryEvaluator(version,n,paths=a.paths,years=60,workers=1,politics=settings)
   pol=[[tuple(rng.choice(g) for g in e.ref.GRID) for j in range(n)] for i in range(a.pairs)]
   cfg=dict(e.config)
   if settings:cfg["politics"]=settings[0]
   e.outcomes(pol[:1]);start=time.perf_counter()
   ref=np.array([e.ref.sim(p,cfg,a.paths,e.seed,e.years)["own"] for p in pol]);old=time.perf_counter()-start
   timings=[]
   for w in (1,a.workers):
    e.workers=w;times=[]
    for i in range(3):
     start=time.perf_counter();got=e.payoffs(pol,"growth");times.append(time.perf_counter()-start)
    np.testing.assert_allclose(got,ref,rtol=2e-9,atol=2e-9)
    t=statistics.median(times);timings.append(dict(workers=w,seconds=t,pairs_per_second=a.pairs/t,speedup=old/t))
   r=dict(version=version,countries=n,paths=a.paths,years=60,profiles=a.pairs,reference_seconds=old,compiled=timings,max_error=float(abs(got-ref).max()))
   rows.append(r);print(json.dumps(r),flush=True)
 a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(rows,indent=2)+"\n")
if __name__=="__main__":main()
