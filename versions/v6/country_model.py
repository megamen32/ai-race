#!/usr/bin/env python3
"""Country-scaled extension of v5. All numerical institutional parameters are
hypotheses shared by countries, not ratings. Money: billion constant 2025 USD.
Chip stock: million H100 equivalents (scenario estimated active stock).
Research: million equivalent accelerator-years. Electricity demand: TWh/year.
No prediction of actual GDP or government behavior."""
import argparse,csv,hashlib,itertools,json,math,os,random,time
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
import numpy as np
ROOT=Path(__file__).resolve().parent
COUNTRIES=("USA","CHN","RUS")
GDP=np.array([30769.700,19498.03939,2561.31017])
PPP=np.array([30769.700,41259.82353,7235.55038])
POWER=np.array([4536.,10573.,1176.])
# US/CN: cumulative arrivals estimates, not installed inventory. Russia: expert
# estimate of installed stock, with different coverage. Do NOT equate them.
ARRIVALS=np.array([19.4,2.78,np.nan])
BASE=dict(p=(.90,.55),common=0.,uplift=.20,consent_cap=.99,comp=.12,
    over=(.005,.025,.22),switch=.04,center_accept=(.94,.90),
    center_execute=(.92,.89),other_execute=.94,persistence=.85,inertia=0.,
    fund=.02,ordinary=.20,rd=.04,re=.07,amort=.12,discount=.97,
    active_fraction=.5,russia_stock=.010,energy_share=.025,energy_intensity=8.76,
    chip_floor=25.,energy_cost=5.,research_cost=10.,research_fraction=.25,
    supply0=6.,supply_growth=.06,access=(1.,1.,.02),external_access=(1.,1.,.25),
    jumps=(.25,.50,1.),research_scale=30.,capital_ratio=5.,domestic_price=True,
    base_growth=.01,grid_growth=.02)
ENV={
    "base":{},
    "cheap_comp":{"comp":.06},
    "costly_comp":{"comp":.24},
    "weak_comp":{"uplift":.10,"consent_cap":.95},
    "switch_10":{"switch":.10},
    "switch_20":{"switch":.20},
    "correlated":{"common":.5},
    "weak_center":{"center_accept":(.75,.60)},
    "sticky_center":{"inertia":.40},
    "no_jumps":{"jumps":(0.,0.,0.)},
    "expensive_credit":{"rd":.12,"re":.18},
    "small_fund":{"fund":.005},
    "big_fund":{"fund":.05},
    "russia_low":{"russia_stock":.0015,"access":(1.,1.,.002)},
    "russia_high":{"russia_stock":.015,"access":(1.,1.,.1)},
    "equal_access":{"access":(1.,1.,1.),"external_access":(1.,1.,1.)},
    "low_active":{"active_fraction":.25},
    "high_active":{"active_fraction":.8},
    "tight_power":{"energy_share":.01},
    "loose_power":{"energy_share":.06},
    "nominal_costs":{"domestic_price":False},
    "cheap_chip":{"chip_floor":10.},
    "expensive_chip":{"chip_floor":50.},
    "low_supply":{"supply0":3.},
    "high_supply":{"supply0":12.},
}
NAMES=("distributed","compensated","central")
def cfg(env):return {**BASE,**(ENV[env] if isinstance(env,str) else env)}
def consent(p,rho):
    # With probability rho a common Bernoulli event drives all six votes.
    # Otherwise three distinct holders and three permitters vote independently.
    p=np.asarray(p); return rho*p+(1-rho)*p**3*(3*p*p*(1-p)+p**3)
def rates(c):
    p=np.asarray(c["p"]); insured=np.maximum(p,np.minimum(c["consent_cap"],p+c["uplift"]))
    a=np.stack((consent(p,c["common"]),consent(insured,c["common"]),np.asarray(c["center_accept"])),axis=1)
    e=np.broadcast_to(np.array([c["other_execute"],c["other_execute"],0.]),(2,3)).copy()
    e[:,2]=c["center_execute"]
    return a,e
