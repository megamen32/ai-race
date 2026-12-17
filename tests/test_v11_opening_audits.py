import copy
import gzip
import subprocess
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
import run_v11_opening_audits as audit


def result(start=0,count=128,error=0.):
    return dict(InformationKey='fixed',Actions=[dict(ID='baseline',Name='retain')],
        PredictionPolicyID='p',FuturePolicyID='p',Country=0,Actor=0,PolicyHorizon=6,
        Draws=[dict(DrawID=str(i),Actions=[dict(ID='baseline',Name='retain',PredictedValue=100.+error,
            HFit0=100.,HFit1=100.,DoubleHFit0=100.,UnresolvedPolicySteps=0)])
               for i in range(start,start+count)])


class OpeningAuditSummaryTests(unittest.TestCase):
    def test_retained_earlier_look_keeps_the_same_family_budget(self):
        self.assertEqual(audit.audit_family_looks([4,20]),2)
        self.assertEqual(audit.audit_family_looks([20],2),2)
        for value in (0,1,True,21):
            with self.assertRaises(ValueError):
                audit.audit_family_looks([4,20],value)

    def test_chunks_preserve_fixed_denominator_and_error_scale(self):
        full=audit.paired_checks([result()],504,.005)
        chunks=audit.paired_checks([result(i,8) for i in range(0,128,8)],504,.005)
        self.assertEqual(full,chunks)
        self.assertEqual(full['posterior_draws'],128)
        self.assertTrue(all(x['sampled_error_within_tolerance'] for x in full['checks']))
        bad=audit.paired_checks([result(error=1.)],504,.005)
        self.assertFalse(bad['checks'][0]['sampled_error_within_tolerance'])
        self.assertEqual(bad['checks'][0]['simultaneous_upper_relative_change'],.01)

    def test_incomplete_duplicate_or_hidden_dependent_forecasts_fail(self):
        for rows in ([result(0,127)],[result(),result(0,1)]):
            with self.assertRaises(ValueError):
                audit.paired_checks(rows,504,.005)
        changed=result()
        changed['Draws'][37]['Actions'][0]['PredictedValue']+=1.
        with self.assertRaises(ValueError):
            audit.paired_checks([changed],504,.005)
        mixed=[result(0,64),result(64,64)]
        mixed[1]['FuturePolicyID']='changed'
        with self.assertRaises(ValueError):
            audit.paired_checks(mixed,504,.005)

    def test_paired_actions_are_not_independent_observations(self):
        values=result()
        values['Actions'].append(dict(ID='action',Name='change'))
        for i,row in enumerate(values['Draws']):
            noise=(-1.)**i
            row['Actions'][0]['HFit0']+=noise
            row['Actions'][0]['HFit1']+=noise
            row['Actions'][0]['DoubleHFit0']+=noise
            row['Actions'].append(dict(ID='action',Name='change',PredictedValue=101.,
                HFit0=101.+noise,HFit1=101.+noise,DoubleHFit0=101.+noise,
                UnresolvedPolicySteps=0))
        report=audit.paired_checks([values],504,.005)
        gain=next(r for r in report['checks'] if r['comparison']=='forecast_gain_minus_H_fit0_gain')
        self.assertEqual(gain['standard_error'],0.)
        self.assertEqual(gain['posterior_draws'],128)
        self.assertLess(gain['conservative_private_value_scale'],100.)

    def test_request_catalog_is_fixed_balanced_and_chunks_are_disjoint(self):
        models={(h,s):dict(Path=f'/tmp/H{h}-{s}',SHA256='a'*64)
                for h in (6,12,24) for s in ('fit0','fit1')}
        jobs=audit.requests(models,models,3,8)
        self.assertEqual(len(jobs),18*16)
        groups={}
        for job in jobs:
            q=job['request']
            groups.setdefault(job['root_id'],[]).extend(range(int(q['DrawStart']),int(q['DrawStart'])+q['Draws']))
            self.assertEqual(q['Scope'],'component_audit')
            self.assertEqual(q['Country'],0)
        self.assertEqual(len(groups),18)
        for draws in groups.values():
            self.assertEqual(draws,list(range(128)))


class OpeningExecutionFailureTests(unittest.TestCase):
    def entry(self):
        return dict(root_id='root',request=dict(CaseID='case',WorldID='d000',
            RootPathID='7',Draws=8,DrawStart='16',Seed='123',Country=0))

    def test_timeout_and_launch_errors_have_resumable_failed_receipts(self):
        errors=[subprocess.TimeoutExpired('native',60,output=b'partial',stderr=b'timed out'),
                OSError('executable unavailable')]
        for error,kind in zip(errors,('timeout','launch_error')):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as tmp:
                folder=Path(tmp)/'case'
                executable=Path(tmp)/'native';executable.write_bytes(b'fake executable')
                native=SimpleNamespace(path=executable,sha256=audit.file_sha256(executable))
                with patch.object(audit.subprocess,'run',side_effect=error) as process:
                    receipt=audit.run_case(self.entry(),native,folder,'plan',60)
                    self.assertEqual(receipt['status'],'failed')
                    self.assertEqual(receipt['failure_origin'],kind)
                    self.assertEqual(receipt['requested_draws'],8)
                    result=audit.strict_json(gzip.decompress((folder/'result.json.gz').read_bytes()))
                    self.assertFalse(result['Scientific'])
                    self.assertEqual(result['EmittedBy'],'python_opening_supervisor')
                    self.assertEqual(result['DrawStart'],'16')
                    self.assertEqual(audit.run_case(self.entry(),native,folder,'plan',60),receipt)
                    self.assertEqual(process.call_count,1)
                if kind=='timeout':
                    self.assertEqual((folder/'partial-output.bin').read_bytes(),b'partial')

    def test_bad_output_is_retained_and_included_as_failed_case(self):
        with tempfile.TemporaryDirectory() as tmp:
            executable=Path(tmp)/'native';executable.write_bytes(b'native')
            native=SimpleNamespace(path=executable,sha256=audit.file_sha256(executable))
            folder=Path(tmp)/'cases'/'case'
            reply=SimpleNamespace(stdout=b'not JSON',stderr=b'crashed',returncode=-9)
            with patch.object(audit.subprocess,'run',return_value=reply):
                receipt=audit.run_case(self.entry(),native,folder,'plan',60)
            self.assertEqual(receipt['status'],'failed')
            self.assertEqual(receipt['failure_origin'],'invalid_native_output')
            self.assertEqual((folder/'invalid-output.bin').read_bytes(),b'not JSON')
            report=audit.summarize(Path(tmp),
                dict(entries=[self.entry()],comparisons_bound=504,family_alpha=.005),
                [receipt])
            self.assertEqual(report['status'],'failed')
            self.assertEqual(report['planned_cases'],1)
            self.assertEqual(len(report['failed_cases']),1)
            self.assertFalse(report['sampled_precision_passed'])
            self.assertFalse(report['scientific_valid'])

if __name__=='__main__':unittest.main()
