import unittest
from unittest.mock import patch
import numpy as np
from solvers.fast_country import CountryEvaluator
from solvers.project_country import ProjectCountryEvaluator, PROJECT_METRICS
from solvers.project_economy import EconomicModel, K, H, E, D, F, LD, LE
from versions.v9.politics import rule_catalog


def policies(n,rule_ids=None):
    p=np.zeros((n,8))
    p[:,4]=1.
    if rule_ids is not None:p[:,7]=rule_ids
    return p


class ProjectEconomicTests(unittest.TestCase):
    def evaluator(self,**kwargs):
        options=dict(paths=1,years=4,workers=1,rules=rule_catalog('constant')[:1],forecast_horizon=3)
        options.update(kwargs)
        return ProjectCountryEvaluator(**options)

    def test_project_valuation_exact_event_mixture_and_compiled_reference(self):
        for n,nominal,credit in ((2,True,True),(3,False,False)):
            with self.subTest(n=n,nominal=nominal,credit=credit):
                e=self.evaluator(n=n,env='expensive_credit',nominal=nominal,forecast_credit=credit)
                state=e.economy.initial_state()
                state[:,D]=e.targets[0]-.05
                state[:,LD]=.01*e.country[:,0]
                state[:,LE]=.005*e.country[:,0]
                pol=policies(n);pol[:,5]=.25;pol[:,6]=.5
                previous=np.arange(n,dtype=np.int32)
                for j in range(n):
                    a=e.project_values(state,2,previous,pol,j,fee=.02,climate=1)
                    b=e.project_values(state,2,previous,pol,j,fee=.02,climate=1,compiled=True)
                    for key in ('cash','transfer','success','branch_pv','branch_transfer','branch_productive'):
                        np.testing.assert_allclose(a[key],b[key],atol=3e-8,rtol=3e-10,err_msg=key)
                    alpha,execution=e.ref.rates(e.config)
                    Y=e.economy.output(state,2)[j];B0=e.config['fund']*Y
                    for mode in range(3):
                        p=np.array([1-alpha[1,mode],alpha[1,mode]*(1-execution[1,mode]),alpha[1,mode]*execution[1,mode]])
                        self.assertAlmostEqual(a['cash'][mode],p@a['branch_pv'][mode]/B0,places=13)
                        self.assertAlmostEqual(a['transfer'][mode],p@a['branch_transfer'][mode]/B0,places=13)
                    self.assertGreater(a['branch_transfer'][1,1],0.)
                    self.assertGreater(a['branch_transfer'][1,2],a['branch_transfer'][1,1])

    def test_forecast_does_not_read_realized_future_tape(self):
        e=self.evaluator()
        p=policies(2);state=e.economy.initial_state();previous=np.array([0,2])
        before=e.project_values(state,0,previous,p,0,compiled=True)
        e.tape[:]=.999999;e.projects[:]=.000001;e.initial[:]=1
        after=e.project_values(state,0,previous,p,0,compiled=True)
        for key in ('cash','transfer','success','branch_pv','branch_transfer','branch_productive'):
            np.testing.assert_array_equal(before[key],after[key])

    def test_failed_attempt_changes_future_execution_switch_cost(self):
        e=self.evaluator(forecast_horizon=3)
        state=e.economy.initial_state();p=policies(2);previous=np.array([0,0])
        v=e.project_values(state,0,previous,p,0)
        # A failed compensated attempt changes previous-mode to1. The next
        # technical plan avoids the switch cost that the pause arm would pay.
        modes=np.array([1,1]);yes=np.array([True,True]);ex=np.array([False,True]);fees=np.zeros(2)
        failed=e.economy.advance(state,0,modes,yes,ex,fees,p,previous)
        pause=e.economy.advance(state,0,np.array([3,1]),np.array([False,True]),ex,fees,p,previous)
        np.testing.assert_array_equal(failed['state'],pause['state'])
        self.assertNotEqual(int(failed['previous'][0]),int(pause['previous'][0]))
        instant=failed['C'][0]-pause['C'][0]
        self.assertNotAlmostEqual(v['branch_pv'][1,1],instant,places=6)
        continued=e.economy.continuation(failed['state'],1,failed['previous'],p,2)[0]
        paused=e.economy.continuation(pause['state'],1,pause['previous'],p,2)[0]
        self.assertAlmostEqual(v['branch_pv'][1,1],instant+e.config['discount']*(continued-paused),places=9)

    def test_one_period_forecast_and_sunk_rule_fee(self):
        e=self.evaluator(forecast_horizon=1)
        state=e.economy.initial_state();p=policies(2);previous=np.array([0,0])
        value=e.project_values(state,0,previous,p,0,fee=.1)
        pause=e.economy.advance(state,0,np.array([3,1]),np.array([False,True]),np.array([False,True]),np.array([.1,0]),p,previous)
        self.assertAlmostEqual(value['baseline_pv'],pause['C'][0],places=9)
        self.assertEqual(value['pause_cash'],0.)
        self.assertGreater(pause['fee'][0],0.)
        for mode in range(3):
            step=e.economy.advance(state,0,np.array([mode,1]),np.ones(2,bool),np.ones(2,bool),np.array([.1,0]),p,previous)
            self.assertAlmostEqual(value['branch_pv'][mode,2],step['C'][0]-pause['C'][0],places=9)

    def test_constant_ablation_uses_actual_credit_budget(self):
        e=self.evaluator(valuation='constant')
        state=e.economy.initial_state();previous=np.array([0,0]);p=policies(2)
        v=e.project_values(state,0,previous,p,0,fee=.02)
        alpha,execution=e.ref.rates(e.config)
        step=e.economy.advance(state,0,np.array([1,1]),np.ones(2,bool),np.ones(2,bool),np.array([.02,0]),p,previous)
        B0=step['B0'][0]
        self.assertGreater(step['B'][0],B0)
        expected=(1.6-1)*step['J'][0]-step['O'][0]
        self.assertAlmostEqual(v['branch_pv'][1,2],expected,places=10)
        self.assertAlmostEqual(v['pause_cash'],-.02,places=13)
        self.assertGreater(v['branch_transfer'][1,2],e.config['comp']*B0)

    def test_original_realized_economics_recovered_when_modes_are_forced(self):
        for mode in (0,1,2,3):
            e=self.evaluator(n=3,paths=12,years=12,valuation='constant')
            e.politics.ballots.fill(mode)
            old=CountryEvaluator('v7',3,paths=12,years=12,workers=1,
                politics=[dict(quorum=.51,authority=0.)])
            old.choices.fill(mode)
            p=policies(3);p[:,6]=.5
            actual=e.outcomes(p,pathwise=True)
            expected=old.outcomes(p,pathwise=True)
            np.testing.assert_allclose(actual[...,:12],expected,rtol=1e-14,atol=2e-8)

    def test_compiled_full_paths_against_independent_reference(self):
        rr=[rule_catalog('project')[i] for i in (0,15,85)]
        for valuation,n in (('constant',3),('macro',2)):
            with self.subTest(valuation=valuation,n=n):
                e=self.evaluator(n=n,paths=2,years=5,rules=rr,rule_cost=.02,valuation=valuation,forecast_horizon=3)
                p=policies(n,list(range(n)))
                a=e.outcomes(p,pathwise=True);b=e.reference_outcomes(p,pathwise=True)
                np.testing.assert_allclose(a,b,rtol=2e-9,atol=3e-8)
                self.assertEqual(a.shape,(1,2,n,27))

    def test_common_installed_fee_is_capped_before_new_credit(self):
        e=self.evaluator(forecast_horizon=3)
        state=e.economy.initial_state()
        state[:,LE]=e.economy.debt_cap*e.country[:,0]
        p=policies(2);previous=np.array([0,0])
        B0=e.config['fund']*e.economy.output(state,0)
        expected=.2*B0[0]
        for mode in (3,0,1,2):
            for accepted,executed in ((False,False),(True,False),(True,True)):
                step=e.economy.advance(state,0,np.array([mode,1]),
                    np.array([accepted,True]),np.array([executed,True]),np.array([.5,0.]),p,previous)
                self.assertAlmostEqual(step['fee'][0],expected,places=10)
                self.assertLessEqual(step['accounting_error'],1e-8)
        a=e.project_values(state,0,previous,p,0,fee=.5)
        b=e.project_values(state,0,previous,p,0,fee=.5,compiled=True)
        for key in ('cash','transfer','success','branch_pv','branch_transfer','branch_productive'):
            np.testing.assert_allclose(a[key],b[key],atol=3e-8,rtol=3e-10)
        # The study's fee scenarios remain below the unborrowed budget floor,
        # so the changed cap must not alter their payments in any current arm.
        for fee in (0.,.02,.1):
            for mode in (3,0,1,2):
                for executed in (False,True):
                    step=e.economy.advance(state,0,np.array([mode,1]),np.array([True,True]),
                        np.array([executed,True]),np.array([fee,0.]),p,previous)
                    self.assertEqual(step['fee'][0],fee*B0[0])
                    self.assertEqual(step['fee'][0],min(step['B'][0],fee*B0[0]))

    def test_debug_dates_must_be_finite_integers_for_both_backends(self):
        e=self.evaluator(years=3,forecast_horizon=5)
        state=e.economy.initial_state();p=policies(2);previous=np.zeros(2,dtype=int)
        for compiled in (False,True):
            for year in (.5,float('nan'),float('inf'),-float('inf'),True,False,np.bool_(False),'1'):
                with self.subTest(compiled=compiled,year=year):
                    with self.assertRaises(ValueError):
                        e.project_values(state,year,previous,p,0,compiled=compiled)
        # Integral NumPy/float dates use the same integer date, including the
        # last realized date followed by the complete technical forecast.
        expected=e.project_values(state,2,previous,p,0)
        for year in (2.,np.int64(2),np.float64(2)):
            actual=e.project_values(state,year,previous,p,0,compiled=True)
            self.assertEqual(set(actual),set(expected))
            for key in ('cash','transfer','success','branch_pv','branch_transfer','branch_productive'):
                np.testing.assert_allclose(actual[key],expected[key],atol=3e-8,rtol=3e-10)

    def test_productive_probability_metric_does_not_claim_control_change(self):
        e=self.evaluator(paths=1,years=2,valuation='constant',forecast_horizon=1,
                         political_base={'grid':3,'initial':[1,1,1]})
        e.politics.ballots.fill(1);e.tape[:,:2].fill(0.)
        report=e.report(policies(2))
        self.assertNotIn('mean_control_transition_probability',report)
        self.assertEqual(e.metrics[26],'mean_productive_execution_probability')
        self.assertTrue(np.all(np.asarray(report['mean_productive_execution_probability'])>0))
        np.testing.assert_array_equal(report['control_changes_per_path'],0.)

    def test_workers_empty_and_trace(self):
        e=self.evaluator(paths=3,years=4,valuation='macro',forecast_horizon=2)
        p=policies(2);a=e.outcomes(np.stack((p,p)),pathwise=True)
        e.workers=3
        np.testing.assert_array_equal(a,e.outcomes(np.stack((p,p)),pathwise=True))
        self.assertEqual(e.outcomes(np.empty((0,2,8))).shape,(0,2,len(PROJECT_METRICS)))
        trace=e.trace(p)
        self.assertEqual(len(trace['history']),4)
        np.testing.assert_allclose(trace['result'],a[0,0],atol=3e-8,rtol=2e-9)

    def test_pure_transfer_does_not_change_national_branch_value(self):
        e=self.evaluator(forecast_horizon=12)
        state=e.economy.initial_state()
        state[:,K]*=1.137;state[:,F]=1.23
        state[:,LD]=.01*e.country[:,0];state[:,LE]=.005*e.country[:,0]
        p=policies(2);previous=np.array([0,2])
        # Reject and accept/fail differ in donor compensation, but have the
        # same national resources, consumption and continuation. This is an
        # exact accounting equality, not a closeness assertion on large PVs.
        for compiled in (False,True):
            value=e.project_values(state,2,previous,p,0,fee=.02,climate=1,compiled=compiled)
            np.testing.assert_array_equal(value['branch_pv'][:,0],value['branch_pv'][:,1])
            self.assertGreater(value['branch_transfer'][1,1],value['branch_transfer'][1,0])

    def test_physically_identical_project_and_pause_have_exact_zero_npv(self):
        e=self.evaluator(env={'over':(0.,0.,0.),'switch':0.},forecast_horizon=12)
        p=policies(2);p[:,4]=0.
        state=e.economy.initial_state();previous=np.array([0,2])
        # The installed fee uses the whole fund, there is no borrowing and
        # no switching cost. Every current arm has the same physical future.
        for compiled in (False,True):
            value=e.project_values(state,0,previous,p,0,fee=1.,climate=1,compiled=compiled)
            np.testing.assert_array_equal(value['branch_pv'],np.zeros((3,3)))
            np.testing.assert_array_equal(value['cash'],np.zeros(3))
            np.testing.assert_array_equal(value['success'],np.zeros(3))

    def test_self_loop_retains_real_subnormal_monetary_preferences(self):
        e=self.evaluator(political_base={'grid':3,'initial':[1,1,1],'horizon':6})
        s=e.initial_control
        self.assertEqual(int(e.politics.transitions[s,0]),s)
        # Common influence cancels exactly. Even the smallest positive float
        # is a strict benefit; adding it to a large common payoff loses it.
        for benefit in (1e-40,np.nextafter(0.,1.)):
            for favoured in (1,3):
                cash=np.zeros(4);cash[favoured]=benefit
                actual=e._compiled_choice(0,0,0,s,0,0,cash,np.zeros(4),np.zeros(3))
                self.assertEqual(actual,favoured)
        self.assertEqual(e._compiled_choice(0,0,0,s,0,0,np.zeros(4),np.zeros(4),np.zeros(3)),0)

    def test_one_ulp_preference_and_true_tie_are_distinct(self):
        e=self.evaluator(rules=[dict(feature='constant',off=6,on=6)],
            political_base={'grid':4,'initial':[2,1,1],'horizon':1})
        s=e.initial_control
        # Unanimity, with the donor moving 2/4 ->1/4. The donor's utility
        # advantage is cash/2 -1/4. At exactly cash=.5 the old first-action
        # convention allows the project; one ULP below, the donor vetoes it.
        for cash0,expected in ((np.nextafter(.5,0.),3),(.5,0),(np.nextafter(.5,1.),0)):
            cash=np.array([cash0,0.,0.,0.]);transfer=np.zeros(4);success=np.array([1.,0.,0.])
            self.assertEqual(e.politics.choose_current_exact(0,1,0,s,0,0,cash,transfer,success),expected)
            self.assertEqual(e._compiled_choice(0,1,0,s,0,0,cash,transfer,success),expected)
        self.assertGreaterEqual(e.precision_stats['callback_calls'],3)

    def test_overflowing_filter_and_callback_errors_are_not_silent(self):
        e=self.evaluator(political_base={'grid':4,'initial':[2,1,1],'horizon':1})
        cash=np.array([np.finfo(float).max,0.,0.,0.]);s=e.initial_control
        self.assertEqual(e._compiled_choice(0,0,0,s,0,0,cash,np.zeros(4),np.zeros(3)),0)
        self.assertGreater(e.precision_stats['callback_calls'],0)
        # A deliberately wide, still valid enclosure forces the kernel's
        # callback. The Python exception must survive the C ABI boundary.
        with patch.object(e.politics,'power_gain_lower',np.full_like(e.politics.power_gain_lower,-np.inf)), \
             patch.object(e.politics,'power_gain_upper',np.full_like(e.politics.power_gain_upper,np.inf)), \
             patch.object(e.politics,'choose_current_exact',side_effect=RuntimeError('injected exact-vote failure')):
            with self.assertRaisesRegex(RuntimeError,'injected exact-vote failure'):
                e.outcomes(policies(2))
        self.assertIsNone(e._callback_error)
        self.assertGreater(e.precision_stats['unresolved'],0)

    def test_audit_sequences_match_readable_reference_trace(self):
        e=self.evaluator(n=3,paths=2,years=6,forecast_horizon=6,
            rules=[dict(feature='donor_largest',off=3,on=5)])
        p=policies(3);audit=e.audit_outcomes(p)
        np.testing.assert_array_equal(audit['outcomes'],e.outcomes(p,pathwise=True))
        self.assertEqual(audit['decisions'].shape,(1,2,6,3,4))
        self.assertEqual(audit['decisions'].dtype,np.dtype('int32'))
        for path in range(2):
            trace=e.trace(p,path=path)
            for year,step in enumerate(trace['history']):
                for country,observed in enumerate(step['observed']):
                    mode,control,project,constitution=audit['decisions'][0,path,year,country]
                    self.assertEqual(observed['mode'],mode)
                    self.assertEqual(observed['constitution'],constitution)
                    self.assertEqual(observed['control'],e.politics.states[control].tolist())
                    self.assertEqual(observed['project'],list(e.politics.projects[project]))


if __name__=='__main__':unittest.main()
