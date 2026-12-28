#!/usr/bin/env python3
"""Checkpointed one-level width search with separate selection/final paths.

This is the width hypothesis preceding empirical F2 and recursive F4. It does
not reinterpret a computational block as a new political level. All filenames,
precision settings and search budgets are part of the resumable protocol.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, replace
from datetime import datetime, timezone
import fcntl
import hashlib
import itertools
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
from versions.v10_width.engine import Config, Evaluator, METRICS, TRACE_FIELDS, source_hashes
from versions.v10_coalition.politics import Rule, catalog, neighbors
from versions.v10.statistics_v10 import (
    make_seed_splits, paired_mean_ci, paired_quantile_ci, kaplan_meier,
)

FAMILIES = ('D', 'T', 'H')
OBJECTIVES = ('gdp', 'race', 'p5', 'catastrophe')
INDEX = {name: index for index, name in enumerate(METRICS)}
REFERENCE = Rule(s=.67, r=.51, te=4)
SEEDS = {key: value[0] for key, value in make_seed_splits(1, 1, 1, master_seed=20261213).items()}
AUTONOMY = {'D': .5, 'T': 0., 'H': .25}


def now():
    return datetime.now(timezone.utc).isoformat()


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    tmp.replace(path)


def save_npz(path, **values):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + '.tmp')
    with tmp.open('wb') as stream:
        np.savez_compressed(stream, **values)
    tmp.replace(path)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def score(raw, objective):
    if objective == 'gdp':
        return raw[..., INDEX['gdp']].mean(axis=1)
    if objective == 'race':
        return raw[..., INDEX['race_win']].mean(axis=1)
    if objective == 'p5':
        return np.quantile(raw[..., INDEX['gdp']], .05, axis=1)
    if objective == 'catastrophe':
        return -raw[..., INDEX['catastrophe']].mean(axis=1)
    raise ValueError(objective)


def rank(raw, ids, objective):
    primary = score(raw, objective)
    scale = max(1., float(np.max(np.abs(primary))))
    key = np.round(primary / (scale * 1e-10))
    # Fixed tie rule, declared before viewing final paths.
    if objective == 'catastrophe':
        tail, mean = score(raw, 'p5'), score(raw, 'gdp')
        return sorted(range(len(ids)), key=lambda i: (-key[i], -tail[i], -mean[i], ids[i]))
    return sorted(range(len(ids)), key=lambda i: (-key[i], ids[i]))


def candidates(rules, per_family, exhaustive=False):
    if exhaustive:
        return list(range(len(rules)))
    result = set()
    for family in FAMILIES:
        group = [i for i, rule in enumerate(rules) if rule.family == family]
        positions = np.linspace(0, len(group) - 1, min(len(group), per_family), dtype=int)
        result.update(group[pos] for pos in positions)
    # Include simple representative mechanisms in every grid cell.
    representatives = (Rule(s=.5, r=.51, te=4), Rule(s=.3, r=0., te=0),
                       Rule(s=.3, purge=True, r=0., te=0),
                       Rule(s=.67, r=.51, te=4, se=.3, tau=2))
    lookup = {rule: i for i, rule in enumerate(rules)}
    result.update(lookup[rule] for rule in representatives)
    return sorted(result)


def autonomy_profiles(ids, rules, mode):
    if mode == 'institutional':
        return np.asarray([[AUTONOMY[rules[i].family], AUTONOMY['D'], AUTONOMY['D']] for i in ids])
    value = {'matched-zero': 0., 'matched-half': .5}[mode]
    return np.full((len(ids), 3), value)


def summarize(raw, years):
    gdp = raw[:, INDEX['gdp']]
    result = dict(mean_gdp=float(gdp.mean()), p5_gdp=float(np.quantile(gdp, .05)),
                  median_gdp=float(np.median(gdp)),
                  win_probability=float(raw[:, INDEX['race_win']].mean()),
                  reach_probability=float((raw[:, INDEX['hit_year']] <= years).mean()))
    for field in ('W', 'catastrophe', 'R_mean', 'capture', 'unreturned', 'turnover',
                  'trust_mean', 'oracle_resource_share', 'autonomous_budget_share',
                  'imitation_steps', 'approximation_used', 'oracle_any_rate'):
        result[field] = float(raw[:, INDEX[field]].mean())
    for field in ('fiscal_error', 'control_sum_error', 'budget_slice_error'):
        result['max_' + field] = float(raw[:, INDEX[field]].max())
    return result


def paired(a, b, objective, family_size):
    if objective == 'p5':
        return paired_quantile_ci(a[:, INDEX['gdp']], b[:, INDEX['gdp']],
                                  q=.05, n_bootstrap=1000, seed=753129)
    field = {'gdp': 'gdp', 'race': 'race_win', 'catastrophe': 'catastrophe'}[objective]
    sign = -1 if objective == 'catastrophe' else 1
    result = paired_mean_ci(sign * a[:, INDEX[field]], sign * b[:, INDEX[field]])
    result['simultaneous'] = paired_mean_ci(sign * a[:, INDEX[field]], sign * b[:, INDEX[field]],
                                           family_size=family_size)
    return result


def lag_summary(trace, field='W_annual'):
    fields = {name: index for index, name in enumerate(TRACE_FIELDS)}
    durations, events = [], []
    for path in trace:
        start, included, finished = 0, False, False
        for t, row in enumerate(path):
            if row[fields['course_change']]:
                if included and not finished:
                    durations.append(t - start)
                    events.append(False)
                start, included, finished = t, True, False
            if included and not finished and row[fields[field]] >= .8 - 1e-10:
                durations.append(t + 1 - start)
                events.append(True)
                finished = True
        if included and not finished:
            durations.append(len(path) - start)
            events.append(False)
    result = kaplan_meier(durations, events, horizon=10) if durations else dict(episodes=0)
    return dict(result, threshold=.8, measured_field=field)


def run_case(out, cfg, *, autonomy_mode, search_paths, validation_paths, final_paths,
             workers, per_family, refinement_rounds, grid_size, batch_size=12,
             trace_paths=16, exhaustive=False):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rules = catalog()
    protocol = dict(config=asdict(cfg), autonomy_mode=autonomy_mode,
                    autonomy_mapping=AUTONOMY, seeds=SEEDS,
                    paths=dict(search=search_paths, validation=validation_paths, final=final_paths),
                    per_family=per_family, exhaustive=exhaustive, refinement_rounds=refinement_rounds,
                    grid_size=grid_size, trace_paths=trace_paths,
                    source_sha256=source_hashes(), runner_sha256=sha(__file__))
    if (out / 'protocol.json').exists():
        if json.loads((out / 'protocol.json').read_text()) != protocol:
            raise ValueError(f'Cannot resume a different protocol/source: {out}')
    atomic(out / 'protocol.json', protocol)
    if (out / 'completed.json').exists():
        return json.loads((out / 'result.json').read_text())
    started = time.monotonic()
    progress = lambda **kwargs: atomic(out / 'progress.json', dict(time=now(), **kwargs))
    proto = Evaluator(cfg, paths=search_paths, seed=SEEDS['search'], workers=workers)
    cache = {}
    checkpoint = out / 'search-checkpoint.npz'
    if checkpoint.exists():
        with np.load(checkpoint) as saved:
            cache.update(zip(saved['ids'].tolist(), saved['raw']))

    def evaluate(ids):
        missing = [i for i in ids if i not in cache]
        for offset in range(0, len(missing), batch_size):
            batch = missing[offset:offset + batch_size]
            progress(stage='search', evaluated=len(cache), pending=len(missing) - offset)
            raw = proto.evaluate([[rules[i], REFERENCE, REFERENCE] for i in batch],
                                 autonomy=autonomy_profiles(batch, rules, autonomy_mode))[:, :, 0, :]
            cache.update(zip(batch, raw))
            saved_ids = sorted(cache)
            save_npz(checkpoint, ids=saved_ids, raw=np.stack([cache[i] for i in saved_ids]))
        return np.stack([cache[i] for i in ids])

    ids = candidates(rules, per_family, exhaustive)
    search_raw = evaluate(ids)
    if not exhaustive:
        for _ in range(refinement_rounds):
            expanded = set(ids)
            for family, objective in itertools.product(FAMILIES, OBJECTIVES):
                group = [i for i in ids if rules[i].family == family]
                raw = np.stack([cache[i] for i in group])
                winner = group[rank(raw, group, objective)[0]]
                expanded.update(neighbors(rules[winner], rules))
            ids = sorted(expanded)
            search_raw = evaluate(ids)
    shortlists, validation_ids = {}, set()
    for family, objective in itertools.product(FAMILIES, OBJECTIVES):
        group = [i for i in ids if rules[i].family == family]
        raw = np.stack([cache[i] for i in group])
        shortlist = [group[pos] for pos in rank(raw, group, objective)[:3]]
        shortlists[(objective, family)] = shortlist
        validation_ids.update(shortlist)
    validation_ids = sorted(validation_ids)
    progress(stage='validation', candidates=len(validation_ids), search_candidates=len(ids))
    evaluator = Evaluator(cfg, paths=validation_paths, seed=SEEDS['validation'], workers=workers)
    val = evaluator.evaluate([[rules[i], REFERENCE, REFERENCE] for i in validation_ids],
                             autonomy=autonomy_profiles(validation_ids, rules, autonomy_mode))[:, :, 0, :]
    validation = dict(zip(validation_ids, val))
    selected = {}
    for objective in OBJECTIVES:
        selected[objective] = {}
        for family in FAMILIES:
            shortlist = shortlists[(objective, family)]
            raw = np.stack([validation[i] for i in shortlist])
            best = shortlist[rank(raw, shortlist, objective)[0]]
            selected[objective][family] = dict(id=best, rule=rules[best].describe(),
                validation_score=float(score(validation[best][None], objective)[0]), shortlist=shortlist)
    selection = dict(selected=selected, selection_frozen=True, seeds=SEEDS,
                     searched=len(ids), catalog=len(rules), search_candidates=ids,
                     validation_candidates=validation_ids,
                     candidate_counts={f: sum(rules[i].family == f for i in ids) for f in FAMILIES},
                     search_kind='full finite catalog' if exhaustive else 'stratified finite starts plus declared refinement',
                     reference=REFERENCE.describe(),
                     objective_context='focal country versus two fixed references; equal initial economies')
    atomic(out / 'selection.json', selection)
    save_npz(out / 'selection-scores.npz', ids=ids, validation_ids=validation_ids,
             search=np.column_stack([score(search_raw, o) for o in OBJECTIVES]),
             validation=np.column_stack([score(val, o) for o in OBJECTIVES]), objectives=OBJECTIVES)
    final_ids = sorted({item['id'] for group in selected.values() for item in group.values()})
    progress(stage='final', candidates=len(final_ids), paths=final_paths)
    final = Evaluator(cfg, paths=final_paths, seed=SEEDS['final'], workers=workers)
    raw = final.evaluate([[rules[i], REFERENCE, REFERENCE] for i in final_ids],
                         autonomy=autonomy_profiles(final_ids, rules, autonomy_mode))
    focal = dict(zip(final_ids, raw[:, :, 0, :]))
    save_npz(out / 'final-paths.npz', ids=final_ids, focal=raw[:, :, 0, :],
             country_means=raw.mean(axis=1), metrics=METRICS, seed=np.uint64(SEEDS['final']))
    results = {}
    for objective in OBJECTIVES:
        rows = {f: dict(**selected[objective][f], **summarize(focal[selected[objective][f]['id']], cfg.years))
                for f in FAMILIES}
        h = focal[selected[objective]['H']['id']]
        comparisons = {f: paired(h, focal[selected[objective][f]['id']], objective, 2 * grid_size)
                       for f in ('D', 'T')}
        results[objective] = dict(regimes=rows, H_minus=comparisons,
            hybrid_wins_pointwise=all(item['lower'] > 0 for item in comparisons.values()),
            interpretation='Statistical intervals only; approximation audit must also pass before a superiority claim')
    if trace_paths:
        progress(stage='trace', paths=trace_paths)
        tracer = Evaluator(cfg, paths=trace_paths, seed=SEEDS['final'], workers=workers)
        for family in FAMILIES:
            rid = selected['gdp'][family]['id']
            _, trace = tracer.evaluate([[rules[rid], REFERENCE, REFERENCE]], trace=True,
                                       autonomy=autonomy_profiles([rid], rules, autonomy_mode))
            save_npz(out / f'trace-{family}.npz', trace=trace[0], fields=TRACE_FIELDS, rule_id=rid)
            results['gdp']['regimes'][family]['turn_lag'] = lag_summary(trace[0, :, :, 0, :])
            results['gdp']['regimes'][family]['turn_readiness_lag'] = lag_summary(trace[0, :, :, 0, :], 'alignment')
    result = dict(case=out.name, config=asdict(cfg), autonomy_mode=autonomy_mode,
                  objectives=results, selection=selection, paths=protocol['paths'],
                  seconds=time.monotonic() - started, final_sha256=sha(out / 'final-paths.npz'),
                  manifest=final.manifest())
    atomic(out / 'result.json', result)
    atomic(out / 'completed.json', dict(status='completed', at=now(), seconds=result['seconds']))
    progress(stage='completed', seconds=result['seconds'])
    return result


def build_grid(base, controls=True):
    rows = []
    for actors, mean, concentration, eta in itertools.product(
        (2, 3, 4, 6, 8, 12, 20), (.2, .5, .8), (2., 20.), (0., .1, .3)):
        cfg = replace(base, actors=actors, trust_mean=mean, trust_concentration=concentration, imitation_eta=eta)
        rows.append((f'n{actors}-p{mean:g}-k{concentration:g}-eta{eta:g}-institutional', cfg, 'institutional'))
    if controls:
        for actors in (2, 3, 4, 6, 8, 12, 20):
            cfg = replace(base, actors=actors, trust_mean=.5, trust_concentration=2., imitation_eta=.1)
            rows.extend((f'n{actors}-{label}', replace(cfg, **change), autonomy) for label, change, autonomy in (
                ('matched-zero', {}, 'matched-zero'), ('matched-half', {}, 'matched-half'),
                ('perfect-leader', dict(leader_perfect=True), 'institutional'),
                ('common-signal', dict(shock_correlation=1.), 'institutional'),
                ('equal-plan-quality', dict(own_plan_quality=1.), 'institutional'),
                ('all-trust', dict(trust_mean=1.), 'institutional'),
                ('no-trust', dict(trust_mean=0.), 'institutional'),
                ('persistent-adoption', dict(adoption_persistence=1.), 'institutional'),
                ('fixed-leader-share', dict(initial_leader_share=.3), 'institutional'),
                ('no-control-selection', dict(selection_rate=0.), 'institutional'),
            ))
    # Balanced priority: central trust case for every width before the full map.
    rows.sort(key=lambda row: (
        0 if row[2] == 'institutional' and row[1].trust_mean == .5
             and row[1].trust_concentration == 2 and row[1].imitation_eta == .1
             and not row[1].leader_perfect and row[1].shock_correlation == 0
             and row[1].own_plan_quality == base.own_plan_quality
             and row[1].initial_leader_share == -1
             and row[1].selection_rate == base.selection_rate
             and row[1].adoption_persistence == 0 else 1,
        row[1].actors, row[0]))
    return rows


def aggregate(out):
    """Select width on validation, never by maximizing independent final paths."""
    results = [json.loads(path.read_text()) for path in sorted((out / 'cases').glob('*/result.json'))]
    groups = {}
    for result in results:
        cfg = dict(result['config'])
        actors = cfg.pop('actors')
        key = json.dumps(dict(config=cfg, autonomy_mode=result['autonomy_mode']), sort_keys=True)
        groups.setdefault(key, []).append((actors, result))
    width_results = []
    for key, rows in groups.items():
        if len(rows) < 2:
            continue
        for objective, family in itertools.product(OBJECTIVES, FAMILIES):
            best_n, best = min(rows, key=lambda pair: (
                -pair[1]['selection']['selected'][objective][family]['validation_score'], pair[0]))
            width_results.append(dict(group=json.loads(key), family=family, objective=objective,
                tested_widths=sorted(n for n, _ in rows), validation_selected_width=best_n,
                interior_of_tested_range=min(n for n, _ in rows) < best_n < max(n for n, _ in rows),
                final=best['objectives'][objective]['regimes'][family],
                claim='best tested validation-selected width; not a proved global/interior optimum'))
    atomic(out / 'width-selection.json', dict(completed_cases=len(results), rows=width_results, updated=now()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--workers', type=int, default=30)
    parser.add_argument('--search-paths', type=int, default=8)
    parser.add_argument('--validation-paths', type=int, default=32)
    parser.add_argument('--final-paths', type=int, default=256)
    parser.add_argument('--trace-paths', type=int, default=16)
    parser.add_argument('--per-family', type=int, default=24)
    parser.add_argument('--refinement-rounds', type=int, default=0)
    parser.add_argument('--shapley-samples', type=int, default=2048)
    parser.add_argument('--coup-orderings', type=int, default=8)
    parser.add_argument('--years', type=int, default=60)
    parser.add_argument('--horizon', type=int, default=12)
    parser.add_argument('--case-limit', type=int)
    parser.add_argument('--skip-controls', action='store_true')
    parser.add_argument('--smoke', action='store_true')
    args = parser.parse_args()
    if min(args.search_paths, args.validation_paths, args.final_paths) < 2:
        parser.error('at least two paths per split required')
    args.out.mkdir(parents=True, exist_ok=True)
    lock = (args.out / 'run.lock').open('w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit('A process already owns this output directory')
    if args.smoke:
        args.search_paths, args.validation_paths, args.final_paths = 2, 4, 8
        args.trace_paths, args.per_family, args.refinement_rounds = 2, 2, 0
        args.years, args.horizon = 8, 3
    cfg = Config(years=args.years, horizon=args.horizon, shapley_samples=args.shapley_samples,
                 coup_orderings=args.coup_orderings)
    cases = build_grid(cfg, controls=not args.skip_controls)
    if args.smoke:
        cases = [row for row in cases if row[1].actors in (2, 8) and '-p0.5-k2-eta0.1-' in row[0]][:2]
    if args.case_limit:
        cases = cases[:args.case_limit]
    git_head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=Path(__file__).resolve().parents[1], text=True).strip()
    manifest = dict(version='v10-width', git_head=git_head, source_sha256=source_hashes(),
        runner_sha256=sha(__file__), args={**vars(args), 'out': str(args.out)}, seeds=SEEDS,
        cases=[dict(id=name, config=asdict(config), autonomy_mode=mode) for name, config, mode in cases],
        physical_depth=1, total_resource_per_country=1., actor_count_includes_leader=True,
        autonomy_mapping=AUTONOMY, controls='matched autonomy; incumbent p=1; common signal; eta=0; equal plan quality',
        independent_selection=True, random_paths='common addressed draws within each comparison',
        inference='Paired final intervals. Approximation error is additional; n selected on validation.',
        scope='Synthetic one-level width extension before six-country empirical F2/F3 and recursive F4',
        python=platform.python_version(), numpy=np.__version__)
    path = args.out / 'manifest.json'
    if path.exists() and json.loads(path.read_text()) != manifest:
        raise ValueError('Run manifest changed; use a different output directory')
    atomic(path, manifest)
    atomic(args.out / 'process.json', dict(pid=os.getpid(), started=now(), host=platform.node(), git_head=git_head))
    started = time.monotonic()
    try:
        for index, (name, config, mode) in enumerate(cases):
            atomic(args.out / 'progress.json', dict(status='running', complete=index, total=len(cases),
                   current=name, updated=now(), elapsed_seconds=time.monotonic() - started))
            print(json.dumps(dict(event='case_start', case=name, position=index + 1, total=len(cases), at=now())), flush=True)
            run_case(args.out / 'cases' / name, config, autonomy_mode=mode,
                search_paths=args.search_paths, validation_paths=args.validation_paths,
                final_paths=args.final_paths, workers=args.workers, per_family=args.per_family,
                refinement_rounds=args.refinement_rounds, grid_size=len(cases), trace_paths=args.trace_paths)
            aggregate(args.out)
            print(json.dumps(dict(event='case_complete', case=name, at=now())), flush=True)
        atomic(args.out / 'progress.json', dict(status='completed', complete=len(cases), total=len(cases),
               updated=now(), elapsed_seconds=time.monotonic() - started))
    except BaseException as exc:
        atomic(args.out / 'failure.json', dict(type=type(exc).__name__, error=str(exc), at=now()))
        raise


if __name__ == '__main__':
    main()
