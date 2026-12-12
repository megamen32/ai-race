"""Exact arithmetic for the finite v9 political game.

Configuration decimals are rational model parameters. Explicit floating inputs
are instead their exact binary64 values. Integer project bias keeps the entire
finite game rational; unsupported or impractically large games fail explicitly.
Only exported/reporting arrays are rounded to binary64.
"""
from __future__ import annotations

from collections import OrderedDict
from fractions import Fraction
from functools import lru_cache
from math import lcm

import numpy as np

from versions.v7.politics import sequential_outcome

MAX_RECIPIENT_BIAS = 10000
MAX_EXACT_WORK_BYTES = 512*1024*1024
_POWER_CACHE = OrderedDict()


def decimal_fraction(value):
    """Interpret a JSON-style decimal parameter, without a float polynomial."""
    return value if isinstance(value, Fraction) else Fraction(str(value))


def binary_fraction(value):
    """Preserve an explicit Fraction/integer or the exact supplied float atom."""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, (int, np.integer)):
        return Fraction(int(value))
    if isinstance(value, str):
        return Fraction(value)
    return Fraction.from_float(float(value))


def rate_fractions(config):
    """Canonical acceptance/execution rates from the decimal consent model."""
    p = tuple(map(decimal_fraction, config['p']))
    rho, uplift, cap = map(decimal_fraction,
                          (config['common'], config['uplift'], config['consent_cap']))

    def consent(value):
        return rho*value+(1-rho)*value**3*(3*value*value*(1-value)+value**3)

    alpha = tuple((consent(value), consent(max(value, min(cap, value+uplift))),
                   decimal_fraction(config['center_accept'][z]))
                  for z, value in enumerate(p))
    execution = tuple((decimal_fraction(config['other_execute']),
                       decimal_fraction(config['other_execute']),
                       decimal_fraction(config['center_execute'][z])) for z in range(2))
    return alpha, execution


def rates(config):
    """Correctly rounded binary64 exports of the canonical exact rates."""
    return tuple(np.array([[float(value) for value in row] for row in matrix])
                 for matrix in rate_fractions(config))


