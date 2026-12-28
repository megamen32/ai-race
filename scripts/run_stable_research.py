#!/usr/bin/env python3
"""Run a new, resumable research edition without changing historical artifacts.

Default is a plan only. --run executes existing numerical/search implementations;
--resume reuses verified outcome chunks and completed steps under the same source
and runtime contract. No selection is performed on held-out paths.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager, redirect_stdout
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import importlib
import importlib.metadata
import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SCHEMA = 'ai-race.stable-research.v1'
GROUPS = [(3, 6, [0., .02, .1]), (3, 12, [0., .02, .1]),
          (3, 24, [0., .02, .1]), (2, 12, [0.])]


def utc():
    return datetime.now(timezone.utc).isoformat()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def sha(path):
    return digest(Path(path).read_bytes())


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def read(path):
    return json.loads(Path(path).read_text())


def atomic_json(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + '\n')
    temp.replace(path)


def atomic_array(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    with temp.open('wb') as handle:
        np.save(handle, value, allow_pickle=False)
        handle.flush(); os.fsync(handle.fileno())
    temp.replace(path)


def array_digest(value):
    a = np.ascontiguousarray(value)
    if a.dtype.hasobject:
        raise ValueError('Object arrays are not a numerical checkpoint format')
    return digest(canonical({'dtype': a.dtype.str, 'shape': a.shape}) + a.tobytes())


def exact_json(value):
    if isinstance(value, Fraction):
        return {'numerator': str(value.numerator), 'denominator': str(value.denominator)}
    if isinstance(value, (int, np.integer)):
        return {'integer': str(int(value))}
    if isinstance(value, (tuple, list)):
        return [exact_json(item) for item in value]
    raise TypeError('Unsupported exact input: '+type(value).__name__)


def save_integer_array(out, value):
    """No pickle: header + signed 64-bit byte count + unsigned big-endian magnitude.

    Positive/negative counts encode sign; zero has count 0. Header length is
    an unsigned 64-bit big-endian integer. Shape and encoding are in JSON.
    """
    folder=out/'blobs'; folder.mkdir(parents=True, exist_ok=True)
    temp=folder/f'int-{os.getpid()}-{time.time_ns()}.tmp'
    header=canonical({'encoding':'signed-length-prefixed-bigints-v1','shape':list(value.shape)})
    checksum=hashlib.sha256()
    try:
        with temp.open('wb') as handle:
            def write(raw):handle.write(raw);checksum.update(raw)
            write(b'AIRACE-INTEGER-ARRAY-V1\n');write(len(header).to_bytes(8,'big'));write(header)
            for item in value.flat:
                if not isinstance(item,(int,np.integer)):
                    raise TypeError('Object input arrays must contain exact integers')
                integer=int(item);length=(abs(integer).bit_length()+7)//8
                write((length if integer>=0 else -length).to_bytes(8,'big',signed=True))
                if length:write(abs(integer).to_bytes(length,'big'))
            handle.flush();os.fsync(handle.fileno())
        key=checksum.hexdigest();target=folder/(key+'.ints')
        if target.exists():
            if sha(target)!=key:raise ValueError('Corrupt exact input blob: '+str(target))
            temp.unlink()
        else:temp.replace(target)
        return {'blob':str(target.relative_to(out)),'file_sha256':key,
                'encoding':'signed-length-prefixed-bigints-v1','shape':list(value.shape),'dtype':'object-integer'}
    finally:
        temp.unlink(missing_ok=True)


def source_files():
    names = set()
    for directory in ('solvers', 'versions', 'scripts'):
        names.update(str(p.relative_to(ROOT)) for p in (ROOT / directory).rglob('*')
                     if p.is_file() and p.suffix in ('.py', '.cpp', '.hpp', '.h', '.json')
                     and '__pycache__' not in p.parts)
    names.update(str(p.relative_to(ROOT)) for p in ROOT.glob('requirements*.txt'))
    return {name: sha(ROOT / name) for name in sorted(names)}


def runtime():
    versions = {name: importlib.metadata.version(name) for name in ('numpy', 'scipy')}
    if versions != {'numpy': '1.26.4', 'scipy': '1.14.1'}:
        raise ValueError('Use requirements-solver.txt: NumPy 1.26.4 and SciPy 1.14.1 are required')
    config = io.StringIO()
    with redirect_stdout(config):
        np.show_config()
    return {'python': sys.version, 'executable': sys.executable, 'packages': versions,
            'platform': platform.platform(), 'libc': platform.libc_ver(),
            'compiler': subprocess.check_output([os.environ.get('CXX', 'g++'), '--version'], text=True),
            'numpy_config': config.getvalue(),
            'cpu_features': np.core._multiarray_umath.__cpu_features__}


def groups(args):
    result = []
    for n, horizon, costs in GROUPS:
        label = f'h{horizon}-n{n}'
        argv = ['--out', str(args.out / 'raw' / label), '--classes', 'project', '--valuations', 'macro',
                '--costs', *map(str, costs), '--finance', 'fixed', '--countries', str(n),
                '--paths', '256', '--heldout-paths', '4096', '--seed', '20261211', '--years', '60',
                '--workers', str(args.workers), '--chunk', str(args.chunk), '--environment', 'base',
                '--forecast-horizon', str(horizon)]
        result.append({'label': label, 'n': n, 'horizon': horizon, 'costs': costs, 'argv': argv})
    return result


def independent_args(args):
    return ['--out', str(args.out / 'raw' / 'equilibria'), '--classes', 'constant', 'climate', 'project',
            '--valuations', 'constant', 'macro', '--costs', '0', '--finance', 'fixed', '--countries', 'both',
            '--objective', 'both', '--paths', '64', '--heldout-paths', '256', '--seed', '20261211',
            '--years', '60', '--workers', str(args.workers), '--rounds', '12', '--chunk', str(args.chunk),
            '--environment', 'base', '--forecast-horizon', '12']


def plan(args):
    return {'schema': SCHEMA, 'experiment': args.experiment, 'out': str(args.out),
            'shared_cases': 10, 'rules_per_shared_case': 225, 'training_paths': 256,
            'heldout_paths': 4096, 'seed': 20261211, 'heldout_seed': 21252448, 'years': 60,
            'commands': [[sys.executable, '-m', 'solvers.project_coordination', *g['argv']] for g in groups(args)] +
                [[sys.executable, '-m', 'solvers.project_exhaustive', *independent_args(args)],
                 [sys.executable, 'scripts/validate_project_mixtures.py', '--run', str(args.out/'raw/equilibria'),
                  '--out', str(args.out/'raw/mixtures'), '--workers', str(args.workers)]],
            'historical_elapsed_seconds': {'ten_shared_cases': 871.7139986446127,
                                          '24_independent_cases': 464.7069725263864,
                                          'one_genuine_mixture': 21.549284484237432},
            'scope': 'New full shared-rule search, 24 independent cases, newly selected genuine mixtures and diagnostics. Historical files are never inputs to winner selection.'}


class OutcomeCache:
    """Record actual model inputs; memoize only identical numerical calls."""
    def __init__(self, inner, runner, label):
        self.inner, self.runner, self.label = inner, runner, label
        self.input_key = runner.snapshot(inner, label)
        self.folder = runner.out / 'checkpoints' / label

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def outcomes(self, profiles, pathwise=False):
        a = np.ascontiguousarray(profiles, dtype=np.float64)
        key = digest(canonical({'input': self.input_key, 'profiles': array_digest(a), 'pathwise': bool(pathwise)}))
        data, receipt = self.folder / (key + '.npy'), self.folder / (key + '.json')
        hit = receipt.exists()
        if hit:
            record = read(receipt)
            if (record['input_key'] != self.input_key or record['profile_key'] != array_digest(a)
                    or record['pathwise'] != bool(pathwise) or not data.exists() or sha(data) != record['sha256']):
                raise ValueError('Corrupt numerical checkpoint: ' + str(data))
            result = np.load(data, allow_pickle=False)
            if list(result.shape) != record['shape'] or result.dtype.str != record['dtype'] or not np.isfinite(result).all():
                raise ValueError('Invalid cached numerical array: ' + str(data))
            if record.get('decisions') and sha(self.runner.out/record['decisions']['path']) != record['decisions']['sha256']:
                raise ValueError('Corrupt decision checkpoint: '+str(receipt))
        else:
            before = dict(getattr(self.inner, 'precision_stats', {}))
            decisions = None
            if pathwise and hasattr(self.inner, 'audit_outcomes'):
                audited = self.inner.audit_outcomes(profiles)
                result, decisions = audited['outcomes'], audited['decisions']
            else:
                result = self.inner.outcomes(profiles, pathwise=pathwise)
            if not np.isfinite(result).all():
                raise ArithmeticError('Nonfinite numerical outcomes; checkpoint not saved')
            atomic_array(data, result)
            record = {'sha256': sha(data), 'input_key': self.input_key,
                      'profile_key': array_digest(a), 'pathwise': bool(pathwise),
                      'shape': list(result.shape), 'dtype': result.dtype.str,
                      'precision_stats_before': before,
                      'precision_stats_after': dict(getattr(self.inner, 'precision_stats', {}))}
            if decisions is not None:
                tape = self.folder/(key+'.decisions.npy');atomic_array(tape, decisions)
                record['decisions']={'path':str(tape.relative_to(self.runner.out)), 'sha256':sha(tape),
                                     'shape':list(decisions.shape), 'dtype':decisions.dtype.str,
                                     'channels':['mode','control_before','project','constitution']}
            atomic_json(receipt, record)
        self.runner.status('running', active=self.label, cached=hit,
                           profiles=1 if a.ndim == 2 else len(a), pathwise=bool(pathwise))
        return result

    def payoffs(self, *args, **kwargs):
        return type(self.inner).payoffs(self, *args, **kwargs)

    def audit_outcomes(self, profiles):
        """Reuse a pathwise checkpoint and its verified, unpickled decision tape."""
        result = self.outcomes(profiles, pathwise=True)
        a = np.ascontiguousarray(profiles, dtype=np.float64)
        key = digest(canonical({'input': self.input_key, 'profiles': array_digest(a), 'pathwise': True}))
        record = read(self.folder/(key+'.json'))
        if not record.get('decisions'):
            raise ValueError('This evaluator has no audited decision tape')
        decisions = np.load(self.runner.out/record['decisions']['path'], allow_pickle=False)
        return {'outcomes': result, 'decisions': decisions}

    def report(self, *args, **kwargs):
        return type(self.inner).report(self, *args, **kwargs)


class Runner:
    def __init__(self, args):
        self.args, self.out, self.started = args, args.out, time.monotonic()
        sources = source_files()
        self.contract = {'schema': SCHEMA, 'experiment': args.experiment, 'plan': plan(args),
                         'source_sha256': sources, 'source_tree_sha256': digest(canonical(sources)),
                         'runtime': runtime()}
        manifest = self.out / 'manifest.json'
        if args.resume:
            if not manifest.exists() or read(manifest)['contract'] != json.loads(canonical(self.contract)):
                raise ValueError('Resume requires the identical source/runtime/plan contract; use a new output directory')
        else:
            self.out.mkdir(parents=True, exist_ok=False)
            for name in sources:
                target = self.out/'source_snapshot'/name; target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT/name, target)
            atomic_json(manifest, {'created_at': utc(), 'contract': self.contract,
                'git_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                'git_status': subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True),
                'identity_note': 'Source-tree digest identifies executed files even when the working tree is not committed.'})
        self.status('ready')

    def status(self, state, **details):
        value = {'status': state, 'updated_at': utc(), 'elapsed_this_process_seconds': time.monotonic()-self.started,
                 'experiment': self.args.experiment, **details}
        atomic_json(self.out/'status.json', value)
        with (self.out/'status.jsonl').open('a') as handle:
            handle.write(json.dumps(value, allow_nan=False)+'\n')
        print(json.dumps(value, allow_nan=False), flush=True)

    def unchanged(self):
        if source_files() != self.contract['source_sha256']:
            raise ValueError('Source files changed during the experiment; stop rather than mix model versions')

    def snapshot(self, evaluator, label):
        arrays, exact_values = {}, {}
        objects = [('economy', evaluator)]
        if hasattr(evaluator, 'politics'):
            objects.append(('politics', evaluator.politics))
        for prefix, obj in objects:
            for name, value in vars(obj).items():
                if isinstance(value, np.ndarray) and value.dtype.hasobject:
                    arrays[prefix+'.'+name] = save_integer_array(self.out, value)
                elif isinstance(value, Fraction) or ('denominator' in name and isinstance(value, (int,np.integer))) or (name.startswith('exact_') and isinstance(value,(tuple,list))):
                    exact_values[prefix+'.'+name] = exact_json(value)
                elif isinstance(value, np.ndarray):
                    if not np.isfinite(value).all():
                        raise ValueError('Nonfinite actual input: '+prefix+'.'+name)
                    key = array_digest(value); target = self.out/'blobs'/(key+'.npy')
                    if target.exists():
                        if array_digest(np.load(target, allow_pickle=False)) != key:
                            raise ValueError('Corrupt frozen input: '+str(target))
                    else:
                        atomic_array(target, value)
                    arrays[prefix+'.'+name] = {'blob': str(target.relative_to(self.out)), 'array_sha256': key,
                                               'file_sha256': sha(target), 'shape': list(value.shape), 'dtype': value.dtype.str}
        # Also retain the rates returned by the shared economic reference. v9's
        # actually consumed political rates and macro constants are above.
        for name, value in zip(('reference_alpha', 'reference_execution'), evaluator.ref.rates(evaluator.config)):
            key = array_digest(value); target = self.out/'blobs'/(key+'.npy')
            if not target.exists(): atomic_array(target, value)
            arrays[name] = {'blob': str(target.relative_to(self.out)), 'array_sha256': key,
                           'file_sha256': sha(target), 'shape': list(value.shape), 'dtype': value.dtype.str}
        binary = Path(evaluator.lib._name); binary_hash = sha(binary)
        target = self.out/'binaries'/(binary_hash+'.so'); target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists(): shutil.copyfile(binary, target)
        value = {'arrays': arrays, 'exact_values': exact_values, 'config': evaluator.config, 'rules': getattr(evaluator, 'rules', None),
                 'forecast_spec': getattr(evaluator, 'forecast_spec', None),
                 'metrics': list(evaluator.metrics), 'paths': evaluator.paths, 'years': evaluator.years,
                 'seed': evaluator.seed, 'n': evaluator.n, 'binary_sha256': binary_hash,
                 'binary': str(target.relative_to(self.out)), 'source_tree_sha256': self.contract['source_tree_sha256'],
                 'numerical_contract': getattr(evaluator, 'numerical_contract', None),
                 'initial_precision_stats': dict(getattr(evaluator, 'precision_stats', {})),
                 'refinement_callback': ('solvers.project_country.ProjectCountryEvaluator._refine_current_vote'
                      if hasattr(evaluator, '_refine_current_vote') else None)}
        fingerprint = digest(canonical(value)); dest = self.out/'snapshots'/(label+'.json')
        if dest.exists() and read(dest) != json.loads(canonical(value)):
            raise ValueError('Actual numerical inputs changed on resume: '+label)
        atomic_json(dest, value)
        return fingerprint

    @contextmanager
    def recording(self, label):
        from solvers import project_country
        original = project_country.ProjectCountryEvaluator
        count = 0
        def factory(*args, **kwargs):
            nonlocal count
            name = f'{label}/evaluator-{count:03d}'; count += 1
            return OutcomeCache(original(*args, **kwargs), self, name)
        with patch.object(project_country, 'ProjectCountryEvaluator', factory):
            yield

    def step(self, label, folder, action):
        self.unchanged()
        receipt = self.out/'checkpoints'/'steps'/(label.replace('/', '__')+'.json')
        if receipt.exists():
            for name, checksum in read(receipt)['files_sha256'].items():
                if not (self.out/name).is_file() or sha(self.out/name) != checksum:
                    raise ValueError('Completed step was modified: '+name)
            self.status('running', active=label, step_cached=True)
            return
        if folder.exists():
            failed = self.out/'attempts'/(label.replace('/', '__')+'-'+str(time.time_ns()))
            failed.parent.mkdir(parents=True, exist_ok=True); folder.rename(failed)
        self.status('running', active=label, step_cached=False)
        action(folder)
        self.unchanged()
        files = {str(p.relative_to(self.out)): sha(p) for p in sorted(folder.rglob('*')) if p.is_file()}
        if not files: raise ValueError('Step produced no artifacts: '+label)
        atomic_json(receipt, {'completed_at': utc(), 'files_sha256': files})

    def audit(self, folder, name):
        from scripts.audit_project import audit_run
        result = audit_run(folder, source_root=self.out/'source_snapshot')
        atomic_json(self.out/'audits'/(name+'.json'), result)
        if not result['integrity_passed']:
            raise ValueError('Artifact audit failed: '+name)
        # A failed equilibrium certificate is a scientific result, not a corrupt run.
        return result

    def shared(self):
        from solvers import project_coordination as c, project_exhaustive as e
        for group in groups(self.args):
            a = e.parse_args(group['argv'], coordination=True); folder = a.out
            folder.mkdir(parents=True, exist_ok=True)
            manifest = e.run_manifest(a, 'coordination', len(group['costs']))
            manifest.update(criteria=c.CRITERIA, scope=c.SCOPE)
            atomic_json(folder/'manifest.json', manifest)
            rows = []
            for fee in group['costs']:
                case = e.family_name('macro', 'project', fee, group['n'])
                label = group['label']+'/'+case
                def execute(destination, fee=fee, label=label):
                    with self.recording(label):
                        c.run_case(destination, n=group['n'], rule_class='project', valuation='macro', cost=fee,
                            finance='fixed', paths=256, heldout_paths=4096, seed=20261211, years=60,
                            workers=self.args.workers, chunk=self.args.chunk, forecast_horizon=group['horizon'])
                self.step(label, folder/case, execute)
                rows.append(dict(case=case, **read(folder/case/'result.json')))
                atomic_json(folder/'summary.json', rows)
            atomic_json(folder/'completed.json', dict(status='finished', completed=len(rows), total=len(rows), all_cases_run=True))
            self.audit(folder, group['label'])

    def independent(self):
        from solvers import project_exhaustive as e
        a = e.parse_args(independent_args(self.args)); folder = a.out
        folder.mkdir(parents=True, exist_ok=True)
        atomic_json(folder/'manifest.json', e.run_manifest(a, 'equilibrium', 24)); rows = []
        for valuation, cls, fee, n in e.family_grid(a):
            family = e.family_name(valuation, cls, fee, n); label = 'equilibria/'+family
            def execute(destination, valuation=valuation, cls=cls, fee=fee, n=n, label=label):
                with self.recording(label):
                    e.run_family(destination, n=n, rule_class=cls, valuation=valuation, cost=fee, finance='fixed',
                        objectives=['relative', 'growth'], paths=64, heldout_paths=256, seed=20261211, years=60,
                        workers=self.args.workers, rounds=12, chunk=self.args.chunk, forecast_horizon=12)
            self.step(label, folder/family, execute)
            for objective in ('relative', 'growth'):
                case=family+'/'+objective; rows.append(dict(case=case, **read(folder/case/'result.json')))
            atomic_json(folder/'summary.json', rows)
        e.add_comparisons(folder, rows)
        atomic_json(folder/'completed.json', dict(status='finished', completed=24, total=24, all_cases_run=True))
        self.audit(folder, 'equilibria')

    def mixtures(self):
        from scripts import validate_project_mixtures as m
        folder = self.out/'raw/mixtures'
        def execute(destination):
            destination.mkdir(parents=True)
            try:
                root, cases, snapshot = m.discover(self.out/'raw/equilibria', repo=ROOT)
            except m.AuditError as exc:
                if str(exc) != 'No eligible mixed cases; --include-pure permits degenerate supports': raise
                atomic_json(destination/'summary.json', [])
                atomic_json(destination/'completed.json', {'status':'no_genuine_mixtures_selected','completed':0,'total':0})
                return
            atomic_json(destination/'manifest.json', dict(version='v9-mixture-validation',
                cases=[case['name'] for case in cases], training_run_manifest_sha256=m.sha(self.out/'raw/equilibria/manifest.json'),
                input_snapshot=snapshot, validator_sha256=m.sha(Path(m.__file__)), paths_override=None,
                seed_override=None, include_pure=False, scope=m.SCOPE))
            rows=[]
            for case in cases:
                with self.recording('mixtures/'+case['name']):
                    row=m.validate_case(case, destination/case['name'], workers=self.args.workers, chunk=self.args.chunk)
                rows.append(row); atomic_json(destination/'summary.json', rows)
            atomic_json(destination/'completed.json', dict(status='finished', completed=len(rows), total=len(rows)))
            atomic_json(destination/'audit.json', m.audit_run(destination, repo=ROOT))
        self.step('mixtures', folder, execute)

    def diagnostics(self):
        for name, module_name, extra in [
            ('mechanism', 'scripts.project_mechanism', ['--horizons','6','12','24']),
            ('cost', 'scripts.project_cost_mechanism', ['--paths','4096','--seed','21252448','--years','60',
                 '--forecast-horizon','6','--workers',str(self.args.workers),'--cost','.1']),
            ('veto', 'scripts.project_veto_regimes', ['--forecast-horizon','12','--influence','1'])]:
            def execute(destination, name=name, module_name=module_name, extra=extra):
                module=importlib.import_module(module_name)
                with self.recording('diagnostics/'+name):
                    if name in ('cost', 'mechanism'):
                        # These modules bind their evaluator class at import time.
                        from solvers import project_country
                        with patch.object(module, 'ProjectCountryEvaluator', project_country.ProjectCountryEvaluator):
                            module.main(['--out',str(destination),*extra])
                    else: module.main(['--out',str(destination),*extra])
            self.step('diagnostics/'+name, self.out/'diagnostics'/name, execute)

    def compact(self):
        folder=self.out/'compact'; folder.mkdir(exist_ok=True)
        summary={'coordination':[], 'equilibria':[], 'mixture_results':[],
                 'experiment':self.args.experiment, 'model_source_commit':read(self.out/'manifest.json')['git_commit'],
                 'source_tree_sha256':self.contract['source_tree_sha256'], 'numerical_version':'stable-political-decisions',
                 'source_manifest':'../manifest.json'}
        for group in groups(self.args):
            for row in read(self.out/'raw'/group['label']/'summary.json'):
                fm=read(self.out/'raw'/group['label']/row['case']/'manifest.json'); validation={}
                for criterion, result in row['heldout'].items():
                    validation[criterion]=dict(result, best_rule=fm['rules'][int(result['best_index'])],
                        static_rule=fm['rules'][int(result['static_index'])])
                summary['coordination'].append(dict(run=group['label'],case=row['case'],horizon=group['horizon'],
                    fee=row['rule_cost'],valuation=row['valuation'],countries=row['countries'],paths=256,
                    heldout_paths=4096,elapsed_seconds=row['elapsed_seconds'],validation=validation))
        # Retain complete fresh equilibrium records, rather than silently
        # inheriting old certificates or compressing away failed checks.
        summary['equilibria']=read(self.out/'raw/equilibria/summary.json')
        summary['equilibrium_status']='recomputed'
        summary['mixture_results']=read(self.out/'raw/mixtures/summary.json')
        summary['mixture_progress']=read(self.out/'raw/mixtures/completed.json')
        atomic_json(folder/'summary.json', summary)
        for source,target in [('mechanism/mechanism.json','mechanism.json'),('mechanism/threshold-values.csv','threshold-values.csv'),
                              ('veto/local-veto.json','local-veto.json'),('veto/regimes.csv','local-veto-regimes.csv')]:
            shutil.copyfile(self.out/'diagnostics'/source, folder/target)
        atomic_json(folder/'cost-mechanism.json', {name:read(self.out/'diagnostics/cost'/name)
            for name in ('trace-summary.json','paired-summary.json','provenance.json')})
        atomic_json(folder/'audits.json', {p.stem:read(p) for p in sorted((self.out/'audits').glob('*.json'))})
        (folder/'README.md').write_text('# '+self.args.experiment+'\n\n'
            'Новый полный перебор: 225 общих правил, выбор на 256 траекториях, независимая проверка на 4096; '
            'сама экономика моделируется 60 лет.\n\n'
            'Отдельно заново рассчитаны 24 самостоятельные игры стран и проверены новые смешанные поддержки. '
            'Непройденный сертификат сохраняется как результат. Исторические результаты не копируются.\n')
        files={str(p.relative_to(self.out)):sha(p) for p in folder.iterdir() if p.is_file()}
        atomic_json(folder/'manifest.json', {'experiment':self.args.experiment,'files_sha256':files,
            'source_tree_sha256':self.contract['source_tree_sha256'],'schema':SCHEMA,'completed_at':utc(),
            'equilibrium_schema':'Full run_family records; exporter must derive classifications from these fresh heldout records.'})

    def run(self):
        try:
            self.shared(); self.independent(); self.mixtures(); self.diagnostics(); self.compact()
            self.unchanged(); self.status('finished', shared_cases=10, independent_cases=24,
                                         compact=str(self.out/'compact'))
        except BaseException as exc:
            self.status('interrupted' if isinstance(exc, KeyboardInterrupt) else 'failed', error=str(exc))
            raise


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True);p.add_argument('--experiment',required=True)
    p.add_argument('--workers',type=int,default=16);p.add_argument('--chunk',type=int,default=32)
    p.add_argument('--run',action='store_true');p.add_argument('--resume',action='store_true')
    args=p.parse_args(argv);args.out=args.out.resolve()
    if args.workers<1 or args.chunk<1:p.error('Positive workers and chunk required')
    if args.resume and not args.run:p.error('--resume requires --run')
    if not args.run:
        print(json.dumps(plan(args),indent=2));return 0
    Runner(args).run();return 0


if __name__=='__main__':
    raise SystemExit(main())