def exact_institution(c):
    # Fixed-fund, exogenous-state Bellman subproblem; no debt or inertia.
    a,e=rates(c); cost=np.array([0,c["comp"],0])+np.array(c["over"])
    z=np.arange(3)
    reward=a[:,None,:]*e[:,None,:]*(1-cost-c["switch"]*(z[:,None]!=z[None,:]))
    V=np.zeros((2,3));d=c["discount"];r=c["persistence"]
    for _ in range(2500):
        Q=reward+d*(r*V+(1-r)*V[::-1])[:,None,:]
        W=Q.max(axis=-1)
        if abs(W-V).max()<1e-10: return Q.argmax(axis=-1), (1-d)*W, a*e*(1-cost)
        V=W
    raise AssertionError("Bellman")
def atomic(p,x):
    tmp=p.with_suffix(p.suffix+".tmp");tmp.write_text(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False));os.replace(tmp,p)
def log(x):print(json.dumps(x,ensure_ascii=False,allow_nan=False),flush=True)
def market(W,H,E,Ecap,ec,access,supply,floor):
    """Supply clearing for any number of countries. Nonincreasing demands:
    choose chip/energy split to maximize min(post-purchase H,E).
    Country cap constrains access, never supplies chips out of thin air."""
    numerator=np.maximum(W+ec*(E-H),0.)
    maxq=np.minimum(access*supply,np.maximum(Ecap-H,0.))
    def q(p):
        p=p[:,None]
        return np.minimum(maxq,np.minimum(W/p,numerator/(p+ec)))
    lo=np.full(W.shape[0],floor)
    hi=np.maximum(lo,W.sum(axis=1)/supply)
    for _ in range(36):
        mid=(lo+hi)/2
        ex=q(mid).sum(axis=1)>supply
        lo=np.where(ex,mid,lo);hi=np.where(ex,hi,mid)
    return hi,q(hi)
# Policy: calm/far, resistance/far, calm/near, resistance/near,
# credit/fund, extra credit near a threshold, foreign credit fraction.
def fixed(a,b,credit=0.,extra=0.,foreign=0.):
    return (a,b,a,b,credit,extra,foreign)
GRID=[tuple(range(3))]*4+[(0.,.25,.5,1.),(0.,.25,.5,1.),(0.,.5,1.)]
def candidates():
    p=[fixed(a,b) for a,b in itertools.product(range(3),repeat=2)]
    p += [fixed(a,b,l,0.,f) for a,b in [(0,0),(1,1),(2,2),(1,2)]
          for l in [.5,1.] for f in [0.,.5,1.]]
    return list(dict.fromkeys(p))
