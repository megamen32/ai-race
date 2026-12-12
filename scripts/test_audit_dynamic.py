"""Tamper and omission checks for the independent stored-array auditor."""
from collections import Counter
import hashlib
import itertools
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from scripts.audit_dynamic import (AuditError, audit_scan, audit_scan_folder,
                                   audit_space, selected_regrets)


class DynamicAuditTests(unittest.TestCase):
    def scan(self, folder, player, scores):
        path = folder / f"scan-{player:04d}.json"
        data = path.with_suffix(".npy")
        np.save(data, np.asarray(scores, dtype=float), allow_pickle=False)
        metadata = dict(profile=[1, 1], player=player, objective="growth",
                        completed=3, raw_covered=3,
                        sha256=hashlib.sha256(data.read_bytes()).hexdigest())
        path.write_text(json.dumps(metadata))
        return path

    def test_digest_rejects_modified_array(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.scan(Path(tmp), 0, [1., 2., 4.])
            checked = audit_scan(path, count=3, raw=3, n=2, objective="growth")
            np.testing.assert_array_equal(checked["scores"], [1., 2., 4.])
            np.save(path.with_suffix(".npy"), [1., 2., 400.], allow_pickle=False)
            with self.assertRaisesRegex(AuditError, "digest mismatch"):
                audit_scan(path, count=3, raw=3, n=2, objective="growth")

    def test_missing_player_or_scan_cannot_certify_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.scan(folder, 0, [1., 2., 4.])
            second = self.scan(folder, 1, [3., 5., 4.])
            scans = audit_scan_folder(folder, count=3, raw=3, n=2,
                                     objective="growth", expected_count=2)
            recomputed = selected_regrets(scans, [1, 1])
            self.assertEqual(recomputed["value"], [2., 5.])
            self.assertEqual(recomputed["regrets"], [2., 0.])
            with self.assertRaisesRegex(AuditError, "Missing selected-profile response"):
                selected_regrets(scans[:1], [1, 1])
            second.unlink()
            with self.assertRaisesRegex(AuditError, "Missing scans"):
                audit_scan_folder(folder, count=3, raw=3, n=2,
                                  objective="growth", expected_count=2)

    def test_correct_counts_do_not_hide_omitted_strategy(self):
        constitutions = list(itertools.product((.51, .67, 1.), (0., .25, .5)))
        rules = [dict(calm=dict(quorum=q, authority=a), resistance=dict(quorum=q, authority=a))
                 for q, a in constitutions]
        multiplicities, representatives = Counter(), {}
        for base, extra, foreign in itertools.product((0., .25, .5, 1.),
                                                       (0., .25, .5, 1.), (0., .5, 1.)):
            rates = (base, min(base + extra, 2.))
            key = rates, foreign if any(rates) else 0.
            multiplicities[key] += 1
            representatives.setdefault(key, (base, extra, foreign))
        policies, mult, complexity = [], [], []
        for gid in range(len(rules)):
            for key, representative in representatives.items():
                rates, foreign = key
                policies.append((0., 0., 0., 0., *representative, gid))
                mult.append(multiplicities[key])
                channels = 0 if not any(rates) else 1 if foreign in (0., 1.) else 2
                complexity.append((1, int(rates[0] != rates[1]), len(set(rates)), channels))
        p, m, c = np.array(policies), np.array(mult), np.array(complexity)
        manifest = dict(rules=rules, canonical_policies_per_player=414, raw_policies_per_player=432)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            np.savez(folder / "policy_space.npz", policies=p, multiplicity=m, complexity=c)
            audited, raw = audit_space(folder, manifest, True)
            self.assertEqual((len(audited), raw), (414, 432))
            # Keep array lengths, multiplicity sum and numerical finiteness intact.
            p[2] = p[1]
            c[2] = c[1]
            np.savez(folder / "policy_space.npz", policies=p, multiplicity=m, complexity=c)
            with self.assertRaisesRegex(AuditError, "Duplicated canonical strategy"):
                audit_space(folder, manifest, True)


if __name__ == "__main__":
    unittest.main()
