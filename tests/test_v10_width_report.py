"""Check exported confirmation evidence without running scientific models."""
from __future__ import annotations

import json
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from scripts import confirm_v10_width as confirmation
from scripts import report_v10_width as report
from versions.v10_width.engine import METRICS


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def receipt(directory):
    write_json(directory / 'completed.json', dict(status='completed', files_sha256={
        name: report.sha(directory / name)
        for name in ('protocol.json', 'result.json', 'final-paths.npz')}))


def fixture(root):
    cases = []
    for key, width, families in (('baseline-n4', 4, ('D', 'T', 'H')),
                                  ('baseline-n8', 8, ('D', 'T', 'H')),
                                  ('perfect_leader_T-n8', 8, ('T',))):
        cases.append(dict(key=key, width=width,
                          cohort='perfect_leader_T' if key.startswith('perfect') else 'baseline',
                          config=dict(actors=width, exact_limit=6, shapley_samples=64, coup_orderings=2),
                          families={family: dict(id=10+number, rule=dict(name=family))
                                    for number, family in enumerate(families)}))
    manifest = dict(cases=cases, paths=4, seed=7301,
                    audit=dict(paths=2, shapley_samples=128, coup_orderings=4),
                    source_files_sha256={}, primary_family_size=0)
    write_json(root / 'manifest.json', manifest)
    summary = dict(status='completed', planned_cases=3, completed_cases=3,
                   planned_refinement_cases=2, completed_refinement_cases=2,
                   primary_family_size=0, comparisons=[])
    write_json(root / 'summary.json', summary)
    for collection in ('cases', 'audit'):
        refinement = collection == 'audit'
        for case in cases:
            if refinement and case['width'] <= case['config']['exact_limit']:
                continue
            directory = root / collection / case['key']
            paths = manifest['audit']['paths'] if refinement else manifest['paths']
            families = [family for family in report.FAMILIES if family in case['families']]
            config = dict(case['config'])
            if refinement:
                config.update(shapley_samples=128, coup_orderings=4)
            write_json(directory / 'protocol.json', dict(
                manifest_sha256=confirmation.object_digest(manifest), case=case,
                config=config, paths=paths, seed=manifest['seed'],
                metrics=list(METRICS), refinement=refinement))
            write_json(directory / 'result.json', dict(
                case=case['key'], cohort=case['cohort'], width=case['width'], paths=paths,
                seed=manifest['seed'], refinement=refinement,
                families={family: dict(rule_id=case['families'][family]['id'],
                                       rule=case['families'][family]['rule'], mean_gdp=100.)
                          for family in families}))
            np.savez(directory / 'final-paths.npz',
                     focal=np.full((len(families), paths, len(METRICS)), 100.),
                     families=np.asarray(families),
                     ids=np.asarray([case['families'][family]['id'] for family in families]),
                     metrics=np.asarray(METRICS), seed=np.uint64(manifest['seed']),
                     path_indices=np.arange(paths))
            receipt(directory)
    return manifest


