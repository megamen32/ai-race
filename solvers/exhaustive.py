#!/usr/bin/env python3
"""Exhaustive best responses and a scoped finite-sample game certificate.

Every response sweep evaluates EVERY behaviorally distinct policy in the declared
v5 grid against the complete nonzero opponent mixture. Double Oracle avoids
materializing the full N-by-N matrix; it does not skip candidates in a response.
Certificates concern this finite policy class and these fixed Monte Carlo paths.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import math
import os
import platform
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np
import scipy
from scipy.optimize import linprog

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 1


@contextlib.contextmanager
def exclusive_run(directory: Path):
    """Prevent concurrent writers to one run, including simultaneous resumes."""
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".run.lock").open("a+") as stream:
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(f"Another solver already owns {directory}") from exc
        stream.seek(0)
        stream.truncate()
        stream.write(str(os.getpid()) + "\n")
        stream.flush()
        try:
            yield
        finally:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def atomic_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w") as stream:
        json.dump(obj, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text())


def digest_json(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"),
                                    allow_nan=False).encode()).hexdigest()


def code_fingerprint() -> str:
    digest = hashlib.sha256()
    for relative in ("versions/v5/optimize.py", "solvers/policy_space.py",
                     "solvers/kernel.cpp", "solvers/fast_v5.py", "solvers/exhaustive.py"):
        path = ROOT / relative
        if not path.exists():
            raise FileNotFoundError(path)
        digest.update(relative.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def solve_matrix(matrix: np.ndarray, tolerance: float = 1e-8) -> dict:
    """Solve both finite zero-sum LPs, then check their actual payoff bounds."""
    matrix = np.asarray(matrix, dtype=np.float64)
    if matrix.ndim != 2 or not matrix.size or not np.isfinite(matrix).all():
        raise ValueError("A finite nonempty payoff matrix is required")
    na, nb = matrix.shape
    options = {"primal_feasibility_tolerance": 1e-9, "dual_feasibility_tolerance": 1e-9}
    row = linprog(np.r_[np.zeros(na), -1.],
                  A_ub=np.c_[-matrix.T, np.ones(nb)], b_ub=np.zeros(nb),
                  A_eq=np.array([np.r_[np.ones(na), 0.]]), b_eq=[1.],
                  bounds=[(0., None)] * na + [(None, None)], method="highs", options=options)
    col = linprog(np.r_[np.zeros(nb), 1.],
                  A_ub=np.c_[matrix, -np.ones(na)], b_ub=np.zeros(na),
                  A_eq=np.array([np.r_[np.ones(nb), 0.]]), b_eq=[1.],
                  bounds=[(0., None)] * nb + [(None, None)], method="highs", options=options)
    if not row.success or not col.success:
        raise RuntimeError(f"LP failed: {row.message}; {col.message}")
    x, y = np.maximum(row.x[:-1], 0.), np.maximum(col.x[:-1], 0.)
    x /= x.sum()
    y /= y.sum()
    lower, upper = float(np.min(x @ matrix)), float(np.max(matrix @ y))
    gap = max(0., upper - lower)
    scale = max(1., float(np.max(np.abs(matrix))))
    if gap > tolerance * scale:
        raise ArithmeticError(f"Restricted LP primal-dual gap {gap} exceeds tolerance")
    return {"x": x, "y": y, "lower": lower, "upper": upper,
            "gap": gap, "value": float(x @ matrix @ y)}


def compact_mixture(indices: list[int], weights: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Remove exact zero LP weights only; never truncate a positive support."""
    weights = np.asarray(weights, dtype=np.float64)
    keep = weights > 0.
    selected = np.asarray(indices, dtype=np.int64)[keep]
    positive = weights[keep]
    if not len(selected) or not np.isfinite(positive).all():
        raise ValueError("Invalid empty mixture")
    return selected, positive / positive.sum()


