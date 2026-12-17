import gzip
from pathlib import Path
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import compare_v11_control_recovery as c
class ControlRecoveryComparisonTests(unittest.TestCase):
    def test_only_declared_timing_fields_are_excluded(self):
        a=dict(value=[1.,2.],nested=dict(Seconds=3,year=4))
        b=dict(value=[1.,2.],nested=dict(Seconds=9,year=4))
        self.assertEqual(c.fingerprint(a),c.fingerprint(b))
        b['nested']['year']=5
        self.assertNotEqual(c.fingerprint(a),c.fingerprint(b))
    def test_negative_zero_from_go_json_is_not_lost(self):
        with tempfile.TemporaryDirectory() as d:
            paths=[]
            for name,payload in [('a',b'{"value":-0}'),('b',b'{"value":0}')]:
                p=Path(d)/name;p.write_bytes(gzip.compress(payload));paths.append(p)
            a,b=map(c.read_payload,paths)
            self.assertNotEqual(c.fingerprint(a),c.fingerprint(b))
    def test_recovered_or_failed_cases_never_count_as_unchanged(self):
        self.assertEqual(c.comparison_kind('failed','complete',True),'recovered')
        self.assertEqual(c.comparison_kind('complete','failed',True),'new_failure')
        self.assertEqual(c.comparison_kind('failed','failed',True),'still_unresolved')
        self.assertEqual(c.comparison_kind('complete','complete',False),'changed_complete')
    def test_unrepresentable_positive_control_is_a_retained_payload_change(self):
        a={'control':0}
        b={'control':0,'extended_control':{'Mantissa':.5,'Exponent':-2700}}
        self.assertNotEqual(c.fingerprint(a),c.fingerprint(b))
if __name__=='__main__':unittest.main()
