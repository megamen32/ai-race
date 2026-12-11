#!/usr/bin/env python3
"""AI race v5: exact chip clearing + state-dependent institutional/credit policy search.
Synthetic model, not a country forecast. No external dependencies except numpy.
Domestic borrowing redirects current domestic consumption; foreign debt imports
general output from an external sector. Both debts amortize; interest and
principal enter the cash ledger, only foreign flows change net real resources.
"""
import argparse, csv, hashlib, itertools, json, math, os, random, time
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import numpy as np

ROOT = Path(__file__).resolve().parent
NAMES = ("distributed", "insured", "central")
ENV = {
    "baseline": {},
    "easy_agreement": {"p": (.99,.97)},
    "hard_agreement": {"p": (.60,.35)},
    "expensive_switch": {"switch": .30},
    "expensive_credit": {"rd": .12, "re": .18},
    "no_threshold_jumps": {"gains": (0.,0.,0.)},
}
BASE = dict(p=(.90,.55), central=(.86,.80), overhead=(.005,.025,.22),
            compensation=(0.,.12,0.), switch=.04, persistence=.85,
            rd=.04,re=.07, amort=.12, debt_cap=.60, annual_cap=.12,
            domestic_cap=.10, external_cap=.06, world_external_cap=.04,
            gains=(.25,.50,1.), discount=.97, scale=(2.,1.))
TH = np.array([1.,2.,3.])
TARGET = 30*np.expm1(TH)
# Policy: calm/far, hard/far, calm/near, hard/near, lookahead years,
# switching margin, ordinary borrowing/GDP, threshold increment,
# borrowing increment when behind, fraction requested from external lenders.
GRID = [range(3)]*4 + [[0,2,4,8,16], [0,.015,.04,.08,.15],
                      [0,.03,.06,.09,.12], [-.06,-.03,0,.03,.06,.12],
                      [-.06,-.03,0,.03,.06,.12], [0,.25,.5,.75,1.]]
def config(env):
    return {**BASE, **ENV[env]}
def fixed(a,b,credit=0.,foreign=0.):
    return (a,b,a,b,0,0.,credit,0.,0.,foreign)
def etas(c):
    p=np.asarray(c["p"])
    pi=np.maximum(p,np.minimum(.99,p+.20))
    f=lambda v: v**3*(3*v*v*(1-v)+v**3)
    return np.stack((f(p),f(pi),np.asarray(c["central"])),axis=1)
def institution_dp(c):
    eta=etas(c); h=np.array(c["overhead"]); q=np.array(c["compensation"])
    modes=np.arange(3)
    reward=eta[:,None,:]*(1-h-q-c["switch"]*(modes[:,None]!=modes[None,:]))
    V=np.zeros((2,3)); beta=c["discount"]; rho=c["persistence"]
    for _ in range(3000):
        Q=reward+beta*(rho*V+(1-rho)*V[::-1])[:,None,:]
        W=Q.max(axis=-1)
        if abs(W-V).max()<1e-12:
            return dict(policy=Q.argmax(axis=-1).tolist(), value=((1-beta)*W).tolist(),
                        no_switch_reward=(eta*(1-h-q)).tolist(),
                        residual=float(abs(W-V).max()))
        V=W
    raise AssertionError("institution DP failed to converge")
def chip_market(W,H,E,S):
    # q_i(P)=min(A_i*2/(2+P), W_i/P), A_i=max(E_i+W_i/2-H_i,0).
    # Caps appear at P=W/(E-H) and remain binding as P rises.
    A=np.maximum(E+W/2-H,0.)
    d=E-H
    br=np.divide(W,d,out=np.full_like(W,np.inf),where=d>0)
    idx=(br[:,0]>br[:,1]).astype(int)
    i=np.arange(len(W))
    b0=br[i,idx]; b1=br[i,1-idx]
    p0=2*(A.sum(axis=1)/S-1)
    w0=W[i,idx]; a1=A[i,1-idx]
    b=2*S-w0-2*a1
    p1=(-b+np.sqrt(b*b+8*S*w0))/(2*S)
    p2=W.sum(axis=1)/S
    price=np.maximum(1.,np.where(p0<=b0,p0,np.where(p1<=b1,p1,p2)))
    qty=np.minimum(A*2/(2+price[:,None]),W/price[:,None])
    return price,qty