def evaluate_matrix(evaluator: Any, policies: np.ndarray,
                    a_indices: list[int], b_indices: list[int]) -> np.ndarray:
    pa = np.repeat(policies[a_indices], len(b_indices), axis=0)
    pb = np.tile(policies[b_indices], (len(a_indices), 1))
    result = np.asarray(evaluator.payoffs(pa, pb), dtype=np.float64)
    if not np.isfinite(result).all():
        raise ArithmeticError("Nonfinite payoff from the simulator")
    return result.reshape(len(a_indices), len(b_indices))


class PayoffColumns:
    """Persistent exact payoff columns reused across changing opponent mixtures.

    One float64 array per fixed opponent costs 8*N bytes. A prefix journal makes
    partial columns usable without treating unevaluated entries as zero. Cache
    entries never depend on an opponent's probability in a particular round.
    """
    def __init__(self, evaluator, policies, directory: Path, fingerprint: str,
                 chunk_size: int = 256):
        self.evaluator, self.policies = evaluator, policies
        self.directory, self.fingerprint = directory, fingerprint
        self.chunk_size = chunk_size
        self.entries = {}
        self.new_evaluations = 0
        directory.mkdir(parents=True, exist_ok=True)

    def _entry(self, player: int, opponent: int):
        key = (int(player), int(opponent))
        if key in self.entries:
            return self.entries[key]
        stem = self.directory / f"player-{player}-opponent-{opponent}"
        data_path, journal = stem.with_suffix(".npy"), stem.with_suffix(".json")
        identity = digest_json({"run": self.fingerprint, "player": int(player),
                                "opponent": int(opponent), "count": len(self.policies)})
        if journal.exists():
            state = read_json(journal)
            if state["fingerprint"] != identity:
                raise ValueError("Payoff cache fingerprint differs")
            scores = np.lib.format.open_memmap(data_path, mode="r+")
            if scores.shape != (len(self.policies),) or scores.dtype != np.dtype("float64"):
                raise ValueError("Corrupt payoff cache")
        else:
            if data_path.exists():
                raise ValueError("Orphan payoff cache array")
            scores = np.lib.format.open_memmap(data_path, mode="w+", dtype=np.float64,
                                              shape=(len(self.policies),))
            state = {"fingerprint": identity, "completed": 0, "total": len(self.policies)}
            atomic_json(journal, state)
        if not 0 <= int(state["completed"]) <= len(self.policies):
            raise ValueError("Corrupt payoff cache completed index")
        entry = (scores, state, data_path, journal)
        self.entries[key] = entry
        return entry

    def part(self, player: int, opponent: int, start: int, end: int) -> np.ndarray:
        scores, state, data_path, journal = self._entry(player, opponent)
        while state["completed"] < end:
            lo = int(state["completed"])
            hi = min(end, lo + self.chunk_size)
            candidates = self.policies[lo:hi]
            opposite = np.broadcast_to(self.policies[opponent], candidates.shape)
            a, b = (candidates, opposite) if player == 0 else (opposite, candidates)
            values = np.asarray(self.evaluator.payoffs(a, b), dtype=np.float64)
            if values.shape != (hi - lo,) or not np.isfinite(values).all():
                raise ArithmeticError("Invalid payoff column values")
            scores[lo:hi] = values
            scores.flush()
            with data_path.open("rb") as stream:
                os.fsync(stream.fileno())
            state["completed"] = hi
            atomic_json(journal, state)
            self.new_evaluations += hi - lo
        return np.asarray(scores[start:end])


