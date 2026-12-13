"""Width experiment on the v10 physical ledger, with explicit numerical scope.

``actors`` includes the incumbent. ``n`` remains the number of countries in the
inherited physical model, and is not the political width. Resource weights are
continuous and always sum to one; expanding the solver creates no hierarchy.
"""
from __future__ import annotations

import ctypes
from dataclasses import asdict, dataclass, fields
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

import numpy as np
from scipy.special import betaincinv

from ..v10.engine import Config as PhysicalConfig
from ..v10_coalition.engine import METRICS as BASE_METRICS, TRACE_FIELDS as BASE_TRACE_FIELDS
from ..v10_coalition.politics import Rule

ROOT = Path(__file__).resolve().parents[2]
MAX_ACTORS = 20
METRICS = BASE_METRICS + (
    'trust_mean', 'oracle_resource_share', 'autonomous_budget_share',
    'imitation_steps', 'approximation_used', 'control_sum_error',
    'budget_slice_error', 'oracle_any_rate',
)
# The first 56 columns preserve the old trace ABI (only the first six actors).
# Complete actor vectors live in the additional columns, including small shares.
TRACE_FIELDS = BASE_TRACE_FIELDS + tuple(
    f'{field}_{i}' for field in ('control', 'entrenchment', 'trust', 'oracle_choice', 'actor_return')
    for i in range(MAX_ACTORS)
) + (
    'trust_average', 'oracle_share', 'autonomy', 'imitation_updates',
    'approximation', 'control_error', 'slice_error', 'oracle_any',
) + (
    'LD_before', 'LE_before', 'LD_after', 'LE_after', 'new_domestic_credit',
    'new_external_credit', 'domestic_service', 'external_service',
    'base_budget', 'net_budget', 'central_budget', 'autonomous_budget',
    'project_spending', 'overhead_spending', 'ordinary_investment', 'gross_output',
)


@dataclass(frozen=True)
class Config(PhysicalConfig):
    symmetric_countries: bool = True
    actors: int = 4
    compensation_enabled: bool = True
    enabled: bool = True
    control_floor: float = 0.
    own_plan_quality: float = .65
    imitation_eta: float = 0.
    adoption_persistence: float = 0.
    leader_perfect: bool = False
    exact_limit: int = 6
    shapley_samples: int = 128
    shock_correlation: float = 0.
    trust_mean: float = .5
    trust_concentration: float = 10.
    initial_leader_share: float = -1.
    selection_rate: float = .1
    coup_orderings: int = 2
    # -1 preserves the universal control; 0 isolates the focal incumbent.
    # The switch still applies to the CURRENT incumbent after replacement.
    leader_perfect_country: int = -1

    def __post_init__(self):
        super().__post_init__()
        if int(self.actors) != self.actors or not 2 <= self.actors <= MAX_ACTORS:
            raise ValueError('actors includes the incumbent and must be an integer in [2,20]')
        if not 0 <= self.control_floor < 1 / self.actors:
            raise ValueError('the floor must leave positive allocatable control')
        for key in ('own_plan_quality', 'imitation_eta', 'adoption_persistence',
                    'shock_correlation', 'trust_mean', 'selection_rate'):
            if not 0 <= getattr(self, key) <= 1:
                raise ValueError(key + ' must be in [0,1]')
        if self.trust_concentration < 0:
            raise ValueError('trust concentration must be nonnegative; zero means homogeneous types')
        if self.initial_leader_share != -1 and not 0 <= self.initial_leader_share <= 1:
            raise ValueError('initial leader share is -1 for equal weights or lies in [0,1]')
        if (int(self.exact_limit) != self.exact_limit or not 2 <= self.exact_limit <= 6
            or int(self.shapley_samples) != self.shapley_samples or self.shapley_samples < 8):
            raise ValueError('invalid numerical precision')
        if int(self.coup_orderings) != self.coup_orderings or not 2 <= self.coup_orderings <= 64:
            raise ValueError('coup_orderings must be an integer in [2,64]')
        if (isinstance(self.leader_perfect_country, bool)
            or int(self.leader_perfect_country) != self.leader_perfect_country
            or not -1 <= self.leader_perfect_country <= 2):
            raise ValueError('leader_perfect_country must be -1 (all) or a country index in [0,2]')
        if not self.enabled and self.actors not in (4, 6):
            raise ValueError('legacy replay supports only four or six actors')
        if not all(isinstance(getattr(self, name), bool) for name in
                   ('compensation_enabled', 'enabled', 'leader_perfect')):
            raise ValueError('boolean feature switches required')

    def base_vector(self):
        return np.ascontiguousarray(
            [float(getattr(self, f.name)) for f in fields(PhysicalConfig)]
            + [float(self.actors - 1), float(self.compensation_enabled)], dtype=np.float64)

    def width_vector(self):
        names = ('enabled', 'control_floor', 'own_plan_quality', 'imitation_eta',
                 'adoption_persistence', 'leader_perfect', 'exact_limit',
                 'shapley_samples', 'shock_correlation', 'selection_rate', 'coup_orderings',
                 'leader_perfect_country')
        return np.ascontiguousarray([float(getattr(self, name)) for name in names])


