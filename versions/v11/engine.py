"""Strict transport, build provenance and resumable execution for native v11.

This module does not choose policies, change economic inputs, fit a model or
claim that a numerical gate is mathematically sufficient. Scientific execution
requires independently prepared, hash-bound gate receipts, and successful
native gate results. Benchmark artifacts are explicitly non-scientific.
"""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from typing import Mapping

import numpy as np

from .design import (COMMON_REFERENCE_BUDGET, COMMON_REFERENCE_LOG_GROWTH,
                     COMPENSATION_CAP_SENSITIVITY, PowerRule, RightsRule)
from .control_width import CONTROL_WIDTH_CONTRACT, validate_control_path

ROOT = Path(__file__).resolve().parents[2]
NATIVE_DIR = Path(__file__).with_name('native')
REQUEST_SCHEMA = 'ai-race-v11-native-request/3'
RESULT_SCHEMA = 'ai-race-v11-native-result/3'
FISCAL_RULE_ID = 'domestic_senior_cash_arrears_v1'
FISCAL_COUNT_FIELDS = ('country_years', 'country_paths', 'triggered_years',
                      'triggered_paths', 'levy_years', 'unpaid_years',
                      'arrears_state_years', 'new_arrears_years', 'levy_only_years',
                      'carried_arrears_years', 'arrears_cleared_years')
FISCAL_AMOUNT_FIELDS = ('total_levy', 'total_new_arrears', 'maximum_arrears')
FISCAL_PATH_FIELDS = ('fiscal_complete_path', 'fiscal_failed_path', 'fiscal_open_path')
MANIFEST_SCHEMA = 'ai-race-v11-run-manifest/1'
GATE_SCHEMA = 'ai-race-v11-gate-receipt/1'
SCIENTIFIC_STAGES = frozenset({'calibration', 'pilot', 'search', 'validation', 'final', 'audit'})
BENCHMARK_STAGES = frozenset({'native_benchmark', 'component_benchmark'})
GATES = ('finite', 'continuation', 'refinement')
UINT64_MAX = 2**64 - 1
IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,159}\Z')
HEX256 = re.compile(r'[0-9a-f]{64}\Z')
RUNNER_FILES = ('versions/v11/engine.py', 'versions/v11/design.py',
                'versions/v11/control_width.py', 'scripts/run_v11_study.py')


def encoded(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False,
                       separators=(',', ':'), allow_nan=False)+'\n').encode('utf-8')


def object_sha256(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def file_sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def strict_json(raw):
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError(f'Duplicate JSON key: {key}')
            value[key] = item
        return value
    def invalid(value):
        raise ValueError(f'Nonfinite JSON constant: {value}')
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)


def _finite(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f'{label} must be finite numeric data')
    return value


def _integer(value, label, minimum=1, maximum=None):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f'{label} must be an integer >= {minimum}')
    if maximum is not None and value > maximum:
        raise ValueError(f'{label} exceeds {maximum}')
    return value


def uint64_string(value, label):
    if not isinstance(value, str) or re.fullmatch(r'0|[1-9][0-9]*', value) is None:
        raise ValueError(f'{label} must be a canonical decimal uint64 string')
    if int(value) > UINT64_MAX:
        raise ValueError(f'{label} exceeds uint64')
    return value


def _identifier(value, label):
    if not isinstance(value, str) or IDENTIFIER.fullmatch(value) is None:
        raise ValueError(f'Invalid {label}; safe nonempty file identifier required')
    return value


def _sha(value, label):
    if not isinstance(value, str) or HEX256.fullmatch(value) is None:
        raise ValueError(f'{label} must be a full lowercase SHA256')
    return value


def _matrix(value, rows, columns, label):
    if not isinstance(value, list) or len(value) != rows:
        raise ValueError(f'{label}: expected {rows} rows')
    for row in value:
        if not isinstance(row, list) or len(row) != columns:
            raise ValueError(f'{label}: expected {columns} columns')
        for item in row:
            _finite(item, label)


def validate_economic_input(value, years=60):
    """Validate shapes and finite transport without rewriting physical arrays."""
    if not isinstance(value, dict) or set(value) != {'initial', 'model'}:
        raise ValueError('economic_input must contain initial and model')
    initial, model = value['initial'], value['model']
    if not isinstance(initial, dict) or not isinstance(model, dict):
        raise ValueError('Economic initial/model objects required')
    _matrix(initial.get('Stocks'), 3, 7, 'initial Stocks')
    if 'DomesticArrears' in initial:
        arrears = initial['DomesticArrears']
        if not isinstance(arrears, list) or len(arrears) != 3:
            raise ValueError('initial DomesticArrears must contain three entries')
        for value in arrears:
            if _finite(value, 'initial DomesticArrears') < 0:
                raise ValueError('initial DomesticArrears cannot be negative')
    previous = initial.get('Previous')
    if not isinstance(previous, list) or len(previous) != 3:
        raise ValueError('initial Previous must have three entries')
    for direction in previous:
        _integer(direction, 'initial Previous direction', 0, 2)
    _integer(model.get('N'), 'number of inherited economies', 3, 3)
    _matrix(model.get('Country'), 3, 10, 'Country')
    for name, minimum in [('Constants', 19), ('Supply', years), ('Growth', years+1)]:
        vector = model.get(name)
        if not isinstance(vector, list) or len(vector) < minimum:
            raise ValueError(f'{name} has insufficient frozen input entries')
        for number in vector:
            _finite(number, name)
    grid = model.get('GridCap')
    if not isinstance(grid, list) or len(grid) < years:
        raise ValueError('GridCap has insufficient frozen years')
    _matrix(grid, len(grid), 3, 'GridCap')
    targets = model.get('Targets')
    if not isinstance(targets, list) or len(targets) != 3:
        raise ValueError('Targets must have three entries')
    for item in targets:
        _finite(item, 'Targets')
    discount = _finite(model.get('Discount'), 'economic Discount')
    if not 0 < discount < 1:
        raise ValueError('economic Discount must be in (0,1)')
    return value


