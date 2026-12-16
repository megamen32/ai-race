from pathlib import Path
import subprocess,json,time,os
ROOT=Path('/home/roomhacker/worktrees/ai-race/v10-f-width-20261213/out/v11-numerical-supervision-heldout-20261217/source-710c6e6')
BASE=Path('/home/roomhacker/worktrees/ai-race/v10-f-width-20261213/out/v11-numerical-supervision-heldout-20261217')
NATIVE='/home/roomhacker/worktrees/ai-race/v10-f-width-20261213/out/v11-numerical-supervision-history-20261216/source-2272cf6/out/compiled/v11/v11-native-beaaa1a4e23cef3aa4d5426e9393576056c96cfb02b83a4bfb87bf9c473f936f'
PYTHON='/home/roomhacker/worktrees/ai-race/v10-f-width-20261213/out/venv-v10-width/bin/python'
env=dict(os.environ,GOMAXPROCS="1",OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1",MKL_NUM_THREADS="1",PYTHONDONTWRITEBYTECODE="1")
st=time.monotonic()
with (BASE/"python-tests.txt").open("w") as log:
 r=subprocess.run([PYTHON,"-m","unittest","discover","-s","tests","-p","test_v11*.py"],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
(BASE/"python-tests.json").write_text(json.dumps(dict(exit_code=r.returncode,seconds=time.monotonic()-st))+"\n")
r.check_returncode()
st=time.monotonic()
with (BASE/"fit-q5.txt").open("w") as log:
 r=subprocess.run([PYTHON,str(ROOT/"scripts/fit_v11_conditional.py"),"--run",str(BASE/"pipeline/iteration-05/conditional"),"--out",str(BASE/"pipeline/iteration-05/conditional/fits"),"--native-bin",NATIVE,"--allow-unresolved-holdout"],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
(BASE/"fit-q5.json").write_text(json.dumps(dict(exit_code=r.returncode,seconds=time.monotonic()-st,scientific_valid=False))+"\n")
r.check_returncode()