def _mix(value):
    with np.errstate(over='ignore'):
        z = np.asarray(value, dtype=np.uint64) + np.uint64(0x9e3779b97f4a7c15)
        z = (z ^ (z >> np.uint64(30))) * np.uint64(0xbf58476d1ce4e5b9)
        z = (z ^ (z >> np.uint64(27))) * np.uint64(0x94d049bb133111eb)
    return z ^ (z >> np.uint64(31))


def initial_trust(config, paths, countries, seed):
    """Persistent beta types from addressed uniforms, independent of rule order.

    Prefix actor/path draws stay the same when extending width/sample size.
    Beta concentration controls heterogeneity; zero denotes equal fixed types.
    """
    shape = (paths, countries, config.actors)
    if config.trust_concentration == 0 or config.trust_mean in (0., 1.):
        return np.full(shape, config.trust_mean, dtype=np.float64)
    path = np.arange(paths, dtype=np.uint64)[:, None, None]
    country = np.arange(countries, dtype=np.uint64)[None, :, None]
    actor = np.arange(config.actors, dtype=np.uint64)[None, None, :]
    key = (np.uint64(seed) ^ _mix(path + np.uint64(0x1100000001))
           ^ _mix(country + np.uint64(0x2200000003))
           ^ _mix(actor + np.uint64(0x3300000007)))
    u = (_mix(key) >> np.uint64(11)).astype(np.float64) * 2.**-53
    u = np.clip(u, np.finfo(float).eps, 1 - np.finfo(float).eps)
    a = config.trust_mean * config.trust_concentration
    b = (1 - config.trust_mean) * config.trust_concentration
    return np.ascontiguousarray(betaincinv(a, b, u))


def source_hashes():
    names = ('versions/v10_width/engine.py', 'versions/v10_width/kernel.cpp',
             'versions/v10_coalition/kernel.cpp', 'versions/v10_coalition/politics.py',
             'versions/v10_coalition/engine.py',
             'versions/v10/engine.py', 'versions/v10/kernel.cpp', 'versions/v10/statistics_v10.py',
             'solvers/project_kernel.cpp', 'solvers/fast_country.py',
             'versions/v7/economy.py')
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in names}


def build_library():
    source = Path(__file__).with_name('kernel.cpp')
    dependencies = [ROOT / path for path in (
        'versions/v10_coalition/kernel.cpp', 'versions/v10/kernel.cpp', 'solvers/project_kernel.cpp')]
    compiler = os.environ.get('CXX', 'g++')
    flags = ['-O3', '-std=c++17', '-fPIC', '-shared', '-ffp-contract=off', '-fopenmp']
    version = subprocess.check_output([compiler, '--version'])
    payload = source.read_bytes() + b''.join(p.read_bytes() for p in dependencies)
    digest = hashlib.sha256(payload + repr(flags).encode() + version).hexdigest()[:20]
    build = ROOT / 'out/compiled'
    build.mkdir(parents=True, exist_ok=True)
    dest = build / f'v10-width-{digest}.so'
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
    lib.evaluate_v10_width.argtypes = [
        d, ctypes.c_int64, ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_int,
        d, d, ctypes.c_int, d, d, d, d, d, d, d, d, d, ctypes.c_int, d, d,
    ]
    lib.evaluate_v10_width.restype = ctypes.c_int
    return lib


