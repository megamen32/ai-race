"""Independent checks of frozen selection, simultaneous width inference and resume."""
from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from scripts import confirm_v10_width as study
from versions.v10_width.engine import Config, METRICS
from versions.v10_coalition.politics import Rule, catalog


def pilot_fixture(root, widths=study.WIDTHS, cohorts=study.COHORTS):
    rules = catalog()
    representatives = {
        'D': Rule(s=.5, r=.51, te=4),
        'T': Rule(s=.3, r=0, te=0),
        'H': Rule(s=.67, r=.51, te=4, se=.3, tau=2),
    }
    target_widths = {'D': 4, 'T': 6, 'H': 8}
    for cohort in cohorts:
        for width in widths:
            name = study.source_case_name(cohort, width)
            directory = root / 'cases' / name
            config = Config(actors=width, years=2, horizon=1, trust_mean=.5,
                trust_concentration=2., imitation_eta=0. if cohort == 'no_imitation' else .1,
                initial_leader_share=.3 if cohort == 'fixed_leader_share' else -1.,
                shapley_samples=2048, coup_orderings=8)
            mode = {'matched_zero': 'matched-zero', 'matched_half': 'matched-half'}.get(cohort, 'institutional')
            study.atomic(directory / 'protocol.json', dict(config=asdict(config),
                autonomy_mode=mode, seeds=dict(search=1, validation=2, final=3), source_sha256={}))
            selected = {family: dict(id=rules.index(rule), rule=rule.describe(),
                            validation_score=100.-abs(width-target_widths[family]))
                        for family, rule in representatives.items()}
            study.atomic(directory / 'selection.json', dict(selection_frozen=True,
                selected=dict(gdp=selected), reference=Rule(s=.67, r=.51, te=4).describe()))
            study.atomic(directory / 'completed.json', dict(status='completed'))
    # Deliberately create no final paths or results: freezing must not read them.


def synthetic_arrays(manifest, means):
    arrays = {}
    for case in manifest['cases']:
        for family in case['families']:
            raw = np.zeros((manifest['paths'], len(METRICS)))
            # Common nonzero variation; deterministic paired contrasts make
            # these comparisons analytically transparent.
            raw[:, study.GDP] = means[case['width']] + np.arange(manifest['paths']) * .01
            arrays[(case['key'], family)] = raw
    return arrays


