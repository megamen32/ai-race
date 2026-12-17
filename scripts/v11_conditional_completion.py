"""Keep failed validation paths visible while training on complete fit streams.

This is exclusively a development continuation rule. It never certifies a
conditional forecast: one unresolved holdout forces every eligibility flag off.
Failures in fit0/fit1, missing jobs and unverifiable transport remain fatal.
"""
from pathlib import Path
import gzip

from versions.v11.engine import object_sha256,strict_json,file_sha256

CONTRACT='complete_training_unresolved_holdout_development_v1'


def unresolved_holdout_cases(plan,summary,allow=False):
    requests=plan.get('requests',[])
    receipts=summary.get('receipts',[])
    wanted={r['CaseID']:r for r in requests}
    seen={r['case_id']:r for r in receipts}
    digest=object_sha256(plan)
    if (len(wanted)!=len(requests) or len(seen)!=len(receipts) or set(wanted)!=set(seen)
            or summary.get('planned')!=len(requests) or summary.get('finished')!=len(requests)
            or summary.get('plan_sha256')!=digest or summary.get('scientific_valid') is not False):
        raise ValueError('Development continuation requires every original case and its immutable denominator')
    failed=[r for r in receipts if r.get('status')!='complete']
    if summary.get('failed')!=len(failed):
        raise ValueError('Failed conditional denominator changed')
    if failed and not allow:
        raise ValueError('Unresolved holdout continuation requires explicit development scope')
    unresolved=[]
    for receipt in receipts:
        request=wanted[receipt['case_id']]
        if (receipt.get('plan_sha256')!=digest or
                receipt.get('native_sha256')!=plan['native']['native_sha256']):
            raise ValueError('Conditional receipt lost its source provenance')
        if receipt.get('status')=='complete':
            continue
        if (receipt.get('status')!='failed' or request.get('Split')!='holdout'
                or receipt.get('split')!='holdout' or not receipt.get('failure')
                or receipt.get('scientific_valid') is not False):
            raise ValueError('Incomplete training or transport cannot use holdout-only continuation')
        unresolved.append(dict(case_id=receipt['case_id'],world_id=request['WorldID'],
            width=request['Width'],horizon=int(request['Parameters']['H']),
            split='holdout',status='unresolved',failure=receipt['failure'],
            native_sha256=receipt['native_sha256'],
            request_sha256=receipt['request_sha256'],gzip_sha256=receipt['gzip_sha256'],
            retained_partial_rows=receipt.get('rows',0)))
    return sorted(unresolved,key=lambda r:r['case_id'])


def check_unresolved_report(folder,summary,report):
    """Verify the complete failed-case ledger before continuing development."""
    folder=Path(folder)
    try:
        plan=strict_json((folder/'plan.json').read_bytes())
    except (OSError,ValueError) as error:
        raise ValueError('Missing source manifest for failed holdout') from error
    unresolved=unresolved_holdout_cases(plan,summary,allow=True)
    if (not unresolved or report.get('development_continuation_contract')!=CONTRACT
            or report.get('unresolved_holdout')!=unresolved
            or report.get('holdout_complete') is not False
            or report.get('independent_holdout_precision_passed') is not False
            or report.get('coverage_passed') is not False
            or report.get('scientific_valid') is not False
            or any(c.get('precision_passed') is not False for c in report.get('checks',[]))):
        raise ValueError('An unresolved holdout was hidden or promoted')
    requests={r['CaseID']:r for r in plan['requests']}
    for row in unresolved:
        path=folder/'cases'/row['case_id']/'result.json.gz'
        if file_sha256(path)!=row['gzip_sha256']:
            raise ValueError('Failed holdout payload changed')
        value=strict_json(gzip.decompress(path.read_bytes()))
        request=requests[row['case_id']]
        if (value.get('Status')!='failed' or value.get('Failure')!=row['failure']
                or any(value.get(k) is not False for k in ('Scientific','PosteriorCalibrated','FullSolverBenchmark'))
                or any(value.get(k)!=request[k] for k in ('CaseID','WorldID','PathID','Split','Width','Iteration'))
                or value.get('EffectiveWidths')!=request['Widths']):
            raise ValueError('Failed holdout lost its original identity, scope or cause')
    return unresolved
