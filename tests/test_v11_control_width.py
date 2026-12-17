"""Independent receipt checks; synthetic fixtures are not simulation evidence."""
from copy import deepcopy
from fractions import Fraction
import json
import math
from pathlib import Path
import tempfile
import unittest

from versions.v11 import control_width as width
from scripts import report_v11_control_width as report


def owners(shares=(.25, .25, .25, .25), residual=0.):
    result = [dict(owner_id=str(i+1), person_id=str(i+1), political=True, control=x)
              for i, x in enumerate(shares)]
    result.append(dict(owner_id=str(2**64-1), person_id=str(2**64-1),
                       political=False, control=residual))
    return result


def snapshot(year, country, shares=(.25, .25, .25, .25), family="D", residual=0.):
    values = owners(shares, residual)
    return dict(year=year, country=country, current_family=family,
                nominal_width=len(shares), leader_owner_id="1", leader_control=shares[0],
                owners=values,
                political=width.measure_concentration(values, "political_holders"),
                all_records=width.measure_concentration(values, "all_owner_records"))


def path(end=60, status="complete", family="D"):
    value = dict(schema=width.CONTROL_PATH_SCHEMA, contract=width.CONTROL_WIDTH_CONTRACT,
                 case_id="synthetic", world_id="synthetic", namespace="unit-control-test",
                 path_id="18446744073709551615", initial_families=[family]*3,
                 initial_nominal_widths=[4]*3, status=status,
                 records=[snapshot(t, c, family=family) for t in range(end+1) for c in range(3)])
    if status == "failed":
        value["failure"] = "synthetic failure after finalized prefix"
    return value


def saved_state(year):
    countries = []
    for country in range(3):
        value = snapshot(year, country, family="T")
        countries.append(dict(Leader=0, EmergencyCaptured=False,
            Rule=dict(power=dict(r=0., te=0, purge=False)),
            Holders=[dict(ID=int(x["owner_id"]), Person=int(x["person_id"]),
                          Political=x["political"], Control=x["control"])
                     for x in value["owners"]]))
    return dict(Year=year, Countries=countries, BeliefObserverCountry=-1, BeliefObserverActor=-1)


def saved_replay():
    return dict(Schema="v11-authorized-funding-replay/2", Status="completed_60_years",
                EconomicSHA="synthetic", WorldsSHA="synthetic", World=dict(id="synthetic"),
                Address=dict(Namespace="unit-control-test", Path=2), Rules=[{}]*3,
                CompletedYears=60, ExecutedYears=60, Initial=saved_state(0),
                Years=[dict(Year=t, Prepared=saved_state(t), Actions=[], EndEconomy={},
                            ActualGDP=[1., 1., 1.], ActualConsumption=[.5, .5, .5],
                            AmendedFunding=[], ControlTransfers=[]) for t in range(60)])


class ControlWidthMeasure(unittest.TestCase):
    def test_equal_and_concentrated_controls(self):
        equal = width.measure_concentration(owners(), "political_holders")
        self.assertEqual(equal["hhi"], .25)
        self.assertEqual(equal["effective_width"], 4.)
        self.assertFalse(equal["below_two"])
        one = width.measure_concentration(owners((1., 0., 0., 0.)), "political_holders")
        self.assertEqual(one["effective_width"], 1.)
        self.assertEqual(one["positive_holders"], 1)
        self.assertTrue(one["below_two"])

    def test_normalizes_political_mass_separately_from_residual_record(self):
        values = owners((.1, .1, .1, .1), .6)
        political = width.measure_concentration(values, "political_holders")
        all_records = width.measure_concentration(values, "all_owner_records")
        self.assertEqual(political["effective_width"], 4.)
        self.assertEqual(political["minimum_share"], .25)
        self.assertLess(all_records["effective_width"], 3.)
        self.assertEqual(all_records["holder_count"], 5)

    def test_strict_threshold_uses_exact_input_floats_even_when_display_rounds_to_two(self):
        equal = width.measure_concentration(owners((.5, .5)), "political_holders")
        near = width.measure_concentration(owners((.5+2**-52, .5-2**-52)), "political_holders")
        self.assertEqual(equal["effective_width"], 2.)
        self.assertFalse(equal["below_two"])
        self.assertEqual(near["effective_width"], 2.)
        self.assertTrue(near["below_two"])

    def test_tiny_political_mass_does_not_underflow_squared_shares(self):
        value = width.measure_concentration(owners((1e-300, 1e-300), 1.), "political_holders")
        self.assertEqual(value["effective_width"], 2.)
        self.assertEqual(value["hhi"], .5)

    def test_zero_mass_and_nonfinite_or_negative_control_are_rejected(self):
        for values in (owners((0., 0.)), owners((math.nan, .5)), owners((-.1, 1.1))):
            with self.assertRaises(ValueError):
                width.measure_concentration(values, "political_holders")