def full_response(evaluator: Any, space: Any, mixture_indices: np.ndarray,
                  mixture_weights: np.ndarray, player: int, directory: Path,
                  fingerprint: str, deadline: float = math.inf,
                  chunk_size: int = 256, notify=None,
                  columns: PayoffColumns | None = None) -> dict:
    """Scan all policies. A partial maximum/minimum is NEVER a global bound.

    Scores use one memory-mapped array. Data are flushed and fsynced before the
    atomic completed-index journal advances. Interrupted chunks are replayed.
    The mixture fingerprint prevents accidentally resuming a different game.
    """
    if player not in (0, 1) or chunk_size <= 0:
        raise ValueError("Invalid player or chunk size")
    directory.mkdir(parents=True, exist_ok=True)
    policies = space.policies
    total = len(policies)
    indices = np.asarray(mixture_indices, dtype=np.int64)
    weights = np.asarray(mixture_weights, dtype=np.float64)
    if len(indices) != len(weights) or not len(indices) or np.any(weights <= 0):
        raise ValueError("Use the complete positive opponent support")
    if abs(float(weights.sum()) - 1.) > 1e-10:
        raise ValueError("Mixture weights must sum to one")
    identity = digest_json({"run": fingerprint, "player": player,
                           "indices": indices.tolist(), "weights": weights.tolist(),
                           "total": total})
    journal_path, scores_path = directory / "scan.json", directory / "scores.npy"
    if journal_path.exists():
        state = read_json(journal_path)
        if state["fingerprint"] != identity:
            raise ValueError("Response checkpoint belongs to a different mixture or run")
        completed = int(state["completed"])
        if not 0 <= completed <= total:
            raise ValueError("Corrupt completed index")
        scores = np.lib.format.open_memmap(scores_path, mode="r+")
        if scores.shape != (total,) or scores.dtype != np.dtype("float64"):
            raise ValueError("Corrupt response score array")
        elapsed_before = float(state["elapsed_seconds"])
    else:
        if scores_path.exists():
            raise ValueError("Orphan score array: remove it explicitly before starting")
        scores = np.lib.format.open_memmap(scores_path, mode="w+", dtype=np.float64,
                                         shape=(total,))
        completed, elapsed_before = 0, 0.
        state = {"fingerprint": identity, "completed": 0, "total": total,
                 "elapsed_seconds": 0., "complete": False}
        atomic_json(journal_path, state)
    started = time.monotonic()
    before = completed
    multiplicity_prefix = np.r_[0, np.cumsum(space.multiplicity, dtype=np.int64)]
    while completed < total and time.monotonic() < deadline:
        end = min(total, completed + chunk_size)
        candidates = policies[completed:end]
        values = np.zeros(end - completed, dtype=np.float64)
        # Sum in a fixed order, including EVERY strictly positive LP weight.
        for opponent, weight in zip(indices, weights):
            if columns is None:
                opposite = np.broadcast_to(policies[opponent], candidates.shape)
                a, b = (candidates, opposite) if player == 0 else (opposite, candidates)
                part = np.asarray(evaluator.payoffs(a, b), dtype=np.float64)
            else:
                part = columns.part(player, int(opponent), completed, end)
            if part.shape != values.shape or not np.isfinite(part).all():
                raise ArithmeticError("Bad batch payoff result")
            values += float(weight) * part
        scores[completed:end] = values
        scores.flush()
        with scores_path.open("rb") as stream:
            os.fsync(stream.fileno())
        completed = end
        elapsed = elapsed_before + time.monotonic() - started
        state = {"fingerprint": identity, "player": player, "completed": completed,
                 "total": total, "raw_covered": int(multiplicity_prefix[completed]),
                 "raw_total": int(space.raw_count), "support": len(indices),
                 "elapsed_seconds": elapsed, "complete": completed == total,
                 "policies_per_second": (completed - before) /
                    max(time.monotonic() - started, 1e-9),
                 "pair_evaluations_covered": completed * len(indices),
                 "new_kernel_pairs_this_invocation": None if columns is None
                    else columns.new_evaluations}
        atomic_json(journal_path, state)
        if notify is not None:
            notify(state)
    finished = completed == total
    # Selection is delayed until full coverage; no misleading partial certificate.
    if finished:
        index = int(np.argmax(scores) if player == 0 else np.argmin(scores))
        answer = {"complete": True, "best_index": index,
                  "best_value": float(scores[index]), "scores": scores,
                  "completed": completed, "total": total, "state": state}
    else:
        answer = {"complete": False, "best_index": None, "best_value": None,
                  "scores": scores, "completed": completed, "total": total,
                  "state": state}
    return answer


