#!/usr/bin/env python3
"""Reproducible finite-rule search with disjoint selection and final samples."""
from __future__ import annotations
import argparse
import csv
from dataclasses import asdict,replace
import hashlib
import itertools
import json
from pathlib import Path
import platform
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from versions.v10_coalition.engine import Config,Evaluator,METRICS,TRACE_FIELDS
from versions.v10_coalition.politics import Rule,catalog,representative_ids,neighbors
from versions.v10.statistics_v10 import (make_seed_splits,paired_mean_ci,
    paired_quantile_ci,wilson_interval,hybrid_dominance,kaplan_meier)

OBJECTIVES=('gdp','race','p5','catastrophe')
FAMILIES=('D','T','H')
INDEX={name:i for i,name in enumerate(METRICS)}
REFERENCE=Rule(s=.67,r=.51,te=4)
SEEDS={k:v[0] for k,v in make_seed_splits(1,1,1).items()}


def atomic(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    temp.replace(path)


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def score(raw,objective):
    """Rows are profiles, paths, metrics for the focal country."""
    if objective=='gdp':return raw[:,:,INDEX['gdp']].mean(axis=1)
    if objective=='race':return raw[:,:,INDEX['race_win']].mean(axis=1)
    if objective=='p5':return np.quantile(raw[:,:,INDEX['gdp']],.05,axis=1)
    if objective=='catastrophe':return -raw[:,:,INDEX['catastrophe']].mean(axis=1)
    raise ValueError(objective)


def ranking(raw,ids,objective):
    primary=score(raw,objective);tail=score(raw,'p5');mean=score(raw,'gdp')
    # Exact risk ties are broken by p5, then GDP, then canonical catalog ID.
    # All objectives use a fixed relative 1e-10 score tolerance.
    scale=max(1.,float(np.max(np.abs(primary))))
    key=np.round(primary/(scale*1e-10))
    if objective=='catastrophe':return sorted(range(len(ids)),key=lambda i:(-key[i],-tail[i],-mean[i],ids[i]))
    return sorted(range(len(ids)),key=lambda i:(-key[i],ids[i]))


def profile_summary(raw,y0):
    get=lambda name:raw[:,INDEX[name]]
    g=get('gdp')
    return dict(mean_gdp=float(g.mean()),growth=float(g.mean()/y0),p5_gdp=float(np.quantile(g,.05)),
        median_gdp=float(np.median(g)),p95_gdp=float(np.quantile(g,.95)),std_gdp=float(g.std(ddof=1)),
        win_probability=float(get('race_win').mean()),reach_probability=float(np.mean(get('hit_year')<=60)),
        catastrophe=wilson_interval(int(get('catastrophe').sum()),len(g)),
        W=float(get('W').mean()),R=float(get('R_mean').mean()),capture=float(get('capture').mean()),
        unreturned=float(get('unreturned').mean()),purges=float(get('purges').mean()),
        purge_successes=float(get('purge_successes').mean()),delegations=float(get('delegations').mean()),
        resistance=float(get('resistance').mean()),turnover=float(get('turnover').mean()),
        competence=float(get('competence_final').mean()),max_fiscal_error=float(get('fiscal_error').max()),
        ossified_probability=float(np.mean(get('ossification_year')<=60)),
        duration4=float(get('duration_success').sum()/get('duration_exposure').sum()) if get('duration_exposure').sum() else None)


def paired_for_objective(a,b,objective,seed,grid_size=1):
    if objective=='p5':return paired_quantile_ci(a[:,INDEX['gdp']],b[:,INDEX['gdp']],q=.05,n_bootstrap=2000,seed=seed)
    field='gdp' if objective=='gdp' else 'race_win' if objective=='race' else 'catastrophe'
    sign=-1 if objective=='catastrophe' else 1
    result=paired_mean_ci(sign*a[:,INDEX[field]],sign*b[:,INDEX[field]])
    result['simultaneous']=paired_mean_ci(sign*a[:,INDEX[field]],sign*b[:,INDEX[field]],family_size=2*grid_size)
    return result


def case_id(cfg):
    return f'l{cfg.course_rate:g}-b{cfg.beta:g}-s{cfg.sigma:g}-h{cfg.horizon}'


def run_case(out,cfg,*,search_paths,validation_paths,final_paths,workers,
             exhaustive=False,initial_limit=48,refinement_rounds=1,grid_size=144,trace_paths=0):
    out=Path(out);out.mkdir(parents=True,exist_ok=True);rules=catalog()
    proto=Evaluator(cfg,paths=search_paths,seed=SEEDS['search'],workers=workers)
    protocol=dict(config=asdict(cfg),seeds=SEEDS,paths=dict(search=search_paths,validation=validation_paths,final=final_paths),
        exhaustive=exhaustive,initial_limit=initial_limit,refinement_rounds=refinement_rounds,
        source_sha256=proto.manifest()['source_sha256'],runner_sha256=sha(__file__),grid_size=grid_size)
    if (out/'completed.json').exists():
        existing=json.loads((out/'protocol.json').read_text())
        if existing!=protocol:raise ValueError(f'completed case has different source/protocol: {out}')
        return json.loads((out/'result.json').read_text())
    atomic(out/'protocol.json',protocol)
    start=time.monotonic();cache={}
    def evaluate(ids):
        missing=[i for i in ids if i not in cache]
        for offset in range(0,len(missing),256):
            batch=missing[offset:offset+256]
            raw=proto.evaluate([[rules[i],REFERENCE,REFERENCE] for i in batch])[:,:,0,:]
            cache.update(zip(batch,raw))
            atomic(out/'progress.json',dict(stage='search',evaluated=len(cache),catalog=len(rules)))
        return np.stack([cache[i] for i in ids])
    ids=list(range(len(rules))) if exhaustive else representative_ids(rules,initial_limit)
    raw=evaluate(ids)
    if not exhaustive:
        for _ in range(refinement_rounds):
            add=set(ids)
            for family,objective in itertools.product(FAMILIES,OBJECTIVES):
                subset=[i for i in ids if rules[i].family==family];values=np.stack([cache[i] for i in subset])
                for position in ranking(values,subset,objective)[:1]:add.update(neighbors(rules[subset[position]],rules))
            ids=sorted(add);raw=evaluate(ids)
    # Validation only sees search-shortlisted candidates; final cannot influence selection.
    shortlists={};validation_ids=set()
    for objective,family in itertools.product(OBJECTIVES,FAMILIES):
        subset=[i for i in ids if rules[i].family==family];values=np.stack([cache[i] for i in subset])
        top=[subset[p] for p in ranking(values,subset,objective)[:6]]
        shortlists[(objective,family)]=top;validation_ids.update(top)
    validation_ids=sorted(validation_ids)
    val=Evaluator(cfg,paths=validation_paths,seed=SEEDS['validation'],workers=workers)
    vr=val.evaluate([[rules[i],REFERENCE,REFERENCE] for i in validation_ids])[:,:,0,:]
    vc=dict(zip(validation_ids,vr));selected={};all_found={}
    for objective in OBJECTIVES:
        selected[objective]={}
        for family in FAMILIES:
            top=shortlists[(objective,family)];values=np.stack([vc[i] for i in top])
            idx=top[ranking(values,top,objective)[0]]
            selected[objective][family]=dict(id=idx,rule=rules[idx].describe(),search_shortlist=top,
                validation_score=float(score(vc[idx][None],objective)[0]))
        options=[selected[objective][f]['id'] for f in FAMILIES]
        best=options[ranking(np.stack([vc[i] for i in options]),options,objective)[0]]
        all_found[objective]=dict(id=best,family=rules[best].family,rule=rules[best].describe())
    selection=dict(config=asdict(cfg),selected=selected,best_overall_found=all_found,
        seeds=SEEDS,search_candidates=ids,validation_candidates=validation_ids,
        search_kind='full finite catalog on search sample' if exhaustive else 'deterministic coverage plus one-coordinate local refinement',
        searched=len(ids),catalog=len(rules),selection_frozen=True,reference=REFERENCE.describe(),
        objective_context='focal country versus two fixed reference opponents, equal initial economies')
    atomic(out/'selection.json',selection)
    final_ids=sorted({v['id'] for obj in selected.values() for v in obj.values()})
    final=Evaluator(cfg,paths=final_paths,seed=SEEDS['final'],workers=workers)
    fr=final.evaluate([[rules[i],REFERENCE,REFERENCE] for i in final_ids]);fc=dict(zip(final_ids,fr[:,:,0,:]))
    np.savez_compressed(out/'final-paths.npz',ids=final_ids,focal=fr[:,:,0,:],country_means=fr.mean(axis=1),
                        metrics=np.asarray(METRICS),seed=np.asarray(SEEDS['final'],dtype=np.uint64))
    # Compact search/validation scores retain every candidate without huge raw search tapes.
    np.savez_compressed(out/'selection-scores.npz',ids=ids,validation_ids=validation_ids,
        search=np.column_stack([score(raw,o) for o in OBJECTIVES]),
        validation=np.column_stack([score(vr,o) for o in OBJECTIVES]),objectives=OBJECTIVES)
    results={}
    for objective in OBJECTIVES:
        rows={f:dict(**selected[objective][f],**profile_summary(fc[selected[objective][f]['id']],final.country[0,0])) for f in FAMILIES}
        h=fc[selected[objective]['H']['id']]
        comparisons={f:paired_for_objective(h,fc[selected[objective][f]['id']],objective,92012,grid_size) for f in ('D','T')}
        significant=all(x['lower']>0 for x in comparisons.values())
        simultaneous=all(x.get('simultaneous',{}).get('lower',float('-inf'))>0 for x in comparisons.values())
        results[objective]=dict(regimes=rows,H_minus=comparisons,hybrid_wins_pointwise=significant,
            hybrid_wins_familywise=simultaneous if objective!='p5' else None,
            best_overall_validation=all_found[objective])
    result=dict(case=out.name,config=asdict(cfg),objectives=results,search=selection,
        paths=protocol['paths'],seconds=time.monotonic()-start,
        final_file='final-paths.npz',final_sha256=sha(out/'final-paths.npz'),manifest=final.manifest())
    atomic(out/'result.json',result)
    if trace_paths:
        tr=Evaluator(cfg,paths=trace_paths,seed=SEEDS['final'],workers=workers)
        for family in FAMILIES:
            rid=selected['gdp'][family]['id'];r,history=tr.trace([rules[rid],REFERENCE,REFERENCE])
            np.savez_compressed(out/f'trace-{family}.npz',trace=history,trace_fields=TRACE_FIELDS,
                political_seed=np.asarray(SEEDS['final'],dtype=np.uint64),objective='gdp',rule_id=rid)
    atomic(out/'completed.json',dict(status='completed',seconds=time.monotonic()-start,source_sha256=protocol['source_sha256']))
    return result


def lag_summary(trace,country=0):
    f={x:i for i,x in enumerate(TRACE_FIELDS)};durations=[];events=[]
    for path in trace:
        start=0;done=False;include=False
        for t,row in enumerate(path[:,country]):
            if row[f['course_change']]:
                if include and not done:durations.append(t-start);events.append(False)
                start=t;done=False;include=True
            if include and not done and row[f['alignment']]>=.8-1e-10:
                durations.append(t+1-start);events.append(True);done=True
        if include and not done:durations.append(len(path)-start);events.append(False)
    return kaplan_meier(durations,events,horizon=10)


def turn_experiment(out,selection,workers,paths=1024):
    rules=catalog();cfg=Config(**selection['config']);chosen=selection['selected']['gdp']
    rows=[]
    for turns in (5,10):
        e=Evaluator(replace(cfg,forced_turns=turns),paths=paths,seed=SEEDS['final']^0x5455524e,workers=workers)
        raw,tr=e.evaluate([[rules[chosen[f]['id']],REFERENCE,REFERENCE] for f in FAMILIES],trace=True)
        for i,f in enumerate(FAMILIES):
            rows.append(dict(turns=turns,family=f,rule=chosen[f]['rule'],**profile_summary(raw[i,:,0,:],e.country[0,0]),
                lag=lag_summary(tr[i]),annual={name:tr[i,:,:,0,TRACE_FIELDS.index(name)].mean(axis=0).tolist()
                       for name in ('gdp','W_annual','R','captured','alignment')},
                per_turn=turn_w(tr[i],turns)))
        for opponent in (0,1):
            rows.append(dict(turns=turns,comparison=f'H-{FAMILIES[opponent]}',
                gdp=paired_mean_ci(raw[2,:,0,INDEX['gdp']],raw[opponent,:,0,INDEX['gdp']])))
    atomic(out,dict(scope='Frozen GDP-selected rules; exactly five or ten exogenous turns; no reselection',rows=rows,paths=paths))


def turn_w(trace,turns):
    actual=trace[:,:,0,TRACE_FIELDS.index('current_actual')]
    plan=trace[:,:,0,TRACE_FIELDS.index('current_plan')]
    course=np.cumsum(trace[:,:,0,TRACE_FIELDS.index('course_change')],axis=1)
    rows=[]
    for k in range(turns+1):
        mask=course==k;denominator=(plan*mask).sum(axis=1)
        ratios=np.divide((np.minimum(actual,plan)*mask).sum(axis=1),denominator,
                         out=np.zeros(len(trace)),where=denominator>0)
        rows.append(dict(turn=k,W=float(ratios.mean()),definition='mean across paths of within-turn ratio of sums'))
    return rows


def purge_costs(out,selection,workers,paths=512):
    cfg=Config(**selection['config']);leader=Rule(s=.3,r=0.,te=0);rows=[]
    for m,chi,xi in itertools.product((1.,2.,4.),(0.,.01,.03),(0.,.05,.15)):
        e=Evaluator(replace(cfg,contest_m=m,chi=chi,xi=xi),paths=paths,seed=SEEDS['final']^0x50555247,workers=workers)
        yes=replace(leader,purge=True);raw=e.evaluate([[yes,REFERENCE,REFERENCE],[leader,REFERENCE,REFERENCE]])
        rows.append(dict(m=m,chi=chi,xi=xi,with_purge=profile_summary(raw[0,:,0,:],e.country[0,0]),
            without_purge=profile_summary(raw[1,:,0,:],e.country[0,0]),
            paired_gdp=paired_mean_ci(raw[0,:,0,INDEX['gdp']],raw[1,:,0,INDEX['gdp']])))
    atomic(out,dict(scope='Same permanent sole-leader rule, optional purge right toggled; full 3x3x3 cost grid',rows=rows,paths=paths))


def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=Path('benchmarks/v10-coalition/study'))
    p.add_argument('--groups',type=int,choices=(3,5),default=3)
    p.add_argument('--mode',choices=('baseline','map','ablations','all'),default='all')
    p.add_argument('--workers',type=int,default=24);p.add_argument('--search-paths',type=int,default=8)
    p.add_argument('--validation-paths',type=int,default=64);p.add_argument('--final-paths',type=int,default=512)
    p.add_argument('--baseline-final',type=int,default=4096);p.add_argument('--initial-limit',type=int,default=32)
    p.add_argument('--trace-paths',type=int,default=256);p.add_argument('--quick',action='store_true')
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    if a.quick:a.search_paths=3;a.validation_paths=4;a.final_paths=8;a.baseline_final=16;a.trace_paths=4;a.initial_limit=8
    base=Config(symmetric_countries=True,groups=a.groups)
    cases=[replace(base,course_rate=l,beta=b,sigma=s,horizon=h)
           for l,b,s,h in itertools.product((0.,.1,.25,.5),(0.,.5,1.,2.),(0.,.15,.4),(6,12,24))]
    if a.quick:cases=[base,replace(base,course_rate=0,beta=0)]
    atomic(a.out/'manifest.json',dict(catalog=len(catalog()),classes={f:sum(r.family==f for r in catalog()) for f in FAMILIES},
        config=asdict(base),grid=[asdict(c) for c in cases],seeds=SEEDS,objectives=OBJECTIVES,
        focal_country=0,reference=REFERENCE.describe(),numpy=np.__version__,python=platform.python_version(),
        search_scope='baseline enumerates all canonical theta on finite search sample; map is heuristic coverage plus local refinement',
        inference='Independent final paths. Pointwise intervals and Bonferroni across 2*grid cells. P5 bootstrap is pointwise.',
        proposal_game='Explicit leader, coalition proposal, sequential endorsement, uncompensated sabotage, post-execution power contest; conditional technical continuation, not a global Bellman proof'))
    common=dict(workers=a.workers,initial_limit=a.initial_limit,refinement_rounds=0 if a.quick else 1,grid_size=len(cases))
    baseline_dir=a.out/'cases'/case_id(base)
    if a.mode in ('baseline','all') or not (baseline_dir/'result.json').exists():
        baseline=run_case(baseline_dir,base,search_paths=a.search_paths,validation_paths=max(a.validation_paths,128 if not a.quick else 4),
            final_paths=a.baseline_final,exhaustive=not a.quick,trace_paths=a.trace_paths,**common)
    else:baseline=json.loads((baseline_dir/'result.json').read_text())
    done=[baseline]
    if a.mode in ('map','all'):
        for k,cfg in enumerate(cases):
            if cfg==base:continue
            trace=a.trace_paths if cfg.course_rate==.25 and cfg.beta==1 and cfg.sigma==.15 else 0
            row=run_case(a.out/'cases'/case_id(cfg),cfg,search_paths=a.search_paths,validation_paths=a.validation_paths,
                final_paths=a.final_paths,trace_paths=trace,**common)
            done.append(row);atomic(a.out/'progress.json',dict(stage='map',complete=len(done),total=len(cases),last=row['case']))
    if a.mode in ('ablations','all'):
        selection=baseline['search']
        turn_experiment(a.out/'fixed-turns.json',selection,a.workers,16 if a.quick else 1024)
        purge_costs(a.out/'purge-costs.json',selection,a.workers,16 if a.quick else 512)
        variants=[('automatic-return',dict(automatic_return=True)),('equal-information',dict(equal_information=True)),
          ('no-fear',dict(fear_increment=0.)),('no-entrenchment',dict(delta=0.)),
          ('slow-entrenchment',dict(delta=.05)),('fast-entrenchment',dict(delta=.3)),
          ('control-only',dict(control_weight=1.)),('decision-only',dict(control_weight=0.)),
          ('free-delegation',dict(delegation_cost=0.)),('costly-delegation',dict(delegation_cost=.1)),
          ('free-resistance',dict(resistance_cost=0.)),('costly-resistance',dict(resistance_cost=.03)),
          ('free-purge',dict(chi=0.,xi=0.,fear_increment=0.))]
        if a.quick:variants=variants[:1]
        for name,change in variants:
            row=run_case(a.out/'ablations'/name,replace(base,**change),search_paths=a.search_paths,
                validation_paths=a.validation_paths,final_paths=a.final_paths,**common)
            atomic(a.out/'progress.json',dict(stage='ablation',last=name))
    results=[]
    for path in sorted((a.out/'cases').glob('*/result.json')):
        row=json.loads(path.read_text());g=row['objectives']['gdp'];results.append(dict(case=row['case'],
            **{k:row['config'][k] for k in ('course_rate','beta','sigma','horizon')},
            H_wins=g['hybrid_wins_pointwise'],H_wins_familywise=g['hybrid_wins_familywise'],
            regimes={f:g['regimes'][f] for f in FAMILIES},objectives=row['objectives'],searched=row['search']['searched']))
    atomic(a.out/'summary.json',dict(cells=len(results),hybrid_winning_cells=sum(r['H_wins'] for r in results),
        hybrid_familywise_cells=sum(r['H_wins_familywise'] for r in results),results=results))
    csvrows=[{k:v for k,v in r.items() if k not in ('regimes','objectives')}|{
        f'{f}_{metric}':r['regimes'][f][metric] for f in FAMILIES for metric in ('mean_gdp','growth','p5_gdp','W','capture')}
        for r in results]
    if csvrows:
        with (a.out/'map.csv').open('w',newline='') as f:w=csv.DictWriter(f,fieldnames=list(csvrows[0]));w.writeheader();w.writerows(csvrows)
    atomic(a.out/'completed.json',dict(status='completed',mode=a.mode,cells=len(results),expected_map_cells=len(cases),
                                     full_map=len(results)==len(cases)))
    print(json.dumps({'status':'completed','cells':len(results),'out':str(a.out)},ensure_ascii=False))


if __name__=='__main__':main()
