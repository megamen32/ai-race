#!/usr/bin/env python3
"""Detect drift only for matched experiments; no GDP-based model quality score."""
import argparse,json,math
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument("--input",required=True,type=Path)
p.add_argument("--out",required=True,type=Path)
p.add_argument("--reference",type=Path)
a=p.parse_args()
def load(path):return [json.loads(f.read_text()) for f in sorted(path.rglob("benchmark-*.json"))]
def flatten(data):
    rows={}
    for d in data:
        for r in d["rows"]:
            for j,c in enumerate(r["countries"]):
                k=(r["family"],r["scenario"],r["n"],c,d["seed"],d["paths"],d["years"])
                rows[(d["version"],k)]=[r["growth"][j],r["spending"][j],r["execution"][j]]
    return rows
data=load(a.input)
if {d["version"] for d in data}!={"v5","v6","v7"}:raise SystemExit("Missing version benchmark")
rows=flatten(data);errors=[]
def same(v,w,rtol=1e-8):
    return w is not None and all(math.isclose(x,y,rel_tol=rtol,abs_tol=1e-9) for x,y in zip(v,w))
lines=["# Benchmark comparison","","Matched inputs only; these are synthetic model outcomes, not country forecasts or accuracy scores.","",
       "| Version | Family | Scenario | Country | GDP / initial GDP | Strategic spending / GDP | Fund execution |",
       "|---|---|---|---|---:|---:|---:|"]
for (version,k),v in rows.items():
    lines.append(f"| {version} | {k[0]} | {k[1]} | {k[3]} ({k[2]}) | {v[0]:.6f} | {v[1]:.6f} | {v[2]:.6f} |")
    if version=="v6" and k[0]=="country-nominal" and not same(v,rows.get(("v7",k))):
        errors.append(f"v6/v7 mismatch: {k}")
if a.reference:
    ref=load(a.reference)
    if {d["version"] for d in ref}!={"v5","v6","v7"}:errors.append("Missing reference")
    for k,v in flatten(ref).items():
        if not same(v,rows.get(k),1e-7):errors.append(f"Reference drift: {k}")
lines+=["","## Regression checks","",*([f"- {s}" for s in errors] or ["- No differences outside tolerance."]),
        "","v7 with politics disabled must reproduce v6 nominal prices. Political experiments are separate."]
a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text("\n".join(lines)+"\n")
print("\n".join(lines[-5:]))
if errors:raise SystemExit(1)