def reference_market(W,H,E,S):
    A=np.maximum(E+W/2-H,0.)
    lo=np.ones(len(W)); hi=np.maximum(lo,W.sum(axis=1)/S)
    for _ in range(65):
        p=(lo+hi)/2
        q=np.minimum(A*2/(2+p[:,None]),W/p[:,None])
        excess=q.sum(axis=1)>S
        lo=np.where(excess,p,lo); hi=np.where(excess,hi,p)
    p=hi
    return p,np.minimum(A*2/(2+p[:,None]),W/p[:,None])
def policy_action(pol,Y,H,E,D,debt,z,prev,eta,c):
    a=np.asarray(pol,dtype=float)
    remaining=np.full(len(Y),np.inf)
    for target in TARGET:
        remaining=np.where((D<target)&np.isinf(remaining),target-D,remaining)
    annual=np.minimum(np.minimum(H,E),.20*Y)
    near=(remaining<=a[4]*np.maximum(annual,1e-12))
    m=a[(z+2*near).astype(int)].astype(int)
    if a[5]>0:
        pr=np.maximum(prev,0)
        h=np.array(c["overhead"]); q=np.array(c["compensation"])
        advantage=eta[z,m]*(1-h[m]-q[m]-c["switch"])-eta[z,pr]*(1-h[pr]-q[pr])
        m=np.where((prev>=0)&(m!=prev)&(advantage<a[5]),prev,m)
    return m,near