def sim(policies,env="base",paths=128,seed=7,years=60,trace=False):
    c=cfg(env);n=len(policies);assert n in (2,3)
    rng=np.random.default_rng(seed)
    y0=GDP[:n];ppp=PPP[:n]/y0 if c["domestic_price"] else np.ones(n)
    K0=c["capital_ratio"]*y0*ppp
    K=np.broadcast_to(K0,(paths,n)).copy()
    Hstart=np.r_[ARRIVALS[:2]*c["active_fraction"],c["russia_stock"]][:n]
    H=np.broadcast_to(Hstart,(paths,n)).copy()
    power=POWER[:n]
    E=np.minimum(H*1.10,c["energy_share"]*power/c["energy_intensity"])
    D=np.zeros_like(H);F=np.ones_like(H)
    ld=np.zeros_like(H);le=np.zeros_like(H)
    z=(rng.random((paths,n))>=.5).astype(int);prev=np.full_like(z,-1)
    streak=np.zeros_like(H);alpha,impl=rates(c)
    targets=c["research_scale"]*np.expm1([1.,2.,3.])
    weights=c["discount"]**np.arange(years);weights/=weights.sum()
    U=np.zeros_like(H);Csum=np.zeros_like(H);Isum=np.zeros_like(H);Bsum=np.zeros_like(H);Jsum=np.zeros_like(H)
    Asum=np.zeros_like(H);Rsum=np.zeros_like(H);totalY=np.zeros_like(H);totalplan=np.zeros_like(H)
    shares=np.zeros((n,3));hit=np.full((paths,n,3),-1)
    maxerr=0.;maxex=0.;mind=1.;history=[]
    def output(t):return y0*(K/K0)**.65*F*np.exp(c["base_growth"]*t)
    for t in range(years):
        Y=output(t);I=np.log1p(D/c["research_scale"])
        for j in range(3):hit[:,:,j]=np.where((hit[:,:,j]<0)&(I>=j+1),t,hit[:,:,j])
        Fstar=1+.1*I+sum(g*(I>=j+1) for j,g in enumerate(c["jumps"]))
        remaining=np.full_like(D,np.inf)
        for th in targets:remaining=np.where((D<th)&np.isinf(remaining),th-D,remaining)
        near=remaining<=4*np.minimum(H,E)*c["research_fraction"]
        m=np.empty_like(z);request=np.zeros_like(Y);foreign=np.zeros_like(Y)
        B0=c["fund"]*Y;ordinary=c["ordinary"]*Y
        for j,pol in enumerate(policies):
            m[:,j]=np.asarray(pol[:4],dtype=int)[z[:,j]+2*near[:,j]]
            request[:,j]=np.clip(pol[4]+pol[5]*near[:,j],0,2)*B0[:,j]
            foreign[:,j]=pol[6]
        change=(prev>=0)&(m!=prev)
        a=alpha[z,m]*np.where(m==2,1-c["inertia"]*(-np.expm1(-streak/8)),1.)
        accepted=rng.random((paths,n))<a
        executed=accepted&(rng.random((paths,n))<impl[z,m])
        pd=c["amort"]*ld;pe=c["amort"]*le
        sd=pd+c["rd"]*ld;se=pe+c["re"]*le
        debt_cap=min(.10,.8*c["fund"]/(c["amort"]+max(c["rd"],c["re"])))
        room=np.maximum(debt_cap*Y-(ld-pd+le-pe),0.)
        new=np.minimum(request,room)*executed
        nd=np.minimum(new*(1-foreign),B0)
        ne=np.minimum(new*foreign,B0*np.asarray(c["external_access"][:n]))
        # Pooled external project credit, not a measure of current sovereign debt.
        pool=.5*B0.sum(axis=1)
        ratio=np.minimum(1,np.divide(pool,ne.sum(axis=1),out=np.ones(paths),where=ne.sum(axis=1)>0))
        ne*=ratio[:,None]
        B=B0+nd+ne-sd-se
        if B.min()<-1e-9:raise AssertionError("negative fund")
        O=np.minimum(B,(np.asarray(c["over"])[m]+c["switch"]*change)*B0)
        transfer=accepted*(m==1)*np.minimum(c["comp"]*B,np.maximum(B-O,0))
        J=executed*np.maximum(B-O-transfer,0)
        refund=B-O-transfer-J
        C=Y-ordinary-B0-nd+sd+transfer+refund
        ld+=nd-pd;le+=ne-pe
        maxerr=max(maxerr,float(abs(Y+ne-se-C-ordinary-O-J).max()))
        mind=min(mind,float((C/Y).min()))
        # Capital/energy purchases are local; internationally traded chips are
        # paid in USD, NOT PPP dollars. National electricity demand is a scale
        # proxy; usable share and its growth are hypotheses, not spare power.
        H0=.88*H;E0=.95*E;W=.40*J
        Ecap=np.maximum(E0,c["energy_share"]*power*np.exp(c["grid_growth"]*t)/c["energy_intensity"])
        ec=c["energy_cost"]/ppp
        supply=c["supply0"]*np.exp(c["supply_growth"]*t)
        price,Q=market(W,H0,E0,Ecap,ec,np.asarray(c["access"][:n]),supply,c["chip_floor"])
        chip=Q*price[:,None]
        energy=np.minimum(np.maximum(W-chip,0),np.maximum(Ecap-E0,0)*ec)
        maxex=max(maxex,float((Q.sum(axis=1)-supply).max()))
        # Research consumes currently working capacity, not future purchases.
        work=np.minimum(.15*J*ppp/c["research_cost"],np.minimum(H,E)*c["research_fraction"])
        research=work*c["research_cost"]/ppp
        adopt=np.where(Fstar>F+1e-12,.15*J,0.)
        extra=J-chip-energy-research-adopt
        if extra.min()<-1e-7:raise AssertionError("negative extra")
        maxerr=max(maxerr,float(abs(J-(extra+chip+energy+research+adopt)).max()))
        K=.96*K+(ordinary+extra)*ppp
        H=H0+Q;E=E0+energy/ec;D+=work
        F+=(Fstar-F)*(-np.expm1(-20*adopt/Y))
        Ynext=output(t+1)
        U+=weights[t]*np.log(Ynext/y0);Csum+=weights[t]*C/y0
        totalY+=Y;totalplan+=B0;Bsum+=B;Jsum+=J;Asum+=accepted;Rsum+=executed;Isum+=nd+ne
        for k in range(3):shares[:,k]+=(m==k).sum(axis=0)
        if trace:history.append(dict(year=t+1,gdp=Ynext.mean(axis=0).tolist(),
            active_compute=np.minimum(H,E).mean(axis=0).tolist(),intelligence=np.log1p(D/c["research_scale"]).mean(axis=0).tolist(),
            debt=((ld+le)/Ynext).mean(axis=0).tolist(),will=(J/np.maximum(B,1e-9)).mean(axis=0).tolist()))
        streak=np.where(m==2,streak+1,np.maximum(0,streak-1));prev=m
        z=np.where(rng.random((paths,n))<c["persistence"],z,1-z)
        if ((ld+le)/Y).max()>debt_cap+1e-8 or C.min()<0 or maxex>1e-7:
            raise AssertionError("constraints")
    Y=output(years);I=np.log1p(D/c["research_scale"])
    for j in range(3):hit[:,:,j]=np.where((hit[:,:,j]<0)&(I>=j+1),years,hit[:,:,j])
    assert maxerr<1e-7*max(1.,float(Y.max()))
    own=U.mean(axis=0)
    rel=own-(own.sum()-own)/(n-1)
    r=dict(countries=list(COUNTRIES[:n]),own=own.tolist(),relative=rel.tolist(),gdp=Y.mean(axis=0).tolist(),
           gdp_median=np.median(Y,axis=0).tolist(),growth=(Y/y0).mean(axis=0).tolist(),consumption=Csum.mean(axis=0).tolist(),
           acceptance=(Asum.mean(axis=0)/years).tolist(),execution_probability=(Rsum.mean(axis=0)/years).tolist(),
           financial_mobilization=(Bsum.sum(axis=0)/totalY.sum(axis=0)).tolist(),
           budget_execution=(Jsum.sum(axis=0)/Bsum.sum(axis=0)).tolist(),
           strategic_spending=(Jsum.sum(axis=0)/totalY.sum(axis=0)).tolist(),
           new_credit=(Isum.sum(axis=0)/totalY.sum(axis=0)).tolist(),incremental_debt=((ld+le)/Y).mean(axis=0).tolist(),
           intelligence=I.mean(axis=0).tolist(),active_compute=np.minimum(H,E).mean(axis=0).tolist(),
           mode_share=(shares/(paths*years)).tolist(),milestone_probability=(hit>=0).mean(axis=0).tolist(),
           accounting_error=maxerr,chip_excess=maxex,min_consumption_share=mind)
    if trace:r["history"]=history
    return r
