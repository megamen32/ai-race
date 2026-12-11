"""Solver guarantees tested on complete games with known or dense LP answers."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from solvers.exhaustive import (PayoffColumns, check_simple_pair, exclusive_run,
                                compact_mixture, full_response, read_json,
                                run_game, simplest_response, solve_matrix)


def small_space(n):
    policies = np.zeros((n, 10))
    policies[:, 0] = np.arange(n)
    return SimpleNamespace(policies=policies, multiplicity=np.arange(1, n + 1),
                           raw_count=n * (n + 1) // 2,
                           complexity=np.column_stack((np.arange(n), np.ones((n, 3)))).astype(int))


class MatrixEvaluator:
    def __init__(self, matrix):
        self.matrix = np.asarray(matrix, dtype=float)
        self.evaluations = 0

    def payoffs(self, pa, pb):
        self.evaluations += len(pa)
        return self.matrix[pa[:, 0].astype(int), pb[:, 0].astype(int)]


class ExhaustiveTest(unittest.TestCase):
    def test_lp_known_mixed_games_and_negative_values(self):
        for matrix, value in [(np.array([[1., -1.], [-1., 1.]]), 0.),
                              (np.array([[0., -1., 1.], [1., 0., -1.], [-1., 1., 0.]]), 0.),
                              (np.array([[-7., -4.], [-2., -3.]]), -3.)]:
            game = solve_matrix(matrix)
            self.assertAlmostEqual(game["value"], value)
            self.assertLessEqual(game["gap"], 1e-10)
            self.assertGreaterEqual(float(game["x"].min()), 0.)
            self.assertGreaterEqual(float(game["y"].min()), 0.)

    def test_complete_oracles_match_full_dense_game(self):
        rng = np.random.default_rng(42)
        for matrix in [np.array([[0., -1., 1.], [1., 0., -1.], [-1., 1., 0.]]),
                       rng.normal(size=(5, 5)), rng.normal(size=(7, 7))]:
            with tempfile.TemporaryDirectory() as temporary:
                state = run_game(MatrixEvaluator(matrix), small_space(len(matrix)),
                                 Path(temporary), "test-fingerprint", [0],
                                 epsilon=1e-9, chunk_size=2, max_rounds=20)
                self.assertEqual(state["status"], "certified_finite_sample")
                cert = state["latest_full_certificate"]
                full = solve_matrix(matrix)
                self.assertLessEqual(cert["gap"], 1e-9)
                self.assertLessEqual(cert["lower"], full["value"] + 1e-9)
                self.assertGreaterEqual(cert["upper"], full["value"] - 1e-9)
                x, y = np.zeros(len(matrix)), np.zeros(len(matrix))
                for row in cert["mix_A"]:
                    x[row["index"]] = row["weight"]
                for col in cert["mix_B"]:
                    y[col["index"]] = col["weight"]
                # Direct dense independent exploitability check.
                gap = float(np.max(matrix @ y) - np.min(x @ matrix))
                self.assertAlmostEqual(gap, cert["gap"])

    def test_interrupted_scan_resumes_only_remaining_chunks(self):
        space = small_space(5)
        matrix = np.arange(25.).reshape(5, 5)
        evaluator = MatrixEvaluator(matrix)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            class Interrupted(Exception):
                pass
            def stop_after_first_chunk(state):
                raise Interrupted()
            with self.assertRaises(Interrupted):
                full_response(evaluator, space, np.array([1, 4]), np.array([.3, .7]),
                              0, directory, "same", chunk_size=2,
                              notify=stop_after_first_chunk)
            self.assertEqual(read_json(directory / "scan.json")["completed"], 2)
            self.assertEqual(evaluator.evaluations, 4)
            result = full_response(evaluator, space, np.array([1, 4]), np.array([.3, .7]),
                                   0, directory, "same", chunk_size=2)
            self.assertTrue(result["complete"])
            self.assertEqual(evaluator.evaluations, 10)
            np.testing.assert_allclose(result["scores"], .3 * matrix[:, 1] + .7 * matrix[:, 4])
            self.assertEqual(result["state"]["raw_covered"], space.raw_count)
            with self.assertRaisesRegex(ValueError, "different mixture"):
                full_response(evaluator, space, np.array([1, 4]), np.array([.4, .6]),
                              0, directory, "same")

    def test_incomplete_scan_and_budget_stop_have_no_certificate(self):
        evaluator = MatrixEvaluator(np.eye(3))
        space = small_space(3)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            partial = full_response(evaluator, space, np.array([1]), np.array([1.]),
                                    0, root / "scan", "fingerprint", deadline=0.)
            self.assertFalse(partial["complete"])
            self.assertIsNone(partial["best_value"])
            self.assertEqual(evaluator.evaluations, 0)
            result = run_game(evaluator, space, root / "game", "fingerprint", [0], minutes=0.)
            self.assertEqual(result["status"], "budget_exhausted")
            self.assertIsNone(result["latest_full_certificate"])
            with self.assertRaisesRegex(ValueError, "fingerprint changed"):
                run_game(evaluator, space, root / "game", "other", [0], resume=True)
            completed = run_game(evaluator, space, root / "game", "fingerprint", [0], resume=True)
            self.assertEqual(completed["status"], "certified_finite_sample")

    def test_positive_support_is_never_truncated(self):
        indices, weights = compact_mixture([7, 9, 11], np.array([1. - 1e-12, 0., 1e-12]))
        self.assertEqual(indices.tolist(), [7, 11])
        self.assertEqual(weights[-1], 1e-12)

    def test_payoff_columns_reused_across_different_mixtures(self):
        matrix = np.arange(25.).reshape(5, 5)
        evaluator, space = MatrixEvaluator(matrix), small_space(5)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            columns = PayoffColumns(evaluator, space.policies, root / "columns", "run", 2)
            first = full_response(evaluator, space, np.array([1, 4]), np.array([.3, .7]),
                                  0, root / "round0", "run", chunk_size=2, columns=columns)
            self.assertTrue(first["complete"])
            self.assertEqual(evaluator.evaluations, 10)
            columns = PayoffColumns(evaluator, space.policies, root / "columns", "run", 2)
            second = full_response(evaluator, space, np.array([1, 4]), np.array([.8, .2]),
                                   0, root / "round1", "run", chunk_size=2, columns=columns)
            self.assertEqual(evaluator.evaluations, 10)
            np.testing.assert_allclose(second["scores"], .8 * matrix[:, 1] + .2 * matrix[:, 4])

    def test_simplicity_is_secondary_not_a_changed_objective(self):
        space = small_space(4)
        scores = np.array([.97, .99, .9995, 1.])
        result = simplest_response(space, scores, 0, .001)
        self.assertEqual(result["index"], 2)
        self.assertAlmostEqual(result["loss_to_best_response"], .0005)
        exact = simplest_response(space, scores, 0, 0.)
        self.assertEqual(exact["index"], 3)

    def test_run_lock_rejects_concurrent_writer_and_releases(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            with exclusive_run(path):
                with self.assertRaisesRegex(RuntimeError, "already owns"):
                    with exclusive_run(path):
                        self.fail("second writer acquired the lock")
            with exclusive_run(path):
                pass

    def test_simple_pair_has_global_deviation_check_and_partial_resume(self):
        fixtures = [(np.array([[2., 1.], [3., 0.]]), 0, 1, "certified_finite_sample", 0.),
                    (np.array([[1., -1.], [-1., 1.]]), 0, 0, "failed_bound", 2.)]
        for matrix, a, b, status, gap in fixtures:
            with tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary)
                evaluator, space = MatrixEvaluator(matrix), small_space(2)
                certificate = {"simplest_response_A": {"index": a},
                               "simplest_response_B": {"index": b}}
                partial = check_simple_pair(evaluator, space, certificate, path,
                                             "run", 1e-8, deadline=0.)
                self.assertEqual(partial["status"], "budget_exhausted")
                self.assertIsNone(partial["pure_gap"])
                result = check_simple_pair(evaluator, space, certificate, path,
                                            "run", 1e-8, chunk_size=1)
                self.assertEqual(result["status"], status)
                self.assertAlmostEqual(result["pure_gap"], gap)
                self.assertAlmostEqual(result["unilateral_regret_A"] +
                                       result["unilateral_regret_B"], gap)
                self.assertFalse(result["globally_simplest_equilibrium_proven"])


if __name__ == "__main__":
    unittest.main()
