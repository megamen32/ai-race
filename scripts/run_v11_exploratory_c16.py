#!/usr/bin/env python3
"""Exploratory v11 run on the first 16 confirmation worlds (c000-c015).

NOT a scientific result: the solver did not pass the precision gates (G3).
Fixed reference ensemble (12 D/T/H policies) x focal width {4,20} x paired paths,
iteration-20 learned policy (fit0), out-of-sample worlds. Every case writes an
immutable receipt + gzip result; rerunning the same command resumes. The run
folder is self-contained (models copied, relative paths) so it can be moved.

Layout of the run folder (server-44: /srv/storage/ai-race/runs/v11-exploratory-c16-20261219):
  source/   frozen source copy 845b64c (from feat/v11-native-solver-20261214)
  native/   v11-native binary + build receipt (sha 2538d574...)
  models/   iteration-20 conditional fit0 policies H6/H12/H24
  stage-pXXXXX-YYYYY/  plan.json, progress.json, summary.json, cases/<id>/{receipt.json,result.json.gz}
"""
from __future__ import annotations
import argparse, gzip, json, os, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = Path(os.environ.get('V11_SOURCE', HERE/'source'))
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(SRC/'scripts'))
from versions.v11.engine import (NativeEngine, encoded, file_sha256, object_sha256, strict_json,
    _atomic_bytes, _atomic_json, _immutable_json, _exclusive_lock)
from run_v11_policy_diagnostics import validate

WORLDS = 16; WIDTHS = (4, 20); NS = 'ai-race-v11/exploratory-c16-20261219'


def requests(paths, path_start):
    economic = strict_json((SRC/'versions/v11/inputs/economic-input.json').read_bytes())
    worlds = strict_json((SRC/'versions/v11/worlds.json').read_bytes())
    protocol = strict_json((SRC/'versions/v11/protocol.json').read_bytes())
    policies = protocol['reference_ensemble']['policies']
    rival = dict(power=protocol['dimensions']['reference_power'], rights=protocol['dimensions']['reference_rights'])
    rw = protocol['dimensions']['reference_actors']
    assert rw == [4, 4] and len(policies) == 12
    shas = {h: file_sha256(HERE/f'models/H{h}-fit0.policy.json.gz') for h in (6, 12, 24)}
    conf = sorted(worlds['populations']['confirmation'], key=lambda r: r['id'])[:WORLDS]
    assert [w['id'] for w in conf] == [f'c{i:03d}' for i in range(WORLDS)]
    out = []
    for w in conf:
        h = int(w['parameters']['H'])
        for width in WIDTHS:
            for p in sorted(policies, key=lambda p: (p['rights_cell'], p['family'])):
                for path in range(path_start, path_start+paths):
                    out.append(dict(Schema='ai-race-v11/evaluated-path/1', Scope='development',
                        CaseID=f"{w['id']}-n{width}-{p['family']}-r{p['rights_cell']}-p{path:05d}",
                        WorldID=w['id'], PathID=str(path), Seed='20261219', Namespace=NS,
                        Years=60, Widths=[width, *rw],
                        Policies=[{k: p[k] for k in ('power', 'rights')}, rival, rival],
                        Economic=economic, Parameters=dict(w['parameters'], compensation_cap_fraction=.1),
                        Policy=dict(Kind='conditional_private_value_v1',
                                    Artifact=dict(Path=f'models/H{h}-fit0.policy.json.gz', SHA256=shas[h])),
                        MechanismMask=63, OffTrust=0., LeaderPerfect=False, LeaderPerfectCountry=-1,
                        Audit=False, AmendmentFinalists=[]))
    return out


