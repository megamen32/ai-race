"""Compiled payoff evaluator for the unchanged historical v5 economy.

The reference generates the random tapes, environment and constants.  C++ only
executes transitions.  Search batches return payoffs; final economic reports
should continue using ``versions/v5/optimize.py:simulate``.
"""
from __future__ import annotations

import ctypes
import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("frozen_v5", ROOT / "versions/v5/optimize.py")
reference = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(reference)


def _library():
    source = Path(__file__).with_name("kernel.cpp")
    flags = ["-O3", "-std=c++17", "-fPIC", "-shared", "-ffp-contract=off", "-fopenmp"]
    compiler = os.environ.get("CXX", "g++")
    version = subprocess.run([compiler, "--version"], capture_output=True, text=True, check=True).stdout
    key = hashlib.sha256(source.read_bytes() + repr((flags, compiler, version)).encode()).hexdigest()[:20]
    build = ROOT / "out" / "compiled"
    build.mkdir(parents=True, exist_ok=True)
    dest = build / f"v5-{key}.so"
    if not dest.exists():
        # Atomic installation also permits independent workers to start safely.
        fd, tmp = tempfile.mkstemp(prefix="v5-", suffix=".so", dir=build)
        os.close(fd)
        try:
            built = subprocess.run([compiler, *flags, str(source), "-o", tmp], capture_output=True, text=True)
            if built.returncode:
                # macOS/other compilers may lack an OpenMP runtime.  A serial
                # build is still valid, and its actual concurrency is exposed.
                built = subprocess.run([compiler, *[f for f in flags if f != "-fopenmp"],
                    str(source), "-o", tmp], capture_output=True, text=True)
            if built.returncode:
                raise RuntimeError(f"Cannot compile v5 payoff kernel: {built.stderr}")
            os.replace(tmp, dest)
        finally:
            Path(tmp).unlink(missing_ok=True)
    lib = ctypes.CDLL(str(dest))
    double = np.ctypeslib.ndpointer(dtype=np.float64, flags="C_CONTIGUOUS")
    integer = np.ctypeslib.ndpointer(dtype=np.int32, flags="C_CONTIGUOUS")
    lib.evaluate_v5.argtypes = [double, double, ctypes.c_int64, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        double, integer, double, double, double, double, double, double, double, ctypes.c_int]
    lib.evaluate_v5.restype = ctypes.c_int
    lib.kernel_openmp.argtypes = []
    lib.kernel_openmp.restype = ctypes.c_int
    return lib


class Evaluator:
    """Evaluate pairs on one fixed, reproducible Monte Carlo sample.

    ``payoffs`` takes two arrays of shape (pairs, 10), evaluated pairwise.
    It does not construct a Cartesian product.  ``workers`` bounds OpenMP CPU
    threads; separate process pools should generally use workers=1.
    """
    def __init__(self, env="baseline", paths=256, seed=20261211, horizon=100, workers=1):
        self.env, self.paths, self.seed, self.horizon, self.workers = env, int(paths), int(seed), int(horizon), int(workers)
        if self.paths < 1 or self.horizon < 1 or self.workers < 1:
            raise ValueError("paths, horizon and workers must be positive")
        c = reference.config(env)
        self.config = c
        rng = np.random.default_rng(seed)
        self.initial = np.ascontiguousarray(rng.random((paths, 2)) >= .5, dtype=np.int32)
        self.climate = rng.random((horizon, paths, 2))
        self.draws = rng.random((horizon, paths, 2))
        self.weights = c["discount"] ** np.arange(horizon)
        self.weights /= self.weights.sum()
        self.supply = 6 * np.exp(.035 * np.arange(horizon))
        self.growth = np.exp(.01 * np.arange(horizon + 1))
        self.targets = np.ascontiguousarray(reference.TARGET, dtype=np.float64)
        names = ["switch", "persistence", "rd", "re", "amort", "debt_cap", "annual_cap",
                 "domestic_cap", "external_cap", "world_external_cap"]
        self.constants = np.array([c[n] for n in names] + list(c["gains"]) + list(c["scale"])
            + list(100 * np.array(c["scale"]) ** .35) + list(c["overhead"]) + list(c["compensation"])
            + reference.etas(c).ravel().tolist(), dtype=np.float64)
        self._lib = _library()
        self.openmp = bool(self._lib.kernel_openmp())
        self.actual_workers = self.workers if self.openmp else 1

    def _policies(self, value):
        a = np.ascontiguousarray(value, dtype=np.float64)
        if a.ndim == 1:
            a = a.reshape(1, -1)
        if a.ndim != 2 or a.shape[1] != 10 or not np.isfinite(a).all():
            raise ValueError("policies must be finite arrays of shape (pairs, 10)")
        if np.any((a[:, :4] < 0) | (a[:, :4] > 2) | (a[:, :4] != np.floor(a[:, :4]))):
            raise ValueError("institution actions must be 0, 1 or 2")
        if np.any(a[:, 4:6] < 0) or np.any((a[:, 9] < 0) | (a[:, 9] > 1)):
            raise ValueError("invalid lookahead, switching margin or foreign share")
        return a

    def _evaluate(self, policies_a, policies_b, pathwise):
        a, b = self._policies(policies_a), self._policies(policies_b)
        if a.shape != b.shape:
            raise ValueError("paired policy arrays must have matching shapes")
        out = np.empty((len(a), self.paths, 5) if pathwise else (len(a),), dtype=np.float64)
        if not len(a):
            return out
        status = self._lib.evaluate_v5(a, b, len(a), self.paths, self.horizon, self.workers,
            self.constants, self.initial, self.climate, self.draws, self.supply, self.growth,
            self.weights, self.targets, out, int(pathwise))
        if status or not np.isfinite(out).all():
            raise ArithmeticError("v5 compiled evaluator violated a finance or physical invariant")
        return out

    def payoffs(self, policies_a, policies_b):
        return self._evaluate(policies_a, policies_b, False)

    def path_outcomes(self, pa, pb):
        """Return (paths, 5): relative payoff, own payoff A/B, final GDP A/B."""
        out = self._evaluate(pa, pb, True)
        if len(out) != 1:
            raise ValueError("path_outcomes accepts a single pair")
        return out[0]

    def path_payoffs(self, pa, pb):
        return self.path_outcomes(pa, pb)[:, 0]
