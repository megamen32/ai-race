#!/usr/bin/env python3
"""Reoptimize two explicitly different closure assumptions without editing v10.

1. Sole leaders may resist planned elections and ordinary recalls.
2. The inherited additional exogenous approval gate is removed (alpha=1).
Variant sources and hashes are retained; the main production kernel is untouched.
"""
from __future__ import annotations
import argparse
import ctypes
from dataclasses import replace
import hashlib
from pathlib import Path
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import scripts.run_v10_study as study
from versions.v10.engine import Evaluator as Original,Config,ROOT


def variant_library():
    original=ROOT/'versions/v10/kernel.cpp';source=original.read_text()
    needle='int leader_before=s.leader;'
    if source.count(needle)!=1:raise RuntimeError('The declared turnover intervention needs review')
    replacement=needle+'''
   // Stress intervention: finite ordinary sole leadership is also contestable.
   if(r.leader&&!s.captured&&(election||recall)&&s.authority<=0){
    s.authority=1;s.holder=s.leader;s.expiry=t;
   }
'''
    source=source.replace(needle,replacement)
    source=source.replace('#include "../../solvers/project_kernel.cpp"',
                          '#include "'+str(ROOT/'solvers/project_kernel.cpp')+'"')
    digest=hashlib.sha256(source.encode()).hexdigest()
    folder=ROOT/'out/compiled';folder.mkdir(parents=True,exist_ok=True)
    cpp=folder/f'v10-contested-turnover-{digest[:16]}.cpp';binary=cpp.with_suffix('.so')
    cpp.write_text(source)
    if not binary.exists():subprocess.run(['g++','-O3','-std=c++17','-fPIC','-shared','-ffp-contract=off','-fopenmp',str(cpp),'-o',str(binary)],check=True)
    return binary,digest


def main():
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,default=Path('benchmarks/v10/assumption-stress'))
    p.add_argument('--workers',type=int,default=12);p.add_argument('--search-paths',type=int,default=8)
    p.add_argument('--validation-paths',type=int,default=64);p.add_argument('--final-paths',type=int,default=1024)
    p.add_argument('--variant',choices=('contested-turnover','no-extra-gate','both','all'),default='all');a=p.parse_args()
    binary,digest=variant_library();driver_hash=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    variants=('contested-turnover','no-extra-gate','both') if a.variant=='all' else (a.variant,)
    results=[]
    for label in variants:
        class StressEvaluator(Original):
            def __init__(self,*args,**kwargs):
                super().__init__(*args,**kwargs)
                if label in ('contested-turnover','both'):
                    lib=ctypes.CDLL(str(binary));lib.evaluate_v10.argtypes=self.lib.evaluate_v10.argtypes
                    lib.evaluate_v10.restype=ctypes.c_int;self.lib=lib
                if label in ('no-extra-gate','both'):self.constants[19:25]=1.

            def manifest(self):
                m=super().manifest();m['assumption_stress']=label
                m['source_sha256']['scripts/v10_assumption_stress.py']=driver_hash
                if label in ('contested-turnover','both'):m['source_sha256']['generated_contested_kernel']=digest
                m['actual_constants']=self.constants.tolist()
                m['closure_changes']={
                    'contested_ordinary_sole_leader_turnover':label in ('contested-turnover','both'),
                    'exogenous_approval_alpha_one':label in ('no-extra-gate','both')}
                return m
        study.Evaluator=StressEvaluator
        cfg=Config(symmetric_countries=True)
        r=study.run_case(a.out/label,cfg,search_paths=a.search_paths,validation_paths=a.validation_paths,
            final_paths=a.final_paths,workers=a.workers,initial_limit=48,refinement_rounds=2,grid_size=3)
        results.append(dict(variant=label,objectives=r['objectives'],searched=r['search']['searched'],
                            final_sha256=r['final_sha256'],manifest=r['manifest']))
    study.atomic(a.out/'summary.json',dict(scope='Reoptimized heuristic closure controls, not corrections to the frozen main model',results=results))


if __name__=='__main__':main()
