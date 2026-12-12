#!/usr/bin/env python3
"""Publish a deterministic snapshot of completed revised-model experiments.

Incomplete cells are not imputed. The older v10 model is not a data source.
"""
import argparse
import hashlib
import json
from pathlib import Path

FAMILIES = ('D', 'T', 'H')
OBJECTIVES = ('gdp', 'race', 'p5', 'catastrophe')
METRICS = ('mean_gdp', 'growth', 'p5_gdp', 'W', 'win_probability',
           'reach_probability', 'catastrophe', 'capture', 'purges',
           'delegations', 'turnover', 'max_fiscal_error')
CONFIG_KEYS = ('course_rate', 'beta', 'sigma', 'horizon')

def read(path):
    return json.loads(path.read_text(encoding='utf-8'))

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def compact_cell(folder):
    marker = read(folder / 'completed.json')
    if marker.get('status') != 'completed':
        raise ValueError(f'Unfinished cell: {folder}')
    row = read(folder / 'result.json')
    protocol = read(folder / 'protocol.json')
    if marker['source_sha256'] != protocol['source_sha256']:
        raise ValueError(f'Inconsistent source receipt: {folder}')
    raw = folder / row['final_file']
    if raw.exists() and sha(raw) != row['final_sha256']:
        raise ValueError(f'Corrupt final paths: {folder}')
    result = {}
    for objective in OBJECTIVES:
        src = row['objectives'][objective]
        result[objective] = dict(
            regimes={f: {k: src['regimes'][f][k] for k in ('id', 'rule', *METRICS)}
                     for f in FAMILIES},
            H_minus=src['H_minus'],
            hybrid_wins_pointwise=src['hybrid_wins_pointwise'],
            hybrid_wins_familywise=src['hybrid_wins_familywise'],
        )
    return dict(id=row['case'], **{k: row['config'][k] for k in CONFIG_KEYS},
                paths=row['paths'], objectives=result, final_sha256=row['final_sha256'],
                result_sha256=sha(folder / 'result.json'))

def country_cases(root):
    if not (root / 'protocol.json').exists():
        return dict(expected=0, completed=0, cases=[])
    protocol = read(root / 'protocol.json')
    cases = []
    for marker in sorted((root / 'cases').glob('*/completed.json')):
        folder = marker.parent
        receipt = read(marker)
        if receipt['result_sha256'] != sha(folder / 'result.json'):
            raise ValueError(f'Corrupt country result: {folder}')
        row = read(folder / 'result.json')
        if row.get('raw_sha256') != receipt['raw_sha256']:
            raise ValueError(f'Inconsistent country raw receipt: {folder}')
        cases.append(dict(case=row['case'], comparisons=row['comparisons'],
                          compensation_effects=row['compensation_effects'],
                          identity_controls=row['identity_controls'],
                          result_sha256=receipt['result_sha256']))
    manifest = read(root / 'manifest.json') if (root / 'manifest.json').exists() else {}
    expected = manifest.get('cases_expected', len(protocol.get('cases', [])))
    return dict(expected=expected, completed=len(cases), cases=cases)

def duel_data(root):
    folder=root/'duels-baseline'
    if not (folder/'summary.json').exists():
        return None
    summary=read(folder/'summary.json')
    if summary['completed_cases']!=1 or summary['planned_cases']!=1:
        raise ValueError('Expected one completed baseline duel')
    case=summary['cases'][0]['case']
    result_path=folder/case/'result.json'
    result=read(result_path)
    if result['status']!='finished':
        raise ValueError('Unfinished baseline duel')
    for name,digest in result['artifact_sha256'].items():
        if sha(result_path.parent/name)!=digest:
            raise ValueError(f'Corrupt duel artifact: {name}')
    return dict(case=case, matrices=result['matrices'], parameters=result['parameters'],
                candidate_counts_by_objective=result['candidate_counts_by_objective'],
                familywise_profitable=result['familywise_profitable_deviations'],
                pointwise_profitable=result['pointwise_profitable_deviations'],
                deviations=len(result['deviations']),
                hh_gdp_familywise_profitable=sum(x['objective']=='gdp' and x['current_families']==['H','H'] and x['familywise_profitable'] for x in result['deviations']),
                global_nash_proven=result['global_nash_proven'], result_sha256=sha(result_path))