class ControlPathValidator(unittest.TestCase):
    def test_complete_native_receipt_is_detached_and_has_sixty_one_endpoints(self):
        original = path()
        validated = width.validate_control_path(original)
        self.assertEqual(len(validated["records"]), 183)
        validated["records"][0]["owners"][0]["control"] = 0.
        self.assertEqual(original["records"][0]["owners"][0]["control"], .25)

    def test_false_complete_and_duplicate_snapshots_are_rejected(self):
        for malformed in (path(59), path()):
            if len(malformed["records"]) == 183:
                malformed["records"].append(deepcopy(malformed["records"][0]))
            with self.assertRaises(ValueError):
                width.validate_control_path(malformed)

    def test_metrics_and_exact_threshold_boolean_cannot_be_forged(self):
        for key, wrong in (("hhi", .2), ("effective_width", 5.), ("below_two", True)):
            value = path(0, "open")
            value["records"][0]["political"][key] = wrong
            with self.assertRaisesRegex(ValueError, "concentration"):
                width.validate_control_path(value)

    def test_initial_rule_width_and_persistent_owner_identity_are_bound(self):
        for mutate in (
            lambda x: x["initial_families"].__setitem__(0, "T"),
            lambda x: x["initial_nominal_widths"].__setitem__(0, 3),
            lambda x: x["records"][3]["owners"][0].__setitem__("owner_id", "999"),
            lambda x: x.__setitem__("path_id", "01"),
            lambda x: x.__setitem__("namespace", "x/planning/y"),
        ):
            value = path(1, "open")
            mutate(value)
            with self.assertRaises(ValueError):
                width.validate_control_path(value)

    def test_turnover_changes_person_not_persistent_owner(self):
        value = path(1, "open")
        value["records"][3]["owners"][0]["person_id"] = "999"
        width.validate_control_path(value)

    def test_partial_country_batches_and_invalid_live_identity_are_rejected(self):
        for mutate in (
            lambda x: x["records"].pop(),
            lambda x: x["records"].__setitem__(slice(0, 3), x["records"][0:3][::-1]),
            lambda x: x["records"][0]["owners"][0].__setitem__("owner_id", "0"),
            lambda x: x["records"][0]["owners"][0].__setitem__("person_id", "0"),
            lambda x: x["records"][0]["owners"][0].__setitem__("person_id", "2"),
            lambda x: x["records"].__setitem__(0, snapshot(0, 0, (0., .5, .25, .25))),
        ):
            value = path(1, "open")
            mutate(value)
            with self.assertRaises(ValueError):
                width.validate_control_path(value)

    def test_long_multiline_failure_is_retained_and_null_is_rejected(self):
        value = path(1, "failed")
        value["failure"] = "failure context\n"+"x"*500
        self.assertEqual(width.validate_control_path(value)["failure"], value["failure"])
        for invalid in (None, 0, False, " "):
            value["failure"] = invalid
            with self.assertRaises(ValueError):
                width.validate_control_path(value)