def simulate(pa,pb,env,paths,seed,horizon,trace=False):
    c=config(env); rng=np.random.default_rng(seed)
    N=np.array(c["scale"])
    K=np.broadcast_to(500*N,(paths,2)).copy()
    H=np.broadcast_to(4*N,(paths,2)).copy(); E=np.broadcast_to(5*N,(paths,2)).copy()
    D=np.zeros((paths,2)); F=np.ones((paths,2))
    domestic=np.zeros_like(D); external=np.zeros_like(D)
    z=(rng.random((paths,2))>=.5).astype(int)
    climate=rng.random((horizon,paths,2)); draw=rng.random((horizon,paths,2))
    prev=np.full((paths,2),-1,dtype=int); eta=etas(c)
    h=np.array(c["overhead"]); comp=np.array(c["compensation"])
    weights=c["discount"]**np.arange(horizon); weights/=weights.sum()
    U=np.zeros_like(D); welfare=np.zeros_like(D); cashsum=np.zeros_like(D)
    technical=np.zeros_like(D); mobilized=np.zeros_like(D); credit=np.zeros_like(D)
    modes=np.zeros((2,3)); switch_count=np.zeros(2); minC=1.
    hit=np.full((paths,2,3),-1,dtype=int)
    maxerr=0.; maxdebt=0.; maxchip=0.
    init=100*N
    def output(t): return 100*N**.35*(K/500)**.65*F*np.exp(.01*t)
    history=[]
    for t in range(horizon):
        Y=output(t)
        level=np.log1p(D/30)
        for k,th in enumerate(TH):
            hit[:,:,k]=np.where((hit[:,:,k]<0)&(level>=th),t,hit[:,:,k])
        frontier=1+.1*level+sum(g*(level>=th) for th,g in zip(TH,c["gains"]))
        mode=np.empty_like(z); near=np.zeros_like(z,dtype=bool); request=np.zeros_like(Y)
        external_fraction=np.empty_like(Y)
        for j,pol in enumerate((pa,pb)):
            mode[:,j],near[:,j]=policy_action(pol,Y[:,j],H[:,j],E[:,j],D[:,j],
                domestic[:,j]+external[:,j],z[:,j],prev[:,j],eta,c)
            request[:,j]=np.clip(pol[6]+pol[7]*near[:,j]+pol[8]*(Y[:,j]<Y[:,1-j]),0,c["annual_cap"])*Y[:,j]
            external_fraction[:,j]=pol[9]
        switched=(prev>=0)&(mode!=prev)
        ok=draw[t]<eta[z,mode]
        I0=.20*Y; B0=.20*Y
        # Service of existing debt (payments to domestic households or abroad).
        pd=c["amort"]*domestic; pe=c["amort"]*external
        sd=pd+c["rd"]*domestic; se=pe+c["re"]*external
        room=np.maximum(c["debt_cap"]*Y-(domestic-pd+external-pe),0.)
        # Expensive-credit case still needs enough for contractual service.
        # Debt cap and monotonic GDP imply service <= .18Y at these rates.
        # Reserve administration from B0 and limit borrowing to accepted plans.
        # If net B0 is small, administration may be reduced to available funds.
        netbase=np.maximum(B0-sd-se,0.)
        O=np.minimum((h[mode]+c["switch"]*switched)*B0,netbase)
        request=np.minimum(request,room)*ok
        Ld=np.minimum(request*(1-external_fraction),c["domestic_cap"]*Y)
        Le=np.minimum(request*external_fraction,c["external_cap"]*Y)
        pool=c["world_external_cap"]*Y.sum(axis=1)
        ratio=np.minimum(1.,np.divide(pool,Le.sum(axis=1),out=np.ones(paths),where=Le.sum(axis=1)>0))
        Le*=ratio[:,None]
        # No unused loan is drawn after failure. Proceeds are real claims.
        B=B0+Ld+Le-sd-se
        T=ok*comp[mode]*B
        J=ok*np.maximum(B-O-T,0.)
        refund=B-O-T-J
        C=Y-I0-B0-Ld+sd+T+refund
        domestic+=Ld-pd; external+=Le-pe
        maxerr=max(maxerr,float(np.max(abs((Y+Le-se)-(C+I0+O+J)))),
                   float(np.max(abs(B-(O+T+J+refund)))))
        maxdebt=max(maxdebt,float(((domestic+external)/Y).max()))
        minC=min(minC,float((C/Y).min()))
        if minC<.499999999 or maxdebt>c["debt_cap"]+1e-9 or np.min(B)<-1e-8 or np.min(refund)<-1e-8:
            raise AssertionError(("finance",env,t,minC,maxdebt,float(np.min(B)),float(np.min(refund))))
        W=.40*J; H0=.88*H; E0=.95*E; S=6*np.exp(.035*t)
        price,Q=chip_market(W,H0,E0,S)
        chip=Q*price[:,None]; energy=W-chip
        R=np.minimum(.10*J,.10*np.minimum(H,E))
        X=np.where(frontier>F+1e-14,.10*J,0.)
        extra=.40*J+(.10*J-R)+(.10*J-X)
        maxchip=max(maxchip,float((Q.sum(axis=1)-S).max()))
        maxerr=max(maxerr,float(np.max(abs(J-extra-chip-energy-R-X))))
        K=.96*K+I0+extra; H=H0+Q; E=E0+energy/2
        D+=R/.10
        F+=(frontier-F)*(-np.expm1(-20*X/Y))
        Ynext=output(t+1)
        U+=weights[t]*np.log(Ynext/init)
        welfare+=weights[t]*C/N
        cashsum+=Y; technical+=J; mobilized+=B; credit+=Ld+Le
        for k in range(3): modes[:,k]+=(mode==k).sum(axis=0)
        switch_count+=switched.sum(axis=0)
        if trace: history.append(dict(year=t+1,gdp=Ynext.mean(axis=0).tolist(),
            debt=((domestic+external)/Ynext).mean(axis=0).tolist(),
            intel=np.log1p(D/30).mean(axis=0).tolist(),
            executed=(J/Y).mean(axis=0).tolist(),consumption=(C/N).mean(axis=0).tolist(),
            modes=[[(mode[:,i]==k).mean() for k in range(3)] for i in range(2)]))
        prev=mode; z=np.where(climate[t]<c["persistence"],z,1-z)
    final=output(horizon)
    for k,th in enumerate(TH):
        hit[:,:,k]=np.where((hit[:,:,k]<0)&(np.log1p(D/30)>=th),horizon,hit[:,:,k])
    if maxerr>1e-7*max(1.,float(final.max())) or maxchip>1e-8:
        raise AssertionError(("accounting",maxerr,maxchip))
    delta=U[:,0]-U[:,1]
    result=dict(value=float(delta.mean()),se=float(delta.std(ddof=1)/np.sqrt(paths)) if paths>1 else 0.,
        own=U.mean(axis=0).tolist(),gdp=final.mean(axis=0).tolist(),
        gdp_median=np.median(final,axis=0).tolist(),
        welfare=welfare.mean(axis=0).tolist(),
        technical=(technical.sum(axis=0)/cashsum.sum(axis=0)).tolist(),
        will=(technical.sum(axis=0)/mobilized.sum(axis=0)).tolist(),
        mobilization=(mobilized.sum(axis=0)/cashsum.sum(axis=0)).tolist(),
        credit=(credit.sum(axis=0)/cashsum.sum(axis=0)).tolist(),
        terminal_debt=((domestic+external)/final).mean(axis=0).tolist(),
        terminal_external_debt=(external/final).mean(axis=0).tolist(),
        catch=float((final[:,1]>=final[:,0]).mean()),
        mode_share=(modes/(horizon*paths)).tolist(),
        switches=(switch_count/paths).tolist(),intelligence=np.log1p(D/30).mean(axis=0).tolist(),
        milestone_probability=(hit>=0).mean(axis=0).tolist(),
        milestone_year=[[float(hit[:,j,k][hit[:,j,k]>=0].mean()) if (hit[:,j,k]>=0).any() else None
                         for k in range(3)] for j in range(2)],
        min_consumption_share=minC,max_debt_ratio=maxdebt,max_accounting_error=maxerr,
        max_chip_excess=maxchip)
    if trace: result["history"]=history
    return result
