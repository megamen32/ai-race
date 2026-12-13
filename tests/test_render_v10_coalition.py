"""Scientific reporting checks with explicitly synthetic, non-public fixtures."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('coalition_report', ROOT/'scripts/render_v10_coalition.py')
report = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(report)
from render_v10_results import crossing_evidence, crossing_markdown, load_supporting_checks


def crossing_fixture(model='coalition'):
    def ci(value):
        return dict(estimate=value, lower=value-.2, upper=value+.2, family_size=34)
    rows = []
    for turns in (5, 10):
        boundaries = [dict(turn=k, year=5*(k+1), comparisons={
            'T-D': dict(simultaneous=ci(1 if k == 0 else -1)),
            'T-H': dict(simultaneous=ci(-1)),
        }) for k in range(turns+1)]
        rows.append(dict(turns=turns, simultaneous_family_size=34, boundaries=boundaries))
    return dict(SYNTHETIC_TEST_DATA=True, schema='v10-course-crossings-v1', model=model,
                rows=rows, paths=1024, frozen_selection_sha256='a'*64)


class CrossingReportingTests(unittest.TestCase):
    def test_loss_before_first_turn_is_not_a_reversal(self):
        evidence = crossing_evidence(crossing_fixture(), 'coalition', 'a'*64)
        rows = [r for r in evidence['rows'] if r['comparison'] == 'T-H']
        self.assertTrue(all(r['first_loss_turn'] == 0 for r in rows))
        self.assertTrue(all(not r['confirmed_earlier_advantage'] for r in rows))
        text = '\n'.join(crossing_markdown(evidence))
        self.assertIn('до первого поворота', text)
        self.assertIn('без подтверждённого прежнего преимущества', text)

    def test_reversal_requires_a_positive_earlier_simultaneous_interval(self):
        raw = crossing_fixture()
        evidence = crossing_evidence(raw, 'coalition')
        self.assertTrue(all(r['confirmed_earlier_advantage'] for r in evidence['rows'] if r['comparison']=='T-D'))
        for schedule in raw['rows']:
            schedule['boundaries'][0]['comparisons']['T-D']['simultaneous']['lower'] = 0
        evidence = crossing_evidence(raw, 'coalition')
        self.assertFalse(any(r['confirmed_earlier_advantage'] for r in evidence['rows']))

    def test_missing_interval_or_wrong_selection_does_not_confirm_a_result(self):
        raw = crossing_fixture()
        with self.assertRaisesRegex(ValueError, 'другим замороженным'):
            crossing_evidence(raw, 'coalition', 'b'*64)
        with self.assertRaisesRegex(ValueError, 'спецификация'):
            crossing_evidence(raw, 'initial')
        del raw['rows'][0]['boundaries'][0]['comparisons']['T-D']['simultaneous']['upper']
        with self.assertRaisesRegex(ValueError, 'интервал'):
            crossing_evidence(raw, 'coalition')

    def test_missing_course_boundary_is_not_a_completed_schedule(self):
        raw = crossing_fixture()
        raw['rows'][0]['boundaries'].pop()
        with self.assertRaisesRegex(ValueError, 'границ курсов'):
            crossing_evidence(raw, 'coalition')

    def test_initial_loader_reads_the_completed_audit_instead_of_pending_text(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root/'turn-crossings').mkdir()
            (root/'turn-crossings/summary.json').write_text(json.dumps(crossing_fixture('initial')))
            checks = load_supporting_checks(root, 'https://example.test/repo')
            self.assertEqual(checks['turn_crossings']['status'], 'reported')
            self.assertEqual(len(checks['turn_crossings']['rows']), 4)
            self.assertIn('завершена', checks['turn_crossings']['summary'])


class SupportingEvidenceTests(unittest.TestCase):
    def test_zero_sample_risk_difference_is_not_a_probability_equality_certificate(self):
        interval = dict(estimate=0., lower=0., upper=0.)
        before = copy.deepcopy(interval)
        text = report.format_interval(interval, 'catastrophe')
        self.assertIn('наблюдаемая разность', text)
        self.assertIn('вырожден', text)
        self.assertIn('равенство вероятностей не установлено', text)
        self.assertEqual(interval, before)

    def test_risk_qualifier_preserves_nonzero_uncertainty_and_individual_wilson_bounds(self):
        self.assertEqual(report.format_interval(dict(estimate=0., lower=-.1, upper=.1), 'catastrophe'),
                         '0.000 [-0.100; 0.100]')
        self.assertEqual(report.format_interval(dict(estimate=0., lower=0., upper=.001)),
                         '0.000 [0.000; 0.001]')
        self.assertNotIn('вероятностей', report.format_interval(dict(estimate=0., lower=0., upper=0.), 'gdp'))

    def test_diagnostic_country_output_cannot_be_published(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root/'protocol.json').write_text(json.dumps(dict(diagnostic_only=True)))
            with self.assertRaisesRegex(ValueError, 'Diagnostic'):
                report.country_cases(root)

    def test_missing_five_group_numerics_is_not_reported_as_passed(self):
        with tempfile.TemporaryDirectory() as name:
            self.assertEqual(report.numerical_data(Path(name), 5),
                             dict(available=False, passed=None, groups=5, actual_numpy=[]))

    def test_duel_map_counts_keep_undecided_and_exploratory_scope(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); (root/'duels-map').mkdir()
            matrix = dict(empirical_pure_nash=[dict(families=['H','H'])])
            row = dict(case='synthetic', matrices={o:copy.deepcopy(matrix) for o in report.OBJECTIVES},
                       pointwise_profitable_deviations=3, familywise_profitable_deviations=0,
                       p5_reporting=dict(exploratory_by_path_count=True))
            raw = dict(SYNTHETIC_TEST_DATA=True, completed_cases=1, planned_cases=144,
                       family_size=31104, cases=[row])
            (root/'duels-map/summary.json').write_text(json.dumps(raw))
            data = report.duel_map_data(root)
            self.assertEqual((data['completed'], data['expected']), (1,144))
            self.assertEqual(data['familywise_profitable'], 0)
            self.assertEqual(data['p5_exploratory_cases'], 1)
            self.assertEqual(data['equilibrium_counts']['gdp'], {'H/H':1})
            self.assertIn('no wider-theta', data['scope'])

    def test_duplicate_duel_receipts_are_rejected(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); (root/'duels-map').mkdir()
            (root/'duels-map/summary.json').write_text(json.dumps(dict(
                completed_cases=2, planned_cases=144, cases=[dict(case='x'),dict(case='x')])) )
            with self.assertRaisesRegex(ValueError, 'duplicate'):
                report.duel_map_data(root)

    def test_old_model_execution_bridge_is_rejected(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); (root/'russia').mkdir()
            traces = [dict(horizon=h, regime=f, fields=['W_annual'], sha256='a'*64)
                      for h in (6,12,24) for f in ('D','T','H')]
            (root/'russia/regime-bridge.json').write_text(json.dumps(dict(source_traces=traces)))
            with self.assertRaisesRegex(ValueError, 'coalition specification'):
                report.bridge_data(root)

    def test_follower_mapping_is_checked_before_bridge_reporting(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name); (root/'russia').mkdir()
            traces = [dict(horizon=h, regime=f, fields=['support_threshold','coalition_mask'], sha256='a'*64)
                      for h in (6,12,24) for f in ('D','T','H')]
            (root/'russia/regime-bridge.json').write_text(json.dumps(dict(
                source_traces=traces, satellite_country_source_indices=[0,1,2])))
            with self.assertRaisesRegex(ValueError, 'mapped to the follower'):
                report.bridge_data(root)


if __name__ == '__main__':
    unittest.main()
