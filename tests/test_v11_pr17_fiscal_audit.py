"""Evidence-validator tests; synthetic archives are never scientific evidence."""
import json
import io
from pathlib import Path
import tempfile
import tarfile
import unittest

import numpy as np

from scripts import audit_v11_pr17_fiscal as audit


class PR17FiscalAudit(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pilot = self.root / "archive"
        self.case = self.pilot / "cases" / "synthetic"
        self.case.mkdir(parents=True)
        self.seed = 16723360273026081192
        self.config = dict(years=4, actors=2)
        self.protocol = dict(config=self.config, autonomy_mode="institutional", trace_paths=2,
                             seeds=dict(final=self.seed), paths=dict(final=3))
        self.selection = dict(selection_frozen=True, seeds=dict(final=self.seed),
                              reference=dict(family="D"), selected=dict(gdp={
                                  family: dict(id=i, rule=dict(family=family))
                                  for i, family in enumerate(audit.FAMILIES)}))
        self.fields = list(audit.REQUIRED_FIELDS)
        self.index = {name: i for i, name in enumerate(self.fields)}
        self.trace = np.zeros((2, 4, 3, len(self.fields)))
        for field, value in dict(gross_output=100., ordinary_investment=20., base_budget=2.,
                                 LD_before=10., new_domestic_credit=0., domestic_service=1.6,
                                 net_budget=.4, LD_after=8.8).items():
            self.trace[..., self.index[field]] = value
        self.write("protocol.json", self.protocol)
        self.write("selection.json", self.selection)
        self.write("completed.json", dict(status="completed"))
        self.write_traces()
        np.savez(self.case / "final-paths.npz", ids=np.arange(3), focal=np.ones((3, 3, 2)),
                 seed=np.uint64(self.seed), metrics=np.array(["a", "b"]))
        self.result = dict(config=self.config, final_sha256=audit.sha(self.case / "final-paths.npz"),
                           manifest=dict(economic_config=dict(rd=.04, re=.07, amort=.12, fund=.02)))
        self.write("result.json", self.result)
        (self.pilot / "manifest.json").write_text(json.dumps(dict(git_head="synthetic-test-only",
            cases=[dict(id="synthetic", config=self.config, autonomy_mode="institutional")])))

    def write(self, name, data):
        (self.case / name).write_text(json.dumps(data))

    def write_traces(self):
        for i, family in enumerate(audit.FAMILIES):
            np.savez(self.case / f"trace-{family}.npz", trace=self.trace, fields=self.fields, rule_id=i)

    def test_scanner_counts_reference_democracies_separately_and_preserves_exact_seed(self):
        result = audit.scan_pilot(self.pilot)
        self.assertEqual(result["country_years"], 72)
        self.assertEqual(result["trace_files"], 3)
        self.assertEqual(result["final_seed"], str(self.seed))
        self.assertEqual(result["initial_assigned_country_groups"]["D"]["country_years"], 56)
        self.assertEqual(result["initial_assigned_country_groups"]["T"]["country_years"], 8)
        self.assertEqual(result["initial_assigned_country_groups"]["H"]["country_years"], 8)
        self.assertEqual(result["focal_profile_groups"]["T"]["country_years"], 24)

    def test_annual_and_any_path_denominators_are_distinct(self):
        self.trace[0, :2, 0, self.index["net_budget"]] = -1.
        self.trace[1, 0, 1, self.index["net_budget"]] = -1e-10
        self.write_traces()
        result = audit.scan_pilot(self.pilot)
        counts = result["focal_profile_groups"]["D"]
        self.assertEqual(counts["negative"], 3)
        self.assertEqual(counts["below_legacy_width_guard"], 2)
        self.assertEqual(counts["path_country_any_negative"], 2)
        self.assertEqual(counts["profile_paths_any_negative"], 2)

    def test_archived_expected_values_are_extracted_without_recomputing_them(self):
        self.trace[..., self.index["domestic_service"]] = 123.456
        self.write_traces()
        rows = []
        before = {str(p): audit.sha(p) for p in self.pilot.rglob("*") if p.is_file()}
        audit.scan_pilot(self.pilot, rows.append)
        self.assertEqual(rows[0].dtype, np.dtype("<f8"))
        np.testing.assert_array_equal(rows[0][:, 8], np.full(24, 123.456))
        after = {str(p): audit.sha(p) for p in self.pilot.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_one_ulp_and_signed_zero_cannot_pass_as_bitwise_equal(self):
        expected = np.array([1., 0.], dtype=np.float64)
        observed = np.array([np.nextafter(1., 2.), -0.], dtype=np.float64)
        result = audit.bit_difference(observed, expected)
        self.assertEqual(result["different"], 2)
        self.assertNotEqual(result["first"]["actual_bits"], result["first"]["expected_bits"])

    def test_final_checksum_mismatch_is_rejected(self):
        with (self.case / "final-paths.npz").open("ab") as stream:
            stream.write(b"altered")
        with self.assertRaisesRegex(ValueError, "checksum"):
            audit.scan_pilot(self.pilot)

    def test_incomplete_case_is_not_relabelled_a_success(self):
        self.write("completed.json", dict(status="failed"))
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            audit.scan_pilot(self.pilot)

    def test_selection_seed_or_trace_identity_mismatch_is_rejected(self):
        self.selection["seeds"]["final"] += 1
        self.write("selection.json", self.selection)
        with self.assertRaisesRegex(ValueError, "seed mismatch"):
            audit.scan_pilot(self.pilot)
        self.selection["seeds"]["final"] = self.seed
        self.write("selection.json", self.selection)
        np.savez(self.case / "trace-T.npz", trace=self.trace, fields=self.fields, rule_id=999)
        with self.assertRaisesRegex(ValueError, "selected GDP policy"):
            audit.scan_pilot(self.pilot)

    def test_missing_fields_or_nonfinite_trace_are_rejected(self):
        np.savez(self.case / "trace-D.npz", trace=self.trace[..., :-1], fields=self.fields[:-1], rule_id=0)
        with self.assertRaisesRegex(ValueError, "Missing"):
            audit.scan_pilot(self.pilot)
        self.trace[0, 0, 0, 0] = np.nan
        self.write_traces()
        with self.assertRaisesRegex(ValueError, "Nonfinite"):
            audit.scan_pilot(self.pilot)

    def test_external_debt_cannot_silently_enter_domestic_only_comparison(self):
        self.trace[0, 0, 0, self.index["LE_before"]] = 1.
        self.write_traces()
        scanned = audit.scan_pilot(self.pilot)
        self.assertEqual(scanned["max_absolute_external_debt_or_flow"], 1.)
        with self.assertRaisesRegex(ValueError, "Domestic-only"):
            audit.scan_pilot(self.pilot, lambda row: None)

    def test_failure_logs_and_uncompleted_attempts_are_retained(self):
        (self.pilot / "runner.log").write_text("start\nArithmeticError: width state/accounting invariant failed: 201\n")
        (self.case / "completed.json").unlink()
        result = audit.scan_attempts([self.pilot, self.pilot])
        self.assertEqual(result["log_error_matches"], 1)
        self.assertEqual(result["missing_case_completion"], [str(self.case)])
        self.assertIn("deleted", result["scope"])

    def test_output_must_be_new_and_outside_input_archives(self):
        for out in (self.pilot, self.pilot / "audit-output"):
            with self.assertRaises(ValueError):
                audit.safe_output(out, [self.pilot])
        self.assertEqual(audit.safe_output(self.root / "new-output", [self.pilot]), self.root / "new-output")
        occupied = self.root / "occupied"
        occupied.mkdir()
        (occupied / "result.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "empty"):
            audit.safe_output(occupied, [self.pilot])

    def test_case_population_mismatch_is_rejected(self):
        (self.pilot / "cases" / "not-in-manifest").mkdir()
        with self.assertRaisesRegex(ValueError, "manifest"):
            audit.scan_pilot(self.pilot)

    def test_isolated_git_snapshot_extracts_exact_regular_file_bytes(self):
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode="w") as archive:
            info = tarfile.TarInfo("versions/kernel.cpp")
            data = b"frozen\x00bytes\n"
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        folder = self.root / "snapshot"
        folder.mkdir()
        self.assertEqual(audit.extract_snapshot(payload.getvalue(), folder), 1)
        self.assertEqual((folder / "versions/kernel.cpp").read_bytes(), data)

    def test_snapshot_rejects_escape_and_links_before_writing_any_member(self):
        for name, symlink in (("../escape", False), ("/absolute", False), ("link", True)):
            with self.subTest(name=name):
                payload = io.BytesIO()
                with tarfile.open(fileobj=payload, mode="w") as archive:
                    okay = tarfile.TarInfo("ordinary")
                    okay.size = 1
                    archive.addfile(okay, io.BytesIO(b"x"))
                    bad = tarfile.TarInfo(name)
                    if symlink:
                        bad.type = tarfile.SYMTYPE
                        bad.linkname = "../outside"
                    archive.addfile(bad)
                folder = self.root / "bad-snapshot"
                folder.mkdir(exist_ok=True)
                with self.assertRaisesRegex(ValueError, "Unsafe"):
                    audit.extract_snapshot(payload.getvalue(), folder)
                self.assertEqual(list(folder.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
