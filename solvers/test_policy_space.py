"""Checks for lossless, action-based enumeration of the original v5 grid."""
import itertools
import unittest

import numpy as np

try:
    from . import policy_space as ps
except ImportError:
    import policy_space as ps


class PolicySpaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.space = ps.build_policy_space("baseline")

    def test_counts_and_coverage(self):
        self.assertEqual(self.space.raw_count, 1_822_500)
        self.assertEqual(self.space.count, 497_404)
        self.assertEqual(int(self.space.multiplicity.sum()), self.space.raw_count)
        self.assertGreater(int(self.space.multiplicity.min()), 0)
        for env, expected in (("easy_agreement", 671_554), ("hard_agreement", 497_404),
                              ("expensive_switch", 608_616), ("expensive_credit", 497_404),
                              ("no_threshold_jumps", 497_404)):
            other = ps.build_policy_space(env)
            self.assertEqual(other.count, expected, env)
            self.assertEqual(int(other.multiplicity.sum()), other.raw_count, env)

    def test_all_institution_fragments_match_reference_actions(self):
        c = ps._V5.config("baseline")
        eta = ps._V5.etas(c)
        observations = list(itertools.product((0, 1), (0, 1), (-1, 0, 1, 2)))
        near, z, prev = np.array(observations).T
        y = np.full(16, 100.)
        h = e = np.ones(16)
        d = np.where(near, ps._V5.TARGET[0] - .5, 0.)
        for modes in itertools.product(range(3), repeat=4):
            for margin in ps._V5.GRID[5]:
                parts = modes + (margin,)
                policy = modes + (2, margin, 0., 0., 0., 0.)
                actual, actual_near = ps._V5.policy_action(
                    policy, y, h, e, d, np.zeros(16), z, prev, eta, c)
                self.assertEqual(tuple(actual), ps._institution_table(parts, c, eta))
                np.testing.assert_array_equal(actual_near, near.astype(bool))

    def test_all_credit_fragments_use_exact_float_outputs(self):
        near = np.array([False, False, True, True])
        behind = np.array([False, True, False, True])
        cap = ps._V5.BASE["annual_cap"]
        for parts in itertools.product(*ps._V5.GRID[6:]):
            rates = np.clip(parts[0] + parts[1] * near + parts[2] * behind, 0, cap)
            key, foreign = ps._credit_table(parts, cap)
            self.assertEqual(key, tuple(float(v).hex() for v in rates))
            self.assertEqual(float.fromhex(foreign), parts[3] if any(rates) else 0.)

    def test_index_and_canonical_representatives(self):
        rng = np.random.default_rng(74621)
        for idx in rng.integers(0, self.space.count, size=1_000):
            self.assertEqual(self.space.index_of(self.space.policies[idx]), idx)
        for _ in range(2_000):
            policy = tuple(g[int(rng.integers(len(g)))] for g in ps._V5.GRID)
            idx = self.space.index_of(policy)
            self.assertEqual(ps.canonical_signature(policy),
                             ps.canonical_signature(self.space.policies[idx]))
        for policy in ps._V5.seed_pool():
            idx = self.space.index_of(policy)
            self.assertEqual(ps.canonical_signature(policy),
                             ps.canonical_signature(self.space.policies[idx]))

    def test_raw_and_representative_simulations_are_identical(self):
        rng = np.random.default_rng(48215)
        opponent = ps._V5.fixed(1, 2, .12, .5)
        for case in range(20):
            policy = tuple(g[int(rng.integers(len(g)))] for g in ps._V5.GRID)
            canonical = tuple(self.space.policies[self.space.index_of(policy)])
            # Compare whole simulation outputs, not only the optimization score.
            for left, right in ((policy, canonical),):
                a = ps._V5.simulate(left, opponent, "baseline", 8, 1024 + case, 20)
                b = ps._V5.simulate(right, opponent, "baseline", 8, 1024 + case, 20)
                self.assertEqual(a, b)

    def test_simplicity_is_observable_action_complexity(self):
        constant = ps._V5.fixed(1, 1)
        climate = ps._V5.fixed(1, 2)
        mixed = ps._V5.fixed(1, 2, .12, .5)
        self.assertEqual(tuple(self.space.complexity[self.space.index_of(constant)]), (0, 1, 1, 0))
        self.assertEqual(tuple(self.space.complexity[self.space.index_of(climate)]), (1, 2, 1, 0))
        self.assertEqual(tuple(self.space.complexity[self.space.index_of(mixed)]), (1, 2, 1, 2))

    def test_all_729_institutional_policies_have_bellman_certificate(self):
        try:
            from .institution_certificate import enumerate_institutions
        except ImportError:
            from institution_certificate import enumerate_institutions
        for env in ps._V5.ENV:
            result = enumerate_institutions(env)
            self.assertEqual(result["evaluated_policy_count"], 729)
            self.assertLess(result["bellman_residual"], 1e-11)
            self.assertLess(result["reference_difference"], 1e-10)
        self.assertEqual(enumerate_institutions()["policy"], [[1, 1, 1], [2, 2, 2]])


if __name__ == "__main__":
    unittest.main()
