#!/usr/bin/env python3
"""Read the actual active child progress; no model, restart or write operation."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import time

UNIT='ai-race-v11-numeric-pipeline.service'


def active_run():
    unit=Path('/etc/systemd/system')/UNIT
    lines=[line for line in unit.read_text().splitlines() if line.startswith('ExecStart=')]
    if len(lines)!=1:
        raise ValueError('One explicit numerical service command required')
    command=shlex.split(lines[0].split('=',1)[1])
    return Path(command[command.index('--out')+1])


def snapshot(run):
    now=time.time();run=Path(run).resolve();parent=run/'progress.json'
    state=json.loads(parent.read_bytes())
    child=Path(state['current_directory']) if state.get('current_directory') else None
    result=dict(run=str(run),scope='development',scientific_valid=False,llm_workers=0,
        status=state['status'],iteration=state.get('iteration'),stage=state.get('current_stage'),
        parent_status_age_seconds=round(now-parent.stat().st_mtime,1))
    if child is not None and (child/'progress.json').exists():
        path=child/'progress.json';progress=json.loads(path.read_bytes())
        result['child_progress']={k:progress.get(k) for k in ('status','finished','planned','failed')}
        result['last_completed_case_age_seconds']=round(now-path.stat().st_mtime,1)
        summary_path=child/'summary.json'
        summary=json.loads(summary_path.read_bytes()) if summary_path.exists() else None
        if summary is not None and (summary.get('failed',0) or summary.get('status')=='training_failed'):
            result['substage']='failed_trajectories'
        elif summary is not None:
            result['substage']='fitting'
        else:
            result['substage']='trajectories'
        result['fitted_artifacts_written']=len(list((child/'fits').glob('H*.json.gz')))
    status=subprocess.run(['systemctl','show',UNIT,'--property=ActiveState,SubState,MainPID,MemoryCurrent,NRestarts'],capture_output=True,text=True)
    result['service']={k:v for line in status.stdout.splitlines() if '=' in line for k,v in [line.split('=',1)]}
    # A recent file alone is not evidence that the worker is still running.
    result['service_active']=status.returncode==0 and result['service'].get('ActiveState')=='active'
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',type=Path)
    p.add_argument('--watch',type=int,default=0,help='Refresh every N seconds; minimum5')
    a=p.parse_args()
    if a.watch and a.watch<5:p.error('--watch must be at least5 seconds')
    while True:
        run=a.run if a.run else active_run()
        print(json.dumps(snapshot(run),ensure_ascii=False,sort_keys=True),flush=True)
        if not a.watch:break
        time.sleep(a.watch)


if __name__=='__main__':main()