def eval_task(args):
    a,b,env,n,seed,H=args
    return simulate(a,b,env,n,seed,H)
def minimax(M,steps=12000):
    # Fictitious play. Report actual primal-dual gap; not an exact LP certificate.
    na,nb=M.shape; ra=np.ones(na); cb=np.ones(nb)
    row=M@cb; col=ra@M
    for _ in range(steps):
        i=int(row.argmax()); j=int(col.argmin())
        ra[i]+=1; cb[j]+=1
        row+=M[:,j]; col+=M[i,:]
    x=ra/ra.sum(); y=cb/cb.sum()
    lower=float((x@M).min()); upper=float((M@y).max())
    return x,y,lower,upper
def atomic(path,obj):
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False))
    os.replace(tmp,path)
def log(obj):
    print(json.dumps(obj,ensure_ascii=False,allow_nan=False),flush=True)
def candidate(rng,pool,seen):
    for _ in range(200):
        if rng.random()<.30:
            p=[rng.choice(g) for g in GRID]
        else:
            p=list(rng.choice(pool))
            for k in rng.sample(range(len(GRID)),rng.randint(1,4)):
                p[k]=rng.choice(GRID[k])
        p=tuple(p)
        if p not in seen:
            seen.add(p); return p
    return None
def sample_support(weights,rng,k=3):
    inds=list(range(len(weights)))
    chosen=set(sorted(inds,key=lambda i:weights[i],reverse=True)[:min(2,len(inds))])
    chosen.update(rng.choices(inds,weights=weights,k=k-1))
    chosen=sorted(chosen,key=lambda i:weights[i],reverse=True)[:k]
    total=sum(weights[i] for i in chosen)
    return [(i,float(weights[i]/total)) for i in chosen]
def seed_pool():
    p=[fixed(a,b) for a,b in itertools.product(range(3),repeat=2)]
    p += [fixed(1,2,.06,0),fixed(1,2,.06,1),fixed(1,2,.12,.5)]
    return p
