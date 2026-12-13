"""Python interface to the v10 C++ experiment kernel.

The kernel reuses the unchanged v9 fiscal and physical step. New political
state and explicit project realignment are versioned here, not backported.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict, fields
from pathlib import Path
import ctypes
import hashlib
import os
import subprocess
import tempfile
import numpy as np
from .politics import Rule

ROOT=Path(__file__).resolve().parents[2]
METRICS=('gdp','W','R_mean','capture','unreturned','purges','purge_successes',
         'turns','race_win','hit_year','catastrophe','competence_final',
         'delegations','resistance','turnover','R_final','misallocated',
         'lag_events','lag_censored','duration_success','duration_exposure',
         'ossification_year','intelligence','fiscal_error')
TRACE_FIELDS=('gdp','W_annual','R','alignment','captured','leader','delegated',
              'purge','course_change','control0','control1','control2',
              'k0','k1','k2','competence','sigma','mode','episode_age',
              'current_actual','current_plan','hit_year','duration_ok')


@dataclass(frozen=True)
class Config:
    years: int = 60
    horizon: int = 12
    course_rate: float = .25
    beta: float = 1.
    delta: float = .15
    sigma: float = .15
    influence: float = 1.
    office_value: float = .5
    contest_m: float = 2.
    chi: float = .01
    xi: float = .05
    fear_increment: float = .10
    fear_decay: float = .05
    competence_recovery: float = .02
    purge_transfer: float = .5
    control_shift: float = .1
    realignment_speed: float = .25
    delegation_cost: float = .02
    resistance_cost: float = .01
    automatic_return: bool = False
    equal_information: bool = False
    elections_enabled: bool = True
    purges_enabled: bool = True
    forced_turns: int = -1
    ai_threshold: float = 2.
    catastrophe_drawdown: float = .2
    ossification_threshold: float = .5
    ossification_duration: int = 3
    duration_required: int = 4
    valuation_scale: float = 1.
    tie_epsilon: float = 1e-10
    symmetric_countries: bool = False
    control_weight: float = .5

    def __post_init__(self):
        vals=asdict(self)
        if not all(np.isfinite(v) for v in vals.values()):raise ValueError('finite configuration required')
        if self.years<1 or self.horizon<1 or int(self.years)!=self.years or int(self.horizon)!=self.horizon:
            raise ValueError('positive integer horizons required')
        if self.forced_turns not in (-1,0,5,10) or (self.forced_turns>0 and self.forced_turns>=self.years):
            raise ValueError('invalid fixed turn schedule')
        for key in ('beta','sigma','influence','office_value','course_rate','fear_increment','delegation_cost','resistance_cost'):
            if vals[key]<0:raise ValueError(key+' must be nonnegative')
        for key in ('delta','chi','xi','fear_decay','competence_recovery','purge_transfer','control_shift',
                    'realignment_speed','catastrophe_drawdown','ossification_threshold','control_weight'):
            if not 0<=vals[key]<=1:raise ValueError(key+' must be in [0,1]')
        if self.contest_m<=0 or self.ai_threshold<=0 or self.tie_epsilon<=0 or self.duration_required<1:
            raise ValueError('invalid positive parameter')

    def vector(self):
        return np.ascontiguousarray([float(getattr(self,f.name)) for f in fields(self)],dtype=np.float64)


def build_library():
    source=Path(__file__).with_name('kernel.cpp')
    dependency=ROOT/'solvers/project_kernel.cpp'
    compiler=os.environ.get('CXX','g++')
    flags=['-O3','-std=c++17','-fPIC','-shared','-ffp-contract=off','-fopenmp']
    version=subprocess.check_output([compiler,'--version'])
    digest=hashlib.sha256(source.read_bytes()+dependency.read_bytes()+repr(flags).encode()+version).hexdigest()[:20]
    build=ROOT/'out/compiled';build.mkdir(parents=True,exist_ok=True)
    dest=build/f'v10-{digest}.so'
    if not dest.exists():
        fd,tmp=tempfile.mkstemp(suffix='.so',dir=build);os.close(fd)
        try:
            proc=subprocess.run([compiler,*flags,str(source),'-o',tmp],capture_output=True,text=True)
            if proc.returncode:raise RuntimeError(proc.stderr)
            os.replace(tmp,dest)
        finally:Path(tmp).unlink(missing_ok=True)
    lib=ctypes.CDLL(str(dest))
    d=np.ctypeslib.ndpointer(dtype=np.float64,flags='C_CONTIGUOUS')
    lib.evaluate_v10.argtypes=[d,ctypes.c_int64,ctypes.c_int,ctypes.c_int,ctypes.c_uint64,
        ctypes.c_int,d,d,d,d,d,d,d,ctypes.c_int,d,d]
    lib.evaluate_v10.restype=ctypes.c_int
    return lib


class Evaluator:
    def __init__(self,config=None,*,paths=64,seed=20261212,workers=4,n=3):
        from solvers.fast_country import CountryEvaluator
        self.cfg=config or Config();self.paths=int(paths);self.seed=int(seed);self.workers=int(workers);self.n=int(n)
        if min(self.paths,self.workers)<1 or self.n not in (2,3) or not 0<=self.seed<2**64:raise ValueError('invalid run size')
        ref=CountryEvaluator('v7',n=n,paths=1,years=self.cfg.years,workers=1)
        self.country=ref.country.copy();self.constants=ref.constants.copy();self.targets=ref.targets
        if self.cfg.symmetric_countries:self.country[:]=self.country[0]
        c=ref.config;self.discount=float(c['discount']);self.economic_config=c
        total=self.cfg.years+self.cfg.horizon+1
        self.growth=np.exp(c['base_growth']*np.arange(total))
        self.supply=c['supply0']*np.exp(c['supply_growth']*np.arange(total))
        self.gridcap=np.ascontiguousarray(c['energy_share']*self.country[None,:,9]*
            np.exp(c['grid_growth']*np.arange(total)[:,None])/c['energy_intensity'])
        self.lib=build_library()

    def evaluate(self,profiles,trace=False):
        if not profiles:raise ValueError('at least one profile required')
        p=np.ascontiguousarray([[r.vector() for r in row] for row in profiles],dtype=np.float64)
        if p.shape!=(len(profiles),self.n,8):raise ValueError('one Rule per country required')
        out=np.zeros((len(profiles),self.paths,self.n,len(METRICS)))
        tr=np.zeros((len(profiles),self.paths,self.cfg.years,self.n,len(TRACE_FIELDS))) if trace else np.zeros(1)
        status=self.lib.evaluate_v10(p,len(profiles),self.n,self.paths,self.seed,self.workers,
            self.cfg.vector(),self.constants,self.country,self.supply,self.growth,self.gridcap,self.targets,
            int(trace),out,tr)
        if status or not np.isfinite(out).all() or not np.isfinite(tr).all():
            raise ArithmeticError(f'v10 accounting/state invariant failed: {status}')
        return (out,tr) if trace else out

    def trace(self,profile):
        out,tr=self.evaluate([profile],trace=True)
        return out[0],tr[0]

    def manifest(self):
        names=['versions/v10/engine.py','versions/v10/politics.py','versions/v10/kernel.cpp',
               'solvers/project_kernel.cpp','solvers/fast_country.py','versions/v7/economy.py']
        return dict(version='v10',config=asdict(self.cfg),paths=self.paths,seed=self.seed,
            countries=['USA','CHN','RUS'][:self.n],country_inputs=self.country.tolist(),
            economic_config=self.economic_config,numpy=np.__version__,
            source_sha256={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in names},
            metrics=METRICS,trace_fields=TRACE_FIELDS,
            rng='splitmix64 addressed by seed,path,year,country,event; no branch-dependent draws',
            scope='Finite rule experiments with conditional technical forecasts; not a full Bellman game or country prediction')
