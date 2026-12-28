"""Finite rule catalog and readable primitives for the v10 model.

D/T/H are operational model classes. They do not measure civil rights.
Zero tau, qr and te mean unlimited term, no recall, and no election.
Temporary decision weights never overwrite economic control shares.
"""
from __future__ import annotations
from dataclasses import dataclass, asdict
from itertools import product
import math
import numpy as np

TRIGGERS = ('donor_largest', 'hhi_reduces', 'near_threshold', 'behind')
QUORUMS = (.51,.6,.67,.8,1.)


@dataclass(frozen=True, order=True)
class Rule:
    decision: str = 'vote'
    q: float = .51
    a: float = 0.
    tau: int = 0
    qr: float = 0.
    purge: bool = False
    te: int = 0
    trigger: str = 'donor_largest'

    def __post_init__(self):
        if (self.decision not in ('vote','leader') or self.q not in QUORUMS
            or self.a not in (0.,.25,.5,1.) or self.tau not in (0,1,2,4,8)
            or self.qr not in (0.,.51,.67) or self.te not in (0,4,8,12)
            or not isinstance(self.purge,bool) or self.trigger not in TRIGGERS):
            raise ValueError('invalid finite institutional rule')

    @property
    def family(self):
        if self.decision == 'vote' and not self.purge and self.a == 0 and self.te:
            return 'D'
        if self.decision == 'leader' and not self.te and not self.qr:
            return 'T'
        return 'H'

    def vector(self):
        return (int(self.decision=='leader'),self.q,self.a,self.tau,self.qr,
                int(self.purge),self.te,TRIGGERS.index(self.trigger))

    def describe(self):
        return dict(asdict(self),family=self.family)


def catalog():
    """All 7,264 canonical theta entries; inactive coordinates are removed."""
    r = [Rule(q=q,purge=p,te=te) for q,p,te in product(QUORUMS,(False,True),(0,4,8,12))]
    r += [Rule(decision='leader',qr=qr,purge=p,te=te)
          for qr,p,te in product((0.,.51,.67),(False,True),(0,4,8,12))]
    r += [Rule(q=q,a=a,tau=tau,qr=qr,purge=p,te=te,trigger=tr)
          for q,a,tau,qr,p,te,tr in product(QUORUMS,(.25,.5,1.),(0,1,2,4,8),
                  (0.,.51,.67),(False,True),(0,4,8,12),TRIGGERS)]
    return tuple(sorted(r))


def _shares(control):
    c=np.asarray(control,dtype=float)
    if c.shape!=(3,) or not np.isfinite(c).all() or np.any(c<0) or not np.isclose(c.sum(),1,atol=1e-12,rtol=0):
        raise ValueError('three nonnegative control shares summing to one required')
    return c


def entrenchment_step(control,k,delta):
    c=_shares(control);k=np.asarray(k,dtype=float)
    if k.shape!=(3,) or not np.isfinite(k).all() or np.any((k<0)|(k>1)) or not 0<=delta<=1:
        raise ValueError('bounded continuous entrenchment required')
    return (1-delta)*k+delta*c


def decision_weights(control,holder,authority):
    c=_shares(control)
    if holder not in range(3) or not 0<=authority<=1:raise ValueError('invalid delegation')
    w=(1-authority)*c.copy();w[holder]+=authority
    return w


def recall_passes(control,holder,quorum,support):
    c=_shares(control);s=np.asarray(support,dtype=bool).copy()
    if s.shape!=(3,) or holder not in range(3) or quorum not in (0,.51,.67):raise ValueError('invalid recall')
    s[holder]=False
    return bool(quorum and c[s].sum()+1e-12>=quorum)


def purge_probability(leader_control,target_control,target_k,m):
    if not all(math.isfinite(x) for x in (leader_control,target_control,target_k,m)) or min(leader_control,target_control,target_k)<0 or m<=0:raise ValueError('invalid contest')
    a=leader_control**m;b=(target_control*(1+target_k))**m
    if a+b<=0:raise ValueError('empty contest')
    return a/(a+b)


def holding_probability(control,k,holder,m):
    c=_shares(control);k=np.asarray(k,dtype=float)
    if k.shape!=(3,) or not np.isfinite(k).all() or np.any((k<0)|(k>1)) or holder not in range(3) or not math.isfinite(m) or m<=0:
        raise ValueError('invalid holding contest')
    power=c*(1+k);a=power[holder]**m;b=(power.sum()-power[holder])**m
    return float(a/(a+b))


def representative_ids(rules,limit=96):
    """Deterministic space-filling shortlist, not an optimality certificate.

    Include every pure pole and boundary hybrid, then evenly cover the full
    lexicographic catalog. Search data never affects these starting points.
    """
    ids={i for i,r in enumerate(rules) if r.family in ('D','T')}
    for i,r in enumerate(rules):
        if r.family=='H' and ((r.a==0 and r.q in (.51,1.)) or
            (r.q==.67 and r.a in (.5,1.) and r.tau in (1,4) and r.qr==.51
             and r.te==4 and not r.purge)):
            ids.add(i)
    ids.update(int(i) for i in np.linspace(0,len(rules)-1,limit,dtype=int))
    return sorted(ids)


def neighbors(rule,rules):
    """All one-coordinate neighbors in the declared catalog."""
    a=rule.vector()
    return [i for i,r in enumerate(rules) if sum(x!=y for x,y in zip(a,r.vector()))<=1]
