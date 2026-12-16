import copy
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

if __name__=='__main__':unittest.main()
