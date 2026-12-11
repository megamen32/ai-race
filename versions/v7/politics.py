"""Finite sequential voting game with endogenous control rights.
Abstract groups; no empirical assignment to real political actors.
Exact finite-horizon solution of a normalized political subgame, not a
global solution of the coupled stochastic macroeconomic race.
"""
from functools import lru_cache
import itertools
import numpy as np

def sequential_outcome(outcomes,value,order):
    """Solve the 4^3 voting tree by backward induction.
    Outcome 3 means no new project, with the old institution retained."""
    chosen=outcomes.transpose((0,)+tuple(1+j for j in order))
    for player in reversed(order):
        idx=np.arange(len(chosen)).reshape((len(chosen),)+(1,)*(chosen.ndim-1))
        v=value[idx,chosen,player]
        best=np.argmax(v,axis=-1)
        chosen=np.take_along_axis(chosen,best[...,None],axis=-1)[...,0]
    return chosen

class PoliticalGame:
    def __init__(self, alpha, execution, overhead, comp, switch, persistence,
                 discount=.95, grid=10, horizon=6, quorum=.51,
                 influence=1., authority=.25, roi=1.6, recipient_bias=1.):
        assert grid>=3 and horizon>=1 and .5<quorum<=1
        assert 0<=authority<=1 and influence>=0 and roi>=0 and recipient_bias>=0
        self.grid=grid;self.horizon=horizon;self.quorum=quorum
        self.states=np.array([(a,b,grid-a-b) for a in range(1,grid-1)
                              for b in range(1,grid-a)],dtype=int)
        self.index={tuple(w):i for i,w in enumerate(self.states)}
        S=len(self.states); w=self.states/grid;self.weights=w
        self.projects=list(itertools.permutations(range(3),2))
        P=len(self.projects)
        self.transitions=np.empty((S,P),dtype=int)
        self.project_probability=np.empty((S,P))
        for s,shares in enumerate(self.states):
            for r,(donor,recipient) in enumerate(self.projects):
                target=shares.copy()
                if target[donor]>1:
                    target[donor]-=1;target[recipient]+=1
                self.transitions[s,r]=self.index[tuple(target)]
                self.project_probability[s,r]=w[s,donor]*w[s,recipient]**recipient_bias
        self.project_probability/=self.project_probability.sum(axis=1,keepdims=True)
        self.project_cdf=np.cumsum(self.project_probability,axis=1)
        self.project_cdf[:,-1]=1.
        self.outcomes=np.empty((S,4,4,4),dtype=np.int8)
        for vote in itertools.product(range(4),repeat=3):
            totals=np.stack([self.states[:,np.array(vote)==m].sum(axis=1)
                             for m in range(4)],axis=1)
            winner=totals.argmax(axis=1)
            valid=totals.max(axis=1)>=quorum*grid-1e-10
            self.outcomes[(slice(None),)+vote]=np.where(valid,winner,3)
        self.policy=np.empty((3,2,S,3,P),dtype=np.int8)
        V=np.zeros((3,2,S,3,3))
        modes=np.arange(3)
        coordinator=np.eye(3)[w.argmax(axis=1)]
        for depth in range(horizon):
            Vnew=np.zeros_like(V)
            for rotation in range(3):
                order=tuple((rotation+i)%3 for i in range(3))
                nxt=(rotation+1)%3
                for z in range(2):
                    EV=persistence*V[nxt,z]+(1-persistence)*V[nxt,1-z]
                    a=np.asarray(alpha[z]);ex=a*np.asarray(execution[z])
                    for old in range(3):
                        O=np.asarray(overhead)+switch*(modes!=old)
                        T=a*np.minimum(np.array([0.,comp,0.]),np.maximum(1-O,0))
                        J=ex*np.maximum(1-O-np.array([0.,comp,0.]),0)
                        for r,(donor,recipient) in enumerate(self.projects):
                            ns=self.transitions[:,r];wn=w[ns]
                            ew=w[:,None,:]+ex[None,:,None]*(wn-w)[:,None,:]
                            # Compensation is a transfer, not destroyed resources.
                            money=w[:,None,:]*((roi-1)*J-O-T)[None,:,None]+np.eye(3)[donor][None,None,:]*T[None,:,None]
                            rights=ew.copy()
                            rights[:,2,:]=(1-authority)*ew[:,2,:]+authority*coordinator
                            continuation=(1-ex[None,:,None])*EV+ex[None,:,None]*EV[ns]
                            value=money+influence*rights+discount*continuation
                            pause=influence*w+discount*EV[:,old]
                            value=np.concatenate((value,pause[:,None,:]),axis=1)
                            result=sequential_outcome(self.outcomes,value,order)
                            self.policy[rotation,z,:,old,r]=result
                            Vnew[rotation,z,:,old]+=value[np.arange(S),result]*self.project_probability[:,r,None]
            V=Vnew
        self.value=V

    def initial(self, shares):
        a=np.array(shares,dtype=int)
        if tuple(a) not in self.index:raise ValueError("initial shares must be positive integer units summing to grid")
        return self.index[tuple(a)]

    def draw_projects(self, states, rng):
        return (rng.random(states.shape)[...,None]>self.project_cdf[states]).sum(axis=-1)

def from_config(c, alpha, execution):
    s=c["politics"]
    return cached(tuple(np.ravel(alpha)),tuple(np.ravel(execution)),tuple(c["over"]),
                  float(c["comp"]),float(c["switch"]),float(c["persistence"]),
                  float(c["discount"]),int(s.get("grid",10)),int(s.get("horizon",6)),
                  float(s.get("quorum",.51)),float(s.get("influence",1.)),
                  float(s.get("authority",.25)),float(s.get("roi",1.6)),
                  float(s.get("recipient_bias",1.)))

@lru_cache(maxsize=24)
def cached(a,e,o,comp,switch,persist,discount,grid,horizon,quorum,influence,authority,roi,bias):
    return PoliticalGame(np.array(a).reshape(2,3),np.array(e).reshape(2,3),
                         o,comp,switch,persist,discount,grid,horizon,quorum,
                         influence,authority,roi,bias)
