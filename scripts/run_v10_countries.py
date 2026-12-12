#!/usr/bin/env python3
"""Prespecified institutional analogies on equal economies, with paired controls.

Country names are display labels. They never reach the political kernel. This
runner does not select rules, estimate real-country parameters or solve a
four-country equilibrium. Raw paths retain both player orders as paired blocks.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass, replace
import hashlib
import itertools
import json
import math
from pathlib import Path
import platform
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np

from versions.v10_coalition.engine import Config, Evaluator, METRICS
from versions.v10_coalition.politics import Rule
from versions.v10.statistics_v10 import paired_mean_ci

CODES = ('USA', 'EU', 'RUS', 'CHN')
LABELS = {
    'USA': 'Иллюстрация: электоральные коалиции',
    'EU': 'Иллюстрация: согласование членов союза',
    'RUS': 'Иллюстрация: единый исполнительный центр',
    'CHN': 'Иллюстрация: центр и внутренняя коалиция',
}
CI_METRICS = ('gdp', 'W', 'race_win', 'capture')
SAVED_METRICS = tuple(name for name in (
    'gdp', 'W', 'race_win', 'capture', 'unreturned', 'catastrophe',
    'purges', 'turnover', 'fiscal_error', 'gdp_potential_next',
    'cumulative_gdp', 'power_output_loss', 'purge_output_loss') if name in METRICS)
SAVE_INDEX = {name: index for index, name in enumerate(SAVED_METRICS)}
SCALE_FIELDS = (0, 2, 3, 4, 9)
SCALE_FIELD_NAMES = ('GDP', 'K0', 'HINIT', 'EINIT', 'POWER')
COMPENSATION_STATES = (False, True)
SOURCE_PATHS = (
    'scripts/run_v10_countries.py', 'versions/v10_coalition/engine.py',
    'versions/v10_coalition/politics.py', 'versions/v10_coalition/kernel.cpp',
    'versions/v10/engine.py', 'versions/v10/kernel.cpp',
    'versions/v10/statistics_v10.py', 'solvers/project_kernel.cpp',
    'solvers/fast_country.py', 'versions/v7/economy.py',
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_hashes():
    return {name: sha(ROOT / name) for name in SOURCE_PATHS}


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2,
                                    allow_nan=False) + '\n')
    temporary.replace(path)


def stable_seed(root_seed=20261212, domain='final'):
    if isinstance(root_seed, bool) or int(root_seed) != root_seed or not 0 <= int(root_seed) < 2**64:
        raise ValueError('root seed must be uint64')
    value = f'ai-race:v10-countries:prespecified-v1:{int(root_seed)}:{domain}'
    return int.from_bytes(hashlib.sha256(value.encode()).digest()[:8], 'little')


def token(value):
    return f'{value:g}'.replace('.', 'p').replace('-', 'm')


@dataclass(frozen=True)
class Template:
    id: str
    country: str
    rule: Rule
    kind: str = 'primary'

    def describe(self):
        return dict(id=self.id, country=self.country, label=LABELS[self.country],
                    kind=self.kind, rule=self.rule.describe(), calibrated=False)


@dataclass(frozen=True)
class Pair:
    id: str
    a: Template
    b: Template
    suite: str

    def describe(self):
        return dict(id=self.id, a=self.a.describe(), b=self.b.describe(),
                    suite=self.suite, same_country_label=self.a.country == self.b.country)


def templates():
    """Fixed before observing any paths; no winner selection is performed."""
    primary = {
        'USA': Template('USA-primary', 'USA', Rule(s=.5, r=.51, te=4)),
        'EU': Template('EU-primary', 'EU', Rule(s=.67, r=.67, te=4)),
        'RUS': Template('RUS-primary', 'RUS', Rule(s=.3, purge=True, r=0, te=0)),
        'CHN': Template('CHN-primary', 'CHN', Rule(s=.5, purge=True, r=.67, te=0)),
    }
    ranges = {
        'USA': [Rule(s=s, r=.51, te=4) for s in (.5, .67)],
        'EU': [Rule(s=s, r=.67, te=4) for s in (.67, .8)],
        'RUS': [Rule(s=s, purge=p, r=0, te=0) for s, p in itertools.product((.3, .4), (False, True))],
        'CHN': [Rule(s=s, purge=p, r=.67, te=0) for s, p in itertools.product((.4, .5, .67), (False, True))],
    }
    alternatives = []
    for country in CODES:
        for rule in ranges[country]:
            if rule == primary[country].rule:
                continue
            name = f'{country}-s{token(rule.s)}-purge{int(rule.purge)}'
            alternatives.append(Template(name, country, rule, 'rule_sensitivity'))
    alternatives.append(Template('CHN-central-identity', 'CHN', primary['RUS'].rule,
                                 'identity_control'))
    return primary, tuple(alternatives)


def pairs(include_sensitivity=False):
    primary, alternatives = templates()
    result = []
    for i, a in enumerate(CODES):
        for b in CODES[i:]:
            result.append(Pair(f'{a}--{b}', primary[a], primary[b],
                               'same_rule_control' if a == b else 'main'))
    if include_sensitivity:
        for alternative in alternatives:
            for rival in CODES:
                result.append(Pair(f'{alternative.id}--{rival}', alternative, primary[rival],
                                   alternative.kind))
    return tuple(result)


def case_design(horizons=(6, 12, 24), course_rates=(0., .25, .5), *,
                baseline_horizon=12, baseline_rate=.25,
                rule_sensitivity=True, resource_factors=(.5, 1., 2.)):
    if (any(isinstance(x, bool) or not math.isfinite(x) or int(x) != x for x in horizons)
        or isinstance(baseline_horizon, bool) or not math.isfinite(baseline_horizon)
        or int(baseline_horizon) != baseline_horizon):
        raise ValueError('horizons must be finite integers')
    h = tuple(sorted(set(int(x) for x in horizons)))
    rates = tuple(sorted(set(float(x) for x in course_rates)))
    factors = tuple(sorted(set(float(x) for x in resource_factors)))
    if (not h or min(h) < 1 or not rates or any(not math.isfinite(x) or x < 0 for x in rates)
        or baseline_horizon < 1 or not math.isfinite(baseline_rate) or baseline_rate < 0
        or not factors or any(not math.isfinite(x) or x <= 0 for x in factors)):
        raise ValueError('positive horizons/resources and finite nonnegative course rates required')
    cells = set(itertools.product(h, rates))
    # Explicit baseline is also the anchor of rule and resource sensitivity.
    cells.add((int(baseline_horizon), float(baseline_rate)))
    result = []
    for horizon, rate in sorted(cells):
        baseline = (horizon, rate) == (baseline_horizon, baseline_rate)
        result.append(dict(id=f'h{horizon}-lambda{token(rate)}-scale1x1',
            horizon=horizon, course_rate=rate, role_factors=[1., 1.],
            kind='institutional_grid', primary=baseline,
            rule_sensitivity=bool(rule_sensitivity and baseline)))
    for factor in factors:
        if factor == 1:
            continue
        for scaled_role in (0, 1):
            scales = [1., 1.]
            scales[scaled_role] = factor
            result.append(dict(
                id=f'h{baseline_horizon}-lambda{token(baseline_rate)}-scale{token(scales[0])}x{token(scales[1])}',
                horizon=int(baseline_horizon), course_rate=float(baseline_rate),
                role_factors=scales, kind='resource_counterfactual', primary=False,
                rule_sensitivity=False))
    return result


def scale_economy(evaluator, factors):
    """Mutate a fresh evaluator; rebuild its only country-dependent time cache.

