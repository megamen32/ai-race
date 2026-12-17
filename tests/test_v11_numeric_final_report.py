import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import finalize_v11_numeric_series as m

class NumericalFinalReportTests(unittest.TestCase):
    def test_waits_for_dependent_audits_after_main_finishes(self):
        main={'status':'development_iteration_limit_reached'}
        states={name:{'status':value} for name,value in m.FINISHED.items()}
        self.assertEqual(m.finalization_state(main,states),'ready')
        states['opening_audits']={'status':'waiting_for_policy_and_continuation'}
        self.assertEqual(m.finalization_state(main,states),'waiting')
        states['opening_audits']={'status':'blocked_by_recorded_audit_failure'}
        self.assertEqual(m.finalization_state(main,states),'blocked')

    def test_iteration_count_and_sampling_denominators_cannot_be_shortened(self):
        rows=m.expected_stage_counts(5,20,1,1,1,[4,20],128,8)
        self.assertEqual(len(rows),66)
        self.assertEqual(sum(r['expected'] for r in rows),113472)
        self.assertEqual(sum(r['expected'] for r in rows if r['kind']=='conditional'),92160)
        for args in [(5,19,1,1,1,[4,20],128,8),(5,20,1,1,1,[20],128,8),(5,20,1,1,1,[4,20],64,8)]:
            with self.assertRaises(ValueError):m.expected_stage_counts(*args)

    def test_a_completed_development_series_cannot_become_a_full_study(self):
        rows=[dict(kind=kind,iteration=20,complete=True,accuracy=dict(precision_passed=False))
              for kind in ('conditional','continuation','checkpoints','opening_audits')]
        result=m.verdict(rows,'ready')
        self.assertTrue(result['numerical_series_complete'])
        self.assertFalse(result['all_recorded_precision_checks_passed'])
        self.assertFalse(result['full_study_complete'])
        for row in rows:row['accuracy']['precision_passed']=True
        result=m.verdict(rows,'ready')
        self.assertTrue(result['all_recorded_precision_checks_passed'])
        self.assertFalse(result['scientific_valid'])
        self.assertFalse(result['full_study_complete'])

    def test_early_development_errors_do_not_replace_final_iteration_accuracy(self):
        rows=[dict(kind=kind,iteration=20,complete=True,accuracy=dict(precision_passed=True))
              for kind in ('conditional','continuation','checkpoints','opening_audits')]
        rows.append(dict(kind='conditional',iteration=5,complete=True,accuracy=dict(precision_passed=False)))
        result=m.verdict(rows,'ready')
        self.assertTrue(result['final_recorded_precision_checks_passed'])
        self.assertFalse(result['all_recorded_precision_checks_passed'])
        self.assertFalse(result['scientific_valid'])

    def test_final_report_is_written_with_checked_content_hashes(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);out=base/'report';out.mkdir()
            spec=dict(kind='conditional',iteration=20,expected=1)
            row=dict(**spec,finished=1,failed=0,complete=True,status='verified',
                     accuracy=dict(checked=1,passed=0,precision_passed=False))
            identity=(dict(source_commit='a'*40,native_sha256='b'*64),{'manifest':'frozen'},[spec],{})
            with patch.object(m,'source_identity',return_value=identity),patch.object(m,'verify_stage',return_value=row):
                value=m.finalize(base,out,'ready',{}, {})
            receipt=m.read_json(out/'report-receipt.json')
            self.assertEqual(receipt['report_status'],'report_written')
            self.assertEqual(receipt['report_sha256'],m.file_sha256(out/'report.json'))
            self.assertEqual(receipt['markdown_sha256'],m.file_sha256(out/'report.md'))
            self.assertFalse(receipt['full_study_complete'])

    def test_accuracy_claim_must_match_the_recorded_checks(self):
        report=dict(scientific_valid=False,checks=[dict(precision_passed=False,independent_path_clusters=2)],
                    strata=[],independent_holdout_precision_passed=False)
        self.assertEqual(m.compact_precision(report,'continuation')['minimum_independent_clusters'],2)
        report['independent_holdout_precision_passed']=True
        with self.assertRaises(ValueError):m.compact_precision(report,'continuation')
        report['scientific_valid']=True
        with self.assertRaises(ValueError):m.compact_precision(report,'continuation')

    def test_opening_report_checks_are_nested_and_keep_all_128_draws(self):
        report=dict(scientific_valid=False,complete_information_sets=18,failed_cases=[],
            sampled_precision_passed=False,roots=[dict(posterior_draws=128,
                checks=[dict(sampled_error_within_tolerance=False)]) for _ in range(18)])
        result=m.compact_precision(report,'opening_audits')
        self.assertEqual((result['checked'],result['passed']),(18,0))
        report['roots'][0]['posterior_draws']=127
        with self.assertRaises(ValueError):m.compact_precision(report,'opening_audits')

    def fixture(self,folder):
        native='a'*64;economic={'constant':1}
        request={'CaseID':'case0','Schema':'fixture'}
        plan=dict(scientific_valid=False,native=dict(native_sha256=native),requests=[request])
        digest=m.object_sha256(plan)
        summary=dict(scientific_valid=False,plan_sha256=digest,planned=1,finished=1,failed=0)
        case=folder/'cases/case0';case.mkdir(parents=True)
        payload=case/'result.json.gz';payload.write_bytes(b'preserved opaque result')
        receipt=dict(case_id='case0',status='complete',scientific_valid=False,plan_sha256=digest,
                     native_sha256=native,request_sha256=m.object_sha256(dict(request,Economic=economic)),
                     gzip_sha256=m.file_sha256(payload))
        (case/'receipt.json').write_text(json.dumps(receipt))
        (folder/'summary.json').write_text(json.dumps(summary))
        return plan,summary,native,economic

    def test_changed_payload_or_request_is_rejected(self):
        for change in ['payload','request']:
            with self.subTest(change=change),tempfile.TemporaryDirectory() as d:
                folder=Path(d);plan,summary,native,economic=self.fixture(folder)
                self.assertTrue(m.verify_case_receipts(folder,plan,summary,1,native,economic)['complete'])
                if change=='payload':(folder/'cases/case0/result.json.gz').write_bytes(b'changed')
                else:economic['constant']=2
                with self.assertRaises(ValueError):m.verify_case_receipts(folder,plan,summary,1,native,economic)

    def test_an_incomplete_case_set_cannot_match_a_finished_summary(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d);plan,summary,native,economic=self.fixture(folder)
            (folder/'cases/case0/receipt.json').unlink()
            with self.assertRaises(ValueError):m.verify_case_receipts(folder,plan,summary,1,native,economic)
if __name__=='__main__':unittest.main()
