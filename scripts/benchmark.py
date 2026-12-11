#!/usr/bin/env python3
"""Matched-input regression benchmarks, independent of the long search."""
import argparse, importlib, json, sys, hashlib
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--version",required=True,choices=["v5","v6","v7"])
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--paths",type=int,default=128)
    p.add_argument("--years",type=int,default=60)
    p.add_argument("--seed",type=int,default=20261211)
    a=p.parse_args()
    version=ROOT/"versions"/a.version
    sys.path.insert(0,str(version)); rows=[]
    for policy,low,high,credit in [("distributed",0,0,False),("central",2,2,False),("hybrid",1,2,False),("hybrid_credit",1,2,True)]:
        if a.version=="v5":
            m=importlib.import_module("optimize")
            pol=m.fixed(low,high,.12 if credit else 0.)
            r=m.simulate(pol,pol,"baseline",a.paths,a.seed,a.years)
            rows.append(dict(family="synthetic-v5",scenario=policy,n=2,countries=["A","B"],
                 growth=[r["gdp"][0]/200,r["gdp"][1]/100],spending=r["technical"],execution=r["will"],details=r))
        else:
            m=importlib.import_module("country_model" if a.version=="v6" else "economy")
            pol=m.fixed(low,high,1. if credit else 0.)
            for n in (2,3):
                r=m.sim([pol]*n,dict(domestic_price=False),a.paths,a.seed,a.years)
                rows.append(dict(family="country-nominal",scenario=policy,n=n,countries=r["countries"],
                    growth=r["growth"],spending=r["strategic_spending"],execution=r["budget_execution"],details=r))
    if a.version=="v7":
        for n in (2,3):
            for quorum in (.51,.67,1.):
                r=m.sim([m.fixed(1,2,1.)]*n,dict(domestic_price=False,
                    politics=dict(initial=(5,3,2),horizon=6,influence=1.,quorum=quorum)),
                    a.paths,a.seed,a.years)
                rows.append(dict(family="country-politics",scenario=f"quorum-{quorum}",n=n,countries=r["countries"],
                    growth=r["growth"],spending=r["strategic_spending"],execution=r["budget_execution"],details=r))
    h=hashlib.sha256()
    for f in sorted(version.glob("*.py")):
        h.update(f.name.encode());h.update(f.read_bytes())
    for r in rows:
        assert all(np.isfinite(r["growth"])) and min(r["growth"])>0
        assert all(0<=x<=1+1e-10 for x in r["execution"])
        assert r["details"]["min_consumption_share"]>0
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps(dict(version=a.version,source_sha256=h.hexdigest(),numpy=np.__version__,
        paths=a.paths,years=a.years,seed=a.seed,rows=rows),indent=2,allow_nan=False))
    print(f"{a.version}: {len(rows)} benchmark scenarios")
if __name__=="__main__":main()
