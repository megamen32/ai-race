"""Independent benchmarks for the political-width experiment.

These are probability identities, not a surrogate for the dynamic political
game. More independent chances to try a project increase the probability of
*some* adoption, but need not increase the expected resource allocated to it.
All resource weights are supplied explicitly; this module never normalizes
them or adds resources when the number of actors changes.

``shared_beta_*`` describes a common latent signal P ~ Beta(alpha, beta),
conditional on which choices are independent Bernoulli(P). This differs from
drawing each actor's persistent type independently from that beta law: in the
latter case unconditional one-period choices are independent with probability
alpha / (alpha + beta). Neither construction identifies an interior optimum.

The pilot/unanimity example is deliberately a separate toy objective. Its
independent per-actor consent probability q is not a width penalty inserted
into the simulation and is not inferred from the number of actors.
"""
from __future__ import annotations

import math
from numbers import Integral
from typing import Iterable, NamedTuple


class ResourceMoments(NamedTuple):
    mean: float
    variance: float


class PilotOptimum(NamedTuple):
    """Global optimum on positive integer widths, including boundary cases.

    ``width is None`` and ``attained is False`` mean that the displayed score
    is only a supremum as width tends to infinity. A flat objective selects
    the smallest width, one, without claiming a unique optimum.
    """

    width: int | None
    score: float
    continuous_width: float | None
    attained: bool
    kind: str


def _probability(value: float, name: str) -> float:
    value = float(value)
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f'{name} must be a finite probability in [0,1]')
    return value


def _count(value: int, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, Integral) or value < minimum:
        raise ValueError(f'width must be an integer >= {minimum}')
    return int(value)


def _weights(values: Iterable[float]) -> tuple[float, ...]:
    weights = tuple(float(value) for value in values)
    if any(not math.isfinite(value) or value < 0 for value in weights):
        raise ValueError('resource weights must be finite and nonnegative')
    if not math.isfinite(math.fsum(weights)):
        raise ValueError('total resources must be finite')
    return weights


def _beta_shapes(alpha: float, beta: float) -> tuple[float, float]:
    alpha, beta = float(alpha), float(beta)
    if (not math.isfinite(alpha + beta) or alpha <= 0 or beta <= 0
            or not math.isfinite(alpha) or not math.isfinite(beta)):
        raise ValueError('finite positive beta shape parameters required')
    return alpha, beta


def independent_any_probability(probabilities: Iterable[float]) -> float:
    """P(any choice) = 1 - product_i(1-p_i), for independent choices.

    An empty collection has probability zero. Logarithms preserve accuracy
    for probabilities too small for floating-point ``1-p`` subtraction.
    """
    probabilities = tuple(_probability(p, 'p_i') for p in probabilities)
    if any(p == 1 for p in probabilities):
        return 1.
    return -math.expm1(math.fsum(math.log1p(-p) for p in probabilities))


def iid_any_probability(width: int, probability: float) -> float:
    """P(any choice) for ``width`` independent actors with common p."""
    width, probability = _count(width), _probability(probability, 'p')
    if width == 0 or probability == 0:
        return 0.
    if probability == 1:
        return 1.
    return -math.expm1(width * math.log1p(-probability))


def independent_resource_moments(
        weights: Iterable[float], probabilities: Iterable[float]) -> ResourceMoments:
    """Moments of X = sum_i w_i A_i for independent Bernoulli(p_i) choices.

    E[X] = sum_i w_i p_i and Var[X] = sum_i w_i^2 p_i(1-p_i).
    With total resource R and n equal shares, common p gives Rp and
    R^2 p(1-p)/n: width reduces variance while leaving the mean unchanged.
    """
    weights = _weights(weights)
    probabilities = tuple(_probability(p, 'p_i') for p in probabilities)
    if len(weights) != len(probabilities):
        raise ValueError('one choice probability per resource weight required')
    return ResourceMoments(
        math.fsum(w * p for w, p in zip(weights, probabilities)),
        math.fsum(w * w * p * (1 - p) for w, p in zip(weights, probabilities)),
    )


def shared_beta_any_probability(width: int, alpha: float, beta: float) -> float:
    """P(any) = 1 - B(alpha,beta+n) / B(alpha,beta).

    The beta ratio is evaluated as a rising-factorial product in logarithms,
    avoiding the cancellation of nearly equal log-gamma values.
    """
    width = _count(width)
    alpha, beta = _beta_shapes(alpha, beta)
    log_none = -math.fsum(math.log1p(alpha / (beta + k)) for k in range(width))
    return -math.expm1(log_none)


def shared_beta_resource_moments(
        weights: Iterable[float], alpha: float, beta: float) -> ResourceMoments:
    """Resource moments under one common beta signal.

    Let p = alpha/(alpha+beta), rho = 1/(alpha+beta+1), R = sum(w).
    Var[X] = p(1-p) ((1-rho) sum(w_i^2) + rho R^2).
    Thus even infinitely many small equal actors retain the common-signal
    variance R^2 p(1-p) rho. This correlation is not diversification.
    """
    weights = _weights(weights)
    alpha, beta = _beta_shapes(alpha, beta)
    probability = alpha / (alpha + beta)
    rho = 1 / (alpha + beta + 1)
    total = math.fsum(weights)
    square_sum = math.fsum(w * w for w in weights)
    variance = probability * (1 - probability) * ((1 - rho) * square_sum + rho * total * total)
    return ResourceMoments(total * probability, variance)


def pilot_unanimity_score(width: int, probability: float, consent: float) -> float:
    """Toy probability (1-(1-p)^n) q^n for independent pilot and veto events.

    The event needs at least one successful pilot and all n independent
    consents. Holding q fixed is an assumption of this example alone.
    """
    width = _count(width, minimum=1)
    consent = _probability(consent, 'q')
    return iid_any_probability(width, probability) * consent ** width


def pilot_unanimity_optimum(probability: float, consent: float) -> PilotOptimum:
    """Solve the toy objective globally over n = 1, 2, ... .

    For 0<p,q<1 its continuous stationary point is
    log(1 + b/a) / b, where a=-log(q), b=-log(1-p). It is the only interior
    maximum; the integer optimum is at one of its neighboring integers or
    at n=1. The result explicitly reports flat and unbounded boundary cases.
    """
    probability = _probability(probability, 'p')
    consent = _probability(consent, 'q')
    if probability == 0 or consent == 0:
        return PilotOptimum(1, 0., None, True, 'flat')
    if probability == 1:
        return PilotOptimum(1, consent, None, True, 'flat' if consent == 1 else 'minimum_width')
    if consent == 1:
        return PilotOptimum(None, 1., None, False, 'unattained_supremum')
    a, b = -math.log(consent), -math.log1p(-probability)
    continuous = math.log1p(b / a) / b
    low = max(1, math.floor(continuous))
    candidates = (low, max(1, math.ceil(continuous)))
    # In a numerical tie choose the smaller width without asserting uniqueness.
    width = max(candidates, key=lambda n: (pilot_unanimity_score(n, probability, consent), -n))
    return PilotOptimum(width, pilot_unanimity_score(width, probability, consent),
                        continuous, True, 'minimum_width' if width == 1 else 'interior')
