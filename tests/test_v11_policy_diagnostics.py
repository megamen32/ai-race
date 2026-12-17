import importlib.util
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('v11_policy_diagnostics',ROOT/'scripts/run_v11_policy_diagnostics.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class PolicyDiagnosticTests(unittest.TestCase):
    def test_frozen_representatives_and_paired_counterfactual_streams(self):
        models={(h,s):dict(Path=f'/frozen/H{h}-{s}.json.gz',SHA256=('a' if s=='fit0' else 'b')*64) for h in (6,12,24) for s in ('fit0','fit1')}
        rows=module.requests(models,1,2)
        self.assertEqual(len(rows),108)
        self.assertEqual({int(r['Parameters']['H']) for r in rows},{6,12,24})
        for i in range(0,len(rows),3):
            base,alternate,audit=rows[i:i+3]
            for key in ('WorldID','PathID','Seed','Namespace','Widths','Policies','Parameters','Economic'):
                self.assertEqual(base[key],alternate[key]);self.assertEqual(base[key],audit[key])
            self.assertEqual(base['Widths'][1:],[4,4]);self.assertEqual(base['Years'],60)
            self.assertFalse(base['Audit']);self.assertFalse(alternate['Audit']);self.assertTrue(audit['Audit'])
            self.assertEqual(base['Policy'],audit['Policy']);self.assertNotEqual(base['Policy'],alternate['Policy'])
            self.assertEqual(base['Scope'],'development')
        self.assertTrue(all(r['WorldID'].startswith('d') for r in rows))
        again=module.requests(models,2,1)
        self.assertNotEqual(rows[0]['Namespace'],again[0]['Namespace'])
        self.assertEqual(rows[0]['WorldID'],again[0]['WorldID'])


if __name__=='__main__':unittest.main()
