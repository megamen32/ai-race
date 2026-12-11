"""Lossless enumeration of the complete v5 policy grid.

Policies are identified by their actual action tables, never by sampled scores.
Only identical actions for every possible observation are merged.  IEEE double
credit rates are encoded with float.hex(); no rounding enters equivalence.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import importlib.util
import itertools
import json
from pathlib import Path
from typing import Any

import numpy as np


_PATH = Path(__file__).resolve().parents[1] / "versions" / "v5" / "optimize.py"
_SPEC = importlib.util.spec_from_file_location("policy_space_v5_reference", _PATH)
_V5 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_V5)

COMPLEXITY_NAMES = (
    "observed_factors", "institution_modes", "credit_levels", "funding_channels"
)
_PREVIOUS = (-1, 0, 1, 2)


def _institution_table(parts, c, eta):
    modes, margin = parts[:4], parts[4]
    result = []
    h, q, switch = c["overhead"], c["compensation"], c["switch"]
    for near, z, prev in itertools.product((0, 1), (0, 1), _PREVIOUS):
        mode = int(modes[z + 2 * near])
        if margin > 0 and prev >= 0 and mode != prev:
            advantage = (eta[z, mode] * (1 - h[mode] - q[mode] - switch)
                         - eta[z, prev] * (1 - h[prev] - q[prev]))
            if advantage < margin:
                mode = prev
        result.append(mode)
    return tuple(result)


def _credit_table(parts, cap):
    base, near_bonus, behind_bonus, foreign = parts
    # Preserve the evaluation order of v5.policy_action/simulate exactly.
    rates = tuple(float(np.clip(base + near_bonus * n + behind_bonus * b, 0, cap))
                  for n, b in itertools.product((0, 1), (0, 1)))
    return tuple(v.hex() for v in rates), float(foreign if any(rates) else 0).hex()


def canonical_signature(policy, env="baseline"):
    """Hashable action signature for a policy from the original GRID.

    The no-near signature has eight institutional entries and two credit rates;
    a near-sensitive signature has sixteen and four respectively.  Lookahead
    is zero exactly when near is impossible or irrelevant to both actions.
    """
    c = _V5.config(env)
    p = tuple(policy)
    institution = _institution_table(p[:4] + (p[5],), c, _V5.etas(c))
    rates, foreign = _credit_table(p[6:], c["annual_cap"])
    lookahead = p[4]
    independent = institution[:8] == institution[8:] and rates[:2] == rates[2:]
    if lookahead == 0 or independent:
        institution, rates, lookahead = institution[:8], rates[:2], 0
        if not any(float.fromhex(v) for v in rates):
            foreign = 0.0.hex()
    return (lookahead, institution, rates, foreign)


@dataclass
class _Group:
    representative: tuple
    multiplicity: int = 0


def _inst_score(p):
    # Prefer copying the far rule to inactive near cells, then no hysteresis.
    return (int(p[0] != p[2]) + int(p[1] != p[3]), int(p[4] != 0), p[4], *p[:4])


def _credit_score(p):
    return (int(p[1] != 0) + int(p[2] != 0), abs(p[1]) + abs(p[2]),
            int(p[3] not in (0, 1)), abs(p[0]), p[1], p[2], p[3])


def _add(groups, key, representative, score):
    if key not in groups:
        groups[key] = _Group(tuple(representative))
    group = groups[key]
    group.multiplicity += 1
    if score(representative) < score(group.representative):
        group.representative = tuple(representative)


def _institution_features(key):
    table = np.asarray(key).reshape(-1, 2, 4)
    climate = bool(np.any(table[:, 0, :] != table[:, 1, :]))
    previous = bool(np.any(table != table[:, :, :1]))
    near = len(table) == 2 and bool(np.any(table[0] != table[1]))
    return int(climate), int(previous), int(near), len(set(key))


def _credit_features(key):
    rates_hex, foreign_hex = key
    rates = [float.fromhex(v) for v in rates_hex]
    behind = rates[0] != rates[1] or (len(rates) == 4 and rates[2] != rates[3])
    near = len(rates) == 4 and rates[:2] != rates[2:]
    foreign = float.fromhex(foreign_hex)
    channels = 0 if not any(rates) else (1 if foreign in (0, 1) else 2)
    return int(behind), int(near), len(set(rates)), channels


@dataclass
class PolicySpace:
    policies: np.ndarray
    multiplicity: np.ndarray
    complexity: np.ndarray
    env: str
    raw_count: int
    signature_sha256: str
    _far_i: dict
    _far_c: dict
    _full_i: dict
    _full_c: dict
    _ind_i: np.ndarray
    _ind_c: np.ndarray
    _positive_lookaheads: tuple
    _positive_block_size: int

    complexity_names = COMPLEXITY_NAMES

    @property
    def count(self):
        return len(self.policies)

    def __len__(self):
        return self.count

    def index_of(self, policy):
        lookahead, institution, rates, foreign = canonical_signature(policy, self.env)
        credit = (rates, foreign)
        if lookahead == 0:
            return self._far_i[institution] * len(self._far_c) + self._far_c[credit]
        i, j = self._full_i[institution], self._full_c[credit]
        position = i * len(self._full_c) - int(self._ind_i[:i].sum()) * int(self._ind_c.sum())
        position += j - (int(self._ind_c[:j].sum()) if self._ind_i[i] else 0)
        return (len(self._far_i) * len(self._far_c)
                + self._positive_lookaheads.index(lookahead) * self._positive_block_size + position)

    def summary(self):
        return dict(environment=self.env, raw_policies=self.raw_count,
                    distinct_policies=self.count, multiplicity_sum=int(self.multiplicity.sum()),
                    reduction_factor=self.raw_count / self.count,
                    signature_sha256=self.signature_sha256,
                    complexity_names=list(self.complexity_names),
                    equivalence="Exact action tables, including IEEE-float credit rates; no sampled pruning")


def build_policy_space(env="baseline"):
    c = _V5.config(env)
    eta = _V5.etas(c)
    grid = _V5.GRID
    full_i, far_i, full_c, far_c = {}, {}, {}, {}
    for modes in itertools.product(*grid[:4]):
        for margin in grid[5]:
            p = modes + (margin,)
            key = _institution_table(p, c, eta)
            _add(full_i, key, p, _inst_score)
            _add(far_i, key[:8], p, _inst_score)
    for p in itertools.product(*grid[6:]):
        key = _credit_table(p, c["annual_cap"])
        _add(full_c, key, p, _credit_score)
        rates, foreign = key
        far_key = (rates[:2], foreign if any(float.fromhex(v) for v in rates[:2]) else 0.0.hex())
        _add(far_c, far_key, p, _credit_score)

    ik, fk = sorted(full_i), sorted(far_i)
    ck, gk = sorted(full_c), sorted(far_c)
    ind_i = np.array([key[:8] == key[8:] for key in ik])
    ind_c = np.array([key[0][:2] == key[0][2:] for key in ck])
    full_ind_i = {key[:8]: full_i[key].multiplicity for key in ik if key[:8] == key[8:]}
    full_ind_c = {(key[0][:2], key[1]): full_c[key].multiplicity for key in ck if key[0][:2] == key[0][2:]}
    positive = tuple(v for v in grid[4] if v != 0)
    block_size = len(ik) * len(ck) - int(ind_i.sum() * ind_c.sum())
    far_size = len(fk) * len(gk)
    total = far_size + len(positive) * block_size
    policies = np.empty((total, 10), dtype=np.float64)
    multiplicity = np.empty(total, dtype=np.int64)
    complexity = np.empty((total, len(COMPLEXITY_NAMES)), dtype=np.uint8)

    far_credit_rep = np.array([far_c[key].representative for key in gk], dtype=float)
    far_credit_mult = np.array([far_c[key].multiplicity for key in gk], dtype=np.int64)
    far_credit_ind_mult = np.array([full_ind_c.get(key, 0) for key in gk], dtype=np.int64)
    far_credit_features = np.array([_credit_features(key) for key in gk], dtype=np.uint8)
    pos = 0
    for key in fk:
        sl = slice(pos, pos + len(gk))
        rep = far_i[key].representative
        policies[sl, :4] = rep[:4]
        policies[sl, 4:6] = (0, rep[4])
        policies[sl, 6:] = far_credit_rep
        multiplicity[sl] = (far_i[key].multiplicity * far_credit_mult
                           + len(positive) * full_ind_i.get(key, 0) * far_credit_ind_mult)
        z, prev, near, modes = _institution_features(key)
        complexity[sl, 0] = z + prev + far_credit_features[:, 0]
        complexity[sl, 1] = modes
        complexity[sl, 2:] = far_credit_features[:, 2:]
        pos += len(gk)

    credit_rep = np.array([full_c[key].representative for key in ck], dtype=float)
    credit_mult = np.array([full_c[key].multiplicity for key in ck], dtype=np.int64)
    credit_features = np.array([_credit_features(key) for key in ck], dtype=np.uint8)
    # Construct one positive-lookahead block and copy it for the other thresholds.
    block_start = pos
    for i, key in enumerate(ik):
        selected = ~ind_c if ind_i[i] else np.ones(len(ck), dtype=bool)
        n = int(selected.sum())
        sl = slice(pos, pos + n)
        rep = full_i[key].representative
        policies[sl, :4] = rep[:4]
        policies[sl, 4:6] = (positive[0], rep[4])
        policies[sl, 6:] = credit_rep[selected]
        multiplicity[sl] = full_i[key].multiplicity * credit_mult[selected]
        z, prev, near, modes = _institution_features(key)
        cf = credit_features[selected]
        complexity[sl, 0] = z + prev + cf[:, 0] + np.logical_or(near, cf[:, 1])
        complexity[sl, 1] = modes
        complexity[sl, 2:] = cf[:, 2:]
        pos += n
    assert pos - block_start == block_size
    for lookahead in positive[1:]:
        sl = slice(pos, pos + block_size)
        policies[sl] = policies[block_start:block_start + block_size]
        policies[sl, 4] = lookahead
        multiplicity[sl] = multiplicity[block_start:block_start + block_size]
        complexity[sl] = complexity[block_start:block_start + block_size]
        pos += block_size
    raw_count = int(np.prod([len(g) for g in grid]))
    assert pos == total and int(multiplicity.sum()) == raw_count
    digest = hashlib.sha256()
    digest.update(json.dumps(dict(env=env, config=c, grid=[list(g) for g in grid]), sort_keys=True).encode())
    digest.update(policies.tobytes())
    digest.update(multiplicity.tobytes())
    return PolicySpace(policies, multiplicity, complexity, env, raw_count, digest.hexdigest(),
                       {key: i for i, key in enumerate(fk)}, {key: i for i, key in enumerate(gk)},
                       {key: i for i, key in enumerate(ik)}, {key: i for i, key in enumerate(ck)},
                       ind_i, ind_c, positive, block_size)

