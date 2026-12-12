"""Compiled evaluator for unchanged v6/v7 dynamics; country-level constitutional
choice is an explicit extension using the frozen v7 political subgame tables."""
from __future__ import annotations
import ctypes, hashlib, importlib.util, os, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
def load_reference(version):
    folder=ROOT/"versions"/version
    name="country_model" if version=="v6" else "economy"
    if str(folder) not in sys.path:sys.path.insert(0,str(folder))
    spec=importlib.util.spec_from_file_location("frozen_country_"+version,folder/(name+".py"))
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod
def library():
    source=Path(__file__).with_name("country_kernel.cpp")
    compiler=os.environ.get("CXX","g++")
    flags=["-O3","-std=c++17","-fPIC","-shared","-ffp-contract=off","-fopenmp"]
    ver=subprocess.check_output([compiler,"--version"])
    key=hashlib.sha256(source.read_bytes()+repr((compiler,flags)).encode()+ver).hexdigest()[:20]
    build=ROOT/"out/compiled";build.mkdir(parents=True,exist_ok=True)
    dest=build/f"country-{key}.so"
    if not dest.exists():
        fd,tmp=tempfile.mkstemp(suffix=".so",dir=build);os.close(fd)
        try:
            r=subprocess.run([compiler,*flags,str(source),"-o",tmp],capture_output=True,text=True)
            if r.returncode:
                r=subprocess.run([compiler,*[f for f in flags if f!="-fopenmp"],str(source),"-o",tmp],capture_output=True,text=True)
            if r.returncode:raise RuntimeError(r.stderr)
            os.replace(tmp,dest)
        finally:Path(tmp).unlink(missing_ok=True)
    lib=ctypes.CDLL(str(dest))
    d=np.ctypeslib.ndpointer(dtype=np.float64,flags="C_CONTIGUOUS")
    i=np.ctypeslib.ndpointer(dtype=np.int32,flags="C_CONTIGUOUS")
    b=np.ctypeslib.ndpointer(dtype=np.int8,flags="C_CONTIGUOUS")
    lib.evaluate_country.argtypes=[d,ctypes.c_int64,*[ctypes.c_int]*4,
        d,d,d,d,d,d,d,i,d,d,ctypes.c_int,ctypes.c_int,b,i,d,i,ctypes.c_int,ctypes.c_int,d]
    lib.evaluate_country.restype=ctypes.c_int
    lib.country_openmp.restype=ctypes.c_int
    return lib
