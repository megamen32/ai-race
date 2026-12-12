import functools
import itertools
import unittest
import numpy as np
from solvers.fast_country import CountryEvaluator
from solvers.dynamic_country import DynamicCountryEvaluator
from versions.v8.politics import DynamicPoliticalGame, rule_pairs, rules


def static_rules():
    return [dict(calm=dict(quorum=q,authority=a), resistance=dict(quorum=q,authority=a))
            for q,a in rule_pairs()]


def profiles(n, count, rule_count):
    rng=np.random.default_rng(1081)
    p=np.zeros((count,n,8))
    p[:,:,:4]=rng.integers(0,3,size=(count,n,4))
    p[:,:,4]=rng.choice((0.,.25,.5,1.),size=(count,n))
    p[:,:,5]=rng.choice((0.,.25,.5,1.),size=(count,n))
    p[:,:,6]=rng.choice((0.,.5,1.),size=(count,n))
    p[:,:,7]=rng.integers(0,rule_count,size=(count,n))
    return p


class DynamicKernelTests(unittest.TestCase):
    def test_all_fixed_constitutions_recover_v7(self):
        rr=static_rules()
        settings=[dict(quorum=r['calm']['quorum'],authority=r['calm']['authority']) for r in rr]
        e=DynamicCountryEvaluator(n=3,paths=40,years=30,workers=2,rules=rr,rule_cost=.17)
        old=CountryEvaluator('v7',3,paths=40,years=30,workers=2,politics=settings)
        for g,og in zip(e.games,old.games):
            np.testing.assert_array_equal(g.policy[:,:,0],og.policy)
            np.testing.assert_array_equal(g.policy[:,:,1],og.policy)
            np.testing.assert_allclose(g.value[:,:,0],og.value,rtol=0,atol=2e-14)
            np.testing.assert_allclose(g.value[:,:,1],og.value,rtol=0,atol=2e-14)
        p=profiles(3,9,9)
        for j in range(9):p[j,:,7]=j
        a=e.outcomes(p,pathwise=True)
        np.testing.assert_array_equal(a[...,:12],old.outcomes(p,pathwise=True))
        np.testing.assert_array_equal(a[...,12:14],0.)

    def test_conditional_kernel_against_numpy_accounting(self):
        rr=[rules()[k] for k in (3,17,65)]
        for n,fee,nominal,env in ((2,0.,True,'base'),(3,.05,True,'expensive_credit'),
                                 (3,.1,False,'big_fund')):
            with self.subTest(n=n,fee=fee,nominal=nominal):
                e=DynamicCountryEvaluator(n=n,env=env,paths=40,years=40,workers=2,
                                          rules=rr,rule_cost=fee,nominal=nominal)
                p=profiles(n,4,len(rr))
                a=e.outcomes(p,pathwise=True)
                b=e.reference_outcomes(p,pathwise=True)
                np.testing.assert_allclose(a,b,rtol=2e-9,atol=2e-8)
                self.assertGreater(float(a[...,12].max()),0)

    def test_pause_still_pays_rule_change_and_return(self):
        rr=[rules()[3]]
        e=DynamicCountryEvaluator(n=2,paths=2,years=3,workers=1,rules=rr,rule_cost=.1)
        # Force the declared no-project action, independently of group choices.
        e.choices.fill(3)
        e.initial.fill(0)
        e.tape[:,2].fill(1.)  # calm -> resistance -> calm
        p=np.zeros((2,8))
        a=e.outcomes(p,pathwise=True)[0]
        np.testing.assert_array_equal(a[:,:,3],0.)
        np.testing.assert_array_equal(a[:,:,8],1.)
        np.testing.assert_array_equal(a[:,:,12],2.)
        np.testing.assert_array_equal(a[:,:,14],0.)
        y0=e.country[:,0];K=e.country[:,2].copy();k0=K.copy()
        Y=y0.copy();cost=np.zeros(2);consumption=np.zeros(2)
        for t in range(3):
            fee=.1*e.config['fund']*Y if t else np.zeros(2)
            cost+=fee
            consumption+=e.weights[t]*(Y*(1-e.config['ordinary'])-fee)/y0
            K=.96*K+e.config['ordinary']*Y
            Y=y0*(K/k0)**.65*e.growth[t+1]
        np.testing.assert_allclose(a[:,:,13],np.broadcast_to(cost,(2,2)),rtol=2e-15)
        np.testing.assert_allclose(a[:,:,1],np.broadcast_to(consumption,(2,2)),rtol=2e-15)
        # With one year, no initial establishment charge is permitted.
        one=DynamicCountryEvaluator(n=2,paths=2,years=1,workers=1,rules=rr,rule_cost=.1)
        a=one.outcomes(p,pathwise=True)
        np.testing.assert_array_equal(a[...,12:14],0.)

    def test_changing_rules_reduces_productive_budget(self):
        rr=[rules()[3]]
        ee=[]
        for fee in (0.,.1):
            e=DynamicCountryEvaluator(n=2,paths=2,years=2,workers=1,rules=rr,rule_cost=fee)
            e.choices.fill(2)
            e.initial.fill(0)
            e.tape[:,:2].fill(0.)  # all attempted projects execute
            e.tape[:,2].fill(1.)
            ee.append(e)
        p=np.zeros((2,8))
        free,paid=[e.outcomes(p,pathwise=True)[0] for e in ee]
        # First year is identical. In year two the spent fee is exactly removed
        # from productive project spending (no borrowing or compensation).
        np.testing.assert_allclose(free[:,:,3]-paid[:,:,3],paid[:,:,13],rtol=2e-12,atol=1e-10)
        self.assertTrue(np.all(paid[:,:,3]<free[:,:,3]))

    def test_workers_and_empty_batch(self):
        e=DynamicCountryEvaluator(n=3,paths=48,years=20,workers=1,rules=[rules()[3],rules()[65]],rule_cost=.05)
        p=profiles(3,6,2)
        a=e.outcomes(p)
        e.workers=4
        np.testing.assert_array_equal(a,e.outcomes(p))
        self.assertEqual(e.outcomes(np.empty((0,3,8))).shape,(0,3,15))
        self.assertEqual(e.outcomes(np.empty((0,3,8)),True).shape,(0,48,3,15))