def snapshot_economic_input(path, expected_sha256=None):
    """Read an existing frozen economic snapshot; never derive or fill arrays."""
    path = Path(path)
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError('Frozen economic input checksum differs')
    value = strict_json(raw)
    validate_economic_input(value)
    return dict(economic_input=value, sha256=digest, source=str(path.resolve()))


def request_context(request):
    """No evaluation seed or outcomes enter independently prepared gate scope."""
    return {name: request[name] for name in (
        'world_id', 'params', 'policies', 'widths', 'years', 'solver',
        'economic_input', 'normalization', 'fiscal_rule', 'control_width_contract')}


def validate_request(request):
    required = {'schema', 'case_id', 'stage', 'world_id', 'params', 'policies',
                'widths', 'path_ids', 'seed', 'namespace', 'years', 'solver',
                'economic_input', 'normalization', 'fiscal_rule', 'control_width_contract',
                'gate_receipts', 'trace'}
    if not isinstance(request, dict) or set(request) != required:
        raise ValueError(f'Native request keys differ: expected {sorted(required)}')
    if request['schema'] != REQUEST_SCHEMA:
        raise ValueError('Unsupported native request schema')
    if request['fiscal_rule'] != FISCAL_RULE_ID:
        raise ValueError('The approved common fiscal rule must be explicit')
    if request['control_width_contract'] != CONTROL_WIDTH_CONTRACT:
        raise ValueError('The mandatory annual control-width observation contract must be explicit')
    _identifier(request['case_id'], 'case_id')
    _identifier(request['world_id'], 'world_id')
    if request['stage'] not in SCIENTIFIC_STAGES | BENCHMARK_STAGES:
        raise ValueError('Unknown execution stage')
    if not isinstance(request['namespace'], str) or not request['namespace'].strip():
        raise ValueError('An explicit stochastic namespace is required')
    if len(request['namespace']) > 256 or any(ord(c) < 32 for c in request['namespace']):
        raise ValueError('Invalid stochastic namespace')
    uint64_string(request['seed'], 'seed')
    paths = request['path_ids']
    if not isinstance(paths, list) or not paths:
        raise ValueError('An explicit nonempty path ID sequence is required')
    for item in paths:
        uint64_string(item, 'path_id')
    if len(set(paths)) != len(paths) or paths != sorted(paths, key=int):
        raise ValueError('Path IDs must be unique and in increasing numeric order')
    _integer(request['years'], 'declared reporting horizon', 60, 60)
    params = request['params']
    if not isinstance(params, dict) or not params:
        raise ValueError('Explicit numeric world parameters are required')
    for name, value in params.items():
        if not isinstance(name, str) or not name:
            raise ValueError('Parameter names must be nonempty strings')
        _finite(value, 'parameter '+name)
    beta = _finite(params.get('discount'), 'parameter discount')
    if not 0 < beta < 1:
        raise ValueError('discount must be in (0,1)')
    if params.get('compensation_cap_fraction') not in COMPENSATION_CAP_SENSITIVITY:
        raise ValueError('Explicit registered compensation_cap_fraction required')
    policies = request['policies']
    if not isinstance(policies, list) or len(policies) != 3:
        raise ValueError('Exactly one institutional policy for each of three countries required')
    for policy in policies:
        if not isinstance(policy, dict) or set(policy) != {'power', 'rights'}:
            raise ValueError('Each policy must contain power and rights')
        try:
            power = PowerRule(**policy['power'])
            rights = RightsRule(**policy['rights'])
        except (TypeError, KeyError) as error:
            raise ValueError('Invalid institutional policy fields') from error
        if asdict(power) != policy['power'] or asdict(rights) != policy['rights']:
            raise ValueError('Policies must already use canonical effective rights/power fields')
    widths = request['widths']
    if not isinstance(widths, list) or len(widths) != 3:
        raise ValueError('Three political widths required')
    for width in widths:
        _integer(width, 'political width', 2, 20)
    solver = request['solver']
    names = {'horizon', 'action_cap', 'amendment_cap', 'iterations',
             'planning_paths', 'fit_paths', 'audit_paths'}
    if not isinstance(solver, dict) or set(solver) != names:
        raise ValueError('All declared solver budgets must be explicit')
    for name, value in solver.items():
        _integer(value, 'solver '+name)
    normalization = request['normalization']
    expected = dict(initial_scale=COMMON_REFERENCE_BUDGET,
                    log_growth=COMMON_REFERENCE_LOG_GROWTH)
    if normalization != expected or any(isinstance(v, bool) for v in normalization.values()):
        raise ValueError('Every request must use the approved common exogenous numeraire')
    validate_economic_input(request['economic_input'], request['years'])
    if request['economic_input']['model']['Discount'] != beta:
        raise ValueError('Economic and political discount parameters disagree')
    if not isinstance(request['trace'], bool) or not isinstance(request['gate_receipts'], list):
        raise ValueError('trace must be boolean and gate_receipts an array')
    # Reject NaN in nested, otherwise opaque gate/diagnostic declarations too.
    encoded(request)
    return request