def integer_bias(value):
    message = ('recipient_bias must be an integer from 0 to 10000 '
               'for exact political optimization')
    try:
        value = decimal_fraction(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(message) from exc
    if value.denominator != 1 or not 0 <= value <= MAX_RECIPIENT_BIAS:
        raise ValueError(message)
    return int(value)


@lru_cache(maxsize=4)
def _project_rows(states, projects, bias):
    rows = []
    for controls in states:
        raw = [controls[donor]*controls[recipient]**bias for donor, recipient in projects]
        total = sum(raw)
        rows.append(tuple(Fraction(weight, total) for weight in raw))
    return tuple(rows)


def project_fractions(states, projects, bias):
    return _project_rows(tuple(tuple(int(value) for value in row) for row in states),
                         tuple(projects), integer_bias(bias))


def project_arrays(rows):
    probability, cdf = [], []
    for row in rows:
        probability.append([float(value) for value in row])
        cumulative = Fraction(0)
        rounded = []
        for value in row:
            cumulative += value
            rounded.append(float(cumulative))
        cdf.append(rounded)
    return np.ascontiguousarray(probability), np.ascontiguousarray(cdf)


def scaled_floats(numerators, denominator):
    """CPython integer true division rounds the rational result once."""
    return np.fromiter((int(value)/denominator for value in numerators.flat), dtype=float,
                       count=numerators.size).reshape(numerators.shape)


def scaled_float_bounds(numerators, denominator, rounded):
    """Tight binary64 enclosure, proved by integer cross multiplication.

    An exactly representable rational gets a point interval. Otherwise the two
    neighboring floats bracket it, including nonzero rationals rounding to zero.
    """
    lower, upper = rounded.copy(), rounded.copy()
    below, above = np.nextafter(rounded, -np.inf), np.nextafter(rounded, np.inf)
    lo, hi, down, up = (array.ravel() for array in (lower, upper, below, above))
    for i, (numerator, value) in enumerate(zip(numerators.flat, rounded.flat)):
        fn, fd = float(value).as_integer_ratio()
        represented, exact = fn*denominator, int(numerator)*fd
        if represented < exact:
            hi[i] = up[i]
        elif represented > exact:
            lo[i] = down[i]
    return lower, upper


def _coefficients(game):
    success = tuple(tuple(a*e for a, e in zip(arow, erow))
                    for arow, erow in zip(game.exact_alpha, game.exact_execution))
    pd = lcm(*(value.denominator for row in success for value in row))
    pn = np.array([[value.numerator*(pd//value.denominator) for value in row]
                   for row in success], dtype=object)
    beta, stay = game.exact_discount, game.exact_persistence
    qd = 1
    for row in game.exact_project_probability:
        for value in row:
            qd = lcm(qd, value.denominator)
            if qd.bit_length() > 1_000_000:
                raise ValueError('exact political game has an impractical project denominator; '
                                 'reduce grid or recipient_bias')
    qn = np.array([[value.numerator*(qd//value.denominator) for value in row]
                   for row in game.exact_project_probability], dtype=object)
    return success, pd, pn, beta, stay, qd, qn


def _guard_scale(game, pd, beta, stay, qd):
    # Include the exact values, gains and temporary work, not only float exports.
    bits = ((pd*stay.denominator*beta.denominator*qd).bit_length()*game.future_steps
            + (game.grid*pd*4*stay.denominator*beta.denominator).bit_length())
    count = game.G*3*2*game.S*3*(1+game.P)
    estimated = 2*count*(36+(bits+7)//8)
    if estimated > MAX_EXACT_WORK_BYTES:
        raise ValueError('exact political game exceeds the 512 MiB work budget; '
                         'reduce rule count, grid, horizon or recipient_bias')


def _solve_rows(game, selectors, coefficients):
    _, pd, pn, beta, stay, qd, qn = coefficients
    G, S, P = len(selectors), game.S, game.P
    unit = game.states.astype(object)
    coordinator = np.array([[int(value) for value in row] for row in game.coordinator], dtype=object)
    V = np.zeros((G, 3, 2, S, 3), dtype=object)
    denominator = 1
    rights_denominator = game.grid*pd*4
    policy = np.full((G, 3, 2, S, P), 3, dtype=np.int8)
    static = {}
    for z in range(2):
        for project in range(P):
            next_state = game.transitions[:, project]
            cid = selectors[:, z, :, project]
            authority = np.array([0, 1, 2, 0, 1, 2, 0, 1, 2], dtype=object)[cid]
            base = unit[:, None, :]*pd+pn[z][None, :, None]*(unit[next_state]-unit)[:, None, :]
            rights = np.broadcast_to(base, (G, S, 3, 3)).copy()*4
            rights[:, :, 2, :] = ((4-authority[:, :, None])*base[None, :, 2, :]
                                  +authority[:, :, None]*coordinator[None, :, :]*game.grid*pd)
            pause = np.broadcast_to(unit[None, :, None, :]*pd*4, (G, S, 1, 3))
            ballots = game.ballots[np.arange(S)[None, :], cid].reshape(G*S, 4, 4, 4)
            static[z, project] = np.concatenate((rights, pause), axis=2), ballots
    flat = np.arange(G*S)
    for _depth in range(game.future_steps):
        continuation_denominator = pd*stay.denominator*denominator*beta.denominator
        value_denominator = lcm(rights_denominator, continuation_denominator)
        rights_scale = value_denominator//rights_denominator
        continuation_scale = beta.numerator*(value_denominator//continuation_denominator)
        Vnew = np.zeros_like(V)
        for rotation in range(3):
            order = tuple((rotation+i) % 3 for i in range(3))
            nxt = (rotation+1) % 3
            for z in range(2):
                EV = (stay.numerator*V[:, nxt, z]
                      +(stay.denominator-stay.numerator)*V[:, nxt, 1-z])
                for project in range(P):
                    next_state = game.transitions[:, project]
                    continuation = ((pd-pn[z])[None, None, :, None]*EV[:, :, None, :]
                                    +pn[z][None, None, :, None]*EV[:, next_state, None, :])
                    continuation = np.concatenate((continuation, EV[:, :, None, :]*pd), axis=2)
                    rights, ballots = static[z, project]
                    values = (rights*rights_scale+continuation*continuation_scale).reshape(G*S, 4, 3)
                    chosen = sequential_outcome(ballots, values, order)
                    policy[:, rotation, z, :, project] = chosen.reshape(G, S)
                    Vnew[:, rotation, z] += (values[flat, chosen].reshape(G, S, 3)
                                             *qn[None, :, project, None])
        V, denominator = Vnew, value_denominator*qd
    return V, denominator, policy


def _gain_arrays(game, V, denominator):
    beta, stay = game.exact_discount, game.exact_persistence
    continuation_denominator = stay.denominator*denominator*beta.denominator
    gain_denominator = lcm(game.grid, continuation_denominator)
    unit_scale = gain_denominator//game.grid
    continuation_scale = beta.numerator*(gain_denominator//continuation_denominator)
    gains = np.empty((game.G, 3, 2, game.S, game.P, 3), dtype=object)
    unit = game.states.astype(object)
    for rotation in range(3):
        for z in range(2):
            EV = (stay.numerator*V[:, rotation, z]
                  +(stay.denominator-stay.numerator)*V[:, rotation, 1-z])
            for project in range(game.P):
                ns = game.transitions[:, project]
                gains[:, rotation, z, :, project] = (
                    (unit[ns]-unit)[None, :, :]*unit_scale
                    +(EV[:, ns]-EV)*continuation_scale)
    return gains, gain_denominator


def solve_power(game):
    """Exact backward induction; independent rules reuse cached solved rows."""
    if not game.future_steps:
        _guard_scale(game, 1, game.exact_discount, game.exact_persistence, 1)
        V = np.zeros((game.G, 3, 2, game.S, 3), dtype=object)
        policy = np.full((game.G, 3, 2, game.S, game.P), 3, dtype=np.int8)
        gains, gain_denominator = _gain_arrays(game, V, 1)
        return V, 1, policy, gains, gain_denominator
    coefficients = _coefficients(game)
    success, pd, _, beta, stay, qd, _ = coefficients
    _guard_scale(game, pd, beta, stay, qd)
    key = (game.grid, game.horizon, game.recipient_bias, beta, stay, success)
    if key not in _POWER_CACHE:
        _POWER_CACHE[key] = {}
        if len(_POWER_CACHE) > 2:
            _POWER_CACHE.popitem(last=False)
    _POWER_CACHE.move_to_end(key)
    cache = _POWER_CACHE[key]
    signatures = [selector.tobytes() for selector in game.selectors]
    missing = [i for i, signature in enumerate(signatures) if signature not in cache]
    if missing:
        V, denominator, policy = _solve_rows(game, game.selectors[missing], coefficients)
        V.setflags(write=False)
        policy.setflags(write=False)
        for row, index in enumerate(missing):
            cache[signatures[index]] = V[row], denominator, policy[row]
    V = np.stack([cache[signature][0] for signature in signatures])
    denominator = cache[signatures[0]][1]
    policy = np.stack([cache[signature][2] for signature in signatures])
    gains, gain_denominator = _gain_arrays(game, V, denominator)
    return V, denominator, policy, gains, gain_denominator