def group_data(root):
    folder=root/'group-robustness'
    if not (folder/'completed.json').exists():
        return None
    marker=read(folder/'completed.json')
    if marker['result_sha256']!=sha(folder/'result.json'):
        raise ValueError('Corrupt group robustness result')
    result=read(folder/'result.json')
    for count,row in result['groups'].items():
        if sha(folder/f'paths-g{count}.npz')!=row['raw_sha256']:
            raise ValueError('Corrupt group robustness paths')
    reoptimized = [compact_cell(p.parent) for p in sorted((root/'study-g5'/'cases').glob('*/completed.json'))]
    if len(reoptimized)>1:
        raise ValueError('Expected only one five-group baseline')
    return dict(paths=result['paths'],scope=result['scope'],groups=result['groups'],
                result_sha256=marker['result_sha256'],
                reoptimized=reoptimized[0] if reoptimized else None)

def supporting_data(root):
    study=root/'study'
    ablations=[compact_cell(p.parent) for p in sorted((study/'ablations').glob('*/completed.json'))]
    fixed=read(study/'fixed-turns.json') if (study/'fixed-turns.json').exists() else None
    purge=read(study/'purge-costs.json') if (study/'purge-costs.json').exists() else None
    return dict(ablations=ablations, ablations_expected=13, fixed_turns=fixed, purge_costs=purge)

def dataset(root):
    study = root / 'study'
    manifest = read(study / 'manifest.json')
    cells = [compact_cell(p.parent) for p in sorted((study / 'cases').glob('*/completed.json'))]
    grid = [{k: c[k] for k in CONFIG_KEYS} for c in manifest['grid']]
    if len(cells) > len(grid):
        raise ValueError('More finished cells than planned')
    keys = lambda c: tuple(c[k] for k in CONFIG_KEYS)
    if len({keys(c) for c in cells}) != len(cells) or not {keys(c) for c in cells} <= {keys(c) for c in grid}:
        raise ValueError('Unexpected or duplicated cell')
    baseline = next((c['id'] for c in cells if keys(c) == keys(manifest['config'])), None)
    if baseline is None:
        raise ValueError('Exhaustive baseline not present')
    audit = read(root / 'numerics' / 'report.json')
    return dict(schema='ai-race.coalition-web.v1', catalog=manifest['catalog'],
                classes=manifest['classes'], grid=grid, completed=len(cells), expected=len(grid),
                baseline=baseline, cells=cells, countries=country_cases(root / 'countries'),
                numerics_passed=bool(audit['passed']), duels=duel_data(root), group_robustness=group_data(root), supporting=supporting_data(root), source='v10_coalition',
                warning='Synthetic rules, not calibrated political regimes. Search is exhaustive only on the finite baseline search sample; grid search is heuristic.')