def validate_gate_receipts(request, native_sha256, evidence_hashes=()):
    expected = object_sha256(request_context(request))
    covered = set()
    evidence_hashes = set(evidence_hashes)
    for receipt in request['gate_receipts']:
        if not isinstance(receipt, dict) or receipt.get('schema') != GATE_SCHEMA:
            raise ValueError('Explicit native gate receipt schema required')
        if receipt.get('case_context_sha256') != expected or receipt.get('native_sha256') != native_sha256:
            raise ValueError('Gate receipt belongs to different case inputs or binary')
        evidence = _sha(receipt.get('evidence_sha256'), 'gate evidence SHA256')
        if evidence not in evidence_hashes:
            raise ValueError('Gate evidence must be a verified, frozen input artifact')
        statuses = receipt.get('gate_status')
        if not isinstance(statuses, dict):
            raise ValueError('Gate status object required')
        for name in GATES:
            if name in statuses:
                if statuses[name] is not True:
                    raise ValueError(f'Input scientific gate {name} has not passed')
                covered.add(name)
    if set(GATES) - covered:
        raise ValueError('Scientific execution requires finite, continuation and refinement receipts')


def native_source_hashes(directory=NATIVE_DIR):
    directory = Path(directory).resolve()
    paths = sorted(p for p in directory.rglob('*') if p.is_file()
                   and (p.suffix == '.go' or p.name in {'go.mod', 'go.sum'}))
    if not any(p.name == 'go.mod' for p in paths):
        raise ValueError('Native Go module is missing')
    return {p.relative_to(directory).as_posix(): file_sha256(p) for p in paths}


def _go_toolchain(explicit=None):
    configured = explicit or os.environ.get('AI_RACE_V11_GO')
    candidates = [configured] if configured else [shutil.which('go'), '/usr/local/go/bin/go', '/opt/go/bin/go']
    errors = []
    for candidate in dict.fromkeys(p for p in candidates if p):
        path = shutil.which(str(candidate)) or str(candidate)
        try:
            result = subprocess.run([path, 'version'], capture_output=True, text=True, timeout=15, check=False)
        except (OSError, subprocess.SubprocessError):
            errors.append(str(candidate)); continue
        match = re.fullmatch(r'go version go(\d+)\.(\d+)(?:\.\d+)?(?:[a-z]+\d+)? [A-Za-z0-9_]+/[A-Za-z0-9_]+\s*', result.stdout)
        if result.returncode or match is None or tuple(map(int, match.groups())) < (1, 18):
            errors.append(str(candidate)); continue
        return Path(path).resolve(), result.stdout.strip()
    raise RuntimeError('No verified Go >=1.18 compiler. Set --go or AI_RACE_V11_GO; checked: '+', '.join(errors))


def _atomic_bytes(path, raw):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name+'.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _atomic_json(path, value):
    _atomic_bytes(path, encoded(value))


def _immutable_json(path, value):
    path = Path(path)
    if path.exists():
        if path.read_bytes() != encoded(value):
            raise ValueError(f'Frozen artifact differs; use a new output directory: {path.name}')
    else:
        _atomic_json(path, value)


@contextmanager
def _exclusive_lock(path):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError('Another writer holds this run/build lock') from error
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def build_native(go=None, cache_dir=None, native_dir=NATIVE_DIR):
    """Content-addressed, offline Go build; an unrelated executable named go fails."""
    native_dir = Path(native_dir).resolve()
    compiler, version = _go_toolchain(go)
    environment = os.environ.copy()
    environment.update(CGO_ENABLED='0', GOWORK='off', GOTOOLCHAIN='local', GOPROXY='off', GOSUMDB='off')
    keys = ['GOOS', 'GOARCH', 'GOVERSION', 'GOROOT', 'GOTOOLDIR', 'CGO_ENABLED', 'GOFLAGS']
    process = subprocess.run([str(compiler), 'env', '-json', *keys], env=environment,
                             capture_output=True, text=True, timeout=30, check=False)
    if process.returncode:
        raise RuntimeError('Verified Go compiler failed its environment probe: '+process.stderr[-2000:])
    go_environment = strict_json(process.stdout)
    sources = native_source_hashes(native_dir)
    build_inputs = dict(schema='ai-race-v11-go-build/1', compiler_sha256=file_sha256(compiler),
                        compiler_version=version, environment=go_environment,
                        controlled_environment={key: environment[key] for key in ('CGO_ENABLED','GOWORK','GOTOOLCHAIN','GOPROXY','GOSUMDB')},
                        flags=['-trimpath', '-buildvcs=false'], source_sha256=sources)
    tool_dir = Path(go_environment['GOTOOLDIR'])
    build_inputs['compiler_tools_sha256'] = {name: file_sha256(tool_dir/name)
                                             for name in ('compile', 'link') if (tool_dir/name).is_file()}
    key = object_sha256(build_inputs)
    cache = Path(cache_dir or ROOT/'out/compiled/v11'); cache.mkdir(parents=True, exist_ok=True)
    target = cache/f'v11-native-{key}'
    receipt_path = Path(str(target)+'.build.json')
    with _exclusive_lock(cache/f'{key}.lock'):
        if target.is_file() and receipt_path.is_file():
            receipt = strict_json(receipt_path.read_bytes())
            if receipt.get('build_inputs') != build_inputs or receipt.get('native_sha256') != file_sha256(target):
                raise ValueError('Native build cache checksum/provenance mismatch')
        else:
            # An interrupted build can leave an unreceipted binary. Rebuild
            # that deterministic key; never bless its old bytes as completed.
            if ((target.exists() and not target.is_file())
                    or (receipt_path.exists() and not receipt_path.is_file())):
                raise ValueError('Native cache paths must be regular files')
            fd, temporary = tempfile.mkstemp(prefix='build-', dir=cache); os.close(fd)
            try:
                process = subprocess.run([str(compiler), 'build', *build_inputs['flags'], '-o', temporary, '.'],
                                         cwd=native_dir, env=environment, capture_output=True, text=True, timeout=300)
                if process.returncode:
                    raise RuntimeError('Native Go build failed: '+process.stderr[-6000:])
                if native_source_hashes(native_dir) != sources:
                    raise ValueError('Native sources changed during compilation; no cache entry published')
                os.chmod(temporary, 0o755)
                receipt = dict(schema='ai-race-v11-native-build-receipt/1', build_key=key,
                               native_sha256=file_sha256(temporary), build_inputs=build_inputs)
                os.replace(temporary, target); _atomic_json(receipt_path, receipt)
            finally:
                Path(temporary).unlink(missing_ok=True)
    return NativeEngine(target, build_receipt=receipt)


