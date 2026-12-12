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
    summary=dict(passed=True,study_cases=len(results['study']),country_cases=len(results['countries']),
                 audited=results,scope='Completed markers only. Recompute final means, paired intervals, and file hashes; no global-optimality claim.')
    args.out.parent.mkdir(parents=True,exist_ok=True)
    tmp=args.out.with_suffix('.tmp');tmp.write_text(json.dumps(summary,indent=2)+'\n');tmp.replace(args.out)
    print(json.dumps({k:v for k,v in summary.items() if k!='audited'}))

if __name__=='__main__':main()
