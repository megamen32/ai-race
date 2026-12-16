import copy
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import run_v11_numeric_pipeline as pipeline
from v11_conditional_completion import CONTRACT,unresolved_holdout_cases,check_unresolved_report
from versions.v11.engine import encoded,file_sha256,object_sha256

def cohort():
    requests=[dict(CaseID=s,Split=s,WorldID='d000',Width=4,Widths=[4,4,4],
        PathID='0',Iteration=5,Parameters={'H':6}) for s in ('fit0','fit1','holdout')]
    plan=dict(requests=requests,native={'native_sha256':'b'*64})
    receipts=[dict(case_id=r['CaseID'],split=r['Split'],status='failed' if r['Split']=='holdout' else 'complete',
        failure='unrepresentable positive control' if r['Split']=='holdout' else '',
        native_sha256='b'*64,request_sha256=object_sha256(r),
        gzip_sha256='c'*64,rows=5,scientific_valid=False,plan_sha256=object_sha256(plan)) for r in requests]
    summary=dict(receipts=receipts,failed=1,finished=3,planned=3,
        plan_sha256=object_sha256(plan),scientific_valid=False)
    return plan,summary


class ConditionalDevelopmentCompletionTests(unittest.TestCase):
    def test_explicit_development_keeps_every_failed_holdout(self):
        plan,summary=cohort();before=copy.deepcopy((plan,summary))
        with self.assertRaises(ValueError):
            unresolved_holdout_cases(plan,summary)
        rows=unresolved_holdout_cases(plan,summary,allow=True)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['case_id'],'holdout')
        self.assertEqual(rows[0]['retained_partial_rows'],5)
        self.assertEqual((plan,summary),before)

    def test_failed_training_transport_missing_and_mislabeled_cases_still_block(self):
        for kind in ('training','transport','missing','duplicate','wrong_count','relabel','source'):
            with self.subTest(kind=kind):
                plan,summary=cohort()
                bad=summary['receipts'][-1]
                if kind=='training':
                    summary['receipts'][0]['status']='failed';summary['receipts'][0]['failure']='training failed';summary['failed']=2
                elif kind=='transport':bad['status']='transport_incomplete'
                elif kind=='missing':summary['receipts'].pop()
                elif kind=='duplicate':summary['receipts'].append(copy.deepcopy(bad))
                elif kind=='wrong_count':summary['failed']=0
                elif kind=='relabel':bad['split']='fit0'
                elif kind=='source':bad['native_sha256']='a'*64
                with self.assertRaises(ValueError):
                    unresolved_holdout_cases(plan,summary,allow=True)

    def make_report(self,folder):
        plan,summary=cohort()
        case=folder/'cases'/'holdout';case.mkdir(parents=True)
        request=plan['requests'][-1]
        value=dict(request,Status='failed',Failure=summary['receipts'][-1]['failure'],
            EffectiveWidths=request['Widths'],Scientific=False,PosteriorCalibrated=False,FullSolverBenchmark=False)
        (case/'result.json.gz').write_bytes(gzip.compress(encoded(value),mtime=0))
        summary['receipts'][-1]['gzip_sha256']=file_sha256(case/'result.json.gz')
        unresolved=unresolved_holdout_cases(plan,summary,allow=True)
        report=dict(schema='ai-race-v11/conditional-fit-report/1',scientific_valid=False,
            training_manifest_sha256=object_sha256(plan),development_continuation_contract=CONTRACT,
            unresolved_holdout=unresolved,holdout_complete=False,
            independent_holdout_precision_passed=False,coverage_passed=False,
            checks=[dict(precision_passed=False)])
        (folder/'plan.json').write_bytes(encoded(plan));(folder/'summary.json').write_bytes(encoded(summary))
        return summary,report

    def test_eligible_development_fitting_is_pending_until_report_is_published(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);self.make_report(folder)
            self.assertIsNone(pipeline.completed_stage(folder,'conditional'))
            summary=json.loads((folder/'summary.json').read_bytes())
            summary['receipts'][0]['status']='failed';summary['receipts'][0]['failure']='training failed'
            summary['failed']=2
            (folder/'summary.json').write_bytes(encoded(summary))
            with self.assertRaises(ValueError):
                pipeline.completed_stage(folder,'conditional')

    def test_incomplete_holdout_cannot_be_promoted_or_omitted(self):
        for field in ('holdout_complete','independent_holdout_precision_passed','coverage_passed','scientific_valid','checks','unresolved_holdout'):
            with self.subTest(field=field),tempfile.TemporaryDirectory() as tmp:
                folder=Path(tmp);summary,report=self.make_report(folder)
                check_unresolved_report(folder,summary,report)
                if field=='checks':report[field][0]['precision_passed']=True
                elif field=='unresolved_holdout':report[field]=[]
                else:report[field]=True
                with self.assertRaises(ValueError):check_unresolved_report(folder,summary,report)

    def test_pipeline_can_use_complete_training_models_without_relabeling_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp);summary,report=self.make_report(folder)
            fits=folder/'fits';fits.mkdir()
            (fits/'report.json').write_bytes(encoded(report))
            entries=[]
            for h in (6,12,24):
                for split in ('fit0','fit1'):
                    path=fits/f'H{h}-{split}.policy.json.gz';path.write_bytes(b'frozen model')
                    entries.append(dict(horizon=h,split=split,path=path.name,sha256=file_sha256(path)))
            (fits/'policies-index.json').write_bytes(encoded(dict(
                schema='ai-race-v11/conditional-policy-index/1',scientific_valid=False,
                training_manifest_sha256=summary['plan_sha256'],
                report_sha256=file_sha256(fits/'report.json'),policies=entries)))
            result=pipeline.run_child(['/must/not/execute'],folder,'conditional',{},folder/'progress.json')
            self.assertEqual(result['failed'],1)
            self.assertEqual(result['finished'],3)
            self.assertEqual(result['unresolved_holdout_case_ids'],['holdout'])
            self.assertFalse(result['scientific_valid'])
            self.assertFalse(result['independent_holdout_precision_passed'])
            (folder/'cases/holdout/result.json.gz').write_bytes(b'changed')
            with self.assertRaises(ValueError):pipeline.completed_stage(folder,'conditional')

if __name__=='__main__':unittest.main()
