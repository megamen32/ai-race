#!/usr/bin/env python3
"""Independent reconciliation of completed coalition summaries with raw arrays."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import numpy as np
from scipy.stats import t, norm

REPO = Path(__file__).resolve().parents[1]
FAMILIES = ('D','T','H')

def read(p):
    return json.loads(p.read_text(encoding='utf-8'))

def sha(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()

def close(a, b, label):
    if not np.allclose(a, b, rtol=2e-10, atol=2e-9, equal_nan=False):
        raise AssertionError(f'{label}: {a!r} != {b!r}')

def t_interval(x, interval, label):
    n = len(x)
    mean = float(x.mean())
    se = float(x.std(ddof=1)/np.sqrt(n))
    radius = float(t.ppf(1-interval['effective_alpha']/2, n-1)*se)
    close(mean, interval['estimate'], label+'/mean')
    if 'stderr' in interval:
        close(se, interval['stderr'], label+'/standard error')
    # The frozen inverse-CDF solver and SciPy differ by a few parts in 1e12
    # at the 31,104-comparison tail. Comparing a nearly cancelled endpoint
    # relative to that small endpoint is ill-conditioned. Audit each radius
    # instead, without changing close()'s tolerances or importing that solver.
    close([mean-interval['lower'], interval['upper']-mean], [radius, radius], label+'/half widths')
    # Numerical agreement must never silently change a significance decision.
    if any((expected > 0) != (actual > 0) or (expected < 0) != (actual < 0)
           for expected, actual in ((mean-radius, interval['lower']), (mean+radius, interval['upper']))):
        raise AssertionError(f'{label}: endpoint sign differs from independent Student interval')
    if interval['n'] != n:
        raise AssertionError(f'{label}: wrong number of paired blocks')

def audit_study(folder):
    row = read(folder/'result.json')
    marker = read(folder/'completed.json')
    protocol = read(folder/'protocol.json')
    if marker['source_sha256'] != protocol['source_sha256'] or marker['status'] != 'completed':
        raise AssertionError(f'{folder}: mismatched source receipts')
    raw = folder/row['final_file']
    if sha(raw) != row['final_sha256']:
        raise AssertionError(f'{folder}: raw hash mismatch')
    with np.load(raw, allow_pickle=False) as data:
        metrics = {str(n):i for i,n in enumerate(data['metrics'])}
        ids = {int(n):i for i,n in enumerate(data['ids'])}
        values = data['focal']
        if not np.isfinite(values).all() or values.shape[1] != row['paths']['final']:
            raise AssertionError(f'{folder}: invalid final data')
        if np.max(values[:,:,metrics['fiscal_error']]) > 1e-8:
            raise AssertionError(f'{folder}: fiscal balance failed')
        y0 = row['manifest']['country_inputs'][0][0]
        for objective, result in row['objectives'].items():
            selected = {}
            for family, stats in result['regimes'].items():
                a = values[ids[stats['id']]]
                selected[family] = a
                gdp = a[:,metrics['gdp']]
                expected = dict(mean_gdp=gdp.mean(), growth=gdp.mean()/y0, p5_gdp=np.quantile(gdp,.05),
                                W=a[:,metrics['W']].mean(), win_probability=a[:,metrics['race_win']].mean(),
                                catastrophe=a[:,metrics['catastrophe']].mean(), capture=a[:,metrics['capture']].mean(),
                                purges=a[:,metrics['purges']].mean(), delegations=a[:,metrics['delegations']].mean(),
                                turnover=a[:,metrics['turnover']].mean(),
                                max_fiscal_error=a[:,metrics['fiscal_error']].max())
                for k,v in expected.items():
                    target = stats[k]
                    if k == 'catastrophe':
                        n = len(gdp)
                        z = norm.ppf(1-target['effective_alpha']/2)
                        center = (v+z*z/(2*n))/(1+z*z/n)
                        radius = z*np.sqrt(v*(1-v)/n+z*z/(4*n*n))/(1+z*z/n)
                        close([max(0,center-radius),min(1,center+radius)],[target['lower'],target['upper']],f'{folder.name}/{family}/Wilson')
                        target = target['estimate']
                    close(v,target,f'{folder.name}/{objective}/{family}/{k}')
            for other, ci in result['H_minus'].items():
                a,b=selected['H'],selected[other]
                if objective == 'p5':
                    close(np.quantile(a[:,metrics['gdp']],.05)-np.quantile(b[:,metrics['gdp']],.05), ci['estimate'], f'{folder.name}/p5/{other}')
                else:
                    field={'gdp':'gdp','race':'race_win','catastrophe':'catastrophe'}[objective]
                    x=(a[:,metrics[field]]-b[:,metrics[field]])*(-1 if objective=='catastrophe' else 1)
                    t_interval(x,ci,f'{folder.name}/{objective}/{other}')
                    t_interval(x,ci['simultaneous'],f'{folder.name}/{objective}/{other}/simultaneous')
            if result['hybrid_wins_pointwise'] != all(x['lower']>0 for x in result['H_minus'].values()):
                raise AssertionError(f'{folder}: significance label mismatch')
    return row['case']

def audit_country(folder):
    row=read(folder/'result.json')
    marker=read(folder/'completed.json')
    raw=folder/row['raw_file']
    if sha(raw)!=marker['raw_sha256'] or sha(folder/'result.json')!=marker['result_sha256']:
        raise AssertionError(f'{folder}: hash mismatch')
    with np.load(raw,allow_pickle=False) as data:
        vals=data['values']
        idx=data['pair_profile_index']
        pairs={str(n):i for i,n in enumerate(data['pair_ids'])}
        enabled={bool(n):i for i,n in enumerate(data['compensation_states'])}
        metrics={str(n):i for i,n in enumerate(data['metrics'])}
        if not np.isfinite(vals).all() or vals.shape[1]!=row['paths']:
            raise AssertionError(f'{folder}: invalid country paths')
        if np.max(vals[...,metrics['fiscal_error']])>1e-8:
            raise AssertionError(f'{folder}: fiscal balance failed')
        def samples(r,role,on):
            i,j=idx[enabled[bool(on)],pairs[r['pair']]]
            return np.stack((vals[i,:,role,:],vals[j,:,1-role,:]),axis=1)
        for r in row['comparisons']:
            a,b=[samples(r,k,r['compensation_enabled']) for k in (0,1)]
            for values,stats in ((a,r['a_summary']),(b,r['b_summary'])):
                g=values[...,metrics['gdp']]
                close(g.mean(),stats['mean_gdp'],f'{folder.name}/{r["pair"]}/GDP')
                close(np.quantile(g,.05),stats['p5_gdp'],f'{folder.name}/{r["pair"]}/P5')
                close(g.mean()/stats['initial_gdp'],stats['mean_growth_multiple'],f'{folder.name}/{r["pair"]}/growth')
                if stats['path_blocks']!=len(g) or stats['player_orders']!=2:
                    raise AssertionError(f'{folder}: invalid paired orders')
                for m,i in metrics.items():
                    if m!='gdp':close(values[...,i].mean(),stats['mean_'+m],f'{folder.name}/{r["pair"]}/{m}')
            for m,ci in r['a_minus_b'].items():
                diff=(a[...,metrics[m]]-b[...,metrics[m]]).mean(axis=1)
                close(diff.mean(),ci['estimate'],f'{folder.name}/{r["pair"]}/contrast/{m}')
                if m=='gdp':
                    t_interval(diff,ci,f'{folder.name}/{r["pair"]}/GDP interval')
                    t_interval(diff,ci['simultaneous'],f'{folder.name}/{r["pair"]}/GDP simultaneous')
        for r in row['compensation_effects']:
            a,b=[samples(r,r['role'],on) for on in (True,False)]
            for m,ci in r['on_minus_off'].items():
                diff=(a[...,metrics[m]]-b[...,metrics[m]]).mean(axis=1)
                close(diff.mean(),ci['estimate'],f'{folder.name}/{r["pair"]}/compensation/{m}')
    return row['case']['id']

def source_receipt(hashes, label):
    if not hashes or not {'versions/v10_coalition/kernel.cpp','versions/v10_coalition/engine.py','versions/v10_coalition/politics.py'} <= set(hashes):
        raise AssertionError(f'{label}: missing coalition source receipt')
    for name,digest in hashes.items():
        path = (REPO/name).resolve()
        if not path.is_relative_to(REPO) or not path.is_file() or sha(path) != digest:
            raise AssertionError(f'{label}: source mismatch {name}')

def audit_duel_interval(a,b,objective,interval,family_size,bootstrap,identical,label):
    n=len(a);alpha=.05/family_size
    close(interval['effective_alpha'],alpha,label+'/alpha')
    if interval['n']!=n or interval['family_size']!=family_size:
        raise AssertionError(f'{label}: paired sample/family mismatch')
    if not np.isfinite([interval[k] for k in ('estimate','lower','upper')]).all() or interval['lower']>interval['upper']:
        raise AssertionError(f'{label}: invalid interval')
    if identical:
        close([interval[k] for k in ('estimate','lower','upper')],[0,0,0],label+'/identical')
        decisive=True
        if interval['method']!='identical_strategy':raise AssertionError(label+'/identical method')
    elif objective=='gdp':
        t_interval(a-b,interval,label)
        decisive=True
    elif objective in ('race','catastrophe'):
        mean=float((a-b).mean());width=math.sqrt(2*math.log(2/alpha)/n)
        close([mean,max(-1.,mean-width),min(1.,mean+width)],
              [interval[k] for k in ('estimate','lower','upper')],label+'/bounded')
        decisive=True
    else:
        close(np.quantile(a,.05)-np.quantile(b,.05),interval['estimate'],label+'/P5')
        tail_resamples=bootstrap*alpha/2;tail_observations=n*.05
        close(interval['expected_resamples_per_tail'],tail_resamples,label+'/bootstrap tail')
        close(interval['expected_observations_per_tail'],tail_observations,label+'/sample tail')
        if interval['n_bootstrap']!=bootstrap:raise AssertionError(label+'/bootstrap size')
        decisive=tail_resamples>=10 and tail_observations>=20
        if interval['exploratory']!=(not decisive):raise AssertionError(label+'/exploratory label')
    if interval['decisive']!=decisive:raise AssertionError(label+'/decisive label')
    return bool(decisive and interval['lower']>0)

def audit_duel_case(folder,root,expected_family_size=None,reduced=False):
    r=read(folder/'result.json')
    manifest=read(folder/'manifest.json')
    if r.get('status')!='finished' or r.get('fingerprint')!=manifest.get('fingerprint'):
        raise AssertionError(f'{folder}: incomplete duel')
    if manifest.get('source',{}).get('version')!='v10-coalition':
        raise AssertionError(f'{folder}: wrong duel model')
    source_receipt(manifest['source']['source_sha256'],folder.name)
    case=Path(manifest['selection_file']).parent.name
    selection_file=root/'study/cases'/case/'selection.json'
    selection=read(selection_file)
    if sha(selection_file)!=r['selection_sha256'] or r['selection_sha256']!=manifest['selection_sha256']:
        raise AssertionError(f'{folder}: selected rules changed')
    if r['selected']!=manifest['selected'] or r['parameters']!=manifest['parameters'] or r['seeds']!=manifest['seeds']:
        raise AssertionError(f'{folder}: duel protocol/result mismatch')
    if set(r['selected'])!={'gdp','race','p5','catastrophe'} or set(r['matrices'])!=set(r['selected']):
        raise AssertionError(f'{folder}: incomplete duel objectives')
    for objective,chosen in r['selected'].items():
        for family in FAMILIES:
            expected=selection['selected'][objective][family]
            if chosen[family]['id']!=expected['id'] or chosen[family]['rule']!=expected['rule']:
                raise AssertionError(f'{folder}: changed frozen finalist')
    if r['family_size']!=manifest['multiple_testing_family_size']:
        raise AssertionError(f'{folder}: inconsistent family receipt')
    seeds=set(r['seeds'].values())
    if len(seeds)!=4 or seeds&set(selection.get('seeds',{}).values()):
        raise AssertionError(f'{folder}: holdout seeds are not separated')
    frozen=read(folder/'duel-selection.json')
    if frozen.get('selection_frozen') is not True or frozen.get('final_outcomes_observed') is not False or frozen['seeds']!=r['seeds']:
        raise AssertionError(f'{folder}: frozen deviation receipt missing')
    if expected_family_size is not None and r['family_size']!=expected_family_size:
        raise AssertionError(f'{folder}: comparison family changed')
    if reduced and (r['parameters']['reduced_only'] is not True or r['stage_scope']['deviation_candidate_class']!='three_frozen_strategies'):
        raise AssertionError(f'{folder}: map is not the prescribed reduced game')
    if r.get('global_nash_proven') is not False or r.get('population_best_responses_proven') is not False:
        raise AssertionError(f'{folder}: unsupported equilibrium certificate')
    expected_contexts={(o,(a,b),player) for o in r['selected'] for a in FAMILIES for b in FAMILIES for player in (0,1)}
    counts={}
    for deviation in r['deviations']:
        context=(deviation['objective'],tuple(deviation['current_families']),deviation['player'])
        counts[context]=counts.get(context,0)+1
    if set(counts)!=expected_contexts or any(n!=3 for n in counts.values()):
        raise AssertionError(f'{folder}: incomplete unilateral deviation set')
    for name,digest in r['artifact_sha256'].items():
        if sha(folder/name)!=digest:
            raise AssertionError(f'{folder}: duel hash {name}')
    with np.load(folder/'final-payoffs.npz',allow_pickle=False) as n:
        idx={tuple(map(int,x)):i for i,x in enumerate(n['profile_rule_ids'])}
        m={str(k):i for i,k in enumerate(n['metrics'])}
        data=n['payoffs']
        if (not np.isfinite(data).all() or data.ndim!=4 or data.shape[2:]!=(2,3)
                or data.shape[1]!=r['parameters']['final_paths'] or len(idx)!=len(data)):
            raise AssertionError('Nonfinite duel payoffs')
        if np.any((data[...,m['race_win']]<0)|(data[...,m['race_win']]>1)) or np.any((data[...,m['catastrophe']]<0)|(data[...,m['catastrophe']]>1)):
            raise AssertionError('Duel probability outside [0,1]')
        def u(pair,player,objective):
            a=data[idx[tuple(pair)],:,player,m[{'gdp':'gdp','p5':'gdp','race':'race_win','catastrophe':'catastrophe'}[objective]]]
            return -a if objective=='catastrophe' else a
        def utility(a,o): return np.quantile(a,.05) if o=='p5' else a.mean()
        for o,mat in r['matrices'].items():
            ids=[r['selected'][o][f]['id'] for f in ('D','T','H')]
            if mat['row_strategy']!=list(FAMILIES) or mat['column_strategy']!=list(FAMILIES):
                raise AssertionError('Duel matrix family order changed')
            table=np.empty((3,3,2))
            for i,a in enumerate(ids):
                for j,b in enumerate(ids):
                    for player in (0,1):
                        value=utility(u((a,b),player,o),o)
                        table[i,j,player]=value
                        close(value,mat[f'player{player}_utility'][i][j],f'duel {o}/{i}/{j}/{player}')
            equilibria={}
            for i in range(3):
                for j in range(3):
                    regrets=[table[:,j,0].max()-table[i,j,0],table[i,:,1].max()-table[i,j,1]]
                    if max(regrets)<=r['parameters']['tie_tolerance']:equilibria[(i,j)]=regrets
            published={(e['row'],e['column']):e for e in mat['empirical_pure_nash']}
            if set(equilibria)!=set(published) or len(published)!=len(mat['empirical_pure_nash']):raise AssertionError(f'duel {o}: empirical Nash mismatch')
            for pair,regrets in equilibria.items():
                close(regrets,published[pair]['sample_regrets'],f'duel {o}/{pair}/regrets')
                if published[pair]['families']!=[FAMILIES[k] for k in pair]:raise AssertionError('Nash family labels')
        for d in r['deviations']:
            o=d['objective'];player=d['player']
            if d['current_profile']!=[r['selected'][o][f]['id'] for f in d['current_families']]:
                raise AssertionError('Duel deviation baseline is not the selected profile')
            if d['alternative_profile'][1-player]!=d['current_profile'][1-player]:
                raise AssertionError('A unilateral deviation changed the opponent')
            if d['alternative_rule']!=d['alternative_profile'][player] or d['no_change']!=(d['alternative_profile']==d['current_profile']):
                raise AssertionError('Duel alternative identity mismatch')
            if reduced and d['alternative_rule'] not in {r['selected'][o][f]['id'] for f in FAMILIES}:
                raise AssertionError('Reduced duel included an undeclared strategy')
            a=u(d['alternative_profile'],player,o);b=u(d['current_profile'],player,o)
            close(utility(a,o)-utility(b,o),d['pointwise']['estimate'],f'duel deviation {o}/{player}')
            for kind,family in (('pointwise',1),('familywise',r['family_size'])):
                expected=audit_duel_interval(a,b,o,d[kind],family,r['parameters']['bootstrap'],
                    d['alternative_profile']==d['current_profile'],f'{folder.name}/{o}/{player}/{kind}')
                if d[kind+'_profitable']!=expected:raise AssertionError('Profitable deviation label mismatch')
        for kind in ('pointwise','familywise'):
            if sum(d[kind+'_profitable'] for d in r['deviations'])!=r[kind+'_profitable_deviations']:
                raise AssertionError('Profitable deviation count mismatch')
        tail=r['p5_reporting']
        close(tail['expected_tail_observations'],.05*data.shape[1],'duel P5 expected tail')
        if tail['exploratory_by_path_count']!=(.05*data.shape[1]<20):raise AssertionError('P5 tail scope mismatch')
    return dict(case=folder.name,selection_case=case,paths=r['parameters']['final_paths'],
                profiles=len(data),deviations=len(r['deviations']),matrices=r['matrices'],
                pointwise_profitable=r['pointwise_profitable_deviations'],familywise_profitable=r['familywise_profitable_deviations'],
                config=r['config'],result_sha256=sha(folder/'result.json'))

def audit_duel(root):
    p=root/'duels-baseline'
    if not (p/'summary.json').exists():return False
    summary=read(p/'summary.json')
    if summary['completed_cases']!=1 or summary['planned_cases']!=1 or len(summary['cases'])!=1:
        raise AssertionError('Expected exactly one completed baseline duel')
    audit_duel_case(p/summary['cases'][0]['case'],root,summary['family_size'])
    return True

def audit_duel_map(root,expected_cases=144):
    folder=root/'duels-map';path=folder/'summary.json'
    if not path.exists():return dict(status='pending',completed=0,expected=expected_cases)
    raw=read(path);rows=raw['cases']
    if raw['planned_cases']!=expected_cases or raw['completed_cases']!=len(rows) or len({r['case'] for r in rows})!=len(rows):
        raise AssertionError('Invalid duel-map progress or duplicated cases')
    if raw['family_size']!=216*expected_cases:raise AssertionError('Wrong duel-map simultaneous family')
    known={p.parent.name for p in (root/'study/cases').glob('*/completed.json')}
    checked=[]
    for cached in rows:
        item=audit_duel_case(folder/cached['case'],root,raw['family_size'],reduced=True)
        if item['selection_case'] not in known:raise AssertionError('Duel lacks completed source selection')
        if cached['matrices']!=item['matrices'] or cached['config']!=item['config']:
            raise AssertionError('Duel-map cached matrix/config disagrees with raw case')
        for kind in ('pointwise','familywise'):
            if cached[kind+'_profitable_deviations']!=item[kind+'_profitable']:
                raise AssertionError('Duel-map cached deviation count mismatch')
        checked.append(item)
    selected={r['selection_case'] for r in checked}
    if len(selected)!=len(checked) or len(checked)>expected_cases:raise AssertionError('Duel map repeats a source scenario')
    if len(checked)==expected_cases and selected!=known:raise AssertionError('Full duel map omits a main-grid scenario')
    return dict(status='passed' if len(checked)==expected_cases else 'partial',completed=len(checked),expected=expected_cases,
                raw_profiles=sum(r['profiles'] for r in checked),audited_deviations=sum(r['deviations'] for r in checked),summary_sha256=sha(path),
                p5_scope='Point estimates, paired sample sizes, alpha, tail adequacy and significance flags reconciled; exploratory bootstrap bounds are hash-checked, not resampled.',
                cases=[{k:v for k,v in r.items() if k not in ('matrices','config')} for r in checked])

def audit_crossings(root):
    folder=root/'turn-crossings';path=folder/'summary.json'
    if not path.exists():return dict(status='pending')
    raw=read(path);selection_path=root/'study/cases/l0.25-b1-s0.15-h12/selection.json';selection=read(selection_path)
    if raw.get('schema')!='v10-course-crossings-v1' or raw.get('model')!='coalition':
        raise AssertionError('Crossings belong to another specification')
    if sha(selection_path)!=raw['frozen_selection_sha256']:
        raise AssertionError('Crossing frozen selection changed')
    if raw['runner_sha256']!=sha(REPO/'scripts/v10_turn_crossings.py'):
        raise AssertionError('Crossing runner receipt changed')
    if raw['rules']!={f:selection['selected']['gdp'][f]['rule'] for f in FAMILIES}:
        raise AssertionError('Crossing rules differ from selected GDP rules')
    if sorted(r['turns'] for r in raw['rows'])!=[5,10]:raise AssertionError('Incomplete course schedules')
    evidence=[]
    for row in raw['rows']:
        file=folder/row['raw_file']
        if file.parent.resolve()!=folder.resolve() or sha(file)!=row['sha256']:
            raise AssertionError('Crossing raw path/hash mismatch')
        manifest=row['manifest'];source_receipt(manifest['source_sha256'],'crossing')
        if manifest.get('version')!='v10-coalition':raise AssertionError('Crossing manifest model')
        expected_config=dict(selection['config'],forced_turns=row['turns'])
        if manifest['config']!=expected_config:raise AssertionError('Crossing intervention differs from specified schedule')
        with np.load(file,allow_pickle=False) as archive:
            annual=archive['annual'];fields={str(k):i for i,k in enumerate(archive['fields'])}
            final=archive['final'];metrics={str(k):i for i,k in enumerate(archive['metrics'])}
            if tuple(archive['families'].tolist())!=FAMILIES or annual.shape[:2]!=(3,raw['paths']):
                raise AssertionError('Crossing pairing/shape mismatch')
            if annual.shape[2]!=expected_config['years'] or not np.isfinite(annual).all() or not np.isfinite(final).all():
                raise AssertionError('Invalid annual crossing observations')
            if int(archive['seed'])!=(selection['seeds']['final']^0x5455524e) or int(archive['seed'])!=manifest['seed']:
                raise AssertionError('Crossing random tape changed')
            gdp=annual[...,fields['gdp']];course=annual[...,fields['course_change']]
            if not np.all(course==course[0,0]) or not np.isin(course,[0,1]).all():
                raise AssertionError('Course schedules differ between paired policies/paths')
            count=np.cumsum(course[0,0]).astype(int)
            if int(count[-1])!=row['turns']:raise AssertionError('Wrong number of forced turns')
            indices=[int(np.flatnonzero(count==k)[-1]) for k in range(row['turns']+1)]
            if len(row['boundaries'])!=len(indices) or row['simultaneous_family_size']!=34:
                raise AssertionError('Incomplete course boundaries/comparison family')
            close(gdp[:,:,-1],final[:,:,metrics['gdp']],'crossing actual terminal GDP')
            derived={label:[] for label in ('T-D','T-H')}
            for k,(year,boundary) in enumerate(zip(indices,row['boundaries'])):
                if boundary['turn']!=k or boundary['year']!=year+1:raise AssertionError('Course boundary year mismatch')
                for i,family in enumerate(FAMILIES):close(gdp[i,:,year].mean(),boundary['mean_gdp'][family],'crossing mean GDP')
                for label,other in (('T-D',0),('T-H',2)):
                    a,b=gdp[1,:,year],gdp[other,:,year];difference=a-b
                    comparison=boundary['comparisons'][label]
                    for kind,family in (('pointwise',1),('simultaneous',34)):
                        interval=comparison[kind]
                        if interval['family_size']!=family:raise AssertionError('Crossing CI family mismatch')
                        close(interval['effective_alpha'],.05/family,'crossing alpha')
                        t_interval(difference,interval,f'crossing {row["turns"]}/{k}/{label}/{kind}')
                    close(a.mean()/b.mean()-1,comparison['relative_difference'],'crossing relative difference')
                    derived[label].append((k,year+1,comparison['simultaneous']))
            for label,values in derived.items():
                first=next((v for v in values if v[2]['upper']<0),None)
                earlier=bool(first and any(v[0]<first[0] and v[2]['lower']>0 for v in values))
                expected=dict(first_confirmed_loss_turn=first[0] if first else None,
                    first_confirmed_loss_year=first[1] if first else None,confirmed_earlier_advantage=earlier,
                    interpretation='confirmed reversal within this schedule' if earlier else
                    'loss observed without a confirmed earlier advantage' if first else
                    'no statistically confirmed loss in this schedule')
                if row['first_losses'][label]!=expected:raise AssertionError('First loss incorrectly classified as a reversal')
                evidence.append(dict(turns=row['turns'],comparison=label,**expected))
    return dict(status='passed',paths=raw['paths'],simultaneous_comparisons=34,summary_sha256=sha(path),first_losses=evidence)

def audit_numerics_g5(root):
    folder=root/'numerics-g5';path=folder/'report.json'
    if not path.exists():return dict(status='pending')
    report=read(path);gates=report.get('gates',{})
    if report.get('passed') is not True or report.get('verdict')!='passed' or not gates or not all(v is True for v in gates.values()) or report.get('failed_gates'):
        raise AssertionError('Five-group numerical comparison did not pass')
    design=report['design']
    if design['groups']!=5 or design['paths']<32 or design['years']<60 or set(design['horizons'])!={6,12,24} or len(design['profiles'])!=6:
        raise AssertionError('Five-group numerical design is incomplete')
    source_receipt(design['source_sha256'],'NumPy five groups')
    if design['checker_sha256']!=sha(REPO/'scripts/check_v10_coalition_numerics.py'):
        raise AssertionError('Numerical checker source changed')
    paths=[];metadata=[]
    for label in ('a','b'):
        file=folder/Path(report['artifacts'][label]).name
        if sha(file)!=report['artifacts'][label+'_sha256']:raise AssertionError('NumPy worker artifact changed')
        with np.load(file,allow_pickle=False) as archive:meta=json.loads(str(archive['metadata_json'].item()))
        if meta['status']!='worker_completed' or meta['design']!=design or meta['source_sha256']!=design['source_sha256'] or meta['checker_sha256']!=design['checker_sha256']:
            raise AssertionError('NumPy worker/source design mismatch')
        if meta['runtime']!=report['runtime_'+label]:raise AssertionError('NumPy runtime receipt mismatch')
        paths.append(file);metadata.append(meta)
    versions=[m['runtime']['numpy'] for m in metadata]
    if sorted(versions)!=['1.26.4','2.2.6'] or versions!=report['actual_numpy'] or {m['workers'] for m in metadata}!={2,4}:
        raise AssertionError('Required distinct NumPy/worker configurations absent')
    checked=[]
    with np.load(paths[0],allow_pickle=False) as a,np.load(paths[1],allow_pickle=False) as b:
        keys_a={k for k in a.files if k.startswith('native_input__')}
        keys_b={k for k in b.files if k.startswith('native_input__')}
        if not keys_a or keys_a!=keys_b:raise AssertionError('NumPy native input schemas differ')
        checks=[(k,False,1e-12,1e-14) for k in sorted(keys_a)]
        checks += [(kind+'_'+field,field in ('branches','controls','alignment','discrete_outcomes'),1e-10,1e-12)
                   for kind in ('native','frozen') for field in ('branches','controls','alignment','discrete_outcomes','outcomes','traces')]
        checks.append(('shock_values',True,0,0))
        for key,exact,rtol,atol in checks:
            left,right=a[key],b[key]
            if left.shape!=right.shape or left.dtype!=right.dtype or not np.isfinite(left).all() or not np.isfinite(right).all():
                raise AssertionError('NumPy array schema/finite mismatch: '+key)
            equal=np.array_equal(left,right) if exact or left.dtype.kind in 'biu' else np.allclose(left,right,rtol=rtol,atol=atol)
            if not equal:raise AssertionError('NumPy raw-array comparison failed: '+key)
            checked.append(key)
    return dict(status='passed',actual_numpy=versions,groups=5,arrays_recompared=len(checked),summary_sha256=sha(path))

def audit_bridge(root):
    path=root/'russia/regime-bridge.json'
    if not path.exists():return dict(status='pending')
    raw=read(path)
    if raw.get('bridge_source_sha256')!=sha(REPO/'scripts/v10_russia_regime_bridge.py'):
        raise AssertionError('Execution bridge runner receipt changed')
    if raw.get('satellite_country_source_indices')!=[1,2,0] or raw.get('source_focal_country')!=0:
        raise AssertionError('Execution bridge assigned the selected rule to the wrong role')
    expected={(h,f) for h in (6,12,24) for f in FAMILIES}
    sources=raw['source_traces']
    if len(sources)!=9 or {(s['horizon'],s['regime']) for s in sources}!=expected:
        raise AssertionError('Execution bridge is missing source traces')
    traces={}
    for source in sources:
        key=(source['horizon'],source['regime'])
        file=root/f'study/cases/l0.25-b1-s0.15-h{key[0]}/trace-{key[1]}.npz'
        if sha(file)!=source['sha256']:raise AssertionError('Execution source trace hash mismatch')
        with np.load(file,allow_pickle=False) as archive:
            trace=archive['trace'];names=archive['trace_fields'].tolist()
            if trace.ndim==5 and trace.shape[0]==1:trace=trace[0]
            if trace.ndim!=4 or trace.shape[2:]!=(3,len(names)) or len(set(names))!=len(names) or not np.isfinite(trace).all():
                raise AssertionError('Invalid execution trace schema')
            if names!=source['fields'] or not {'support_threshold','coalition_mask','W_annual','current_actual','current_plan'}<=set(names):
                raise AssertionError('Execution bridge mixes model specifications')
            if list(trace.shape[:-1])!=source['shape']:raise AssertionError('Execution bridge shape receipt mismatch')
            fields={v:i for i,v in enumerate(names)}
            actual=trace[...,fields['current_actual']];plan=trace[...,fields['current_plan']]
            w=trace[...,fields['W_annual']]
            if np.any(actual<0) or np.any(plan<0) or np.any((w<0)|(w>1)):
                raise AssertionError('Invalid execution denominator data')
            expected_w=np.divide(np.minimum(actual,plan),plan,out=np.zeros_like(plan),where=plan>0)
            close(w,expected_w,'bridge W denominator')
            if source['verified_denominator'] is not True:raise AssertionError('Execution denominator claim absent')
            total=plan.sum(axis=1)
            macro=np.divide(np.minimum(actual,plan).sum(axis=1),total,out=np.zeros_like(total),where=total>0)
            seed=int(archive['political_seed']);objective=str(archive['objective'].item())
            if source['political_seed']!=seed or source['objective']!=objective:
                raise AssertionError('Execution trace seed/objective mismatch')
            traces[key]=dict(seed=seed,shape=list(w.shape),n=len(w),
                macro=macro[:,[1,2,0]].mean(axis=0),annual=w[:,:,[1,2,0]].mean(axis=(0,1)))
    rows=raw['rows'];wanted={(h,f,focus) for h,f in expected for focus in (False,True)}
    by_key={(r['horizon'],r['regime'],r['focus']):r for r in rows}
    if len(rows)!=18 or set(by_key)!=wanted:raise AssertionError('Incomplete bridge outcomes')
    for (h,f,focus),row in by_key.items():
        source=traces[(h,f)];n=row['n'];wins=row['wins']
        if n!=source['n'] or not 0<=wins<=n or min(row['ties'],row['unattained'])<0 or wins+row['ties']+row['unattained']>n:
            raise AssertionError('Bridge outcome counts inconsistent')
        probability=wins/n;z=norm.ppf(.975);center=(probability+z*z/(2*n))/(1+z*z/n)
        radius=z*np.sqrt(probability*(1-probability)/n+z*z/(4*n*n))/(1+z*z/n)
        close(probability,row['probability'],'bridge win fraction')
        close([max(0.,center-radius),min(1.,center+radius)],row['ci95'],'bridge Wilson interval')
        close(source['macro'],row['original_macro_W_mean'],'bridge source macro W')
        close(source['annual'],row['annual_W_arithmetic_mean'],'bridge source annual W')
        satellite=np.asarray(row['satellite_capacity_weighted_W_mean'])
        if satellite.shape!=(3,) or not np.isfinite(satellite).all() or np.any((satellite<0)|(satellite>1)):
            raise AssertionError('Bridge satellite W outside its declared range')
    comparisons=raw['regime_comparisons']
    seen=set()
    for row in comparisons:
        h=row['horizon'];a=row['first'];b=row['second'];focus=row['focus']
        label=(h,tuple(sorted((a,b))),focus)
        if a==b or a not in FAMILIES or b not in FAMILIES or label in seen:raise AssertionError('Duplicate/invalid bridge contrast')
        seen.add(label)
        difference=by_key[(h,a,focus)]['probability']-by_key[(h,b,focus)]['probability']
        close(difference,row['delta_probability'],'bridge probability contrast')
        left,right=traces[(h,a)],traces[(h,b)]
        paired=left['seed']==right['seed'] and left['shape']==right['shape']
        if row['paired']!=paired:raise AssertionError('Bridge paired precision claim incorrect')
        if paired:
            n=left['n'];width=math.sqrt(2*math.log(40.)/n)
            if row['n_paired']!=n:raise AssertionError('Bridge paired sample size')
            close([max(-1.,difference-width),min(1.,difference+width)],row['paired_ci95_hoeffding'],'bridge bounded interval')
        elif row['paired_ci95_hoeffding'] is not None:raise AssertionError('Unverified bridge pairing has an interval')
    if len(seen)!=18:raise AssertionError('Incomplete bridge regime contrasts')
    return dict(status='passed',source_traces=9,outcomes=18,paired_contrasts=len(seen),summary_sha256=sha(path),
                scope='Source hashes, annual execution/denominators, role mapping, outcome-count intervals and paired contrast consistency. Satellite investment paths are not regenerated.')

def audit_legacy_adapter(root):
    """Check the existing compatibility summary and exact adapter stdout receipt.

    Historical source roots can differ from this checkout. Matching their
    recorded files to their own archive is the relevant provenance check.
    The adapter never runs the coalition kernel, so this is routing only.
    """
    folder=root/'legacy-control';path=folder/'summary.json';receipt=folder/'adapter.json'
    if not path.exists():return dict(status='pending',completed=0,expected=3)
    raw=read(path);rows=raw['results']
    expected={f'n3-h{h}-cost0' for h in (6,12,24)}
    ids=[row['case']['id'] for row in rows]
    if len(set(ids))!=len(ids) or not set(ids)<=expected:
        raise AssertionError('Legacy replay has duplicate or unexpected cases')
    if 'not a reduction proof' not in raw.get('notice','').lower():
        raise AssertionError('Legacy replay scope must exclude a reduction proof')
    required=('manifest.json','policy_space.npz','training-selections.json',
              'heldout-indices.json','heldout-selected.npy')
    sources={};array_checks=0
    for row in rows:
        case=row['case'];archive=Path(case['directory']);historical=Path(row['source_root']).resolve()
        if read(folder/(case['id']+'.json'))!=row:
            raise AssertionError('Legacy case file and summary disagree')
        if set(row['inputs_sha256'])!=set(required):
            raise AssertionError('Legacy input receipt is incomplete')
        for name in required:
            if sha(archive/name)!=row['inputs_sha256'][name]:
                raise AssertionError('Legacy archived input hash changed: '+name)
        manifest=read(archive/'manifest.json')
        if (manifest['version']!='v9' or manifest['kind']!='coordination'
                or len(manifest['countries'])!=3 or manifest['forecast_horizon'] not in (6,12,24)
                or manifest['rule_cost']!=0 or manifest['valuation']!='macro'
                or manifest['rule_class']!='project' or manifest['finance']!='fixed'):
            raise AssertionError('Legacy replay uses the wrong historical specification')
        horizon=int(manifest['forecast_horizon'])
        if (case['id']!=f'n3-h{horizon}-cost0' or case['countries']!=3 or case['horizon']!=horizon
                or case['manifest_sha256']!=sha(archive/'manifest.json')):
            raise AssertionError('Legacy case metadata differs from its archive')
        if row.get('source_unchanged_during_replay') is not True or row.get('archive_source_mismatches')!=[]:
            raise AssertionError('Legacy replay did not preserve the archived source')
        hashes=row['source_sha256']
        if 'solvers/project_country.py' not in hashes or not any(p.startswith('versions/v9/') for p in hashes):
            raise AssertionError('Legacy source receipt is incomplete')
        if historical in sources:
            if hashes!=sources[historical]:raise AssertionError('Legacy source receipts changed between cases')
        else:
            files=set()
            for sub in ('solvers','versions/v6','versions/v7','versions/v8','versions/v9'):
                for suffix in ('*.py','*.cpp','*.hpp'):files.update((historical/sub).rglob(suffix))
            files.update(historical/name for name in ('requirements.txt','requirements-solver.txt') if (historical/name).is_file())
            actual={str(p.relative_to(historical)):sha(p) for p in sorted(files)}
            if actual!=hashes:raise AssertionError('Legacy historical source hash mismatch')
            sources[historical]=hashes
        archived_hashes=manifest.get('source_sha256',{})
        if not archived_hashes or any(hashes.get(name)!=value for name,value in archived_hashes.items()):
            raise AssertionError('Legacy source differs from the original archive provenance')
        if row.get('verdict')!='bitwise_match' or row.get('v10_reduction_proven') is not False or row.get('optimality_rechecked') is not False:
            raise AssertionError('Legacy verdict is not a scoped bitwise routing replay')
        count=int(manifest['heldout_paths']);metrics=manifest['metrics']
        if (row.get('full_replay') is not True or row['original_paths']!=count or row['replayed_paths']!=count
                or row['seed']!=manifest['heldout_seed'] or len(metrics)!=27 or row['criterion']!='sum_final_gdp'):
            raise AssertionError('Legacy replay does not cover all historical paths and metrics')
        check=row['all_27_metrics'];shape=[2,count,3,27]
        if (check.get('bitwise_equal') is not True or check.get('numeric_equal') is not True
                or check['shape']!=shape or check['values']!=math.prod(shape)
                or check['max_absolute_difference']!=0 or check['different_values']!=0):
            raise AssertionError('Legacy bitwise receipt contradicts its metric comparison')
        index=read(archive/'heldout-indices.json')
        selection=read(archive/'training-selections.json')['sum_final_gdp']
        if (index.get('selection_frozen') is not True or index['paths']!=count or index['seed']!=row['seed']
                or row['candidate']['index']!=selection['best_index'] or row['baseline']['index']!=selection['static_index']):
            raise AssertionError('Legacy replay changed the frozen historical selection')
        for key in ('archive_full_comparison','archive_prefix_comparison','replayed_comparison'):
            if row[key]['paths']!=count:raise AssertionError('Legacy comparison is a partial replay')
        if row['archive_full_comparison']!=row['archive_prefix_comparison'] or row['archive_full_comparison']!=row['replayed_comparison']:
            raise AssertionError('Legacy full-path bitwise comparison summaries disagree')
        saved=row.get('replayed_array')
        if saved:
            replay_path=Path(saved['path'])
            if sha(replay_path)!=saved['sha256']:raise AssertionError('Legacy replayed array hash mismatch')
            replay=np.load(replay_path,allow_pickle=False)
            old=np.load(archive/'heldout-selected.npy',mmap_mode='r',allow_pickle=False)
            chosen=[index['indices'].index(row[which]['index']) for which in ('candidate','baseline')]
            selected=np.stack([old[i] for i in chosen])
            if replay.dtype!=selected.dtype or replay.shape!=selected.shape or replay.tobytes()!=selected.tobytes():
                raise AssertionError('Legacy saved arrays are not bitwise equal')
            array_checks+=1
    adapter=read(receipt) if receipt.exists() else None
    if adapter is not None:
        switches=adapter['switches']
        wanted=dict(leader=False,beta=0.,purges=False,sigma=0.,turnover=False,automatic_return=True)
        if set(switches)!=set(wanted) or switches!=wanted:
            raise AssertionError('Legacy adapter did not disable all new political mechanisms')
        if any(type(switches[name]) is not bool for name in ('leader','purges','turnover','automatic_return')) or any(
                isinstance(switches[name],bool) for name in ('beta','sigma')):
            raise AssertionError('Legacy adapter switch types differ from the documented route')
        scope=adapter.get('scope','').lower()
        if (adapter.get('adapter')!='v10_coalition_disabled_leader' or adapter.get('algebraic_reduction_proven') is not False
                or 'routing compatibility' not in scope or 'not algebraic reduction' not in scope):
            raise AssertionError('Legacy adapter receipt overstates the routing scope')
    return dict(status='passed' if set(ids)==expected and adapter is not None else 'partial',
                completed=len(rows),expected=3,bitwise_receipts=len(rows),replayed_arrays_rechecked=array_checks,
                historical_source_roots=[str(p) for p in sources],summary_sha256=sha(path),
                adapter_receipt_sha256=sha(receipt) if adapter is not None else None,
                audited_adapter_sha256=sha(REPO/'versions/v10_coalition/legacy_adapter.py'),
                algebraic_reduction_proven=False,
                scope='Routing compatibility only. Check full historical bitwise receipts, archived inputs and unchanged historical sources; independently compare replay arrays only when saved. The adapter implementation hash is observed at audit time, not an execution attestation.')

def audit_groups(root):
    folder=root/'group-robustness'
    if not (folder/'completed.json').exists():
        return False
    r=read(folder/'result.json')
    marker=read(folder/'completed.json')
    if sha(folder/'result.json')!=marker['result_sha256']:
        raise AssertionError('Group result hash')
    for count,row in r['groups'].items():
        raw=folder/f'paths-g{count}.npz'
        if sha(raw)!=row['raw_sha256']:
            raise AssertionError('Group paths hash')
        with np.load(raw,allow_pickle=False) as n:
            vals=n['values'];metrics={str(k):i for i,k in enumerate(n['metrics'])}
            close(n['ids'],r['selected_ids'],'fixed group rule IDs')
            if not np.isfinite(vals).all() or vals.shape[1]!=r['paths']:
                raise AssertionError('Invalid group sample')
            g=vals[:,:,metrics['gdp']]
            for i,f in enumerate(('D','T','H')):
                close(g[i].mean(),row['regimes'][f]['mean_gdp'],f'groups {count}/{f}/GDP')
            for i,f in enumerate(('D','T')):
                t_interval(g[2]-g[i],row['H_minus'][f],f'groups {count}/{f}/contrast')
    return True

def audit_support(root,snapshot=None):
    study=root/'study'
    if snapshot:
        support=snapshot['supporting']
        ablations=[audit_study(study/'ablations'/x['id']) for x in support['ablations']]
    else:
        ablations=[audit_study(p.parent) for p in sorted((study/'ablations').glob('*/completed.json'))]
    fixed=read(study/'fixed-turns.json') if (study/'fixed-turns.json').exists() else None
    if fixed:
        for turns in (5,10):
            rows={x['family']:x for x in fixed['rows'] if 'family' in x and x['turns']==turns}
            for f,r in rows.items():
                close(r['annual']['gdp'][-1],r['mean_gdp'],f'turn {turns}/{f}/last GDP')
                assert len(r['per_turn'])==turns+1
                assert all(0<=x['W']<=1+1e-10 for x in r['per_turn'])
            for r in fixed['rows']:
                if r.get('turns')==turns and 'comparison' in r:
                    other=r['comparison'].split('-')[1]
                    close(rows['H']['mean_gdp']-rows[other]['mean_gdp'],r['gdp']['estimate'],f'turn {turns}/{other}')
    purge=read(study/'purge-costs.json') if (study/'purge-costs.json').exists() else None
    if purge:
        assert len(purge['rows'])==27
        assert len({(x['m'],x['chi'],x['xi']) for x in purge['rows']})==27
        for r in purge['rows']:
            close(r['with_purge']['mean_gdp']-r['without_purge']['mean_gdp'],r['paired_gdp']['estimate'],'purge delta')
    return dict(ablations=ablations, fixed_turns_summary_checked=bool(fixed), purge_summary_checked=bool(purge),
                limitation='Fixed-turn and purge aggregates checked for internal consistency; raw paths for these two experiments are not retained by their runner.')

def reconcile_snapshot_supplements(snapshot, checks):
    if snapshot is None:return None
    entries={
        'duel_map':snapshot.get('duel_map'),
        'turn_crossings':snapshot.get('supporting',{}).get('turn_crossings'),
        'numerics_g5':snapshot.get('numerics',{}).get('5'),
        'execution_bridge':snapshot.get('execution_bridge'),
    }
    present=[]
    for key,published in entries.items():
        actual=checks[key]
        available=bool(published) and published.get('available',True)
        present.append(available)
        if not available:continue
        if actual['status']=='pending' or published.get('sha256')!=actual['summary_sha256']:
            raise AssertionError('Published supporting artifact is stale: '+key)
        if key=='duel_map' and (published['completed']!=actual['completed'] or published['expected']!=actual['expected']):
            raise AssertionError('Published duel-map progress differs from audited arrays')
        if key=='numerics_g5' and published.get('passed') is not True:
            raise AssertionError('Published numerical verdict differs from saved arrays')
    return all(present)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path('benchmarks/v10-coalition'))
    parser.add_argument('--out',type=Path,default=Path('out/coalition-results-audit.json'))
    parser.add_argument('--snapshot',type=Path,help='Audit exactly the published completed cells')
    parser.add_argument('--require-supplements',action='store_true',
                        help='Final gate: require all 144 reduced duels, crossing arrays, g5 NumPy, bridge and three legacy adapter replays; with --snapshot require publication of the four coalition supplements')
    args=parser.parse_args()
    results={}
    snapshot=read(args.snapshot) if args.snapshot else None
    for name,fn in [('study',audit_study),('countries',audit_country)]:
        if snapshot:
            ids=[c['id'] for c in snapshot['cells']] if name=='study' else [c['case']['id'] for c in snapshot['countries']['cases']]
            results[name]=[fn(args.root/name/'cases'/case) for case in sorted(ids)]
        else:
            results[name]=[fn(p.parent) for p in sorted((args.root/name/'cases').glob('*/completed.json'))]
    g5 = snapshot.get('group_robustness', {}).get('reoptimized') if snapshot and snapshot.get('group_robustness') else None
    g5_markers = sorted((args.root/'study-g5'/'cases').glob('*/completed.json'))
    g5_results = [audit_study(args.root/'study-g5'/'cases'/g5['id'])] if g5 else ([audit_study(p.parent) for p in g5_markers] if not snapshot else [])
    results['study_g5'] = g5_results
    supplements=dict(duel_map=audit_duel_map(args.root),turn_crossings=audit_crossings(args.root),
                     numerics_g5=audit_numerics_g5(args.root),execution_bridge=audit_bridge(args.root),
                     legacy_adapter=audit_legacy_adapter(args.root))
    supplements_complete=all(row['status']=='passed' for row in supplements.values())
    published_complete=reconcile_snapshot_supplements(snapshot,supplements)
    final_gate=supplements_complete and (snapshot is None or published_complete)
    summary=dict(passed=True,g5_reoptimized_passed=bool(g5_results),duel_passed=audit_duel(args.root),group_passed=audit_groups(args.root),support=audit_support(args.root,snapshot),study_cases=len(results['study']),country_cases=len(results['countries']),
                 audited=results,supplements=supplements,supplements_complete=supplements_complete,
                 published_supplements_complete=published_complete,
                 scope='Completed markers only. Recompute final means, paired mean/bounded intervals, empirical Nash labels, course-boundary classifications and file hashes; no global-optimality claim. P5 bootstrap bounds are hash-checked with independent point-estimate/tail-scope checks, not resampled.')
    if args.require_supplements and not final_gate:summary['passed']=False
    args.out.parent.mkdir(parents=True,exist_ok=True)
    tmp=args.out.with_suffix('.tmp');tmp.write_text(json.dumps(summary,indent=2)+'\n');tmp.replace(args.out)
    compact={k:v for k,v in summary.items() if k not in ('audited','supplements')}
    compact['supplements']={key:{k:v for k,v in row.items() if k not in ('cases','first_losses')} for key,row in supplements.items()}
    print(json.dumps(compact))
    if args.require_supplements and not final_gate:raise SystemExit(1)

if __name__=='__main__':main()