class NativeEngine:
    def __init__(self, path, build_receipt=None):
        self.path = Path(path).resolve()
        if not self.path.is_file() or not os.access(self.path, os.X_OK):
            raise ValueError('An executable native binary is required')
        self.sha256 = file_sha256(self.path)
        receipt_path = Path(str(self.path)+'.build.json')
        if build_receipt is None and receipt_path.is_file():
            build_receipt = strict_json(receipt_path.read_bytes())
        if build_receipt is not None:
            if (build_receipt.get('schema') != 'ai-race-v11-native-build-receipt/1'
                    or build_receipt.get('native_sha256') != self.sha256
                    or build_receipt.get('build_key') != object_sha256(build_receipt.get('build_inputs'))):
                raise ValueError('Provided native build receipt does not match the binary')
        self.identity = dict(native_sha256=self.sha256,
                             provenance='verified_build_receipt' if build_receipt else 'provided_prebuilt_without_build_receipt',
                             build_receipt=deepcopy(build_receipt))

    def run_batch(self, request, timeout=21600):
        validate_request(request)
        if file_sha256(self.path) != self.sha256:
            raise ValueError('Native executable changed after manifest binding')
        environment = os.environ.copy(); environment['GOMAXPROCS'] = '1'
        started = time.monotonic()
        process = subprocess.run([str(self.path), 'run-batch'], input=encoded(request),
                                 capture_output=True, env=environment, timeout=timeout, check=False)
        elapsed = time.monotonic()-started
        if process.returncode:
            error = process.stderr.decode('utf-8', errors='replace')[-4000:]
            raise RuntimeError(f'Native process failed with code {process.returncode}: {error}')
        if file_sha256(self.path) != self.sha256:
            raise ValueError('Native executable changed during execution')
        # strict_json rejects leading/trailing logs, duplicate keys and NaN.
        result = strict_json(process.stdout)
        validate_result(request, result)
        return result, elapsed


def validate_result(request, result):
    if not isinstance(result, dict) or result.get('schema') != RESULT_SCHEMA:
        raise ValueError('Unsupported or missing native result schema')
    if result.get('case_id') != request['case_id'] or result.get('path_ids') != request['path_ids']:
        raise ValueError('Native case/path identity or ordering differs from request')
    if result.get('status') not in {'complete', 'gate_failed'}:
        raise ValueError('Native result has no explicit completion/gate-failure status')
    rows = result.get('metrics')
    if not isinstance(rows, list) or len(rows) != len(request['path_ids']):
        raise ValueError('Native result must contain one metric record per requested path')
    names = None
    for row in rows:
        if not isinstance(row, dict) or not row or any(not isinstance(key, str) or not key for key in row):
            raise ValueError('Nonempty numeric metric dictionaries required')
        if names is None:
            names = set(row)
        if set(row) != names:
            raise ValueError('Per-path metric schemas differ')
        for key, value in row.items():
            _finite(value, 'metric '+key)
    if not isinstance(result.get('diagnostics'), dict) or not isinstance(result.get('gate_status'), dict):
        raise ValueError('Native diagnostics and gate_status objects required')
    validate_fiscal_metrics(request, result)
    validate_control_paths(request, result)
    encoded(result)
    return result


def fiscal_metric_names():
    """Fixed columns include zero-observation regimes, so resume cannot hide one."""
    return FISCAL_PATH_FIELDS + tuple(
        f'fiscal_{classification}_c{country}_{family}_{field}'
        for classification in ('initial', 'current') for country in range(3)
        for family in ('D', 'T', 'H')
        for field in FISCAL_COUNT_FIELDS + FISCAL_AMOUNT_FIELDS)


