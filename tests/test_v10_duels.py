"""Meaningful accounting, game orientation, selection and live-kernel checks."""
from __future__ import annotations

from dataclasses import asdict
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/run_v10_duels.py"
spec = importlib.util.spec_from_file_location("duel_runner_under_test", SCRIPT)
duels = importlib.util.module_from_spec(spec); spec.loader.exec_module(duels)
SOURCE = Path(os.environ.get("V10_SOURCE_ROOT", str(ROOT)))
if not (SOURCE / "versions/v10/engine.py").is_file():
    SOURCE = ROOT.parent / "v10_work"


class DuelTests(unittest.TestCase):
    def test_player_two_deviates_along_columns(self):
        # Prisoners' dilemma. Wrongly maximizing player 1 along rows would
        # classify the wrong profiles as stable.
        game = np.array([[[3., 3.], [0., 5.]], [[5., 0.], [1., 1.]]])
        found = duels.empirical_nash(game)
        self.assertEqual([(r["row"], r["column"]) for r in found], [(1, 1)])
        matching_pennies = np.array([[[1., -1.], [-1., 1.]], [[-1., 1.], [1., -1.]]])
        self.assertEqual(duels.empirical_nash(matching_pennies), [])

    def test_catastrophe_is_minimized_separately(self):
        payoffs = np.zeros((2, 4, 2, 3))
        payoffs[0, :, :, 0] = 100; payoffs[1, :, :, 0] = 200
        payoffs[0, :, :, 2] = .25; payoffs[1, :, :, 2] = .75
        self.assertEqual(np.argmax(duels.utility_scores(payoffs, "gdp")[:, 0]), 1)
        self.assertEqual(np.argmax(duels.utility_scores(payoffs, "catastrophe")[:, 0]), 0)

    def test_quantile_difference_is_not_quantile_of_differences(self):
        payoffs = np.zeros((2, 4, 2, 3))
        payoffs[0, :, 0, 0] = [0, 0, 10, 10]
        payoffs[1, :, 0, 0] = [0, 10, 0, 10]
        interval = duels.Intervals(payoffs, 200, 20261212, 1, None)
        row = interval.one(0, 1, 0, "p5", 1)
        self.assertEqual(row["estimate"], 0)
        self.assertNotEqual(row["estimate"], float(np.quantile(payoffs[0, :, 0, 0] - payoffs[1, :, 0, 0], .05)))
        self.assertFalse(row["decisive"])

    def test_zero_observed_risk_is_not_zero_uncertainty(self):
        payoffs = np.zeros((2, 64, 2, 3))
        intervals = duels.Intervals(payoffs, 200, 7, 216, None)
        row = intervals.one(0, 1, 0, "catastrophe", 1)
        self.assertLess(row["lower"], 0)
        self.assertGreater(row["upper"], 0)
        identical = intervals.one(0, 0, 0, "catastrophe", 1)
        self.assertEqual(identical["lower"], 0)
        self.assertEqual(identical["upper"], 0)

    def test_map_quantile_at_256_paths_is_exploratory(self):
        payoffs = np.ones((2, 256, 2, 3))
        payoffs[0, :, 0, 0] = np.arange(256.)
        payoffs[1, :, 0, 0] = np.arange(256.) + 1
        row = duels.Intervals(payoffs, 2000, 71, 1, None).one(0, 1, 0, "p5", 1)
        self.assertAlmostEqual(row["expected_observations_per_tail"], 12.8)
        self.assertFalse(row["decisive"])
        self.assertTrue(row["exploratory"])

    def test_seed_domains_are_reproducible_and_disjoint(self):
        document = {"seeds": {"search": 1, "validation": 2, "final": 3}}
        first = duels.seed_splits(document, "deadbeef", 71)
        self.assertEqual(first, duels.seed_splits(document, "deadbeef", 71))
        self.assertEqual(len(set(first.values())), 4)
        self.assertFalse(set(first.values()) & {1, 2, 3})
        second = duels.seed_splits({"seeds": first}, "deadbeef", 71)
        self.assertFalse(set(first.values()) & set(second.values()))

    def test_ties_do_not_depend_on_input_order(self):
        scores = [2., 2. + 1e-12, 1.]
        ids = [8, 3, 1]
        chosen = duels.rank_candidates(scores, ids, 2, 1e-10)
        self.assertEqual([ids[i] for i in chosen], [3, 8])
        chosen = duels.rank_candidates(scores[::-1], ids[::-1], 2, 1e-10)
        self.assertEqual([ids[::-1][i] for i in chosen], [3, 8])

    @unittest.skipUnless((SOURCE / "versions/v10/engine.py").is_file(), "Full v10 source unavailable")
    def test_actual_kernel_small_three_by_three_run(self):
        api = duels.load_api(SOURCE.resolve())
        Config, _, _, Rule, catalog, _, _ = api
        rules = catalog(); lookup = {rule: i for i, rule in enumerate(rules)}
        chosen = {"D": Rule(q=.67, te=4), "T": Rule(decision="leader"),
                  "H": Rule(q=.67, a=.5, tau=1, qr=.51, te=4)}
        selections = {objective: {family: {"id": lookup[rule], "rule": rule.describe()}
                                  for family, rule in chosen.items()}
                      for objective in ("gdp", "race", "p5", "catastrophe")}
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary); selection = path / "selection.json"
            selection.write_text(json.dumps({"config": asdict(Config(years=3, horizon=1, symmetric_countries=True)),
                "selected": selections, "search_candidates": list(lookup.values())[:3],
                "seeds": {"search": 1, "validation": 2, "final": 3}}))
            process = subprocess.run([sys.executable, str(SCRIPT), "--source-root", str(SOURCE.resolve()),
                "--selection", str(selection), "--out", str(path / "out"), "--search-paths", "2",
                "--validation-paths", "2", "--final-paths", "4", "--bootstrap", "20", "--workers", "1"],
                text=True, capture_output=True, timeout=120)
            self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
            result_path = next((path / "out").glob("*/result.json"))
            result = json.loads(result_path.read_text())
            self.assertEqual(len(result["deviations"]), 4 * (36 + 18))
            self.assertFalse(result["global_nash_proven"])
            self.assertEqual(len(result["frozen_deviations"]), 4 * 6)
            for objective in result["matrices"].values():
                self.assertEqual(np.asarray(objective["player0_utility"]).shape, (3, 3))
                self.assertEqual(np.asarray(objective["player1_utility"]).shape, (3, 3))
            with np.load(result_path.parent / "final-payoffs.npz", allow_pickle=False) as data:
                self.assertEqual(data["payoffs"].shape[1:], (4, 2, 3))
            frozen = json.loads((result_path.parent / "duel-selection.json").read_text())
            self.assertTrue(frozen["selection_frozen"])
            for row in frozen["deviations"]:
                self.assertIn(row["candidate_id"], row["shortlist_ids"])
            # Resume must retain identical artifacts, and does not silently rerun.
            resumed = subprocess.run(process.args + ["--resume"], text=True, capture_output=True, timeout=30)
            self.assertEqual(resumed.returncode, 0, resumed.stdout + resumed.stderr)
            self.assertEqual(result, json.loads(result_path.read_text()))
            # Map scope really evaluates only the three frozen strategies,
            # and never labels these tests as a wider-theta search.
            reduced_args = process.args.copy()
            reduced_args[reduced_args.index("--out") + 1] = str(path / "reduced")
            reduced_args += ["--reduced-only"]
            reduced = subprocess.run(reduced_args, text=True, capture_output=True, timeout=60)
            self.assertEqual(reduced.returncode, 0, reduced.stdout + reduced.stderr)
            limited = json.loads(next((path / "reduced").glob("*/result.json")).read_text())
            self.assertEqual(set(limited["candidate_counts_by_objective"].values()), {3})
            self.assertEqual(limited["evaluated_profiles"], {"search": 9, "validation": 9, "final": 9})
            self.assertFalse(limited["stage_scope"]["wider_than_reduced_game"])
            self.assertFalse(limited["stage_scope"]["all_7264_rules_scanned_on_search"])
            self.assertFalse(limited["stage_scope"]["local_deviation_search_performed"])
            self.assertEqual({row["scope"] for row in limited["deviations"]},
                             {"reduced_three_strategies", "reduced_game_selected_response"})
            conflict = subprocess.run(reduced_args + ["--full-deviations"], text=True, capture_output=True, timeout=30)
            self.assertNotEqual(conflict.returncode, 0)


if __name__ == "__main__":
    unittest.main()
