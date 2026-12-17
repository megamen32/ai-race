"""Deterministic institutional search and independent-finalist selection.

These functions rank supplied SEARCH/VALIDATION observations only. They do not
run an economic trajectory, certify a value solver or treat a search winner as
a scientific result. The complete candidate/path denominators are checked.
"""
from __future__ import annotations
from dataclasses import asdict
from fractions import Fraction
import hashlib
import math
from typing import Mapping

import numpy as np
from sklearn.ensemble import ExtraTreesRegressor

from .design import (PowerRule,RightsRule,iter_power_rules,iter_rights_rules,
                     policy_id,canonical_bytes)

FAMILIES=('D','T','H')


def power_coordinates(p):
    return (Fraction(str(p.s)),Fraction(str(p.r)),Fraction(p.te,12),
        Fraction(p.selector=='all_holders'),Fraction(p.purge),
        Fraction(str(p.se))/Fraction('0.4'),Fraction(p.tau,8))


def rights_coordinates(r):
    return (Fraction(str(r.a_min))/Fraction('.5'),Fraction(str(r.o_min)),
        Fraction(r.ts,8),(Fraction(str(r.q_a))-Fraction('.51'))/Fraction('.29'),
        Fraction(r.blocker=='opposition_quorum'))


def maxmin_cover(candidates,initial,count,coordinates):
    """Exact rational distances; immutable catalog IDs settle equal distances."""
    by_id={r.id:r for r in candidates}
    chosen=list(initial)
    if len(by_id)!=len(candidates) or len({r.id for r in chosen})!=len(chosen):
        raise ValueError('Duplicate catalog entries in coverage design')
    if not chosen or count<len(chosen) or count>len(by_id) or any(by_id.get(r.id)!=r for r in chosen):
        raise ValueError('Coverage requires valid fixed starting entries')
    vectors={key:coordinates(r) for key,r in by_id.items()}
    def distance(a,b):return sum((x-y)**2 for x,y in zip(vectors[a],vectors[b]))
    remaining=set(by_id)-{r.id for r in chosen}
    nearest={key:min(distance(key,r.id) for r in chosen) for key in remaining}
    while len(chosen)<count:
        best=min(remaining,key=lambda key:(-nearest[key],key))
        chosen.append(by_id[best]);remaining.remove(best)
        for key in remaining:nearest[key]=min(nearest[key],distance(key,best))
    return chosen


def policy_record(power,rights,rights_cell):
    return dict(id=policy_id(power,rights),family=power.family,rights_cell=rights_cell,
                power=asdict(power),rights=asdict(rights))


def fixed_search_design(protocol):
    initial_rights=[RightsRule(**r) for r in protocol['search']['primary_matched_rights_cells']]
    if len(initial_rights)!=4:raise ValueError('Four primary rights cells are required')
    rights=maxmin_cover(list(iter_rights_rules()),initial_rights,16,rights_coordinates)
    powers=list(iter_power_rules())
    anchors={}
    for row in protocol['reference_ensemble']['policies']:
        power=PowerRule(**row['power'])
        if power.family!=row['family']:raise ValueError('Reference class differs from its rules')
        if power.family in anchors and anchors[power.family]!=power:raise ValueError('Reference power changed across rights cells')
        anchors[power.family]=power
    selected={family:maxmin_cover([p for p in powers if p.family==family],
        [anchors[family]],12,power_coordinates) for family in FAMILIES}
    initial=[policy_record(p,r,cell) for cell,r in enumerate(rights)
        for family in FAMILIES for p in selected[family]]
    candidates=[policy_record(p,r,cell) for cell,r in enumerate(rights) for p in powers]
    if len(initial)!=576 or len({r['id'] for r in initial})!=576 or len(candidates)!=16*1584:
        raise ValueError('Frozen institutional search denominators changed')
    description=dict(schema='ai-race-v11/institutional-search-design/1',
        rights=[dict(id=r.id,**asdict(r)) for r in rights],initial=initial,
        initial_count=576,total_pool=len(candidates),initial_paths=16,
        maximum_candidates=672,additional_per_family=dict(surrogate=24,exploration=8),
        coverage_distance='squared Euclidean on explicitly scaled rational rule coordinates; catalog ID ties',
        surrogate=dict(algorithm='ExtraTreesRegressor',n_estimators=64,max_depth=12,
            min_samples_leaf=2,max_features=1.,bootstrap=False,seed=20261214),
        scientific_valid=False,scope='frozen search procedure, not economic observations')
    description['design_sha256']=hashlib.sha256(canonical_bytes(description)).hexdigest()
    return description,candidates


