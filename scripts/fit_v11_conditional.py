#!/usr/bin/env python3
"""Fit independent conditional private-utility models and expose all audit gaps."""
from __future__ import annotations
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import sklearn
from sklearn.ensemble import ExtraTreesRegressor

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
from versions.v11.engine import file_sha256,object_sha256,strict_json,_atomic_bytes,_atomic_json,_immutable_json,_exclusive_lock
from fit_v11_continuation import export_forest,exported_predictions,cluster_summary
from v11_feature_rows import FeatureRowStore,native_bounded_leaf_size
from v11_conditional_completion import CONTRACT,unresolved_holdout_cases
from run_v11_conditional_training import validate as validate_conditional

STAGES=['rights','autonomy','proposal','power:emergency_expiry','power:election','power:amendment','power:ordinary']

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',required=True,type=Path);parser.add_argument('--out',required=True,type=Path);parser.add_argument('--native-bin',required=True,type=Path)
    parser.add_argument('--allow-unresolved-holdout',action='store_true')
    args=parser.parse_args(argv);run,out=args.run.resolve(),args.out.resolve();out.mkdir(parents=True,exist_ok=True)
    with _exclusive_lock(out/'fit.lock'), FeatureRowStore(out) as feature_store:
        plan=strict_json((run/'plan.json').read_bytes());manifest_sha=object_sha256(plan)
        summary=strict_json((run/'summary.json').read_bytes());native=args.native_bin.resolve()
        if file_sha256(native)!=plan['native']['native_sha256']:raise ValueError('Fitting verifier differs from the frozen training executable')
        unresolved=unresolved_holdout_cases(plan,summary,allow=args.allow_unresolved_holdout)
        requests={r['CaseID']:r for r in plan['requests']}
        data={};names={};policy_ids={};coverage=Counter()
        for receipt in summary['receipts']:
            path=run/'cases'/receipt['case_id']/'result.json.gz'
            if file_sha256(path)!=receipt['gzip_sha256'] or receipt['native_sha256']!=plan['native']['native_sha256']:raise ValueError('Conditional payload or native provenance changed')
            value=strict_json(gzip.decompress(path.read_bytes()))
            validate_conditional(requests[receipt['case_id']],value)
            if value['Status']!=receipt['status']:raise ValueError('Conditional receipt completion changed')
            # No partial failed path is scored as an independent holdout. Its
            # original case and failure remain in the full denominator below.
            if value['Status']=='failed':
                if value['Split']!='holdout' or not unresolved:raise ValueError('Incomplete fit stream')
                continue
            h,split=value['BehavioralHorizon'],value['Split']
            if h not in (6,12,24) or split not in ('fit0','fit1','holdout'):raise ValueError('Unknown horizon or independent stream')
            if h in policy_ids and policy_ids[h]!=value['Provider']:raise ValueError('Different future policies were pooled at one horizon')
            policy_ids[h]=value['Provider']
            for domain,key in [('base','BaseFeatureNames'),('investment','InvestmentFeatureNames'),('power','PowerFeatureNames')]:
                if value[key]:
                    if domain in names and names[domain]!=value[key]:raise ValueError('Conditional feature schema changed')
                    names[domain]=value[key]
            for row in value['Rows']:
                stage=row['Key']['Stage'];domain='power' if stage.startswith('power:') else 'investment'
                if stage not in STAGES:raise ValueError('Unknown training stage')
                if (h,split,domain) not in data:
                    prefix=f'H{h}-{split}-{domain}'
                    data[(h,split,domain)]=dict(base=feature_store.new(prefix+'-base'),
                        action=feature_store.new(prefix+'-action'),zero=feature_store.new(prefix+'-zero'),
                        baseline=[],gain=[],scale=[],potential=[],cluster=[],stratum=[])
                block=data[(h,split,domain)]
                block['base'].append(row['BaseFeatures']);block['action'].append(row['ActionFeatures']);block['zero'].append(row['BaselineActionFeatures'])
                block['baseline'].append((row['BaselineValue']-row['Potential'])/row['Scale']);block['gain'].append(row['Gain']/row['Scale'])
                block['scale'].append(row['Scale']);block['potential'].append(row['Potential']);block['cluster'].append((value['WorldID'],value['PathID']))
                block['stratum'].append((stage,value['Width'],row['Key']['Country'],row['Key']['GlobalYear']//20))
                coverage[(h,split,stage)]+=1
        for h in (6,12,24):
            for split in ('fit0','fit1','holdout'):
                for domain in ('investment','power'):
                    if (h,split,domain) not in data:raise ValueError('Conditional integration prefix is too small to fit every horizon and independent stream')
        configuration=dict(schema='ai-race-v11/conditional-fit-plan/1',training_manifest_sha256=manifest_sha,algorithm='ExtraTreesRegressor',sklearn_version=sklearn.__version__,numpy_version=np.__version__,parameters=dict(n_estimators=64,max_depth=20,min_samples_leaf=8,max_features=.5,bootstrap=False),source_sha256=file_sha256(__file__),policy_ids=policy_ids,scope='development approximate conditional private utilities',stage_pooling='shared investment and power forests; explicit agenda stage in every state; empty stages remain uncovered in the audit')
        configuration['development_continuation_contract']=CONTRACT if unresolved else None
        configuration['unresolved_holdout']=unresolved
        configuration['completion_helper_sha256']=file_sha256(ROOT/'scripts/v11_conditional_completion.py')
        configuration['feature_storage']=dict(dtype='float32',conversion='same conversion already performed by the tree learner',
            helper_sha256=file_sha256(ROOT/'scripts/v11_feature_rows.py'))
        configuration['model_parameters']={f'H{h}-{s}-{d}-{target}':dict(configuration['parameters'],
            min_samples_leaf=native_bounded_leaf_size(len(data[(h,s,d)]['baseline'])*(2 if target=='gain' else 1)))
            for h in (6,12,24) for s in ('fit0','fit1') for d in ('investment','power') for target in ('baseline','gain')}
        _immutable_json(out/'fit-plan.json',configuration)
        models={};forests={};transport=[]
        for h in (6,12,24):
            for fold in (0,1):
                split=f'fit{fold}'
                for di,domain in enumerate(('investment','power')):
                    block=data[(h,split,domain)]
                    base=np.asarray(block['base'],dtype=np.float32);action=np.asarray(block['action']);zero=np.asarray(block['zero'])
                    for ti,target in enumerate(('baseline','gain')):
                        if target=='baseline':x=base;y=np.asarray(block['baseline']);feature_names=names['base']
                        else:
                            x=np.concatenate((np.concatenate((base,action),axis=1),np.concatenate((base,zero),axis=1)),axis=0)
                            y=np.concatenate((np.asarray(block['gain']),np.zeros(len(base))));feature_names=names['base']+names[domain]
                        if not np.isfinite(x).all() or not np.isfinite(y).all():raise ValueError('Nonfinite conditional fitting inputs')
                        estimator=ExtraTreesRegressor(**configuration['model_parameters'][f'H{h}-{split}-{domain}-{target}'],random_state=782316+1000*h+100*fold+10*di+ti,n_jobs=8).fit(x,y)
                        artifact=export_forest(estimator,feature_names,h,split,manifest_sha,policy_ids[h])
                        artifact['Target']='stage_baseline_relative_residual' if target=='baseline' else 'paired_action_relative_gain'
                        probe=x[:min(128,len(x))];expected=estimator.predict(probe);mapped=exported_predictions(artifact,probe)
                        response=subprocess.run([str(native),'predict-value-forest'],input=json.dumps(dict(Artifact=artifact,Features=probe.tolist()),separators=(',',':')).encode(),capture_output=True,check=True,timeout=180)
                        checked=strict_json(response.stdout);native_values=np.asarray(checked['Values'])
                        if checked['Scientific'] is not False or not np.allclose(expected,mapped,atol=2e-13,rtol=2e-13) or not np.allclose(expected,native_values,atol=2e-13,rtol=2e-13):raise ValueError('Conditional forest export/native predictions differ')
                        key=h,split,domain,target;models[key]=estimator;forests[key]=artifact
                        transport.append(dict(horizon=h,split=split,domain=domain,target=target,rows=len(y),maximum_native_error=float(np.max(np.abs(expected-native_values)))))
        policies=[]
        for h in (6,12,24):
            for split in ('fit0','fit1'):
                stages={}
                for stage in STAGES:
                    domain='power' if stage.startswith('power:') else 'investment'
                    stages[stage]=dict(Baseline=forests[(h,split,domain,'baseline')],Gain=forests[(h,split,domain,'gain')])
                artifact=dict(Schema='ai-race-v11/conditional-policy/1',Scope='development',TrainingSplit=split,TrainingManifestSHA256=manifest_sha,FuturePolicyID=policy_ids[h],BehavioralHorizon=h,Iteration=plan['iteration'],Stages=stages)
                dest=out/f'H{h}-{split}.policy.json.gz';_atomic_bytes(dest,gzip.compress(json.dumps(artifact,separators=(',',':'),allow_nan=False).encode(),mtime=0))
                sha=file_sha256(dest)
                checked=subprocess.run([str(native),'inspect-numerical-policy'],input=json.dumps(dict(Policy=dict(Kind='conditional_private_value_v1',Artifact=dict(Path=str(dest),SHA256=sha)),BehavioralHorizon=h)).encode(),capture_output=True,check=True,timeout=180)
                identity=strict_json(checked.stdout)
                if identity['Scientific'] is not False:raise ValueError('Fitted policy self-certified scientific eligibility')
                policies.append(dict(horizon=h,split=split,path=dest.name,sha256=sha,provider_id=identity['ProviderID'],future_policy_id=policy_ids[h]))
        comparisons=4*sum(1+len(set(data[(h,'holdout',domain)]['stratum'])) for h in (6,12,24) for domain in ('investment','power'))
        checks=[]
        for h in (6,12,24):
            for domain in ('investment','power'):
                block=data[(h,'holdout',domain)];base=np.asarray(block['base']);action=np.asarray(block['action']);zero=np.asarray(block['zero'])
                estimates=[]
                for split in ('fit0','fit1'):
                    pred_base=models[(h,split,domain,'baseline')].predict(base)
                    model=models[(h,split,domain,'gain')]
                    pred_gain=model.predict(np.concatenate((base,action),axis=1))-model.predict(np.concatenate((base,zero),axis=1))
                    estimates.append(np.column_stack((pred_base,pred_gain)))
                    for target,estimate in [('baseline',pred_base),('gain',pred_gain)]:
                        errors=estimate-np.asarray(block[target]);groups={'all':list(range(len(base)))}
                        for i,s in enumerate(block['stratum']):groups.setdefault(json.dumps(s),[]).append(i)
                        for key,index in sorted(groups.items()):
                            checks.append(dict(horizon=h,fit=split,domain=domain,target=target,stratum=key,rows=len(index),**cluster_summary(errors[index],[block['cluster'][i] for i in index],comparisons)))
                gap=np.abs(estimates[0]-estimates[1])
                checks.append(dict(horizon=h,domain=domain,comparison='two_independent_conditional_fits',maximum_relative_gap=float(np.max(gap)),p95_relative_gap=float(np.quantile(gap,.95)),precision_passed=bool(np.all(gap<=.005))))
        if unresolved:
            for check in checks:
                check['precision_passed']=False
                check['invalidated_by_unresolved_holdout']=True
        coverage_rows=[dict(horizon=h,split=split,stage=stage,rows=coverage[(h,split,stage)]) for h in (6,12,24) for split in ('fit0','fit1','holdout') for stage in STAGES]
        coverage_passed=not unresolved and all(row['rows']>0 for row in coverage_rows)
        report=dict(schema='ai-race-v11/conditional-fit-report/1',scope='development conditional private-utility evaluation; scientific gates remain independent',scientific_valid=False,training_manifest_sha256=manifest_sha,fit_plan_sha256=object_sha256(configuration),iteration=plan['iteration'],conditional_accuracy_comparisons=comparisons,independent_holdout_precision_passed=coverage_passed and all(c['precision_passed'] for c in checks),coverage_passed=coverage_passed,coverage=coverage_rows,checks=checks,transport=transport,limitations=['Finite permitted-history features have not been proved posterior sufficient.','Sparse or unvisited agenda stages are disclosed as uncovered, never counted as calibrated.','Only private expected-utility forecasts are fitted; no institutional GDP winner enters these targets.','H/2H, action refinement and visited-state deviation checks remain required.'])
        report.update(development_continuation_contract=CONTRACT if unresolved else None,
            unresolved_holdout=unresolved,holdout_complete=not unresolved,
            planned_cases=summary['planned'],finished_cases=summary['finished'],
            failed_cases=summary['failed'],training_case_failures=0)
        if unresolved:
            report['limitations'].append('All reported holdout checks are ineligible: original failed holdout cases remain unresolved; both fitting streams are complete.')
        _atomic_json(out/'report.json',report)
        _atomic_json(out/'policies-index.json',dict(schema='ai-race-v11/conditional-policy-index/1',scientific_valid=False,training_manifest_sha256=manifest_sha,report_sha256=file_sha256(out/'report.json'),policies=policies))
        print(json.dumps({k:v for k,v in report.items() if k not in ('checks','coverage','transport')},sort_keys=True),flush=True)
    return 0

if __name__=='__main__':raise SystemExit(main())