class FrozenPanel(unittest.TestCase):
    def test_docs_only_commit_retains_receipt_but_source_change_is_rejected(self):
        runtime = dict(git_head='before', source_sha256={'model': 'abc'}, numpy='test')
        original = study.freeze_runtime(dict(paths=1024), runtime)
        updated = study.freeze_runtime(dict(paths=1024), dict(runtime, git_head='after'), original)
        self.assertEqual(updated, original)
        with self.assertRaisesRegex(ValueError, 'sources or runtime changed'):
            study.freeze_runtime(dict(paths=1024),
                dict(runtime, git_head='after', source_sha256={'model': 'def'}), original)

    def test_complete_plan_uses_validation_only_and_focal_perfect_intervention(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pilot_fixture(root)
            plan = study.freeze_panel(root)
            self.assertEqual(len(plan['cases']), 42)
            self.assertEqual(sum(len(case['families']) for case in plan['cases']), 112)
            self.assertEqual(plan['primary_family_size'], 472)
            self.assertEqual(plan['selected_widths']['baseline']['D']['width'], 4)
            self.assertEqual(plan['selected_widths']['baseline']['T']['width'], 6)
            self.assertEqual(plan['selected_widths'][study.PERFECT]['T']['width'], 6)
            base = {case['width']: case for case in plan['cases'] if case['cohort'] == 'baseline'}
            for case in plan['cases']:
                if case['cohort'] != study.PERFECT:
                    continue
                self.assertEqual(set(case['families']), {'T'})
                self.assertEqual(case['families']['T'], base[case['width']]['families']['T'])
                self.assertTrue(case['config']['leader_perfect'])
                self.assertEqual(case['config']['leader_perfect_country'], 0)
                changed = {key for key, value in case['config'].items()
                           if value != base[case['width']]['config'][key]}
                self.assertEqual(changed, {'leader_perfect', 'leader_perfect_country'})
                np.testing.assert_array_equal(study.autonomy_profiles(case, ['T']), [[0., .5, .5]])

    def test_pilot_seed_reuse_and_catalog_mismatch_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pilot_fixture(root, widths=(2,), cohorts=('baseline',))
            options = dict(widths=(2,), cohorts=('baseline',), include_perfect=False,
                           paths=4, audit_paths=2)
            with self.assertRaisesRegex(ValueError, 'overlaps'):
                study.freeze_panel(root, seed=3, **options)
            path = root / 'cases' / study.source_case_name('baseline', 2) / 'selection.json'
            selection = study.read_json(path)
            selection['selected']['gdp']['D']['id'] = selection['selected']['gdp']['T']['id']
            study.atomic(path, selection)
            with self.assertRaisesRegex(ValueError, 'identity'):
                study.freeze_panel(root, **options)

    def test_changed_selection_cannot_resume_a_frozen_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pilot_fixture(root, widths=(2,), cohorts=('baseline',))
            options = dict(widths=(2,), cohorts=('baseline',), include_perfect=False,
                           paths=4, audit_paths=2)
            manifest_path = root / 'confirmation' / 'manifest.json'
            study.immutable_json(manifest_path, study.freeze_panel(root, **options))
            path = root / 'cases' / study.source_case_name('baseline', 2) / 'selection.json'
            selection = study.read_json(path)
            selection['selected']['gdp']['D']['validation_score'] += 1
            study.atomic(path, selection)
            with self.assertRaisesRegex(ValueError, 'changed'):
                study.immutable_json(manifest_path, study.freeze_panel(root, **options))


class WidthInference(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        pilot_fixture(self.root, widths=(2, 4, 8), cohorts=('baseline',))
        self.plan = study.freeze_panel(self.root, widths=(2, 4, 8), cohorts=('baseline',),
                                      include_perfect=False, paths=16, audit_paths=8)

    def tearDown(self):
        self.temporary.cleanup()

    def test_width_set_uses_all_pairs_and_retains_numerically_unchecked_width(self):
        arrays = synthetic_arrays(self.plan, {2: 100., 4: 110., 8: 90.})
        rows = study.comparison_rows(self.plan, arrays)
        available = {case['key'] for case in self.plan['cases']}
        confidence = study.width_confidence_sets(self.plan, rows, available)
        for item in confidence:
            self.assertEqual(item['statistical_set'], [4])
            self.assertEqual(item['finite_refinement_supported_set'], [4, 8])
            self.assertTrue(item['complete'])
        self.assertTrue(all(row['family_size'] == self.plan['primary_family_size'] for row in rows))
        # A partial calculation must not reduce the predeclared multiplicity.
        partial = {key: value for key, value in arrays.items() if key[0] == 'baseline-n2'}
        partial_rows = study.comparison_rows(self.plan, partial)
        self.assertTrue(partial_rows)
        self.assertTrue(all(row['family_size'] == self.plan['primary_family_size'] for row in partial_rows))

    def test_identical_widths_all_remain_and_refinement_can_block_a_conclusion(self):
        arrays = synthetic_arrays(self.plan, {2: 100., 4: 100., 8: 100.})
        rows = study.comparison_rows(self.plan, arrays)
        available = {case['key'] for case in self.plan['cases']}
        for item in study.width_confidence_sets(self.plan, rows, available):
            self.assertEqual(item['statistical_set'], [2, 4, 8])
        arrays = synthetic_arrays(self.plan, {2: 100., 4: 110., 8: 90.})
        refined = {key: value[:8].copy() for key, value in arrays.items() if key[0] == 'baseline-n8'}
        for value in refined.values():
            value[:, study.GDP] += 30.
        rows = study.comparison_rows(self.plan, arrays, refined)
        comparison = next(row for row in rows if row['kind'] == 'within_class_width'
                          and row['left_width'] == 4 and row['right_width'] == 8
                          and row['left_family'] == 'D')
        self.assertEqual(comparison['statistical_status'], 'left_higher')
        self.assertEqual(comparison['numerical_scope'], 'finite_joint_refinement_degenerate')
        self.assertAlmostEqual(comparison['refinement_error_lower'], -30.)
        self.assertFalse(comparison['finite_refinement_robust'])


class DurableEvaluation(unittest.TestCase):
    def test_completed_case_is_reused_and_corruption_prevents_reuse(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, out = root / 'pilot', root / 'confirmation'
            pilot_fixture(source, widths=(2,), cohorts=('baseline',))
            plan = study.freeze_panel(source, widths=(2,), cohorts=('baseline',),
                include_perfect=False, paths=4, audit_paths=2)
            executable = root / 'test-binary'
            executable.write_bytes(b'fake evaluator for durable I/O test')

            class FakeEvaluator:
                def __init__(self, config, **kwargs):
                    self.paths = kwargs['paths']
                    self.lib = SimpleNamespace(_name=str(executable))

                def evaluate(self, profiles, autonomy):
                    self.autonomy = autonomy
                    raw = np.zeros((len(profiles), self.paths, 3, len(METRICS)))
                    raw[..., study.GDP] = 100.
                    return raw

                def manifest(self):
                    return dict(test_only=True)

            with patch.object(study, 'Evaluator', side_effect=FakeEvaluator) as evaluator:
                study.run_case(out, plan, plan['cases'][0], workers=1)
                study.run_case(out, plan, plan['cases'][0], workers=1)
                self.assertEqual(evaluator.call_count, 1)
                report = study.report(out, plan)
                self.assertEqual(report['status'], 'completed')
                self.assertEqual(report['completed_comparisons'], plan['primary_family_size'])
                self.assertFalse(report['numerical_certified'])
                self.assertIn('zero observed events', report['cases'][0]['families']['D']['secondary_inference'])
                target = out / 'cases' / 'baseline-n2' / 'final-paths.npz'
                with target.open('ab') as stream:
                    stream.write(b'corrupted')
                with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                    study.run_case(out, plan, plan['cases'][0], workers=1)
                self.assertEqual(evaluator.call_count, 1)


if __name__ == '__main__':
    unittest.main()