def _validated_scores(policies,scores,*,stage,paths):
    if len({p['id'] for p in policies})!=len(policies) or set(scores)!={p['id'] for p in policies}:raise ValueError('Search/validation policy denominator changed')
    result={}
    for p in policies:
        row=scores[p['id']]
        if row.get('stage')!=stage or row.get('completed_paths')!=paths or row.get('failed_paths')!=0:
            raise ValueError('Ranking needs the complete declared independent stage')
        value=row.get('mean_gdp')
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:
            raise ValueError('No zero-fill, nonfinite result or failed-case exclusion in ranking')
        result[p['id']]=float(value)
    return result


def _features(p):
    return [float(x) for x in power_coordinates(PowerRule(**p['power']))+
        rights_coordinates(RightsRule(**p['rights']))]


def additional_search_proposals(design,candidate_pool,initial_scores,world_id):
    if not world_id or not isinstance(world_id,str):raise ValueError('Frozen world identity required')
    initial=design['initial'];scores=_validated_scores(initial,initial_scores,stage='search',paths=16)
    settings=design['surrogate']
    model=ExtraTreesRegressor(n_estimators=settings['n_estimators'],max_depth=settings['max_depth'],
        min_samples_leaf=settings['min_samples_leaf'],max_features=settings['max_features'],
        bootstrap=False,random_state=settings['seed'],n_jobs=1)
    model.fit(np.asarray([_features(p) for p in initial]),np.asarray([scores[p['id']] for p in initial]))
    existing={p['id'] for p in initial};extras=[]
    for family in FAMILIES:
        available=[p for p in candidate_pool if p['family']==family and p['id'] not in existing]
        predictions=model.predict(np.asarray([_features(p) for p in available]))
        ranked=sorted(zip(available,predictions),key=lambda row:(-float(row[1]),row[0]['id']))
        proposed=[p for p,_ in ranked[:24]];used={p['id'] for p in proposed}
        unexplored=[p for p in available if p['id'] not in used]
        def exploration_key(p):
            message='ai-race-v11/search-exploration/1/'+world_id+'/'+family+'/'+p['id']
            return hashlib.sha256(message.encode()).hexdigest(),p['id']
        proposed+=sorted(unexplored,key=exploration_key)[:8]
        if len(proposed)!=32:raise ValueError('Search proposal budget changed')
        extras+=proposed
    if len(extras)!=96 or len({p['id'] for p in initial+extras})!=672:
        raise ValueError('Initial and added search candidates are not disjoint')
    return extras


def balanced_rung(policies,scores,*,paths,per_cell):
    if (paths,per_cell) not in ((16,3),(64,1)):raise ValueError('Only the registered search rungs are allowed')
    values=_validated_scores(policies,scores,stage='search',paths=paths)
    groups={(cell,family):[] for cell in range(16) for family in FAMILIES}
    for p in policies:
        key=p['rights_cell'],p['family']
        if key not in groups:raise ValueError('Undeclared rights/family cell')
        groups[key].append(p)
    selected=[]
    for key,rows in groups.items():
        if len(rows)<per_cell:raise ValueError('Missing search candidates from a registered cell')
        selected+=sorted(rows,key=lambda p:(-values[p['id']],p['id']))[:per_cell]
    if len(selected)!=16*3*per_cell:raise ValueError('Balanced search denominator changed')
    return selected


def freeze_primary_finalists(policies,validation_scores):
    values=_validated_scores(policies,validation_scores,stage='validation',paths=256)
    if len(policies)!=48 or {(p['rights_cell'],p['family']) for p in policies}!={(c,f) for c in range(16) for f in FAMILIES}:
        raise ValueError('Independent validation must include all48 surviving cells')
    indexed={(p['rights_cell'],p['family']):p for p in policies}
    slots={f'rights{cell}:{family}':indexed[cell,family] for cell in range(4) for family in FAMILIES}
    for family in FAMILIES:
        slots['package:'+family]=min((p for p in policies if p['family']==family),key=lambda p:(-values[p['id']],p['id']))
    payload=dict(schema='ai-race-v11/primary-finalists/1',selection_stage='independent_validation',
        validation_paths=256,slots=slots,unique_policy_ids=sorted({p['id'] for p in slots.values()}),
        slot_count=15,scope='best found, not a proven optimum; final outcomes unused')
    payload['selection_sha256']=hashlib.sha256(canonical_bytes(payload)).hexdigest()
    return payload


