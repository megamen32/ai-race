#!/usr/bin/env python3
"""Independent reconciliation of completed coalition summaries with raw arrays."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
from scipy.stats import t, norm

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
    close([mean, mean-radius, mean+radius], [interval['estimate'], interval['lower'], interval['upper']], label)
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

def audit_duel(root):
    p=root/'duels-baseline'
    if not (p/'summary.json').exists():
        return False
    s=read(p/'summary.json')
    folder=p/s['cases'][0]['case']
    r=read(folder/'result.json')
    for name,digest in r['artifact_sha256'].items():
        if sha(folder/name)!=digest:
            raise AssertionError(f'Duel hash: {name}')
    with np.load(folder/'final-payoffs.npz',allow_pickle=False) as n:
        idx={tuple(map(int,x)):i for i,x in enumerate(n['profile_rule_ids'])}
        m={str(k):i for i,k in enumerate(n['metrics'])}
        data=n['payoffs']
        if not np.isfinite(data).all():
            raise AssertionError('Nonfinite duel payoffs')
        def u(pair,player,objective):
            a=data[idx[tuple(pair)],:,player,m[{'gdp':'gdp','p5':'gdp','race':'race_win','catastrophe':'catastrophe'}[objective]]]
            return -a if objective=='catastrophe' else a
        def utility(a,o): return np.quantile(a,.05) if o=='p5' else a.mean()
        for o,mat in r['matrices'].items():
            ids=[r['selected'][o][f]['id'] for f in ('D','T','H')]
            for i,a in enumerate(ids):
                for j,b in enumerate(ids):
                    for player in (0,1):
                        close(utility(u((a,b),player,o),o),mat[f'player{player}_utility'][i][j],f'duel {o}/{i}/{j}/{player}')
        for d in r['deviations']:
            o=d['objective'];player=d['player']
            a=u(d['alternative_profile'],player,o);b=u(d['current_profile'],player,o)
            close(utility(a,o)-utility(b,o),d['pointwise']['estimate'],f'duel deviation {o}/{player}')
    return True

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

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path('benchmarks/v10-coalition'))
    parser.add_argument('--out',type=Path,default=Path('out/coalition-results-audit.json'))
    parser.add_argument('--snapshot',type=Path,help='Audit exactly the published completed cells')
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
    summary=dict(passed=True,g5_reoptimized_passed=bool(g5_results),duel_passed=audit_duel(args.root),group_passed=audit_groups(args.root),support=audit_support(args.root,snapshot),study_cases=len(results['study']),country_cases=len(results['countries']),
                 audited=results,scope='Completed markers only. Recompute final means, paired intervals, and file hashes; no global-optimality claim.')
    args.out.parent.mkdir(parents=True,exist_ok=True)
    tmp=args.out.with_suffix('.tmp');tmp.write_text(json.dumps(summary,indent=2)+'\n');tmp.replace(args.out)
    print(json.dumps({k:v for k,v in summary.items() if k!='audited'}))

if __name__=='__main__':main()