def simplest_response(space: Any, scores: np.ndarray, player: int,
                      epsilon: float) -> dict:
    """Simplest complete-response policy within a declared payoff tolerance.

    This is relative to the CURRENT opponent mixture. It is not a replacement
    equilibrium certificate. The exact best response remains the oracle answer.
    """
    best = float(np.max(scores) if player == 0 else np.min(scores))
    losses = best - scores if player == 0 else scores - best
    feasible = np.flatnonzero(losses <= epsilon + 1e-14)
    complexity = np.asarray(space.complexity)
    if complexity.ndim == 1:
        complexity = complexity[:, None]
    # Complexity first, payoff loss second, canonical index as stable last tie.
    index = min(feasible.tolist(),
                key=lambda i: (*map(int, complexity[i]), float(losses[i]), i))
    return {"index": int(index), "policy": space.policies[index].tolist(),
            "complexity": complexity[index].tolist(), "value": float(scores[index]),
            "loss_to_best_response": float(losses[index]), "tolerance": epsilon,
            "scope": "Response to this opponent mixture, not a new equilibrium"}


def sparse_policy_list(space: Any, indices: np.ndarray, weights: np.ndarray) -> list[dict]:
    return [{"index": int(i), "weight": float(w),
             "policy": space.policies[i].tolist(),
             "complexity": np.asarray(space.complexity[i]).tolist()}
            for i, w in zip(indices, weights)]