def validate_control_paths(request, result):
    """Mandatory actual endpoint evidence, independent of optional verbose traces.

    Initial assignment/width stay bound to the request. Failed paths retain
    their observed prefix and cannot be promoted by a complete output flag.
    The independent validator recomputes concentration from raw owner shares.
    """
    if result['diagnostics'].get('control_width_contract') != request['control_width_contract']:
        raise ValueError('Native control-width contract differs from the frozen request')
    paths = result.get('control_paths')
    if not isinstance(paths, list) or len(paths) != len(request['path_ids']):
        raise ValueError('Mandatory control-width paths are missing or duplicated')
    initial = [PowerRule(**policy['power']).family for policy in request['policies']]
    for path_id, path, metric in zip(request['path_ids'], paths, result['metrics']):
        checked = validate_control_path(path)
        for field in ('case_id', 'world_id', 'namespace'):
            if checked[field] != request[field]:
                raise ValueError('Control-width path identity differs from the frozen request')
        if checked['path_id'] != path_id:
            raise ValueError('Control-width path identity/order differs from the requested path')
        if checked['initial_families'] != initial:
            raise ValueError('Control-width initial regime was relabelled after a transition')
        if checked['initial_nominal_widths'] != request['widths']:
            raise ValueError('Control-width initial nominal n differs from the assigned intervention')
        status = checked['status']
        if metric[f'fiscal_{status}_path'] != 1:
            raise ValueError('Control-width and fiscal path completion/failure disagree')
        if (result['status'] == 'complete' and result['diagnostics'].get('engine_scope') == 'full_model'
                and status != 'complete'):
            raise ValueError('Complete full-model output hides an incomplete control-width path')


def validate_fiscal_metrics(request, result):
    """Check path-level fiscal denominators independently of native completion flags.

    A failed or still-open path retains its observed years. Initial assignment
    and the actual pre-payment regime are separate classifications; no initial
    H path may be retrospectively labelled T. These are descriptive receipts,
    not an independence assumption or a scientific gate certificate.
    """
    if result['diagnostics'].get('fiscal_rule') != request['fiscal_rule']:
        raise ValueError('Native fiscal rule differs from the frozen request')
    needed = set(fiscal_metric_names())
    expected_initial = [PowerRule(**p['power']).family for p in request['policies']]
    for metric in result['metrics']:
        if needed - set(metric):
            raise ValueError('Missing fiscal per-path counters')
        statuses = [metric[name] for name in FISCAL_PATH_FIELDS]
        if any(value not in (0, 1) for value in statuses) or sum(statuses) != 1:
            raise ValueError('Fiscal path completion/failure flags are inconsistent')
        if (result['status'] == 'complete' and result['diagnostics'].get('engine_scope') == 'full_model'
                and metric['fiscal_complete_path'] != 1):
            raise ValueError('Complete full-model output hides an incomplete fiscal path')
        for country in range(3):
            categories = {}
            for classification in ('initial', 'current'):
                rows = []
                for family in ('D', 'T', 'H'):
                    prefix = f'fiscal_{classification}_c{country}_{family}_'
                    row = {field: metric[prefix+field] for field in FISCAL_COUNT_FIELDS+FISCAL_AMOUNT_FIELDS}
                    for field in FISCAL_COUNT_FIELDS:
                        value = row[field]
                        limit = 1 if field.endswith('_paths') else 60
                        if value < 0 or value > limit or value != int(value):
                            raise ValueError('Fiscal incidence counts must be nonnegative bounded integers')
                    if any(row[field] < 0 for field in FISCAL_AMOUNT_FIELDS):
                        raise ValueError('Fiscal money cannot be negative')
                    years, triggered = row['country_years'], row['triggered_years']
                    if (row['country_paths'] != int(years > 0)
                            or row['triggered_paths'] != int(triggered > 0)
                            or not 0 <= triggered <= years
                            or not 0 <= row['levy_years'] <= triggered
                            or not 0 <= row['unpaid_years'] <= triggered
                            or not row['unpaid_years'] <= row['arrears_state_years'] <= years
                            or not 0 <= row['new_arrears_years'] <= row['unpaid_years']
                            or row['levy_only_years'] != triggered-row['unpaid_years']
                            or row['levy_only_years'] > row['levy_years']
                            or row['carried_arrears_years'] > row['unpaid_years']
                            or row['arrears_state_years'] != row['unpaid_years']+row['arrears_cleared_years']):
                        raise ValueError('Fiscal regime incidence and path denominators disagree')
                    for count, amount in [('levy_years', 'total_levy'),
                                          ('new_arrears_years', 'total_new_arrears'),
                                          ('arrears_state_years', 'maximum_arrears')]:
                        if (row[count] == 0) != (row[amount] == 0):
                            raise ValueError('Fiscal amount has no corresponding observed event')
                    if classification == 'initial' and family != expected_initial[country] and any(row.values()):
                        raise ValueError('Fiscal initial regime was relabelled after a political transition')
                    rows.append(row)
                total_years = sum(row['country_years'] for row in rows)
                if total_years > 60 or (metric['fiscal_complete_path'] == 1 and total_years != 60):
                    raise ValueError('Fiscal country-year denominator omits or duplicates a year')
                categories[classification] = rows
            for field in FISCAL_COUNT_FIELDS + FISCAL_AMOUNT_FIELDS:
                if field.endswith('_paths'):
                    # The same path may visit more than one current regime.
                    continue
                aggregate = max if field == 'maximum_arrears' else sum
                left = aggregate(row[field] for row in categories['initial'])
                right = aggregate(row[field] for row in categories['current'])
                if not math.isclose(left, right, rel_tol=1e-10, abs_tol=1e-12):
                    raise ValueError('Fiscal initial/current classifications lose different observations')


def runner_source_hashes():
    return {name: file_sha256(ROOT/name) for name in RUNNER_FILES}


