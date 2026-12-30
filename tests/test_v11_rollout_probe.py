import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('v11_rollout_probe', ROOT / 'scripts/run_v11_rollout_probe.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class ReducedRolloutProbeTests(unittest.TestCase):
    def args(self, **overrides):
        values = dict(pairs=1, families=['D', 'T', 'H'], rights_cells=[2], path_start=0,
                      policy='policy.json', continuation='continuation.json', k0=4, kmax=256,
                      z=2.5, max_value_calls=10000000, focal_only=True, own_choices_only=True, top_n=2)
        return SimpleNamespace(**(values | overrides))

    def test_cli_defaults_are_reduced_and_full_mode_is_explicit(self):
        with patch.object(probe, 'cmd_plan', side_effect=lambda a: probe.rollout_selection(a)):
            self.assertEqual(probe.main(['plan', '--run-dir', '/tmp/probe']),
                             {'FocalOnly': True, 'OwnChoicesOnly': True, 'TopN': 2})
            self.assertEqual(probe.main(['plan', '--run-dir', '/tmp/probe', '--no-focal-only',
                                         '--no-own-choices-only', '--top-n', '0']),
                             {'FocalOnly': False, 'OwnChoicesOnly': False, 'TopN': 0})
            with self.assertRaises(SystemExit):
                probe.main(['plan', '--run-dir', '/tmp/probe', '--top-n', '-1'])

    def test_options_are_in_requests_and_pair_identity_not_event_stream(self):
        with TemporaryDirectory() as d:
            run = Path(d)
            (run/'policy.json').write_text('{}')
            (run/'continuation.json').write_text('{}')
            rows = probe.requests(self.args(), run)
            full = probe.requests(self.args(focal_only=False, own_choices_only=False, top_n=0), run)
        self.assertEqual(len(rows), 6)
        for a, b in zip(rows, full):
            self.assertNotEqual(a['CaseID'], b['CaseID'])
            for k in ('WorldID', 'PathID', 'Seed', 'Namespace', 'Widths', 'Parameters', 'Policies'):
                self.assertEqual(a[k], b[k])
            if probe.case_mode(a['CaseID']) == 'rollout':
                self.assertEqual({k:a['Policy']['Rollout'][k] for k in probe.rollout_selection(self.args())},
                                 probe.rollout_selection(self.args()))
            else:
                self.assertEqual(a['Policy'], b['Policy'])
        for rollout, direct in zip(rows[::2], rows[1::2]):
            self.assertEqual(rollout['CaseID'].rsplit('-', 1)[0], direct['CaseID'].rsplit('-', 1)[0])
            world, family, rights, path, selection = probe.case_cell(rollout['CaseID'].rsplit('-', 1)[0])
            self.assertEqual(family, rollout['CaseID'].split('-')[2])
            self.assertEqual(selection, ('fo1oo1tn2',))
        self.assertEqual(probe.case_cell('d001-n4-D-r2-p00000'), ('d001','D','r2','p00000',()))

    def test_receipt_rejects_mismatched_selection_and_keeps_old_plan(self):
        req = {'CaseID': 'd001-n4-D-r2-p00000-fo1oo1tn2-rollout',
               'Policy': {'Rollout': probe.rollout_selection(self.args())}}
        result = {'provider_id': 'fixture', 'rollout_decision': dict(scientific=False,
                  posterior_calibrated=False, full_solver_benchmark=False, provider_id='fixture',
                  focal_only=True, own_choices_only=True, top_n=2)}
        with patch.object(probe, 'validate', side_effect=lambda wire, result: result):
            self.assertIs(probe.check_result(req, req, result), result)
            for key, wrong in [('top_n', 1), ('focal_only', False), ('own_choices_only', False), ('top_n', True)]:
                bad = dict(result, rollout_decision=dict(result['rollout_decision'], **{key: wrong}))
                with self.assertRaises(ValueError):
                    probe.check_result(req, req, bad)
            old = {'CaseID':'d001-n4-D-r2-p00000-rollout','Policy':{'Rollout':{}}}
            old_result = dict(result, rollout_decision={k:v for k,v in result['rollout_decision'].items()
                                                       if k not in ('focal_only','own_choices_only','top_n')})
            self.assertIs(probe.check_result(old, old, old_result), old_result)


if __name__ == '__main__':
    unittest.main()