def run_game(evaluator: Any, space: Any, out: Path, fingerprint: str,
             initial_indices: list[int], epsilon: float = 1e-4,
             simple_epsilon: float = 1e-3, minutes: float = math.inf,
             max_rounds: int = 100, chunk_size: int = 256,
             resume: bool = False) -> dict:
    """Restricted LP + exhaustive response oracles; all bounds are explicit."""
    if epsilon < 0 or simple_epsilon < 0 or minutes < 0 or max_rounds < 1:
        raise ValueError("Invalid stopping parameters")
    out.mkdir(parents=True, exist_ok=True)
    state_path = out / "state.json"
    if state_path.exists():
        if not resume:
            raise FileExistsError("Existing run requires --resume")
        state = read_json(state_path)
        if state["fingerprint"] != fingerprint:
            raise ValueError("Run fingerprint changed: inputs, source or policy space differ")
        if state["status"] == "certified_finite_sample":
            return state
    else:
        if resume:
            raise FileNotFoundError("No run state to resume")
        initial = list(dict.fromkeys(map(int, initial_indices)))
        if not initial or min(initial) < 0 or max(initial) >= len(space.policies):
            raise ValueError("Bad initial policy indices")
        state = {"schema": SCHEMA, "fingerprint": fingerprint, "status": "running",
                 "round": 0, "A": initial, "B": initial,
                 "latest_full_certificate": None, "epsilon": epsilon,
                 "scope": "Finite v5 policy grid on fixed Monte Carlo paths"}
        atomic_json(state_path, state)
    start = time.monotonic()
    deadline = start + minutes * 60.
    events = out / "progress.jsonl"
    columns = PayoffColumns(evaluator, space.policies, out / "payoff-columns",
                            fingerprint, chunk_size)

    def report(event: dict) -> None:
        record = {"round": state["round"], "elapsed_this_invocation":
                  time.monotonic() - start, **event}
        atomic_json(out / "progress.json", record)
        with events.open("a") as stream:
            stream.write(json.dumps(record, allow_nan=False) + "\n")
        print(json.dumps(record, allow_nan=False), flush=True)

    for round_number in range(int(state["round"]), max_rounds):
        if time.monotonic() >= deadline:
            state["status"] = "budget_exhausted"
            break
        state["round"] = round_number
        state["status"] = "running"
        atomic_json(state_path, state)
        a_indices, b_indices = state["A"], state["B"]
        matrix = evaluate_matrix(evaluator, space.policies, a_indices, b_indices)
        game = solve_matrix(matrix)
        ia, x = compact_mixture(a_indices, game["x"])
        ib, y = compact_mixture(b_indices, game["y"])
        directory = out / f"round-{round_number:04d}"
        directory.mkdir(exist_ok=True)
        atomic_json(directory / "restricted.json", {
            "A": a_indices, "B": b_indices, "matrix": matrix.tolist(),
            "mix_A": game["x"].tolist(), "mix_B": game["y"].tolist(),
            "restricted_lower": game["lower"], "restricted_upper": game["upper"],
            "restricted_gap": game["gap"], "value": game["value"]})
        report({"phase": "restricted_lp", "shape": list(matrix.shape),
                "positive_support": [len(x), len(y)], "restricted_gap": game["gap"],
                "global_certificate": False})
        ra = full_response(evaluator, space, ib, y, 0, directory / "response-A",
                           fingerprint, deadline, chunk_size,
                           lambda e: report({"phase": "response_A", **e}), columns)
        if not ra["complete"]:
            state["status"] = "budget_exhausted"
            break
        rb = full_response(evaluator, space, ia, x, 1, directory / "response-B",
                           fingerprint, deadline, chunk_size,
                           lambda e: report({"phase": "response_B", **e}), columns)
        if not rb["complete"]:
            state["status"] = "budget_exhausted"
            break
        lower, upper = rb["best_value"], ra["best_value"]
        if lower > upper + 1e-8:
            raise ArithmeticError("Inconsistent global response bounds")
        gap = max(0., upper - lower)
        certificate = {
            "round": round_number, "lower": lower, "upper": upper, "gap": gap,
            "epsilon": epsilon, "complete_response_scans": True,
            "canonical_policies_per_player": len(space.policies),
            "raw_policies_per_player": int(space.raw_count),
            "best_response_A": int(ra["best_index"]),
            "best_response_B": int(rb["best_index"]),
            "mix_A": sparse_policy_list(space, ia, x),
            "mix_B": sparse_policy_list(space, ib, y),
            "simplest_response_A": simplest_response(space, ra["scores"], 0, simple_epsilon),
            "simplest_response_B": simplest_response(space, rb["scores"], 1, simple_epsilon),
            "scope": "All declared policies, fixed finite Monte Carlo sample; numerical floating-point bounds",
            "stochastic_population_certificate": False,
        }
        atomic_json(directory / "certificate.json", certificate)
        state["latest_full_certificate"] = certificate
        report({"phase": "full_certificate", "lower": lower, "upper": upper,
                "global_gap_finite_sample": gap, "epsilon": epsilon})
        if gap <= epsilon:
            state["status"] = "certified_finite_sample"
            break
        old_sizes = (len(state["A"]), len(state["B"]))
        if int(ra["best_index"]) not in state["A"]:
            state["A"].append(int(ra["best_index"]))
        if int(rb["best_index"]) not in state["B"]:
            state["B"].append(int(rb["best_index"]))
        if old_sizes == (len(state["A"]), len(state["B"])):
            raise ArithmeticError("No new response despite an unresolved gap; check numerical tolerances")
        state["round"] = round_number + 1
        atomic_json(state_path, state)
    else:
        state["status"] = "round_limit"
    atomic_json(state_path, state)
    report({"phase": "stopped", "status": state["status"],
            "certificate_round": None if state["latest_full_certificate"] is None
                else state["latest_full_certificate"]["round"]})
    return state


