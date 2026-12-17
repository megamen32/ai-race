#!/usr/bin/env python3
"""Finish a frozen numerical development series with a read-only evidence audit.

The observer waits without an LLM, checks every expected corrected-stage slot,
and writes a report even when accuracy was not reached. It cannot run scientific
batches, reduce a denominator, change a tolerance or certify the full study.
"""
from __future__ import annotations
import argparse
from collections import Counter
import datetime
import hashlib
import json
from pathlib import Path
import sys
import time
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from versions.v11.engine import strict_json,object_sha256,file_sha256,_atomic_json,_atomic_bytes,_exclusive_lock

FINISHED={
    'checkpoints':'all_iteration_checkpoints_complete',
    'policy_diagnostics':'all_iteration_diagnostics_complete',
    'opening_audits':'all_declared_opening_audits_complete',
    'recovery_comparison':'all_cases_compared'}
FAILED={'blocked_by_recorded_numerical_failure','source_pipeline_failed','blocked_by_recorded_audit_failure'}
OBSERVERS={'checkpoints':'checkpoint-audits','policy_diagnostics':'policy-diagnostics','opening_audits':'opening-audits','recovery_comparison':'control-recovery-comparison'}

def finalization_state(pipeline,observers):
    """No final report while a required dependent stage is still waiting."""
    status=pipeline.get('status')
    if status in FAILED:return 'blocked'
    if status!='development_iteration_limit_reached':return 'waiting'
    states=[observers.get(name,{}).get('status') for name in FINISHED]
    if any(value in FAILED for value in states):return 'blocked'
    if all(observers.get(name,{}).get('status')==wanted for name,wanted in FINISHED.items()):
        return 'ready'
    return 'waiting'