def task(a):return sim(*a)
def check():
    rng=np.random.default_rng(42)
    for n in (2,3,7):
        W=rng.lognormal(3,2,(1000,n));H=rng.lognormal(0,2,(1000,n));E=rng.lognormal(0,2,(1000,n));cap=E+30
        cost=np.linspace(1.,6.,n);access=np.ones(n);access[-1]=.1
        p,q=market(W,H,E,cap,cost,access,6.,25.)
        assert np.all(q.sum(axis=1)<=6+1e-8)
        assert np.all(q*p[:,None]<=W+1e-8)
        a=np.maximum(W+cost*(E-H),0)
        def demand(price):return np.minimum(np.minimum(access*6,np.maximum(cap-H,0)),np.minimum(W/price,a/(price+cost)))
        assert np.all(demand(50.)<=demand(25.)+1e-12)
    cases={}
    for n in (2,3):
        for env in ENV:
            r=sim([fixed(1,2,1.,.5,.5)]*n,env,32,7,60)
            cases[f"{n}-{env}"]=r["accounting_error"]
    assert sim([fixed(1,2)]*3,"base",16,1,20)==sim([fixed(1,2)]*3,"base",16,1,20)
    log(dict(smoke="passed",market_cases=3000,economic_cases=len(cases),max_accounting_error=max(cases.values())))
