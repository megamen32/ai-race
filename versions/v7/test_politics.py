import itertools
import unittest
import numpy as np
from politics import PoliticalGame, sequential_outcome
import economy as e

class PoliticalTests(unittest.TestCase):
    def game(self, **kw):
        a,b=e.rates(e.cfg("base"))
        return PoliticalGame(a,b,e.BASE["over"],e.BASE["comp"],e.BASE["switch"],.85,**kw)

    def test_exact_voting_tree(self):
        rng=np.random.default_rng(42)
        for quorum in (.51,.67,1.):
            g=self.game(grid=10,horizon=1,quorum=quorum)
            values=rng.normal(size=(len(g.states),4,3))
            for order in itertools.permutations(range(3)):
                def brute(s,depth,votes):
                    if depth==3:return int(g.outcomes[(s,)+tuple(votes)])
                    player=order[depth];opts=[]
                    for v in range(4):
                        new=votes.copy();new[player]=v
                        opts.append(brute(s,depth+1,new))
                    return max(opts,key=lambda m:values[s,m,player])
                expected=[brute(s,0,[0]*3) for s in range(len(g.states))]
                np.testing.assert_array_equal(sequential_outcome(g.outcomes,values,order),expected)

    def test_control_conservation_and_quorum(self):
        g=self.game(horizon=3)
        self.assertTrue(np.all(g.states[g.transitions].sum(axis=-1)==g.grid))
        self.assertTrue(np.all(g.states[g.transitions]>0))
        np.testing.assert_allclose(g.project_probability.sum(axis=1),1)
        s=g.initial((6,2,2))
        self.assertEqual(g.outcomes[s,2,0,1],2) # 60% can approve
        s=g.initial((5,3,2))
        self.assertEqual(g.outcomes[s,0,1,2],3) # no majority: pause
        self.assertEqual(g.outcomes[s,0,0,2],0)

    def test_no_success_no_transfer(self):
        p={"initial":(5,3,2),"horizon":3,"influence":1.}
        r=e.sim([e.fixed(1,2)]*3,dict(politics=p,p=(0.,0.),uplift=0.,
            center_accept=(0.,0.),other_execute=0.,center_execute=(0.,0.)),32,3,20)
        np.testing.assert_allclose(r["politics"]["mean_terminal"],r["politics"]["initial"])
        self.assertEqual(r["politics"]["control_changes_per_path"],[0.,0.,0.])
        self.assertEqual(r["strategic_spending"],[0.,0.,0.])

    def test_nominal_and_economy(self):
        self.assertFalse(e.BASE["domestic_price"])
        for n in (2,3):
            p={"initial":(5,3,2),"horizon":4,"influence":1.}
            r=e.sim([e.fixed(1,2,1.)]*n,dict(politics=p),64,9,30)
            self.assertLess(r["accounting_error"],1e-7)
            self.assertLessEqual(r["chip_excess"],1e-7)
            self.assertGreater(r["min_consumption_share"],0)
            np.testing.assert_allclose(np.array(r["politics"]["mean_terminal"]).sum(axis=1),1)
            self.assertEqual(r,e.sim([e.fixed(1,2,1.)]*n,dict(politics=p),64,9,30))
            for x in r["pause_fraction"]+r["execution_probability"]:
                self.assertTrue(0<=x<=1)
if __name__=="__main__":unittest.main()
