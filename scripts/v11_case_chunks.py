#!/usr/bin/env python3
"""Hand v11 conditional-training cases to another machine (e.g. meshcompute).

Every case of a conditional stage is a pure function of its request: the
frozen native executable reads one JSON request on stdin and writes one JSON
result. This tool moves such cases between machines without changing them.

  export     write pending cases of a stage into chunk files (requests with
             the economic input inlined, plus the model files they read and
             their SHA-256);
  run-chunk  run one chunk anywhere the native binary and the model files are
             available (paths can be remapped with --map OLD=NEW); writes one
             result file per case, saved after each case;
  import     verify each result against its request and the plan, then place
             it as cases/<id>/result.json.gz + receipt.json exactly as the
             local runner would. The local runner skips imported cases.

A remapped model path is checked by SHA-256 before use, and the result keeps
the original request identity, so remote work cannot change what is fitted.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from versions.v11.engine import (encoded, file_sha256, object_sha256, strict_json,  # noqa: E402
    _atomic_bytes, _atomic_json)


def model_refs(request):
    refs = [request['Continuation']]
    if request.get('FuturePolicy', {}).get('Artifact'):
        refs.append(request['FuturePolicy']['Artifact'])
    if request.get('AlternativeContinuation'):
        refs.append(request['AlternativeContinuation'])
    return refs


def export(stage, out, size):
    plan = strict_json((stage / 'plan.json').read_bytes())
    economic = strict_json((ROOT / 'versions/v11/inputs/economic-input.json').read_bytes())
    pending = [r for r in plan['requests'] if not (stage / 'cases' / r['CaseID'] / 'receipt.json').exists()]
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for start in range(0, len(pending), size):
        chunk = []
        for request in pending[start:start + size]:
            for ref in model_refs(request):
                files[ref['Path']] = ref['SHA256']
            chunk.append(dict(request, Economic=economic))
        _atomic_json(out / f'chunk-{start // size:05d}.json', dict(
            schema='ai-race-v11/case-chunk/1', plan_sha256=object_sha256(plan),
            native_sha256=plan['native']['native_sha256'], requests=chunk))
    _atomic_json(out / 'manifest.json', dict(schema='ai-race-v11/case-chunks/1', stage=str(stage),
        plan_sha256=object_sha256(plan), native_sha256=plan['native']['native_sha256'],
        pending=len(pending), chunks=(len(pending) + size - 1) // size, model_files=files))
    print(json.dumps(dict(pending=len(pending), chunks=(len(pending) + size - 1) // size)))


def run_chunk(chunk_path, native, out, mapping):
    chunk = strict_json(chunk_path.read_bytes())
    if file_sha256(native) != chunk['native_sha256']:
        raise ValueError('Native executable differs from the frozen one')
    out.mkdir(parents=True, exist_ok=True)
    for request in chunk['requests']:
        dest = out / (request['CaseID'] + '.json.gz')
        if dest.exists():
            continue
        wire = json.loads(json.dumps(request))
        for ref in model_refs(wire):
            for old, new in mapping:
                if ref['Path'].startswith(old):
                    ref['Path'] = new + ref['Path'][len(old):]
            if file_sha256(Path(ref['Path'])) != ref['SHA256']:
                raise ValueError('Model file differs: ' + ref['Path'])
        started = time.monotonic()
        process = subprocess.run([str(native), 'train-conditional-path'], input=encoded(wire),
            capture_output=True, env=dict(os.environ, GOMAXPROCS='1'))
        _atomic_bytes(dest, gzip.compress(json.dumps(dict(stdout=process.stdout.decode(),
            returncode=process.returncode, elapsed_seconds=time.monotonic() - started)).encode(), mtime=0))


def import_results(stage, results):
    from run_v11_conditional_training import validate
    plan = strict_json((stage / 'plan.json').read_bytes()); plan_sha = object_sha256(plan)
    requests = {r['CaseID']: r for r in plan['requests']}
    economic = strict_json((ROOT / 'versions/v11/inputs/economic-input.json').read_bytes())
    placed = 0
    for path in sorted(results.glob('*.json.gz')):
        case = path.name[:-len('.json.gz')]
        folder = stage / 'cases' / case
        if case not in requests or (folder / 'receipt.json').exists():
            continue
        saved = json.loads(gzip.decompress(path.read_bytes()))
        request = dict(requests[case], Economic=economic)
        result = validate(request, strict_json(saved['stdout'].encode()))
        if (saved['returncode'] == 0) != (result['Status'] == 'complete'):
            raise ValueError('Exit status contradicts the result: ' + case)
        folder.mkdir(parents=True, exist_ok=True)
        payload = folder / 'result.json.gz'
        _atomic_bytes(payload, gzip.compress(encoded(result), mtime=0))
        _atomic_json(folder / 'receipt.json', dict(schema='ai-race-v11/conditional-training-case/1',
            plan_sha256=plan_sha, request_sha256=object_sha256(request),
            native_sha256=plan['native']['native_sha256'], gzip_sha256=file_sha256(payload), case_id=case,
            world_id=request['WorldID'], split=request['Split'], width=request['Width'],
            horizon=result['BehavioralHorizon'], iteration=request['Iteration'], status=result['Status'],
            failure=result['Failure'], rows=len(result.get('Rows') or []),
            captured_by_stage=result['CapturedByStage'], elapsed_seconds=saved['elapsed_seconds'],
            scientific_valid=False, executed_elsewhere=True))
        placed += 1
    print(json.dumps(dict(imported=placed)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    e = sub.add_parser('export'); e.add_argument('--stage', type=Path, required=True)
    e.add_argument('--out', type=Path, required=True); e.add_argument('--size', type=int, default=16)
    r = sub.add_parser('run-chunk'); r.add_argument('--chunk', type=Path, required=True)
    r.add_argument('--native-bin', type=Path, required=True); r.add_argument('--out', type=Path, required=True)
    r.add_argument('--map', action='append', default=[], help='OLD_PREFIX=NEW_PREFIX for model paths')
    i = sub.add_parser('import'); i.add_argument('--stage', type=Path, required=True)
    i.add_argument('--results', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == 'export':
        export(args.stage.resolve(), args.out.resolve(), args.size)
    elif args.command == 'run-chunk':
        run_chunk(args.chunk, args.native_bin, args.out, [tuple(m.split('=', 1)) for m in args.map])
    else:
        import_results(args.stage.resolve(), args.results.resolve())
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