class Evaluator:
    def __init__(self, config=None, *, paths=64, seed=20261213, workers=4,
                 n=3, weights=None, trusts=None):
        from solvers.fast_country import CountryEvaluator
        self.cfg = config or Config()
        if not isinstance(self.cfg, Config):
            raise TypeError('width Config required')
        self.paths, self.seed, self.workers, self.n = int(paths), int(seed), int(workers), int(n)
        if min(self.paths, self.workers) < 1 or self.n not in (2, 3) or not 0 <= self.seed < 2**64:
            raise ValueError('invalid run size (n is the inherited country count, not actor count)')
        if self.cfg.leader_perfect and self.cfg.leader_perfect_country >= self.n:
            raise ValueError('perfect-leader country must exist in the requested run')
        if weights is None:
            if self.cfg.enabled:
                weights = np.full((self.n, self.cfg.actors), 1 / self.cfg.actors)
                if self.cfg.initial_leader_share >= 0:
                    weights[:, 0] = self.cfg.initial_leader_share
                    weights[:, 1:] = (1 - self.cfg.initial_leader_share) / (self.cfg.actors - 1)
            else:
                legacy = [.3, .3, .2, .2] if self.cfg.actors == 4 else [.3, .2, .2, .1, .1, .1]
                weights = np.tile(legacy, (self.n, 1))
        weights = np.asarray(weights, dtype=float)
        if weights.shape == (self.cfg.actors,):
            weights = np.broadcast_to(weights, (self.n, self.cfg.actors))
        if (weights.shape != (self.n, self.cfg.actors) or not np.isfinite(weights).all()
            or np.any(weights < self.cfg.control_floor)
            or not np.allclose(weights.sum(axis=1), 1, rtol=0, atol=1e-12)):
            raise ValueError('one nonnegative, fully normalized resource vector per country required')
        self.weights = np.ascontiguousarray(weights)
        if not self.cfg.enabled:
            legacy = [.3, .3, .2, .2] if self.cfg.actors == 4 else [.3, .2, .2, .1, .1, .1]
            if not np.allclose(self.weights, np.asarray(legacy)[None, :], rtol=0, atol=1e-14):
                raise ValueError('legacy replay uses its original four/six resource shares')
        self.trusts = np.ascontiguousarray(
            initial_trust(self.cfg, self.paths, self.n, self.seed) if trusts is None else trusts,
            dtype=np.float64)
        if (self.trusts.shape != (self.paths, self.n, self.cfg.actors)
            or not np.isfinite(self.trusts).all() or np.any((self.trusts < 0) | (self.trusts > 1))):
            raise ValueError('trusts must have shape (paths,countries,actors), with values in [0,1]')
        ref = CountryEvaluator('v7', n=self.n, paths=1, years=self.cfg.years, workers=1)
        self.country, self.constants, self.targets = ref.country.copy(), ref.constants.copy(), ref.targets.copy()
        if self.cfg.symmetric_countries:
            self.country[:] = self.country[0]
        self.economic_config = ref.config
        self.discount = float(ref.config['discount'])
        total = self.cfg.years + self.cfg.horizon + 1
        self.growth = np.exp(ref.config['base_growth'] * np.arange(total))
        self.supply = ref.config['supply0'] * np.exp(ref.config['supply_growth'] * np.arange(total))
        self.gridcap = np.ascontiguousarray(
            ref.config['energy_share'] * self.country[None, :, 9]
            * np.exp(ref.config['grid_growth'] * np.arange(total)[:, None])
            / ref.config['energy_intensity'])
        self.lib = build_library()

    def evaluate(self, profiles, trace=False, *, autonomy=None):
        if not profiles or any(len(row) != self.n for row in profiles):
            raise ValueError('one Rule per country and at least one profile required')
        if any(not isinstance(rule, Rule) for row in profiles for rule in row):
            raise TypeError('coalition Rule required')
        p = np.ascontiguousarray([[r.vector() for r in row] for row in profiles], dtype=np.float64)
        a = np.zeros((len(profiles), self.n)) if autonomy is None else np.asarray(autonomy, dtype=float)
        if a.ndim == 0:
            a = np.full((len(profiles), self.n), float(a))
        if (a.shape != (len(profiles), self.n) or not np.isfinite(a).all()
            or np.any((a < 0) | (a > 1))):
            raise ValueError('autonomy must be in [0,1], shape (profiles,countries) or a scalar')
        a = np.ascontiguousarray(a)
        if not self.cfg.enabled and np.any(a != 0):
            raise ValueError('legacy replay has no autonomous tranche')
        out = np.zeros((len(profiles), self.paths, self.n, len(METRICS)))
        tr = (np.zeros((len(profiles), self.paths, self.cfg.years, self.n, len(TRACE_FIELDS)))
              if trace else np.zeros(1))
        status = self.lib.evaluate_v10_width(
            p, len(profiles), self.n, self.paths, self.seed, self.workers,
            self.cfg.base_vector(), self.cfg.width_vector(), self.cfg.actors,
            self.weights, self.trusts, a, self.constants, self.country,
            self.supply, self.growth, self.gridcap, self.targets, int(trace), out, tr)
        if status or not np.isfinite(out).all() or not np.isfinite(tr).all():
            raise ArithmeticError(f'width state/accounting invariant failed: {status}')
        return (out, tr) if trace else out

    def trace(self, profile, *, autonomy=None):
        raw, tr = self.evaluate([profile], trace=True, autonomy=autonomy)
        return raw[0], tr[0]

    def manifest(self):
        return dict(
            version='v10-width', config=asdict(self.cfg), paths=self.paths, seed=self.seed,
            countries=['USA', 'CHN', 'RUS'][:self.n], symmetric=self.cfg.symmetric_countries,
            actors_including_incumbent=self.cfg.actors, physical_depth=1,
            weights=self.weights.tolist(), weight_denominator='whole node resource, sum=1',
            trust_sha256=hashlib.sha256(self.trusts.tobytes()).hexdigest(),
            country_inputs=self.country.tolist(), economic_config=self.economic_config,
            metrics=METRICS, trace_fields=TRACE_FIELDS, source_sha256=source_hashes(),
            numpy=np.__version__,
            scope='Single-level synthetic width experiment; not the six-country empirical or recursive F2-F4 model',
            search='Finite institutional rules with conditional technical continuation; no global Bellman proof',
            autonomy='Explicit profile input; disjoint central and autonomous budget slices',
            rng='Addressed splitmix64 draws; persistent beta types; no draws from future shocks',
            approximation='Exact small-node political primitives; sampled pivotal weights and bounded coup search beyond exact_limit',
        )
