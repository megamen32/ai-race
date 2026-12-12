#!/usr/bin/env python3
"""Exhaustive held-out deviations for selected finite-sample country profiles."""
import argparse,json,hashlib
from pathlib import Path
import numpy as np
from .fast_country import CountryEvaluator,ROOT
from .country_exhaustive import Oracle,space,EPS
from .exhaustive import atomic_json

def discover_cases(run):
 """Reject invalid audit inputs before creating any output directory."""
 if not run.is_dir():raise ValueError(f"Run directory does not exist: {run}")
 files=sorted(run.glob("*/result.json"))
 if not files:raise ValueError(f"No case results found under run directory: {run}")
 cases={};skipped=[]
 for f in files:
  try:
   r=json.loads(f.read_text());m=json.loads((f.parent/"manifest.json").read_text())
   if not isinstance(r,dict) or not isinstance(m,dict):
    raise ValueError("result and manifest must be JSON objects")
   profile=r["evaluation_profile"]
   if profile is None:
    skipped.append(dict(case=f.parent.name,reason="No selected pure profile",status=r.get("status")))
    continue
   n=len(m["countries"])
   if (not isinstance(profile,list) or len(profile)!=n or n not in (2,3)
       or any(type(i) is not int or i<0 for i in profile)):
    raise ValueError("Invalid selected pure profile")
   if r["objective"] not in ("growth","relative","consumption"):
    raise ValueError("Unknown objective")
   for name,digest in m["source_sha256"].items():
    if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:
     raise ValueError(f"Source differs from frozen training manifest: {name}")
   key=(m["version"],n)
   cases.setdefault(key,[]).append((f.parent,r,m))
  except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
   raise ValueError(f"Invalid case {f.parent.name}: {exc}") from exc
 if not cases:raise ValueError("No eligible selected pure profiles to validate")
 return cases,skipped

def main():
 a=argparse.ArgumentParser();a.add_argument("--run",type=Path,required=True)
 a.add_argument("--out",type=Path,required=True);a.add_argument("--paths",type=int,default=4096)
 a.add_argument("--workers",type=int,default=16);args=a.parse_args()
 if min(args.paths,args.workers)<1:a.error("paths and workers must be positive")
 try:cases,skipped=discover_cases(args.run)
 except ValueError as exc:a.error(str(exc))
 args.out.mkdir(parents=True,exist_ok=False)
 atomic_json(args.out/"validation-inputs.json",dict(
     eligible_cases=[source.name for group in cases.values() for source,_,_ in group],
     skipped_cases=skipped))
 rows=[]
 for (v,n),group in sorted(cases.items(),reverse=True):
  m=group[0][2]
  for _,_,other in group:
   if any(other[k]!=m[k] for k in ("environment","seed","years","politics","nominal","config")):
    raise ValueError("Incompatible training cases in one validation group")
  e=CountryEvaluator(v,n,m["environment"],args.paths,m["seed"]+991237,m["years"],args.workers,
           politics=m["politics"],nominal=m["nominal"])
  p,w,c,raw=space(e);out=args.out/f"{v}-{n}"
  o=Oracle(e,p,c,w,out)
  for source,r,m in group:
   with np.load(source/"policy_space.npz",allow_pickle=False) as old:
    for k,x in [("policies",p),("multiplicity",w),("complexity",c)]:np.testing.assert_array_equal(old[k],x)
   profile=r["evaluation_profile"]
   check,scores=o.verify(profile,r["objective"],"heldout-"+r["objective"])
   result=dict(case=source.name,paths=args.paths,seed=e.seed,profile=profile,full_response=check,
       epsilon=EPS,heldout_pass=check["max_regret"]<=EPS,
       heldout_sum_regret=check["sum_regret"],best_deviations=[o.describe(i) for i in check["best_indices"]],
       report=e.report(p[profile]),scope="Independent finite sample, not a population-wide proof")
   rows.append(result);atomic_json(args.out/"summary.json",rows)
   atomic_json(args.out/"progress.json",dict(completed=len(rows),total=sum(map(len,cases.values())),case=source.name))
 atomic_json(args.out/"completed.json",dict(completed=len(rows),
     status="partial" if skipped else "completed",skipped_cases=skipped))
if __name__=="__main__":main()