def validation(evaluator: Any, space: Any, certificate: dict, out: Path,
               seed: int, paths: int) -> dict:
    """Independent evaluation of the selected mixture, not another full search."""
    contributions = np.zeros(paths)
    for row in certificate["mix_A"]:
        for col in certificate["mix_B"]:
            delta = evaluator.path_payoffs(space.policies[row["index"]],
                                          space.policies[col["index"]])
            contributions += row["weight"] * col["weight"] * np.asarray(delta)
    value = float(contributions.mean())
    se = float(contributions.std(ddof=1) / math.sqrt(paths)) if paths > 1 else None
    result = {"seed": seed, "paths": paths, "value": value, "standard_error": se,
              "scope": "Independent payoff estimate of selected mixtures only; no global exploitability claim",
              "population_optimality_proven": False}
    atomic_json(out / "validation.json", result)
    return result


def check_simple_pair(evaluator, space, certificate, out: Path, fingerprint: str,
                      epsilon: float, deadline=math.inf, chunk_size=256):
    """Globally check one proposed simple pure pair; no simplest-equilibrium claim."""
    a = int(certificate["simplest_response_A"]["index"])
    b = int(certificate["simplest_response_B"]["index"])
    directory = out / "simple-pair"
    directory.mkdir(parents=True, exist_ok=True)
    result_path = out / "simple_pair.json"
    identity = digest_json({"run": fingerprint, "a": a, "b": b, "epsilon": epsilon})
    if result_path.exists():
        old = read_json(result_path)
        if old["fingerprint"] != identity:
            raise ValueError("Simple-pair checkpoint belongs to a different candidate")
        if old["status"] in ("certified_finite_sample", "failed_bound"):
            return old
    result = {"fingerprint": identity, "status": "budget_exhausted",
              "policy_A": space.policies[a].tolist(), "policy_B": space.policies[b].tolist(),
              "index_A": a, "index_B": b, "epsilon": epsilon,
              "pure_gap": None, "unilateral_regret_A": None, "unilateral_regret_B": None,
              "scope": "This pure pair versus every declared deviation on fixed sample",
              "globally_simplest_equilibrium_proven": False}
    columns = PayoffColumns(evaluator, space.policies, out / "payoff-columns",
                            fingerprint, chunk_size)
    def report(event):
        row = {"phase": "check_simple_pair", **event}
        atomic_json(out / "progress.json", row)
        with (out / "progress.jsonl").open("a") as stream:
            stream.write(json.dumps(row, allow_nan=False) + "\n")
        print(json.dumps(row, allow_nan=False), flush=True)
    ra = full_response(evaluator, space, np.array([b]), np.array([1.]), 0,
                       directory / "response-A", fingerprint, deadline, chunk_size,
                       report, columns)
    if not ra["complete"]:
        atomic_json(result_path, result)
        return result
    rb = full_response(evaluator, space, np.array([a]), np.array([1.]), 1,
                       directory / "response-B", fingerprint, deadline, chunk_size,
                       report, columns)
    if not rb["complete"]:
        atomic_json(result_path, result)
        return result
    pair_value = float(evaluator.payoffs(space.policies[a:a+1], space.policies[b:b+1])[0])
    upper, lower = float(ra["best_value"]), float(rb["best_value"])
    if upper < pair_value - 1e-8 or lower > pair_value + 1e-8:
        raise ArithmeticError("Pure-pair response bounds are inconsistent")
    result.update(value=pair_value, lower=lower, upper=upper,
                  pure_gap=max(0., upper-lower),
                  unilateral_regret_A=max(0., upper-pair_value),
                  unilateral_regret_B=max(0., pair_value-lower),
                  best_response_A=int(ra["best_index"]),
                  best_response_B=int(rb["best_index"]))
    result["status"] = "certified_finite_sample" if result["pure_gap"] <= epsilon else "failed_bound"
    atomic_json(result_path, result)
    report({"status": result["status"], "pure_gap": result["pure_gap"],
            "unilateral_regret_A": result["unilateral_regret_A"],
            "unilateral_regret_B": result["unilateral_regret_B"]})
    return result


