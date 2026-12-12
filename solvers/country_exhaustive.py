#!/usr/bin/env python3
"""Full unilateral-response scans for frozen v6/v7 economics.
Two-player relative objective: LP + full Double Oracle.
General-sum or three players: search pure profiles, verify every unilateral
deviation; if cycling, report a coarse-correlated bound, never label it Nash.
All guarantees refer to the declared grid and one finite random sample.
"""
from __future__ import annotations
import argparse, itertools, json, hashlib, math, os, time, subprocess
from pathlib import Path
import numpy as np
from scipy.optimize import linprog
from .fast_country import CountryEvaluator,ROOT
from .exhaustive import solve_matrix,atomic_json,exclusive_run
EPS=1e-4; SIMPLE=1e-3
def constitutions(initial=(5,3,2),horizon=6,influence=1.,bias=1.):
    return [dict(initial=tuple(initial),horizon=horizon,influence=influence,recipient_bias=bias,quorum=q,authority=a)
            for q,a in itertools.product((.51,.67,1.),(0.,.25,.5))]
def space(e):
    """Deduplicate exact effective request tables, and inactive mode choices.
    Keep constitution labels distinct; do not prune any behavior by simulation."""
    groups={}
    raw=0
    for p in itertools.product(*e.ref.GRID):
        rates=(float(np.clip(p[4],0,2)),float(np.clip(p[4]+p[5],0,2)))
        foreign=float(p[6]) if any(rates) else 0.
        for g in range(len(e.games)) if e.games else (-1,):
            raw+=1
            modes=(0,0,0,0) if g>=0 else tuple(p[:4])
            signature=(g,modes,rates,foreign)
            row=tuple(modes)+tuple(p[4:])+(g,)
            score=(p[5]!=0,p[6]!=0,p[4],p[5],p[6],row)
            if signature not in groups:groups[signature]=[row,0,score]
            groups[signature][1]+=1
            if score<groups[signature][2]:groups[signature][0]=row;groups[signature][2]=score
    rows=[];counts=[];complexity=[]
    for key,(row,count,_) in sorted(groups.items()):
        g,modes,rates,foreign=key
        near=rates[0]!=rates[1]
        if g<0:
            t=np.array(modes).reshape(2,2)
            near=near or bool(np.any(t[0]!=t[1]))
            factors=int(near)+int(np.any(t[:,0]!=t[:,1]))
            modes_count=len(set(modes))
        else:
            t=e.games[g].policy
            # Actual dependence of the frozen political table on rotation,
            # climate, control state, prior mode, project, plus credit near.
            factors=int(near)+sum(bool(np.any(np.diff(t,axis=k))) for k in range(t.ndim))
            modes_count=len(np.unique(t))
        channels=0 if not any(rates) else 1 if foreign in (0.,1.) else 2
        rows.append(row);counts.append(count);complexity.append((factors,modes_count,len(set(rates)),channels))
    a=np.asarray(rows,dtype=float);m=np.asarray(counts,dtype=np.int64);c=np.asarray(complexity,dtype=int)
    assert m.sum()==raw
    return a,m,c,raw
