import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('numeric_pipeline',ROOT/'scripts/run_v11_numeric_pipeline.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class NumericPipelineResumeTests(unittest.TestCase):
    def write_complete(self,folder):
        (folder/'fits').mkdir(parents=True)
        (folder/'summary.json').write_text(json.dumps(dict(failed=0,finished=12,planned=12,plan_sha256='a'*64)))
        (folder/'fits/report.json').write_text(json.dumps(dict(schema='ai-race-v11/conditional-fit-report/1',scientific_valid=False,training_manifest_sha256='a'*64,independent_holdout_precision_passed=False)))

    def test_completed_stage_resumes_without_reexecuting_child(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);self.write_complete(folder)
            receipt=module.run_child(['/must/not/be/executed'],folder,'conditional',{},folder/'progress.json')
            self.assertEqual(receipt['finished'],12)
            self.assertFalse(receipt['independent_holdout_precision_passed'])
            self.assertFalse(receipt['scientific_valid'])

    def test_lost_paths_or_changed_report_block_continuation(self):
        for change in ('failure','manifest','promoted'):
            with self.subTest(change=change),tempfile.TemporaryDirectory() as directory:
                folder=Path(directory);self.write_complete(folder)
                name='summary.json' if change=='failure' else 'fits/report.json'
                value=json.loads((folder/name).read_text())
                if change=='failure':value['failed']=1
                elif change=='manifest':value['training_manifest_sha256']='b'*64
                else:value['scientific_valid']=True
                (folder/name).write_text(json.dumps(value))
                with self.assertRaises(ValueError):module.completed_stage(folder,'conditional')


if __name__=='__main__':unittest.main()