def make_manifest(requests, native, input_files, pairings=(), batch_size=64, input_root=ROOT):
    """Freeze supplied cases. This function never selects policies or final N."""
    root = Path(input_root).resolve()
    inputs = {}
    for label, file in input_files.items():
        _identifier(label, 'input label')
        path = Path(file); path = path if path.is_absolute() else root/path
        path = path.resolve()
        try:
            stored = path.relative_to(root).as_posix()
        except ValueError:
            stored = str(path)
        inputs[label] = dict(path=stored, sha256=file_sha256(path))
    request_list = deepcopy(list(requests))
    if not request_list:
        raise ValueError('At least one frozen case is required')
    manifest = dict(schema=MANIFEST_SCHEMA, stage=request_list[0]['stage'],
                    native=deepcopy(native.identity), runner_source_sha256=runner_source_hashes(),
                    inputs=inputs, cases=request_list, pairings=deepcopy(list(pairings)),
                    batch_size=batch_size)
    validate_manifest(manifest, native)
    return manifest


def validate_manifest(manifest, native):
    if not isinstance(manifest, dict) or manifest.get('schema') != MANIFEST_SCHEMA:
        raise ValueError('Unsupported run manifest schema')
    if manifest.get('native') != native.identity:
        raise ValueError('Run manifest native binary/build identity differs')
    if manifest.get('runner_source_sha256') != runner_source_hashes():
        raise ValueError('Runner implementation changed; use a new reviewed manifest')
    _integer(manifest.get('batch_size'), 'batch_size')
    inputs = manifest.get('inputs')
    if not isinstance(inputs, dict) or not {'protocol', 'worlds', 'panels', 'economic_input'}.issubset(inputs):
        raise ValueError('Frozen protocol, worlds, panels and economic_input files are required')
    for label, item in inputs.items():
        _identifier(label, 'input label')
        if not isinstance(item, dict) or set(item) != {'path', 'sha256'} or not isinstance(item['path'], str) or not item['path']:
            raise ValueError('Explicit input file path and checksum required')
        _sha(item['sha256'], 'input SHA256')
    cases = manifest.get('cases')
    if not isinstance(cases, list) or not cases:
        raise ValueError('Frozen cases are required')
    case_map = {}
    for request in cases:
        validate_request(request)
        key = request['case_id']
        if key in case_map or request['stage'] != manifest.get('stage'):
            raise ValueError('Duplicate case or mixed execution stages')
        case_map[key] = request
        if request['stage'] in SCIENTIFIC_STAGES:
            validate_gate_receipts(request, native.sha256, [r['sha256'] for r in inputs.values()])
    pairings = manifest.get('pairings')
    if not isinstance(pairings, list):
        raise ValueError('pairings must be an explicit array')
    seen = set()
    for pair in pairings:
        if not isinstance(pair, dict) or set(pair) != {'id', 'left', 'right'}:
            raise ValueError('Pairings require id, left and right case IDs')
        _identifier(pair['id'], 'pair ID')
        if pair['id'] in seen or pair['left'] == pair['right']:
            raise ValueError('Duplicate or self pairing')
        seen.add(pair['id'])
        if pair['left'] not in case_map or pair['right'] not in case_map:
            raise ValueError('Pairing refers to a missing case')
        left, right = case_map[pair['left']], case_map[pair['right']]
        for field in ('world_id', 'seed', 'namespace', 'path_ids', 'years'):
            if left[field] != right[field]:
                raise ValueError(f'Paired cases have different {field}')
    return manifest


def write_manifest(path, manifest):
    _immutable_json(path, manifest)


def _check_economic_bindings(manifest, economic):
    validate_economic_input(economic)
    reference = deepcopy(economic); reference['model'].pop('Discount')
    for request in manifest['cases']:
        actual = deepcopy(request['economic_input']); actual['model'].pop('Discount')
        if actual != reference:
            raise ValueError('A request changed frozen physical economic arrays')


def validate_inputs(manifest, input_root=ROOT, snapshot_dir=None):
    """Read-only validation of actual input bytes, including --validate-only."""
    root = Path(input_root).resolve()
    for label, binding in manifest['inputs'].items():
        saved = Path(snapshot_dir)/'inputs'/f'{label}.json' if snapshot_dir is not None else None
        source = saved if saved is not None and saved.is_file() else Path(binding['path'])
        source = source if source.is_absolute() else root/source
        raw = source.read_bytes()
        if hashlib.sha256(raw).hexdigest() != binding['sha256']:
            raise ValueError('Input checksum differs: '+label)
        if label == 'economic_input':
            _check_economic_bindings(manifest, strict_json(raw))


def _snapshot_inputs(manifest, out, input_root):
    root = Path(input_root).resolve()
    copies = {}
    for label, binding in manifest['inputs'].items():
        saved = out/'inputs'/f'{label}.json'
        if saved.exists():
            if file_sha256(saved) != binding['sha256']:
                raise ValueError('Saved input checksum differs: '+label)
        else:
            source = Path(binding['path']); source = source if source.is_absolute() else root/source
            raw = source.read_bytes()
            if hashlib.sha256(raw).hexdigest() != binding['sha256']:
                raise ValueError('Input checksum differs: '+label)
            _atomic_bytes(saved, raw)
        copies[label] = saved
    economic = snapshot_economic_input(copies['economic_input'])['economic_input']
    # Only the explicit sensitivity discount may differ; no physical array is rebuilt.
    _check_economic_bindings(manifest, economic)
    return copies