class Oracle:
    def __init__(self,e,policies,complexity,multiplicity,out,chunk=256):
        self.e=e;self.p=policies;self.c=complexity;self.mult=multiplicity
        self.n=e.n;self.N=len(policies);self.out=out;self.chunk=chunk;self.cache={}
        self.evaluations=0;self.scans=0;self.start=time.monotonic();self.raw=int(multiplicity.sum())
        self.out.mkdir(parents=True,exist_ok=True)
    def note(self,**row):
        data=dict(elapsed_seconds=time.monotonic()-self.start,kernel_pairs=self.evaluations,scans=self.scans,**row)
        atomic_json(self.out/"progress.json",data)
        with (self.out/"progress.jsonl").open("a") as f:f.write(json.dumps(data,allow_nan=False)+"\n")
        print(json.dumps(data,allow_nan=False),flush=True)
    def values(self,profiles,objective):
        arr=np.asarray(profiles,dtype=np.int64).reshape(-1,self.n)
        keys=[tuple(map(int,p)) for p in arr]
        missing=list(dict.fromkeys(k for k in keys if k not in self.cache))
        for i in range(0,len(missing),self.chunk):
            batch=missing[i:i+self.chunk]
            r=self.e.outcomes(self.p[np.asarray(batch)])
            for k,v in zip(batch,r):self.cache[k]=v[:,0:2].copy()
            self.evaluations+=len(batch)
        x=np.asarray([self.cache[k] for k in keys])
        if objective=="growth":return x[:,:,0]
        if objective=="consumption":return x[:,:,1]
        u=x[:,:,0];return u-(u.sum(axis=1,keepdims=True)-u)/(self.n-1)
    def scan(self,profile,player,objective,label):
        """Exhaustively enumerate all unilateral choices for a fixed profile."""
        profile=tuple(profile);v=np.empty(self.N)
        started=time.monotonic()
        for lo in range(0,self.N,self.chunk):
            hi=min(self.N,lo+self.chunk)
            a=np.broadcast_to(profile,(hi-lo,self.n)).copy()
            a[:,player]=np.arange(lo,hi)
            v[lo:hi]=self.values(a,objective)[:,player]
            self.note(phase="response",label=label,player=player,country=self.e.ref.COUNTRIES[player],
                done=hi,total=self.N,raw_covered=int(self.mult[:hi].sum()),raw_total=self.raw,
                policies_per_second=hi/max(time.monotonic()-started,1e-9))
        self.scans+=1
        stem=f"scan-{self.scans:04d}"
        np.save(self.out/(stem+".npy"),v,allow_pickle=False)
        atomic_json(self.out/(stem+".json"),dict(profile=profile,player=player,objective=objective,label=label,
            completed=self.N,raw_covered=self.raw,sha256=hashlib.sha256((self.out/(stem+".npy")).read_bytes()).hexdigest()))
        return v
    def describe(self,index):
        p=self.p[index]
        obj=dict(index=int(index),policy=p.tolist(),complexity=self.c[index].tolist(),
            request_per_fund=[float(p[4]),float(min(2,p[4]+p[5]))],foreign_share=float(p[6]))
        if int(p[7])>=0:obj["constitution"]=self.e.settings[int(p[7])]
        else:obj["mode_names"]=[self.e.ref.NAMES[int(x)] for x in p[:4]]
        return obj
    def simplest(self,scores,tolerance=SIMPLE):
        best=float(scores.max());inds=np.flatnonzero(scores>=best-tolerance-1e-14)
        i=min(inds.tolist(),key=lambda i:(*map(int,self.c[i]),-float(scores[i]),i))
        return int(i)
    def verify(self,profile,objective,label):
        values=self.values([profile],objective)[0]
        scores=[self.scan(profile,j,objective,label) for j in range(self.n)]
        regrets=[max(0.,float(v.max()-values[j])) for j,v in enumerate(scores)]
        simple=[self.simplest(v) for v in scores]
        result=dict(profile=list(map(int,profile)),policies=[self.describe(i) for i in profile],
            value=values.tolist(),regrets=regrets,max_regret=max(regrets),sum_regret=sum(regrets),
            simple_indices=simple,best_indices=[int(v.argmax()) for v in scores],
            complete_scans=True,epsilon=EPS,scope="All unilateral deviations on fixed finite sample")
        self.note(phase="verified",label=label,profile=result["profile"],regrets=regrets)
        return result,scores
    def baseline(self):
        target=(1.,2.,1.,2.,1.,0.,0.,-1.)
        if self.e.games:target=(0.,0.,0.,0.,1.,0.,0.,1.)
        return int(np.argmin(np.sum((self.p-np.array(target))**2,axis=1)))
    def seeds(self):
        ids=[self.baseline()]
        for i,p in enumerate(self.p):
            if self.e.games:
                if p[4]==1 and p[5]==0 and p[6]==0:ids.append(i)
            elif p[0]==p[2] and p[1]==p[3] and p[4] in (0,1) and p[5]==0 and p[6]==0:
                ids.append(i)
        return list(dict.fromkeys(ids))
