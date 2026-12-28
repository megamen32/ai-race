"""Known sample checks for the independent JSON/NDJSON result auditor."""
import copy
import csv
import gzip
import json
from pathlib import Path
import tempfile
import unittest

from audit_results import analyze_records, compare_approximations, load_records


def record(profile, path, *, shift=0., split="final", seed=919):
    gdp = [100. + path + shift] * 6
    return {"case_id": "case", "profile_id": profile, "split": split,
            "seed": seed, "path": path, "focal": "USA", "rule_ids": [profile],
            "gdp": gdp, "gdp_ratio": [value / 100 for value in gdp],
            "hit_year": [61] * 6, "race": [0.] * 6, "catastrophe": [0] * 6,
            "will": [.5] * 6, "world_gdp": sum(gdp) + 10,
            "path_accounting_w": .5, "max_mass_error": 0., "max_ledger_error": 0.,
            "max_chip_excess": 0., "trade_net": 0.}


class AuditResults(unittest.TestCase):
    def test_explicit_pair_and_error_scope(self):
        rows = [record(profile, i, shift=shift) for profile, shift in (("D", 0), ("T", 1), ("H", 3)) for i in range(10)]
        selections = {"selection_split": "validation", "evaluation_split": "final",
                      "by_case": {"case": {"gdp": {"D": "D", "T": "T", "H": "H"}}}}
        result = analyze_records(rows, selections=selections)
        self.assertEqual(result["summaries"][0]["gdp_mean"], 104.5)
        self.assertEqual(result["comparisons"][0]["difference"], 3)
        self.assertEqual(result["H_claims"][0]["verdict"], "H_advantage_not_established")
        errors = {f"case|final|gdp|H-{pole}": {"absolute_error": .1, "scope": "same_target", "case_id": "case", "units": "gdp_input_units"} for pole in ("D", "T")}
        result = analyze_records(rows, selections=selections, approximation_errors=errors)
        self.assertEqual(result["H_claims"][0]["verdict"], "supported_within_measured_target_error_envelope")
        errors["case|final|gdp|H-T"]["scope"] = "small_reference"
        result = analyze_records(rows, selections=selections, approximation_errors=errors)
        self.assertEqual(result["H_claims"][0]["verdict"], "H_advantage_not_established")

    def test_duplicate_and_split_overlap_rejected(self):
        row = record("D", 0)
        with self.assertRaises(ValueError):
            analyze_records([row, row])
        other = record("D", 0, split="validation")
        with self.assertRaises(ValueError):
            analyze_records([row, other])

    def test_final_reselection_rejected(self):
        with self.assertRaises(ValueError):
            analyze_records([record("D", 0)], selections={"selection_split": "final", "evaluation_split": "final"})

    def test_changed_candidate_between_splits_rejected(self):
        first, second = record("D", 0), record("D", 0, split="validation", seed=817)
        second["rule_ids"] = ["H"]
        with self.assertRaises(ValueError):
            analyze_records([first, second])

    def test_bounded_zero_risk_not_declared_known_equal(self):
        rows = [record(profile, i) for profile in ("D", "H") for i in range(8)]
        result = analyze_records(rows, comparisons=[{"case_id": "case", "a": "H", "b": "D", "objective": "catastrophe"}])
        self.assertLess(result["comparisons"][0]["lower"], 0)
        self.assertGreater(result["comparisons"][0]["upper"], 0)

    def test_approximation_contrast_error(self):
        ref = [record(profile, i) for profile in ("D", "H") for i in range(8)]
        approx = copy.deepcopy(ref)
        for row in approx:
            if row["profile_id"] == "H":
                row["gdp"][0] += 2
                row["gdp_ratio"][0] += .02
                row["world_gdp"] += 2
        result = compare_approximations(ref, approx)
        self.assertEqual(result["contrasts"][0]["contrast_absolute_errors"]["gdp"], 2)
        self.assertEqual(result["contrasts"][0]["contrast_absolute_errors"]["p5"], 2)
        interval = result["contrasts"][0]["contrast_error_intervals"]["gdp"]
        self.assertEqual(interval["absolute_upper_bound"], 2)
        self.assertEqual(interval["units"], "gdp_input_units")

    def test_zero_refinement_risk_error_still_has_uncertainty(self):
        rows = [record(profile, i) for profile in ("D", "H") for i in range(16)]
        result = compare_approximations(rows, copy.deepcopy(rows))
        contrast = result["contrasts"][0]
        self.assertEqual(contrast["contrast_absolute_errors"]["race"], 0)
        self.assertGreater(contrast["contrast_error_intervals"]["race"]["absolute_upper_bound"], 0)
        self.assertFalse(contrast["contrast_error_intervals"]["p5"]["eligible_for_error_allowance"])

    def test_four_arm_bootstrap_preserves_common_shift(self):
        rows = [record(profile, i, shift=(3 if profile == "H" else 0)) for profile in ("D", "H") for i in range(20)]
        refined = copy.deepcopy(rows)
        for row in refined:
            row["gdp"][0] += 5
            row["gdp_ratio"][0] += .05
            row["world_gdp"] += 5
        result = compare_approximations(rows, refined, bootstrap_repetitions=200)
        p5 = result["contrasts"][0]["contrast_error_intervals"]["p5"]
        self.assertAlmostEqual(p5["difference"], 0)
        self.assertAlmostEqual(p5["absolute_upper_bound"], 0)
        self.assertTrue(p5["tail_exploratory"])

    def test_new_factor_gap_has_same_political_denominator(self):
        row = record("D", 0)
        row.update(naive_product=.2,path_factor_average=.3,gate_covariance_gap=.1)
        result = analyze_records([row])
        d = result["summaries"][0]["diagnostics"]
        self.assertAlmostEqual(d["naive_product_vs_path_factor_signed_mean_error"], -.1)
        self.assertNotIn("naive_product_signed_mean_error",d)
        row["gate_covariance_gap"] = 0
        with self.assertRaises(ValueError):
            analyze_records([row])

    def test_declared_tolerance_is_checked_without_inventing_one(self):
        row = record("D", 0)
        row["max_mass_error"] = .001
        analyze_records([row])
        with self.assertRaises(ValueError):
            analyze_records([row], receipt={"tolerances": {"max_mass_error": .0001}})

    def test_gzipped_ndjson(self):
        rows = [record("D", 0), record("D", 1)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "paths.ndjson.gz"
            with gzip.open(path, "wt") as target:
                target.write("\n".join(json.dumps(row) for row in rows))
            self.assertEqual(load_records(path), rows)

    def test_csv_json_encoded_array_columns(self):
        rows = [record("D", 0), record("D", 1)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "paths.csv"
            with path.open("w", newline="") as target:
                writer = csv.DictWriter(target, fieldnames=list(rows[0]))
                writer.writeheader()
                for row in rows:
                    writer.writerow({key: value if key in ("case_id", "profile_id", "split", "focal") else json.dumps(value) for key, value in row.items()})
            self.assertEqual(load_records(path), rows)

    def test_normalized_error_cannot_certify_raw_gdp_difference(self):
        rows = [record(profile, i, shift=shift) for profile, shift in (("D", 0), ("H", 3)) for i in range(10)]
        comparison = {"case_id": "case", "a": "H", "b": "D", "objective": "gdp", "id": "check"}
        error = {"check": {"scope": "same_target", "case_id": "case", "absolute_error": .001, "units": "gdp_ratio"}}
        result = analyze_records(rows, comparisons=[comparison], approximation_errors=error)
        self.assertFalse(result["comparisons"][0]["decision"]["supports_H_class_verdict"])

    def test_external_economy_can_win_the_common_race(self):
        row = record("D", 0)
        row["gdp_all"] = row["gdp"] + [10.]
        row["hit_year_all"] = row["hit_year"] + [20]
        row["race_all"] = row["race"] + [1.]
        result = analyze_records([row], years=60)
        self.assertTrue(result["all_actor_race_first_hit_audited"])
        self.assertEqual(result["summaries"][0]["world_race"]["other_economies_credit_mean"], 1)
        row["race"][0] = 1.
        row["race_all"] = row["race"] + [0.]
        with self.assertRaises(ValueError):
            analyze_records([row], years=60)

    def test_smoke_horizon_is_not_assumed_sixty(self):
        row = record("D", 0)
        row["hit_year"] = [5] * 6
        row["gdp_all"] = row["gdp"] + [10.]
        row["hit_year_all"] = [5] * 7
        row["race_all"] = [0.] * 7
        result = analyze_records([row], receipt={"years": 4})
        self.assertTrue(result["all_actor_race_first_hit_audited"])
        with self.assertRaises(ValueError):
            analyze_records([row], years=60)


if __name__ == "__main__":
    unittest.main()
