import itertools,random,time,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
from solvers.fast_country import CountryEvaluator
from solvers.country_exhaustive import space,constitutions,solve_zero_sum,solve_general,Oracle,EPS

class CountryKernelTests(unittest.TestCase):
    def compare(self,e,policies,settings=None):
        cfg=dict(e.config)
        if settings:cfg["politics"]=settings
        expected=e.ref.sim(policies,cfg,e.paths,e.seed,e.years)
        actual=e.report(policies)
        for key in ("own","relative","growth","consumption","budget_execution","strategic_spending",
                    "acceptance","execution_probability","intelligence","active_compute"):
            np.testing.assert_allclose(actual[key],expected[key],atol=2e-8,rtol=2e-9,err_msg=key)
        if settings:
            np.testing.assert_allclose(actual["pause_fraction"],expected["pause_fraction"],atol=1e-10)
            np.testing.assert_allclose(actual["control_changes_per_path"],expected["politics"]["control_changes_per_path"],atol=1e-10)
        return actual
    def test_frozen_v6(self):
        rng=random.Random(222)
        for env in ("base","big_fund","small_fund","cheap_chip","low_supply","high_supply","sticky_center","equal_access"):
            for n in (2,3):
                for nominal in (True,False):
                    e=CountryEvaluator("v6",n,env,32,701,40,2,nominal=nominal)
                    p=[tuple(rng.choice(g) for g in e.ref.GRID) for j in range(n)]
                    self.compare(e,p)
    def test_frozen_v7(self):
        rng=random.Random(223)
        for n in (2,3):
            for s in constitutions()[::2]:
                e=CountryEvaluator("v7",n,"base",48,702,40,2,[s])
                p=[tuple(rng.choice(g) for g in e.ref.GRID) for j in range(n)]
                self.compare(e,p,s)
    def test_heterogeneous_constitutions(self):
        # Independent vectorized reference: keep the frozen economic code;
        # dispatch its political table calls country by country.
        settings=constitutions();e=CountryEvaluator("v7",3,"base",64,703,60,2,settings)
        ids=[0,4,8];gs=[e.games[i] for i in ids]
        class Choice:
            def __getitem__(self,key):
                t,z,states,old,project=key
                return np.column_stack([g.policy[t,z[:,j],states[:,j],old[:,j],project[:,j]]
                                        for j,g in enumerate(gs)])
        class MultiGame:
            policy=Choice();weights=gs[0].weights;transitions=gs[0].transitions
            horizon=gs[0].horizon;quorum=gs[0].quorum
            def initial(self,_):return np.array([e.game_initial[i] for i in ids])
            def draw_projects(self,states,rng):
                r=rng.random(states.shape)
                return np.column_stack([(r[:,j,None]>g.project_cdf[states[:,j]]).sum(axis=-1)
                                        for j,g in enumerate(gs)])
        pol=[e.ref.fixed(1,2,1.,.25,.5)]*3
        with patch.object(e.ref.politics,"from_config",return_value=MultiGame()):
            ref=e.ref.sim(pol,dict(e.config,politics=settings[0]),e.paths,e.seed,e.years)
        out=e.report([tuple(p)+(g,) for p,g in zip(pol,ids)])
        for k in ("own","growth","consumption","budget_execution","pause_fraction"):
            np.testing.assert_allclose(out[k],ref[k],atol=2e-8,rtol=2e-9)
        np.testing.assert_allclose(out["control_changes_per_path"],ref["politics"]["control_changes_per_path"],atol=1e-10)
    def test_analytic_market_against_reference_bisection(self):
        rng=random.Random(224)
        e=CountryEvaluator("v6",3,"big_fund",256,704,60,4)
        p=[[tuple(rng.choice(g) for g in e.ref.GRID) for j in range(3)] for i in range(24)]
        a=e.outcomes(p);e.analytic=False;b=e.outcomes(p)
        np.testing.assert_allclose(a,b,rtol=2e-9,atol=2e-8)
    def test_space_counts(self):
        for v,s,expected,raw in [("v6",None,3726,3888),("v7",constitutions()[:1],46,3888),
                                   ("v7",constitutions(),414,34992)]:
            e=CountryEvaluator(v,2,paths=1,years=1,politics=s)
            p,m,c,r=space(e)
            self.assertEqual(len(p),expected);self.assertEqual(r,raw);self.assertEqual(m.sum(),raw)
            self.assertTrue(np.all(m>0))
            if s:self.assertTrue(np.all(p[:,:4]==0))
    def test_worker_reproducibility(self):
        e=CountryEvaluator("v7",3,paths=128,years=60,workers=1,politics=constitutions())
        p=[(0,0,0,0,1,.5,.5,g) for g in (0,4,8)]
        a=e.outcomes([p,p]);e.workers=4;b=e.outcomes([p,p])
        np.testing.assert_array_equal(a,b)

class SolverTests(unittest.TestCase):
    def oracle(self,root,matrix):
        # Matrix or tensor of shape (A,B[,C], players), known ground truth.
        n=matrix.shape[-1];N=matrix.shape[0]
        class Eval:
            def __init__(self):self.n=n;self.ref=SimpleNamespace(COUNTRIES=("A","B","C"),NAMES=("d","i","c"))
            def outcomes(self,p):
                v=matrix[tuple(p[:,:,0].astype(int).T)]
                r=np.zeros((len(p),n,2));r[:,:,0]=v;return r
        policies=np.zeros((N,8));policies[:,0]=np.arange(N);policies[:,7]=-1
        o=Oracle(Eval(),policies,np.tile([0,1,1,0],(N,1)),np.ones(N,dtype=int),root,2)
        o.seeds=lambda:[0];o.baseline=lambda:0
        # describe uses valid mode indices for these small games.
        return o
    def test_two_player_complete_oracle(self):
        M=np.array([[1.,-1.],[-1.,1.]])
        with tempfile.TemporaryDirectory() as t:
            o=self.oracle(Path(t),np.stack((M,-M),axis=-1))
            result=solve_zero_sum(o,10)
            self.assertEqual(result["status"],"certified_finite_sample")
            self.assertLessEqual(result["global_gap"],EPS)
            self.assertFalse(result["simplest_epsilon_secure_pure_pair"])
    def test_three_player_pure_equilibrium(self):
        M=np.empty((2,2,2,3))
        for p in itertools.product(range(2),repeat=3):M[p]=np.array(p,dtype=float)
        with tempfile.TemporaryDirectory() as t:
            o=self.oracle(Path(t),M);result=solve_general(o,"growth",10)
            self.assertEqual(result["status"],"pure_nash_certified_finite_sample")
            self.assertEqual(result["evaluation_profile"],[1,1,1])
            self.assertEqual(result["equilibrium"]["max_regret"],0.)
    def test_cycle_is_not_nash(self):
        M=np.empty((2,2,2,3))
        for a,b,c in itertools.product(range(2),repeat=3):
            M[a,b,c]=[float(a==b),float(a!=b),float(c)]
        with tempfile.TemporaryDirectory() as t:
            o=self.oracle(Path(t),M);result=solve_general(o,"growth",12)
            self.assertNotEqual(result["status"],"pure_nash_certified_finite_sample")
            self.assertIn("NOT Nash",result["scope"])
if __name__=="__main__":unittest.main()