def freeze_robust_shortlist(discovery_policies,discovery_scores,reference_gdp):
    """Rank previously evaluated candidates using discovery-only surrogate data.

    Mean normalized predicted GDP across the fixed16 discovery worlds ranks
    candidates within each class. No confirmation-world evaluation is accepted.
    This selects the shortlist; the independent rectangle selects the rule.
    """
    worlds=tuple(f'd{i:03d}' for i in range(16))
    if set(discovery_policies)!=set(worlds) or set(discovery_scores)!=set(worlds) or set(reference_gdp)!=set(worlds):
        raise ValueError('Robust shortlist requires exactly the16 discovery worlds')
    pool={};models=[]
    for world in worlds:
        policies=discovery_policies[world]
        scores=_validated_scores(policies,discovery_scores[world],stage='search',paths=16)
        scale=reference_gdp[world]
        if isinstance(scale,bool) or not math.isfinite(scale) or scale<=0:raise ValueError('Frozen positive reference GDP required')
        for p in policies:
            if p['id'] in pool and pool[p['id']]!=p:raise ValueError('One policy ID denotes different rules')
            pool[p['id']]=p
        model=ExtraTreesRegressor(n_estimators=64,max_depth=12,min_samples_leaf=2,
            max_features=1.,bootstrap=False,random_state=20261214,n_jobs=1)
        model.fit(np.asarray([_features(p) for p in policies]),np.asarray([scores[p['id']]/scale for p in policies]))
        models.append(model)
    candidates=sorted(pool.values(),key=lambda p:p['id']);x=np.asarray([_features(p) for p in candidates])
    predictions=np.mean([m.predict(x) for m in models],axis=0)
    ranked=sorted(zip(candidates,predictions),key=lambda pair:(-float(pair[1]),pair[0]['id']))
    shortlist=[]
    for family in FAMILIES:
        selected=[dict(policy=p,predicted_mean_normalized_gdp=float(score)) for p,score in ranked if p['family']==family][:4]
        if len(selected)!=4:raise ValueError('Robust search lacks four evaluated candidates in a class')
        shortlist+=selected
    result=dict(schema='ai-race-v11/robust-shortlist/1',world_ids=list(worlds),
        selection_stage='discovery_search_only',candidates=shortlist,
        ranking='mean of16 discovery surrogate normalized-GDP forecasts; catalog ID ties')
    result['selection_sha256']=hashlib.sha256(canonical_bytes(result)).hexdigest()
    return result


def freeze_robust_rule(shortlist,rectangle,benchmarks,reference_gdp):
    worlds=tuple(f'd{i:03d}' for i in range(16));policies=[r['policy'] for r in shortlist['candidates']]
    if len(policies)!=12 or any(sum(p['family']==f for p in policies)!=4 for f in FAMILIES):
        raise ValueError('Robust shortlist must contain exactly four candidates from each class')
    if set(rectangle)!=set(worlds) or set(benchmarks)!=set(worlds) or set(reference_gdp)!=set(worlds):
        raise ValueError('Complete independent12x16 discovery validation rectangle required')
    regrets={p['id']:[] for p in policies}
    for world in worlds:
        values=_validated_scores(policies,rectangle[world],stage='validation',paths=256)
        scale=reference_gdp[world];benchmark=benchmarks[world]
        if isinstance(scale,bool) or not math.isfinite(scale) or scale<=0:raise ValueError('Frozen reference GDP required')
        if benchmark.get('stage')!='validation' or benchmark.get('completed_paths')!=256 or benchmark.get('failed_paths')!=0:
            raise ValueError('A complete independent discovery benchmark is required')
        target=benchmark['mean_gdp']
        if isinstance(target,bool) or not math.isfinite(target) or target<0:raise ValueError('Invalid discovery benchmark')
        for p in policies:regrets[p['id']].append(max(0.,target-values[p['id']])/scale)
    maximum={key:max(value) for key,value in regrets.items()}
    winner=min(maximum,key=lambda key:(maximum[key],key))
    result=dict(schema='ai-race-v11/robust-rule-freeze/1',policy=next(p for p in policies if p['id']==winner),
        shortlist_sha256=shortlist['selection_sha256'],world_ids=list(worlds),maximum_normalized_regret=maximum,
        regret_by_world=regrets,confirmation_outcomes_used=False,
        scope='best minimax rule within the frozen12-rule discovery shortlist')
    result['selection_sha256']=hashlib.sha256(canonical_bytes(result)).hexdigest()
    return result
