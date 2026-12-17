import copy
import importlib.util
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('v11_checkpoint_audits',ROOT/'scripts/run_v11_checkpoint_audits.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class CheckpointAuditTests(unittest.TestCase):
    def test_frozen_on_policy_audit_and_both_terminal_fits(self):
        models={(h,s):dict(Path=f'/frozen/H{h}-{s}',SHA256=('a' if s=='fit0' else 'b')*64) for h in (6,12,24) for s in ('fit0','fit1')}
        cases=module.requests(models,models,1,1,4)
        self.assertEqual(len(cases),90)
        self.assertEqual({r['ObservationYears'][0] for r in cases},{0,10,20,40,59})
        for r in cases:
            self.assertEqual(r['Split'],'audit');self.assertTrue(r['AuditCheckpoints']);self.assertTrue(r['DoubleHorizon'])
            self.assertEqual(r['Widths'][1:],[4,4]);self.assertNotEqual(r['Continuation'],r['AlternativeContinuation'])
            self.assertEqual(r['PathsPerLabel'],4)
        with self.assertRaises(ValueError):module.requests(models,models,1,1,4,years=(0,20,59))

    def test_shared_changes_cancel_in_paired_gain_but_remain_in_private_values(self):
        def branch(offset):
            items=[dict(Name=name,Horizon=h,PathValues=[10.+delta+offset,12.+delta+offset],TerminalValues=[delta,delta])
                for name,h,delta in [('H_fit0',6,0),('H_fit1',6,1),('2H_fit0',12,2)]]
            return dict(Checkpoints=items,PathValues=items[-1]['PathValues'])
        row=dict(Baseline=branch(0),Action=branch(3))
        checked=module.checkpoint_differences(row,6,2)
        self.assertEqual(len(checked),6)
        self.assertTrue(all(r['relative_changes']==[0.,0.] for r in checked if r['target']=='paired_gain'))
        self.assertTrue(all(r['relative_changes'][0]>0 for r in checked if r['target']!='paired_gain'))
        broken=copy.deepcopy(row);broken['Action']['Checkpoints'][0]['Horizon']=12
        with self.assertRaises(ValueError):module.checkpoint_differences(broken,6,2)
        broken=copy.deepcopy(row);broken['Action']['Checkpoints'].pop()
        with self.assertRaises(ValueError):module.checkpoint_differences(broken,6,2)


if __name__=='__main__':unittest.main()
