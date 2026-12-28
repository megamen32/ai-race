"""Small data-contract checks using explicitly synthetic in-memory fixtures."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

PATH = Path(__file__).resolve().parents[1] / "scripts/render_v10_results.py"
SPEC = importlib.util.spec_from_file_location("render_v10", PATH)
renderer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(renderer)


def synthetic_case(identifier="l0.25-b1-s0.15-h12", h_gdp=102):
    rules = {
        "D": dict(decision="vote", q=.67, a=0, tau=0, qr=0, purge=False, te=4),
        "T": dict(decision="leader", q=.51, a=0, tau=0, qr=0, purge=False, te=0),
        "H": dict(decision="leader", q=.51, a=0, tau=0, qr=.51, purge=False, te=4),
    }
    regimes = {f: dict(rule=rules[f], mean_gdp=value, p5_gdp=value - 3, growth=value/20,
                        W=.5, capture=0, id=i, catastrophe=dict(estimate=.1))
               for i, (f, value) in enumerate(zip(("D", "T", "H"), (100, 101, h_gdp)))}
    differences = {f: dict(estimate=h_gdp-value, lower=h_gdp-value-.2, upper=h_gdp-value+.2,
                            simultaneous=dict(estimate=h_gdp-value, lower=h_gdp-value-.4, upper=h_gdp-value+.4))
                   for f, value in (("D",100),("T",101))}
    return dict(case=identifier, SYNTHETIC_TEST_DATA=True,
                config=dict(course_rate=.25,beta=1,sigma=.15,horizon=12,years=60,control_weight=.5),
                objectives=dict(gdp=dict(regimes=regimes,H_minus=differences)),
                paths=dict(search=8,validation=64,final=512),
                search=dict(searched=7264,catalog=7264,selection_frozen=True),
                manifest=dict(source_sha256={"versions/v10/kernel.cpp": "a" * 64}))


def synthetic_stress(label, h_gdp=98):
    row = synthetic_case(label, h_gdp)
    variant = renderer.STRESS_VARIANTS[label]
    hashes = row["manifest"]["source_sha256"]
    hashes["scripts/v10_assumption_stress.py"] = "c" * 64
    if variant["contested_ordinary_sole_leader_turnover"]:
        hashes["generated_contested_kernel"] = "b" * 64
    constants = [0.] * 31
    constants[19:25] = [1. if variant["exogenous_approval_alpha_one"] else .9] * 6
    row["manifest"].update(assumption_stress=label,
        closure_changes={key: variant[key] for key in ("contested_ordinary_sole_leader_turnover", "exogenous_approval_alpha_one")},
        actual_constants=constants)
    return row


def save_result(path, row):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(row))


class ContractTests(unittest.TestCase):
    def test_leader_hybrid_is_not_called_temporary_delegation(self):
        row = synthetic_case()["objectives"]["gdp"]["regimes"]["H"]
        label = renderer.rule_kind(row["rule"])
        self.assertIn("Единоличное", label)
        self.assertNotIn("Временное делегирование", label)

    def test_confirmation_requires_both_intervals_strictly_positive(self):
        row = synthetic_case()["objectives"]["gdp"]
        self.assertTrue(renderer.hybrid_confirmed(row))
        row["H_minus"]["T"]["lower"] = 0
        row["hybrid_wins_pointwise"] = True  # stale cached flag must not win
        self.assertFalse(renderer.hybrid_confirmed(row))

    def test_exact_tie_is_not_assigned_to_h_arbitrarily(self):
        row = synthetic_case(h_gdp=101)["objectives"]["gdp"]
        self.assertEqual(renderer.numerical_leader(row), "T/H")

    def test_missing_files_produce_no_invented_cells(self):
        with tempfile.TemporaryDirectory() as folder:
            data = renderer.load_dataset(Path(folder), "https://example.test/repo", "docs/v10-model.md")
            self.assertEqual(data["completed_cells"], 0)
            self.assertIsNone(data["baseline_id"])
            self.assertEqual(data["cases"], [])
            self.assertIn("пока отсутствуют", data["warnings"][0])

    def test_sensitivity_reversal_is_first_report_line(self):
        with tempfile.TemporaryDirectory() as folder:
            study = Path(folder)
            for category, row in (("cases", synthetic_case()), ("ablations", synthetic_case("control-only", 98))):
                path = study/category/row["case"]/"result.json"
                path.parent.mkdir(parents=True)
                if category == "ablations": row["config"]["control_weight"] = 1
                path.write_text(json.dumps(row))
            data = renderer.load_dataset(study, "https://example.test/repo", "docs/v10-model.md")
            report = renderer.render_markdown(data)
            self.assertTrue(report.startswith("**Результат чувствителен к определению влияния"))
            self.assertIn("Единоличное решение", report)

    def test_stress_reversal_is_prominent_and_not_added_to_main_grid(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            study = root / "study"
            baseline = synthetic_case()
            save_result(study / "cases" / baseline["case"] / "result.json", baseline)
            (study / "manifest.json").write_text(json.dumps({"grid": [baseline["config"]]}))
            for label in renderer.STRESS_VARIANTS:
                save_result(root / "assumption-stress" / label / "result.json", synthetic_stress(label))
            data = renderer.load_dataset(study, "https://example.test/repo", "docs/v10-model.md")
            self.assertEqual(data["completed_cells"], 1)
            self.assertEqual(data["expected_cells"], 1)
            stress = data["assumption_stress"]
            self.assertEqual(len(stress["cases"]), 3)
            self.assertTrue(stress["complete"])
            self.assertTrue(all(row["source_scope"] == "assumption-stress" for row in stress["cases"]))
            self.assertIn("подтверждение", renderer.sensitivity_notice(
                data["cases"][0], [renderer.compact_case(synthetic_case("control-only", 98), "synthetic")]))
            report = renderer.render_markdown(data)
            self.assertTrue(report.startswith("**Вывод по среднему ВВП зависит от допущений"))
            self.assertIn("H уступает хотя бы одному полюсу", report)
            self.assertIn("не входят в число точек основной карты", report)
            self.assertIn("первого поворота", report)

    def test_missing_stress_is_pending_not_robustness_success(self):
        with tempfile.TemporaryDirectory() as folder:
            data = renderer.load_dataset(Path(folder) / "study", "https://example.test/repo", "docs/v10-model.md")
            self.assertFalse(data["assumption_stress"]["complete"])
            self.assertEqual(set(data["assumption_stress"]["missing_variants"]), set(renderer.STRESS_VARIANTS))
            self.assertIsNone(data["assumption_stress_notice"])
            self.assertTrue(all(row["status"] == "pending" for row in data["supporting_checks"].values()))

    def test_alpha_claim_requires_actual_alpha_constants(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder);study = root / "study"
            baseline = synthetic_case();variant = synthetic_stress("no-extra-gate")
            variant["manifest"]["actual_constants"][19] = .9
            save_result(study / "cases" / baseline["case"] / "result.json", baseline)
            save_result(root / "assumption-stress/no-extra-gate/result.json", variant)
            data = renderer.load_dataset(study, "https://example.test/repo", "docs/v10-model.md")
            row = data["assumption_stress"]["cases"][0]
            self.assertFalse(row["provenance_checks"]["actual_alpha_is_one"])
            self.assertFalse(row["provenance_verified"])
            self.assertIsNone(data["assumption_stress_notice"])

    def test_different_frozen_core_is_not_presented_as_same_model_control(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder);study = root / "study"
            baseline = synthetic_case();variant = synthetic_stress("contested-turnover")
            variant["manifest"]["source_sha256"]["versions/v10/kernel.cpp"] = "d" * 64
            save_result(study / "cases" / baseline["case"] / "result.json", baseline)
            save_result(root / "assumption-stress/contested-turnover/result.json", variant)
            data = renderer.load_dataset(study, "https://example.test/repo", "docs/v10-model.md")
            row = data["assumption_stress"]["cases"][0]
            self.assertFalse(row["comparison_with_baseline"]["available"])
            self.assertFalse(row["provenance_verified"])

    def test_legacy_actual_path_and_failed_numerics_are_reported_honestly(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            save_result(root / "legacy-control/summary.json", {"results": [], "SYNTHETIC_TEST_DATA": True})
            save_result(root / "numerics/report.json", {"passed": False, "actual_numpy": ["2.3.5", "2.3.5"],
                        "failed_gates": ["expected_distinct_numpy_versions"], "SYNTHETIC_TEST_DATA": True})
            data = renderer.load_dataset(root / "study", "https://example.test/repo", "docs/v10-model.md")
            self.assertTrue(data["supporting_checks"]["legacy"]["available"])
            self.assertIn("legacy-control", data["supporting_checks"]["legacy"]["source"])
            self.assertEqual(data["supporting_checks"]["numerics"]["status"], "failed_or_incomplete")
            self.assertIn("expected_distinct_numpy_versions", renderer.render_markdown(data))

    def test_default_math_link_points_to_existing_model_document_name(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            renderer.main(["--study", str(root / "input/study"), "--repo-root", str(root / "output"), "--skip-figures"])
            data = json.loads((root / "output/v10-site/data.json").read_text())
            self.assertTrue(data["links"]["math"].endswith("docs/v10-model.md"))
            report = (root / "output/docs/v10-results.md").read_text()
            self.assertNotIn("v10-math.md", report)
            self.assertIn("исходной спецификации", report)


if __name__ == "__main__":
    unittest.main()
