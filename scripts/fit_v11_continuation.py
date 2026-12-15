#!/usr/bin/env python3
"""Fit two independent continuation approximations and retain held-out errors.

Bootstrap labels do not certify private optimization, a posterior or scientific
readiness. Each fit is source-bound; no holdout row enters model fitting.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import subprocess
from pathlib import Path
import sys

import numpy as np
import scipy.stats
import sklearn
from sklearn.ensemble import ExtraTreesRegressor

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'scripts'))
from versions.v11.engine import (file_sha256,object_sha256,strict_json,
    _atomic_bytes,_atomic_json,_immutable_json,_exclusive_lock)
from v11_feature_rows import FeatureRowStore,native_bounded_leaf_size

def mapped_threshold(theta):
    """The exact binary64 boundary of float32(x)<=theta, including ties.

    sklearn predicts after converting inputs to float32. Mapping its split
    boundary once avoids a silent Go/Python inference difference, while native
    economic states and predictors continue to accept binary64 inputs.
    """
    low=np.float32(theta)
    if float(low)>theta:low=np.nextafter(low,np.float32(-np.inf),dtype=np.float32)
    high=np.nextafter(low,np.float32(np.inf),dtype=np.float32)
    if not np.isfinite(low) or not np.isfinite(high):raise ValueError('Unrepresentable tree threshold boundary')
    middle=(float(low)+float(high))/2
    bits=int(np.asarray(low).view(np.uint32))
    if bits&1:middle=math.nextafter(middle,-math.inf)
    return middle

def export_forest(model,names,horizon,split,manifest_sha,policy_id):
    trees=[]
    for estimator in model.estimators_:
        tree=estimator.tree_
        nodes=[]
        for i in range(tree.node_count):
            leaf=tree.children_left[i]<0
            nodes.append(dict(Feature=-1 if leaf else int(tree.feature[i]),Left=-1 if leaf else int(tree.children_left[i]),
                Right=-1 if leaf else int(tree.children_right[i]),Samples=int(tree.n_node_samples[i]),
                Threshold=0. if leaf else mapped_threshold(float(tree.threshold[i])),Value=float(tree.value[i,0,0])))
        trees.append(nodes)
    names_sha=hashlib.sha256(json.dumps(names,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
    return dict(Schema='ai-race-v11/value-forest/1',Scope='development',FeatureSchema='ai-race-v11/permitted-value-features/1',
        FeatureNamesSHA256=names_sha,FeatureCount=len(names),BehavioralHorizon=horizon,Target='continuation_relative_residual',
        TrainingSplit=split,TrainingManifestSHA256=manifest_sha,PolicyID=policy_id,Trees=trees)

def exported_predictions(artifact,x):
    result=np.zeros(len(x),dtype=np.float64)
    for tree in artifact['Trees']:
        for row_index,row in enumerate(x):
            index=0
            while tree[index]['Feature']>=0:
                node=tree[index]
                index=node['Left'] if row[node['Feature']]<=node['Threshold'] else node['Right']
            result[row_index]+=tree[index]['Value']/len(artifact['Trees'])
    return result

def cluster_summary(errors,clusters,comparisons):
    totals={}
    for error,cluster in zip(errors,clusters):totals.setdefault(cluster,[]).append(float(error))
    means=np.asarray([np.mean(v) for _,v in sorted(totals.items())],dtype=np.float64)
    absolute=np.asarray([np.mean(np.abs(v)) for _,v in sorted(totals.items())],dtype=np.float64)
    mean=float(np.mean(means)) if len(means) else None
    se=float(np.std(means,ddof=1)/math.sqrt(len(means))) if len(means)>1 else None
    # These are policy-value accuracy checks, not a multiplicity family of
    # institutional hypotheses. The report exposes every declared stratum.
    critical=float(scipy.stats.t.ppf(1-.05/(2*comparisons),len(means)-1)) if len(means)>1 else None
    upper=abs(mean)+critical*se if se is not None else None
    absolute_mean=float(np.mean(absolute)) if len(absolute) else None
    absolute_se=float(np.std(absolute,ddof=1)/math.sqrt(len(absolute))) if len(absolute)>1 else None
    absolute_upper=absolute_mean+critical*absolute_se if absolute_se is not None else None
    return dict(independent_path_clusters=len(means),mean_relative_error=mean,standard_error=se,
        simultaneous_upper_absolute_mean=upper,mean_absolute_relative_error=absolute_mean,
        absolute_error_standard_error=absolute_se,simultaneous_upper_mean_absolute_error=absolute_upper,
        # Signed bias can cancel while the conditional forecasts are wrong.
        # This remains a conservative development diagnostic: latent/future
        # label noise contributes too, and it is not pointwise posterior proof.
        precision_passed=len(means)>=128 and absolute_upper is not None and absolute_upper<=.005)

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',required=True,type=Path)
    parser.add_argument('--out',required=True,type=Path)
    parser.add_argument('--native-bin',required=True,type=Path)
    args=parser.parse_args(argv)
    run,out=args.run.resolve(),args.out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    with _exclusive_lock(out/'fit.lock'), FeatureRowStore(out) as feature_store:
        plan=strict_json((run/'plan.json').read_bytes());manifest_sha=object_sha256(plan)
        native=args.native_bin.resolve()
        if file_sha256(native)!=plan['native']['native_sha256']:raise ValueError('Predictor verification uses a different native source')
        summary=strict_json((run/'summary.json').read_bytes())
        if summary['plan_sha256']!=manifest_sha or summary['finished']!=summary['planned'] or summary['failed']:
            raise ValueError('No fitting on incomplete or selectively retained training paths')
        requests={r['CaseID']:r for r in plan['requests']}
        if set(requests)!={r['case_id'] for r in summary['receipts']}:raise ValueError('Training case denominator changed')
        data={};names=None;policy_ids={}
        for receipt in summary['receipts']:
            case=receipt['case_id'];path=run/'cases'/case/'result.json.gz'
            if file_sha256(path)!=receipt['gzip_sha256'] or receipt['native_sha256']!=plan['native']['native_sha256']:
                raise ValueError('Training payload/source binding changed')
            value=strict_json(gzip.decompress(path.read_bytes()))
            if value['Status']!='complete' or value['Scientific'] or value['PosteriorCalibrated']:raise ValueError('Invalid training scope')
            split,h=value['Split'],value['BehavioralHorizon']
            if split not in ('fit0','fit1','holdout') or h not in (6,12,24):raise ValueError('Unrecognized independent fit/holdout or behavioral horizon')
            if names is None:names=value['FeatureNames']
            if names!=value['FeatureNames']:raise ValueError('Feature names changed across training paths')
            if h in policy_ids and policy_ids[h]!=value['Provider']:raise ValueError('Mixed future policies at one behavioral horizon')
            policy_ids[h]=value['Provider']
            if (h,split) not in data:
                data[(h,split)]=dict(x=feature_store.new(f'H{h}-{split}'),y=[],truth=[],scale=[],potential=[],clusters=[],strata=[])
            block=data[(h,split)]
            req=requests[case]
            for row in value['Rows']:
                block['x'].append(row['Features']);block['y'].append((row['Value']-row['Potential'])/row['ResidualScale'])
                block['truth'].append(row['Value']);block['scale'].append(row['ResidualScale']);block['potential'].append(row['Potential'])
                block['clusters'].append((value['WorldID'],value['PathID']))
                block['strata'].append((value['Width'],row['Country'],row['Year']//20,req['Rule']['rights']['a_min'],req['Rule']['rights']['o_min']))
        configuration=dict(schema='ai-race-v11/continuation-fit-plan/1',training_manifest_sha256=manifest_sha,
            algorithm='ExtraTreesRegressor',sklearn_version=sklearn.__version__,numpy_version=np.__version__,
            parameters=dict(n_estimators=64,max_depth=18,min_samples_leaf=8,max_features=.5,bootstrap=False),
            seeds={f'H{h}-{s}':984621+100*h+s for h in (6,12,24) for s in (0,1)},
            source_sha256=file_sha256(__file__),policy_ids=policy_ids,scope='development conditional policy-value approximation')
        configuration['feature_storage']=dict(dtype='float32',conversion='same conversion already performed by the tree learner',
            helper_sha256=file_sha256(ROOT/'scripts/v11_feature_rows.py'))
        configuration['model_parameters']={f'H{h}-{s}':dict(configuration['parameters'],
            min_samples_leaf=native_bounded_leaf_size(len(data[(h,s)]['y'])))
            for h in (6,12,24) for s in ('fit0','fit1')}
        _immutable_json(out/'fit-plan.json',configuration)
        models={};artifacts=[]
        for h in (6,12,24):
            for fold in (0,1):
                split=f'fit{fold}'
                block=data[(h,split)]
                x=np.asarray(block['x'],dtype=np.float32);y=np.asarray(block['y'],dtype=np.float64)
                if not np.isfinite(x).all() or not np.isfinite(y).all():raise ValueError('Nonfinite training target or feature')
                estimator=ExtraTreesRegressor(**configuration['model_parameters'][f'H{h}-{split}'],random_state=configuration['seeds'][f'H{h}-{fold}'],n_jobs=8)
                estimator.fit(x,y)
                artifact=export_forest(estimator,names,h,split,manifest_sha,policy_ids[h])
                probe=x[:min(128,len(x))]
                expected=estimator.predict(probe);mapped=exported_predictions(artifact,probe)
                if not np.allclose(expected,mapped,rtol=2e-13,atol=2e-13):raise ValueError('Exported tree thresholds changed predictions')
                response=subprocess.run([str(native),'predict-value-forest'],input=json.dumps(dict(Artifact=artifact,Features=probe.tolist()),separators=(',',':')).encode(),capture_output=True,check=True,timeout=120)
                checked=strict_json(response.stdout)
                if checked['Scientific'] is not False:raise ValueError('A predictor transport check was promoted to a scientific result')
                native_values=np.asarray(checked['Values'],dtype=np.float64)
                if not np.allclose(expected,native_values,rtol=2e-13,atol=2e-13):raise ValueError('Native predictor differs from its independently fitted Python source')
                dest=out/f'H{h}-{split}.forest.json.gz'
                _atomic_bytes(dest,gzip.compress(json.dumps(artifact,separators=(',',':'),allow_nan=False).encode(),mtime=0))
                artifacts.append(dict(horizon=h,split=split,path=dest.name,sha256=file_sha256(dest),rows=len(y),
                    independent_path_clusters=len(set(block['clusters'])),maximum_export_error=float(np.max(np.abs(expected-mapped))),
                    maximum_native_error=float(np.max(np.abs(expected-native_values)))))
                models[(h,split)]=estimator
        comparisons=2*sum(1+len(set(data[(h,'holdout')]['strata'])) for h in (6,12,24))
        checks=[];strata=[]
        for h in (6,12,24):
            block=data[(h,'holdout')]
            x=np.asarray(block['x'],dtype=np.float64);truth=np.asarray(block['truth']);scale=np.asarray(block['scale']);potential=np.asarray(block['potential'])
            predictions=[]
            for split in ('fit0','fit1'):
                estimate=potential+scale*models[(h,split)].predict(x);predictions.append(estimate)
                relative=(estimate-truth)/scale
                checks.append(dict(horizon=h,fit=split,rows=len(x),**cluster_summary(relative,block['clusters'],comparisons)))
                groups={}
                for i,key in enumerate(block['strata']):groups.setdefault(key,[]).append(i)
                for key,index in sorted(groups.items()):
                    strata.append(dict(horizon=h,fit=split,stratum=list(key),rows=len(index),
                        **cluster_summary(relative[index],[block['clusters'][i] for i in index],comparisons)))
            gap=np.abs(predictions[0]-predictions[1])/np.maximum(1,np.maximum(np.abs(predictions[0]),np.abs(predictions[1])))
            checks.append(dict(horizon=h,comparison='two_independent_fits',maximum_relative_gap=float(np.max(gap)),
                p95_relative_gap=float(np.quantile(gap,.95)),fraction_over_half_percent=float(np.mean(gap>.005)),precision_passed=bool(np.all(gap<=.005))))
        report=dict(schema='ai-race-v11/continuation-fit-report/1',scope='bootstrap policy evaluation only; no private-optimization or posterior gate',
            training_manifest_sha256=manifest_sha,fit_plan_sha256=object_sha256(configuration),scientific_valid=False,
            conditional_accuracy_comparisons=comparisons,conditional_accuracy_family_alpha=.05,
            independent_holdout_precision_passed=all(c['precision_passed'] for c in checks+strata),artifacts=artifacts,checks=checks,strata=strata,
            limitations=['Finite observation/history features are not proved sufficient posterior statistics.',
                'Bootstrap actions do not solve private incentives; these are starting continuation approximations.',
                'Path clusters, not correlated within-path observer/year rows, determine holdout standard errors.'])
        _atomic_json(out/'report.json',report)
        print(json.dumps({k:v for k,v in report.items() if k not in ('strata','artifacts')},sort_keys=True),flush=True)
        return 0

if __name__=='__main__':raise SystemExit(main())
