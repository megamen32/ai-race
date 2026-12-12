"""v9: current voting uses state-dependent project values from the macro economy.

The country race still has realized random events. A separate deterministic
technical forecast values each current project without seeing future shocks.
"""
from __future__ import annotations
import ctypes
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import math
from decimal import Decimal, localcontext
from fractions import Fraction
import numpy as np
from solvers.fast_country import CountryEvaluator, ROOT
from solvers.dynamic_country import DYNAMIC_METRICS
from solvers.project_economy import EconomicModel, K, H, E, D, F, LD, LE
from solvers.project_precision import NUMERICAL_CONTRACT, DECISION_CHANNELS
from versions.v9.politics import ProjectPoliticalTables
from versions.v9.exact import rates

VOTE_REFINER=ctypes.CFUNCTYPE(ctypes.c_int,*([ctypes.c_int]*6),
    *([ctypes.POINTER(ctypes.c_double)]*3))

PROJECT_METRICS = DYNAMIC_METRICS + (
    'positive_value_fraction','positive_value_blocked_fraction','largest_donor_fraction',
    'largest_donor_executed_fraction','near_threshold_fraction','mean_best_project_npv',
    'mean_chosen_project_npv','mean_expected_transfer_per_fund',
    'milestone1_reached_probability','milestone2_reached_probability','milestone3_reached_probability',
    'mean_productive_execution_probability')


def canonical_time_inputs(config, country, years, horizon):
    """Version-9 arrays from declared decimals, independent of NumPy ufuncs.

    The declared construction uses 80 decimal digits before binary64 export.
    It is deterministic, not a universal proof of correctly rounded real
    transcendental values. Discount weights are exact rational until export.
    """
    total=years+horizon
    with localcontext() as context:
        context.prec=80
        decimal=lambda value:Decimal(str(value))
        growth=np.array([float((decimal(config['base_growth'])*t).exp()) for t in range(total+1)])
        supply=np.array([float(decimal(config['supply0'])*(decimal(config['supply_growth'])*t).exp()) for t in range(total)])
        gridcap=np.array([[float(decimal(config['energy_share'])*decimal(power)
            *(decimal(config['grid_growth'])*t).exp()/decimal(config['energy_intensity']))
            for power in country[:,9]] for t in range(total)])
        targets=np.array([float(decimal(config['research_scale'])*(Decimal(k).exp()-1)) for k in (1,2,3)])
    discount=Fraction(str(config['discount']))
    weights=[discount**t for t in range(years)];normalizer=sum(weights)
    return growth,supply,np.ascontiguousarray(gridcap),targets,np.array([float(w/normalizer) for w in weights])


def project_library():
    source=Path(__file__).with_name('project_kernel.cpp')
    compiler=os.environ.get('CXX','g++')
    flags=['-O3','-std=c++17','-fPIC','-shared','-ffp-contract=off','-fopenmp']
    version=subprocess.check_output([compiler,'--version'])
    key=hashlib.sha256(source.read_bytes()+repr((compiler,flags)).encode()+version).hexdigest()[:20]
    build=ROOT/'out/compiled';build.mkdir(parents=True,exist_ok=True)
    dest=build/f'project-{key}.so'
    if not dest.exists():
        fd,tmp=tempfile.mkstemp(suffix='.so',dir=build);os.close(fd)
        try:
            r=subprocess.run([compiler,*flags,str(source),'-o',tmp],capture_output=True,text=True)
            if r.returncode:
                r=subprocess.run([compiler,*[f for f in flags if f!='-fopenmp'],str(source),'-o',tmp],capture_output=True,text=True)
            if r.returncode:raise RuntimeError(r.stderr)
            os.replace(tmp,dest)
        finally:Path(tmp).unlink(missing_ok=True)
    lib=ctypes.CDLL(str(dest))
    d=np.ctypeslib.ndpointer(dtype=np.float64,flags='C_CONTIGUOUS')
    i=np.ctypeslib.ndpointer(dtype=np.int32,flags='C_CONTIGUOUS')
    b=np.ctypeslib.ndpointer(dtype=np.int8,flags='C_CONTIGUOUS')
    lib.evaluate_project_country.argtypes=[d,ctypes.c_int64,*[ctypes.c_int]*4,
        *[d]*7,i,d,d,*[ctypes.c_int]*4,b,b,i,i,*[d]*6,
        ctypes.c_int,i,d,d,VOTE_REFINER,*[ctypes.c_int]*5,d,ctypes.c_void_p]
    lib.evaluate_project_country.restype=ctypes.c_int
    lib.project_valuation.argtypes=[d,i,*[ctypes.c_int]*3,d,d,d,ctypes.c_double,
                                    *[d]*6,ctypes.c_double,*[ctypes.c_int]*3,d]
    lib.project_valuation.restype=ctypes.c_int
    lib.project_vote.argtypes=[*[ctypes.c_int]*10,i,i,i,b,*[d]*7,ctypes.c_double,VOTE_REFINER]
    lib.project_vote.restype=ctypes.c_int
    lib.project_openmp.restype=ctypes.c_int
    return lib