def frozen_model():
    spec = importlib.util.spec_from_file_location("frozen_v5", ROOT / "versions/v5/optimize.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--env", default="baseline")
    parser.add_argument("--paths", type=int, default=64)
    parser.add_argument("--years", type=int, default=100)
    parser.add_argument("--seed", type=int, default=20261211)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--minutes", type=float, default=180.)
    parser.add_argument("--epsilon", type=float, default=1e-4)
    parser.add_argument("--simple-epsilon", type=float, default=1e-3)
    parser.add_argument("--chunk-size", type=int, default=256)
    parser.add_argument("--max-rounds", type=int, default=100)
    parser.add_argument("--validation-paths", type=int, default=4096)
    parser.add_argument("--check-simple-pair", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args(argv)
    if min(args.paths, args.years, args.workers, args.chunk_size) < 1:
        parser.error("paths, years, workers and chunk-size must be positive")
    with exclusive_run(args.out):
        run_cli(args)


def run_cli(args):
    deadline = time.monotonic() + args.minutes * 60.
    from .fast_v5 import Evaluator
    from .policy_space import build_policy_space
    space = build_policy_space(args.env)
    model = frozen_model()
    initial = list(dict.fromkeys(space.index_of(p) for p in model.seed_pool()))
    settings = {"schema": SCHEMA, "env": args.env, "paths": args.paths,
                "years": args.years, "seed": args.seed, "epsilon": args.epsilon,
                "simple_epsilon": args.simple_epsilon,
                "code_sha256": code_fingerprint(),
                "policy_space_sha256": space.signature_sha256,
                "numpy": np.__version__, "scipy": scipy.__version__,
                "python": platform.python_version(),
                "platform": platform.platform(), "libc": list(platform.libc_ver()),
                "compiler": subprocess.run([os.environ.get("CXX", "g++"), "--version"],
                    capture_output=True, text=True, check=True).stdout,
                "raw_policies": int(space.raw_count),
                "canonical_policies": len(space.policies),
                "complexity_names": list(space.complexity_names),
                "objective": "discounted relative log GDP; zero-sum game",
                "scope": "Complete finite v5 GRID, fixed finite sample; not all possible societal rules"}
    fingerprint = digest_json(settings)
    manifest_path = args.out / "manifest.json"
    if manifest_path.exists():
        if not args.resume:
            raise FileExistsError("Run directory exists; use --resume")
        if read_json(manifest_path).get("fingerprint") != fingerprint:
            raise ValueError("Refusing resume after source/input changes")
    else:
        if args.resume:
            raise FileNotFoundError("No manifest to resume")
        atomic_json(manifest_path, {**settings, "fingerprint": fingerprint})
    evaluator = Evaluator(args.env, paths=args.paths, seed=args.seed,
                          horizon=args.years, workers=args.workers)
    state = run_game(evaluator, space, args.out, fingerprint, initial,
                     args.epsilon, args.simple_epsilon,
                     max(0., (deadline-time.monotonic())/60.),
                     args.max_rounds, args.chunk_size, args.resume)
    if state["status"] == "certified_finite_sample" and args.check_simple_pair:
        check_simple_pair(evaluator, space, state["latest_full_certificate"], args.out,
                          fingerprint, args.epsilon, deadline, args.chunk_size)
    if state["status"] == "certified_finite_sample" and args.validation_paths:
        fresh_seed = args.seed + 991237
        fresh = Evaluator(args.env, paths=args.validation_paths, seed=fresh_seed,
                          horizon=args.years, workers=args.workers)
        validation(fresh, space, state["latest_full_certificate"], args.out,
                   fresh_seed, args.validation_paths)


if __name__ == "__main__":
    main()
