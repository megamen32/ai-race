import copy
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from handoff_v11_numerical_stage import UNITS,validate_plan
from versions.v11.engine import file_sha256


class HandoffBindingTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.native=self.root/'native';self.native.write_bytes(b'frozen')
        self.units=self.root/'units';self.units.mkdir()
        self.plan=dict(schema='ai-race-v11/numerical-stage-handoff/1',llm_workers=0,
            scientific_valid=False,successor_source=str(self.root/'source'),
            successor_native=str(self.native),bound_files={str(self.native):file_sha256(self.native)},units={})
        for unit in UNITS:
            old=self.units/unit;old.write_text('old '+unit)
            new=self.root/(unit+'.next')
            new.write_text('User=roomhacker\nWorkingDirectory='+self.plan['successor_source']+
                '\nExecStart=python script --native-bin '+str(self.native)+'\n')
            self.plan['units'][unit]=dict(candidate=str(new),old_sha256=file_sha256(old),new_sha256=file_sha256(new))

    def test_exact_old_or_new_unit_resumes_after_partial_switch(self):
        validate_plan(self.plan,self.units)
        unit=UNITS[0]
        (self.units/unit).write_bytes(Path(self.plan['units'][unit]['candidate']).read_bytes())
        validate_plan(self.plan,self.units)

    def test_changed_native_or_prepared_units_are_rejected(self):
        self.native.write_bytes(b'changed')
        with self.assertRaises(ValueError):validate_plan(self.plan,self.units)
        self.native.write_bytes(b'frozen')
        Path(self.plan['units'][UNITS[0]]['candidate']).write_text('changed')
        with self.assertRaises(ValueError):validate_plan(self.plan,self.units)

    def test_unrelated_or_changed_live_service_is_rejected(self):
        other=copy.deepcopy(self.plan)
        other['units']['unrelated.service']=other['units'][UNITS[0]]
        with self.assertRaises(ValueError):validate_plan(other,self.units)
        (self.units/UNITS[1]).write_text('human changed the live configuration')
        with self.assertRaises(ValueError):validate_plan(self.plan,self.units)


if __name__=='__main__':unittest.main()