def _save_npz(path, request, result):
    names = sorted(result['metrics'][0])
    values = np.asarray([[row[name] for name in names] for row in result['metrics']], dtype=np.float64)
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name+'.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            np.savez_compressed(stream, path_ids=np.asarray([int(p) for p in request['path_ids']], dtype=np.uint64),
                                metrics=np.asarray(names), values=values,
                                seed=np.asarray(request['seed']), namespace=np.asarray(request['namespace']),
                                case_id=np.asarray(request['case_id']))
            stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _batch_requests(request, batch_size):
    for start in range(0, len(request['path_ids']), batch_size):
        # Nested inputs are immutable throughout execution; duplicating their
        # economic arrays and complete N-path vector for every batch is wasteful.
        batch = dict(request)
        batch['path_ids'] = request['path_ids'][start:start+batch_size]
        yield f'batch-{start:09d}', batch


def _scientific_pass(request, result):
    return (request['stage'] in SCIENTIFIC_STAGES and result['status'] == 'complete'
            and all(result['gate_status'].get(name) is True for name in GATES))


def _full_benchmark_paths(request, result):
    diagnostics = result['diagnostics']
    if (request['stage'] == 'native_benchmark' and diagnostics.get('engine_scope') == 'full_model'
            and type(diagnostics.get('completed_paths')) is int
            and diagnostics['completed_paths'] == len(request['path_ids'])
            and type(diagnostics.get('years_per_path')) is int
            and diagnostics['years_per_path'] == 60
            and all(row.get('fiscal_complete_path') == 1 for row in result['metrics'])):
        return len(request['path_ids'])
    return 0


def _persist_batch(folder, manifest_sha, request, result, elapsed, native_sha):
    folder.mkdir(parents=True, exist_ok=True)
    _immutable_json(folder/'request.json', request)
    _atomic_json(folder/'result.json', result)
    _save_npz(folder/'paths.npz', request, result)
    receipt = dict(schema='ai-race-v11-batch-receipt/1', manifest_sha256=manifest_sha,
                   request_sha256=object_sha256(request), native_sha256=native_sha,
                   status='scientific_completed' if _scientific_pass(request, result) else
                          ('benchmark_executed' if request['stage'] in BENCHMARK_STAGES else 'gate_failed'),
                   scientific_valid=_scientific_pass(request, result), paths=len(request['path_ids']),
                   elapsed_seconds=elapsed, full_benchmark_paths=_full_benchmark_paths(request, result),
                   files_sha256={name: file_sha256(folder/name) for name in ('request.json','result.json','paths.npz')})
    _atomic_json(folder/'receipt.json', receipt)
    return receipt


def _read_batch(folder, manifest_sha, request, native_sha):
    if not (folder/'receipt.json').exists():
        return None
    receipt = strict_json((folder/'receipt.json').read_bytes())
    if (receipt.get('schema') != 'ai-race-v11-batch-receipt/1'
            or receipt.get('manifest_sha256') != manifest_sha
            or receipt.get('request_sha256') != object_sha256(request)
            or receipt.get('native_sha256') != native_sha):
        raise ValueError('Stale batch receipt identity')
    hashes = receipt.get('files_sha256', {})
    if set(hashes) != {'request.json', 'result.json', 'paths.npz'}:
        raise ValueError('Incomplete batch checksum receipt')
    for name, digest in hashes.items():
        if not (folder/name).is_file() or file_sha256(folder/name) != digest:
            raise ValueError('Batch evidence checksum mismatch: '+name)
    if strict_json((folder/'request.json').read_bytes()) != request:
        raise ValueError('Saved native request differs')
    result = strict_json((folder/'result.json').read_bytes()); validate_result(request, result)
    expected_status = 'scientific_completed' if _scientific_pass(request, result) else (
        'benchmark_executed' if request['stage'] in BENCHMARK_STAGES else 'gate_failed')
    if (receipt.get('status') != expected_status or receipt.get('scientific_valid') != _scientific_pass(request, result)
            or receipt.get('paths') != len(request['path_ids'])
            or receipt.get('full_benchmark_paths') != _full_benchmark_paths(request, result)):
        raise ValueError('Saved completion/gate counters disagree with raw evidence')
    _finite(receipt.get('elapsed_seconds'), 'elapsed seconds')
    if receipt['elapsed_seconds'] < 0:
        raise ValueError('Negative elapsed time')
    with np.load(folder/'paths.npz', allow_pickle=False) as arrays:
        names = sorted(result['metrics'][0])
        values = np.asarray([[r[name] for name in names] for r in result['metrics']], dtype=np.float64)
        if (arrays['path_ids'].dtype != np.dtype('uint64')
                or arrays['path_ids'].tolist() != [int(p) for p in request['path_ids']]
                or arrays['metrics'].tolist() != names or not np.array_equal(arrays['values'], values)
                or str(arrays['seed']) != request['seed'] or str(arrays['namespace']) != request['namespace']
                or str(arrays['case_id']) != request['case_id']):
            raise ValueError('NPZ evidence differs from raw native result or path identities')
    return receipt