METRICS=("own","consumption","gdp","J","B","Y","acceptance","execution_probability","pause_fraction","intelligence","active_compute","control_changes_per_path")
class CountryEvaluator:
    metrics = METRICS
    def __init__(self,version="v6",n=2,env="base",paths=1024,seed=20261211,years=60,workers=4,
                 politics=None,nominal=True,analytic=True):
        if version not in ("v6","v7") or n not in (2,3) or min(paths,years,workers)<1:raise ValueError("invalid study")
        self.ref=load_reference(version);self.version=version;self.n=n
        self.paths=paths;self.seed=seed;self.years=years;self.workers=workers
        c=self.ref.cfg(env);c["domestic_price"]=not nominal
        if c.get("politics"):raise ValueError("pass political settings separately")
        self.config=c;self.analytic=bool(analytic);self.games=[]
        if politics and version!="v7":raise ValueError("v6 has no political game")
        alpha,impl=self.ref.rates(c)
        self.settings=list(politics or [])
        for s in self.settings:
            self.games.append(self.ref.politics.from_config(dict(c,politics=s),alpha,impl))
        self.S=len(self.games[0].states) if self.games else 1
        self.P=len(self.games[0].projects) if self.games else 1
        if any(len(g.states)!=self.S or len(g.projects)!=self.P for g in self.games):raise ValueError("same grid needed")
        if self.games:
            self.choices=np.ascontiguousarray([g.policy for g in self.games],dtype=np.int8)
            self.transitions=np.ascontiguousarray([g.transitions for g in self.games],dtype=np.int32)
            self.cdf=np.ascontiguousarray([g.project_cdf for g in self.games],dtype=np.float64)
            self.game_initial=np.ascontiguousarray([g.initial(s.get("initial",(5,3,2))) for g,s in zip(self.games,self.settings)],dtype=np.int32)
        else:
            self.choices=np.zeros(1,dtype=np.int8);self.transitions=np.zeros(1,dtype=np.int32)
            self.cdf=np.ones(1);self.game_initial=np.zeros(1,dtype=np.int32)
        y=self.ref.GDP[:n];ppp=self.ref.PPP[:n]/y if c["domestic_price"] else np.ones(n)
        k0=c["capital_ratio"]*y*ppp
        h=np.r_[self.ref.ARRIVALS[:2]*c["active_fraction"],c["russia_stock"]][:n]
        power=self.ref.POWER[:n]
        e=np.minimum(h*1.10,c["energy_share"]*power/c["energy_intensity"])
        ordinary=np.broadcast_to(np.asarray(c["ordinary"],dtype=float),(n,))
        self.country=np.ascontiguousarray(np.column_stack((y,ppp,k0,h,e,c["energy_cost"]/ppp,
            c["access"][:n],c["external_access"][:n],ordinary,power)))
        debt=min(.10,.8*c["fund"]/(c["amort"]+max(c["rd"],c["re"])))
        self.constants=np.array([c[k] for k in ("fund","comp","switch","inertia","rd","re","amort","persistence")]+
            [debt]+[c[k] for k in ("research_cost","research_fraction","research_scale","chip_floor")]+
            list(c["jumps"])+list(c["over"])+alpha.ravel().tolist()+impl.ravel().tolist(),dtype=np.float64)
        self.targets=c["research_scale"]*np.expm1([1.,2.,3.])
        self.weights=c["discount"]**np.arange(years);self.weights/=self.weights.sum()
        self.growth=np.exp(c["base_growth"]*np.arange(years+1))
        self.supply=c["supply0"]*np.exp(c["supply_growth"]*np.arange(years))
        self.gridcap=np.ascontiguousarray(c["energy_share"]*power[None,:]*np.exp(c["grid_growth"]*np.arange(years)[:,None])/c["energy_intensity"])
        rng=np.random.default_rng(seed)
        self.initial=np.ascontiguousarray(rng.random((paths,n))>=.5,dtype=np.int32)
        self.tape=rng.random((years,3,paths,n))
        self.projects=np.random.default_rng(seed+103991).random((years,paths,n))
        self.lib=library();self.actual_workers=workers if self.lib.country_openmp() else 1
    def _profiles(self,profiles):
        a=np.ascontiguousarray(profiles,dtype=np.float64)
        if a.ndim==2:a=a[None,:,:]
        if a.ndim!=3 or a.shape[1]!=self.n or a.shape[2] not in (7,8):raise ValueError("profile shape")
        if a.shape[2]==7:
            a=np.ascontiguousarray(np.concatenate((a,np.full((*a.shape[:2],1),0 if self.games else -1.)),axis=2))
        if not np.isfinite(a).all() or np.any(a[:,:,:4]!=np.floor(a[:,:,:4])) or np.any((a[:,:,:4]<0)|(a[:,:,:4]>2)):
            raise ValueError("invalid action")
        if np.any((a[:,:,6]<0)|(a[:,:,6]>1)) or np.any(a[:,:,7]!=np.floor(a[:,:,7])):
            raise ValueError("invalid financing/constitution")
        if self.games:
            if np.any((a[:,:,7]<0)|(a[:,:,7]>=len(self.games))):raise ValueError("invalid constitution")
        elif np.any(a[:,:,7]!=-1):raise ValueError("constitution unavailable")
        return a
    def outcomes(self,profiles,pathwise=False):
        a=self._profiles(profiles)
        out=np.zeros((len(a),self.paths,self.n,len(self.metrics)) if pathwise else (len(a),self.n,len(self.metrics)))
        if not len(a):return out
        status=self._invoke_kernel(a,pathwise,out)
        if status or not np.isfinite(out).all():raise ArithmeticError("country evaluator invariant failed")
        return out
    def _invoke_kernel(self,a,pathwise,out):
        return self.lib.evaluate_country(a,len(a),self.n,self.paths,self.years,self.workers,
            self.constants,self.country,self.supply,self.growth,self.gridcap,self.weights,self.targets,
            self.initial,self.tape,self.projects,self.S,self.P,self.choices,self.transitions,self.cdf,self.game_initial,
            int(self.analytic),int(pathwise),out)
    def payoffs(self,profiles,objective):
        r=self.outcomes(profiles)
        if objective=="growth":return r[:,:,0]
        if objective=="relative":
            u=r[:,:,0];return u-(u.sum(axis=1,keepdims=True)-u)/(self.n-1)
        if objective=="consumption":return r[:,:,1]
        raise ValueError(objective)
    def report(self,profile):
        r=self.outcomes(profile)[0]
        return dict(own=r[:,0].tolist(),relative=(r[:,0]-(r[:,0].sum()-r[:,0])/(self.n-1)).tolist(),
            gdp=r[:,2].tolist(),growth=(r[:,2]/self.country[:,0]).tolist(),consumption=r[:,1].tolist(),
            budget_execution=(r[:,3]/r[:,4]).tolist(),strategic_spending=(r[:,3]/r[:,5]).tolist(),
            acceptance=r[:,6].tolist(),execution_probability=r[:,7].tolist(),pause_fraction=r[:,8].tolist(),
            intelligence=r[:,9].tolist(),active_compute=r[:,10].tolist(),control_changes_per_path=r[:,11].tolist())
