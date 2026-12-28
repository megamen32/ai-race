"""Independent-leader coalition engine around the unchanged physical ledger.

The actor count and compensation availability are explicit experiment inputs.
No additional exogenous project-approval gate follows coalition authorization.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from pathlib import Path
import ctypes
import hashlib
import os
import subprocess
import tempfile
import numpy as np
from ..v10.engine import Config as PhysicalConfig, METRICS as LEADING_METRICS, TRACE_FIELDS as LEADING_TRACE_FIELDS
from .politics import Rule

ROOT = Path(__file__).resolve().parents[2]
METRICS = LEADING_METRICS + ('gdp_potential_next', 'cumulative_gdp', 'power_output_loss', 'purge_output_loss')
TRACE_FIELDS = LEADING_TRACE_FIELDS + (
    'control3', 'control4', 'control5', 'k3', 'k4', 'k5',
    'support_threshold', 'coalition_mask', 'accepted_mask', 'compensation_target',
    'compensated_donor', 'execution_probability', 'project_accepted', 'project_executed',
    'purge_target', 'purge_success', 'power_cost', 'leader_before_power',
    'capture_ever', 'emergency_expiry', 'current_consumption', 'coup_attempt',
    'ordinary_vote', 'ordinary_vote_support', 'grant_requested',
    'support_at_vote', 'leader_at_vote', 'vote_control0', 'vote_control1',
    'vote_control2', 'vote_control3', 'vote_control4', 'vote_control5')


@dataclass(frozen=True)
class Config(PhysicalConfig):
    groups: int = 3
    compensation_enabled: bool = True

    def __post_init__(self):
        super().__post_init__()
        if self.groups not in (3, 5) or not isinstance(self.compensation_enabled, bool):
            raise ValueError('groups must be 3 or 5 and compensation_enabled boolean')


def build_library():
    source = Path(__file__).with_name('kernel.cpp')
    dependencies = [ROOT/'versions/v10/kernel.cpp', ROOT/'solvers/project_kernel.cpp']
    compiler = os.environ.get('CXX', 'g++')
    flags = ['-O3', '-std=c++17', '-fPIC', '-shared', '-ffp-contract=off', '-fopenmp']
    version = subprocess.check_output([compiler, '--version'])
    payload = source.read_bytes() + b''.join(p.read_bytes() for p in dependencies)
    digest = hashlib.sha256(payload + repr(flags).encode() + version).hexdigest()[:20]
    build = ROOT/'out/compiled'
    build.mkdir(parents=True, exist_ok=True)
    dest = build/f'v10-coalition-{digest}.so'
    if not dest.exists():
        fd, tmp = tempfile.mkstemp(suffix='.so', dir=build)
        os.close(fd)
        try:
            proc = subprocess.run([compiler, *flags, str(source), '-o', tmp], capture_output=True, text=True)
            if proc.returncode:
                raise RuntimeError(proc.stderr)
            os.replace(tmp, dest)
        finally:
            Path(tmp).unlink(missing_ok=True)
    lib = ctypes.CDLL(str(dest))
    d = np.ctypeslib.ndpointer(dtype=np.float64, flags='C_CONTIGUOUS')
    lib.evaluate_v10_coalition.argtypes = [d, ctypes.c_int64, ctypes.c_int, ctypes.c_int,
        ctypes.c_uint64, ctypes.c_int, d, d, d, d, d, d, d, ctypes.c_int, d, d]
    lib.evaluate_v10_coalition.restype = ctypes.c_int
    # A narrow diagnostic ABI allows independent Python/C++ primitive parity.
    lib.coalition_pivotal_weights.argtypes = [d, ctypes.c_int, ctypes.c_int, ctypes.c_double, d]
    lib.coalition_pivotal_weights.restype = ctypes.c_int
    lib.coalition_endorsement.argtypes = [d, ctypes.c_int, ctypes.c_int, ctypes.c_double,
        ctypes.c_int, ctypes.c_int, d, ctypes.c_double]
    lib.coalition_endorsement.restype = ctypes.c_int
    return lib


class Evaluator:
    def __init__(self, config=None, *, paths=64, seed=20261212, workers=4, n=3,
                 groups=None, compensation_by_country=None):
        from solvers.fast_country import CountryEvaluator
        self.cfg = config or Config(groups=3 if groups is None else groups)
        if not isinstance(self.cfg, Config):
            raise TypeError('coalition Config required so actor count is recorded')
        if groups is not None and groups != self.cfg.groups:
            raise ValueError('groups override must match Config.groups')
        self.paths, self.seed, self.workers, self.n = int(paths), int(seed), int(workers), int(n)
        if min(self.paths, self.workers) < 1 or self.n not in (2, 3) or not 0 <= self.seed < 2**64:
            raise ValueError('invalid run size')
        self.compensation_by_country = None if compensation_by_country is None else tuple(compensation_by_country)
        if self.compensation_by_country is not None and (len(self.compensation_by_country) != self.n
            or any(not isinstance(x, bool) for x in self.compensation_by_country)):
            raise ValueError('one explicit boolean compensation override per country required')
        ref = CountryEvaluator('v7', n=n, paths=1, years=self.cfg.years, workers=1)
        self.country, self.constants, self.targets = ref.country.copy(), ref.constants.copy(), ref.targets.copy()
        if self.cfg.symmetric_countries:
            self.country[:] = self.country[0]
        c = ref.config
        self.discount, self.economic_config = float(c['discount']), c
        total = self.cfg.years+self.cfg.horizon+1
        self.growth = np.exp(c['base_growth']*np.arange(total))
        self.supply = c['supply0']*np.exp(c['supply_growth']*np.arange(total))
        self.gridcap = np.ascontiguousarray(c['energy_share']*self.country[None, :, 9] *
            np.exp(c['grid_growth']*np.arange(total)[:, None])/c['energy_intensity'])
        self.lib = build_library()

    def evaluate(self, profiles, trace=False):
        if not profiles:
            raise ValueError('at least one profile required')
        if any(not isinstance(r, Rule) for row in profiles for r in row):
            raise TypeError('coalition Rule required')
        p = np.ascontiguousarray([[r.vector() for r in row] for row in profiles], dtype=np.float64)
        if p.shape != (len(profiles), self.n, 8):
            raise ValueError('one Rule per country required')
        if self.compensation_by_country is not None:
            p[:, :, 7] = np.where(self.compensation_by_country, 1., -1.)
        out = np.zeros((len(profiles), self.paths, self.n, len(METRICS)))
        tr = np.zeros((len(profiles), self.paths, self.cfg.years, self.n, len(TRACE_FIELDS))) if trace else np.zeros(1)
        status = self.lib.evaluate_v10_coalition(p, len(profiles), self.n, self.paths,
            self.seed, self.workers, self.cfg.vector(), self.constants, self.country,
            self.supply, self.growth, self.gridcap, self.targets, int(trace), out, tr)
        if status or not np.isfinite(out).all() or not np.isfinite(tr).all():
            raise ArithmeticError(f'coalition accounting/state invariant failed: {status}')
        return (out, tr) if trace else out

    def trace(self, profile):
        out, tr = self.evaluate([profile], trace=True)
        return out[0], tr[0]

    def manifest(self):
        names = ['versions/v10_coalition/engine.py', 'versions/v10_coalition/politics.py',
                 'versions/v10_coalition/kernel.cpp', 'versions/v10/kernel.cpp',
                 'versions/v10/engine.py', 'solvers/project_kernel.cpp',
                 'solvers/fast_country.py', 'versions/v7/economy.py']
        return dict(version='v10-coalition', config=asdict(self.cfg), paths=self.paths,
            seed=self.seed, countries=['USA', 'CHN', 'RUS'][:self.n],
            compensation_by_country=self.compensation_by_country,
            actors=self.cfg.groups+1, country_inputs=self.country.tolist(),
            economic_config=self.economic_config, numpy=np.__version__, metrics=METRICS,
            trace_fields=TRACE_FIELDS,
            source_sha256={p: hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in names},
            rng='splitmix64 addressed by seed,path,year,country,event; branch-independent draws',
            scope='Exact current proposal and endorsement game; conditional deterministic technical continuation; no full Bellman solution',
            state_space='continuous control with .1 actor floor; 84/126 states describe positive .1-grid audit only',
            ossification_onset='ossification_threshold applies to R/Rmax, Rmax=(1-(actors-1)*.1)^2+(actors-1)*.1^2; reported R remains raw',
            terminal_gdp='realized output in last simulated year, net of subsequent power-stage destruction; potential following-year output and cumulative losses are separate metrics',
            approval='coalition threshold including incumbent control; alpha=1; technical e0 remains',
            compensation='fixed physical mode-1 transfer; sufficient control-rent compensation suppresses donor sabotage; partial transfer is spent but does not suppress it',
            influence='control_weight*c +(1-control_weight)*exact Shapley pivotal weight in mandatory-incumbent support game',
            office='common finite contest proxy for next office, including challenger chances; actual turnover follows voting/coup game',
            power_stage='after current implementation: purge, expiring emergency, then one legal challenge or costly coup; at most one turnover per year',
            ordinary_turnover='sequential self-interested challenger coalition; scheduled election threshold .51; recall absolute r; no automatic replacement',
            capture='ever won a contested finite emergency extension with no scheduled expiry; subsequent turnover can still end it; active authority at horizon reported separately')
