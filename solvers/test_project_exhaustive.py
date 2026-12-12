"""Finite class, consumer workflow and independent v9 audit tests."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from solvers import project_exhaustive as search
from solvers import project_coordination as coordination
from scripts.audit_project import AuditError, audit_run, audit_space, expected_rule_tables


class FakeEvaluator:
    """Known dominant-policy game, for runner/auditor plumbing only."""
    metrics = ("own", "consumption", "gdp")

    def __init__(self, *, n, rule_class, valuation, cost, paths, seed, years, workers,
                 env, nominal, forecast_horizon, forecast_credit):
        self.n, self.paths, self.seed = n, paths, seed
        self.rules = search.catalog(rule_class)
        self.valuation, self.rule_cost, self.actual_workers = valuation, cost, workers
        self.ref = SimpleNamespace(COUNTRIES=("USA", "CHN", "RUS"))
        self.config = {}; self.forecast_spec = dict(horizon=forecast_horizon, credit=forecast_credit)

    def outcomes(self, profiles, pathwise=False):
        p = np.asarray(profiles)
        if p.ndim == 2: p = p[None]
        # A known highest-index best response, with common pathwise variation.
        score = 1 + .01*p[:, :, 7]
        score = score[:, None, :] + np.arange(self.paths)[None, :, None]*.001
        output = np.stack((score, .9*score, 100*score), axis=-1)
        return output if pathwise else output.mean(axis=1)

    def report(self, profiles):
        x = self.outcomes(profiles)[0]
        return {name: x[:, i].tolist() for i, name in enumerate(self.metrics)}


class ProjectSearchTests(unittest.TestCase):
    def test_nested_catalog_and_financing_coverage(self):
        previous = set()
        for cls, expected in (("constant", 9), ("climate", 81), ("project", 225)):
            rules = search.catalog(cls)
            p, mult, c, raw, tables = search.project_space(rules)
            self.assertEqual((len(p), raw, int(mult.sum())), (expected, expected, expected))
            current = {t.tobytes() for t in tables}
            self.assertTrue(previous <= current)
            self.assertEqual(current, expected_rule_tables(cls)); previous = current
            pg, mg, _, rg, _ = search.project_space(rules, "grid")
            self.assertEqual((len(pg), rg, int(mg.sum())), (46*expected, 48*expected, 48*expected))
            self.assertTrue(np.all(p[:, 4:7] == np.array([1., 0., 0.])))
            self.assertEqual(c.shape, (expected, 5))

    def test_rule_table_tampering_is_detected(self):
        rules = search.catalog("climate")
        p, mult, c, raw, tables = search.project_space(rules)
        manifest = dict(rules=rules, rule_class="climate", finance="fixed",
                        canonical_policies_per_player=len(p), raw_policies_per_player=raw)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            np.savez(out/"policy_space.npz", policies=p, multiplicity=mult, complexity=c, rule_tables=tables)
            audit_space(out, manifest)
            tables[0, 0, 0, 0] = 8
            np.savez(out/"policy_space.npz", policies=p, multiplicity=mult, complexity=c, rule_tables=tables)
            with self.assertRaisesRegex(AuditError, "selectors disagree"):
                audit_space(out, manifest)

    def test_cli_rejects_empty_or_invalid_grid_before_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)/"out"
            for args in (["--classes"], ["--classes", "constant", "constant"],
                         ["--costs", "nan"], ["--forecast-horizon", "0"]):
                with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit): search.parse_args(["--out", str(out), *args])
                self.assertFalse(out.exists())

    def test_end_to_end_complete_scans_and_independent_audit(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            base = Path(tmp); source = base/"solvers/project_kernel.cpp"
            source.parent.mkdir(); source.write_text("frozen fake test game")
            hashes = {"solvers/project_kernel.cpp": hashlib.sha256(source.read_bytes()).hexdigest()}
            out = base/"run"
            args = ["--out", str(out), "--classes", "constant", "climate", "project", "--valuations", "constant", "macro",
                    "--countries", "2", "--objective", "growth", "--paths", "2", "--heldout-paths", "3",
                    "--years", "2", "--workers", "1", "--forecast-horizon", "2", "--rounds", "4"]
            with patch.object(search, "build_evaluator", side_effect=FakeEvaluator), patch.object(search, "source_hashes", return_value=hashes):
                search.main(args)
            result = audit_run(out, base)
            self.assertTrue(result["integrity_passed"] and result["all_cases_certified"])
            self.assertEqual(result["cases"], 6)
            self.assertEqual(result["paired_comparisons_checked"], 7)
            scan = next(out.glob("*/*/heldout/scan-*.npy"))
            scan.unlink()
            with self.assertRaises(AuditError): audit_run(out, base)

    def test_shared_policy_sweep_and_audit(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            base = Path(tmp); source = base/"solvers/project_kernel.cpp"
            source.parent.mkdir(); source.write_text("frozen fake test game")
            hashes = {"solvers/project_kernel.cpp": hashlib.sha256(source.read_bytes()).hexdigest()}
            out = base/"run"
            args = ["--out", str(out), "--classes", "climate", "--valuations", "macro", "--countries", "3",
                    "--paths", "2", "--heldout-paths", "3", "--years", "2", "--workers", "1", "--forecast-horizon", "2"]
            with patch.object(coordination, "build_evaluator", side_effect=FakeEvaluator), \
                 patch.object(search, "source_hashes", return_value=hashes), \
                 patch.object(coordination, "source_hashes", return_value=hashes):
                coordination.main(args)
            result = audit_run(out, base)
            self.assertTrue(result["integrity_passed"] and result["all_cases_certified"])
            self.assertEqual(result["results"][0]["strategies_checked"], 81)
            self.assertIn("not Nash", result["results"][0]["certificate_type"])


if __name__ == "__main__": unittest.main()
