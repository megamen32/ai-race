import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import run_v11_numeric_pipeline as pipeline

class NumericalWarmStartTests(unittest.TestCase):
    def test_corrected_series_starts_at_declared_iteration_without_reusing_old_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory);commands=[]
            def run(command,folder,kind,state,progress):
                commands.append((kind,command))
                return dict(directory=str(folder),report_sha256='a'*64)
            native=SimpleNamespace(path=Path('/tmp/native'),
                identity=dict(provenance='verified_build_receipt',native_sha256='b'*64))
            with patch.object(pipeline,'NativeEngine',return_value=native), \
                 patch.object(pipeline,'completed_stage',return_value=dict(report_sha256='c'*64)), \
                 patch.object(pipeline,'run_child',side_effect=run):
                result=pipeline.main(['--out',str(p/'out'),'--initial-continuation-run',str(p/'v3'),
                    '--warm-start-policy-run',str(p/'q3'),'--start-iteration','4','--iterations','4',
                    '--native-bin','/tmp/native'])
            self.assertEqual(result,0)
            self.assertEqual([kind for kind,_ in commands],['conditional','continuation'])
            q=commands[0][1]
            self.assertNotIn('--allow-unresolved-holdout',q)
            self.assertEqual(q[q.index('--iteration')+1],'4')
            self.assertEqual(q[q.index('--policy-dir')+1],str(p/'q3/fits'))
            self.assertEqual(q[q.index('--continuation-dir')+1],str(p/'v3/fits'))
            state=json.loads((p/'out/summary.json').read_text())
            self.assertFalse(state['scientific_valid'])
            self.assertFalse(state['starting_policy']['earlier_labels_reused'])
            plan=json.loads((p/'out/plan.json').read_text())
            self.assertEqual(plan['start_iteration'],4)
            self.assertEqual(plan['iterations'],4)

    def test_later_start_cannot_silently_substitute_bootstrap(self):
        with tempfile.TemporaryDirectory() as directory:
            args=['--out',directory,'--initial-continuation-run',directory,'--native-bin','/tmp/native']
            for extra in (['--start-iteration','4'],
                          ['--start-iteration','1','--warm-start-policy-run',directory],
                          ['--start-iteration','21','--warm-start-policy-run',directory]):
                with self.assertRaises(SystemExit):
                    pipeline.main(args+extra)

if __name__=='__main__':unittest.main()