def sensitivity(out):
    rows=[]
    for p,comp,up,cap,switch,pc,rho in itertools.product([(.99,.97),(.90,.55),(.60,.35)],
            [.06,.12,.24],[.1,.2,.3],[.95,.99],[.04,.10,.20,.30],
            [(.94,.90),(.75,.60)],[0.,.5]):
        c=cfg(dict(p=p,comp=comp,uplift=up,consent_cap=cap,switch=switch,center_accept=pc,common=rho))
        pol,V,reward=exact_institution(c)
        rows.append(dict(p_low=p[0],p_high=p[1],comp=comp,uplift=up,cap=cap,switch=switch,
            center_accept_low=pc[0],center_accept_high=pc[1],correlation=rho,
            policy=json.dumps(pol.tolist()),value=float(V.mean()),reward=json.dumps(reward.tolist()),
            adaptive=int(len(set(pol.ravel()))>1)))
    with (out/"institution_sensitivity.csv").open("w") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    log(dict(analytic_sensitivity_cases=len(rows),adaptive_cases=sum(r["adaptive"] for r in rows)))
def search(n,env,objective,seconds,pool,out,seed):
    root=out/f"{n}-{env}-{objective}";root.mkdir(exist_ok=True)
    rng=random.Random(seed);init=fixed(1,2);profile=[init]*n;allbase=candidates()
    H=60;P=128;start=time.monotonic();deadline=start+seconds
    rounds=0;evals=0;visited=set();best=None;stable=0
    key="own" if objective=="growth" else "relative"
    def evaluate(profs,paths=P,s=seed):
        nonlocal evals
        args=[(p,env,paths,s,H,False) for p in profs]
        rr=list(pool.map(task,args,chunksize=1));evals+=len(rr);return rr
    # Matched scenarios without optimization: useful controls.
    base_profiles=[[fixed(a,b)]*n for a,b in itertools.product(range(3),repeat=2)]
    base_profiles += [[fixed(1,2,l,0,f)]*n for l in [.5,1.] for f in [0.,.5,1.]]
    vals=evaluate(base_profiles,512,seed+125)
    atomic(root/"controls.json",[dict(profile=p,result=r) for p,r in zip(base_profiles,vals)])
    log(dict(phase="controls",n=n,env=env,objective=objective,evaluations=evals))
    while time.monotonic()<deadline and (rounds<3 or stable<4):
        rounds+=1;changed=False
        for j in range(n):
            # Candidate pool includes all ordinary two-state rules, credit
            # variants and mutations of the current rule. Not exhaustive.
            cand=list(allbase)+[profile[j]]
            for _ in range(20):
                v=list(profile[j] if rng.random()<.6 else rng.choice(allbase))
                for k in rng.sample(range(7),rng.randint(1,4)):v[k]=rng.choice(GRID[k])
                cand.append(tuple(v))
            cand=list(dict.fromkeys(cand))
            profs=[profile[:j]+[v]+profile[j+1:] for v in cand]
            rr=evaluate(profs)
            current=cand.index(profile[j]);scores=[r[key][j] for r in rr]
            b=int(np.argmax(scores))
            if scores[b]>scores[current]+.0001:profile=profs[b];changed=True
        final=sim(profile,env,P,seed,H);evals+=1
        stable=0 if changed else stable+1
        sig=tuple(profile);cycle=sig in visited and changed;visited.add(sig)
        obj=dict(phase="search",n=n,env=env,objective=objective,round=rounds,evaluations=evals,
                 elapsed=round(time.monotonic()-start,1),profile=profile,result=final,cycle=cycle,
                 note="Finite candidate best-response search, not global Nash proof")
        atomic(root/"checkpoint.json",obj)
        with (root/"progress.jsonl").open("a") as f:f.write(json.dumps(obj)+"\n")
        log({k:obj[k] for k in ("phase","n","env","objective","round","evaluations","elapsed","profile","cycle")})
        if cycle:break
    # Check all baseline policies and 32 novel unilateral deviations on
    # independent random histories; report sampled regret, not a global bound.
    profs=[profile]
    ranges=[]
    for j in range(n):
        cand=list(allbase)+[profile[j]]
        for _ in range(32):
            cand.append(tuple(rng.choice(g) for g in GRID))
        cand=list(dict.fromkeys(cand))
        begin=len(profs);profs += [profile[:j]+[v]+profile[j+1:] for v in cand]
        ranges.append((begin,len(profs)))
    rr=evaluate(profs,1024,seed+991)
    regret=[max(r[key][j] for r in rr[a:b])-rr[0][key][j] for j,(a,b) in enumerate(ranges)]
    final=dict(n=n,environment=env,objective=objective,paths=1024,years=H,profile=profile,
            evaluations=evals,rounds=rounds,sampled_regret=regret,result=rr[0],
            note="No claim of equilibrium outside tested deviations.")
    atomic(root/"validation.json",final);log({k:final[k] for k in ("n","environment","objective","evaluations","rounds","sampled_regret")})
    return final
