"""Compiled v8 economy: rules adapt to the observed political climate.

Physical/financial transitions reuse the v6/v7 kernel. Only the political
rule table, its one-step memory, and explicit rule-change resource cost differ.
The readable NumPy evaluator below is an independent accounting reference.
"""
from __future__ import annotations
import ctypes
import copy
import numpy as np
from solvers.fast_country import CountryEvaluator, METRICS
from versions.v8 import politics

DYNAMIC_METRICS = METRICS + ("rule_changes_per_path", "rule_cost", "central_fraction")


class DynamicCountryEvaluator(CountryEvaluator):
    metrics = DYNAMIC_METRICS

    def __init__(self, n=2, env="base", paths=1024, seed=20261211,
                 years=60, workers=4, rules=None, rule_cost=0.,
                 political_base=None, nominal=True, analytic=True):
        super().__init__("v7", n, env, paths, seed, years, workers,
                         politics=None, nominal=nominal, analytic=analytic)
        self.version = "v8"
        self.rule_cost = float(rule_cost)
        if not np.isfinite(self.rule_cost) or not 0 <= self.rule_cost <= 1:
            raise ValueError("rule_cost must be a finite fraction in [0, 1]")
        self.rules = copy.deepcopy(politics.rules() if rules is None else list(rules))
        if not self.rules:
            raise ValueError("at least one conditional rule is required")
        self.political_base = dict(political_base or {})
        alpha, impl = self.ref.rates(self.config)
        self.games = [politics.from_config(self.config, alpha, impl, rule,
                                          self.rule_cost, self.political_base)
                      for rule in self.rules]
        self.settings = [dict(self.political_base, rule=rule, rule_cost=self.rule_cost)
                         for rule in self.rules]
        self.S, self.P = len(self.games[0].states), len(self.games[0].projects)
        self.choices = np.ascontiguousarray([g.policy for g in self.games], dtype=np.int8)
        self.transitions = np.ascontiguousarray([g.transitions for g in self.games], dtype=np.int32)
        self.cdf = np.ascontiguousarray([g.project_cdf for g in self.games], dtype=np.float64)
        self.game_initial = np.ascontiguousarray(
            [g.initial(self.political_base.get("initial", (5, 3, 2))) for g in self.games],
            dtype=np.int32)
        self.rule_fees = np.ascontiguousarray([g.fees for g in self.games])
        self.rule_changed = np.ascontiguousarray([g.rule_changed for g in self.games], dtype=np.int32)
        d = np.ctypeslib.ndpointer(dtype=np.float64, flags="C_CONTIGUOUS")
        i = np.ctypeslib.ndpointer(dtype=np.int32, flags="C_CONTIGUOUS")
        # Same ABI as the historical entry point, with two extra rule tables.
        self.lib.evaluate_dynamic_country.argtypes = (
            self.lib.evaluate_country.argtypes[:-3] + [d, i]
            + self.lib.evaluate_country.argtypes[-3:])
        self.lib.evaluate_dynamic_country.restype = ctypes.c_int

    def _invoke_kernel(self, a, pathwise, out):
        return self.lib.evaluate_dynamic_country(
            a, len(a), self.n, self.paths, self.years, self.workers,
            self.constants, self.country, self.supply, self.growth, self.gridcap,
            self.weights, self.targets, self.initial, self.tape, self.projects,
            self.S, self.P, self.choices, self.transitions, self.cdf,
            self.game_initial, self.rule_fees, self.rule_changed,
            int(self.analytic), int(pathwise), out)

    def report(self, profile):
        r = self.outcomes(profile)[0]
        return dict(
            own=r[:, 0].tolist(),
            relative=(r[:, 0] - (r[:, 0].sum() - r[:, 0]) / (self.n - 1)).tolist(),
            gdp=r[:, 2].tolist(), growth=(r[:, 2] / self.country[:, 0]).tolist(),
            consumption=r[:, 1].tolist(), budget_execution=(r[:, 3] / r[:, 4]).tolist(),
            strategic_spending=(r[:, 3] / r[:, 5]).tolist(),
            acceptance=r[:, 6].tolist(), execution_probability=r[:, 7].tolist(),
            pause_fraction=r[:, 8].tolist(), intelligence=r[:, 9].tolist(),
            active_compute=r[:, 10].tolist(), control_changes_per_path=r[:, 11].tolist(),
            rule_changes_per_path=r[:, 12].tolist(),
            rule_cost_share_gdp=(r[:, 13] / r[:, 5]).tolist(),
            central_fraction=r[:, 14].tolist())

    def reference_outcomes(self, profiles, pathwise=False):
        """Independent vectorized NumPy macro transitions for small audits.

        Uses the original reference market's 36-step bisection and directly
        enforces the resource/debt identities at every year. Political tables
        are shared, so the political Bellman solver is tested separately.
        """
        p = self._profiles(profiles)
        out = np.zeros((len(p), self.paths, self.n, len(self.metrics)))
        for k, profile in enumerate(p):
            out[k] = self._reference_profile(profile)
        return out if pathwise else out.mean(axis=1)

    def _reference_profile(self, pol):
        c, n, paths, years = self.config, self.n, self.paths, self.years
        y0, ppp, k0 = self.country[:, 0], self.country[:, 1], self.country[:, 2]
        K = np.broadcast_to(k0, (paths, n)).copy()
        H = np.broadcast_to(self.country[:, 3], (paths, n)).copy()
        E = np.broadcast_to(self.country[:, 4], (paths, n)).copy()
        D = np.zeros_like(H); F = np.ones_like(H)
        ld = np.zeros_like(H); le = np.zeros_like(H)
        z = self.initial.copy(); lastz = z.copy(); prev = np.zeros_like(z)
        streak = np.zeros_like(H)
        ids = pol[:, 7].astype(int)
        state = np.broadcast_to(self.game_initial[ids], (paths, n)).copy()
        alpha, impl = self.ref.rates(c)
        # First 12 accumulators retain the historical metric meanings.
        U = np.zeros_like(H); Csum = np.zeros_like(H); Jsum = np.zeros_like(H)
        Bsum = np.zeros_like(H); totalY = np.zeros_like(H)
        Asum = np.zeros_like(H); Rsum = np.zeros_like(H); pauses = np.zeros_like(H)
        moves = np.zeros_like(H); changes = np.zeros_like(H)
        costs = np.zeros_like(H); central = np.zeros_like(H)
        ordinary_rates = np.broadcast_to(np.asarray(c["ordinary"]), (n,))
        debt_cap = min(.10, .8*c["fund"]/(c["amort"]+max(c["rd"], c["re"])))
        Y = np.broadcast_to(y0, (paths, n)).copy()
        for t in range(years):
            I = np.log1p(D/c["research_scale"])
            frontier = 1+.1*I+sum(g*(I>=j+1) for j,g in enumerate(c["jumps"]))
            remaining = np.full_like(D, np.inf)
            for threshold in self.targets:
                remaining = np.where((D<threshold)&np.isinf(remaining), threshold-D, remaining)
            near = remaining <= 4*np.minimum(H,E)*c["research_fraction"]
            B0 = c["fund"]*Y; ordinary = ordinary_rates*Y
            request = np.clip(pol[:,4]+pol[:,5]*near, 0, 2)*B0
            project = np.empty_like(z); chosen = np.empty_like(z); fee = np.empty_like(H)
            for j,gid in enumerate(ids):
                g = self.games[gid]
                project[:,j] = (self.projects[t,:,j,None] > g.project_cdf[state[:,j]]).sum(axis=-1)
                chosen[:,j] = g.policy[t%3,z[:,j],lastz[:,j],state[:,j],prev[:,j],project[:,j]]
                fee[:,j] = g.fees[z[:,j],lastz[:,j]]
                changes[:,j] += g.rule_changed[z[:,j],lastz[:,j]]
            pause = chosen==3
            m = np.where(pause, prev, chosen)
            change = m!=prev
            a = alpha[z,m]*np.where(m==2,1-c["inertia"]*(-np.expm1(-streak/8)),1.)
            accepted = (self.tape[t,0] < a)&(~pause)
            executed = accepted&(self.tape[t,1] < impl[z,m])
            pd = c["amort"]*ld; pe = c["amort"]*le
            sd = pd+c["rd"]*ld; se = pe+c["re"]*le
            room = np.maximum(debt_cap*Y-(ld-pd+le-pe),0.)
            loan = np.minimum(request,room)*executed
            nd = np.minimum(loan*(1-pol[:,6]),B0)
            ne = np.minimum(loan*pol[:,6],B0*np.asarray(c["external_access"][:n]))
            pool = .5*B0.sum(axis=1)
            ratio = np.minimum(1,np.divide(pool,ne.sum(axis=1),out=np.ones(paths),where=ne.sum(axis=1)>0))
            ne *= ratio[:,None]
            B = B0+nd+ne-sd-se
            rule_spend = np.minimum(B,fee*B0)
            O = np.minimum(B,rule_spend+np.where(pause,0.,(np.asarray(c["over"])[m]+c["switch"]*change)*B0))
            transfer = accepted*(m==1)*np.minimum(c["comp"]*B,np.maximum(B-O,0))
            J = executed*np.maximum(B-O-transfer,0)
            refund = B-O-transfer-J
            C = Y-ordinary-B0-nd+sd+transfer+refund
            ld += nd-pd; le += ne-pe
            np.testing.assert_allclose(Y+ne-se,C+ordinary+O+J,rtol=1e-12,atol=1e-9)
            if B.min() < -1e-9 or C.min()<0 or ((ld+le)/Y).max()>debt_cap+1e-8:
                raise ArithmeticError("dynamic reference fiscal constraint")
            H0 = .88*H; E0 = .95*E; W = .40*J
            Ecap = np.maximum(E0,self.gridcap[t])
            ec = self.country[:,5]
            price,Q = self.ref.market(W,H0,E0,Ecap,ec,np.asarray(c["access"][:n]),self.supply[t],c["chip_floor"])
            chip = Q*price[:,None]
            energy = np.minimum(np.maximum(W-chip,0),np.maximum(Ecap-E0,0)*ec)
            work = np.minimum(.15*J*ppp/c["research_cost"],np.minimum(H,E)*c["research_fraction"])
            research = work*c["research_cost"]/ppp
            adopt = np.where(frontier>F+1e-12,.15*J,0.)
            extra = J-chip-energy-research-adopt
            if extra.min() < -1e-7 or (Q.sum(axis=1)-self.supply[t]).max()>1e-7:
                raise ArithmeticError("dynamic reference resource constraint")
            K = .96*K+(ordinary+extra)*ppp
            H = H0+Q; E = E0+energy/ec; D += work
            F += (frontier-F)*(-np.expm1(-20*adopt/Y))
            success = executed&(J>0)&((extra>0)|(work>0)|(Q>0)|(energy>0))
            for j,gid in enumerate(ids):
                g = self.games[gid]
                ns = np.where(success[:,j],g.transitions[state[:,j],project[:,j]],state[:,j])
                moves[:,j] += ns!=state[:,j]
                state[:,j] = ns
            Ynext = y0*(K/k0)**.65*F*self.growth[t+1]
            U += self.weights[t]*np.log(Ynext/y0); Csum += self.weights[t]*C/y0
            totalY += Y; Bsum += B; Jsum += J
            Asum += accepted; Rsum += executed; pauses += pause
            costs += rule_spend; central += (m==2)&(~pause)
            streak = np.where(m==2,streak+1,np.maximum(0,streak-1))
            prev = m; lastz = z.copy()
            z = np.where(self.tape[t,2]<c["persistence"],z,1-z)
            Y = Ynext
        return np.stack((U,Csum,Y,Jsum,Bsum,totalY,Asum/years,Rsum/years,
                         pauses/years,np.log1p(D/c["research_scale"]),np.minimum(H,E),
                         moves,changes,costs,central/years),axis=-1)
