#!/usr/bin/env python3
"""Resume unchanged iteration-5 evidence, then hand over between iterations."""
from pathlib import Path
import hashlib,json,os,sys,time
BASE=Path("/home/roomhacker/worktrees/ai-race/v10-f-width-20261213/out/v11-numerical-supervision-heldout-20261217")
OLD=(BASE/"policy-diagnostics").resolve()
OUT=(BASE/"policy-diagnostics-waiting-fix").resolve()
SOURCE=BASE/"source-710c6e6"
NEXT=BASE/"source-315f805"
NATIVE=Path("/home/roomhacker/worktrees/ai-race/v10-f-width-20261213/out/v11-numerical-supervision-history-20261216/source-2272cf6/out/compiled/v11/v11-native-beaaa1a4e23cef3aa4d5426e9393576056c96cfb02b83a4bfb87bf9c473f936f")
sys.path.insert(0,str(SOURCE))
sys.path.insert(0,str(SOURCE/"scripts"))
from run_v11_policy_diagnostics import run_iteration,NativeEngine,_exclusive_lock,_atomic_json
OUT.mkdir(parents=True,exist_ok=True)
for iteration in range(1,6):
    dest=OUT/f"iteration-{iteration:02d}"
    target=(OLD/dest.name).resolve()
    if dest.exists() or dest.is_symlink():
        if dest.resolve()!=target:raise ValueError("Retained diagnostic location changed")
    else:dest.symlink_to(target,target_is_directory=True)
with _exclusive_lock(OLD/"supervisor.lock"):
    plan=json.loads((OLD/"iteration-05/plan.json").read_text())
    for name,digest in plan["source_sha256"].items():
        if hashlib.sha256((SOURCE/name).read_bytes()).hexdigest()!=digest:
            raise ValueError("Frozen in-flight source changed: "+name)
    _atomic_json(OUT/"progress.json",dict(status="resuming_frozen_iteration",iteration=5,
        retained_progress=str(OLD/"iteration-05/progress.json"),updated_unix=time.time(),
        scientific_valid=False,llm_workers=0))
    summary_path=OLD/"iteration-05/summary.json"
    if not summary_path.exists():
        result=run_iteration((BASE/"pipeline/iteration-05/conditional").resolve(),OLD/"iteration-05",
            NativeEngine(NATIVE),5,1,4,21600)
    else:result=json.loads(summary_path.read_text())
    if result["planned"]!=54 or result["finished"]!=54 or result["failed"]!=0:
        raise ValueError("Retained iteration 5 remains incomplete or failed")
    _atomic_json(OUT/"handover.json",dict(iteration=5,finished=54,failed=0,
        summary_sha256=hashlib.sha256(summary_path.read_bytes()).hexdigest(),
        source=str(SOURCE),next_source=str(NEXT),scientific_valid=False,llm_workers=0))
args=[sys.executable,str(NEXT/"scripts/run_v11_policy_diagnostics.py"),
    "--pipeline-run",str((BASE/"pipeline").resolve()),"--out",str(OUT),
    "--native-bin",str(NATIVE),"--workers","4","--paths","1","--iterations","20","--start-iteration","6"]
os.execv(sys.executable,args)