def main():
    a=argparse.ArgumentParser();a.add_argument("--smoke",action="store_true");a.add_argument("--minutes",type=float,default=120);a.add_argument("--workers",type=int,default=4);args=a.parse_args()
    check()
    if args.smoke:return
    out=ROOT/"results";out.mkdir(exist_ok=True)
    atomic(out/"manifest.json",dict(countries=COUNTRIES,gdp_billion_usd=GDP.tolist(),ppp_billion_intl=PPP.tolist(),
        electricity_demand_twh=POWER.tolist(),arrivals_million_h100e_US_CN=ARRIVALS[:2].tolist(),
        dates="GDP, PPP, electricity demand 2025; accelerator data 2026; mixed dates, not a measured installed inventory",
        sources=["https://data.worldbank.org/indicator/NY.GDP.MKTP.CD","https://data.worldbank.org/indicator/NY.GDP.MKTP.PP.CD",
        "https://ember-energy.org/latest-insights/global-electricity-review-2026/major-countries-and-regions/",
        "https://epoch.ai/data/ai-chip-imports","https://www.comnews.ru/content/245257/2026-05-14/2026-w20/1008/vychislitelnyy-tupik-pochemu-rossiyskiy-ii-ostaetsya-bez-moschnostey"],
        base=BASE,environments=ENV,sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()))
    sensitivity(out)
    # First 2/3-country baseline controls; then identical rules and parameter
    # changes across all countries. Include own growth and relative objectives.
    tasks=[(2,"base","growth"),(3,"base","growth"),(2,"base","relative"),(3,"base","relative")]
    tasks += [(3,e,"growth") for e in ENV if e!="base"]
    deadline=time.monotonic()+args.minutes*60
    done=[]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for i,(n,e,o) in enumerate(tasks):
            if time.monotonic()>=deadline:break
            seconds=max(1.,(deadline-time.monotonic())/(len(tasks)-i))
            f=search(n,e,o,seconds,pool,out,20261211+i*10000);done.append(f)
            atomic(out/"summary.json",done)
    atomic(out/"completed.json",dict(finished=len(done),total=len(tasks),all_finished=len(done)==len(tasks)))
if __name__=="__main__":main()
