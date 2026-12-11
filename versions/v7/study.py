#!/usr/bin/env python3
"""Reproducible outer rule sweep. Each vote is solved by finite-horizon
backward induction; macro outcomes are estimated on common random paths.
Rule comparisons hold preferences and initial control fixed.
"""
import argparse,itertools,json,os,subprocess,time
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import economy as e

def task(job):
    n,settings,paths,seed,years,ppp=job
    r=e.sim([e.fixed(1,2,1.)]*n,dict(politics=settings,domestic_price=ppp),paths,seed,years)
    return dict(n=n,politics=settings,ppp=ppp,paths=paths,seed=seed,years=years,result=r)

def main():
    a=argparse.ArgumentParser()
    a.add_argument("--out",required=True,type=Path)
    a.add_argument("--paths",type=int,default=1024)
    a.add_argument("--years",type=int,default=60)
    a.add_argument("--workers",type=int,default=4)
    a.add_argument("--minutes",type=float,default=120)
    a.add_argument("--quick",action="store_true")
    args=a.parse_args();out=args.out;out.mkdir(parents=True,exist_ok=False)
    seed=20261211
    root=Path(__file__).resolve().parents[2]
    commit=subprocess.check_output(["git","-C",str(root),"rev-parse","HEAD"],text=True).strip()
    if args.quick:
        environments=list(itertools.product([.25,4.],[1.,2.],[3],[(5,3,2)]))
        rules=list(itertools.product([.51,.67],[0.,.25]))
    else:
        environments=list(itertools.product([.25,1.,4.],[0.,1.,2.],[1,6,12],[(4,3,3),(6,2,2)]))
        rules=list(itertools.product([.51,.67,1.],[0.,.25,.5]))
    jobs=[]
    # Nominal costs first. PPP is a separate sensitivity, not the baseline.
    for n in (2,3):
        for influence,bias,horizon,initial in environments:
            for quorum,authority in rules:
                settings=dict(initial=initial,horizon=horizon,influence=influence,
                    quorum=quorum,authority=authority,recipient_bias=bias)
                jobs.append((n,settings,args.paths,seed,args.years,False))
    for n in (2,3):
        for initial in [(4,3,3),(6,2,2)]:
            for quorum,authority in rules:
                settings=dict(initial=initial,horizon=6,influence=1.,quorum=quorum,
                    authority=authority,recipient_bias=1.)
                jobs.append((n,settings,args.paths,seed,args.years,True))
    e.atomic(out/"manifest.json",dict(version="v7",commit=commit,total=len(jobs),
        paths=args.paths,years=args.years,seed=seed,base=e.BASE,
        environments=environments,rules=rules,
        note="Hypothetical institutional preferences; nominal GDP baseline. Rule sweep is not a global equilibrium."))
    start=time.monotonic();done=[]
    with ProcessPoolExecutor(max_workers=args.workers) as pool, (out/"progress.jsonl").open("a") as f:
        # Batches prevent unbounded queued work at the time limit.
        for begin in range(0,len(jobs),max(1,args.workers*4)):
            if time.monotonic()-start>=60*args.minutes:break
            batch=list(pool.map(task,jobs[begin:begin+args.workers*4],chunksize=1))
            for r in batch:f.write(json.dumps(r,allow_nan=False)+"\n")
            f.flush();os.fsync(f.fileno());done.extend(batch)
            e.atomic(out/"checkpoint.json",dict(done=len(done),total=len(jobs),elapsed=time.monotonic()-start))
            print(json.dumps(dict(done=len(done),total=len(jobs))),flush=True)
        # Compare different rules only in the same preference environment.
        groups={}
        for r in done:
            s=r["politics"];key=(r["n"],r["ppp"],s["influence"],s["recipient_bias"],s["horizon"],tuple(s["initial"]))
            groups.setdefault(key,[]).append(r)
        # Sampled best by discounted mean log output and mean consumption.
        # Validate distinct selected rules on a separate random seed.
        selected=[]
        for key,rs in groups.items():
            if len(rs)!=len(rules):continue
            for objective in ("own","consumption"):
                r=max(rs,key=lambda q:sum(q["result"][objective])/q["n"])
                s=r["politics"]
                selected.append((r["n"],s,max(args.paths,2048),seed+811,args.years,r["ppp"]))
        selected=list({json.dumps(x,sort_keys=True):x for x in selected}.values())
        # Keep validation bounded by the same runtime budget.
        validation=[]
        for begin in range(0,len(selected),args.workers*2):
            if time.monotonic()-start>=60*args.minutes:break
            validation.extend(pool.map(task,selected[begin:begin+args.workers*2],chunksize=1))
            e.atomic(out/"validation.json",validation)
    e.atomic(out/"completed.json",dict(done=len(done),total=len(jobs),validation=len(validation),
        all_finished=len(done)==len(jobs),elapsed=time.monotonic()-start))
if __name__=="__main__":main()
