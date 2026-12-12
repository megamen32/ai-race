"""Readable v9 economic step and conditional project forecasts.

The forecast knows the observed world state and a declared technical plan.
It never receives the actual simulation's future random numbers. Financial
and physical accounting are the same in realized and counterfactual steps.
"""
from __future__ import annotations
import math
import numpy as np

K, H, E, D, F, LD, LE = range(7)


def event_mixture(rejected, failed, succeeded, acceptance, execution):
    """The three-event expectation with identical branches preserved exactly."""
    return rejected + acceptance*((failed-rejected) + execution*(succeeded-failed))


def compensated_sum(values):
    """Neumaier summation, in the same operation order as the C++ backend."""
    total = correction = 0.
    for value in values:
        value = float(value)
        updated = total + value
        correction += ((total-updated)+value if abs(total) >= abs(value)
                       else (value-updated)+total)
        total = updated
    return total + correction


class EconomicModel:
    def __init__(self, evaluator, forecast_horizon=12, forecast_credit=True):
        self.e = evaluator
        self.c = evaluator.config
        self.n = evaluator.n
        self.horizon = int(forecast_horizon)
        self.credit = bool(forecast_credit)
        self.y0 = evaluator.country[:, 0]
        self.ppp = evaluator.country[:, 1]
        self.k0 = evaluator.country[:, 2]
        self.ec = evaluator.country[:, 5]
        self.access = evaluator.country[:, 6]
        self.external_access = evaluator.country[:, 7]
        self.ordinary = evaluator.country[:, 8]
        self.power = evaluator.country[:, 9]
        self.debt_cap = min(.10, .8*self.c['fund']/(self.c['amort']+max(self.c['rd'],self.c['re'])))

    def initial_state(self):
        state = np.zeros((self.n, 7))
        state[:, K] = self.k0
        state[:, H] = self.e.country[:, 3]
        state[:, E] = self.e.country[:, 4]
        state[:, F] = 1.
        return state

    def output(self, state, year):
        return np.array([self.y0[j]*math.pow(state[j,K]/self.k0[j], .65)
                         *state[j,F]*self.e.growth[year] for j in range(self.n)])

    def near(self, state):
        remaining = np.full(self.n, np.inf)
        for threshold in self.e.targets:
            remaining = np.where((state[:, D]<threshold)&np.isinf(remaining),threshold-state[:, D],remaining)
        return remaining <= 4*np.minimum(state[:, H],state[:, E])*self.c['research_fraction']

    def advance(self, state, year, modes, accepted, executed, fees, policies, previous):
        """One deterministic economic step; all realized shocks are inputs.

        modes=3 denotes pause. A rejected/failed attempted mode still changes
        execution-mode memory, which can alter next year's switching cost.
        Fees are fractions of the current unborrowed strategic fund.
        """
        c=self.c
        state=np.asarray(state,dtype=float)
        if state.shape!=(self.n,7):raise ValueError('world state shape')
        modes=np.asarray(modes,dtype=int)
        pause=modes==3
        m=np.where(pause,previous,modes)
        a=np.asarray(accepted,dtype=bool)&(~pause)
        ex=np.asarray(executed,dtype=bool)&a
        fees=np.asarray(fees,dtype=float)
        p=np.asarray(policies,dtype=float)
        Y=self.output(state,year)
        B0=c['fund']*Y
        ordinary=self.ordinary*Y
        near=self.near(state)
        request=np.clip(p[:,4]+p[:,5]*near,0,2)*B0
        pd=c['amort']*state[:,LD];pe=c['amort']*state[:,LE]
        sd=pd+c['rd']*state[:,LD];se=pe+c['re']*state[:,LE]
        room=np.maximum(self.debt_cap*Y-(state[:,LD]-pd+state[:,LE]-pe),0.)
        loan=np.minimum(request,room)*ex
        nd=np.minimum(loan*(1-p[:,6]),B0)
        ne=np.minimum(loan*p[:,6],B0*self.external_access)
        pool=.5*B0.sum()
        ne*=min(1.,pool/ne.sum()) if ne.sum()>0 else 1.
        B=B0+nd+ne-sd-se
        # The rule is installed before voting and borrowing. Its payable
        # fee is shared by pause/rejection/execution, independent of credit.
        unborrowed_available=np.maximum(B0-sd-se,0.)
        institution=np.minimum(unborrowed_available,fees*B0)
        O=np.minimum(B,institution+np.where(pause,0.,(np.asarray(c['over'])[m]+c['switch']*(m!=previous))*B0))
        transfer=a*(m==1)*np.minimum(c['comp']*B,np.maximum(B-O,0))
        J=ex*np.maximum(B-O-transfer,0)
        # Transfers and domestic borrowing cancel in national consumption.
        # Keep the reduced identity: changing a purely distributive transfer
        # must not create a spurious national payoff through cancellation.
        C=Y-ordinary+ne-se-O-J
        result=state.copy()
        result[:,LD]+=nd-pd;result[:,LE]+=ne-pe
        err=float(np.max(abs(Y+ne-se-C-ordinary-O-J)))
        if B.min() < -1e-9 or C.min()<0 or ((result[:,LD]+result[:,LE])/Y).max()>self.debt_cap+1e-8:
            raise ArithmeticError('project fiscal constraint')
        if err>1e-7*max(1.,float(Y.max())):raise ArithmeticError('project accounting identity')
        H0=.88*state[:,H];E0=.95*state[:,E];W=.40*J
        Ecap=np.maximum(E0,self.e.gridcap[year])
        supply=self.e.supply[year]
        price,q=self.e.ref.market(W[None,:],H0[None,:],E0[None,:],Ecap[None,:],self.ec,
                                 self.access,supply,c['chip_floor'])
        price=float(price[0]);Q=q[0]
        chip=Q*price
        energy=np.minimum(np.maximum(W-chip,0),np.maximum(Ecap-E0,0)*self.ec)
        work=np.minimum(.15*J*self.ppp/c['research_cost'],np.minimum(state[:,H],state[:,E])*c['research_fraction'])
        research=work*c['research_cost']/self.ppp
        I=np.array([math.log1p(float(x)/c['research_scale']) for x in state[:,D]])
        frontier=1+.1*I
        for k,g in enumerate(c['jumps']):frontier+=g*(I>=k+1)
        adopt=np.where(frontier>state[:,F]+1e-12,.15*J,0.)
        extra=J-chip-energy-research-adopt
        if extra.min() < -1e-7 or Q.sum()-supply>1e-7:
            raise ArithmeticError('project physical constraint')
        result[:,K]=.96*state[:,K]+(ordinary+extra)*self.ppp
        result[:,H]=H0+Q;result[:,E]=E0+energy/self.ec;result[:,D]+=work
        result[:,F]+=(frontier-state[:,F])*np.array([-math.expm1(-20*adopt[j]/Y[j]) for j in range(self.n)])
        productive=ex&(J>0)&((extra>0)|(work>0)|(Q>0)|(energy>0))
        return dict(state=result,previous=m,Y=Y,C=C,transfer=transfer,J=J,B=B,B0=B0,
                    O=O,fee=institution,accepted=a,executed=ex,productive=productive,
                    near=near,accounting_error=err,chip_price=price,
                    external_borrowing=ne,external_service=se)

    def cash_difference(self, branch, baseline, country):
        """Subtract the component flows before adding the shared large GDP."""
        j=country
        return compensated_sum(((1-self.ordinary[j])*(branch['Y'][j]-baseline['Y'][j]),
            branch['external_borrowing'][j]-baseline['external_borrowing'][j],
            baseline['external_service'][j]-branch['external_service'][j],
            baseline['O'][j]-branch['O'][j],baseline['J'][j]-branch['J'][j]))

    @staticmethod
    def same_world(left, right):
        return (np.array_equal(left['state'],right['state'])
                and np.array_equal(left['previous'],right['previous']))

    def forecast_path(self, first, year, policies):
        """Store the common pause trajectory once for paired valuation."""
        path=[first]
        p=np.asarray(policies,dtype=float).copy()
        if not self.credit:p[:,4:6]=0.
        for k in range(1,self.horizon):
            previous=path[-1]
            path.append(self.advance(previous['state'],year+k,np.ones(self.n,dtype=int),
                np.ones(self.n,dtype=bool),np.ones(self.n,dtype=bool),np.zeros(self.n),p,previous['previous']))
        return path,p

    def paired_present_value(self, first, baseline, year, policies, country):
        """Sum discounted period differences; equal future worlds add zero."""
        terms=[self.cash_difference(first,baseline[0],country)]
        step=first;discount=1.
        for k in range(1,self.horizon):
            if self.same_world(step,baseline[k-1]):break
            step=self.advance(step['state'],year+k,np.ones(self.n,dtype=int),
                np.ones(self.n,dtype=bool),np.ones(self.n,dtype=bool),np.zeros(self.n),policies,step['previous'])
            discount*=self.c['discount']
            terms.append(discount*self.cash_difference(step,baseline[k],country))
        return compensated_sum(terms)

    def continuation(self,state,year,previous,policies,steps):
        """Conditional technical scenario: compensated plans all succeed.

        Future rule changes are absent. Finance follows the supplied current
        policy (or requests no new borrowing when forecast_credit=False).
        """
        total=np.zeros(self.n)
        p=np.asarray(policies,dtype=float).copy()
        if not self.credit:p[:,4:6]=0.
        previous=np.asarray(previous,dtype=int).copy()
        discount=1.
        for k in range(steps):
            step=self.advance(state,year+k,np.ones(self.n,dtype=int),np.ones(self.n,dtype=bool),
                              np.ones(self.n,dtype=bool),np.zeros(self.n),p,previous)
            total+=discount*step['C']
            discount*=self.c['discount']
            state=step['state'];previous=step['previous']
        return total

    def project_values(self,state,year,previous,policies,country,fee,alpha,execution):
        """Expected current-event value, conditional on one technical forecast.

        Exactly integrates reject / accept-but-fail / productive execution.
        Current rivals follow the same declared compensated technical plan in
        every branch. The pause arm pays the same already-installed rule fee.
        No future realized shock tape is accepted by this interface.
        """
        modes=np.ones(self.n,dtype=int)
        accepted=np.ones(self.n,dtype=bool);executed=np.ones(self.n,dtype=bool)
        fees=np.zeros(self.n);fees[country]=fee
        modes[country]=3;accepted[country]=False;executed[country]=False
        pause=self.advance(state,year,modes,accepted,executed,fees,policies,previous)
        baseline_path,future_policy=self.forecast_path(pause,year,policies)
        discount=1.;baseline_terms=[]
        for step in baseline_path:
            baseline_terms.append(discount*step['C'][country]);discount*=self.c['discount']
        baseline=compensated_sum(baseline_terms)
        B0=pause['B0'][country]
        values=np.zeros(3);transfers=np.zeros(3);success=np.zeros(3)
        branch_pv=np.zeros((3,3));branch_transfer=np.zeros((3,3));branch_productive=np.zeros((3,3))
        for mode in range(3):
            modes[country]=mode
            for b,(a,ex) in enumerate(((False,False),(True,False),(True,True))):
                accepted[country]=a;executed[country]=ex
                step=self.advance(state,year,modes,accepted,executed,fees,policies,previous)
                branch_pv[mode,b]=self.paired_present_value(step,baseline_path,year,future_policy,country)
                branch_transfer[mode,b]=step['transfer'][country]
                branch_productive[mode,b]=step['productive'][country]
            a=float(alpha[mode]);ex=float(execution[mode])
            values[mode]=event_mixture(*branch_pv[mode],a,ex)/B0
            transfers[mode]=event_mixture(*branch_transfer[mode],a,ex)/B0
            success[mode]=event_mixture(*branch_productive[mode],a,ex)
        return dict(cash=values,transfer=transfers,success=success,baseline_pv=baseline,
                    branch_pv=branch_pv,branch_transfer=branch_transfer,
                    branch_productive=branch_productive)

    def constant_values(self,state,year,previous,policies,country,fee,alpha,execution,roi=1.6):
        """Fixed-return ablation with the identical current funding ledger.

        Only future valuation changes: aggregate cash is (ROI-1)*J - O.
        This is the old algebra, not a pathwise reproduction of v8's political
        subgame or its normalized one-fund budget approximation.
        """
        modes=np.ones(self.n,dtype=int)
        accepted=np.ones(self.n,dtype=bool);executed=np.ones(self.n,dtype=bool)
        fees=np.zeros(self.n);fees[country]=fee
        modes[country]=3;accepted[country]=False;executed[country]=False
        pause=self.advance(state,year,modes,accepted,executed,fees,policies,previous)
        B0=pause['B0'][country]
        pause_cash=-pause['O'][country]/B0
        branch_cash=np.zeros((3,3));branch_transfer=np.zeros((3,3));branch_productive=np.zeros((3,3))
        cash=np.zeros(3);transfers=np.zeros(3);success=np.zeros(3)
        for mode in range(3):
            modes[country]=mode
            for b,(a,ex) in enumerate(((False,False),(True,False),(True,True))):
                accepted[country]=a;executed[country]=ex
                step=self.advance(state,year,modes,accepted,executed,fees,policies,previous)
                branch_cash[mode,b]=(roi-1)*step['J'][country]-step['O'][country]
                branch_transfer[mode,b]=step['transfer'][country]
                branch_productive[mode,b]=step['productive'][country]
            a=float(alpha[mode]);ex=float(execution[mode])
            cash[mode]=event_mixture(*branch_cash[mode],a,ex)/B0
            transfers[mode]=event_mixture(*branch_transfer[mode],a,ex)/B0
            success[mode]=event_mixture(*branch_productive[mode],a,ex)
        return dict(cash=cash,transfer=transfers,success=success,pause_cash=pause_cash,
                    baseline_pv=-pause['O'][country],branch_pv=branch_cash,
                    branch_transfer=branch_transfer,branch_productive=branch_productive)
