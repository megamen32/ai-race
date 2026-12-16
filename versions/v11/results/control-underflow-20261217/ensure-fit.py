from pathlib import Path
import json,subprocess,sys,time
BASE=Path('/home/roomhacker/worktrees/ai-race/v10-f-width-20261213/out/v11-numerical-supervision-heldout-20261217')
SOURCE=Path('/home/roomhacker/worktrees/ai-race/v10-f-width-20261213/out/v11-numerical-supervision-heldout-20261217/source-710c6e6')
sys.path[:0]=[str(SOURCE),str(SOURCE/"scripts")]
from run_v11_numeric_pipeline import completed_stage
from v11_conditional_completion import unresolved_holdout_cases
while True:
    done=BASE/"fit-q5.json"
    if done.exists():
        receipt=json.loads(done.read_text())
        if receipt["exit_code"]!=0:
            raise RuntimeError("Recorded Q5 development fitting failure remains unresolved")
        result=completed_stage(BASE/"pipeline/iteration-05/conditional","conditional")
        if result is None:raise RuntimeError("Fit receipt exists without published models")
        if result["failed"]!=1 or result["independent_holdout_precision_passed"]:
            raise RuntimeError("Failed holdout was hidden or promoted")
        print("Q5 development models verified; one original holdout remains unresolved",flush=True)
        break
    tests=BASE/"python-tests.json"
    if tests.exists() and json.loads(tests.read_text())["exit_code"]!=0:
        raise RuntimeError("Recorded development test failure")
    active=subprocess.run(["systemctl","is-active","--quiet","ai-race-v11-heldout-fit-20261217.service"]).returncode==0
    if active:
        time.sleep(5)
        continue
    subprocess.run([sys.executable,str(BASE/"test-and-fit.py")],check=True)

# A reboot during a later failed-holdout fit must resume the completed training
# fit before the original, frozen controller inspects its report.
for iteration in range(6,21):
    folder=BASE/"pipeline"/f"iteration-{iteration:02d}"/"conditional"
    summary_path=folder/"summary.json"
    if not summary_path.exists() or (folder/"fits/report.json").exists():
        continue
    summary=json.loads(summary_path.read_text())
    if not summary.get("failed"):
        continue
    plan=json.loads((folder/"plan.json").read_text())
    unresolved_holdout_cases(plan,summary,allow=True)
    subprocess.run([sys.executable,str(SOURCE/"scripts/fit_v11_conditional.py"),
        "--run",str(folder),"--out",str(folder/"fits"),"--native-bin",
        '/home/roomhacker/worktrees/ai-race/v10-f-width-20261213/out/v11-numerical-supervision-history-20261216/source-2272cf6/out/compiled/v11/v11-native-beaaa1a4e23cef3aa4d5426e9393576056c96cfb02b83a4bfb87bf9c473f936f',"--allow-unresolved-holdout"],check=True)
