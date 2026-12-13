"""Exact independent checks of width probability identities and toy boundaries."""
from __future__ import annotations

from fractions import Fraction
import itertools
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from versions.v10_width.analytical import (
    independent_any_probability, iid_any_probability, independent_resource_moments,
    shared_beta_any_probability, shared_beta_resource_moments,
    pilot_unanimity_score, pilot_unanimity_optimum,
)


class IndependentAdoptionBenchmarks(unittest.TestCase):
    def test_exact_outcome_enumeration_with_unequal_resources_and_types(self):
        weights = (Fraction(3, 5), Fraction(1, 4), Fraction(3, 20))
        ps = (Fraction(1, 20), Fraction(2, 5), Fraction(9, 10))
        total, any_mass, mean, second = (Fraction(0) for _ in range(4))
        for choices in itertools.product((0, 1), repeat=len(weights)):
            mass = math.prod(p if choice else 1-p for p, choice in zip(ps, choices))
            amount = sum(w * choice for w, choice in zip(weights, choices))
            total += mass
            any_mass += mass * any(choices)
            mean += mass * amount
            second += mass * amount * amount
        self.assertEqual(total, 1)
        self.assertAlmostEqual(independent_any_probability(ps), float(any_mass), places=15)
        observed = independent_resource_moments(weights, ps)
        self.assertAlmostEqual(observed.mean, float(mean), places=15)
        self.assertAlmostEqual(observed.variance, float(second-mean*mean), places=15)

    def test_fixed_total_resource_does_not_create_mean_width_gain(self):
        for width in (2, 3, 4, 6, 8, 12, 20):
            moments = independent_resource_moments([1/width]*width, [.2]*width)
            self.assertAlmostEqual(moments.mean, .2, places=15)
            self.assertAlmostEqual(moments.variance, .16/width, places=15)
        self.assertGreater(iid_any_probability(20, .2), iid_any_probability(2, .2))

    def test_concentration_affects_risk_but_not_mean_with_common_trust(self):
        even = independent_resource_moments([.5, .5], [.2, .2])
        concentrated = independent_resource_moments([.9, .1], [.2, .2])
        self.assertAlmostEqual(even.mean, concentrated.mean)
        self.assertGreater(concentrated.variance, even.variance)

    def test_resource_scale_is_preserved_instead_of_implicitly_normalized(self):
        unit = independent_resource_moments([.6, .25, .15], [.05, .4, .9])
        ten = independent_resource_moments([6, 2.5, 1.5], [.05, .4, .9])
        self.assertAlmostEqual(ten.mean, 10*unit.mean)
        self.assertAlmostEqual(ten.variance, 100*unit.variance)
        self.assertEqual(independent_resource_moments([], []), (0., 0.))

    def test_iid_and_heterogeneous_forms_agree_including_boundaries(self):
        for width in (0, 1, 2, 20, 1000):
            for probability in (0., 1e-20, .2, .9, 1.):
                self.assertAlmostEqual(iid_any_probability(width, probability),
                                       independent_any_probability([probability]*width), places=15)
        self.assertEqual(independent_any_probability([0., .3, 1.]), 1.)

    def test_tiny_probabilities_do_not_disappear_by_cancellation(self):
        self.assertAlmostEqual(iid_any_probability(20, 1e-20) / 2e-19, 1., places=15)

    def test_invalid_probability_resource_and_width_inputs_are_rejected(self):
        for probability in (-.01, 1.01, float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                independent_any_probability([1., probability])
        for width in (-1, 2.5, True):
            with self.assertRaises(ValueError):
                iid_any_probability(width, .2)
        for weights, ps in (([-.1, 1.1], [.2, .3]), ([1], []), ([math.inf], [.2])):
            with self.assertRaises(ValueError):
                independent_resource_moments(weights, ps)


class SharedSignalBenchmarks(unittest.TestCase):
    def test_uniform_common_signal_has_exact_any_probability(self):
        # Integral_0^1 (1-p)^n dp = 1/(n+1).
        for width in (0, 1, 2, 4, 20, 1000):
            self.assertAlmostEqual(shared_beta_any_probability(width, 1, 1), width/(width+1), places=15)

    def test_beta_assignment_integrals_match_resource_moments(self):
        # Integer beta shapes permit exact rational integration of every
        # assignment; this does not reuse the covariance identity under test.
        alpha, beta, width = 2, 3, 4
        weights = tuple(Fraction(i, 10) for i in (1, 2, 3, 4))
        norm = Fraction(math.factorial(alpha-1)*math.factorial(beta-1),
                        math.factorial(alpha+beta-1))
        total = any_mass = mean = second = Fraction(0)
        for choices in itertools.product((0, 1), repeat=width):
            k = sum(choices)
            mass = Fraction(math.factorial(alpha+k-1)*math.factorial(beta+width-k-1),
                            math.factorial(alpha+beta+width-1)) / norm
            amount = sum(w * choice for w, choice in zip(weights, choices))
            total += mass
            any_mass += mass * any(choices)
            mean += mass * amount
            second += mass * amount * amount
        self.assertEqual(total, 1)
        self.assertAlmostEqual(shared_beta_any_probability(width, alpha, beta), float(any_mass), places=15)
        moments = shared_beta_resource_moments(weights, alpha, beta)
        self.assertAlmostEqual(moments.mean, float(mean), places=15)
        self.assertAlmostEqual(moments.variance, float(second-mean*mean), places=15)

    def test_common_signal_limits_diversification(self):
        independent = independent_resource_moments([.1]*10, [.2]*10)
        common = shared_beta_resource_moments([.1]*10, 2, 8)
        self.assertAlmostEqual(common.mean, independent.mean)
        self.assertGreater(common.variance, independent.variance)
        self.assertLess(shared_beta_any_probability(10, 2, 8), iid_any_probability(10, .2))
        limit = .2*.8/11
        for width in (2, 20, 2000):
            moments = shared_beta_resource_moments([1/width]*width, 2, 8)
            self.assertGreater(moments.variance, limit)
            self.assertAlmostEqual(moments.variance-limit, .2*.8*(10/11)/width, places=15)

    def test_large_concentration_converges_to_independent_choices(self):
        self.assertAlmostEqual(shared_beta_any_probability(20, 2e8, 8e8),
                               iid_any_probability(20, .2), delta=2e-9)
        moments = shared_beta_resource_moments([.5, .5], 2e8, 8e8)
        self.assertAlmostEqual(moments.variance, .08, delta=2e-10)

    def test_shared_beta_resource_scaling_and_invalid_shapes(self):
        one = shared_beta_resource_moments([.6, .4], 2, 8)
        ten = shared_beta_resource_moments([6, 4], 2, 8)
        self.assertAlmostEqual(ten.mean, 10*one.mean)
        self.assertAlmostEqual(ten.variance, 100*one.variance)
        for alpha, beta in ((0, 1), (1, 0), (-1, 2), (math.nan, 2), (2, math.inf)):
            with self.assertRaises(ValueError):
                shared_beta_any_probability(4, alpha, beta)


class PilotUnanimityBenchmarks(unittest.TestCase):
    def test_requested_example_has_integer_optimum_five(self):
        optimum = pilot_unanimity_optimum(.2, .9)
        self.assertEqual(optimum.width, 5)
        self.assertTrue(optimum.attained)
        self.assertEqual(optimum.kind, 'interior')
        self.assertGreater(optimum.continuous_width, 5)
        self.assertLess(optimum.continuous_width, 6)
        scores = [pilot_unanimity_score(width, .2, .9) for width in range(1, 101)]
        self.assertEqual(scores.index(max(scores))+1, 5)
        self.assertAlmostEqual(optimum.score, (1-.8**5)*.9**5, places=15)

    def test_stationary_point_solution_agrees_with_independent_integer_scan(self):
        for probability, consent in itertools.product((.01, .2, .8), (.2, .5, .9, .99)):
            scores = [(1-(1-probability)**width)*consent**width for width in range(1, 2001)]
            expected = scores.index(max(scores))+1
            self.assertEqual(pilot_unanimity_optimum(probability, consent).width, expected)

    def test_no_veto_cost_has_no_finite_optimum(self):
        optimum = pilot_unanimity_optimum(.2, 1.)
        self.assertIsNone(optimum.width)
        self.assertFalse(optimum.attained)
        self.assertEqual(optimum.score, 1.)
        self.assertEqual(optimum.kind, 'unattained_supremum')
        self.assertLess(pilot_unanimity_score(3, .2, 1), pilot_unanimity_score(20, .2, 1))

    def test_flat_and_smallest_width_boundaries_are_not_called_interior(self):
        for probability, consent in ((0., .9), (.2, 0.), (1., 1.)):
            result = pilot_unanimity_optimum(probability, consent)
            self.assertEqual(result.width, 1)
            self.assertEqual(result.kind, 'flat')
            self.assertEqual(pilot_unanimity_score(1, probability, consent),
                             pilot_unanimity_score(20, probability, consent))
        for probability, consent in ((1., .9), (.8, .2)):
            result = pilot_unanimity_optimum(probability, consent)
            self.assertEqual(result.width, 1)
            self.assertEqual(result.kind, 'minimum_width')


if __name__ == '__main__':
    unittest.main()