def render_report(data):
    base = next(c for c in data['cells'] if c['id'] == data['baseline'])
    result = base['objectives']['gdp']
    r = result['regimes']
    def fmt(x): return f'{x:,.3f}'.replace(',', ' ')
    def ci(x): return f"{fmt(x['estimate'])} [{fmt(x['lower'])}; {fmt(x['upper'])}]"
    lines = [
        '# AI Race v10: лидер и коалиция — результаты',
        '',
        'Это пересмотренная спецификация. Исходный v10 и его результаты не изменяются.',
        '',
        f"**Состояние снимка:** {data['completed']} из {data['expected']} ячеек карты; "
        f"{data['countries']['completed']} из {data['countries']['expected']} страновых сценариев.",
        '',
        '## A. Базовый полный перебор',
        '',
        f"Каталог: {data['catalog']} канонических правил ({data['classes']}). "
        f"Финальная независимая выборка: {base['paths']['final']} траекторий.",
        '',
        '| Класс | Рост конечного ВВП | W | Пятый процентиль ВВП | Правило |',
        '| --- | ---: | ---: | ---: | --- |',
    ]
    for f in FAMILIES:
        v=r[f]; q=v['rule']
        rule=f"s={q['s']}; purge={int(q['purge'])}; r={q['r']}; Te={q['te']}; se={q['se']}; tau={q['tau']}; {q['trigger']}"
        lines.append(f"| {f} | {fmt(v['growth'])}× | {fmt(v['W'])} | {fmt(v['p5_gdp'])} | {rule} |")
    lines += [
        '',
        f"Разность конечного ВВП H−D: {ci(result['H_minus']['D'])}; H−T: {ci(result['H_minus']['T'])} (парные 95% интервалы).",
        '',
        f"Относительное преимущество H над D: {(r['H']['mean_gdp']/r['D']['mean_gdp']-1)*100:.2f}%; над T: {(r['H']['mean_gdp']/r['T']['mean_gdp']-1)*100:.2f}%.",
        'Чрезвычайный срок tau=0 означает бессрочные полномочия, если se>0. Нулевой захват конечного делегирования не доказывает отсутствие концентрации власти.',
        '',
        '## B–C. Карта параметров',
        '',
    ]
    for objective in OBJECTIVES:
        rows=[c['objectives'][objective] for c in data['cells']]
        point=sum(x['hybrid_wins_pointwise'] is True for x in rows)
        family=sum(x['hybrid_wins_familywise'] is True for x in rows)
        suffix='; одновременная поправка не вычислялась для P5' if objective=='p5' else f'; с поправкой {family}/{len(rows)}'
        lines.append(f'- {objective}: H превосходит D и T по точечным интервалам в {point}/{len(rows)} завершённых ячеек{suffix}.')
    from collections import Counter
    lines += ['', '| Цель | Численные лидеры завершённых ячеек (включая ничьи) |', '| --- | --- |']
    for objective in OBJECTIVES:
        counts=Counter()
        for cell in data['cells']:
            rr=cell['objectives'][objective]['regimes']
            key={'gdp':'mean_gdp','race':'win_probability','p5':'p5_gdp','catastrophe':'catastrophe'}[objective]
            val=lambda f: -rr[f][key]['estimate'] if objective=='catastrophe' else rr[f][key]
            best=max(val(f) for f in FAMILIES)
            label='='.join(f for f in FAMILIES if abs(val(f)-best)<=1e-10*max(1,abs(best)))
            counts[label]+=1
        lines.append(f"| {objective} | "+', '.join(f'{k}: {v}' for k,v in sorted(counts.items()))+' |')
    support=data['supporting']
    lines+=['',f"Анализ чувствительности: {len(support['ablations'])}/{support['ablations_expected']} повторных отборов при изменённых допущениях."]
    if support['fixed_turns']:
        lines+=['','Фиксированные правила при пяти и десяти экзогенных сменах курса:', '',
                '| Смен | D: рост | T: рост | H: рост |','| --- | ---: | ---: | ---: |']
        for k in (5,10):
            rr={x['family']:x for x in support['fixed_turns']['rows'] if 'family' in x and x['turns']==k}
            lines.append('| '+' | '.join([str(k),*[fmt(rr[f]['growth'])+'×' for f in FAMILIES]])+' |')
    if support['purge_costs']:
        pp=support['purge_costs']['rows']
        lines+=['',f"Чистки: {len(pp)} ячеек сетки цены и силового конкурса. Положительные точечные 95% интервалы эффекта ВВП: {sum(x['paired_gdp']['lower']>0 for x in pp)}; отрицательные: {sum(x['paired_gdp']['upper']<0 for x in pp)}. "
                 'Сравнивается один и тот же лидер с включённым и выключенным правом чистки. Интервалы в этой сетке не скорректированы на множественные сравнения.']
    lines += [
        '',
        'Доли относятся к завершённому набору, не экстраполируются на незавершённые ячейки. Карта использует эвристический поиск, а не исчерпывающий перебор каждого сценария.',
        'При отсутствии наблюдавшихся катастроф показываются ненулевые верхние границы Уилсона. Вырожденный парный t-интервал при отсутствии вариации не является строгим сертификатом отсутствия редкого риска.',
        '',
        '## D. Дуэль режимов и страновые шаблоны',
        '',
        'Шаблоны США, ЕС, России и Китая заданы до просмотра результатов. Экономики сравниваются при равных условиях и отдельно с ресурсными множителями. Компенсация разрешается и запрещается симметрично. Названия стран не влияют на ядро.',
        '',
    ]
    duel=data['duels']
    if duel:
        lines += ['**Дуэль фиксированных D/T/H.** Итоговая независимая выборка: '+str(duel['parameters']['final_paths'])+' траекторий.',
                  '', '| Цель | Эмпирические равновесия 3×3 |', '| --- | --- |']
        for o,m in duel['matrices'].items():
            names=', '.join('/'.join(x['families']) for x in m['empirical_pure_nash']) or 'нет чистых'
            lines.append(f'| {o} | {names} |')
        lines += ['', f"Проверено {duel['deviations']} отклонений; {duel['familywise_profitable']} выгодны с поправкой на множественные сравнения. "
                  'Это локальный поиск отклонений и конечная матрица, а не сертификат глобального равновесия.', '']
    else:
        lines += ['Дуэль новой спецификации не завершена.', '']
    groups=data['group_robustness']
    if groups:
        lines += ['**Тест пяти групп:** фиксированные победители базового поиска, без повторного отбора правил.', '',
                  '| Групп | D: рост | T: рост | H: рост |', '| --- | ---: | ---: | ---: |']
        for count,row in groups['groups'].items():
            values=[fmt(row['regimes'][f]['growth'])+'×' for f in FAMILIES]
            lines.append('| '+' | '.join([count,*values])+' |')
        for count,row in groups['groups'].items():
            lines.append(f"{count} групп: H−T = {ci(row['H_minus']['T'])} (одновременный интервал).")
        lines+=['','Изменение числа групп способно изменить порядок фиксированных правил. Это не сравнение оптимумов классов при пяти группах.','']
    if groups and groups.get('reoptimized'):
        row=groups['reoptimized']['objectives']['gdp']
        lines+=['**Повторная оптимизация при пяти группах:** отдельный перебор каталога и независимая финальная выборка.', '',
                'Рост: '+', '.join(f"{f} {fmt(row['regimes'][f]['growth'])}×" for f in FAMILIES)+'.',
                f"H−T = {ci(row['H_minus']['T'])}; H−D = {ci(row['H_minus']['D'])}.",
                'Это сравнение повторно выбранных правил на базовой точке, а не пятигрупповая карта всех сценариев.', '']
    primary=next((x for x in data['countries']['cases'] if x['case'].get('primary')),None)
    if primary is None:
        lines.append('Основной страновой сценарий пока отсутствует в снимке; не ранжируем страны по промежуточным ячейкам.')
    else:
        lines += ['Основной равноресурсный сценарий, компенсация разрешена:', '',
                  '| Пара | Рост A | Рост B | W A | W B | Разность GDP, одновременный 95% интервал |',
                  '| --- | ---: | ---: | ---: | ---: | --- |']
        for c in primary['comparisons']:
            if c['suite']!='main' or not c['compensation_enabled']:continue
            a,b=c['a_summary'],c['b_summary']
            lines.append(f"| {c['a']} / {c['b']} | {fmt(a['mean_growth_multiple'])}× | {fmt(b['mean_growth_multiple'])}× | {fmt(a['mean_W'])} | {fmt(b['mean_W'])} | {ci(c['a_minus_b']['gdp']['simultaneous'])} |")
        lines+=['','Это результаты условных пар шаблонов; не единый рейтинг стран. Смена конкретных правил и ресурсных множителей исследуется отдельно.']
        lines+=['','**Компенсация:** отдельно для каждого шаблона, по трём основным соперникам. Диапазон точечных эффектов на конечный ВВП, число положительных и отрицательных одновременных интервалов (из трёх; не объединённая статистическая оценка).','',
                '| Шаблон | Диапазон эффекта GDP (вкл. − выкл.) | Положительных | Отрицательных |','| --- | --- | ---: | ---: |']
        for country in ('USA','EU','RUS','CHN'):
            xs=[x['on_minus_off']['gdp'] for x in primary['compensation_effects'] if x['suite']=='main' and x['affected_country']==country]
            if xs:
                lines.append(f"| {country} | {fmt(min(x['estimate'] for x in xs))} … {fmt(max(x['estimate'] for x in xs))} | {sum(x['simultaneous']['lower']>0 for x in xs)} | {sum(x['simultaneous']['upper']<0 for x in xs)} |")

    lines += [
        '',
        '## E. Узкая ставка России',
        '',
        'Отдельный синтетический эксперимент с исходным разрывом и узкой целью приведён в [v10-russia.md](v10-russia.md). Его W — входной параметр сценария, не измеренная воля реальной страны; не переносим значение W из другой политической модели без проверки совместимости.',
        '',
        '## Проверки и воспроизведение',
        '',
        f"Две версии NumPy: {'проверка пройдена' if data['numerics_passed'] else 'проверка не пройдена'}. "
        'Финальные показатели проверяются независимым скриптом на сохранённых массивах, включая парные интервалы, баланс и SHA-256.',
        '',
        '```bash',
        'python scripts/audit_v10_coalition_results.py',
        'python scripts/render_v10_coalition.py',
        '```',
        '',
        '[Математика](v10-coalition-model.md) · [Протокол стран](v10-country-protocol.md) · [Источники институциональных шаблонов](v10-country-evidence.md).',
        '',
        'Ни полный перебор конечной поисковой выборки, ни парные интервалы не доказывают глобальную оптимальность или эмпирическое преимущество политического строя.',
    ]
    return '\n'.join(lines)+'\n'

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('benchmarks/v10-coalition'))
    parser.add_argument('--output', type=Path, default=Path('v10-site/coalition/data.json'))
    parser.add_argument('--report', type=Path, default=Path('docs/v10-coalition-results.md'))
    args = parser.parse_args()
    data = dataset(args.root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.output.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':'))+'\n', encoding='utf-8')
    tmp.replace(args.output)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(render_report(data), encoding='utf-8')
    print(json.dumps(dict(completed=data['completed'], expected=data['expected'],
                          country_completed=data['countries']['completed'], output=str(args.output))))

if __name__ == '__main__':
    main()
