#!/usr/bin/env python3
"""Publish complete development-path control/fiscal observations, without inference.

Every planned case, including a failed transport or simulation, stays in the
denominator. Actual annual owner shares are never reconstructed or rounded.
Independent fitted policies and action refinement remain separate variants.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from versions.v11.engine import (file_sha256, object_sha256, strict_json,
    _atomic_json, _exclusive_lock)
from versions.v11.control_width import validate_control_path, summarize_control_path


def write_csv(path, rows):
    keys = list(dict.fromkeys(k for row in rows for k in row))
    with path.open('wb') as binary:
        with gzip.GzipFile(filename='', fileobj=binary, mode='wb', mtime=0) as zipped:
            with io.TextIOWrapper(zipped, encoding='utf-8', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=keys, lineterminator='\n')
                writer.writeheader()
                writer.writerows(rows)


def collect(run):
    plan = strict_json((run/'plan.json').read_bytes())
    summary = strict_json((run/'summary.json').read_bytes())
    if (plan.get('schema') != 'ai-race-v11/policy-diagnostics-plan/1'
            or summary.get('schema') != 'ai-race-v11/policy-diagnostics-summary/1'
            or plan.get('scientific_valid') is not False
            or summary.get('scientific_valid') is not False
            or summary.get('plan_sha256') != object_sha256(plan)):
        raise ValueError('A source-bound development diagnostic summary is required')
    requests = {r['CaseID']: r for r in plan['requests']}
    receipts = {r['case_id']: r for r in summary['receipts']}
    if (len(requests) != len(plan['requests']) or len(receipts) != len(summary['receipts'])
            or set(requests) != set(receipts)
            or summary['planned'] != len(requests) or summary['finished'] != len(receipts)):
        raise ValueError('The complete planned path denominator must be retained')
    annual, owners, passages, fiscal, sources, failures = [], [], [], [], [], []
    for case, request in sorted(requests.items()):
        receipt = receipts[case]
        variant = next((v for v in plan['variants'] if case.endswith('-'+v)), None)
        if variant is None:
            raise ValueError('Unknown diagnostic policy variant')
        identity = dict(case_id=case, world_id=request['WorldID'], path_id=request['PathID'],
            iteration=plan['iteration'], behavioral_horizon=request['Parameters']['H'],
            variant=variant, path_status=receipt['status'])
        if receipt['status'] != 'complete':
            failures.append(dict(identity, failure=receipt.get('failure')))
        if receipt['status'] == 'transport_incomplete':
            sources.append(dict(identity, observed=False))
            continue
        path = run/'cases'/case/'result.json.gz'
        sha = file_sha256(path)
        if (receipt.get('plan_sha256') != object_sha256(plan)
                or receipt.get('native_sha256') != plan['native']['native_sha256']
                or sha != receipt.get('gzip_sha256')):
            raise ValueError('Saved source, path or receipt changed')
        value = strict_json(gzip.decompress(path.read_bytes()))
        if (value.get('scientific') is not False or value.get('status') != receipt['status']
                or value.get('case_id') != case or value.get('world_id') != request['WorldID']
                or value.get('path_id') != request['PathID']):
            raise ValueError('Recorded trajectory identity or scope changed')
        control = validate_control_path(value['control_path'])
        if (control['case_id'] != case or control['status'] != receipt['status']
                or control['initial_nominal_widths'] != request['Widths']):
            raise ValueError('Control observations do not match the recorded trajectory')
        sources.append(dict(identity, observed=True, path=str(path.resolve()), sha256=sha,
            control_endpoints=len(control['records']), completed_years=value['completed_years']))
        for record in control['records']:
            country = record['country']
            shared = dict(identity, country=country, year=record['year'],
                initial_family=control['initial_families'][country],
                current_family=record['current_family'],
                initial_nominal_width=control['initial_nominal_widths'][country],
                nominal_width=record['nominal_width'])
            for population in ('political', 'all_records'):
                annual.append(dict(shared, **record[population],
                    leader_owner_id=record['leader_owner_id'], leader_control=record['leader_control']))
            for owner in record['owners']:
                owners.append(dict(shared, **owner))
                if owner.get('extended_control') is not None:
                    owners[-1]['control_mantissa'] = owner['extended_control']['Mantissa']
                    owners[-1]['control_exponent'] = owner['extended_control']['Exponent']
        for row in summarize_control_path(control, validated=True):
            passages.append(dict(identity, **row))
        fiscal.append(dict(identity, **value['metrics']))
    if len(failures) != summary['failed']:
        raise ValueError('Failure denominator changed during publication')
    return dict(plan=plan, summary=summary, annual=annual, owners=owners,
        passages=passages, fiscal=fiscal, sources=sources, failures=failures)


def plot_width(path, annual):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    matplotlib.rcParams['svg.hashsalt'] = 'ai-race-v11/development-control-report/1'
    fig, axes = plt.subplots(3, 2, figsize=(12, 10), sharex=True)
    fig.subplots_adjust(top=.85, bottom=.08, hspace=.36, wspace=.2)
    colors = dict(D='royalblue', T='darkorange', H='seagreen')
    styles = dict(fit0='-', fit1='--', action_refinement=':')
    groups = {}
    for row in annual:
        if row['country'] == 0 and row['population'] == 'political_holders':
            key = tuple(row[k] for k in ('behavioral_horizon', 'initial_nominal_width',
                'initial_family', 'variant', 'case_id'))
            groups.setdefault(key, []).append(row)
    for (h, width, family, variant, case), rows in sorted(groups.items()):
        ax = axes[(6, 12, 24).index(h), (4, 20).index(width)]
        rows.sort(key=lambda r:r['year'])
        ax.plot([r['year'] for r in rows], [r['effective_width'] for r in rows],
            color=colors[family], linestyle=styles[variant], linewidth=1.25, alpha=.9)
        ax.set_title(f"{rows[0]['world_id']}, H={h:g}, initial n={width}")
    for ax in axes.flat:
        ax.axhline(2, color='gray', linewidth=.8, alpha=.7)
        ax.set_xlim(0, 60)
        ax.set_ylim(bottom=.9)
        ax.set_ylabel('Effective width 1 / HHI')
        ax.grid(alpha=.15)
    for ax in axes[-1]:
        ax.set_xlabel('Annual endpoint; 0 = initialization')
    fig.suptitle('Development trajectories: actual control width\nOne paired path per cell; no scientific inference', fontsize=13)
    legend = [Line2D([0],[0],color=c,label=f'Initial {f}') for f,c in colors.items()]
    legend += [Line2D([0],[0],color='black',linestyle=s,label=v) for v,s in styles.items()]
    fig.legend(handles=legend, loc='upper center', bbox_to_anchor=(.5,.92), ncol=6, frameon=False)
    fig.savefig(path, metadata={'Date':None})
    plt.close(fig)


def publish(run, out, *, plot=False):
    run, out = Path(run).resolve(), Path(out).resolve()
    if out == run or out in run.parents:
        raise ValueError('Publication must not overwrite the source run')
    out.mkdir(parents=True, exist_ok=True)
    binding = dict(schema='ai-race-v11/development-control-report-source/1',
        run=str(run), summary_sha256=file_sha256(run/'summary.json'),
        plan_sha256=file_sha256(run/'plan.json'), source_sha256=file_sha256(__file__), plot=plot)
    with _exclusive_lock(out/'report.lock'):
        if (out/'report.json').exists():
            old = strict_json((out/'report.json').read_bytes())
            if old['source'] != binding:
                raise ValueError('Existing publication has a different immutable source')
            for artifact in old['artifacts']:
                if file_sha256(out/artifact['file']) != artifact['sha256']:
                    raise ValueError('Published diagnostic artifact changed')
            return old
        data = collect(run)
        names = [('annual-control.csv.gz','annual'),('owner-shares.csv.gz','owners'),
            ('first-below-two.csv.gz','passages'),('path-metrics.csv.gz','fiscal')]
        for name,key in names:
            write_csv(out/name, data[key])
        if plot:
            plot_width(out/'effective-width-development.svg', data['annual'])
        report = dict(schema='ai-race-v11/development-control-report/1',source=binding,
            scientific_valid=False, llm_workers=0, iteration=data['plan']['iteration'],
            planned=data['summary']['planned'],finished=data['summary']['finished'],
            failed=data['summary']['failed'],sources=data['sources'],failures=data['failures'],
            annual_rows=len(data['annual']),owner_rows=len(data['owners']),
            first_passage_rows=len(data['passages']),
            population_note='Political holders include the incumbent. The all-record series also includes the grouped nonvoting residual.',
            threshold_note='Strict 1/HHI < 2 uses exact rational comparisons of stored binary64 shares. Initial-below, crossing, recovery and censoring remain distinct.',
            inference_note='Initial width is the treatment; actual width is endogenous. No path is removed or selected by concentration. These development observations do not confirm H3/H6 or any D/T/H superiority.',
            variants_note='fit0, independent fit1 and action_refinement are separate numerical variants, not independent path replicates.')
        text = ['# Фактическая ширина в диагностических траекториях', '',
            '**Это разработка решателя, а не научный результат сравнения режимов.**', '',
            f"Итерация {report['iteration']}: {report['finished']} из {report['planned']} заданий, ошибок {report['failed']}. Полные траектории содержат конечные состояния всех трёх стран от года 0 до 60.", '',
            'Для каждого года сохранены исходный и текущий D/T/H, стартовая номинальная ширина, фактическое 1/HHI и необработанные доли каждого владельца. Отдельно указаны первое строгое падение ниже 2, последующее восстановление и цензурирование.', '',
            'Начальное n является вмешательством H6. Фактическое сжатие ширины относится к механизму H3; такие пути не исключаются. По одной траектории и неточным функциям продолжения нельзя подтверждать гипотезы.', '',
            'Три варианта (fit0, независимый fit1, расширенный поиск действий) используют парные события и публикуются отдельно. Страны: 0 = США, 1 = Китай, 2 = Россия.', '',
            '## Первое падение ниже 2: focal-страна, fit0', '',
            '| Мир | H | Стартовый режим | n | Начальное 1/HHI | Первый год <2 | 1/HHI в последнем году |',
            '|---|---:|---|---:|---:|---:|---:|']
        for row in data['passages']:
            if row['country'] != 0 or row['variant'] != 'fit0' or row['population'] != 'political_holders':
                continue
            hit = row['first_below_two_year']
            initial = 'нет наблюдения' if row['initial_effective_width'] is None else format(row['initial_effective_width'],'.6g')
            last = 'нет наблюдения' if row['last_effective_width'] is None else format(row['last_effective_width'],'.6g')
            text.append(f"| {row['world_id']} | {row['behavioral_horizon']:g} | {row['initial_family']} | {row['initial_nominal_width']} | {initial} | {hit if hit is not None else 'не наблюдалось'} | {last} |")
        text += ['', '## Данные', '',
            '- `annual-control.csv.gz`: все годы, страны и варианты, обе совокупности держателей.',
            '- `owner-shares.csv.gz`: исходные доли контроля и идентификаторы владельцев/лиц.',
            '- `first-below-two.csv.gz`: порог, восстановление, цензурирование для каждой траектории.',
            '- `path-metrics.csv.gz`: все исходные численные и фискальные счётчики, без объединения вариантов.',
            '- `report.json`: охват, ошибки, контрольные суммы и определения.', '']
        if plot:
            text += ['![Диагностическая фактическая ширина](effective-width-development.svg)', '']
        (out/'README.md').write_text('\n'.join(text), encoding='utf-8')
        filenames = [name for name,_ in names] + ['README.md']
        if plot:
            filenames += ['effective-width-development.svg']
        report['artifacts'] = [dict(file=f,sha256=file_sha256(out/f)) for f in filenames]
        _atomic_json(out/'report.json', report)
        return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--plot',action='store_true')
    args = parser.parse_args(argv)
    result = publish(args.run,args.out,plot=args.plot)
    print({k:result[k] for k in ('planned','finished','failed','annual_rows','owner_rows')})


if __name__ == '__main__':
    main()
