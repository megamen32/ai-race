#!/usr/bin/env python3
"""Development probe of the v11 rollout-decision mode (amendment 2026-12-29).

NOT a scientific result: the solver did not pass the precision gates (G3) and
rollout roots are generative (actual latent snapshot), not a calibrated
posterior. The probe asks one question: do the D/T/H contrasts change when
private decisions are taken by paired rollouts (rollout_decision_v1) instead
of the fitted gain model (conditional_private_value_v1) on the same paths?

Design (defaults): the first --pairs (world, path) pairs over the H6
discovery ("development") worlds, focal width 4 against the protocol's
reference rivals, the reference D/T/H families at --rights-cells, and for every
such cell both policies on the same actual event stream:
  rollout      rollout_decision_v1, future decisions inside rollouts by the
               frozen iteration-20 conditional fit0 policy, its fit0
               continuation at H, sequential stopping K0/z/Kmax. By default,
               only focal-country own decisions and the fitted top two
               candidates are rolled out;
  conditional  the same frozen conditional policy deciding directly.

Nothing runs unless a subcommand is given; nothing here contacts any server.

  plan     write the immutable plan.json into --run-dir (no computation)
  run      run this machine's shard (--shard i/n); every case is saved as
           cases/<id>/{receipt.json,result.json.gz} after it finishes and a
           rerun resumes; --dry-run lists the shard's cases only
  merge    copy verified finished cases from other run folders (shards)
  summary  verify every saved case against the plan and write summary.json

Run folder (self-contained, movable; identities keep relative model paths):
  native/v11-native            binary (+ .build.json receipt if available)
  models/H6-fit0.policy.json.gz         iteration-20 conditional policy
  models/H6-fit0.continuation.json.gz   its fit0 continuation (same PolicyID)
  plan.json, cases/, progress-*.json, summary.json
Model paths are relative in the plan and absolute only on the wire.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'scripts')]
from versions.v11.engine import (NativeEngine, encoded, file_sha256, object_sha256,  # noqa: E402
    strict_json, _atomic_bytes, _atomic_json, _immutable_json, _exclusive_lock)
from run_v11_policy_diagnostics import validate  # noqa: E402

SCHEMA = 'ai-race-v11/rollout-probe'
NS = 'ai-race-v11/rollout-probe-20261229'
SEED = '20261229'
WIDTH = 4
MODES = ('rollout', 'conditional')
SELECTION_RECEIPT_FIELDS = {'FocalOnly': 'focal_only', 'OwnChoicesOnly': 'own_choices_only', 'TopN': 'top_n'}


def nonnegative_int(text):
    n = int(text)
    if n < 0:
        raise argparse.ArgumentTypeError('top-n must be nonnegative (0 means unrestricted)')
    return n


def rollout_selection(args):
    if type(args.top_n) is not int or args.top_n < 0:
        raise ValueError('top-n must be nonnegative (0 means unrestricted)')
    return dict(FocalOnly=args.focal_only, OwnChoicesOnly=args.own_choices_only, TopN=args.top_n)


def selection_id(selection):
    return f"fo{int(selection['FocalOnly'])}oo{int(selection['OwnChoicesOnly'])}tn{selection['TopN']}"


def case_cell(key):
    # The optional selector token is shared by both modes; old saved plans
    # have no token. Keep differently selected cases disjoint in summaries.
    world, _, family, rights, path, *selection = key.split('-')
    return world, family, rights, path, tuple(selection)


def h6_worlds():
    worlds = strict_json((ROOT / 'versions/v11/worlds.json').read_bytes())
    dev = sorted(worlds['populations']['discovery'], key=lambda w: w['id'])
    return [w for w in dev if int(w['parameters']['H']) == 6]


def model_ref(run, rel):
    path = run / rel
    if not path.is_file():
        raise FileNotFoundError(f'model file missing in the run folder: {rel}')
    return dict(Path=str(rel), SHA256=file_sha256(path))


def requests(args, run):
    economic = strict_json((ROOT / 'versions/v11/inputs/economic-input.json').read_bytes())
    protocol = strict_json((ROOT / 'versions/v11/protocol.json').read_bytes())
    policies = protocol['reference_ensemble']['policies']
    rival = dict(power=protocol['dimensions']['reference_power'], rights=protocol['dimensions']['reference_rights'])
    rw = protocol['dimensions']['reference_actors']
    assert rw == [4, 4] and len(policies) == 12
    chosen = [p for p in sorted(policies, key=lambda p: (p['rights_cell'], p['family']))
              if p['family'] in args.families and p['rights_cell'] in args.rights_cells]
    if len(chosen) != len(args.families) * len(args.rights_cells):
        raise ValueError('unknown family or rights cell')
    worlds = h6_worlds()
    if not worlds:
        raise ValueError('no H6 development worlds')
    future = model_ref(run, args.policy)
    continuation = model_ref(run, args.continuation)
    selection = rollout_selection(args)
    selector = selection_id(selection)
    rollout = dict(Kind='rollout_decision_v1', Artifact=dict(Path='', SHA256=''),
                   Rollout=dict(FuturePolicy=dict(Kind='conditional_private_value_v1', Artifact=future),
                                Continuation=continuation, InitialPaths=args.k0, MaxPaths=args.kmax, Z=args.z,
                                MaxValueCalls=args.max_value_calls, **selection))
    direct = dict(Kind='conditional_private_value_v1', Artifact=future)
    out = []
    for k in range(args.pairs):
        w = worlds[k % len(worlds)]
        path = args.path_start + k
        for p in chosen:
            for mode in MODES:
                out.append(dict(Schema='ai-race-v11/evaluated-path/1', Scope='development',
                    CaseID=f"{w['id']}-n{WIDTH}-{p['family']}-r{p['rights_cell']}-p{path:05d}-{selector}-{mode}",
                    WorldID=w['id'], PathID=str(path), Seed=SEED, Namespace=NS,  # same actual stream in both modes
                    Years=60, Widths=[WIDTH, *rw],
                    Policies=[{key: p[key] for key in ('power', 'rights')}, rival, rival],
                    Economic=economic, Parameters=dict(w['parameters'], compensation_cap_fraction=.1),
                    Policy=rollout if mode == 'rollout' else direct,
                    MechanismMask=63, OffTrust=0., LeaderPerfect=False, LeaderPerfectCountry=-1,
                    Audit=False, AmendmentFinalists=[]))
    return out


def case_mode(case_id):
    return case_id.rsplit('-', 1)[1]


def shard_cases(cases, index, count):
    """Disjoint, deterministic shards of whole (world, path) pairs.

    Every pair keeps all its families and both modes on one machine, so a
    finished shard already gives paired D/T/H contrasts on its paths. Pairs
    are dealt round robin in path order; rollout cases cost about the same
    per pair, so shards of equal pair counts take about equal time.
    """
    pairs = sorted({(int(r['PathID']), r['WorldID']) for r in cases})
    mine = {pair for i, pair in enumerate(pairs) if i % count == index}
    return sorted((r for r in cases if (int(r['PathID']), r['WorldID']) in mine),
                  key=lambda r: (case_mode(r['CaseID']) != 'rollout', r['CaseID']))


def wire_request(req, run):
    wire = json.loads(json.dumps(req))
    policy = wire['Policy']
    refs = [policy['Artifact']] if policy['Kind'] != 'rollout_decision_v1' else \
        [policy['Rollout']['FuturePolicy']['Artifact'], policy['Rollout']['Continuation']]
    for ref in refs:
        path = (run / ref['Path']).resolve()
        if file_sha256(path) != ref['SHA256']:
            raise ValueError('model file changed after planning: ' + ref['Path'])
        ref['Path'] = str(path)  # native needs absolute; identity stays portable
    return wire


def check_result(req, wire, result):
    result = validate(wire, result)
    receipt = result.get('rollout_decision')
    if case_mode(req['CaseID']) == 'rollout':
        if not receipt or any(receipt.get(k) is not False for k in ('scientific', 'posterior_calibrated', 'full_solver_benchmark')) \
                or receipt.get('provider_id') != result.get('provider_id'):
            raise ValueError('rollout-decision receipt missing or misclassified')
        for request_key, receipt_key in SELECTION_RECEIPT_FIELDS.items():
            options = req['Policy']['Rollout']
            if request_key in options:
                expected = options[request_key]
                actual = receipt.get(receipt_key)
                if type(actual) is not type(expected) or actual != expected:
                    raise ValueError('rollout-decision receipt selection differs: ' + receipt_key)
    elif receipt is not None:
        raise ValueError('conditional case carries a rollout receipt')
    return result


def run_case(req, native, run, plan_sha, timeout, nice):
    folder = run / 'cases' / req['CaseID']
    folder.mkdir(parents=True, exist_ok=True)
    payload, rec = folder / 'result.json.gz', folder / 'receipt.json'
    ident = dict(plan_sha256=plan_sha, request_sha256=object_sha256(req), native_sha256=native.sha256)
    if rec.exists():
        old = strict_json(rec.read_bytes())
        if any(old.get(k) != v for k, v in ident.items()) or old['gzip_sha256'] != file_sha256(payload):
            raise ValueError('Saved receipt/payload changed: ' + req['CaseID'])
        return old
    if file_sha256(native.path) != native.sha256:
        raise ValueError('Frozen native executable changed')
    t0 = time.monotonic()
    wire = wire_request(req, run)
    pr = subprocess.run([str(native.path), 'run-evaluated-path'], input=encoded(wire), capture_output=True,
                        timeout=timeout, cwd=str(run), env=dict(os.environ, GOMAXPROCS='1'),
                        preexec_fn=(lambda: os.nice(nice)) if nice else None)
    _atomic_bytes(folder / 'stderr.txt', pr.stderr)
    try:
        res = check_result(req, wire, strict_json(pr.stdout))
    except Exception:
        _atomic_bytes(folder / 'invalid-output.bin', pr.stdout)
        raise
    if (pr.returncode == 0) != (res['status'] == 'complete'):
        raise ValueError('exit status contradicts the result')
    _atomic_bytes(payload, gzip.compress(encoded(res), mtime=0))
    r = dict(schema=SCHEMA + '-case/1', **ident, case_id=req['CaseID'], mode=case_mode(req['CaseID']),
             world_id=req['WorldID'], path_id=req['PathID'], family=req['CaseID'].split('-')[2],
             rights_cell=req['CaseID'].split('-')[3], gzip_sha256=file_sha256(payload), status=res['status'],
             failure=res.get('failure'), completed_years=res['completed_years'],
             elapsed_seconds=time.monotonic() - t0, scientific_valid=False)
    if res['status'] == 'complete':
        r['final_gdp'] = res['years'][-1]['gdp']
    if res.get('rollout_decision'):
        d = res['rollout_decision']
        r['rollout'] = {k: d[k] for k in ('decisions', 'trivial_decisions', 'memo_hits', 'candidate_paths', 'baseline_paths',
                                          'total_rollout_paths', 'kmax_decisions', 'mean_k', 'max_k', 'seconds',
                                          'seconds_per_decision', 'seconds_per_rollout_path', 'seconds_per_nominal_rollout_year')}
        r['rollout'].update({k: d[k] for k in SELECTION_RECEIPT_FIELDS.values() if k in d})
    _atomic_json(rec, r)
    return r


def load_plan(run):
    plan = strict_json((run / 'plan.json').read_bytes())
    return plan, object_sha256(plan)


def plan_requests(plan, run):
    economic = strict_json((ROOT / 'versions/v11/inputs/economic-input.json').read_bytes())
    if file_sha256(ROOT / 'versions/v11/inputs/economic-input.json') != plan['economic_input_sha256']:
        raise ValueError('economic input differs from the plan')
    return [dict(r, Economic=economic) for r in plan['requests']]


def cmd_plan(args):
    run = args.run_dir.resolve()
    native = NativeEngine(run / 'native' / 'v11-native')
    cases = requests(args, run)
    try:
        commit = subprocess.run(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        commit = None
    plan = dict(schema=SCHEMA + '-plan/1', native=native.identity, source_commit=commit,
                economic_input_sha256=file_sha256(ROOT / 'versions/v11/inputs/economic-input.json'),
                worlds_sha256=file_sha256(ROOT / 'versions/v11/worlds.json'),
                protocol_sha256=file_sha256(ROOT / 'versions/v11/protocol.json'),
                pairs=args.pairs, path_start=args.path_start, families=list(args.families), rights_cells=list(args.rights_cells),
                width=WIDTH, horizon=6, k0=args.k0, z=args.z, kmax=args.kmax, max_value_calls=args.max_value_calls,
                focal_only=args.focal_only, own_choices_only=args.own_choices_only, top_n=args.top_n,
                policy=args.policy, continuation=args.continuation, namespace=NS, seed=SEED,
                requests=[{k: v for k, v in r.items() if k != 'Economic'} for r in cases],
                scientific_valid=False,
                scope='development probe: rollout_decision_v1 vs conditional_private_value_v1 on the same paths; no scientific claim')
    _immutable_json(run / 'plan.json', plan)
    n = sum(case_mode(r['CaseID']) == 'rollout' for r in cases)
    print(json.dumps(dict(plan_sha256=object_sha256(plan), cases=len(cases), rollout_cases=n, conditional_cases=len(cases) - n)))
    return 0


def parse_shard(text):
    i, n = (int(x) for x in text.split('/'))
    if n < 1 or not 0 <= i < n:
        raise argparse.ArgumentTypeError('shard must be i/n with 0 <= i < n')
    return i, n


def cmd_run(args):
    run = args.run_dir.resolve()
    plan, digest = load_plan(run)
    native = NativeEngine(run / 'native' / 'v11-native')
    if native.sha256 != plan['native']['native_sha256']:
        raise ValueError('native binary differs from the plan')
    index, count = args.shard
    mine = shard_cases(plan_requests(plan, run), index, count)
    if args.dry_run:
        for r in mine:
            print(r['CaseID'])
        return 0
    tag = f'shard-{index}-of-{count}'
    done, failed = [], 0
    with _exclusive_lock(run / f'run-{tag}.lock'):
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            jobs = {pool.submit(run_case, r, native, run, digest, args.timeout, args.nice): r for r in mine}
            for f in as_completed(jobs):
                r = jobs[f]
                try:
                    rec = f.result()
                except Exception as e:
                    rec = dict(case_id=r['CaseID'], status='transport_incomplete', failure=str(e)[:2000])
                    _atomic_json(run / 'cases' / r['CaseID'] / 'transport-failure.json', rec)
                done.append(rec)
                failed += rec['status'] != 'complete'
                _atomic_json(run / f'progress-{tag}.json', dict(status='running', shard=tag, finished=len(done), planned=len(mine),
                    failed=failed, updated_unix=time.time(), scientific_valid=False))
        _atomic_json(run / f'progress-{tag}.json', dict(status='shard_complete', shard=tag, finished=len(done), planned=len(mine),
            failed=failed, scientific_valid=False))
    return 0 if failed == 0 else 1


def verified_receipt(run, req, digest, native_sha):
    folder = run / 'cases' / req['CaseID']
    rec, payload = folder / 'receipt.json', folder / 'result.json.gz'
    if not rec.is_file() or not payload.is_file():
        return None
    old = strict_json(rec.read_bytes())
    if old.get('plan_sha256') != digest or old.get('request_sha256') != object_sha256(req) or \
            old.get('native_sha256') != native_sha or old.get('gzip_sha256') != file_sha256(payload):
        raise ValueError('case does not belong to this plan or changed: ' + req['CaseID'])
    return old


def cmd_merge(args):
    run = args.run_dir.resolve()
    plan, digest = load_plan(run)
    native_sha = plan['native']['native_sha256']
    copied = duplicates = 0
    for other in args.sources:
        other = other.resolve()
        if load_plan(other)[1] != digest:
            raise ValueError(f'{other} has a different plan')
        for req in plan_requests(plan, run):
            theirs = verified_receipt(other, req, digest, native_sha)
            if theirs is None:
                continue
            if verified_receipt(run, req, digest, native_sha) is not None:
                # A case run twice differs only in wall-clock fields; keep ours.
                duplicates += 1
                continue
            target = run / 'cases' / req['CaseID']
            target.mkdir(parents=True, exist_ok=True)
            for name in ('result.json.gz', 'stderr.txt', 'receipt.json'):  # receipt last: it marks completion
                if (other / 'cases' / req['CaseID'] / name).is_file():
                    shutil.copyfile(other / 'cases' / req['CaseID'] / name, target / (name + '.part'))
                    os.replace(target / (name + '.part'), target / name)
            copied += 1
    print(json.dumps(dict(copied=copied, duplicates_kept=duplicates)))
    return 0


def mean_se(values):
    if not values:
        return dict(n=0)
    m = sum(values) / len(values)
    se = math.sqrt(sum((v - m) ** 2 for v in values) / (len(values) * (len(values) - 1))) if len(values) > 1 else None
    return dict(n=len(values), mean=m, standard_error=se)


def cmd_summary(args):
    run = args.run_dir.resolve()
    plan, digest = load_plan(run)
    native_sha = plan['native']['native_sha256']
    receipts, missing = {}, []
    for req in plan_requests(plan, run):
        rec = verified_receipt(run, req, digest, native_sha)
        if rec is None:
            missing.append(req['CaseID'])
        else:
            receipts[req['CaseID']] = rec
    cell = {}
    for cid, rec in receipts.items():
        if rec['status'] == 'complete':
            key = cid.rsplit('-', 1)[0]
            cell.setdefault(key, {})[rec['mode']] = math.log(rec['final_gdp'][0])
    families = plan['families']
    by_mode = {mode: {} for mode in MODES}
    for key, modes in cell.items():
        world, family, rc, path, selection = case_cell(key)
        for mode, value in modes.items():
            by_mode[mode].setdefault((world, rc, path, selection), {})[family] = value
    contrasts = {}
    for mode in MODES:
        for a in families:
            for b in families:
                if a < b:
                    diffs = [v[a] - v[b] for v in by_mode[mode].values() if a in v and b in v]
                    contrasts.setdefault(f'{a}-{b}', {})[mode] = mean_se(diffs)
    for name, modes in contrasts.items():
        a, b = name.split('-')
        both = []
        for k, rolled in by_mode['rollout'].items():
            direct = by_mode['conditional'].get(k, {})
            if all(f in rolled and f in direct for f in (a, b)):
                both.append((rolled[a] - rolled[b]) - (direct[a] - direct[b]))
        modes['rollout_minus_conditional'] = mean_se(both)
    paired = {f: mean_se([m['rollout'] - m['conditional'] for k, m in cell.items() if k.split('-')[2] == f and len(m) == 2]) for f in families}
    rollout = [r['rollout'] for r in receipts.values() if r.get('rollout') and r['status'] == 'complete']
    cost = {}
    if rollout:
        decisions = sum(r['decisions'] for r in rollout)
        cost = dict(paths=len(rollout), decisions=decisions, decisions_per_path=decisions / len(rollout),
                    total_rollout_paths=sum(r['total_rollout_paths'] for r in rollout),
                    mean_k=sum(r['candidate_paths'] for r in rollout) / max(1, decisions),
                    kmax_fraction=sum(r['kmax_decisions'] for r in rollout) / max(1, decisions),
                    rollout_cpu_hours=sum(r['seconds'] for r in rollout) / 3600,
                    elapsed_cpu_hours=sum(receipts[c]['elapsed_seconds'] for c in receipts if receipts[c].get('rollout')) / 3600)
    summary = dict(schema=SCHEMA + '-summary/1', plan_sha256=digest, planned=len(plan['requests']), finished=len(receipts),
                   missing=missing, failed=sorted(c for c, r in receipts.items() if r['status'] != 'complete'),
                   log_final_gdp_focal_contrasts=contrasts, log_final_gdp_rollout_minus_conditional=paired,
                   rollout_cost=cost, scientific_valid=False,
                   scope='development probe; contrasts of log final focal GDP on shared paths; not a scientific estimate')
    _atomic_json(run / 'summary.json', summary)
    print(json.dumps({k: v for k, v in summary.items() if k not in ('missing',)}, indent=1))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command')
    p = sub.add_parser('plan')
    p.add_argument('--run-dir', type=Path, required=True)
    p.add_argument('--pairs', type=int, default=16, help='(world, path) pairs over the H6 development worlds')
    p.add_argument('--path-start', type=int, default=0)
    p.add_argument('--families', nargs='+', default=['D', 'T', 'H'])
    p.add_argument('--rights-cells', nargs='+', type=int, default=[2], help='2 equals the protocol reference rights')
    p.add_argument('--k0', type=int, default=4)
    p.add_argument('--z', type=float, default=2.5)
    p.add_argument('--kmax', type=int, default=256)
    p.add_argument('--focal-only', action=argparse.BooleanOptionalAction, default=True,
                   help='roll out only the focal country decisions')
    p.add_argument('--own-choices-only', action=argparse.BooleanOptionalAction, default=True,
                   help='keep holder votes with the fitted model')
    p.add_argument('--top-n', type=nonnegative_int, default=2,
                   help='roll out only the fitted top N candidates (0: unrestricted)')
    p.add_argument('--max-value-calls', type=int, default=10000000, help='per rollout path')
    p.add_argument('--policy', type=Path, default=Path('models/H6-fit0.policy.json.gz'))
    p.add_argument('--continuation', type=Path, default=Path('models/H6-fit0.continuation.json.gz'))
    r = sub.add_parser('run')
    r.add_argument('--run-dir', type=Path, required=True)
    r.add_argument('--shard', type=parse_shard, default=(0, 1), help='i/n: this machine runs shard i of n')
    r.add_argument('--workers', type=int, default=1)
    r.add_argument('--timeout', type=int, default=14 * 86400, help='seconds per case')
    r.add_argument('--nice', type=int, default=19)
    r.add_argument('--dry-run', action='store_true')
    m = sub.add_parser('merge')
    m.add_argument('--run-dir', type=Path, required=True)
    m.add_argument('sources', type=Path, nargs='+')
    s = sub.add_parser('summary')
    s.add_argument('--run-dir', type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == 'plan':
        args.policy, args.continuation = str(args.policy), str(args.continuation)
        if Path(args.policy).is_absolute() or Path(args.continuation).is_absolute():
            raise SystemExit('model paths must be relative to the run folder')
    return dict(plan=cmd_plan, run=cmd_run, merge=cmd_merge, summary=cmd_summary)[args.command](args)


if __name__ == '__main__':
    raise SystemExit(main())
