"""Known mixed game, tiny supports and artifact tampering checks."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from solvers.project_exhaustive import catalog, project_space
from scripts.audit_dynamic import AuditError
from scripts import validate_project_mixtures as mixed


class MatrixEvaluator:
    """Matching pennies with seven dominated extra strategies per player."""
    def __init__(self, manifest, paths, seed, workers):
        self.rules = manifest["rules"]; self.metrics = manifest["metrics"]
        self.config = {"native_tuple": tuple(manifest["config"]["native_tuple"])}
        self.forecast_spec = manifest["forecast_spec"]
        self.paths, self.seed, self.actual_workers = paths, seed, workers
        self.matrix = np.zeros((9, 9)); self.matrix[:2, :2] = [[1., -1.], [-1., 1.]]
        self.matrix[2:, :2] = -2.; self.matrix[:2, 2:] = 2.

    def outcomes(self, policies, pathwise=False):
        p = np.asarray(policies)
        if p.ndim == 2: p = p[None]
        a, b = p[:, 0, 7].astype(int), p[:, 1, 7].astype(int)
        value = self.matrix[a, b]
        own = np.column_stack((.5*value, -.5*value))
        outcomes = np.stack((own, 1+.1*own, 100+own), axis=-1)
        return np.repeat(outcomes[:, None, :, :], self.paths, axis=1) if pathwise else outcomes


class MixtureValidationTests(unittest.TestCase):
    def fixture(self, base, mixture):
        source = base/"source.txt"; source.write_text("frozen matching pennies fixture")
        run = base/"training"; case = run/"macro-constant-cost-0p0-2"/"relative"
        case.mkdir(parents=True)
        mixed.write_json(run/"manifest.json", dict(version="v9", kind="equilibrium"))
        rules = catalog("constant"); p, mult, c, raw, tables = project_space(rules)
        fm = dict(version="v9", countries=["USA", "CHN"], rule_class="constant", valuation="macro",
                  finance="fixed", rule_cost=0., rules=rules, config={"native_tuple": [1, 2]}, forecast_spec={"horizon": 2},
                  metrics=["own", "consumption", "gdp"], seed=11, heldout_seed=22, heldout_paths=3,
                  years=2, environment="base", nominal=True, forecast_horizon=2, forecast_credit=True,
                  canonical_policies_per_player=len(p), raw_policies_per_player=raw,
                  source_sha256={"source.txt": hashlib.sha256(source.read_bytes()).hexdigest()})
        mixed.write_json(case.parent/"manifest.json", fm)
        np.savez(case.parent/"policy_space.npz", policies=p, multiplicity=mult, complexity=c, rule_tables=tables)
        result = dict(objective="relative", countries=fm["countries"], valuation="macro", rule_class="constant",
                      finance="fixed", rule_cost=0., solution=dict(status="certified_finite_sample", global_gap=0., mixture=mixture))
        mixed.write_json(case/"result.json", result)
        return run

    def run_case(self, base, mixture, include_pure=False):
        train = self.fixture(base, mixture)
        _, cases, snapshot = mixed.discover(train, include_pure=include_pure, repo=base)
        self.assertFalse(snapshot["whole_training_run_finished"])
        out = base/"validated"
        with contextlib.redirect_stdout(io.StringIO()):
            result = mixed.validate_case(cases[0], out, workers=1, chunk=4, evaluator_factory=MatrixEvaluator)
        return out, result

    def test_exact_frozen_matching_pennies_and_weighted_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            out, result = self.run_case(base, [[0, 1], [.5, .5], [0, 1], [.5, .5]])
            audit = mixed.audit_case(out, base)
            self.assertTrue(audit["integrity_passed"] and audit["passed"])
            self.assertEqual(audit["classification"], "mixed_support")
            self.assertEqual((audit["complete_scans"], audit["global_gap"], audit["value"]), (4, 0., 0.))
            path = out/"weighted-response-0.npy"
            scores = np.load(path); scores[2] += 1.
            np.save(path, scores, allow_pickle=False)
            # Even a rewritten hash must not hide an incorrect weighted sum.
            result["files_sha256"][path.name] = mixed.sha(path)
            mixed.write_json(out/"result.json", result)
            with self.assertRaisesRegex(AuditError, "weighted responses"):
                mixed.audit_case(out, base)

    def test_tiny_positive_probability_is_not_truncated(self):
        tiny = 1e-14
        mixture = [[0, 1, 2], [.5-tiny/2, .5-tiny/2, tiny], [0, 1], [.5, .5]]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); out, result = self.run_case(base, mixture)
            self.assertEqual(result["frozen_mixture"]["weights"][0][-1], tiny)
            self.assertEqual(result["complete_scans"], 5)
            self.assertTrue((out/"response-1-component-0002.npy").is_file())
            self.assertEqual(mixed.audit_case(out, base)["support_sizes"], [3, 2])
            (out/"response-1-component-0002.npy").unlink()
            with self.assertRaises((AuditError, OSError)):
                mixed.audit_case(out, base)

    def test_degenerate_support_is_explicitly_pure(self):
        mixture = [[0], [1.], [0], [1.]]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp); train = self.fixture(base, mixture)
            with self.assertRaisesRegex(AuditError, "No eligible mixed cases"):
                mixed.discover(train, repo=base)
            _, cases, _ = mixed.discover(train, include_pure=True, repo=base)
            with contextlib.redirect_stdout(io.StringIO()):
                result = mixed.validate_case(cases[0], base/"validated", workers=1, evaluator_factory=MatrixEvaluator)
            audit = mixed.audit_case(base/"validated", base)
            self.assertEqual(result["classification"], "pure_support")
            self.assertFalse(audit["passed"])
            self.assertEqual(audit["global_gap"], 2.)
            parsed = mixed.parse_mixture({"mixture": [[0, 1], [1., 0.], [0], [1.]]}, 9)
            self.assertEqual(parsed["exact_zero_entries_removed"], [1, 0])
            self.assertEqual(parsed["classification"], "pure_support")


if __name__ == "__main__": unittest.main()
