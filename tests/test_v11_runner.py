"""Synthetic transport/receipt tests only; fake binaries are not v11 science."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from versions.v11 import engine


FAKE_NATIVE = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
root=Path(__file__).parent
assert sys.argv[1:] == ['run-batch']
r=json.load(sys.stdin)
control=json.loads((root/'control.json').read_text())
with (root/'calls.jsonl').open('a') as f:f.write(json.dumps({'case':r['case_id'],'paths':r['path_ids'],'seed':r['seed'],'namespace':r['namespace']})+'\n')
if control.get('fail_path') in r['path_ids']:
 print('synthetic process failure',file=sys.stderr);sys.exit(9)
paths=r['path_ids'][:]
metrics=[{'gdp':float(int(p)%100)+r['policies'][0]['power']['r'], 'fixture':1.} for p in paths]
count_fields=('country_years','country_paths','triggered_years','triggered_paths','levy_years','unpaid_years','arrears_state_years','new_arrears_years','levy_only_years','carried_arrears_years','arrears_cleared_years')
amount_fields=('total_levy','total_new_arrears','maximum_arrears')
for metric in metrics:
 metric.update(fiscal_complete_path=1.,fiscal_failed_path=0.,fiscal_open_path=0.)
 for classification in ('initial','current'):
  for c in range(3):
   power=r['policies'][c]['power']
   assigned='D' if power['r']>0 and power['te']>0 and not power['purge'] else 'T' if power['r']==0 and power['te']==0 else 'H'
   for family in ('D','T','H'):
    for field in count_fields+amount_fields:
     metric[f'fiscal_{classification}_c{c}_{family}_{field}']=float(60 if family==assigned and field=='country_years' else 1 if family==assigned and field=='country_paths' else 0)
mode=control.get('mode','ok')
if mode=='reorder':paths.reverse()
if mode=='duplicate':paths[-1]=paths[0]
if mode=='missing':metrics=metrics[:-1]
if mode=='nan':metrics[0]['gdp']=float('nan')
if mode=='boolean':metrics[0]['gdp']=True
if mode=='schema':metrics[-1]['other']=0.
passed=mode!='gate_failed'
result={'schema':'ai-race-v11-native-result/3','case_id':r['case_id'],'status':'complete' if passed else 'gate_failed','path_ids':paths,'metrics':metrics,'gate_status':dict.fromkeys(['finite','continuation','refinement'],passed),'diagnostics':{'engine_scope':'full_model','completed_paths':len(paths),'years_per_path':60,'fixture_only':True,'fiscal_rule':r['fiscal_rule'],'control_width_contract':r['control_width_contract']}}
# Fixed equal-share transport fixture. It is not a model trajectory or a
# second implementation of concentration arithmetic.
from copy import deepcopy
assert r['widths']==[4,4,4]
families=[]
for policy in r['policies']:
 p=policy['power'];families.append('D' if p['r']>0 and p['te']>0 and not p['purge'] else 'T' if p['r']==0 and p['te']==0 else 'H')
owners=[dict(owner_id=str(i+1),person_id=str(i+1),political=True,control=.25) for i in range(4)]
owners.append(dict(owner_id='18446744073709551615',person_id='18446744073709551615',political=False,control=0.))
political=dict(population='political_holders',holder_count=4,positive_holders=4,total_control=1.,hhi=.25,effective_width=4.,below_two=False,minimum_share=.25,maximum_share=.25)
all_records=dict(political,population='all_owner_records',holder_count=5,minimum_share=0.)
result['control_paths']=[]
for path_id in r['path_ids']:
 records=[dict(year=t,country=c,current_family=families[c],nominal_width=4,leader_owner_id='1',leader_control=.25,owners=deepcopy(owners),political=deepcopy(political),all_records=deepcopy(all_records)) for t in range(61) for c in range(3)]
 result['control_paths'].append(dict(schema='ai-race-v11-control-path/1',contract=r['control_width_contract'],case_id=r['case_id'],world_id=r['world_id'],namespace=r['namespace'],path_id=path_id,initial_families=families[:],initial_nominal_widths=r['widths'][:],status='complete',records=records))
if mode=='control_missing':result.pop('control_paths')
if mode=='control_wrong_contract':result['diagnostics']['control_width_contract']='legacy'
if mode=='control_wrong_id':result['control_paths'][0]['path_id']='18446744073709551615'
if mode=='control_wrong_width':result['control_paths'][0]['initial_nominal_widths'][0]=3
if mode=='control_wrong_family':result['control_paths'][0]['initial_families'][0]='T'
if mode=='control_missing_endpoint':result['control_paths'][0]['records'].pop()
if mode=='control_duplicate_endpoint':result['control_paths'][0]['records'][-1]=result['control_paths'][0]['records'][-2]
if mode=='control_wrong_hhi':result['control_paths'][0]['records'][0]['political']['hhi']=.5
if mode=='control_hidden_failure':result['control_paths'][0].update(status='failed',failure='synthetic failure')
if mode=='fiscal_missing':
 for metric in metrics:metric.pop('fiscal_current_c0_D_country_years')
if mode=='fiscal_wrong_rule':result['diagnostics']['fiscal_rule']='legacy'
if mode=='fiscal_missing_year':metrics[0]['fiscal_current_c0_D_country_years']=59.
if mode=='fiscal_wrong_initial':
 metrics[0]['fiscal_initial_c0_D_country_years']=0.;metrics[0]['fiscal_initial_c0_D_country_paths']=0.
 metrics[0]['fiscal_initial_c0_T_country_years']=60.;metrics[0]['fiscal_initial_c0_T_country_paths']=1.
if mode=='fiscal_fractional_count':metrics[0]['fiscal_current_c0_D_triggered_years']=.5
if mode=='fiscal_partial_complete':metrics[0]['fiscal_complete_path']=0.;metrics[0]['fiscal_open_path']=1.
if mode=='fiscal_phantom_amount':metrics[0]['fiscal_current_c0_D_total_levy']=1.
if mode=='no_full_engine':result['diagnostics'].pop('engine_scope')
if mode=='lying_complete':result['gate_status']['finite']=False
if mode=='stdout_log':print('this is not JSON')
json.dump(result,sys.stdout)
'''


def physical_fixture():
    # Deliberately artificial arrays for transport validation, not an economy calibration.
    return dict(initial=dict(Stocks=[[1.,2.,3.,4.,5.,6.,7.] for _ in range(3)], Previous=[0,1,2]),
                model=dict(N=3, Constants=[.1]*19, Country=[[1.]*10 for _ in range(3)],
                           Supply=[3.]*120, Growth=[1.]*121, GridCap=[[4.,5.,6.] for _ in range(120)],
                           Targets=[10.,10.,10.], Discount=.97))


def request_fixture(case='a', stage='native_benchmark', paths=None):
    policy=dict(power=dict(s=.67,r=.51,te=4,selector='all_holders',purge=False,se=0.,tau=0),
                rights=dict(a_min=.25,o_min=.5,ts=8,q_a=.67,blocker='opposition_quorum'))
    return dict(schema=engine.REQUEST_SCHEMA,case_id=case,stage=stage,world_id='c000',
                params=dict(discount=.97,compensation_cap_fraction=.1,trust_mean=.5,H=6),
                policies=[deepcopy(policy) for _ in range(3)],widths=[4,4,4],
                path_ids=paths or [str(i) for i in range(5)],seed=str(2**64-1),namespace='fixture-only-final',years=60,
                solver=dict(horizon=6,action_cap=128,amendment_cap=80,iterations=20,planning_paths=4,fit_paths=4,audit_paths=4),
                economic_input=physical_fixture(),normalization=dict(initial_scale=615.394,log_growth=1/35),
                fiscal_rule=engine.FISCAL_RULE_ID,
                control_width_contract=engine.CONTROL_WIDTH_CONTRACT,
                gate_receipts=[],trace=False)


class RunnerTransport(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.root=Path(self.temporary.name)
        self.binary=self.root/'fake-native'
        self.binary.write_text(FAKE_NATIVE);self.binary.chmod(0o755)
        self.control=self.root/'control.json';self.control.write_text('{}')
        self.native=engine.NativeEngine(self.binary)
        self.inputs={}
        for name in ('protocol','worlds','panels','economic_input','gate_evidence'):
            path=self.root/(name+'.json')
            value=physical_fixture() if name=='economic_input' else {'synthetic_transport_fixture':True,'label':name}
            path.write_bytes(engine.encoded(value));self.inputs[name]=path
        self.out=self.root/'run'

    def tearDown(self):
        self.temporary.cleanup()

    def manifest(self, requests=None, pairings=(), batch_size=2):
        return engine.make_manifest(requests or [request_fixture()],self.native,self.inputs,pairings,batch_size,self.root)

    def calls(self):
        path=self.root/'calls.jsonl'
        return [json.loads(row) for row in path.read_text().splitlines()] if path.exists() else []

    def execute(self, manifest, workers=1):
        return engine.run_manifest(manifest,self.native,self.out,workers=workers,input_root=self.root,timeout=10)

    def add_synthetic_gates(self, request):
        request['gate_receipts']=[dict(schema=engine.GATE_SCHEMA,
            case_context_sha256=engine.object_sha256(engine.request_context(request)),
            native_sha256=self.native.sha256,
            evidence_sha256=engine.file_sha256(self.inputs['gate_evidence']),
            gate_status=dict.fromkeys(engine.GATES,True))]
        return request

    def test_fiscal_rule_is_required_and_bound_into_gate_context(self):
        request = request_fixture()
        request.pop('fiscal_rule', None)
        with self.assertRaisesRegex(ValueError, 'fiscal|keys'):
            engine.validate_request(request)
        request['fiscal_rule'] = 'domestic_senior_cash_arrears_v1'
        self.assertEqual(engine.request_context(request).get('fiscal_rule'),
                         'domestic_senior_cash_arrears_v1')

    def test_control_width_contract_is_required_and_bound_into_gate_context(self):
        request = request_fixture()
        request.pop('control_width_contract', None)
        with self.assertRaisesRegex(ValueError, 'control|width|keys'):
            engine.validate_request(request)
        request['control_width_contract'] = 'ai-race-v11-control-width/1'
        self.assertEqual(engine.request_context(request).get('control_width_contract'),
                         'ai-race-v11-control-width/1')

    def test_control_width_cannot_be_omitted_when_trace_is_disabled(self):
        request = request_fixture()
        self.assertFalse(request['trace'])
        self.control.write_text(json.dumps({'mode': 'control_missing'}))
        with self.assertRaisesRegex(ValueError, 'control|width|Control'):
            self.native.run_batch(request)

    def test_control_width_rejects_relabelled_incomplete_or_forged_receipts(self):
        for mode in ('control_wrong_contract', 'control_wrong_id', 'control_wrong_width',
                     'control_wrong_family', 'control_missing_endpoint',
                     'control_duplicate_endpoint', 'control_wrong_hhi', 'control_hidden_failure'):
            self.control.write_text(json.dumps({'mode': mode}))
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.native.run_batch(request_fixture())

    def test_fiscal_output_cannot_omit_failed_years_or_relabel_initial_regime(self):
        for mode in ('fiscal_missing', 'fiscal_wrong_rule', 'fiscal_missing_year',
                     'fiscal_wrong_initial', 'fiscal_fractional_count',
                     'fiscal_partial_complete', 'fiscal_phantom_amount'):
            self.control.write_text(json.dumps({'mode': mode}))
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'fiscal|Fiscal'):
                self.native.run_batch(request_fixture())

    def test_explicit_uint64_addresses_survive_json_and_npz_without_float_rounding(self):
        paths=[str(2**53+1),str(2**53+2),str(2**64-1)]
        manifest=self.manifest([request_fixture(paths=paths)])
        result=self.execute(manifest)
        self.assertEqual(result['paths'],3)
        self.assertEqual([p for call in self.calls() for p in call['paths']],paths)
        self.assertTrue(all(call['seed']==str(2**64-1) for call in self.calls()))
        arrays=[]
        for file in sorted(self.out.glob('cases/a/batches/*/paths.npz')):
            with np.load(file,allow_pickle=False) as data:
                self.assertEqual(data['path_ids'].dtype,np.dtype('uint64'))
                arrays.extend(data['path_ids'].tolist())
        self.assertEqual(arrays,list(map(int,paths)))
        self.assertFalse((self.out/'completed.json').exists())
        self.assertFalse((self.out/'cases/a/completed.json').exists())
        self.assertFalse(result['scientific_valid'])

    def test_resume_reuses_verified_batches_and_does_not_run_completed_paths_again(self):
        manifest=self.manifest()
        first=self.execute(manifest,workers=2);calls=sorted((c['case'],c['paths']) for c in self.calls())
        second=self.execute(manifest,workers=2)
        self.assertEqual(first['executed_batches_this_call'],3)
        self.assertEqual(second['executed_batches_this_call'],0)
        self.assertEqual(second['reused_batches'],3)
        self.assertEqual(sorted((c['case'],c['paths']) for c in self.calls()),calls)
        self.assertEqual(first['cases'],second['cases'])

    def test_process_failure_keeps_prior_batch_and_restarts_only_unreceipted_work(self):
        self.control.write_text(json.dumps({'fail_path':'2'}))
        manifest=self.manifest()
        with self.assertRaisesRegex(RuntimeError,'code 9'):
            self.execute(manifest)
        self.assertTrue((self.out/'cases/a/batches/batch-000000000/receipt.json').exists())
        self.assertFalse((self.out/'completed.json').exists())
        self.control.write_text('{}')
        result=self.execute(manifest)
        self.assertEqual(result['reused_batches'],1)
        counts=[call['paths'] for call in self.calls()]
        self.assertEqual(counts.count(['0','1']),1)
        self.assertEqual(counts.count(['2','3']),2)
        self.assertEqual(result['executed_batches_this_call'],2)

    def test_missing_receipt_is_not_a_completed_batch(self):
        manifest=self.manifest();self.execute(manifest)
        folder=self.out/'cases/a/batches/batch-000000002'
        (folder/'receipt.json').unlink()
        resumed=self.execute(manifest)
        self.assertEqual(resumed['executed_batches_this_call'],1)
        self.assertEqual(resumed['reused_batches'],2)

    def test_corrupted_raw_result_or_npz_never_silently_reexecutes(self):
        for artifact in ('result.json','paths.npz'):
            with self.subTest(artifact=artifact):
                self.out=self.root/('bad-'+artifact)
                manifest=self.manifest();self.execute(manifest)
                (self.out/'cases/a/batches/batch-000000000'/artifact).write_bytes(b'changed')
                before=len(self.calls())
                with self.assertRaisesRegex(ValueError,'checksum'):
                    self.execute(manifest)
                self.assertEqual(len(self.calls()),before)

    def test_new_N_or_policy_cannot_resume_in_the_same_directory(self):
        manifest=self.manifest();self.execute(manifest)
        changed=deepcopy(manifest);changed['cases'][0]['path_ids'].append('5')
        with self.assertRaisesRegex(ValueError,'Frozen artifact differs'):
            self.execute(changed)
        changed=deepcopy(manifest);changed['cases'][0]['policies'][0]['power']['te']=8
        with self.assertRaisesRegex(ValueError,'Frozen artifact differs'):
            self.execute(changed)

    def test_pairing_requires_same_world_seed_namespace_horizon_and_ordered_paths(self):
        a,b=request_fixture('a'),request_fixture('b')
        b['policies'][0]['power'].update(r=0.,te=0)
        pairings=[dict(id='D-T',left='a',right='b')]
        self.execute(self.manifest([a,b],pairings=pairings),workers=2)
        bycase={key:sorted([call for call in self.calls() if call['case']==key],key=lambda c:int(c['paths'][0])) for key in ('a','b')}
        self.assertEqual([(c['paths'],c['seed'],c['namespace']) for c in bycase['a']],
                         [(c['paths'],c['seed'],c['namespace']) for c in bycase['b']])
        for field,value in [('world_id','c001'),('seed','9'),('namespace','different'),('path_ids',['0','1'])]:
            altered=deepcopy(b);altered[field]=value
            with self.subTest(field=field),self.assertRaisesRegex(ValueError,'Paired cases'):
                self.manifest([a,altered],pairings=pairings)

    def test_full_benchmark_counter_requires_native_evidence_and_never_accepts_components(self):
        manifest=self.manifest();normal=self.execute(manifest)
        self.assertEqual(normal['full_benchmark_paths'],5)
        self.assertEqual(normal['full_benchmark_paths_by_width'],{'4':5})
        self.assertFalse(normal['scientific_valid'])
        self.out=self.root/'component'
        component=self.execute(self.manifest([request_fixture(stage='component_benchmark')]))
        self.assertEqual(component['full_benchmark_paths'],0)
        self.out=self.root/'unspecified'
        self.control.write_text(json.dumps({'mode':'no_full_engine'}))
        unknown=self.execute(self.manifest())
        self.assertEqual(unknown['full_benchmark_paths'],0)

    def test_benchmark_gate_failure_is_recorded_but_never_a_scientific_completion(self):
        self.control.write_text(json.dumps({'mode':'gate_failed'}))
        result=self.execute(self.manifest())
        self.assertEqual(result['status'],'benchmark_executed')
        self.assertFalse(result['scientific_valid'])
        self.assertEqual(result['full_benchmark_paths'],5)
        self.assertFalse(list(self.out.rglob('completed.json')))

    def test_scientific_input_gates_need_actual_evidence_and_matching_case_and_binary(self):
        request=request_fixture(stage='final')
        with self.assertRaisesRegex(ValueError,'requires finite'):
            self.manifest([request])
        request=self.add_synthetic_gates(request)
        for change in ('case','binary','evidence','false'):
            altered=deepcopy(request)
            if change=='case':altered['params']['trust_mean']=.2
            if change=='binary':altered['gate_receipts'][0]['native_sha256']='0'*64
            if change=='evidence':altered['gate_receipts'][0]['evidence_sha256']='0'*64
            if change=='false':altered['gate_receipts'][0]['gate_status']['finite']=False
            with self.subTest(change=change),self.assertRaises(ValueError):
                self.manifest([altered])
        self.assertEqual(self.calls(),[])

    def test_positive_transport_gates_write_hash_bound_completion_and_detect_stale_counters(self):
        request=self.add_synthetic_gates(request_fixture(stage='final'))
        manifest=self.manifest([request]);first=self.execute(manifest)
        self.assertTrue(first['scientific_valid'])  # Synthetic transport state, not scientific evidence.
        self.assertTrue((self.out/'completed.json').exists())
        again=self.execute(manifest)
        self.assertEqual(again['executed_batches_this_call'],0)
        case=self.out/'cases/a/completed.json';value=json.loads(case.read_text());value['paths']=999
        case.write_bytes(engine.encoded(value))
        with self.assertRaisesRegex(ValueError,'Case completion'):
            self.execute(manifest)

    def test_output_gate_failure_overrides_complete_status_and_valid_input_receipts(self):
        request=self.add_synthetic_gates(request_fixture(stage='final'))
        self.control.write_text(json.dumps({'mode':'lying_complete'}))
        result=self.execute(self.manifest([request]))
        self.assertEqual(result['status'],'gate_failed')
        self.assertFalse(result['scientific_valid'])
        self.assertFalse(list(self.out.rglob('completed.json')))

    def test_malformed_native_output_has_no_successful_receipt(self):
        for mode in ('reorder','duplicate','missing','nan','boolean','schema','stdout_log'):
            with self.subTest(mode=mode):
                self.out=self.root/('malformed-'+mode)
                self.control.write_text(json.dumps({'mode':mode}))
                with self.assertRaises(ValueError):
                    self.execute(self.manifest())
                self.assertFalse(list(self.out.rglob('receipt.json')))
                self.assertFalse((self.out/'completed.json').exists())

    def test_changed_binary_or_input_is_rejected_before_native_execution(self):
        manifest=self.manifest()
        self.inputs['worlds'].write_text('{}')
        with self.assertRaisesRegex(ValueError,'Input checksum'):
            self.execute(manifest)
        self.assertEqual(self.calls(),[])
        self.binary.write_text(FAKE_NATIVE+'\n# changed\n')
        with self.assertRaisesRegex(ValueError,'executable changed'):
            self.native.run_batch(request_fixture())

    def test_physical_arrays_are_preserved_while_the_explicit_beta_cell_may_change(self):
        original=self.inputs['economic_input'].read_bytes()
        request=request_fixture();request['params']['discount']=.995;request['economic_input']['model']['Discount']=.995
        self.execute(self.manifest([request]))
        self.assertEqual(self.inputs['economic_input'].read_bytes(),original)
        altered=deepcopy(request);altered['economic_input']['initial']['Stocks'][0][0]=42.
        self.out=self.root/'changed-physics'
        with self.assertRaisesRegex(ValueError,'physical economic arrays'):
            self.execute(self.manifest([altered]))

    def test_validate_only_checks_real_input_checksums_without_calling_the_binary(self):
        manifest=self.manifest();path=self.root/'manifest.json';engine.write_manifest(path,manifest)
        cli=engine.ROOT/'scripts/run_v11_study.py'
        call=[sys.executable,str(cli),'--manifest',str(path),'--native',str(self.binary),
              '--input-root',str(self.root),'--validate-only']
        result=subprocess.run(call,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)['status'],'validated_no_trajectories')
        self.assertEqual(self.calls(),[])
        self.inputs['worlds'].write_text('{}')
        result=subprocess.run(call,capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(self.calls(),[])

    def test_json_duplicate_keys_and_invalid_uint64_forms_fail(self):
        with self.assertRaisesRegex(ValueError,'Duplicate JSON'):
            engine.strict_json('{"schema":1,"schema":2}')
        for value in (1,1.,True,'01','-1',str(2**64)):
            with self.subTest(value=value),self.assertRaises(ValueError):
                engine.uint64_string(value,'seed')
        for mutation in ('zero_horizon','unsafe_id','noncanonical_rights','wrong_numeraire','short_years'):
            request=request_fixture()
            if mutation=='zero_horizon':request['solver']['horizon']=0
            elif mutation=='unsafe_id':request['case_id']='../escape'
            elif mutation=='noncanonical_rights':request['policies'][0]['rights']['blocker']='none'
            elif mutation=='wrong_numeraire':request['normalization']['initial_scale']=42.
            else:request['years']=30
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):
                engine.validate_request(request)

    def test_unrelated_executable_named_go_is_not_a_compiler(self):
        wrong=self.root/'go';wrong.write_text('#!/bin/sh\necho "Go: Unknown option: version"\n');wrong.chmod(0o755)
        with self.assertRaisesRegex(RuntimeError,'No verified Go'):
            engine._go_toolchain(str(wrong))
        with patch.object(engine.subprocess,'run') as call:
            call.return_value=subprocess.CompletedProcess(['go','version'],0,stdout='go version go1.21.4 linux/amd64\n',stderr='')
            path,version=engine._go_toolchain(str(wrong))
            self.assertEqual(path,wrong.resolve())
            self.assertEqual(version,'go version go1.21.4 linux/amd64')

    def test_build_cache_binds_sources_environment_and_binary_bytes(self):
        # Mock only compiler transport. This does not claim that a Go model ran.
        source=self.root/'module';source.mkdir()
        (source/'go.mod').write_text('module fixture\n\ngo 1.18\n')
        (source/'main.go').write_text('package main\nfunc main(){}\n')
        compiler=self.root/'go-driver';compiler.write_bytes(b'compiler-transport-fixture')
        cache=self.root/'build-cache';built=[]
        environment=dict(GOOS='linux',GOARCH='amd64',GOVERSION='go1.21.4',
                         GOROOT=str(self.root),GOTOOLDIR=str(self.root/'tools'),CGO_ENABLED='0',GOFLAGS='')
        def fake_process(command,**kwargs):
            if command[1]=='env':
                return subprocess.CompletedProcess(command,0,stdout=json.dumps(environment),stderr='')
            self.assertEqual(command[1],'build')
            Path(command[command.index('-o')+1]).write_bytes(self.binary.read_bytes())
            built.append(command)
            return subprocess.CompletedProcess(command,0,stdout='',stderr='')
        with patch.object(engine,'_go_toolchain',return_value=(compiler,'go version go1.21.4 linux/amd64')), \
             patch.object(engine.subprocess,'run',side_effect=fake_process):
            first=engine.build_native(cache_dir=cache,native_dir=source)
            same=engine.build_native(cache_dir=cache,native_dir=source)
            self.assertEqual(first.path,same.path);self.assertEqual(len(built),1)
            receipt=Path(str(first.path)+'.build.json');receipt.unlink()
            engine.build_native(cache_dir=cache,native_dir=source)
            self.assertEqual(len(built),2)  # Interrupted publication is rebuilt, not trusted.
            (source/'main.go').write_text('package main\nfunc main(){println(1)}\n')
            changed=engine.build_native(cache_dir=cache,native_dir=source)
            self.assertNotEqual(first.path,changed.path);self.assertEqual(len(built),3)
            environment['GOFLAGS']='-tags=fixture'
            different_environment=engine.build_native(cache_dir=cache,native_dir=source)
            self.assertNotEqual(changed.path,different_environment.path)
            different_environment.path.write_bytes(b'corrupted')
            with self.assertRaisesRegex(ValueError,'cache checksum'):
                engine.build_native(cache_dir=cache,native_dir=source)


if __name__=='__main__':
    unittest.main()
