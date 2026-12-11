import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np

try:
    from scripts import certify_simplicity as verifier
except ImportError:
    import certify_simplicity as verifier


class SimplicityCertificateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run = Path(self.tmp.name)
        self.space = SimpleNamespace(
            count=3, raw_count=3, signature_sha256="test-space",
            complexity_names=("observed_factors", "institution_modes", "credit_levels", "funding_channels"),
            policies=np.array([[i] + [0.] * 9 for i in range(3)], dtype=float),
            complexity=np.array([[0, 1, 1, 0], [1, 1, 1, 0], [2, 1, 1, 0]], dtype=np.uint8))

    def tearDown(self):
        self.tmp.cleanup()

    def write_json(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def fixture(self, selected=0):
        settings = dict(env="baseline", paths=8, years=20, seed=123,
                        code_sha256=verifier.source_fingerprint(),
                        policy_space_sha256=self.space.signature_sha256,
                        raw_policies=3, canonical_policies=3,
                        complexity_names=list(self.space.complexity_names))
        fingerprint = verifier.digest_json(settings)
        self.write_json(self.run / "manifest.json", dict(settings, fingerprint=fingerprint))
        def row(index):
            return dict(index=index, weight=1., policy=self.space.policies[index].tolist(),
                        complexity=self.space.complexity[index].tolist())
        simple = row(selected)
        simple.pop("weight")
        simple.update(value=0., loss_to_best_response=0., tolerance=.001)
        cert = dict(round=0, lower=0., upper=0., gap=0., best_response_A=0, best_response_B=0,
                    mix_A=[row(0)], mix_B=[row(0)], simplest_response_A=simple, simplest_response_B=simple)
        self.write_json(self.run / "state.json", dict(fingerprint=fingerprint,
                        status="certified_finite_sample", latest_full_certificate=cert))
        self.write_json(self.run / "round-0000" / "certificate.json", cert)
        for directory, opponent in (("round-0000", 0), ("simple-pair", selected)):
            for player, name in ((0, "response-A"), (1, "response-B")):
                path = self.run / directory / name
                identity = verifier.digest_json(dict(run=fingerprint, player=player,
                                indices=[opponent], weights=[1.], total=3))
                self.write_json(path / "scan.json", dict(fingerprint=identity, complete=True,
                                completed=3, total=3, raw_covered=3, raw_total=3))
                np.save(path / "scores.npy", np.zeros(3, dtype=np.float64))
        pair = dict(fingerprint=verifier.digest_json(dict(run=fingerprint, a=selected, b=selected, epsilon=1e-4)),
                    status="certified_finite_sample", index_A=selected, index_B=selected, epsilon=1e-4,
                    value=0., lower=0., upper=0., pure_gap=0., unilateral_regret_A=0., unilateral_regret_B=0.)
        self.write_json(self.run / "simple_pair.json", pair)

    def test_completed_arrays_can_certify(self):
        self.fixture()
        result = verifier.verify(self.run, space=self.space)
        self.assertEqual(result["status"], "certified_finite_sample_simplicity")
        self.assertEqual(len(result["scans"]), 4)
        self.assertFalse(result["numerical_guard_is_proved_error_bound"])

    def test_partial_scan_cannot_certify_even_with_finite_array(self):
        self.fixture()
        path = self.run / "round-0000" / "response-A" / "scan.json"
        journal = verifier.load_json(path)
        journal.update(complete=False, completed=2)
        self.write_json(path, journal)
        with self.assertRaisesRegex(ValueError, "Partial"):
            verifier.verify(self.run, space=self.space)

    def test_false_minimum_cannot_certify_even_with_zero_game_gap(self):
        self.fixture(selected=1)
        with self.assertRaisesRegex(ValueError, "not lexicographically minimal"):
            verifier.verify(self.run, space=self.space)

    def test_insufficient_inclusion_tolerance_is_not_certified(self):
        self.fixture()
        result = verifier.verify(self.run, epsilon=.01, space=self.space)
        self.assertEqual(result["status"], "not_certified")
        self.assertFalse(result["conditions"]["candidate_set_A_contains_all_epsilon_secure_pure_policies"])


if __name__ == "__main__":
    unittest.main()