def solve_zero_sum(o,rounds):
    A=o.seeds();B=A.copy();history=[]
    for k in range(rounds):
        mat=o.values(list(itertools.product(A,B)),"relative")[:,0].reshape(len(A),len(B))
        lp=solve_matrix(mat)
        ia=[i for i,w in zip(A,lp["x"]) if w>0];x=np.array([w for w in lp["x"] if w>0]);x/=x.sum()
        ib=[i for i,w in zip(B,lp["y"]) if w>0];y=np.array([w for w in lp["y"] if w>0]);y/=y.sum()
        va=sum(w*o.scan((ia[0],j),0,"relative",f"round-{k+1}-A") for j,w in zip(ib,y))
        # Player B maximizes its own relative value = -A in the two-player case.
        vb=sum(w*o.scan((i,ib[0]),1,"relative",f"round-{k+1}-B") for i,w in zip(ia,x))
        lo=-float(vb.max());hi=float(va.max());gap=max(0.,hi-lo)
        if lo>hi+1e-8:raise ArithmeticError("crossing global bounds")
        r=dict(round=k+1,lower=lo,upper=hi,gap=gap,
            mix_A=[dict(weight=float(w),**o.describe(i)) for i,w in zip(ia,x)],
            mix_B=[dict(weight=float(w),**o.describe(i)) for i,w in zip(ib,y)],
            best=[int(va.argmax()),int(vb.argmax())],complete_scans=True)
        history.append(r);atomic_json(o.out/"bounds.json",history)
        o.note(phase="global_bounds",round=k+1,lower=lo,upper=hi,gap=gap)
        if gap<=EPS:
            simple=[o.simplest(va),o.simplest(vb)]
            verification,_=o.verify(simple,"relative","simplest-pure")
            # See proof for v5. Inclusion of all epsilon-secure pure rules
            # and final joint exploitability establish minimal complexity.
            proof=bool(SIMPLE>=gap+EPS+1e-10 and verification["sum_regret"]<=EPS-1e-10)
            return dict(status="certified_finite_sample",history=history,global_gap=gap,
                 simple=verification,simplest_epsilon_secure_pure_pair=proof,
                 scope="Two-player zero-sum relative objective; finite class and sample",
                 evaluation_profile=simple if verification["sum_regret"]<=EPS else None,
                 mixture=[ia,x.tolist(),ib,y.tolist()])
        before=len(A)+len(B)
        if r["best"][0] not in A:A.append(r["best"][0])
        if r["best"][1] not in B:B.append(r["best"][1])
        if len(A)+len(B)==before:break
    return dict(status="not_certified",history=history,global_gap=history[-1]["gap"],evaluation_profile=None)
def solve_general(o,objective,rounds):
    """Pure best-response search with full verification. If it cycles, solve
    a restricted joint-distribution LP using all stored unilateral deviations."""
    profile=tuple([o.baseline()]*o.n);visited=[];deviations=[];results=[]
    for k in range(rounds):
        if profile in visited:break
        r,scores=o.verify(profile,objective,f"pure-round-{k+1}")
        visited.append(profile);results.append(r)
        deviations.append(np.concatenate([v-r["value"][j] for j,v in enumerate(scores)]))
        atomic_json(o.out/"pure_history.json",results)
        if r["max_regret"]<=EPS:
            simple,_=o.verify(r["simple_indices"],objective,"simplest-pure")
            accepted=simple["max_regret"]<=EPS
            return dict(status="pure_nash_certified_finite_sample",equilibrium=r,simple=simple,
                simplest_global_proven=False,
                evaluation_profile=simple["profile"] if accepted else r["profile"],
                scope="All unilateral deviations for found pure profile; not a uniqueness/global simplicity proof")
        choices=[]
        for j in np.argsort(-np.array(r["regrets"])):
            if r["regrets"][j]<=EPS:continue
            pp=list(profile);pp[j]=r["best_indices"][j];pp=tuple(pp)
            if pp not in visited:choices.append(pp)
        if not choices:break
        profile=choices[0]
    # Coarse correlated, not Nash. All unconditional deviations are rows;
    # all visited profiles are columns. No truncation of deviation class.
    M=np.stack(deviations,axis=1);k=M.shape[1]
    lp=linprog(np.r_[np.zeros(k),1.],A_ub=np.c_[M,-np.ones(len(M))],b_ub=np.zeros(len(M)),
               A_eq=np.array([np.r_[np.ones(k),0.]]),b_eq=[1.],
               bounds=[(0,None)]*(k+1),method="highs")
    if not lp.success:raise RuntimeError(lp.message)
    w=np.maximum(lp.x[:k],0);w/=w.sum()
    gap=max(0.,float((M@w).max()))
    return dict(status="coarse_correlated_certified" if gap<=EPS else "not_certified",
        coarse_correlated_gap=gap,mixture=[dict(profile=list(p),weight=float(v)) for p,v in zip(visited,w) if v>0],
        scope="Unconditional deviations against joint distribution, NOT Nash",
        evaluation_profile=None,history=results)