Prices, access probabilities, ordinary growth, world chip supply and global
technology thresholds do not scale. Debt capacity scales with initial GDP.
"""
    factors = np.asarray(factors, dtype=float)
    if (evaluator.n != 2 or factors.shape != (2,) or not np.isfinite(factors).all()
        or np.any(factors <= 0) or evaluator.country.shape != (2, 10)):
        raise ValueError('two positive resource factors and the ten-column country ABI required')
    evaluator.country[:, SCALE_FIELDS] *= factors[:, None]
    c = evaluator.economic_config
    total = evaluator.cfg.years + evaluator.cfg.horizon + 1
    evaluator.gridcap = np.ascontiguousarray(
        c['energy_share'] * evaluator.country[None, :, 9] *
        np.exp(c['grid_growth'] * np.arange(total)[:, None]) / c['energy_intensity'])


def profile_plan(pair_specs, role_factors):
    """Deduplicate numeric profiles; country labels are deliberately excluded.

For the reversed order, both the rules and their resource factors move with
their roles. Otherwise averaging orders would erase a resource advantage.
"""
    contexts = {}
    assignments = []
    for compensation_index, enabled in enumerate(COMPENSATION_STATES):
        for order in (0, 1):
            factors = tuple(role_factors if order == 0 else role_factors[::-1])
            context_key = (enabled, factors)
            group = contexts.setdefault(context_key, {})
            for pair_index, pair in enumerate(pair_specs):
                rules = (pair.a.rule, pair.b.rule) if order == 0 else (pair.b.rule, pair.a.rule)
                key = tuple(tuple(rule.vector()) for rule in rules)
                group.setdefault(key, rules)
                assignments.append((compensation_index, pair_index, order, context_key, key))
    return contexts, assignments


def evaluate_profiles(config, pair_specs, factors, *, paths, seed, workers):
    contexts, assignments = profile_plan(pair_specs, factors)
    saved = []
    rule_vectors = []
    context_indices = []
    manifests = []
    lookup = {}
    offset = 0
    for context_index, ((enabled, scales), unique) in enumerate(contexts.items()):
        evaluator = Evaluator(replace(config, compensation_enabled=enabled),
                              paths=paths, seed=seed, workers=workers, n=2)
        np.testing.assert_array_equal(evaluator.country[0], evaluator.country[1])
        scale_economy(evaluator, scales)
        profiles = list(unique.values())
        keys = list(unique)
        for start in range(0, len(profiles), 64):
            batch = profiles[start:start + 64]
            raw = evaluator.evaluate(batch)
            keep = np.ascontiguousarray(raw[..., [METRICS.index(name) for name in SAVED_METRICS]])
            saved.append(keep)
        for position, key in enumerate(keys):
            lookup[(enabled, scales, key)] = offset + position
            rule_vectors.append(key)
            context_indices.append(context_index)
        offset += len(profiles)
        manifest = evaluator.manifest()
        # The inherited physical reference has historic country slot names.
        # In this experiment both start from the same reference row.
        manifest['countries'] = ['model_player_0', 'model_player_1']
        manifest['country_label_note'] = 'Generic identical reference economy before explicit resource scaling; not national calibration.'
        manifest['resource_factors_by_slot'] = list(scales)
        library = Path(evaluator.lib._name)
        manifest['compiled_library_sha256'] = sha(library)
        manifests.append(manifest)
    index = np.empty((2, len(pair_specs), 2), dtype=np.int64)
    for enabled_index, pair_index, order, (enabled, scales), key in assignments:
        index[enabled_index, pair_index, order] = lookup[(enabled, scales, key)]
    return dict(values=np.concatenate(saved), pair_profile_index=index,
                rule_vectors=np.asarray(rule_vectors, dtype=float),
                context_index=np.asarray(context_indices, dtype=np.int64),
                contexts=manifests)


def role_samples(raw, enabled_index, pair_index, role):
    """Return [path, order, metric]; the two orders are one random-path block."""
    indices = raw['pair_profile_index'][enabled_index, pair_index]
    return np.stack((raw['values'][indices[0], :, role, :],
                     raw['values'][indices[1], :, 1 - role, :]), axis=1)


def bounded_paired_ci(a, b, *, confidence=.95, family_size=1):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    if (a.ndim != 1 or a.shape != b.shape or len(a) < 2 or not np.isfinite(a).all()
        or not np.isfinite(b).all() or np.any(a < -1e-12) or np.any(a > 1+1e-12)
        or np.any(b < -1e-12) or np.any(b > 1+1e-12)
        or not 0 < confidence < 1 or int(family_size) != family_size or family_size < 1):
        raise ValueError('matched bounded observations and positive family size required')
    alpha = (1 - confidence) / family_size
    half_width = math.sqrt(2 * math.log(2 / alpha) / len(a))
    estimate = float(np.mean(a - b))
    return dict(estimate=estimate, lower=max(-1., estimate-half_width),
                upper=min(1., estimate+half_width), n=len(a), confidence=confidence,
                family_size=int(family_size), effective_alpha=alpha,
                method='paired_hoeffding_difference_range_minus1_plus1',
                bounded_fractional_scores=True)


def comparisons(a, b, family_size):
    """Pair after averaging orders within path, never treating 2*n as iid."""
    if a.shape != b.shape or a.ndim != 3 or a.shape[1] != 2:
        raise ValueError('matched [path, two player orders, metric] arrays required')
    left, right = a.mean(axis=1), b.mean(axis=1)
    result = {}
    for metric in CI_METRICS:
        i = SAVE_INDEX[metric]
        method = paired_mean_ci if metric == 'gdp' else bounded_paired_ci
        pointwise = method(left[:, i], right[:, i])
        pointwise['simultaneous'] = method(left[:, i], right[:, i], family_size=family_size)
        result[metric] = pointwise
    return result


def distribution(samples, initial_gdp):
    """Descriptive marginal mixture of the two positions, not iid pooling."""
    flat = samples.reshape(-1, samples.shape[-1])
    gdp = flat[:, SAVE_INDEX['gdp']]
    result = dict(mean_gdp=float(np.mean(gdp)), median_gdp=float(np.median(gdp)),
                  p5_gdp=float(np.quantile(gdp, .05)),
                  mean_growth_multiple=float(np.mean(gdp) / initial_gdp),
                  initial_gdp=float(initial_gdp), path_blocks=len(samples),
                  player_orders=2, p5_expected_tail_blocks=.05 * len(samples),
                  p5_exploratory=.05 * len(samples) < 20,
                  quantile_inference='descriptive_mixture_of_player_orders; no confidence interval',
                  race_definition='expected first-place credit, ties may be fractional; not strict-win binomial probability',
                  capture_definition='won contested extension of finite emergency powers; not a measure of permanent executive concentration')
    for name in SAVED_METRICS:
        if name != 'gdp':
            result[f'mean_{name}'] = float(flat[:, SAVE_INDEX[name]].mean())
    return result


def reference_pair(pair_specs, a_country, b_country):
    for index, pair in enumerate(pair_specs):
        if pair.suite not in ('main', 'same_rule_control'):
            continue
        if (pair.a.country, pair.b.country) == (a_country, b_country):
            return index, (0, 1)
        if (pair.a.country, pair.b.country) == (b_country, a_country):
            return index, (1, 0)
    raise KeyError((a_country, b_country))


def summarize_case(raw, pair_specs, case, family_size):
    rows, compensation, policy, identity = [], [], [], []
    for pair_index, pair in enumerate(pair_specs):
        metadata = dict(case=case['id'], case_kind=case['kind'], pair=pair.id,
            suite=pair.suite, a=pair.a.country, b=pair.b.country,
            rule_a=pair.a.id, rule_b=pair.b.id, horizon=case['horizon'],
            course_rate=case['course_rate'], role_factors=case['role_factors'])
        for enabled_index, enabled in enumerate(COMPENSATION_STATES):
            samples = [role_samples(raw, enabled_index, pair_index, role) for role in (0, 1)]
            profile_index = raw['pair_profile_index'][enabled_index, pair_index, 0]
            context = raw['contexts'][int(raw['context_index'][profile_index])]
            y0 = [row[0] for row in context['country_inputs']]
            summaries = [distribution(samples[role], y0[role]) for role in (0, 1)]
            rows.append(dict(**metadata, compensation_enabled=enabled,
                a_minus_b=comparisons(*samples, family_size), a_summary=summaries[0],
                b_summary=summaries[1],
                median_gdp_difference=summaries[0]['median_gdp']-summaries[1]['median_gdp'],
                p5_gdp_difference=summaries[0]['p5_gdp']-summaries[1]['p5_gdp']))
            if pair.suite in ('rule_sensitivity', 'identity_control'):
                reference_index, roles = reference_pair(pair_specs, pair.a.country, pair.b.country)
                for role in (0, 1):
                    baseline = role_samples(raw, enabled_index, reference_index, roles[role])
                    if roles == (1, 0):
                        baseline = baseline[:, ::-1, :]
                    policy.append(dict(**metadata, compensation_enabled=enabled, role=role,
                        changed_country=pair.a.country, affected_country=(pair.a, pair.b)[role].country,
                        variant_minus_primary=comparisons(samples[role], baseline, family_size)))
            if pair.suite == 'identity_control':
                reference_index, roles = reference_pair(pair_specs, 'RUS', pair.b.country)
                differences = []
                for role in (0, 1):
                    reference = role_samples(raw, enabled_index, reference_index, roles[role])
                    if roles == (1, 0):
                        reference = reference[:, ::-1, :]
                    differences.append(float(np.max(np.abs(samples[role] - reference))))
                passed = all(value == 0 for value in differences)
                if not passed:
                    raise ArithmeticError('identical RUS and CHN-central rules produced different paths')
                identity.append(dict(pair=pair.id, compensation_enabled=enabled,
                    passed=True, max_absolute_differences_by_role=differences,
                    statement='Identical numeric rules, economy and exogenous draws have identical outcomes; labels add no advantage.'))
        for role in (0, 1):
            off = role_samples(raw, 0, pair_index, role)
            on = role_samples(raw, 1, pair_index, role)
            compensation.append(dict(**metadata, role=role,
                affected_country=(pair.a, pair.b)[role].country,
                on_minus_off=comparisons(on, off, family_size),
                intervention='compensation availability changes for both countries together'))
    return dict(comparisons=rows, compensation_effects=compensation,
                rule_change_effects=policy, identity_controls=identity)


def planned_family_size(cases):
    # All four metrics in every reported country, compensation and rule-change
    # contrast are included, regardless of observed significance.
    count = 0
    for case in cases:
        pair_specs = pairs(case['rule_sensitivity'])
        variants = sum(p.suite in ('rule_sensitivity', 'identity_control') for p in pair_specs)
        count += 4 * len(pair_specs) + 4 * variants
    return len(CI_METRICS) * count


def workload(cases, paths, years):
    unique = 0
    for case in cases:
        contexts, _ = profile_plan(pairs(case['rule_sensitivity']), case['role_factors'])
        unique += sum(len(group) for group in contexts.values())
    return dict(cases=len(cases), unique_numeric_profiles=unique,
                path_profiles=unique * paths, simulated_country_years=unique * paths * years * 2,
                simultaneous_family_size=planned_family_size(cases))


def robustness(rows):
    output = []
    for a, b in itertools.combinations(CODES, 2):
        selected = [row for row in rows if {row['a'], row['b']} == {a, b}
                    and row['case_kind'] == 'institutional_grid']
        resources = [row for row in rows if {row['a'], row['b']} == {a, b}
                     and row['case_kind'] == 'resource_counterfactual']
        for metric in CI_METRICS:
            def aligned(row):
                value = row['a_minus_b'][metric]
                sign = 1 if row['a'] == a else -1
                interval = value['simultaneous']
                return (sign * value['estimate'],
                        interval['lower'] if sign == 1 else -interval['upper'],
                        interval['upper'] if sign == 1 else -interval['lower'])
            values = [aligned(row) for row in selected]
            estimates = [x[0] for x in values]
            positive = sum(x > 0 for x in estimates)
            negative = sum(x < 0 for x in estimates)
            confirmed_positive = bool(values) and all(x[1] > 0 for x in values)
            confirmed_negative = bool(values) and all(x[2] < 0 for x in values)
            if confirmed_positive or confirmed_negative:
                status = 'same_direction_confirmed_over_prespecified_equal_resource_checks'
            elif positive and negative:
                status = 'sign_changes_with_prespecified_assumptions'
            elif positive or negative:
                status = 'one_direction_without_uniform_confirmation'
            else:
                status = 'all_point_estimates_tied'
            output.append(dict(a=a, b=b, metric=metric, status=status,
                robust_over_tested_scope=confirmed_positive or confirmed_negative,
                direction=1 if confirmed_positive else -1 if confirmed_negative else 0,
                checks=len(values), positive_estimates=positive, negative_estimates=negative,
                zero_estimates=len(values)-positive-negative,
                min_estimate=min(estimates) if estimates else None,
                max_estimate=max(estimates) if estimates else None,
                resource_counterfactual_checks=len(resources),
                resource_estimate_range=([min(aligned(r)[0] for r in resources),
                                          max(aligned(r)[0] for r in resources)] if resources else None),
                scope='Only the frozen grid, both global compensation states and one-template-at-a-time listed variants; resource scale changes reported separately.'))
    return output


def flatten(row, field):
    out = {key: value for key, value in row.items()
           if not isinstance(value, (dict, list, tuple))}
    out['factor_a'], out['factor_b'] = row['role_factors']
    for name, value in row[field].items():
        for item in ('estimate', 'lower', 'upper', 'n'):
            out[f'{name}_{item}'] = value[item]
        out[f'{name}_simultaneous_lower'] = value['simultaneous']['lower']
        out[f'{name}_simultaneous_upper'] = value['simultaneous']['upper']
    for role in ('a', 'b'):
        for name, value in row.get(f'{role}_summary', {}).items():
            out[f'{role}_{name}'] = value
    return out


def csv_file(path, rows):
    if not rows:
        Path(path).write_text('')
        return
    columns = list(dict.fromkeys(key for row in rows for key in row))
    with Path(path).open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def run_study(out, *, paths=1024, workers=4, years=60, horizons=(6, 12, 24),
              course_rates=(0., .25, .5), baseline_horizon=12, baseline_rate=.25,
              groups=3, beta=1., sigma=.15, root_seed=20261212,
              rule_sensitivity=True, resource_factors=(.5, 1., 2.), diagnostic_only=False):
    if paths < 2 or workers < 1 or int(paths) != paths or int(workers) != workers:
        raise ValueError('at least two paths and one worker required')
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    cases = case_design(horizons, course_rates, baseline_horizon=baseline_horizon,
                        baseline_rate=baseline_rate, rule_sensitivity=rule_sensitivity,
                        resource_factors=resource_factors)
    config = Config(years=years, horizon=baseline_horizon, course_rate=baseline_rate,
                    groups=groups, beta=beta, sigma=sigma, symmetric_countries=True)
    primary, alternatives = templates()
    seed = stable_seed(root_seed)
    hashes = source_hashes()
    family_size = planned_family_size(cases)
    protocol = dict(schema='ai-race.v10-country-protocol.v1', config=asdict(config),
        paths=int(paths), workers=int(workers), root_seed=int(root_seed), final_seed=seed,
        templates=[primary[c].describe() for c in CODES],
        rule_sensitivity=[x.describe() for x in alternatives] if rule_sensitivity else [],
        cases=cases, simultaneous_family_size=family_size,
        workload=workload(cases, int(paths), int(years)),
        source_sha256=hashes, saved_metrics=SAVED_METRICS, diagnostic_only=diagnostic_only,
        selection='none: templates and sensitivity ranges frozen before all draws',
        gdp_definition='net output of the final simulated year, including post-implementation power losses; not directly comparable to old-v10 next-year potential output',
        capture_scope='All frozen rules have se=0; capture is an emergency-extension event and must not be interpreted as a general ranking of power concentration.',
        compensation='Both countries enabled versus both disabled; availability is common to all templates. This is not an own-versus-peer decomposition.',
        inference='Two player orders averaged within each path; GDP paired Student t; bounded metrics paired Hoeffding; Bonferroni over every declared four-metric contrast. Quantiles descriptive only.',
        scope='Illustrative bilateral institutional counterfactuals, not fitted national regimes, forecasts, optimized D/T/H comparisons or a simultaneous four-country/Nash solution',
        resources=dict(scaled_fields=SCALE_FIELD_NAMES, gridcap_rebuilt=True,
                       scales_follow_roles_under_order_reversal=True,
                       world_supply_and_thresholds_unchanged=True),
        runtime=dict(python=platform.python_version(), numpy=np.__version__, platform=platform.platform()))
    # Normalise tuples before strict resume comparison.
    protocol = json.loads(json.dumps(protocol))
    protocol_path = out / 'protocol.json'
    if protocol_path.exists() and json.loads(protocol_path.read_text()) != protocol:
        raise ValueError('existing output has a different frozen protocol/source/runtime; choose a fresh directory')
    atomic_json(protocol_path, protocol)
    protocol_hash = sha(protocol_path)
    atomic_json(out / 'manifest.json', dict(status='running', protocol_sha256=protocol_hash,
        cases_expected=len(cases), study='prespecified country analogies', diagnostic_only=diagnostic_only))
    start = time.monotonic()
    case_results = []
    for position, case in enumerate(cases):
        if source_hashes() != hashes:
            raise RuntimeError('source changed during study; no mixed-source result is accepted')
        folder = out / 'cases' / case['id']
        folder.mkdir(parents=True, exist_ok=True)
        marker = folder / 'completed.json'
        if marker.exists():
            old = json.loads(marker.read_text())
            if (old['protocol_sha256'] != protocol_hash or
                sha(folder/'paths.npz') != old['raw_sha256'] or
                sha(folder/'result.json') != old['result_sha256']):
                raise ValueError(f'completed case failed its source/artifact check: {folder}')
            result = json.loads((folder/'result.json').read_text())
        else:
            case_start = time.monotonic()
            pair_specs = pairs(case['rule_sensitivity'])
            cfg = replace(config, horizon=case['horizon'], course_rate=case['course_rate'])
            raw = evaluate_profiles(cfg, pair_specs, case['role_factors'], paths=int(paths),
                                    seed=seed, workers=int(workers))
            if source_hashes() != hashes:
                raise RuntimeError('source changed while evaluating a case; refusing to publish it')
            statistics = summarize_case(raw, pair_specs, case, family_size)
            temporary = folder / 'paths.npz.tmp'
            with temporary.open('wb') as handle:
                np.savez_compressed(handle, values=raw['values'],
                    pair_profile_index=raw['pair_profile_index'], rule_vectors=raw['rule_vectors'],
                    context_index=raw['context_index'], pair_ids=np.asarray([p.id for p in pair_specs]),
                    metrics=np.asarray(SAVED_METRICS), final_seed=np.asarray(seed, dtype=np.uint64),
                    compensation_states=np.asarray(COMPENSATION_STATES, dtype=np.int8),
                    context_country_inputs=np.asarray([m['country_inputs'] for m in raw['contexts']]))
            temporary.replace(folder/'paths.npz')
            result = dict(case=case, config=asdict(cfg), final_seed=seed, paths=paths,
                pair_definitions=[p.describe() for p in pair_specs], contexts=raw['contexts'],
                raw_file='paths.npz', raw_sha256=sha(folder/'paths.npz'),
                unique_evaluated_profiles=len(raw['values']),
                elapsed_seconds=time.monotonic()-case_start, **statistics)
            atomic_json(folder/'result.json', result)
            atomic_json(marker, dict(protocol_sha256=protocol_hash, raw_sha256=result['raw_sha256'],
                                     result_sha256=sha(folder/'result.json')))
        case_results.append(result)
        atomic_json(out/'progress.json', dict(completed=position+1, expected=len(cases),
            last=case['id'], elapsed_seconds=time.monotonic()-start))
        print(json.dumps(dict(stage='countries', completed=position+1, total=len(cases),
                              case=case['id']), ensure_ascii=False), flush=True)
    if source_hashes() != hashes:
        raise RuntimeError('source changed before final aggregation')
    rows = [row for result in case_results for row in result['comparisons']]
    compensation = [row for result in case_results for row in result['compensation_effects']]
    policy = [row for result in case_results for row in result['rule_change_effects']]
    checks = [row for result in case_results for row in result['identity_controls']]
    robust = robustness(rows)
    csv_file(out/'country-comparisons.csv', [flatten(row, 'a_minus_b') for row in rows])
    csv_file(out/'compensation-effects.csv', [flatten(row, 'on_minus_off') for row in compensation])
    csv_file(out/'rule-sensitivity.csv', [flatten(row, 'variant_minus_primary') for row in policy])
    csv_file(out/'robustness.csv', [{k:v for k,v in row.items() if not isinstance(v, list)} for row in robust])
    summary = dict(schema='ai-race.v10-country-results.v1', status='completed',
        diagnostic_only=diagnostic_only, protocol_sha256=protocol_hash,
        cases_completed=len(case_results), cases_expected=len(cases),
        main_grid_cells=sum(c['kind']=='institutional_grid' for c in cases),
        resource_counterfactual_cells=sum(c['kind']=='resource_counterfactual' for c in cases),
        country_comparisons=len(rows), compensation_contrasts=len(compensation),
        rule_change_contrasts=len(policy), identity_controls=checks,
        robustness=robust, elapsed_seconds=time.monotonic()-start,
        cases=[dict(id=r['case']['id'], file=f"cases/{r['case']['id']}/result.json",
                    raw_sha256=r['raw_sha256']) for r in case_results],
        country_ranking=None, global_optimum_claim=False, nash_certificate=False,
        primary_interpretation='Read pair, objective and assumption row together. Unresolved intervals and exact identity controls are retained.')
    atomic_json(out/'summary.json', summary)
    atomic_json(out/'manifest.json', dict(status='completed', protocol_sha256=protocol_hash,
        summary_sha256=sha(out/'summary.json'), cases_expected=len(cases), cases_completed=len(cases),
        diagnostic_only=diagnostic_only))
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=Path('benchmarks/v10/countries'))
    parser.add_argument('--paths', type=int, default=1024)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--years', type=int, default=60)
    parser.add_argument('--horizons', default='6,12,24')
    parser.add_argument('--course-rates', default='0,.25,.5')
    parser.add_argument('--baseline-horizon', type=int, default=12)
    parser.add_argument('--baseline-rate', type=float, default=.25)
    parser.add_argument('--resource-factors', default='.5,1,2')
    parser.add_argument('--groups', type=int, choices=(3,5), default=3)
    parser.add_argument('--beta', type=float, default=1.)
    parser.add_argument('--sigma', type=float, default=.15)
    parser.add_argument('--seed', type=int, default=20261212, help='Root of a dedicated country-study final-seed domain.')
    parser.add_argument('--no-rule-sensitivity', action='store_true')
    parser.add_argument('--quick', action='store_true', help='Diagnostic only: 8 paths, 4 years, one grid cell; retain all rule/resource controls.')
    parser.add_argument('--plan', action='store_true', help='Print the frozen design and workload without running the kernel or writing results.')
    args = parser.parse_args(argv)
    horizons = tuple(int(x) for x in args.horizons.split(','))
    rates = tuple(float(x) for x in args.course_rates.split(','))
    if args.quick:
        args.paths, args.years = 8, 4
        horizons, rates = (args.baseline_horizon,), (args.baseline_rate,)
    factors = tuple(float(x) for x in args.resource_factors.split(','))
    if args.plan:
        cases = case_design(horizons, rates, baseline_horizon=args.baseline_horizon,
            baseline_rate=args.baseline_rate, rule_sensitivity=not args.no_rule_sensitivity,
            resource_factors=factors)
        primary, variants = templates()
        print(json.dumps(dict(workload=workload(cases, args.paths, args.years),
            primary=[primary[c].describe() for c in CODES],
            sensitivity=[v.describe() for v in variants] if not args.no_rule_sensitivity else [],
            cases=cases, final_seed=stable_seed(args.seed), diagnostic_only=args.quick),
            ensure_ascii=False, indent=2))
        return
    summary = run_study(args.out, paths=args.paths, workers=args.workers, years=args.years,
        horizons=horizons, course_rates=rates, baseline_horizon=args.baseline_horizon,
        baseline_rate=args.baseline_rate, groups=args.groups, beta=args.beta, sigma=args.sigma,
        root_seed=args.seed, rule_sensitivity=not args.no_rule_sensitivity,
        resource_factors=factors,
        diagnostic_only=args.quick)
    print(json.dumps(dict(status=summary['status'], out=str(args.out),
                          cases=summary['cases_completed'], diagnostic_only=args.quick)))


if __name__ == '__main__':
    main()