def run_manifest(manifest, native, out, workers=1, input_root=ROOT, timeout=21600, progress=None):
    """Execute only declared missing batches; no outcome-dependent extensions."""
    validate_manifest(manifest, native)
    _integer(workers, 'workers'); _finite(timeout, 'timeout')
    if timeout <= 0 or timeout > 21600:
        raise ValueError('Batch timeout must be in (0,21600] seconds')
    out = Path(out).resolve(); out.mkdir(parents=True, exist_ok=True)
    manifest_sha = object_sha256(manifest)
    with _exclusive_lock(out/'run.lock'):
        _immutable_json(out/'manifest.json', manifest)
        previous_summary = None
        if (out/'completed.json').exists():
            completion = strict_json((out/'completed.json').read_bytes())
            if (completion.get('schema') != 'ai-race-v11-run-completion/1'
                    or completion.get('manifest_sha256') != manifest_sha
                    or completion.get('scientific_valid') is not True
                    or not (out/'summary.json').is_file()
                    or completion.get('summary_sha256') != file_sha256(out/'summary.json')):
                raise ValueError('Run completion receipt or summary checksum differs')
            previous_summary = strict_json((out/'summary.json').read_bytes())
        _snapshot_inputs(manifest, out, input_root)
        jobs, receipts, plans = [], {}, {}
        for request in manifest['cases']:
            key = request['case_id']; plans[key] = []
            _immutable_json(out/'cases'/key/'protocol.json', request)
            for batch_id, batch in _batch_requests(request, manifest['batch_size']):
                folder = out/'cases'/key/'batches'/batch_id
                item = (key, batch_id, folder, batch)
                plans[key].append(item)
                receipt = _read_batch(folder, manifest_sha, batch, native.sha256)
                if receipt is None:
                    jobs.append(item)
                else:
                    receipts[(key,batch_id)] = receipt
        executed = 0
        iterator = iter(jobs)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            pending = {}
            def submit_next():
                item = next(iterator, None)
                if item is not None:
                    pending[pool.submit(native.run_batch, item[3], timeout)] = item
            for _ in range(workers):
                submit_next()
            while pending:
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    key, batch_id, folder, request = pending.pop(future)
                    try:
                        result, elapsed = future.result()
                        receipt = _persist_batch(folder, manifest_sha, request, result, elapsed, native.sha256)
                    except Exception as error:
                        _atomic_json(out/'interrupted.json', dict(manifest_sha256=manifest_sha,
                                     case_id=key, batch_id=batch_id, error_type=type(error).__name__,
                                     message=str(error), scientific_complete=False))
                        for task in pending:
                            task.cancel()
                        raise
                    receipts[(key,batch_id)] = receipt; executed += 1
                    if progress:
                        progress(dict(case_id=key, batch_id=batch_id, status=receipt['status'],
                                      paths=receipt['paths'], elapsed_seconds=elapsed))
                    submit_next()
        cases = []
        for request in manifest['cases']:
            key = request['case_id']; case_receipts = [receipts[(key, item[1])] for item in plans[key]]
            scientific = all(r['scientific_valid'] for r in case_receipts)
            status = 'completed' if scientific else ('benchmark_executed' if manifest['stage'] in BENCHMARK_STAGES else 'gate_failed')
            case = dict(case_id=key, status=status, scientific_valid=scientific,
                        paths=sum(r['paths'] for r in case_receipts),
                        elapsed_seconds=sum(r['elapsed_seconds'] for r in case_receipts),
                        full_benchmark_paths=sum(r['full_benchmark_paths'] for r in case_receipts),
                        batch_receipt_sha256={item[1]: file_sha256(item[2]/'receipt.json') for item in plans[key]})
            case_dir = out/'cases'/key
            if (case_dir/'completed.json').exists():
                prior = strict_json((case_dir/'completed.json').read_bytes())
                expected_hashes = {name:file_sha256(case_dir/name) for name in ('protocol.json','result.json')}
                if (prior.get('schema') != 'ai-race-v11-case-completion/1'
                        or prior.get('manifest_sha256') != manifest_sha
                        or prior.get('files_sha256') != expected_hashes
                        or any(prior.get(name) != value for name,value in case.items())
                        or strict_json((case_dir/'result.json').read_bytes()) != case):
                    raise ValueError('Case completion counters or evidence differ')
            _atomic_json(case_dir/'result.json', case)
            if scientific:
                _atomic_json(case_dir/'completed.json', dict(schema='ai-race-v11-case-completion/1',
                             manifest_sha256=manifest_sha, **case,
                             files_sha256={name:file_sha256(case_dir/name) for name in ('protocol.json','result.json')}))
            elif (case_dir/'completed.json').exists():
                raise ValueError('Non-scientific case has a stale completed marker')
            cases.append(case)
        if previous_summary is not None and previous_summary.get('cases') != cases:
            raise ValueError('Completed summary differs from reconstructed batch evidence')
        valid = sum(case['scientific_valid'] for case in cases)
        summary = dict(schema='ai-race-v11-run-summary/1', manifest_sha256=manifest_sha,
                       stage=manifest['stage'], status='completed' if valid == len(cases) else (
                           'benchmark_executed' if manifest['stage'] in BENCHMARK_STAGES else 'gate_failed'),
                       scientific_valid=valid == len(cases), planned_cases=len(cases),
                       scientific_completed_cases=valid, executed_batches_this_call=executed,
                       reused_batches=len(receipts)-executed, paths=sum(c['paths'] for c in cases),
                       full_benchmark_paths=sum(c['full_benchmark_paths'] for c in cases),
                       full_benchmark_paths_by_width={str(width):sum(c['full_benchmark_paths'] for c,r in zip(cases,manifest['cases']) if r['widths'][0]==width)
                                                     for width in sorted({r['widths'][0] for r in manifest['cases']})},
                       native_sha256=native.sha256, cases=cases)
        _atomic_json(out/'summary.json', summary)
        if summary['scientific_valid']:
            _atomic_json(out/'completed.json', dict(schema='ai-race-v11-run-completion/1',
                         manifest_sha256=manifest_sha, summary_sha256=file_sha256(out/'summary.json'),
                         scientific_valid=True))
        elif (out/'completed.json').exists():
            raise ValueError('Non-scientific run has a stale completed marker')
        return summary
