"""Paired fixed-policy fee experiment with a same-state vote diagnostic.

This compares two predeclared fees, not an optimization or a cost-benefit
recommendation. The traced path is selected for mechanism, not effect size.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from solvers.project_country import ProjectCountryEvaluator
from solvers.project_exhaustive import source_hashes
from versions.v9.exact import rates

POL=np.zeros((3,8));POL[:,4]=1.
RULE=[dict(feature='hhi_reduces',off=0,on=3)]


def build(cost,args):
    return ProjectCountryEvaluator(n=3,paths=args.paths,seed=args.seed,years=args.years,workers=args.workers,
        rules=RULE,rule_cost=cost,forecast_horizon=args.forecast_horizon)


def run(e,path=5,replay=None,decision_tape=None):
    g=e.politics;c=e.config;n=e.n
    state=e.economy.initial_state();previous=np.zeros(n,dtype=int)
    z=e.initial[path].copy();control=np.full(n,e.initial_control,dtype=int)
    lastcid=np.full(n,-1,dtype=int);streak=np.zeros(n)
    alpha,execution=rates(c)
    history=[];max_error=0.;cash_error=0.
    for t in range(e.years):
        modes=np.zeros(n,dtype=int);project=np.zeros(n,dtype=int);cid=np.zeros(n,dtype=int)
        fees=np.zeros(n);accepted=np.zeros(n,dtype=bool);executed=np.zeros(n,dtype=bool)
        obs=[]
        for j in range(n):
            s=int(control[j]);r=int(np.sum(e.projects[t,path,j]>g.cdf[s]));project[j]=r
            cid[j]=g.current_constitution(0,int(z[j]),s,r)
            fees[j]=g.fee_fraction(cid[j],lastcid[j])
            vote=e.current_decision(state,t,previous,POL,j,int(z[j]),float(streak[j]),s,r,
                                    previous_constitution=int(lastcid[j]))
            if vote['constitution']!=cid[j] or vote['fee_fraction']!=fees[j]:
                raise ArithmeticError('trace disagrees with the canonical constitution or fee')
            v=vote['valuation']
            args=(0,t%3,int(z[j]),s,int(previous[j]),r)
            cash=np.r_[v['cash'],v['pause_cash']];transfer=np.r_[v['transfer'],0.]
            money=g.current_values(*args,cash,transfer,v['success'],influence=0.)
            power=g.power_outcome_values(*args,v['success'])
            cash_error=max(cash_error,float(np.max(abs(money.sum(axis=1)-cash))))
            optimal=int(vote['mode'])
            modes[j]=optimal if replay is None else replay[t]['modes'][j]
            if decision_tape is not None:
                actual=np.array([optimal,s,r,cid[j]],dtype=np.int32)
                if not np.array_equal(actual,decision_tape[t,j]):
                    raise ArithmeticError(f'trace/kernel decision mismatch at year {t}, country {j}')
            mode=int(previous[j] if modes[j]==3 else modes[j])
            a=alpha[z[j],mode]*(1-c['inertia']*(-math.expm1(-float(streak[j])/8)) if mode==2 else 1.)
            accepted[j]=modes[j]!=3 and e.tape[t,0,path,j]<a
            executed[j]=accepted[j] and e.tape[t,1,path,j]<execution[z[j],mode]
            obs.append(dict(country=e.ref.COUNTRIES[j],control=g.states[s].tolist(),control_index=s,
                project=list(g.projects[r]),project_index=r,climate=int(z[j]),streak=float(streak[j]),
                constitution=int(cid[j]),previous_constitution=int(lastcid[j]),fee_fraction=float(fees[j]),
                mode=int(modes[j]),optimal_mode=int(optimal),cash=cash.tolist(),transfer=transfer.tolist(),
                success=v['success'].tolist(),money=money.tolist(),power=power.tolist(),
                utility=(money+power).tolist(),baseline_pv=v['baseline_pv']))
        step=e.economy.advance(state,t,modes,accepted,executed,fees,POL,previous)
        # Independently reconstruct new borrowing from debt stocks.
        ne=step['state'][:,6]-(1-c['amort'])*state[:,6]
        se=(c['amort']+c['re'])*state[:,6]
        resource=step['Y']+ne-se-step['C']-e.economy.ordinary*step['Y']-step['O']-step['J']
        max_error=max(max_error,float(np.max(abs(resource))))
        history.append(dict(year=t+1,observed_macro_state=state.tolist(),previous_modes=previous.tolist(),
            observed=obs,modes=modes.tolist(),accepted=accepted.tolist(),executed=executed.tolist(),
            productive=step['productive'].tolist(),gdp=e.economy.output(step['state'],t+1).tolist(),
            spending=step['J'].tolist(),consumption=step['C'].tolist(),fees=step['fee'].tolist(),
            overhead=step['O'].tolist(),budget=step['B'].tolist(),transfer=step['transfer'].tolist(),
            resource_identity_error=float(np.max(abs(resource)))))
        for j in range(n):
            if step['productive'][j]:control[j]=g.transitions[control[j],project[j]]
            streak[j]=streak[j]+1 if step['previous'][j]==2 else max(0.,streak[j]-1)
            lastcid[j]=cid[j]
        state=step['state'];previous=step['previous']
        z=np.where(e.tape[t,2,path]<c['persistence'],z,1-z)
    return dict(cost=e.rule_cost,path=path,replayed_modes=replay is not None,
                kernel_decisions_verified=decision_tape is not None,history=history,
                final_gdp=e.economy.output(state,e.years).tolist(),
                max_resource_identity_error=max_error,max_private_cash_additivity_error=cash_error)


def same_state(e,record,country,fee):
    o=record['observed'][country];g=e.politics
    state=np.array(record['observed_macro_state']);prev=np.array(record['previous_modes'])
    t=record['year']-1
    vote=e.current_decision(state,t,prev,POL,country,o['climate'],o['streak'],
                            o['control_index'],o['project_index'],
                            previous_constitution=o['previous_constitution'],fee_override=fee)
    v=vote['valuation']
    args=(0,t%3,o['climate'],o['control_index'],int(prev[country]),o['project_index'])
    cash=np.r_[v['cash'],v['pause_cash']];transfer=np.r_[v['transfer'],0.]
    money=g.current_values(*args,cash,transfer,v['success'],influence=0.)
    power=g.power_outcome_values(*args,v['success'])
    return dict(fee=fee,mode=int(vote['mode']),
                cash=cash.tolist(),transfer=transfer.tolist(),money=money.tolist(),
                power=power.tolist(),utility=(money+power).tolist(),baseline_pv=v['baseline_pv'],
                branch_pv=v['branch_pv'].tolist())


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--paths',type=int,default=4096)
    p.add_argument('--seed',type=int,default=21252448)
    p.add_argument('--years',type=int,default=60)
    p.add_argument('--forecast-horizon',type=int,default=6)
    p.add_argument('--workers',type=int,default=4)
    p.add_argument('--cost',type=float,default=.1)
    p.add_argument('--trace-path',type=int)
    args=p.parse_args(argv)
    if min(args.paths,args.years,args.forecast_horizon,args.workers)<1 or not 0<args.cost<=.1:
        p.error('positive dimensions and a fee in (0,.1] required')
    if args.trace_path is not None and not 0<=args.trace_path<args.paths:
        p.error('trace path must be in the sample')
    out=args.out;out.mkdir(parents=True,exist_ok=False)
    a,b=build(0.,args),build(args.cost,args)
    raw=[];decisions=[]
    for label,e in [('cost0',a),('cost_high',b)]:
        audit=e.audit_outcomes(POL)
        values=audit['outcomes'][0];raw.append(values)
        decisions.append(audit['decisions'][0])
        np.save(out/f'paths-{label}.npy',values)
        np.save(out/f'decisions-{label}.npy',decisions[-1])
    difference=raw[1][:,:,2].sum(axis=1)-raw[0][:,:,2].sum(axis=1)
    positive=np.flatnonzero(difference>1e-8)
    selected=int(args.trace_path if args.trace_path is not None else (positive[0] if len(positive) else 0))
    lo,hi=run(a,path=selected,decision_tape=decisions[0][selected]),run(
        b,path=selected,decision_tape=decisions[1][selected])
    replay=run(b,path=selected,replay=lo['history'])
    alltraces=dict(cost0=lo,cost_high=hi,cost_high_replay_zero_cost_modes=replay)
    for name,value in alltraces.items():
        (out/f'trace-{name}.json').write_text(json.dumps(value,indent=2)+'\n')
    first=None
    for left,right in zip(lo['history'],hi['history']):
        for j,(ml,mr) in enumerate(zip(left['modes'],right['modes'])):
            if ml!=mr:
                first=dict(year=left['year'],country=a.ref.COUNTRIES[j],zero_cost_mode=ml,high_cost_mode=mr,
                    zero_cost_state_fee0=same_state(a,left,j,0.),
                    zero_cost_state_fee_high=same_state(a,left,j,args.cost),
                    high_cost_state_fee0=same_state(b,right,j,0.),
                    high_cost_state_fee_high=same_state(b,right,j,args.cost))
                break
        if first is not None:break
    summary=dict(path=selected,scope='A selected path diagnoses mechanism; effect size is estimated from the whole paired sample',
        selection='explicit --trace-path' if args.trace_path is not None else 'first positive aggregate-GDP difference, or zero if none',
        first_mode_difference=first,final_gdp={k:v['final_gdp'] for k,v in alltraces.items()},
        final_aggregate={k:float(sum(v['final_gdp'])) for k,v in alltraces.items()},
        max_resource_identity_error=max(v['max_resource_identity_error'] for v in alltraces.values()),
        max_private_cash_additivity_error=max(v['max_private_cash_additivity_error'] for v in alltraces.values()),
        kernel_decisions_verified=lo['kernel_decisions_verified'] and hi['kernel_decisions_verified'],
        replay_preserves_modes=all(l['modes']==r['modes'] for l,r in zip(lo['history'],replay['history'])),
        replay_preserves_projects_and_rules=all(
            a['project']==b['project'] and a['constitution']==b['constitution']
            for l,r in zip(lo['history'],replay['history']) for a,b in zip(l['observed'],r['observed'])))
    for name,x in [('cost0',lo),('cost_high',hi)]:
        compiled=raw[0 if name=='cost0' else 1]
        summary[name+'_reference_compiled_final_gdp_max_error']=float(np.max(abs(compiled[selected,:,2]-x['final_gdp'])))
    paired=dict(paths=args.paths,seed=args.seed,years=args.years,forecast_horizon=args.forecast_horizon,
        costs=[0.,args.cost],rule=RULE[0],finance_policy=POL.tolist(),metrics=list(a.metrics),
        aggregate_mean_final_gdp=[float(x[:,:,2].sum(axis=1).mean()) for x in raw],
        paired_mean_final_gdp_difference=float(difference.mean()),
        paired_standard_error=float(difference.std(ddof=1)/np.sqrt(args.paths)) if args.paths>1 else None,
        positive_paths=int((difference>1e-8).sum()),negative_paths=int((difference< -1e-8).sum()),
        unchanged_paths=int((abs(difference)<=1e-8).sum()),means_by_cost=[x.mean(axis=0).tolist() for x in raw])
    hashes=source_hashes()
    hashes['scripts/project_cost_mechanism.py']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    provenance=dict(commit=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),
        source_sha256=hashes,
        compiler=subprocess.check_output([os.environ.get('CXX','g++'),'--version'],text=True).splitlines()[0],
        numpy_version=np.__version__,python_version=sys.version,config=a.config,forecast=a.forecast_spec,
        random_sha256={name:hashlib.sha256(getattr(a,name).tobytes()).hexdigest() for name in ['initial','tape','projects']},
        country_sha256=hashlib.sha256(a.country.tobytes()).hexdigest(),
        power_values_sha256=hashlib.sha256(a.politics.power_values.tobytes()).hexdigest(),
        numerical_contract=a.numerical_contract,
        decision_semantics='Canonical binary64 macro valuation atoms, exact rational political continuation and current comparison; not an ideal-real-arithmetic macro certificate.',
        precision_stats_by_cost=[dict(e.precision_stats) for e in (a,b)],
        decision_tape_channels=['mode','control_before','project','constitution'],
        decision_sha256={label:hashlib.sha256((out/f'decisions-{label}.npy').read_bytes()).hexdigest()
                         for label in ('cost0','cost_high')})
    for name,value in [('trace-summary.json',summary),('paired-summary.json',paired),('provenance.json',provenance)]:
        (out/name).write_text(json.dumps(value,indent=2)+'\n')
    print(json.dumps(dict(output=str(out),aggregate_gdp=paired['aggregate_mean_final_gdp'],
        paired_difference=paired['paired_mean_final_gdp_difference'],paired_se=paired['paired_standard_error'],
        traced_path=selected,trace_final_aggregate=summary['final_aggregate'],
        max_accounting_error=summary['max_resource_identity_error']),indent=2),flush=True)


if __name__=='__main__':
    main()
