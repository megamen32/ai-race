"""Fault injection for the saved-array publication audit; no model runs."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from scipy.stats import t
from versions.v10.compatibility import NOTICE
from versions.v10.statistics_v10 import paired_mean_ci
from versions.v10_coalition.legacy_adapter import SCOPE

ROOT=Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location('saved_audit',ROOT/'scripts/audit_v10_coalition_results.py')
audit=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(audit)


def synthetic_legacy_receipts(root):
    """Use the real compatibility receipt fields, with tiny labelled fixtures."""
    historical=root/'synthetic-historical-source'
    for name in ('solvers/project_country.py','versions/v9/model.py'):
        path=historical/name;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text('# SYNTHETIC TEST SOURCE\n')
    hashes={str(p.relative_to(historical)):audit.sha(p) for p in historical.rglob('*.py')}
    folder=root/'legacy-control';folder.mkdir()
    rows=[]
    for horizon in (6,12,24):
        case_id=f'n3-h{horizon}-cost0';archive=root/'synthetic-archives'/case_id;archive.mkdir(parents=True)
        manifest=dict(version='v9',kind='coordination',countries=['A','B','C'],forecast_horizon=horizon,
                      rule_cost=0.,valuation='macro',rule_class='project',finance='fixed',
                      source_sha256=hashes,heldout_paths=2,heldout_seed=17,metrics=['gdp']+[f'm{i}' for i in range(26)])
        (archive/'manifest.json').write_text(json.dumps(manifest))
        (archive/'training-selections.json').write_text(json.dumps({'sum_final_gdp':dict(best_index=1,static_index=0)}))
        (archive/'heldout-indices.json').write_text(json.dumps(dict(selection_frozen=True,paths=2,seed=17,indices=[0,1])))
        np.savez(archive/'policy_space.npz',policies=np.zeros((2,8)),rule_tables=np.zeros((1,1)))
        np.save(archive/'heldout-selected.npy',np.ones((2,2,3,27)))
        inputs={name:audit.sha(archive/name) for name in ('manifest.json','policy_space.npz',
                'training-selections.json','heldout-indices.json','heldout-selected.npy')}
        comparison=dict(paths=2,candidate_mean=3.,baseline_mean=3.,gain_percent=0.)
        row=dict(SYNTHETIC_TEST_DATA=True,
                 case=dict(id=case_id,directory=str(archive),countries=3,horizon=horizon,manifest_sha256=inputs['manifest.json']),
                 source_root=str(historical),source_sha256=hashes,source_unchanged_during_replay=True,
                 archive_source_mismatches=[],inputs_sha256=inputs,verdict='bitwise_match',
                 v10_reduction_proven=False,optimality_rechecked=False,full_replay=True,original_paths=2,
                 replayed_paths=2,seed=17,criterion='sum_final_gdp',candidate=dict(index=1),baseline=dict(index=0),
                 all_27_metrics=dict(shape=[2,2,3,27],values=324,bitwise_equal=True,numeric_equal=True,
                                     max_absolute_difference=0.,different_values=0),
                 archive_full_comparison=comparison,archive_prefix_comparison=comparison,replayed_comparison=comparison)
        (folder/(case_id+'.json')).write_text(json.dumps(row));rows.append(row)
    (folder/'summary.json').write_text(json.dumps(dict(notice=NOTICE,results=rows)))
    (folder/'adapter.json').write_text(json.dumps(dict(adapter='v10_coalition_disabled_leader',scope=SCOPE,
        switches=dict(leader=False,beta=0.,purges=False,sigma=0.,turnover=False,automatic_return=True),
        algebraic_reduction_proven=False)))
    return folder,rows,historical


class SavedAuditFaultTests(unittest.TestCase):
    def test_extreme_familywise_tail_uses_stable_half_width_comparison(self):
        centered=np.linspace(-1.,1.,256)
        centered*=1000/(centered.std(ddof=1)/np.sqrt(len(centered)))
        critical=t.ppf(1-(1-.95)/31104/2,255)
        a=centered+1000*critical+20.;b=np.zeros_like(a)
        ci=dict(paired_mean_ci(a,b,family_size=31104),decisive=True)
        self.assertTrue(audit.audit_duel_interval(a,b,'gdp',ci,31104,2000,False,'synthetic extreme tail'))
        # A material endpoint edit must still fail; the observed solver
        # discrepancy is only about 1.5e-8 for this half-width.
        for field in ('estimate','lower','upper'):
            changed=copy.deepcopy(ci);changed[field]+=1e-4
            with self.subTest(field=field),self.assertRaises(AssertionError):
                audit.audit_duel_interval(a,b,'gdp',changed,31104,2000,False,'synthetic corruption')

    def test_tail_roundoff_tolerance_cannot_change_endpoint_sign(self):
        centered=np.linspace(-1.,1.,256)
        centered*=1000/(centered.std(ddof=1)/np.sqrt(len(centered)))
        critical=t.ppf(1-(1-.95)/31104/2,255)
        a=centered+1000*critical+1e-7;b=np.zeros_like(a)
        ci=dict(paired_mean_ci(a,b,family_size=31104),decisive=True)
        self.assertGreater(ci['lower'],0.)
        ci['lower']=-ci['lower']
        with self.assertRaisesRegex(AssertionError,'endpoint sign'):
            audit.audit_duel_interval(a,b,'gdp',ci,31104,2000,False,'synthetic changed decision')

    def test_changed_mean_interval_is_detected(self):
        a=np.array([1.,2.,4.,5.]);b=np.zeros(4)
        mean=a.mean();radius=t.ppf(.975,3)*a.std(ddof=1)/np.sqrt(4)
        ci=dict(estimate=mean,lower=mean-radius,upper=mean+radius,n=4,
                family_size=1,effective_alpha=.05,decisive=True)
        audit.audit_duel_interval(a,b,'gdp',ci,1,2000,False,'synthetic')
        ci['upper']+=1
        with self.assertRaises(AssertionError):
            audit.audit_duel_interval(a,b,'gdp',ci,1,2000,False,'synthetic')

    def test_no_rare_events_does_not_allow_zero_width_bounded_interval(self):
        values=np.zeros(32)
        ci=dict(estimate=0.,lower=0.,upper=0.,n=32,family_size=1,effective_alpha=.05,decisive=True)
        with self.assertRaisesRegex(AssertionError,'bounded'):
            audit.audit_duel_interval(values,values,'catastrophe',ci,1,2000,False,'synthetic')

    def test_small_p5_tail_cannot_be_promoted_to_decisive(self):
        a=np.linspace(1.,2.,256);b=a.copy()
        ci=dict(estimate=0.,lower=0.,upper=0.,n=256,family_size=1,effective_alpha=.05,
                n_bootstrap=2000,expected_resamples_per_tail=50.,expected_observations_per_tail=12.8,
                decisive=False,exploratory=True)
        self.assertFalse(audit.audit_duel_interval(a,b,'p5',ci,1,2000,False,'synthetic'))
        ci['decisive']=True
        with self.assertRaisesRegex(AssertionError,'decisive'):
            audit.audit_duel_interval(a,b,'p5',ci,1,2000,False,'synthetic')

    def test_changed_source_is_not_accepted_under_old_receipt(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);folder=root/'versions/v10_coalition';folder.mkdir(parents=True)
            paths=[folder/f for f in ('kernel.cpp','engine.py','politics.py')]
            for path in paths:path.write_text('synthetic source')
            hashes={str(p.relative_to(root)):audit.sha(p) for p in paths}
            with patch.object(audit,'REPO',root):
                audit.source_receipt(hashes,'synthetic')
                paths[0].write_text('changed synthetic source')
                with self.assertRaisesRegex(AssertionError,'source mismatch'):
                    audit.source_receipt(hashes,'synthetic')

    def test_stale_published_supporting_hash_fails(self):
        checks={k:dict(status='pending') for k in ('duel_map','turn_crossings','numerics_g5','execution_bridge')}
        checks['duel_map']=dict(status='passed',summary_sha256='new',completed=144,expected=144)
        snapshot=dict(duel_map=dict(sha256='old',completed=144,expected=144))
        with self.assertRaisesRegex(AssertionError,'stale'):
            audit.reconcile_snapshot_supplements(snapshot,checks)

    def test_legacy_gate_requires_all_three_cases_and_exact_adapter_receipt(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);folder,rows,_=synthetic_legacy_receipts(root)
            checked=audit.audit_legacy_adapter(root)
            self.assertEqual(checked['status'],'passed')
            self.assertFalse(checked['algebraic_reduction_proven'])
            self.assertEqual(checked['replayed_arrays_rechecked'],0)
            (folder/'summary.json').write_text(json.dumps(dict(notice=NOTICE,results=rows[:2])))
            self.assertEqual(audit.audit_legacy_adapter(root)['status'],'partial')
            (folder/'summary.json').write_text(json.dumps(dict(notice=NOTICE,results=rows)))
            (folder/'adapter.json').unlink()
            self.assertEqual(audit.audit_legacy_adapter(root)['status'],'partial')

    def test_legacy_gate_rejects_drift_despite_bitwise_verdict(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);folder,rows,_=synthetic_legacy_receipts(root)
            rows[0]['all_27_metrics']['different_values']=1
            (folder/'summary.json').write_text(json.dumps(dict(notice=NOTICE,results=rows)))
            (folder/(rows[0]['case']['id']+'.json')).write_text(json.dumps(rows[0]))
            with self.assertRaisesRegex(AssertionError,'bitwise receipt'):
                audit.audit_legacy_adapter(root)

    def test_legacy_gate_checks_historical_sources_not_current_new_core(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);_,_,historical=synthetic_legacy_receipts(root)
            (historical/'versions/v9/model.py').write_text('# CHANGED SYNTHETIC SOURCE\n')
            with self.assertRaisesRegex(AssertionError,'historical source hash'):
                audit.audit_legacy_adapter(root)

    def test_legacy_routing_cannot_claim_algebraic_reduction(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name);folder,_,_=synthetic_legacy_receipts(root)
            receipt=json.loads((folder/'adapter.json').read_text());receipt['algebraic_reduction_proven']=True
            (folder/'adapter.json').write_text(json.dumps(receipt))
            with self.assertRaisesRegex(AssertionError,'routing scope'):
                audit.audit_legacy_adapter(root)

    def test_absent_supplements_are_pending_and_final_gate_fails(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            self.assertEqual(audit.audit_duel_map(root)['status'],'pending')
            self.assertEqual(audit.audit_crossings(root)['status'],'pending')
            self.assertEqual(audit.audit_numerics_g5(root)['status'],'pending')
            self.assertEqual(audit.audit_bridge(root)['status'],'pending')
            self.assertEqual(audit.audit_legacy_adapter(root)['status'],'pending')
            output=root/'audit.json'
            result=subprocess.run([sys.executable,str(ROOT/'scripts/audit_v10_coalition_results.py'),
                '--root',str(root/'empty'),'--out',str(output),'--require-supplements'],capture_output=True,text=True)
            self.assertEqual(result.returncode,1,result.stderr)
            receipt=json.loads(output.read_text())
            self.assertFalse(receipt['passed'])
            self.assertFalse(receipt['supplements_complete'])


if __name__=='__main__':unittest.main()
