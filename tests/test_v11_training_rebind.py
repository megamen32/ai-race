import copy
import importlib.util
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('training_rebind',ROOT/'scripts/rebind_v11_training_run.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class ExactTrainingReuseTests(unittest.TestCase):
    def test_only_orchestration_source_can_differ(self):
        old=dict(schema='ai-race-v11/conditional-training-plan/1',runner_sha256='a'*64,
            native=dict(native_sha256='b'*64),requests=[dict(CaseID='case',ObservationYears=[0,59],Widths=[20,4,4])])
        new=copy.deepcopy(old);new['runner_sha256']='c'*64
        module.compatible_plans(old,new)
        for changed in ('native','horizon','rival','denominator'):
            with self.subTest(changed=changed):
                bad=copy.deepcopy(new)
                if changed=='native':bad['native']['native_sha256']='d'*64
                elif changed=='horizon':bad['requests'][0]['ObservationYears']=[0,58]
                elif changed=='rival':bad['requests'][0]['Widths'][1]=20
                else:bad['requests']=[]
                with self.assertRaises(ValueError):module.compatible_plans(old,bad)


if __name__=='__main__':unittest.main()