def run_env(env,seconds,workers,seed,root,round_limit=None):
    rng=random.Random(seed); root.mkdir(parents=True,exist_ok=True)
    start=time.monotonic(); deadline=start+seconds
    A=seed_pool(); B=seed_pool(); cache={}; epoch=0; tried=0
    H=100; n=256; train_seed=seed+111
    journal=root/"progress.jsonl"
    def note(record):
        record={"environment":env,"elapsed_seconds":round(time.monotonic()-start,1),**record}
        with journal.open("a") as f: f.write(json.dumps(record,allow_nan=False)+"\n")
        log(record)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        def evaluate(pairs,npaths=n,sseed=train_seed,years=H,usecache=True):
            nonlocal tried
            unique=list(dict.fromkeys(pairs))
            missing=[p for p in unique if not usecache or (p,npaths,sseed,years) not in cache]
            jobs=[(a,b,env,npaths,sseed,years) for a,b in missing]
            results=list(pool.map(eval_task,jobs,chunksize=1))
            tried+=len(jobs)
            found=dict(zip(missing,results))
            if usecache:
                for p,r in found.items(): cache[(p,npaths,sseed,years)]=r
                return [cache[(p,npaths,sseed,years)] for p in pairs]
            return [found[p] for p in pairs]
        def matrix():
            rr=evaluate(list(itertools.product(A,B)),n,train_seed,H)
            M=np.array([r["value"] for r in rr]).reshape(len(A),len(B))
            own=np.array([r["own"] for r in rr]).reshape(len(A),len(B),2)
            return M,own
        def snapshot(M,own,x,y,lo,hi):
            bestA=int(x.argmax()); bestB=int(y.argmax())
            a=A[bestA]; b=B[bestB]
            top=cache[((a,b),n,train_seed,H)]
            pure=[]
            for i,j in itertools.product(range(len(A)),range(len(B))):
                if own[i,j,0]>=own[:,j,0].max()-1e-10 and own[i,j,1]>=own[i,:,1].max()-1e-10:
                    pure.append([i,j])
            obj=dict(environment=env,epoch=epoch,elapsed_seconds=round(time.monotonic()-start,1),
                paths=n,horizon=H,evaluations=tried,policy_A=A,policy_B=B,
                mix_A=x.tolist(),mix_B=y.tolist(),lower=lo,upper=hi,gap=hi-lo,
                matrix=M.tolist(),own=own.tolist(),own_growth_pure_nash=pure,
                top_policy_A=a,top_policy_B=b,top_pair=top,institution_dp=institution_dp(config(env)))
            atomic(root/"checkpoint.json",obj)
            note(dict(phase="search",epoch=epoch,evaluations=tried,pool=[len(A),len(B)],gap=hi-lo,
                      value=(lo+hi)/2,top_A=a,top_B=b,gdp=top["gdp"],
                      terminal_debt=top["terminal_debt"],will=top["will"]))
            return obj
        M,own=matrix(); x,y,lo,hi=minimax(M)
        snap=snapshot(M,own,x,y,lo,hi)
        def validation(snap,final=False):
            # Independent random paths; never used to generate or select search candidates.
            a=tuple(snap["top_policy_A"]); b=tuple(snap["top_policy_B"])
            basic=fixed(1,2); central=fixed(2,2)
            pairs=[(a,b),(basic,basic),(central,central),(a,basic),(basic,b),
                   (a,central),(central,b),(fixed(a[0],a[1]),b),(a,fixed(b[0],b[1]))]
            # Test all searched unilateral deviations against modal policies.
            pairs+=list((v,b) for v in A)+list((a,v) for v in B)
            vn=4096 if final else 1024
            vs=seed+(991237 if final else 88017)
            vals=evaluate(pairs,vn,vs,H,usecache=False)
            result=dict(environment=env,epoch=epoch,paths=vn,seed=vs,horizon=H,
                modal_pair=vals[0],baseline_pairs=[dict(a=p[0],b=p[1],result=r) for p,r in zip(pairs[:9],vals[:9])],
                max_A_deviation=max(r["value"] for r in vals[9:9+len(A)])-vals[0]["value"],
                max_B_deviation=vals[0]["value"]-min(r["value"] for r in vals[9+len(A):]),
                note="Modal-pair deviations, not full mixed-policy exploitability.")
            atomic(root/("validation_final.json" if final else "validation.json"),result)
            note(dict(phase="validation_final" if final else "validation",epoch=epoch,
                      paths=vn,gdp=result["modal_pair"]["gdp"],value=result["modal_pair"]["value"],
                      deviations=[result["max_A_deviation"],result["max_B_deviation"]]))
        validation(snap)
        seenA=set(A); seenB=set(B)
        while time.monotonic()<deadline and (round_limit is None or epoch<round_limit):
            epoch+=1
            if epoch in (8,20):
                n*=2
                cache.clear()
                M,own=matrix(); x,y,lo,hi=minimax(M)
            # Explore a broad policy class, then verify promising responses against
            # the full restricted opponent population before admitting them.
            count=40
            candA=[candidate(rng,A,seenA) for _ in range(count)]
            candB=[candidate(rng,B,seenB) for _ in range(count)]
            candA=[p for p in candA if p is not None]; candB=[p for p in candB if p is not None]
            sa=sample_support(x,rng); sb=sample_support(y,rng)
            qa=[(a,B[j]) for a in candA for j,_ in sb]
            qb=[(A[i],b) for b in candB for i,_ in sa]
            va=evaluate(qa+qb,n,train_seed,H)
            ma=np.array([r["value"] for r in va[:len(qa)]]).reshape(len(candA),len(sb))
            mb=np.array([r["value"] for r in va[len(qa):]]).reshape(len(candB),len(sa))
            ta=np.argsort(-(ma@np.array([w for _,w in sb])))[:3]
            tb=np.argsort(mb@np.array([w for _,w in sa]))[:3]
            finalistsA=[candA[i] for i in ta]; finalistsB=[candB[i] for i in tb]
            aa=evaluate([(a,b) for a in finalistsA for b in B],n,train_seed,H)
            bb=evaluate([(a,b) for b in finalistsB for a in A],n,train_seed,H)
            ar=np.array([r["value"] for r in aa]).reshape(len(finalistsA),len(B))@y
            br=np.array([r["value"] for r in bb]).reshape(len(finalistsB),len(A))@x
            ai=int(ar.argmax()); bi=int(br.argmin())
            newA=finalistsA[ai]; newB=finalistsB[bi]
            impA=float(ar[ai]-(M@y).max()); impB=float((x@M).min()-br[bi])
            # Admit novel strong responses; retain at least one exploration
            # every fourth round to avoid freezing the opponent support.
            if impA>-.002 or epoch%4==0: A.append(newA)
            if impB>-.002 or epoch%4==0: B.append(newB)
            # Bound memory and matrix dimensions; remove tiny-mass policies
            # only after recomputing the expanded game, not before.
            M,own=matrix(); x,y,lo,hi=minimax(M)
            if len(A)>32 or len(B)>32:
                ia=sorted(np.argsort(-x)[:32]); ib=sorted(np.argsort(-y)[:32])
                A=[A[i] for i in ia]; B=[B[j] for j in ib]
                M=M[np.ix_(ia,ib)]; own=own[np.ix_(ia,ib)]
                x,y,lo,hi=minimax(M)
            if len(cache)>6000:
                live=set(itertools.product(A,B))
                cache={k:v for k,v in cache.items() if k[0] in live}
            snap=snapshot(M,own,x,y,lo,hi)
            note(dict(phase="response_search",epoch=epoch,candidates=len(candA)+len(candB),
                      improvement_A=impA,improvement_B=impB))
            if epoch%6==0 and time.monotonic()<deadline: validation(snap)
        validation(snap,final=True)
        return snap