class ProjectCountryEvaluator(CountryEvaluator):
    metrics=PROJECT_METRICS

    def __init__(self,n=2,env='base',paths=128,seed=20261211,years=60,workers=4,
                 rules=None,rule_cost=0.,political_base=None,nominal=True,analytic=True,
                 valuation='macro',forecast_horizon=12,forecast_credit=True):
        if valuation not in ('macro','constant'):raise ValueError('valuation must be macro or constant')
        if (isinstance(forecast_horizon,bool) or int(forecast_horizon)!=forecast_horizon
                or forecast_horizon<1):raise ValueError('forecast_horizon must be a positive integer')
        super().__init__('v7',n,env,paths,seed,years,workers,politics=None,nominal=nominal,analytic=analytic)
        self.version='v9';self.valuation=valuation;self.rule_cost=float(rule_cost)
        self.forecast_horizon=int(forecast_horizon);self.forecast_credit=bool(forecast_credit)
        self.political_base=dict(political_base or {})
        self.politics=ProjectPoliticalTables(self.config,None,None,rules,self.political_base,self.rule_cost)
        # The parent remains frozen v7. Replace its rates only in this v9 adapter.
        self.constants[19:25]=self.politics.alpha.ravel()
        self.constants[25:31]=self.politics.execution.ravel()
        self.rules=self.politics.rules
        self.settings=[dict(self.political_base,rule=r,rule_cost=self.rule_cost) for r in self.rules]
        # Base profile validation needs the rule count, not separate games.
        self.games=[self.politics]*len(self.rules)
        self.S,self.P=self.politics.S,self.politics.P
        self.initial_control=self.politics.initial(self.political_base.get('initial',(5,3,2)))
        self.project_pairs=np.ascontiguousarray(self.politics.projects,dtype=np.int32)
        self.political_units=np.ascontiguousarray(self.politics.states,dtype=np.int32)
        self.model_settings=np.array([self.config['discount'],self.politics.influence,
                                      float(self.political_base.get('roi',1.6)),self.rule_cost])
        if not np.isfinite(self.model_settings).all():raise ValueError('finite model settings required')
        self.forecast_spec=dict(horizon=self.forecast_horizon,includes_current_period=True,
            future_mode='compensated',future_execution='deterministic_success',
            future_finance='current_policy' if self.forecast_credit else 'no_new_credit',
            current_rivals='compensated_deterministic_success',future_rule_changes=False,
            current_events='exact_reject_accept_fail_execute',
            future_random_tape_access=False,terminal_salvage=0.,
            scope='Conditional technical scenario, not an expectation over future political equilibria')
        # A counterfactual at the last simulated date still has a full horizon.
        self.growth,self.supply,self.gridcap,self.targets,self.weights=canonical_time_inputs(
            self.config,self.country,years,self.forecast_horizon)
        self.economy=EconomicModel(self,self.forecast_horizon,self.forecast_credit)
        self.numerical_contract=NUMERICAL_CONTRACT
        self.precision_stats=dict(callback_calls=0,interval_refinements=0,max_precision_bits=0,unresolved=0)
        self._callback_error=None
        self._vote_callback=VOTE_REFINER(self._refine_current_vote)
        self.lib=project_library();self.actual_workers=workers if self.lib.project_openmp() else 1

    def _refine_current_vote(self,rule,rotation,climate,state,old_mode,project,cash,transfer,success):
        """Rare exact comparison of the supplied canonical binary64 atoms."""
        if self._callback_error is not None:return -1
        self.precision_stats['callback_calls']+=1
        try:
            return self.politics.choose_current_exact(rule,rotation,climate,state,old_mode,project,
                np.ctypeslib.as_array(cash,shape=(4,)),np.ctypeslib.as_array(transfer,shape=(4,)),
                np.ctypeslib.as_array(success,shape=(4,)))
        except BaseException as exc:
            self._callback_error=exc;self.precision_stats['unresolved']+=1
            return -1

    def _raise_callback_error(self):
        if self._callback_error is not None:
            error=self._callback_error;self._callback_error=None
            raise error

    def _invoke_kernel(self,a,pathwise,out,audit=None):
        p=self.politics
        self._callback_error=None
        status=self.lib.evaluate_project_country(a,len(a),self.n,self.paths,self.years,self.workers,
            self.constants,self.country,self.supply,self.growth,self.gridcap,self.weights,self.targets,
            self.initial,self.tape,self.projects,len(self.rules),self.S,self.P,self.initial_control,
            p.selectors,p.ballots,p.transitions,self.project_pairs,p.cdf,p.weights,p.coordinator,
            p.authorities,p.power_values,self.model_settings,p.grid,self.political_units,
            p.power_gain_lower,p.power_gain_upper,self._vote_callback,
            self.forecast_horizon,int(self.forecast_credit),int(self.valuation=='macro'),
            int(self.analytic),int(pathwise),out,None if audit is None else audit.ctypes.data)
        self._raise_callback_error()
        return status

    def audit_outcomes(self,profiles):
        """Pathwise results and exact integer decision sequences, separately."""
        profiles=self._profiles(profiles)
        out=np.zeros((len(profiles),self.paths,self.n,len(self.metrics)))
        decisions=np.zeros((len(profiles),self.paths,self.years,self.n,4),dtype=np.int32)
        if len(profiles):
            status=self._invoke_kernel(profiles,True,out,decisions)
            if status or not np.isfinite(out).all():raise ArithmeticError('project audit invariant failed')
        return dict(outcomes=out,decisions=decisions,decision_channels=DECISION_CHANNELS)

    def _compiled_choice(self,rule,rotation,climate,state,old_mode,project,cash,transfer,success):
        p=self.politics;cid=p.current_constitution(rule,climate,state,project)
        cash=np.ascontiguousarray(cash,dtype=float);transfer=np.ascontiguousarray(transfer,dtype=float)
        success=np.ascontiguousarray(success,dtype=float)
        if cash.shape!=(4,) or transfer.shape!=(4,) or success.shape not in ((3,),(4,)):
            raise ValueError('four cash/transfer and three or four success atoms required')
        self._callback_error=None
        result=self.lib.project_vote(p.grid,p.S,p.P,int(rule),int(rotation),int(climate),int(state),
            int(old_mode),int(project),cid,self.political_units,p.transitions,self.project_pairs,p.ballots,
            p.coordinator,p.authorities,p.power_gain_lower,p.power_gain_upper,cash,transfer,success,
            p.influence,self._vote_callback)
        self._raise_callback_error()
        if not 0<=result<=3:raise ArithmeticError('current project vote could not be resolved')
        return result

    def current_decision(self,state,year,previous,policies,country,climate,streak,control,project,
                         previous_constitution=-1,fee_override=None):
        """One production decision, including same-state fee counterfactuals.

        The valuation is the canonical compiled binary64 calculation. The
        finite vote is then compared exactly, without changing its input atoms.
        """
        profile=self._profiles(policies)
        if len(profile)!=1:raise ValueError('one policy profile required')
        rule=int(profile[0,country,7]);g=self.politics
        constitution=g.current_constitution(rule,int(climate),int(control),int(project))
        fee=g.fee_fraction(constitution,previous_constitution) if fee_override is None else float(fee_override)
        valuation=self.project_values(state,year,previous,profile[0],country,fee,int(climate),streak,compiled=True)
        mode=g.choose_current_exact(rule,int(year)%3,int(climate),int(control),int(previous[country]),int(project),
            np.r_[valuation['cash'],valuation['pause_cash']],np.r_[valuation['transfer'],0.],valuation['success'])
        return dict(mode=mode,constitution=constitution,fee_fraction=fee,valuation=valuation)

    def report(self,profile):
        r=self.outcomes(profile)[0]
        result=dict(own=r[:,0].tolist(),relative=(r[:,0]-(r[:,0].sum()-r[:,0])/(self.n-1)).tolist(),
            gdp=r[:,2].tolist(),growth=(r[:,2]/self.country[:,0]).tolist(),consumption=r[:,1].tolist(),
            budget_execution=(r[:,3]/r[:,4]).tolist(),strategic_spending=(r[:,3]/r[:,5]).tolist(),
            acceptance=r[:,6].tolist(),execution_probability=r[:,7].tolist(),pause_fraction=r[:,8].tolist(),
            intelligence=r[:,9].tolist(),active_compute=r[:,10].tolist(),control_changes_per_path=r[:,11].tolist(),
            rule_changes_per_path=r[:,12].tolist(),rule_cost_share_gdp=(r[:,13]/r[:,5]).tolist(),central_fraction=r[:,14].tolist())
        for k,name in enumerate(PROJECT_METRICS[15:],15):result[name]=r[:,k].tolist()
        result['positive_project_block_rate']=np.divide(r[:,16],r[:,15],out=np.zeros(self.n),where=r[:,15]>0).tolist()
        result['largest_donor_execution_rate']=np.divide(r[:,18],r[:,17],out=np.zeros(self.n),where=r[:,17]>0).tolist()
        return result

    def project_values(self,state,year,previous,policies,country,fee=0.,climate=0,streak=0.,compiled=False):
        """Inspect one observed world; stocks are columns K,H,E,D,F,LD,LE.

        cash/transfer are normalized by the focal current unborrowed fund.
        branch_pv and branch_transfer retain actual currency units. Macro cash
        is a difference against pause under the same already-installed rule.
        """
        if (isinstance(year,(bool,np.bool_))
                or not isinstance(year,(int,float,np.integer,np.floating))
                or (isinstance(year,(float,np.floating))
                    and (not np.isfinite(year) or year!=np.floor(year)))):
            raise ValueError('observation year must be a finite integer')
        year=int(year)
        state=np.ascontiguousarray(state,dtype=np.float64)
        previous=np.ascontiguousarray(previous,dtype=np.int32)
        pol=self._profiles(policies)
        if len(pol)!=1 or state.shape!=(self.n,7) or previous.shape!=(self.n,):raise ValueError('one world/profile required')
        if not 0<=country<self.n or not 0<=year<self.years or climate not in (0,1):raise ValueError('invalid observed date/country/climate')
        if not np.isfinite(state).all() or not np.isfinite(fee) or not 0<=fee<=1:raise ValueError('invalid observed state/fee')
        if np.any((previous<0)|(previous>2)):raise ValueError('invalid previous mode')
        alpha,execute=rates(self.config)
        a=np.ascontiguousarray(alpha[climate].copy());ex=np.ascontiguousarray(execute[climate])
        a[2]*=1-self.config['inertia']*(-math.expm1(-float(streak)/8))
        if compiled and self.valuation=='macro':
            out=np.zeros((3,13))
            status=self.lib.project_valuation(state,previous,self.n,int(year),int(country),pol[0],a,ex,float(fee),
                self.constants,self.country,self.supply,self.growth,self.gridcap,self.targets,
                self.config['discount'],self.forecast_horizon,int(self.forecast_credit),int(self.analytic),out)
            if status or not np.isfinite(out).all():raise ArithmeticError('project valuation invariant failed')
            return dict(cash=out[:,0],transfer=out[:,1],success=out[:,2],branch_pv=out[:,3:6],
                        branch_transfer=out[:,6:9],baseline_pv=float(out[0,9]),pause_cash=0.,
                        branch_productive=out[:,10:13])
        if self.valuation=='constant':
            return self.economy.constant_values(state,year,previous,pol[0],country,fee,a,ex,self.model_settings[2])
        result=self.economy.project_values(state,year,previous,pol[0],country,fee,a,ex)
        result['pause_cash']=0.
        return result

    def reference_outcomes(self,profiles,pathwise=False):
        policies=self._profiles(profiles)
        result=np.zeros((len(policies),self.paths,self.n,len(PROJECT_METRICS)))
        for k,profile in enumerate(policies):
            for path in range(self.paths):result[k,path],_=self._reference_path(profile,path)
        return result if pathwise else result.mean(axis=1)

    def trace(self,profile,path=0):
        """Readable reference trace; intended for small mechanism examples."""
        p=self._profiles(profile)
        if len(p)!=1 or not 0<=path<self.paths:raise ValueError('one profile and valid path required')
        result,history=self._reference_path(p[0],path,trace=True)
        return dict(path=int(path),valuation=self.valuation,forecast=self.forecast_spec,
                    metrics=list(PROJECT_METRICS),result=result.tolist(),history=history)

    def _reference_path(self,pol,path,trace=False):
        n=self.n;g=self.politics
        state=self.economy.initial_state();previous=np.zeros(n,dtype=int)
        z=self.initial[path].copy();control=np.full(n,self.initial_control,dtype=int)
        lastcid=np.full(n,-1,dtype=int);streak=np.zeros(n)
        sums=np.zeros((n,len(PROJECT_METRICS)));history=[]
        alpha,execution=rates(self.config)
        for t in range(self.years):
            modes=np.zeros(n,dtype=int);project=np.zeros(n,dtype=int);cid=np.zeros(n,dtype=int)
            fees=np.zeros(n);accepted=np.zeros(n,dtype=bool);executed=np.zeros(n,dtype=bool)
            largest=np.zeros(n,dtype=bool);observed=[]
            for j in range(n):
                s=int(control[j]);gid=int(pol[j,7])
                project[j]=int(np.sum(self.projects[t,path,j]>g.cdf[s]))
                cid[j]=g.current_constitution(gid,int(z[j]),s,int(project[j]))
                fees[j]=g.fee_fraction(cid[j],lastcid[j])
                sums[j,12]+=(lastcid[j]>=0 and cid[j]!=lastcid[j])
                v=self.project_values(state,t,previous,pol,j,fees[j],int(z[j]),streak[j])
                modes[j]=g.choose_current(gid,t%3,int(z[j]),s,int(previous[j]),int(project[j]),
                    np.r_[v['cash'],v['pause_cash']],np.r_[v['transfer'],0.],v['success'])
                mode=int(previous[j] if modes[j]==3 else modes[j])
                a=alpha[z[j],mode]*(1-self.config['inertia']*(-math.expm1(-streak[j]/8)) if mode==2 else 1.)
                accepted[j]=modes[j]!=3 and self.tape[t,0,path,j]<a
                executed[j]=accepted[j] and self.tape[t,1,path,j]<execution[z[j],mode]
                best=float(np.max(v['cash'])-v['pause_cash'])
                positive=best>0
                donor=g.projects[project[j]][0]
                largest[j]=g.states[s,donor]==g.states[s].max()
                sums[j,15]+=positive;sums[j,16]+=positive and modes[j]==3
                sums[j,17]+=largest[j];sums[j,19]+=self.economy.near(state)[j]
                sums[j,20]+=best;sums[j,21]+=0 if modes[j]==3 else v['cash'][mode]-v['pause_cash']
                sums[j,22]+=0 if modes[j]==3 else v['transfer'][mode]
                sums[j,26]+=0 if modes[j]==3 else v['success'][mode]
                if trace:observed.append(dict(country=self.ref.COUNTRIES[j],control=g.states[s].tolist(),
                    project=list(g.projects[project[j]]),constitution=int(cid[j]),fee_fraction=float(fees[j]),
                    mode=int(modes[j]),cash=np.asarray(v['cash']).tolist(),pause_cash=float(v['pause_cash']),
                    expected_transfer=np.asarray(v['transfer']).tolist(),success=np.asarray(v['success']).tolist(),
                    branch_pv=np.asarray(v['branch_pv']).tolist(),positive_project=bool(positive)))
            step=self.economy.advance(state,t,modes,accepted,executed,fees,pol,previous)
            for j in range(n):
                ns=int(g.transitions[control[j],project[j]]) if step['productive'][j] else int(control[j])
                sums[j,11]+=ns!=control[j];control[j]=ns
                y0=self.country[j,0];Ynext=self.economy.output(step['state'],t+1)[j]
                sums[j,0]+=self.weights[t]*np.log(Ynext/y0);sums[j,1]+=self.weights[t]*step['C'][j]/y0
                sums[j,3]+=step['J'][j];sums[j,4]+=step['B'][j];sums[j,5]+=step['Y'][j]
                sums[j,6]+=accepted[j];sums[j,7]+=executed[j];sums[j,8]+=modes[j]==3
                sums[j,13]+=step['fee'][j];sums[j,14]+=modes[j]==2
                sums[j,18]+=largest[j] and step['productive'][j]
                streak[j]=streak[j]+1 if step['previous'][j]==2 else max(0.,streak[j]-1)
                lastcid[j]=cid[j]
            state=step['state'];previous=step['previous']
            if trace:history.append(dict(year=t+1,observed=observed,gdp=self.economy.output(state,t+1).tolist(),
                spending=step['J'].tolist(),consumption=step['C'].tolist(),fees=step['fee'].tolist()))
            z=np.where(self.tape[t,2,path]<self.config['persistence'],z,1-z)
        sums[:,2]=self.economy.output(state,self.years)
        sums[:,9]=[math.log1p(x/self.config['research_scale']) for x in state[:,D]];sums[:,10]=np.minimum(state[:,H],state[:,E])
        sums[:,6:9]/=self.years;sums[:,14:23]/=self.years;sums[:,26]/=self.years
        for k in range(3):sums[:,23+k]=sums[:,9]>=k+1
        return sums,history
