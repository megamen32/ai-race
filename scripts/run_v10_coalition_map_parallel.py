#!/usr/bin/env python3
"""Schedule independent cells; all numerical protocols remain in run_v10_coalition_study."""
from __future__ import annotations
import argparse
from concurrent.futures import ProcessPoolExecutor,as_completed
from dataclasses import replace
import itertools
import json
import multiprocessing
from pathlib import Path
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.run_v10_coalition_study import Config,run_case,case_id,atomic


def one(job):
    out,config,kw=job
    result=run_case(Path(out),config,**kw)
    return result['case']


def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=Path('benchmarks/v10-coalition/study'))
    p.add_argument('--groups',type=int,choices=(3,5),default=3)
    p.add_argument('--jobs',type=int,default=4);p.add_argument('--workers',type=int,default=12)
    p.add_argument('--search-paths',type=int,default=8);p.add_argument('--validation-paths',type=int,default=64)
    p.add_argument('--final-paths',type=int,default=512);p.add_argument('--initial-limit',type=int,default=32)
    p.add_argument('--trace-paths',type=int,default=256);a=p.parse_args()
    base=Config(symmetric_countries=True,groups=a.groups)
    if not (a.out/'cases'/case_id(base)/'completed.json').exists():raise RuntimeError('Complete the exhaustive baseline first')
    cases=[replace(base,course_rate=l,beta=b,sigma=s,horizon=h)
           for l,b,s,h in itertools.product((0.,.1,.25,.5),(0.,.5,1.,2.),(0.,.15,.4),(6,12,24))]
    jobs=[]
    for cfg in cases:
        if cfg==base:continue
        trace=a.trace_paths if cfg.course_rate==.25 and cfg.beta==1 and cfg.sigma==.15 else 0
        jobs.append((str(a.out/'cases'/case_id(cfg)),cfg,dict(search_paths=a.search_paths,
            validation_paths=a.validation_paths,final_paths=a.final_paths,workers=a.workers,
            initial_limit=a.initial_limit,refinement_rounds=1,grid_size=len(cases),trace_paths=trace)))
    atomic(a.out/'scheduler.json',dict(jobs=a.jobs,threads_per_job=a.workers,cells=len(cases),
        protocol='Same fixed search/validation/final protocol as sequential runner; one writer per cell'))
    complete=1
    with ProcessPoolExecutor(max_workers=a.jobs,mp_context=multiprocessing.get_context('spawn')) as pool:
        futures=[pool.submit(one,job) for job in jobs]
        for future in as_completed(futures):
            name=future.result();complete+=1
            atomic(a.out/'parallel-progress.json',dict(completed=complete,total=len(cases),last=name))
            print(json.dumps({'completed':complete,'total':len(cases),'last':name}),flush=True)
    # Original runner verifies matching protocols and builds the common report.
    subprocess.run([sys.executable,'scripts/run_v10_coalition_study.py','--mode','map','--out',str(a.out),
        '--groups',str(a.groups),'--workers',str(a.workers),'--search-paths',str(a.search_paths),'--validation-paths',str(a.validation_paths),
        '--final-paths',str(a.final_paths),'--initial-limit',str(a.initial_limit),'--trace-paths',str(a.trace_paths)],check=True)


if __name__=='__main__':main()
