#!/usr/bin/env python3
"""Independent, fixed-budget GDP confirmation of frozen width-study policies.

No search or selection uses these outcomes. The pilot supplies GDP rules and
validation-selected widths. Every planned contrast is frozen before evaluation.
The optional refinement compares the same new path prefix at higher numerical
budgets; it is a finite sensitivity check, not a bound on the exact large game.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, replace
from datetime import datetime, timezone
import csv
import fcntl
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np
import scipy
from versions.v10_width.engine import Config, Evaluator, METRICS, source_hashes
from versions.v10_coalition.politics import Rule, catalog
from versions.v10.statistics_v10 import paired_mean_ci

WIDTHS = (2, 3, 4, 6, 8, 12, 20)
COHORTS = ('baseline', 'no_imitation', 'matched_zero', 'matched_half', 'fixed_leader_share')
FAMILIES = ('D', 'T', 'H')
PERFECT = 'perfect_leader_T'
GDP = METRICS.index('gdp')
SEED = int.from_bytes(hashlib.sha256(b'ai-race-width-gdp-confirmation-20261213-v1').digest()[:8], 'little')
AUTONOMY = {'D': .5, 'T': 0., 'H': .25}


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def object_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text())


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    temporary.replace(path)


def immutable_json(path, value):
    path = Path(path)
    if path.exists():
        if read_json(path) != value:
            raise ValueError(f'Protocol/source changed; use a different output directory: {path}')
    else:
        atomic(path, value)


def save_npz(path, **values):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + '.tmp')
    with temporary.open('wb') as stream:
        np.savez_compressed(stream, **values)
    temporary.replace(path)


def case_key(cohort, width):
    return f'{cohort}-n{width}'


def source_case_name(cohort, width):
    suffix = {
        'baseline': 'p0.5-k2-eta0.1-institutional',
        'no_imitation': 'p0.5-k2-eta0-institutional',
        'matched_zero': 'matched-zero',
        'matched_half': 'matched-half',
        'fixed_leader_share': 'fixed-leader-share',
    }[cohort]
    return f'n{width}-{suffix}'


def rule_from_description(description):
    values = dict(description)
    expected_family = values.pop('family', None)
    rule = Rule(**values)
    if expected_family is not None and rule.family != expected_family:
        raise ValueError('Frozen rule family does not match its parameters')
    return rule


def planned_comparisons(cases, selections):
    """The complete family, including uncomputed cases, fixes multiplicity."""
    groups = {}
    for case in cases:
        groups.setdefault(case['cohort'], {})[case['width']] = case
    result = []

    def add(kind, cohort, left, lf, right, rf):
        result.append(dict(
            comparison_id=f'{kind}:{cohort}:{left["key"]}/{lf}:{right["key"]}/{rf}',
            kind=kind, cohort=cohort,
            left_case=left['key'], left_family=lf, left_width=left['width'],
            right_case=right['key'], right_family=rf, right_width=right['width']))

    for cohort, by_width in groups.items():
        families = ('T',) if cohort == PERFECT else FAMILIES
        for family in families:
            for low, high in itertools.combinations(sorted(by_width), 2):
                add('within_class_width', cohort, by_width[low], family, by_width[high], family)
        if cohort != PERFECT:
            pairs = (('D', 'T'), ('H', 'D'), ('H', 'T'))
            for case in by_width.values():
                for left, right in pairs:
                    add('same_width_regime', cohort, case, left, case, right)
            for left, right in pairs:
                add('selected_width_regime', cohort,
                    by_width[selections[cohort][left]['width']], left,
                    by_width[selections[cohort][right]['width']], right)
    if PERFECT in groups:
        baseline, perfect = groups['baseline'], groups[PERFECT]
        for width, case in perfect.items():
            for family in ('D', 'H'):
                add('perfect_same_width', PERFECT, case, 'T', baseline[width], family)
        for family in ('D', 'H'):
            add('perfect_selected_width', PERFECT,
                perfect[selections[PERFECT]['T']['width']], 'T',
                baseline[selections['baseline'][family]['width']], family)
    if len({item['comparison_id'] for item in result}) != len(result):
        raise AssertionError('Duplicate comparison identity')
    return result


def freeze_panel(source, *, widths=WIDTHS, cohorts=COHORTS, include_perfect=True,
                 paths=1024, seed=SEED, audit_paths=128, shapley_samples=8192,
                 coup_orderings=32, alpha=.05):
    """Read selection/protocol files only, never pilot final outcomes."""
    source = Path(source).resolve()
    if paths < 2 or not 2 <= audit_paths <= paths:
        raise ValueError('Require 2 <= audit_paths <= fixed final paths')
    if not 0 <= seed < 2**64 or not 0 < alpha < 1:
        raise ValueError('Invalid confirmation seed or alpha')
    if (not widths or len(set(widths)) != len(widths)
        or any(width not in WIDTHS for width in widths)):
        raise ValueError('Widths must be a nonempty unique subset of the planned grid')
    if (not cohorts or len(set(cohorts)) != len(cohorts)
        or any(cohort not in COHORTS for cohort in cohorts)):
        raise ValueError('Cohorts must be a nonempty unique predefined subset')
    if include_perfect and 'baseline' not in cohorts:
        raise ValueError('The focal-perfect intervention requires the baseline cohort')
    rules = catalog()
    cases, source_files, pilot_seeds = [], {}, set()
    for cohort in cohorts:
        for width in sorted(widths):
            name = source_case_name(cohort, width)
            directory = source / 'cases' / name
            protocol = read_json(directory / 'protocol.json')
            selection = read_json(directory / 'selection.json')
            complete = read_json(directory / 'completed.json')
            if not selection.get('selection_frozen') or complete.get('status') != 'completed':
                raise ValueError(f'Pilot selection is not frozen and complete: {name}')
            for file in ('protocol.json', 'selection.json', 'completed.json'):
                source_files[str(Path('cases') / name / file)] = digest(directory / file)
            pilot_seeds.update(int(value) for value in protocol['seeds'].values())
            config = asdict(Config(**protocol['config']))
            expected_eta = 0. if cohort == 'no_imitation' else .1
            expected_autonomy = {'matched_zero': 'matched-zero', 'matched_half': 'matched-half'}.get(cohort, 'institutional')
            expected_share = .3 if cohort == 'fixed_leader_share' else -1.
            if (config['actors'] != width or config['trust_mean'] != .5
                or config['trust_concentration'] != 2. or config['imitation_eta'] != expected_eta
                or config['leader_perfect'] or config['initial_leader_share'] != expected_share
                or protocol['autonomy_mode'] != expected_autonomy):
                raise ValueError(f'Pilot case does not match declared cohort: {name}')
            selected = {}
            for family in FAMILIES:
                item = selection['selected']['gdp'][family]
                rule = rule_from_description(item['rule'])
                rid = item['id']
                if (not isinstance(rid, int) or not 0 <= rid < len(rules)
                    or rules[rid] != rule or rule.family != family
                    or not math.isfinite(item['validation_score'])):
                    raise ValueError(f'Frozen catalog identity/score mismatch: {name}/{family}')
                selected[family] = dict(id=rid, rule=rule.describe(),
                    validation_score=float(item['validation_score']))
            reference = rule_from_description(selection['reference'])
            cases.append(dict(key=case_key(cohort, width), cohort=cohort, width=width,
                source_case=name, config=config, autonomy_mode=expected_autonomy,
                families=selected, reference=reference.describe(),
                selection_source_sha256=digest(directory / 'selection.json'),
                pilot_source_sha256=protocol.get('source_sha256', {})))
    if seed in pilot_seeds:
        raise ValueError('Confirmation seed overlaps a pilot search/validation/final seed')
    if (source / 'manifest.json').exists():
        source_files['manifest.json'] = digest(source / 'manifest.json')
    selections = {}
    for cohort in cohorts:
        rows = [case for case in cases if case['cohort'] == cohort]
        selections[cohort] = {}
        for family in FAMILIES:
            best = min(rows, key=lambda case: (-case['families'][family]['validation_score'], case['width']))
            selections[cohort][family] = dict(width=best['width'],
                rule_id=best['families'][family]['id'],
                basis='pilot validation GDP; fixed before confirmation outcomes')
    if include_perfect:
        for case in list(cases):
            if case['cohort'] != 'baseline':
                continue
            config = asdict(replace(Config(**case['config']), leader_perfect=True,
                                    leader_perfect_country=0))
            cases.append(dict(**{k: v for k, v in case.items() if k not in ('key', 'cohort', 'config', 'families')},
                key=case_key(PERFECT, case['width']), cohort=PERFECT,
                config=config, families={'T': case['families']['T']}))
        selections[PERFECT] = {'T': dict(selections['baseline']['T'],
            basis='inherited baseline T validation-selected width; perfect T was not reoptimized')}
    comparisons = planned_comparisons(cases, selections)
    if not comparisons:
        raise ValueError('Panel must contain at least one primary comparison')
    for case in cases:
        cfg = Config(**case['config'])
        if case['width'] > cfg.exact_limit and (shapley_samples < cfg.shapley_samples
                                               or coup_orderings < cfg.coup_orderings):
            raise ValueError('Refinement budgets must not be smaller than the frozen base budgets')
        replace(cfg, shapley_samples=shapley_samples, coup_orderings=coup_orderings)
    return dict(schema='v10-width-gdp-confirmation/1', source=str(source),
        source_files_sha256=source_files, cases=cases, selected_widths=selections,
        comparisons=comparisons, primary_family_size=len(comparisons),
        paths=paths, seed=int(seed), pilot_seeds=sorted(pilot_seeds),
        primary_objective='mean final GDP', alpha=alpha,
        alpha_effect=alpha/2, alpha_refinement=alpha/2,
        audit=dict(paths=audit_paths, seed=int(seed), shapley_samples=shapley_samples,
                   coup_orderings=coup_orderings, scope='finite joint refinement on the same confirmation prefix'),
        physical_depth=1, selection='No reoptimization or reselection on confirmation outcomes',
        fixed_budget=True, stopping='Run all declared cases at fixed N; never stop on significance',
        precision_design='Default N=1024 was chosen from pilot paired variances to target roughly 2.5% GDP half-widths. The actual fixed N is recorded in paths; precision is not guaranteed.',
        limitations=[
            'Policies are frozen best-found pilot GDP candidates, not global class optima.',
            'Width changes all three political nodes; the two reference rules stay fixed.',
            'Only the focal incumbent receives the perfect-trust intervention; its T rule and width selection come from baseline.',
            'GDP Student intervals are approximate; finite numerical refinement is not a rigorous exact-game error bound.',
            'Secondary metrics and tails are descriptive; no zero-event certainty or secondary superiority claims.',
        ])


def runtime_provenance():
    hashes = source_hashes()
    for path in ('versions/v10/statistics_v10.py', 'versions/v10_coalition/engine.py',
                 'scripts/confirm_v10_width.py'):
        hashes[path] = digest(ROOT / path)
    compiler = os.environ.get('CXX', 'g++')
    compiler_version = subprocess.check_output([compiler, '--version'], text=True).strip()
    revision = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True, capture_output=True)
    return dict(source_sha256=hashes, git_head=revision.stdout.strip() if revision.returncode == 0 else None,
        python=platform.python_version(), numpy=np.__version__, scipy=scipy.__version__,
        compiler=compiler, compiler_version=compiler_version,
        compiler_flags=['-O3', '-std=c++17', '-fPIC', '-shared', '-ffp-contract=off', '-fopenmp'])


def freeze_runtime(manifest, runtime, existing=None):
    """A docs-only commit may change HEAD without changing the saved experiment."""
    result = dict(manifest, runtime=runtime)
    if existing is not None:
        original = existing['runtime']
        if ({key: value for key, value in original.items() if key != 'git_head'}
            != {key: value for key, value in runtime.items() if key != 'git_head'}):
            raise ValueError('Executable/reporting sources or runtime changed; use a different output directory')
        # Retain the original receipt and its digest; the current HEAD is
        # recorded in process.json for this invocation.
        result['runtime'] = original
    return result


def autonomy_profiles(case, families):
    mode = case['autonomy_mode']
    if mode == 'institutional':
        return np.asarray([[AUTONOMY[family], .5, .5] for family in families])
    value = {'matched-zero': 0., 'matched-half': .5}[mode]
    return np.full((len(families), 3), value)


def descriptive(raw, years):
    index = {name: i for i, name in enumerate(METRICS)}
    values = dict(mean_gdp=float(raw[:, GDP].mean()),
                  p5_gdp=float(np.quantile(raw[:, GDP], .05)),
                  reach_probability=float((raw[:, index['hit_year']] <= years).mean()))
    for name in ('W', 'race_win', 'catastrophe', 'trust_mean', 'oracle_resource_share',
                 'autonomous_budget_share', 'imitation_steps', 'oracle_any_rate'):
        values[name] = float(raw[:, index[name]].mean())
    values['secondary_inference'] = 'descriptive only; zero observed events do not imply zero probability'
    return values


def verify_completed(directory, expected_protocol=None):
    directory = Path(directory)
    complete_path = directory / 'completed.json'
    if not complete_path.exists():
        return False
    complete = read_json(complete_path)
    if complete.get('status') != 'completed':
        raise ValueError(f'Invalid completion receipt: {directory}')
    if expected_protocol is not None and read_json(directory / 'protocol.json') != expected_protocol:
        raise ValueError(f'Case protocol mismatch: {directory}')
    for name, expected in complete['files_sha256'].items():
        if not (directory / name).is_file() or digest(directory / name) != expected:
            raise ValueError(f'Completed artifact checksum mismatch: {directory / name}')
    required = {'protocol.json', 'final-paths.npz', 'result.json'}
    if not required.issubset(complete['files_sha256']):
        raise ValueError(f'Incomplete artifact receipt: {directory}')
    return True


def run_case(out, manifest, case, *, workers=32, refinement=False):
    root = Path(out) / ('audit' if refinement else 'cases') / case['key']
    root.mkdir(parents=True, exist_ok=True)
    config = Config(**case['config'])
    paths = manifest['paths']
    if refinement:
        config = replace(config, shapley_samples=manifest['audit']['shapley_samples'],
                         coup_orderings=manifest['audit']['coup_orderings'])
        paths = manifest['audit']['paths']
    families = [family for family in FAMILIES if family in case['families']]
    protocol = dict(manifest_sha256=object_digest(manifest), case=case, config=asdict(config),
                    paths=paths, seed=manifest['seed'], metrics=list(METRICS), refinement=refinement)
    immutable_json(root / 'protocol.json', protocol)
    if verify_completed(root, protocol):
        return
    started = time.monotonic()
    print(json.dumps(dict(event='case_start', case=case['key'], refinement=refinement, paths=paths, time=now())), flush=True)
    evaluator = Evaluator(config, paths=paths, seed=manifest['seed'], workers=workers)
    reference = rule_from_description(case['reference'])
    profiles = [[rule_from_description(case['families'][family]['rule']), reference, reference] for family in families]
    raw = evaluator.evaluate(profiles, autonomy=autonomy_profiles(case, families))
    focal = raw[:, :, 0, :]
    save_npz(root / 'final-paths.npz', focal=focal, families=np.asarray(families),
        ids=np.asarray([case['families'][family]['id'] for family in families]),
        metrics=np.asarray(METRICS), seed=np.uint64(manifest['seed']),
        path_indices=np.arange(paths), country_means=raw.mean(axis=1))
    result = dict(case=case['key'], cohort=case['cohort'], width=case['width'],
        paths=paths, seed=manifest['seed'], refinement=refinement,
        families={family: dict(rule_id=case['families'][family]['id'],
                    rule=case['families'][family]['rule'], **descriptive(focal[i], config.years))
                  for i, family in enumerate(families)},
        seconds=time.monotonic()-started, workers=workers,
        evaluator=evaluator.manifest(), executable_sha256=digest(evaluator.lib._name))
    atomic(root / 'result.json', result)
    atomic(root / 'completed.json', dict(status='completed', at=now(),
        files_sha256={name: digest(root / name) for name in ('protocol.json', 'final-paths.npz', 'result.json')}))
    print(json.dumps(dict(event='case_complete', case=case['key'], refinement=refinement,
                          seconds=result['seconds'], time=now())), flush=True)


def load_cases(out, manifest, *, refinement=False):
    arrays, summaries = {}, []
    for case in manifest['cases']:
        directory = Path(out) / ('audit' if refinement else 'cases') / case['key']
        if not verify_completed(directory):
            continue
        protocol = read_json(directory / 'protocol.json')
        if (protocol['manifest_sha256'] != object_digest(manifest)
            or protocol['case'] != case or protocol['refinement'] != refinement):
            raise ValueError(f'Completed result belongs to a different plan: {directory}')
        expected_paths = manifest['audit']['paths'] if refinement else manifest['paths']
        with np.load(directory / 'final-paths.npz', allow_pickle=False) as data:
            expected_families = [family for family in FAMILIES if family in case['families']]
            expected_ids = [case['families'][family]['id'] for family in expected_families]
            if (int(data['seed']) != manifest['seed'] or tuple(data['metrics']) != tuple(METRICS)
                or data['focal'].shape != (len(expected_families), expected_paths, len(METRICS))
                or data['families'].tolist() != expected_families or data['ids'].tolist() != expected_ids
                or not np.array_equal(data['path_indices'], np.arange(expected_paths))):
                raise ValueError(f'Unmatched path identities or metric ABI: {directory}')
            if not np.isfinite(data['focal']).all():
                raise ValueError(f'Nonfinite completed paths: {directory}')
            for family, rid, raw in zip(data['families'].tolist(), data['ids'].tolist(), data['focal']):
                if family not in case['families'] or rid != case['families'][family]['id']:
                    raise ValueError(f'Wrong frozen finalist: {directory}')
                arrays[(case['key'], family)] = raw.copy()
        summaries.append(read_json(directory / 'result.json'))
    return arrays, summaries


def comparison_rows(manifest, arrays, refined=None):
    refined = {} if refined is None else refined
    cases = {case['key']: case for case in manifest['cases']}
    result = []
    for comparison in manifest['comparisons']:
        left = (comparison['left_case'], comparison['left_family'])
        right = (comparison['right_case'], comparison['right_family'])
        if left not in arrays or right not in arrays:
            continue
        a, b = arrays[left][:, GDP], arrays[right][:, GDP]
        ci = paired_mean_ci(a, b, confidence=1-manifest['alpha_effect'],
                            family_size=manifest['primary_family_size'])
        row = dict(comparison, **ci,
            statistical_status='left_higher' if ci['lower'] > 0 else ('right_higher' if ci['upper'] < 0 else 'not_separated'),
            numerical_scope='refinement_missing', finite_refinement_robust=False,
            refinement_error_lower=None, refinement_error_upper=None,
            refinement_error_abs_bound=None, refinement_paths=0)
        exact_left = cases[left[0]]['width'] <= cases[left[0]]['config']['exact_limit']
        exact_right = cases[right[0]]['width'] <= cases[right[0]]['config']['exact_limit']
        if exact_left and exact_right:
            row.update(numerical_scope='exact_small_node_primitives',
                       finite_refinement_robust=row['statistical_status'] != 'not_separated')
        elif (exact_left or left in refined) and (exact_right or right in refined):
            count = manifest['audit']['paths']
            high_a = a[:count] if exact_left else refined[left][:, GDP]
            high_b = b[:count] if exact_right else refined[right][:, GDP]
            low_difference = a[:count] - b[:count]
            high_difference = high_a - high_b
            error = paired_mean_ci(high_difference, low_difference,
                confidence=1-manifest['alpha_refinement'], family_size=manifest['primary_family_size'])
            bound = max(abs(error['lower']), abs(error['upper']))
            degenerate = error['stderr'] == 0.
            row.update(numerical_scope='finite_joint_refinement_degenerate' if degenerate else 'finite_joint_refinement_only',
                refinement_error_lower=error['lower'], refinement_error_upper=error['upper'],
                refinement_error_abs_bound=bound, refinement_paths=count,
                refinement_low_contrast=float(low_difference.mean()),
                refinement_high_contrast=float(high_difference.mean()),
                refinement_degenerate=degenerate,
                finite_refinement_robust=(not degenerate) and (ci['lower'] > bound or ci['upper'] < -bound))
        result.append(row)
    return result


def width_confidence_sets(manifest, rows, available_cases):
    output = []
    for cohort, selections in manifest['selected_widths'].items():
        widths = sorted(case['width'] for case in manifest['cases'] if case['cohort'] == cohort)
        complete = all(case_key(cohort, width) in available_cases for width in widths)
        for family, selection in selections.items():
            statistical, finite = set(widths), set(widths)
            for row in rows:
                if (row['kind'] != 'within_class_width' or row['cohort'] != cohort
                    or row['left_family'] != family):
                    continue
                loser = row['right_width'] if row['lower'] > 0 else (row['left_width'] if row['upper'] < 0 else None)
                if loser is not None:
                    statistical.discard(loser)
                    if row['finite_refinement_robust']:
                        finite.discard(loser)
            output.append(dict(cohort=cohort, family=family, tested_widths=widths,
                validation_selected_width=selection['width'], selection_basis=selection['basis'],
                statistical_set=sorted(statistical), finite_refinement_supported_set=sorted(finite),
                complete=complete,
                interpretation='Not significantly dominated on the tested grid; conditional on frozen policies/solver. No global optimum certification.'))
    return output


def report(out, manifest):
    arrays, summaries = load_cases(out, manifest)
    refined, audit_summaries = load_cases(out, manifest, refinement=True)
    rows = comparison_rows(manifest, arrays, refined)
    available = {item['case'] for item in summaries}
    result = dict(schema='v10-width-gdp-confirmation-summary/1', updated=now(),
        status='completed' if len(summaries) == len(manifest['cases']) else 'partial',
        completed_cases=len(summaries), planned_cases=len(manifest['cases']),
        completed_comparisons=len(rows), primary_family_size=manifest['primary_family_size'],
        seed=manifest['seed'], paths=manifest['paths'], alpha=manifest['alpha'],
        alpha_effect=manifest['alpha_effect'], alpha_refinement=manifest['alpha_refinement'],
        selected_widths=manifest['selected_widths'], cases=summaries,
        width_confidence_sets=width_confidence_sets(manifest, rows, available),
        comparisons=rows, completed_refinement_cases=len(audit_summaries),
        planned_refinement_cases=sum(case['width'] > case['config']['exact_limit'] for case in manifest['cases']),
        numerical_certified=False, limitations=manifest['limitations'])
    atomic(Path(out) / 'summary.json', result)
    fields = ['comparison_id', 'kind', 'cohort', 'left_case', 'left_family', 'left_width',
              'right_case', 'right_family', 'right_width', 'estimate', 'lower', 'upper',
              'stderr', 'n', 'mean_a', 'mean_b', 'effective_alpha', 'family_size',
              'statistical_status', 'numerical_scope', 'finite_refinement_robust',
              'refinement_error_lower', 'refinement_error_upper', 'refinement_error_abs_bound',
              'refinement_paths']
    destination = Path(out) / 'comparisons.csv'
    temporary = destination.with_suffix('.csv.tmp')
    with temporary.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(destination)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('out/v10-width-20261213'))
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--mode', choices=('confirm', 'audit', 'report', 'all'), default='confirm')
    parser.add_argument('--paths', type=int, default=1024)
    parser.add_argument('--seed', type=int, default=SEED)
    parser.add_argument('--workers', type=int, default=32)
    parser.add_argument('--audit-paths', type=int, default=128)
    parser.add_argument('--shapley-samples', type=int, default=8192, help='Refinement budget only; base budgets come from pilot configs')
    parser.add_argument('--coup-orderings', type=int, default=32, help='Refinement budget only')
    parser.add_argument('--alpha', type=float, default=.05)
    parser.add_argument('--cohorts', nargs='+', choices=COHORTS, default=list(COHORTS))
    parser.add_argument('--widths', nargs='+', type=int, choices=WIDTHS, default=list(WIDTHS))
    parser.add_argument('--skip-perfect-leader', action='store_true')
    args = parser.parse_args()
    if args.workers < 1:
        parser.error('workers must be positive')
    args.out.mkdir(parents=True, exist_ok=True)
    lock = (args.out / 'run.lock').open('w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise SystemExit('Another process owns this confirmation output directory')
    manifest = freeze_panel(args.source, widths=tuple(args.widths), cohorts=tuple(args.cohorts),
        include_perfect=not args.skip_perfect_leader, paths=args.paths, seed=args.seed,
        audit_paths=args.audit_paths, shapley_samples=args.shapley_samples,
        coup_orderings=args.coup_orderings, alpha=args.alpha)
    runtime = runtime_provenance()
    manifest = freeze_runtime(manifest, runtime,
        read_json(args.out / 'manifest.json') if (args.out / 'manifest.json').exists() else None)
    immutable_json(args.out / 'manifest.json', manifest)
    atomic(args.out / 'process.json', dict(pid=os.getpid(), host=platform.node(), started=now(),
        mode=args.mode, current_git_head=runtime['git_head']))
    try:
        if args.mode in ('confirm', 'all'):
            for index, case in enumerate(manifest['cases']):
                atomic(args.out / 'progress.json', dict(status='running', stage='confirm', current=case['key'],
                    position=index+1, total=len(manifest['cases']), updated=now()))
                run_case(args.out, manifest, case, workers=args.workers)
                report(args.out, manifest)
        if args.mode in ('audit', 'all'):
            base, _ = load_cases(args.out, manifest)
            for case in manifest['cases']:
                if case['width'] <= case['config']['exact_limit']:
                    continue
                if any((case['key'], family) not in base for family in case['families']):
                    raise ValueError('Complete the fixed-budget primary case before auditing its prefix')
                atomic(args.out / 'progress.json', dict(status='running', stage='audit', current=case['key'], updated=now()))
                run_case(args.out, manifest, case, workers=args.workers, refinement=True)
                report(args.out, manifest)
        result = report(args.out, manifest)
        atomic(args.out / 'progress.json', dict(status='completed', mode=args.mode,
            primary_status=result['status'], completed_cases=result['completed_cases'],
            planned_cases=result['planned_cases'], updated=now()))
    except BaseException as exc:
        atomic(args.out / 'failure.json', dict(type=type(exc).__name__, error=str(exc), at=now()))
        raise


if __name__ == '__main__':
    main()