def smoke():
    rng=np.random.default_rng(42)
    W=rng.lognormal(1,3,(10000,2)); H=rng.lognormal(1,2,(10000,2)); E=rng.lognormal(1,2,(10000,2))
    W[:200,0]=0; W[200:400,1]=0
    err=0.
    for S in (.01,1.,6.,20.,1000.):
        p,q=chip_market(W,H,E,S); pr,qr=reference_market(W,H,E,S)
        err=max(err,float((abs(q-qr)/(1+abs(qr))).max()),float((abs(p-pr)/(1+pr)).max()))
        assert np.all(q.sum(axis=1)<=S+1e-7)
    assert err<1e-8,err
    a=fixed(1,2); b=fixed(2,2,.12,.5)
    results={}
    for env in ENV:
        r=simulate(a,b,env,128,123,60)
        results[env]={"gdp":r["gdp"],"debt":r["terminal_debt"],"accounting_error":r["max_accounting_error"]}
    # Exact same seed/policies should give exact reproducibility.
    assert simulate(a,b,"baseline",64,123,40)==simulate(a,b,"baseline",64,123,40)
    log({"smoke":"passed","market_random_cases":50000,"market_relative_error":err,
         "institution_dp":institution_dp(config("baseline")),"scenarios":results})
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--smoke",action="store_true")
    parser.add_argument("--minutes",type=float,default=180)
    parser.add_argument("--workers",type=int,default=4)
    parser.add_argument("--round-limit",type=int)
    args=parser.parse_args()
    smoke()
    if args.smoke:return
    root=ROOT/"results"; root.mkdir(exist_ok=True)
    atomic(root/"manifest.json",{"config":BASE,"environments":ENV,"grid":[list(g) for g in GRID],
        "minutes":args.minutes,"workers":args.workers,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "objective":"discounted relative log GDP, synthetic model; report absolute growth and welfare",
        "scope":"parameterized state-dependent modes and domestic/external credit; no reserve/equity"})
    portions=[.34,.12,.14,.12,.16,.12]
    deadline=time.monotonic()+60*args.minutes
    for i,(env,portion) in enumerate(zip(ENV,portions)):
        if time.monotonic()>=deadline:break
        remaining=sum(portions[i:])
        seconds=max(1.,(deadline-time.monotonic())*portion/remaining)
        snap=run_env(env,seconds,args.workers,20261211+10000*i,root/env,args.round_limit)
        atomic(root/"latest.json",{"last_completed":env,"epoch":snap["epoch"],"evaluations":snap["evaluations"]})
    atomic(root/"completed.json",{"completed":True,"environments_finished":[e for e in ENV if (root/e/"validation_final.json").exists()]})
if __name__=="__main__": main()