class DynamicBellmanTests(unittest.TestCase):
    def test_two_step_tree_against_scalar_backward_induction(self):
        # Independent recursion over states, projects and all 4^3 ballots.
        # The previous-rule memory is tested on both sides of a return.
        alpha=np.array([[.7,.9,.95],[.3,.6,.8]])
        execute=np.array([[.94,.94,.9],[.94,.94,.85]])
        over=np.array([.005,.025,.22]);comp=.12;switch=.04
        persistence=.7;discount=.9;fee=.1;roi=1.6;influence=1.
        rule=rules()[5]
        g=DynamicPoliticalGame(alpha,execute,over,comp,switch,persistence,
                               rule,fee,discount=discount,grid=4,horizon=2,
                               influence=influence,roi=roi)
        pairs=(rule['calm'],rule['resistance'])
        @functools.lru_cache(None)
        def continuation(depth,rotation,z,oldz,s,old):
            if depth==0:return np.zeros(3)
            result=np.zeros(3)
            for project,probability in enumerate(g.project_probability[s]):
                _,values=choose(depth,rotation,z,oldz,s,old,project)
                result+=probability*values
            return result
        def choose(depth,rotation,z,oldz,s,old,project):
            w=g.weights[s];ns=g.transitions[s,project];wn=g.weights[ns]
            donor,_=g.projects[project]
            cost=fee if pairs[z]!=pairs[oldz] else 0.
            nxt=(rotation+1)%3
            def ev(state,mode):
                return (persistence*continuation(depth-1,nxt,z,z,state,mode)
                        +(1-persistence)*continuation(depth-1,nxt,1-z,z,state,mode))
            values=[]
            for mode in range(3):
                O=min(1.,over[mode]+switch*(mode!=old)+cost)
                T=alpha[z,mode]*min(comp if mode==1 else 0.,max(1-O,0))
                available=max(1-O-(comp if mode==1 else 0.),0)
                success=alpha[z,mode]*execute[z,mode]*(available>0)
                J=alpha[z,mode]*execute[z,mode]*available
                money=w*((roi-1)*J-O-T)+np.eye(3)[donor]*T
                rights=w+success*(wn-w)
                if mode==2:
                    authority=pairs[z]['authority']
                    rights=(1-authority)*rights+authority*np.eye(3)[w.argmax()]
                values.append(money+influence*rights+discount*((1-success)*ev(s,mode)+success*ev(ns,mode)))
            values.append(-cost*w+influence*w+discount*ev(s,old))
            order=tuple((rotation+i)%3 for i in range(3))
            def vote(level,votes):
                if level==3:
                    totals=np.array([sum(g.states[s,j] for j in range(3) if votes[j]==m) for m in range(4)])
                    chosen=int(totals.argmax()) if totals.max()>=pairs[z]['quorum']*g.grid-1e-10 else 3
                    return chosen
                player=order[level]
                candidates=[]
                for action in range(4):
                    v=list(votes);v[player]=action
                    candidates.append(vote(level+1,v))
                payoffs=[values[action][player] for action in candidates]
                return candidates[int(np.argmax(payoffs))]
            chosen=vote(0,[0,0,0])
            return chosen,values[chosen]
        for rotation,z,oldz,s,old in itertools.product(range(3),range(2),range(2),range(3),range(3)):
            expected=continuation(2,rotation,z,oldz,s,old)
            np.testing.assert_allclose(g.value[rotation,z,oldz,s,old],expected,atol=2e-13,rtol=0)
            for project in range(6):
                chosen,_=choose(2,rotation,z,oldz,s,old,project)
                self.assertEqual(g.policy[rotation,z,oldz,s,old,project],chosen)

    def test_future_rules_are_anticipated(self):
        e=DynamicCountryEvaluator(paths=1,years=1,workers=1,rules=[rules()[3]])
        g=e.games[0]
        fixed=CountryEvaluator('v7',2,paths=1,years=1,workers=1,
                               politics=[dict(quorum=.51,authority=0.),dict(quorum=.67,authority=0.)])
        # If both climates were independently solved as fixed constitutions,
        # their continuation values would generally differ from this game.
        self.assertGreater(np.max(abs(g.value[:,0,0]-fixed.games[0].value[:,0])),1e-5)


if __name__=='__main__':unittest.main()