class ExportEvidence(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / 'confirmation'
        self.manifest = fixture(self.source)
        self.audit = self.source / 'audit' / 'baseline-n8'

    def test_complete_primary_and_required_refinement_sources_are_accepted(self):
        _, summary, rows, _, _ = report.read_confirmation(self.source)
        self.assertEqual(summary['status'], 'completed')
        self.assertEqual(len(rows), 7)
        report.copy_reproduction_inputs(self.root / 'pilot', self.source,
                                        self.manifest, self.root / 'export')
        self.assertEqual(len(list((self.root / 'export/confirmation-run/audit').glob('*/completed.json'))), 2)

    def test_missing_refinement_receipt_cannot_use_saved_completed_summary(self):
        (self.audit / 'completed.json').unlink()
        with self.assertRaises(ValueError):
            report.read_confirmation(self.source)

    def test_direct_copy_rejects_missing_required_refinement(self):
        (self.audit / 'completed.json').unlink()
        with self.assertRaises(ValueError):
            report.copy_reproduction_inputs(self.root / 'pilot', self.source,
                                            self.manifest, self.root / 'export')

    def test_planned_refinement_count_comes_from_manifest(self):
        (self.audit / 'completed.json').unlink()
        summary = report.load(self.source / 'summary.json')
        summary.update(planned_refinement_cases=1, completed_refinement_cases=1)
        write_json(self.source / 'summary.json', summary)
        with self.assertRaises(ValueError):
            report.read_confirmation(self.source)

    def test_refinement_files_must_match_required_checksums(self):
        with (self.audit / 'final-paths.npz').open('ab') as stream:
            stream.write(b'changed')
        with self.assertRaises(ValueError):
            report.read_confirmation(self.source)

    def test_refinement_receipt_must_list_every_required_artifact(self):
        complete = report.load(self.audit / 'completed.json')
        del complete['files_sha256']['final-paths.npz']
        write_json(self.audit / 'completed.json', complete)
        with self.assertRaises(ValueError):
            report.read_confirmation(self.source)

    def test_refinement_npz_must_contain_exact_frozen_policies(self):
        path = self.audit / 'final-paths.npz'
        with np.load(path, allow_pickle=False) as saved:
            values = {name: saved[name] for name in saved.files}
        values['ids'] = values['ids'] + 100
        np.savez(path, **values)
        receipt(self.audit)
        with self.assertRaises(ValueError):
            report.read_confirmation(self.source)

    def test_refinement_protocol_must_match_frozen_numerical_budgets(self):
        path = self.audit / 'protocol.json'
        protocol = report.load(path)
        protocol['config']['shapley_samples'] = 1
        write_json(path, protocol)
        receipt(self.audit)
        with self.assertRaises(ValueError):
            report.read_confirmation(self.source)

    def test_primary_summary_must_contain_every_frozen_policy(self):
        directory = self.source / 'cases' / 'baseline-n8'
        result = report.load(directory / 'result.json')
        del result['families']['H']
        write_json(directory / 'result.json', result)
        receipt(directory)
        with self.assertRaises(ValueError):
            report.read_confirmation(self.source)

    def test_accurately_labelled_partial_refinement_can_be_read(self):
        (self.audit / 'completed.json').unlink()
        summary = report.load(self.source / 'summary.json')
        summary['completed_refinement_cases'] = 1
        write_json(self.source / 'summary.json', summary)
        _, observed, _, _, _ = report.read_confirmation(self.source)
        self.assertEqual(observed['status'], 'partial')
        self.assertEqual(observed['primary_status'], 'completed')
        self.assertLess(observed['completed_refinement_cases'], observed['planned_refinement_cases'])

    def test_primary_complete_with_truthful_partial_audit_requires_explicit_partial_copy(self):
        (self.audit / 'completed.json').unlink()
        summary = report.load(self.source / 'summary.json')
        summary['completed_refinement_cases'] = 1
        write_json(self.source / 'summary.json', summary)
        sources = report.verify_confirmation_evidence(self.source, self.manifest, summary)
        self.assertEqual(sources.get('publication_status'), 'partial')
        with self.assertRaises(ValueError):
            report.copy_reproduction_inputs(self.root / 'pilot', self.source,
                                            self.manifest, self.root / 'export')
        report.copy_reproduction_inputs(self.root / 'pilot', self.source, self.manifest,
                                        self.root / 'partial-export', allow_partial=True)

    def test_explicit_partial_summary_remains_partial(self):
        (self.audit / 'completed.json').unlink()
        summary = report.load(self.source / 'summary.json')
        summary.update(status='partial', completed_refinement_cases=1)
        write_json(self.source / 'summary.json', summary)
        _, observed, _, _, _ = report.read_confirmation(self.source)
        self.assertEqual(observed['status'], 'partial')

    def test_cli_cannot_publish_partial_refinement_as_completed(self):
        (self.audit / 'completed.json').unlink()
        summary = report.load(self.source / 'summary.json')
        summary['completed_refinement_cases'] = 1
        write_json(self.source / 'summary.json', summary)
        pilot = self.root / 'pilot'
        write_json(pilot / 'manifest.json', {})
        out = self.root / 'export'
        argv = ['report_v10_width.py', '--pilot', str(pilot), '--confirmation', str(self.source),
                '--out', str(out), '--report', str(self.root / 'report.md'),
                '--figures', str(self.root / 'figures')]
        with patch.object(sys, 'argv', argv), patch('sys.stderr', io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                report.main()
        self.assertEqual(caught.exception.code, 2)
        self.assertFalse(out.exists())
        def write_report(path, **kwargs):
            self.assertEqual(kwargs['confirmation_summary']['status'], 'partial')
            self.assertEqual(kwargs['confirmation_summary']['primary_status'], 'completed')
            Path(path).write_text('Partial fixture report\n')
        with patch.object(sys, 'argv', argv + ['--allow-partial']), \
                patch.object(report, 'confirmation_figures', return_value=[]), \
                patch.object(report, 'pilot_map_figure', return_value=[]), \
                patch.object(report, 'markdown', side_effect=write_report), \
                patch('sys.stdout', io.StringIO()):
            report.main()
        self.assertEqual(report.load(out / 'publication.json')['status'], 'partial')

    def test_partial_summary_cannot_keep_a_claim_from_missing_refinement(self):
        (self.audit / 'completed.json').unlink()
        summary = report.load(self.source / 'summary.json')
        summary.update(completed_refinement_cases=1, comparisons=[dict(
            numerical_scope='finite_joint_refinement_only',
            left_case='baseline-n8', left_family='D',
            right_case='baseline-n4', right_family='D')])
        write_json(self.source / 'summary.json', summary)
        with self.assertRaises(ValueError):
            report.read_confirmation(self.source)


if __name__ == '__main__':
    unittest.main()