class ControlWidthReports(unittest.TestCase):
    def test_first_passage_keeps_initial_below_and_failed_right_censoring_separate(self):
        value = path(2, "failed")
        for t in range(3):
            value["records"][3*t] = snapshot(t, 0, (1., 0., 0., 0.))
        value["records"][7] = snapshot(2, 1, (1., 0., 0., 0.))
        rows = width.summarize_control_path(value)
        by_country = {r["country"]: r for r in rows if r["population"] == "political_holders"}
        self.assertEqual(by_country[0]["event"], "initially_below_two")
        self.assertEqual(by_country[0]["first_below_two_year"], 0)
        self.assertEqual(by_country[1]["first_below_two_year"], 2)
        self.assertEqual(by_country[1]["event"], "observed_crossing")
        self.assertIsNone(by_country[2]["first_below_two_year"])
        self.assertTrue(by_country[2]["right_censored"])
        self.assertEqual(by_country[2]["last_observed_year"], 2)
        self.assertEqual(by_country[2]["event"], "not_observed_in_partial_path")

    def test_initial_and_current_families_are_separate_and_empty_groups_visible(self):
        value = path(1, "open", "T")
        value["records"][3]["current_family"] = "H"
        result = width.aggregate_control_paths([value])
        initial = [r for r in result["annual_groups"] if r["classification"] == "initial" and r["country"] == 0 and r["year"] == 1 and r["observed_country_paths"]]
        current = [r for r in result["annual_groups"] if r["classification"] == "current" and r["country"] == 0 and r["year"] == 1 and r["observed_country_paths"]]
        self.assertEqual([r["family"] for r in initial], ["T", "T"])
        self.assertEqual([r["family"] for r in current], ["H", "H"])
        missing = [r for r in result["regime_coverage"] if r["classification"] == "initial" and r["family"] == "D"][0]
        self.assertEqual(missing["observations"], 0)
        self.assertEqual(missing["status"], "not_observed")
        yearly_missing = [r for r in result["annual_groups"] if r["family"] == "D"]
        self.assertTrue(yearly_missing)
        self.assertTrue(all(r["mean_effective_width"] is None and r["below_two_fraction"] is None for r in yearly_missing))

    def test_duplicate_path_is_not_counted_twice(self):
        value = path(0, "open")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            width.aggregate_control_paths([value, deepcopy(value)])

    def test_script_exports_raw_shares_and_all_endpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/"input.json"
            source.write_text(json.dumps(path()))
            original_bytes = source.read_bytes()
            result = report.publish([source], Path(tmp)/"out")
            self.assertEqual(result["records"], 183)
            for name in ("report.json", "annual.csv", "annual-by-regime.csv", "first-passage.csv", "owner-shares.csv", "README.md"):
                self.assertTrue((Path(tmp)/"out"/name).is_file())
            self.assertIn("18446744073709551615", (Path(tmp)/"out"/"owner-shares.csv").read_text())
            self.assertEqual(source.read_bytes(), original_bytes)

    def test_completed_historical_run_does_not_invent_missing_terminal_control(self):
        observed, metadata = report.extract_paths(saved_replay())
        self.assertEqual(observed[0]["status"], "open")
        self.assertEqual(len(observed[0]["records"]), 180)
        self.assertEqual(metadata["source_completed_years"], 60)
        self.assertEqual(metadata["last_saved_endpoint"], 59)
        self.assertTrue(all(x["year"] < 60 for x in observed[0]["records"]))

    def test_failed_historical_run_excludes_unfinished_candidate(self):
        value = saved_replay()
        value["Status"], value["CompletedYears"], value["ExecutedYears"] = "failed", 56, 57
        value["Failure"] = "synthetic failure during stage8"
        value["Years"] = value["Years"][:57]
        value["Years"][-1]["ErrorStage"] = "finalize"
        value["Years"][-1]["FailedState"] = saved_state(57)
        value["Years"][-1]["FailedState"]["Countries"][0]["Holders"][0]["Control"] = 1.
        observed, metadata = report.extract_paths(value)
        self.assertEqual(observed[0]["status"], "failed")
        self.assertEqual(len(observed[0]["records"]), 171)
        self.assertEqual(metadata["last_saved_endpoint"], 56)

    def test_historical_initial_and_prepared_disagreement_is_rejected(self):
        value = saved_replay()
        value["Years"][0]["Prepared"]["Countries"][0]["Leader"] = 1
        with self.assertRaisesRegex(ValueError, "disagree"):
            report.extract_paths(value)

    def test_passive_replay_comparison_rejects_one_ulp_and_signed_zero(self):
        old = saved_replay()
        new = deepcopy(old)
        new["ControlPath"] = path(family="T")
        self.assertTrue(report.compare_replay_outputs(old, new)["bitwise_equal"])
        new["Years"][30]["ActualGDP"][0] = math.nextafter(1., 2.)
        result = report.compare_replay_outputs(old, new)
        self.assertFalse(result["bitwise_equal"])
        self.assertEqual(result["different"], 1)
        self.assertEqual(result["first_differences"][0]["path"], "Years/30/ActualGDP/0")
        old["Years"][30]["ActualGDP"][0] = 0.
        new["Years"][30]["ActualGDP"][0] = -0.
        self.assertEqual(report.compare_replay_outputs(old, new)["different"], 1)


if __name__ == "__main__":
    unittest.main()
