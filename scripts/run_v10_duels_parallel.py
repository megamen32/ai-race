#!/usr/bin/env python3
"""Run reduced-game audits as frozen selections become available.

One worker owns each output case; the coordinator alone writes the summary.
The declared 144-cell multiple-comparison family never depends on progress.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
import importlib
import json
import multiprocessing
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def run_one(job):
    model, selection, out, parameters, family_size = job
    name = 'scripts.run_v10_duels' if model=='initial' else 'scripts.run_v10_coalition_duels'
    module = importlib.import_module(name)
    args = argparse.Namespace(**parameters)
    selection = Path(selection)
    key = selection.parent.name + '-' + module.sha(selection)[:10]
    api = module.load_api(Path(__file__).resolve().parents[1])
    result = module.run_case(selection,Path(out)/key,args,api,family_size)
    return dict(case=key,selection=str(selection),config=result['config'],
                matrices=result['matrices'],elapsed_seconds=result['elapsed_seconds'],
                stage_scope=result['stage_scope'],p5_reporting=result['p5_reporting'],
                familywise_profitable_deviations=result['familywise_profitable_deviations'],
                pointwise_profitable_deviations=result['pointwise_profitable_deviations'],
                evaluated_profiles=result['evaluated_profiles'])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--selection-root',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--model',choices=('initial','coalition'),default='initial')
    p.add_argument('--expected-cases',type=int,default=144)
    p.add_argument('--jobs',type=int,default=2)
    p.add_argument('--workers',type=int,default=6)
    p.add_argument('--paths',type=int,default=256)
    p.add_argument('--deadline-seconds',type=float,default=14400)
    a=p.parse_args()
    if min(a.expected_cases,a.jobs,a.workers,a.paths)<1:p.error('Positive sizes required')
    module=importlib.import_module('scripts.run_v10_duels' if a.model=='initial' else 'scripts.run_v10_coalition_duels')
    parameters=dict(search_paths=8,validation_paths=16,final_paths=a.paths,top_k=3,
                    full_deviations=False,reduced_only=True,bootstrap=2000,workers=a.workers,
                    batch_size=64,tie_tolerance=1e-10,seed=20261212,resume=True)
    family_size=54*4*a.expected_cases
    a.out.mkdir(parents=True,exist_ok=True)
    submitted=set();pending={};summaries=[];start=time.monotonic()
    module.write_json(a.out/'scheduler.json',dict(model=a.model,parameters=parameters,
        expected_cases=a.expected_cases,jobs=a.jobs,threads_per_job=a.workers,
        family_size=family_size,scope='Reduced three-finalist game; no wider-theta search'))
    with ProcessPoolExecutor(max_workers=a.jobs,mp_context=multiprocessing.get_context('spawn')) as pool:
        while len(summaries)<a.expected_cases:
            if time.monotonic()-start>a.deadline_seconds:
                raise TimeoutError('Still waiting for all declared frozen selections; completed results are preserved')
            ready=sorted(x.parent/'selection.json' for x in a.selection_root.glob('*/completed.json'))
            for selection in ready:
                key=str(selection.resolve())
                if key not in submitted and len(pending)<a.jobs:
                    if len(submitted)>=a.expected_cases:raise ValueError('More cases than predeclared')
                    future=pool.submit(run_one,(a.model,key,str(a.out.resolve()),parameters,family_size))
                    pending[future]=key;submitted.add(key)
            if not pending:
                time.sleep(10);continue
            finished,_=wait(pending,timeout=10,return_when=FIRST_COMPLETED)
            for future in finished:
                summaries.append(future.result());del pending[future]
                module.write_json(a.out/'summary.json',dict(scope=module.SCOPE,family_size=family_size,
                    completed_cases=len(summaries),planned_cases=a.expected_cases,
                    cases=sorted(summaries,key=lambda r:r['case'])))
                print(json.dumps(dict(completed=len(summaries),planned=a.expected_cases)),flush=True)
    module.write_json(a.out/'completed.json',dict(status='completed',cases=len(summaries)))


if __name__=='__main__':main()