def run_case(req, native, folder, plan_sha, timeout):
    folder.mkdir(parents=True, exist_ok=True); payload = folder/'result.json.gz'; rec = folder/'receipt.json'
    ident = dict(plan_sha256=plan_sha, request_sha256=object_sha256(req), native_sha256=native.sha256)
    if rec.exists():
        old = strict_json(rec.read_bytes())
        if any(old.get(k) != v for k, v in ident.items()) or old['gzip_sha256'] != file_sha256(payload):
            raise ValueError('Saved receipt/payload changed')
        return old
    t0 = time.monotonic()
    wire = json.loads(json.dumps(req)); art = wire['Policy']['Artifact']
    art['Path'] = str((HERE/art['Path']).resolve())  # native needs absolute; identity stays portable
    pr = subprocess.run([str(native.path), 'run-evaluated-path'], input=encoded(wire), capture_output=True,
                        timeout=timeout, cwd=str(HERE), env=dict(os.environ, GOMAXPROCS='1'))
    _atomic_bytes(folder/'stderr.txt', pr.stderr)
    try: res = validate(wire, strict_json(pr.stdout))
    except Exception:
        _atomic_bytes(folder/'invalid-output.bin', pr.stdout); raise
    _atomic_bytes(payload, gzip.compress(encoded(res), mtime=0))
    r = dict(schema='ai-race-v11/exploratory-case/1', **ident, case_id=req['CaseID'], world_id=req['WorldID'],
             width=req['Widths'][0], family=req['CaseID'].split('-')[2], rights_cell=req['CaseID'].split('-')[3],
             path_id=req['PathID'], gzip_sha256=file_sha256(payload), status=res['status'],
             failure=res.get('failure'), completed_years=res['completed_years'],
             elapsed_seconds=time.monotonic()-t0, scientific_valid=False)
    if res['status'] == 'complete':
        r['final_gdp'] = res['years'][-1]['gdp']
        r['unresolved_iteration_years'] = res['metrics']['unresolved_iteration_years']
    _atomic_json(rec, r); return r


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('--paths', type=int, default=64); a.add_argument('--path-start', type=int, default=0)
    a.add_argument('--workers', type=int, default=56); a.add_argument('--timeout', type=int, default=21600)
    a = a.parse_args(argv)
    native = NativeEngine(HERE/'native'/'v11-native')
    cases = requests(a.paths, a.path_start)
    stage = HERE/f'stage-p{a.path_start:05d}-{a.path_start+a.paths-1:05d}'
    plan = dict(schema='ai-race-v11/exploratory-plan/1', native_sha256=native.sha256,
                source_commit='845b64c68b34aee136b1c1bdaf1c7ba394607810', worlds=WORLDS, widths=list(WIDTHS),
                paths=a.paths, path_start=a.path_start, policy='iteration-20 conditional fit0',
                requests=[{k: v for k, v in r.items() if k != 'Economic'} for r in cases],
                scientific_valid=False,
                scope='exploratory: solver failed precision gates; reference ensemble only, no 142560-rule search')
    stage.mkdir(parents=True, exist_ok=True)
    with _exclusive_lock(stage/'run.lock'):
        _immutable_json(stage/'plan.json', plan); digest = object_sha256(plan); done = []
        with ThreadPoolExecutor(max_workers=a.workers) as pool:
            jobs = {pool.submit(run_case, r, native, stage/'cases'/r['CaseID'], digest, a.timeout): r for r in cases}
            for f in as_completed(jobs):
                r = jobs[f]
                try: rec = f.result()
                except Exception as e:
                    rec = dict(case_id=r['CaseID'], status='transport_incomplete', failure=str(e)[:2000])
                    _atomic_json(stage/'cases'/r['CaseID']/'transport-failure.json', rec)
                done.append(rec)
                if len(done) % 20 == 0 or len(done) == len(cases):
                    _atomic_json(stage/'progress.json', dict(status='running', finished=len(done), planned=len(cases),
                        failed=sum(x['status'] != 'complete' for x in done), updated_unix=time.time(), scientific_valid=False))
        _atomic_json(stage/'summary.json', dict(schema='ai-race-v11/exploratory-summary/1', plan_sha256=digest,
            planned=len(cases), finished=len(done), failed=sum(x['status'] != 'complete' for x in done),
            receipts=sorted(done, key=lambda x: x['case_id']), scientific_valid=False))
        _atomic_json(stage/'progress.json', dict(status='stage_complete', planned=len(cases), finished=len(done),
            failed=sum(x['status'] != 'complete' for x in done), scientific_valid=False))
    return 0


if __name__ == '__main__': raise SystemExit(main())
