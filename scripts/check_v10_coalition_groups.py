#!/usr/bin/env python3
"""Independent holdout for fixed baseline rules under three and five groups.

This is a robustness test of the selected rules, not a new optimum search.
"""
import argparse
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from versions.v10_coalition.engine import Config, Evaluator, METRICS
from versions.v10_coalition.politics import catalog
from scripts.run_v10_coalition_study import REFERENCE, profile_summary
from versions.v10.statistics_v10 import paired_mean_ci

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--selection',type=Path,default=Path('benchmarks/v10-coalition/study/cases/l0.25-b1-s0.15-h12/result.json'))
    parser.add_argument('--out',type=Path,default=Path('benchmarks/v10-coalition/group-robustness'))
    parser.add_argument('--paths',type=int,default=1024)
    parser.add_argument('--workers',type=int,default=3)
    parser.add_argument('--seed',type=int,default=2026121207)
    a=parser.parse_args()
    base=json.loads(a.selection.read_text())
    ids=[base['objectives']['gdp']['regimes'][f]['id'] for f in ('D','T','H')]
    rules=catalog()
    config=Config(**base['config'])
    result=dict(scope='fixed_rule_holdout_not_five_group_search',seed=a.seed,paths=a.paths,
                baseline_sha256=sha(a.selection),selected_ids=ids,groups={})
    a.out.mkdir(parents=True,exist_ok=True)
    for count in (3,5):
        e=Evaluator(replace(config,groups=count),paths=a.paths,seed=a.seed,workers=a.workers)
        raw=e.evaluate([[rules[i],REFERENCE,REFERENCE] for i in ids])[:,:,0,:]
        p=a.out/f'paths-g{count}.npz'
        np.savez_compressed(p,ids=ids,values=raw,metrics=METRICS)
        rows={f:profile_summary(raw[i],e.country[0,0]) for i,f in enumerate(('D','T','H'))}
        g=METRICS.index('gdp')
        result['groups'][str(count)]=dict(regimes=rows,manifest=e.manifest(),
              H_minus={f:paired_mean_ci(raw[2,:,g],raw[i,:,g],family_size=4) for i,f in enumerate(('D','T'))},
              raw_sha256=sha(p))
        tmp=a.out/'result.json.tmp'
        tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n');tmp.replace(a.out/'result.json')
        print(json.dumps({'completed_groups':count,'paths':a.paths}),flush=True)
    (a.out/'completed.json').write_text(json.dumps(dict(status='completed',result_sha256=sha(a.out/'result.json')),indent=2)+'\n')
if __name__=='__main__':main()
