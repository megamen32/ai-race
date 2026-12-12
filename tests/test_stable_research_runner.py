"""Checkpoint and provenance tests; no economic simulation is executed."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from scripts.run_stable_research import OutcomeCache, Runner, groups, plan, sha


class FakeEvaluator:
    def __init__(self, binary, change=0.):
        self.calls=0;self.n=3;self.paths=4;self.years=2;self.seed=123
        self.metrics=('own','consumption','gdp')
        self.config={'rate':.5};self.constants=np.array([.5+change,1.])
        self.ref=SimpleNamespace(rates=lambda config:(np.ones((2,3))*.5,np.ones((2,3))*.9))
        self.politics=SimpleNamespace(alpha=np.ones((2,3))*.5,power_values=np.arange(12.).reshape(2,2,3))
        self.lib=SimpleNamespace(_name=str(binary))

    def outcomes(self, profiles, pathwise=False):
        self.calls+=1
        count=1 if np.asarray(profiles).ndim==2 else len(profiles)
        shape=(count,self.paths,self.n,3) if pathwise else (count,self.n,3)
        return np.full(shape,float(np.asarray(profiles).sum()))

    def payoffs(self, profiles, objective):
        return self.outcomes(profiles)[:,:,0]

    def report(self, profiles):
        return self.outcomes(profiles).tolist()


class Checkpoints(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.binary=self.root/'test.so';self.binary.write_bytes(b'test binary identity')
        self.runner=Runner.__new__(Runner);self.runner.out=self.root
        self.runner.contract={'source_tree_sha256':'test-source'}
        self.runner.status=lambda *a,**k:None
        self.runner.unchanged=lambda:None
        self.profiles=np.ones((2,3,8))

    def evaluator(self, label='case/train', change=0.):
        inner=FakeEvaluator(self.binary,change)
        return inner,OutcomeCache(inner,self.runner,label)

    def test_resume_reuses_verified_identical_call_including_payoff_dispatch(self):
        first,proxy=self.evaluator()
        expected=proxy.payoffs(self.profiles,'growth')
        self.assertEqual(first.calls,1)
        second,resumed=self.evaluator()
        np.testing.assert_array_equal(resumed.payoffs(self.profiles,'growth'),expected)
        self.assertEqual(second.calls,0)
        resumed.outcomes(self.profiles,pathwise=True)
        self.assertEqual(second.calls,1,'Pathwise and aggregated calls must not share a checkpoint')

    def test_changed_actual_inputs_reject_same_snapshot_label(self):
        self.evaluator()
        with self.assertRaisesRegex(ValueError,'Actual numerical inputs changed'):
            self.evaluator(change=.01)

    def test_corrupted_output_is_rejected_before_it_can_be_selected(self):
        _,proxy=self.evaluator();proxy.outcomes(self.profiles)
        target=next((self.root/'checkpoints/case/train').glob('*.npy'))
        target.write_bytes(b'incomplete output')
        with self.assertRaisesRegex(ValueError,'Corrupt numerical checkpoint'):
            proxy.outcomes(self.profiles)

    def test_interrupted_step_preserves_attempt_and_reuses_outcome_chunks(self):
        folder=self.root/'raw/case'
        def interrupted(destination):
            destination.mkdir(parents=True)
            _,proxy=self.evaluator();proxy.outcomes(self.profiles)
            (destination/'partial.json').write_text('{}')
            raise RuntimeError('interrupted')
        with self.assertRaisesRegex(RuntimeError,'interrupted'):
            self.runner.step('case',folder,interrupted)
        inner=None
        def finish(destination):
            nonlocal inner
            destination.mkdir(parents=True)
            inner,proxy=self.evaluator();proxy.outcomes(self.profiles)
            (destination/'result.json').write_text('{"complete":true}')
        self.runner.step('case',folder,finish)
        self.assertEqual(inner.calls,0)
        self.assertEqual(len(list((self.root/'attempts').rglob('partial.json'))),1)
        self.runner.step('case',folder,lambda _:self.fail('Complete step should be skipped'))
        (folder/'result.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'Completed step was modified'):
            self.runner.step('case',folder,finish)

    def test_actual_rates_power_arrays_and_binary_are_frozen(self):
        self.evaluator()
        receipt=json.loads((self.root/'snapshots/case/train.json').read_text())
        self.assertIn('politics.alpha',receipt['arrays'])
        self.assertIn('politics.power_values',receipt['arrays'])
        self.assertIn('reference_alpha',receipt['arrays'])
        self.assertEqual(sha(self.root/receipt['binary']),sha(self.binary))
        for entry in receipt['arrays'].values():
            self.assertEqual(sha(self.root/entry['blob']),entry['file_sha256'])

    def test_exact_integer_tables_and_denominators_are_saved_without_pickle(self):
        inner=FakeEvaluator(self.binary)
        wanted=[0,2**513,-(3**333)]
        inner.politics.power_numerators=np.array(wanted,dtype=object)
        inner.politics.power_denominator=10**150+1
        inner.politics.exact_discount=Fraction(97,100)
        OutcomeCache(inner,self.runner,'exact')
        receipt=json.loads((self.root/'snapshots/exact.json').read_text())
        entry=receipt['arrays']['politics.power_numerators']
        with (self.root/entry['blob']).open('rb') as handle:
            self.assertEqual(handle.readline(),b'AIRACE-INTEGER-ARRAY-V1\n')
            header=json.loads(handle.read(int.from_bytes(handle.read(8),'big')))
            self.assertEqual(header['shape'],[3])
            actual=[]
            for _ in wanted:
                count=int.from_bytes(handle.read(8),'big',signed=True)
                actual.append(int.from_bytes(handle.read(abs(count)),'big')*(-1 if count<0 else 1))
            self.assertEqual(actual,wanted)
            self.assertEqual(handle.read(),b'')
        self.assertEqual(receipt['exact_values']['politics.power_denominator'],{'integer':str(10**150+1)})
        self.assertEqual(receipt['exact_values']['politics.exact_discount'],{'numerator':'97','denominator':'100'})

    def test_heldout_decisions_and_precision_counters_follow_cached_outcomes(self):
        class Audited(FakeEvaluator):
            numerical_contract='test-refinement-v1'
            def audit_outcomes(self, profiles):
                values=self.outcomes(profiles,pathwise=True)
                self.precision_stats={'callback_calls':2,'max_precision_bits':96}
                return {'outcomes':values,'decisions':np.zeros((2,4,2,3,4),dtype=np.int32)}
        inner=Audited(self.binary);inner.precision_stats={'callback_calls':0,'max_precision_bits':0}
        proxy=OutcomeCache(inner,self.runner,'audited');proxy.outcomes(self.profiles,pathwise=True)
        receipt_path=next((self.root/'checkpoints/audited').glob('*.json'))
        receipt=json.loads(receipt_path.read_text())
        self.assertEqual(receipt['precision_stats_after']['callback_calls'],2)
        self.assertEqual(receipt['decisions']['channels'],['mode','control_before','project','constitution'])
        self.assertEqual(sha(self.root/receipt['decisions']['path']),receipt['decisions']['sha256'])
        audited=proxy.audit_outcomes(self.profiles)
        self.assertEqual(audited['decisions'].shape,(2,4,2,3,4))
        np.testing.assert_array_equal(audited['outcomes'],proxy.outcomes(self.profiles,pathwise=True))
        self.assertEqual(inner.calls,1)

    def test_plan_covers_all_ten_cells_without_an_evaluator(self):
        args=argparse.Namespace(out=self.root/'run',experiment='test',workers=16,chunk=32)
        cells={(g['n'],g['horizon'],fee) for g in groups(args) for fee in g['costs']}
        self.assertEqual(cells,{(3,h,f) for h in (6,12,24) for f in (0.,.02,.1)}|{(2,12,0.)})
        p=plan(args);self.assertEqual(p['heldout_seed'],p['seed']+991237)
        self.assertEqual(p['rules_per_shared_case'],225)
        self.assertEqual(p['training_paths'],256);self.assertEqual(p['heldout_paths'],4096)
        self.assertFalse((self.root/'run').exists())

    def test_resume_rejects_changed_source_contract(self):
        args=argparse.Namespace(out=self.root/'run',experiment='test',workers=16,chunk=32,resume=False)
        with patch('scripts.run_stable_research.source_files',return_value={}),patch('scripts.run_stable_research.runtime',return_value={'test':'runtime'}):
            Runner(args)
            args.resume=True
            Runner(args)
            with patch('scripts.run_stable_research.source_files',return_value={'new.py':'changed'}):
                with self.assertRaisesRegex(ValueError,'identical source/runtime/plan'):
                    Runner(args)


if __name__=='__main__':unittest.main()