def run_case(out,version,n,objective,paths,seed,years,workers,env,rounds,validation_paths,
             settings=None,nominal=True):
    out.mkdir(parents=True,exist_ok=False)
    e=CountryEvaluator(version,n,env,paths,seed,years,workers,politics=settings,nominal=nominal)
    p,m,c,raw=space(e);np.savez(out/"policy_space.npz",policies=p,multiplicity=m,complexity=c)
    hashes={str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in [
        ROOT/"versions/v6/country_model.py",ROOT/"versions/v7/economy.py",ROOT/"versions/v7/politics.py",
        Path(__file__),Path(__file__).with_name("fast_country.py"),Path(__file__).with_name("country_kernel.cpp")]}
    manifest=dict(version=version,countries=list(e.ref.COUNTRIES[:n]),objective=objective,paths=paths,
        seed=seed,years=years,workers=e.actual_workers,environment=env,nominal=nominal,config=e.config,
        politics=settings,raw_policies_per_player=raw,canonical_policies_per_player=len(p),
        source_sha256=hashes,epsilon=EPS,simplicity_tolerance=SIMPLE,
        complexity=["observed_factors","distinct_modes","credit_request_levels","funding_channels"],
        scope="Finite grid and sample; constitutional choice per country extends v7 shared constitution setting")
    atomic_json(out/"manifest.json",manifest)
    o=Oracle(e,p,c,m,out)
    result=solve_zero_sum(o,rounds) if n==2 and objective=="relative" else solve_general(o,objective,rounds)
    result.update(kernel_pairs=o.evaluations,complete_scans=o.scans,elapsed_seconds=time.monotonic()-o.start,
        version=version,countries=manifest["countries"],objective=objective,canonical_policies_per_player=len(p),
        raw_policies_per_player=raw,paths=paths,seed=seed,years=years)
    idx=result.get("evaluation_profile")
    if idx is not None:
        result["selected_policies"]=[o.describe(i) for i in idx]
        result["training"]=e.report(p[idx])
        fresh=CountryEvaluator(version,n,env,validation_paths,seed+991237,years,workers,politics=settings,nominal=nominal)
        result["independent_validation"]=dict(paths=validation_paths,seed=seed+991237,
           report=fresh.report(p[idx]),scope="Selected profile payoff only; not a population-wide deviation bound")
    atomic_json(out/"result.json",result)
    o.note(phase="completed",status=result["status"])
    return result
def main():
    a=argparse.ArgumentParser()
    a.add_argument("--out",type=Path,required=True)
    a.add_argument("--paths",type=int,default=1024)
    a.add_argument("--validation-paths",type=int,default=4096)
    a.add_argument("--years",type=int,default=60)
    a.add_argument("--workers",type=int,default=8)
    a.add_argument("--seed",type=int,default=20261211)
    a.add_argument("--rounds",type=int,default=12)
    a.add_argument("--version",choices=["v6","v7","both"],default="both")
    a.add_argument("--countries",choices=["2","3","both"],default="both")
    a.add_argument("--objective",choices=["growth","relative","consumption","both"],default="both")
    a.add_argument("--environment",default="base")
    a.add_argument("--ppp",action="store_true")
    a.add_argument("--v7-fixed",action="store_true",help="Only one shared constitution, not nine selectable constitutions")
    args=a.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    versions=["v6","v7"] if args.version=="both" else [args.version]
    ns=[2,3] if args.countries=="both" else [int(args.countries)]
    objectives=["relative","growth"] if args.objective=="both" else [args.objective]
    # Finish the smaller v7 cases first, then the larger v6 grid.
    cases=list(itertools.product(versions[::-1],ns,objectives))
    manifest=dict(cases=cases,paths=args.paths,years=args.years,seed=args.seed,
        commit=subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip(),
        nominal=not args.ppp,environment=args.environment)
    atomic_json(args.out/"manifest.json",manifest)
    done=[]
    for v,n,o in cases:
        settings=(constitutions()[1:2] if args.v7_fixed else constitutions()) if v=="v7" else None
        name=f"{v}-{n}-{o}"
        atomic_json(args.out/"progress.json",dict(completed=len(done),total=len(cases),active=name))
        result=run_case(args.out/name,v,n,o,args.paths,args.seed,args.years,args.workers,
           args.environment,args.rounds,args.validation_paths,settings,not args.ppp)
        done.append(result);atomic_json(args.out/"summary.json",done)
    atomic_json(args.out/"progress.json",dict(completed=len(done),total=len(cases),status="finished"))
if __name__=="__main__":main()
