import importlib.util
import fcntl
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
        entries=[]
        for h in (6,12,24):
            for split in ('fit0','fit1'):
                name=f'H{h}-{split}.policy.json.gz';path=folder/'fits'/name
                path.write_bytes(f'frozen-model-{h}-{split}'.encode())
                entries.append(dict(horizon=h,split=split,path=name,sha256=module.file_sha256(path)))
        (folder/'fits/policies-index.json').write_text(json.dumps(dict(schema='ai-race-v11/conditional-policy-index/1',
            scientific_valid=False,training_manifest_sha256='a'*64,report_sha256=module.file_sha256(folder/'fits/report.json'),policies=entries)))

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

    def test_active_fit_and_report_without_index_are_not_published(self):
        with tempfile.TemporaryDirectory() as directory:
            folder=Path(directory);self.write_complete(folder)
            with (folder/'fits/fit.lock').open('a+b') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                self.assertIsNone(module.completed_stage(folder,'conditional'))
            self.assertIsNotNone(module.completed_stage(folder,'conditional'))
            (folder/'fits/policies-index.json').unlink()
            self.assertIsNone(module.completed_stage(folder,'conditional'))

    def test_artifact_and_index_corruption_block_resume(self):
        for change in ('model','index','missing'):
            with self.subTest(change=change),tempfile.TemporaryDirectory() as directory:
                folder=Path(directory);self.write_complete(folder)
                path=folder/'fits/H6-fit0.policy.json.gz'
                if change=='model':path.write_bytes(b'changed')
                elif change=='missing':path.unlink()
                else:
                    index=folder/'fits/policies-index.json';value=json.loads(index.read_bytes())
                    value['report_sha256']='b'*64;index.write_text(json.dumps(value))
                with self.assertRaises(ValueError):module.completed_stage(folder,'conditional')


if __name__=='__main__':unittest.main()
