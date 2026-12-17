#!/usr/bin/env python3
"""Switch only the three named numerical services at a verified fit boundary.

This process does no inference or agent work. The currently running source is
left intact until its entire continuation denominator and fitted model set are
published. The successor source, executable and unit files are hash-bound.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
from versions.v11.engine import file_sha256, strict_json, _atomic_json, _exclusive_lock
from run_v11_numeric_pipeline import completed_stage

UNITS = ('ai-race-v11-numeric-pipeline.service',
         'ai-race-v11-policy-diagnostics.service',
         'ai-race-v11-checkpoint-audits.service')


def validate_plan(plan, unit_root=Path('/etc/systemd/system')):
    if (plan.get('schema') != 'ai-race-v11/numerical-stage-handoff/1'
            or plan.get('llm_workers') != 0 or plan.get('scientific_valid') is not False
            or set(plan.get('units',{})) != set(UNITS)):
        raise ValueError('Only the complete named numerical service handoff is allowed')
    for path,sha in plan['bound_files'].items():
        if file_sha256(Path(path)) != sha:
            raise ValueError('A source-bound handoff input changed: '+path)
    for unit,item in plan['units'].items():
        current = file_sha256(unit_root/unit)
        if current not in (item['old_sha256'],item['new_sha256']):
            raise ValueError('The live service changed since handoff preparation: '+unit)
        candidate = Path(item['candidate'])
        if file_sha256(candidate) != item['new_sha256']:
            raise ValueError('The prepared successor service changed: '+unit)
        content = candidate.read_text()
        if ('User=roomhacker\n' not in content
                or 'WorkingDirectory='+plan['successor_source']+'\n' not in content
                or plan['successor_native'] not in content):
            raise ValueError('Successor service lost its frozen source/native binding')



def write_owner_status(path, value):
    _atomic_json(path, value)
    # The handoff needs root for systemd, but progress belongs to the project
    # owner and must remain readable by ordinary calculation/status commands.
    owner = path.parent.stat()
    os.chown(path, owner.st_uid, owner.st_gid)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--plan',type=Path,required=True)
    p.add_argument('--dry-run',action='store_true')
    a=p.parse_args(argv);plan_path=a.plan.resolve();folder=plan_path.parent
    plan=strict_json(plan_path.read_bytes());validate_plan(plan)
    if a.dry_run:
        print(json.dumps(dict(status='handoff_plan_verified',target=plan['wait_for_stage'],
            llm_workers=0,scientific_valid=False)))
        return 0
    if os.geteuid()!=0:
        raise PermissionError('Changing these project service units requires root')
    with _exclusive_lock(folder/'handoff.lock'):
        receipt_path=folder/'handoff-receipt.json'
        if receipt_path.exists():
            old=strict_json(receipt_path.read_bytes())
            if old['plan_sha256']!=file_sha256(plan_path):
                raise ValueError('Completed handoff receipt belongs to a different plan')
            return 0
        progress=folder/'handoff-progress.json'
        while True:
            receipt=completed_stage(Path(plan['wait_for_stage']),'continuation')
            if receipt is not None:
                break
            write_owner_status(progress,dict(status='waiting_for_complete_continuation_fit',
                stage=plan['wait_for_stage'],updated_unix=time.time(),
                llm_workers=0,scientific_valid=False))
            time.sleep(20)
        validate_plan(plan)
        write_owner_status(progress,dict(status='switching_verified_stage_boundary',
            prior_stage=receipt,updated_unix=time.time(),llm_workers=0,scientific_valid=False))
        subprocess.run(['systemctl','stop',*UNITS],check=True,timeout=100)
        for unit,item in plan['units'].items():
            target=Path('/etc/systemd/system')/unit
            temporary=target.with_name(target.name+'.ai-race-handoff-tmp')
            temporary.write_bytes(Path(item['candidate']).read_bytes())
            temporary.chmod(0o644)
            temporary.replace(target)
        subprocess.run(['systemctl','daemon-reload'],check=True,timeout=30)
        subprocess.run(['systemctl','enable',*UNITS],check=True,timeout=30)
        subprocess.run(['systemctl','start',*UNITS],check=True,timeout=30)
        observations={}
        for unit in UNITS:
            observations[unit]=subprocess.check_output(['systemctl','show',unit,
                '--property=ActiveState,SubState,MainPID,FragmentPath'],text=True,timeout=20)
            if 'ActiveState=active\n' not in observations[unit]:
                raise RuntimeError('Successor service did not activate: '+unit)
        result=dict(schema='ai-race-v11/numerical-stage-handoff-receipt/1',
            status='successor_services_activated',plan_sha256=file_sha256(plan_path),
            prior_stage=receipt,units=observations,updated_unix=time.time(),
            llm_workers=0,scientific_valid=False)
        write_owner_status(receipt_path,result)
        write_owner_status(progress,result)
        print(json.dumps(result,sort_keys=True))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