def expected_stage_counts(start,cap,paths,checkpoint_paths,diagnostic_paths,opening_iterations,draws,chunk):
    if not 1<=start<=cap<=20 or min(paths,checkpoint_paths,diagnostic_paths,draws,chunk)<1 or draws%chunk:
        raise ValueError('Invalid frozen numerical series dimensions')
    if opening_iterations!=[4,20] or cap!=20 or draws!=128:
        raise ValueError('The declared two opening looks and original iteration cap must be preserved')
    result=[]
    for iteration in range(start,cap+1):
        for kind,count in [('conditional',5760*paths),('continuation',1152*paths),
                           ('checkpoints',90*checkpoint_paths),('policy_diagnostics',54*diagnostic_paths)]:
            result.append(dict(kind=kind,iteration=iteration,expected=count))
    result += [dict(kind='opening_audits',iteration=i,expected=18*draws//chunk) for i in opening_iterations]
    return result

def compact_precision(report,kind):
    if report.get('scientific_valid') is not False:
        raise ValueError('Development evidence was promoted to science')
    if kind in ('conditional','continuation'):
        checks=list(report['checks'])
        if kind=='continuation':checks+=report['strata']
        flags=[c['precision_passed'] for c in checks]
        required=bool(checks) and all(flags)
        if kind=='conditional':required=required and report.get('coverage_passed') is True
        declared=report['independent_holdout_precision_passed']
    elif kind=='checkpoints':
        checks=report['checks'];flags=[c['sampled_precision_passed'] for c in checks]
        required=report['failed']==0 and bool(checks) and all(flags)
        declared=report['sampled_precision_passed']
    elif kind=='opening_audits':
        roots=report['roots']
        if (len(roots)!=18 or report['complete_information_sets']!=18
                or any(root['posterior_draws']!=128 for root in roots)):
            raise ValueError('Opening report lost an information set or posterior draw')
        checks=[check for root in roots for check in root['checks']]
        flags=[c['sampled_error_within_tolerance'] for c in checks]
        declared=report['sampled_precision_passed']
        required=not report['failed_cases'] and bool(checks) and all(flags)
    else:return dict(checked=0,passed=0,precision_passed=None)
    if any(type(x) is not bool for x in flags) or type(declared) is not bool:
        raise ValueError('Accuracy flags must be explicit booleans')
    if declared!=required:
        raise ValueError('Accuracy flag contradicts preserved check rows')
    clusters=[r['independent_path_clusters'] for r in checks if 'independent_path_clusters' in r]
    return dict(checked=len(checks),passed=sum(flags),precision_passed=declared,
        minimum_independent_clusters=min(clusters) if clusters else None,
        maximum_independent_clusters=max(clusters) if clusters else None)

def read_json(path):
    return strict_json(Path(path).read_bytes())

def stage_directory(base,spec):
    iteration=f"iteration-{spec['iteration']:02d}"
    if spec['kind'] in ('conditional','continuation'):
        return base/'pipeline'/iteration/spec['kind']
    return base/OBSERVERS[spec['kind']]/iteration

def verify_case_receipts(folder,plan,summary,expected,native_sha,economic):
    if plan.get('scientific_valid') is not False or summary.get('scientific_valid') is not False:
        raise ValueError('Numerical scope changed')
    if plan['native']['native_sha256']!=native_sha or summary['plan_sha256']!=object_sha256(plan):
        raise ValueError('Stage manifest/native identity changed')
    requests=plan.get('requests')
    if requests is None:requests=[entry['request'] for entry in plan['entries']]
    ids=[r['CaseID'] for r in requests]
    if len(ids)!=expected or len(set(ids))!=expected or summary['planned']!=expected:
        raise ValueError('Declared case denominator changed')
    requests_by_id=dict(zip(ids,requests))
    found=list((folder/'cases').glob('*/receipt.json'))
    by_id={}
    for path in found:
        receipt=read_json(path);case=receipt.get('case_id')
        if case in by_id or case not in requests_by_id or path.parent.name!=case:
            raise ValueError('Unknown or duplicate case receipt')
        if (receipt.get('plan_sha256')!=summary['plan_sha256'] or
                receipt.get('native_sha256')!=native_sha or receipt.get('scientific_valid') is not False):
            raise ValueError('Case receipt changed source or scope')
        request=dict(requests_by_id[case])
        if 'Economic' not in request:request['Economic']=economic
        if receipt.get('request_sha256')!=object_sha256(request):
            raise ValueError('Case request differs from the frozen source manifest')
        payload=path.parent/'result.json.gz'
        if receipt.get('gzip_sha256')!=file_sha256(payload):
            raise ValueError('Case payload is missing or changed')
        if receipt.get('status') not in ('complete','failed'):
            raise ValueError('Unexpected numerical case disposition')
        by_id[case]=receipt
    failures=[dict(case_id=k,failure=v.get('failure')) for k,v in sorted(by_id.items()) if v['status']!='complete']
    if len(by_id)!=summary['finished'] or len(failures)!=summary['failed']:
        raise ValueError('Summary differs from retained numerical case receipts')
    return dict(planned=expected,finished=len(by_id),failed=len(failures),
        complete=len(by_id)==expected and not failures,failures=failures,
        plan_sha256=summary['plan_sha256'],summary_sha256=file_sha256(folder/'summary.json'))

def verify_fit_artifacts(folder,kind,summary):
    report_path=folder/'fits/report.json';report=read_json(report_path)
    if (report.get('schema')!=f'ai-race-v11/{kind}-fit-report/1'
            or report.get('scientific_valid') is not False
            or report.get('training_manifest_sha256')!=summary['plan_sha256']):
        raise ValueError('Fitted report changed its scope or training manifest')
    if kind=='conditional':
        index=read_json(folder/'fits/policies-index.json')
        if (index.get('schema')!='ai-race-v11/conditional-policy-index/1'
                or index.get('scientific_valid') is not False
                or index.get('training_manifest_sha256')!=summary['plan_sha256']
                or index.get('report_sha256')!=file_sha256(report_path)):
            raise ValueError('Policy index differs from its fitted report')
        entries=index['policies']
    else:entries=report['artifacts']
    if (len(entries)!=6 or {(r['horizon'],r['split']) for r in entries}
            !={(h,s) for h in (6,12,24) for s in ('fit0','fit1')}):
        raise ValueError('Missing independent fit/horizon artifact')
    for item in entries:
        name=item['path']
        if not isinstance(name,str) or Path(name).name!=name:
            raise ValueError('Model path escapes its declared directory')
        if file_sha256(folder/'fits'/name)!=item['sha256']:
            raise ValueError('Changed or missing fitted model')
    return report_path

def verify_stage(base,spec,native_sha,economic):
    folder=stage_directory(base,spec)
    row=dict(**spec,directory=str(folder),complete=False)
    if not (folder/'summary.json').exists():
        progress=read_json(folder/'progress.json') if (folder/'progress.json').exists() else {}
        row.update(status='not_complete',finished=progress.get('finished',0),failed=progress.get('failed',0))
        return row
    summary=read_json(folder/'summary.json');plan=read_json(folder/'plan.json')
    row.update(verify_case_receipts(folder,plan,summary,spec['expected'],native_sha,economic))
    kind=spec['kind']
    if not row['complete']:
        row['status']='recorded_case_failure_or_incomplete'
        return row
    if kind in ('conditional','continuation'):
        report_path=verify_fit_artifacts(folder,kind,summary)
    elif kind=='opening_audits':
        report_path=folder/'report.json'
    else:report_path=folder/'summary.json'
    report=read_json(report_path)
    row['accuracy']=compact_precision(report,kind)
    row.update(status='verified',report_sha256=file_sha256(report_path))
    return row

def source_identity(base):
    recovery=read_json(base/'recovery.json')
    pipeline=read_json(base/'pipeline/plan.json')
    source=Path(recovery['source'])
    native=pipeline['native']
    if (recovery['scientific_valid'] is not False or pipeline['scientific_valid'] is not False
            or recovery['llm_workers']!=0 or pipeline['llm_workers']!=0):
        raise ValueError('Observer cannot certify another execution scope')
    if (pipeline['start_iteration']!=recovery['start_iteration'] or
            pipeline['iterations']!=recovery['iteration_cap'] or pipeline['reporting_years']!=60
            or pipeline['root_years']!=[0,10,20,40,59] or pipeline['paths_per_cell']!=recovery['paths_per_cell']):
        raise ValueError('Frozen trajectory or iteration scope changed')
    if native['native_sha256']!=recovery['native_sha256'] or file_sha256(recovery['native_binary'])!=recovery['native_sha256']:
        raise ValueError('Executable changed')
    build=native['build_receipt']
    if build['native_sha256']!=recovery['native_sha256']:
        raise ValueError('Build receipt differs')
    for name,digest in build['build_inputs']['source_sha256'].items():
        if file_sha256(source/'versions/v11/native'/name)!=digest:raise ValueError('Pinned native source changed: '+name)
    for name,digest in pipeline['scripts'].items():
        if file_sha256(source/'scripts'/name)!=digest:raise ValueError('Pinned pipeline source changed: '+name)
    checkpoints=read_json(base/'checkpoint-audits/supervisor-plan.json')
    diagnostics=read_json(base/'policy-diagnostics/supervisor-plan.json')
    opening=read_json(base/'opening-audits/schedule.json')
    for plan in [checkpoints,diagnostics,opening]:
        if plan['native']['native_sha256']!=recovery['native_sha256']:raise ValueError('Audit source differs')
    if opening['family_looks']!=2:raise ValueError('Opening multiplicity plan changed')
    specs=expected_stage_counts(pipeline['start_iteration'],pipeline['iterations'],pipeline['paths_per_cell'],
        checkpoints['paths'],diagnostics['paths'],opening['iterations'],opening['draws'],opening['chunk'])
    return recovery,pipeline,specs,read_json(source/'versions/v11/inputs/economic-input.json')

def verdict(rows,phase):
    complete=bool(rows) and all(row.get('complete') is True for row in rows)
    checks=[row.get('accuracy',{}) for row in rows if row['kind']!='policy_diagnostics']
    final=[row for row in rows if row.get('iteration')==20 and row['kind']!='policy_diagnostics']
    required={'conditional','continuation','checkpoints','opening_audits'}
    accuracy=(complete and len(final)==len(required) and {r['kind'] for r in final}==required
        and all(r.get('accuracy',{}).get('precision_passed') is True for r in final))
    historical=complete and bool(checks) and all(c.get('precision_passed') is True for c in checks)
    status='numerical_series_incomplete'
    if phase=='blocked':status='blocked_by_recorded_failure'
    elif complete:
        status='numerical_audits_complete_precision_passed' if accuracy else 'numerical_audits_complete_precision_not_established'
    return dict(status=status,numerical_series_complete=complete,final_recorded_precision_checks_passed=accuracy,
        all_recorded_precision_checks_passed=historical,
        scientific_valid=False,full_study_complete=False,
        interpretation='Numerical development and its declared diagnostic audits only. Production posterior, full G3/refinement, qualifying benchmark, power pilot and final confirmation remain separate gates.')

def render(report):
    result=report['conclusion']
    text=['# Итог численной серии v11', '',f"Проверено: {report['checked_moscow']}.", '',
        f"**Статус: {result['status']}.**",'',
        'Эта квитанция относится к численной разработке и её объявленным аудитам. '
        'Она не является завершением научного исследования или подтверждением превосходства D/T/H.',
        '',f"Исходники расчёта: {report['source_commit']}.",
        f"SHA256 ядра: {report['native_sha256']}.",'',
        '| Итерация | Этап | Завершено / ожидается | Ошибок | Проверки точности |',
        '| --- | --- | ---: | ---: | ---: |']
    for row in report['stages']:
        c=row.get('accuracy',{});accuracy=f"{c['passed']}/{c['checked']}" if c.get('checked') else '—'
        text.append(f"| {row['iteration']} | {row['kind']} | {row.get('finished',0)}/{row['expected']} | {row.get('failed',0)} | {accuracy} |")
    text+=['','Все ожидаемые задания сохраняют исходные знаменатели. Полные стадии проверены по '
        'манифестам, точным запросам, квитанциям и SHA256 каждого сжатого результата. '
        'Подгонки проверены вместе с шестью независимыми модельными артефактами.','',
        'Число успешных вычислений не заменяет проверку точности. Порог 0,5% и остальные '
        'зарегистрированные допуски не изменены. Итерационный предел 20 не выдаётся за сходимость.']
    comparison=report.get('recovery_comparison',{})
    text+=['','## Изменения после исправления чисел','']
    if comparison.get('complete'):
        text.append('Сопоставлены все 5760 одинаковых исходных запросов Q5. Распределение результатов: '
                    +json.dumps(comparison['dispositions'],ensure_ascii=False)+'.')
        text.append('Список изменившихся заданий: '+comparison['changed_cases']+'.')
    else:
        text.append('Сопоставление не завершено или его свидетельства не проверены: '
                    +str(comparison.get('failure') or comparison.get('status'))+'.')
    sparse=[r for r in report['stages'] if r.get('accuracy',{}).get('minimum_independent_clusters') is not None
            and r['accuracy']['minimum_independent_clusters']<128]
    if sparse:
        text+=['','**Ограничение точности:** в '+str(len(sparse))+' отчётах есть страты с менее чем '
            '128 независимыми кластерами пути. Эта разработочная серия не может удостоверить '
            'точность по таким стратам, даже при полном завершении всех её заданий.']
    damaged=[r for r in report['stages'] if r.get('evidence_error')]
    if damaged:
        text+=['','## Непроверенные свидетельства','']
        text += [f"- Итерация {r['iteration']}, {r['kind']}: {r['evidence_error']}" for r in damaged]
    failures=[(r,f) for r in report['stages'] for f in r.get('failures',[])]
    if failures:
        text+=['','## Сохранённые ошибки','']
        text += [f"- Итерация {r['iteration']}, {r['kind']}, {f['case_id']}: {f['failure']}" for r,f in failures]
    text+=['','Полная машиночитаемая таблица, контрольные суммы и состояние всех зависимостей '
           'находятся в report.json рядом с этим файлом.']
    return '\n'.join(text)+'\n'

def state_snapshot(base):
    pipeline=read_json(base/'pipeline/progress.json')
    observers={}
    for name,folder in OBSERVERS.items():
        p=base/folder/'progress.json'
        observers[name]=read_json(p) if p.exists() else {}
    return pipeline,observers

def verify_recovery_comparison(base,native_sha):
    folder=base/'control-recovery-comparison'
    progress=read_json(folder/'progress.json')
    if progress.get('status')!='all_cases_compared':
        return dict(complete=False,status=progress.get('status'),failure=progress.get('failure'))
    report=read_json(folder/'summary.json')
    if (report.get('scientific_valid') is not False or report['paired_requests']!=5760
            or report['changed_request_payloads']!=0 or report['new_native_sha256']!=native_sha
            or report['new_plan_sha256']!=object_sha256(read_json(base/'pipeline/iteration-05/conditional/plan.json'))
            or sum(report['dispositions'].values())!=5760):
        raise ValueError('Recovery comparison differs from the complete corrected cohort')
    for file,key in [('case-comparisons.jsonl.gz','case_comparisons_sha256'),('changed-cases.csv','changed_cases_sha256')]:
        if file_sha256(folder/file)!=report[key]:raise ValueError('Recovery comparison artifact changed')
    return dict(complete=True,summary_sha256=file_sha256(folder/'summary.json'),
        paired_requests=5760,dispositions=report['dispositions'],
        old_native_sha256=report['old_native_sha256'],new_native_sha256=report['new_native_sha256'],
        changed_cases=str(folder/'changed-cases.csv'))

def finalize(base,out,phase,pipeline_state,observer_states):
    recovery,pipeline,specs,economic=source_identity(base)
    rows=[]
    for spec in specs:
        try:
            row=verify_stage(base,spec,recovery['native_sha256'],economic)
        except (OSError,ValueError,KeyError,TypeError) as error:
            row=dict(**spec,directory=str(stage_directory(base,spec)),complete=False,
                status='evidence_validation_failed',evidence_error=str(error))
        rows.append(row)
        _atomic_json(out/'progress.json',dict(status='verifying_retained_evidence',
            checked_stages=len(rows),expected_stages=len(specs),scientific_valid=False,llm_workers=0))
    try:
        comparison=verify_recovery_comparison(base,recovery['native_sha256'])
    except (OSError,ValueError,KeyError,TypeError) as error:
        comparison=dict(complete=False,status='evidence_validation_failed',failure=str(error))
    report=dict(schema='ai-race-v11/numerical-series-final-audit/1',
        checked_moscow=datetime.datetime.now(ZoneInfo('Europe/Moscow')).isoformat(timespec='seconds'),
        source_commit=recovery['source_commit'],native_sha256=recovery['native_sha256'],
        pipeline_plan_sha256=object_sha256(pipeline),expected_stage_count=len(specs),
        expected_case_count=sum(r['expected'] for r in specs),stages=rows,
        source_states=dict(pipeline=pipeline_state,**observer_states),recovery_comparison=comparison,
        conclusion=verdict(rows,'blocked' if not comparison['complete'] else phase),
        scientific_valid=False,llm_workers=0)
    _atomic_json(out/'report.json',report)
    _atomic_bytes(out/'report.md',render(report).encode())
    _atomic_json(out/'report-receipt.json',dict(schema='ai-race-v11/numerical-report-receipt/1',
        report_status='report_written',report_sha256=file_sha256(out/'report.json'),
        markdown_sha256=file_sha256(out/'report.md'),**report['conclusion']))
    _atomic_json(out/'progress.json',dict(report_status='report_written',**report['conclusion'],llm_workers=0))
    return report

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run-base',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--wait',action='store_true')
    a=p.parse_args(argv);base=a.run_base.resolve();out=a.out.resolve();out.mkdir(parents=True,exist_ok=True)
    with _exclusive_lock(out/'observer.lock'):
        while True:
            pipeline,observers=state_snapshot(base)
            phase=finalization_state(pipeline,observers)
            _atomic_json(out/'progress.json',dict(status='waiting_for_numerical_series' if phase=='waiting' else 'ready_to_verify',
                phase=phase,iteration=pipeline.get('iteration'),stage=pipeline.get('current_stage'),
                updated_unix=time.time(),scientific_valid=False,llm_workers=0))
            if phase!='waiting':
                try:
                    report=finalize(base,out,phase,pipeline,observers)
                except (OSError,ValueError,KeyError,TypeError) as error:
                    result=dict(status='source_evidence_validation_failed',failure=str(error),
                        scientific_valid=False,full_study_complete=False,llm_workers=0)
                    _atomic_json(out/'report-error.json',result)
                    _atomic_json(out/'progress.json',result)
                    print(json.dumps(result,ensure_ascii=False),flush=True)
                    return 2
                print(json.dumps(report['conclusion'],ensure_ascii=False),flush=True)
                return 0
            if not a.wait:return 0
            time.sleep(20)
if __name__=='__main__':raise SystemExit(main())
