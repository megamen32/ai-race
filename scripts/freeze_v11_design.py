#!/usr/bin/env python3
"""Freeze v11 parameter inputs and panel anchors before any model outcomes.

Only the declared categorical, uniform, fixed and derived prior kinds are
supported. Derived expressions are never executed. Discovery and confirmation
use separate namespaces; each coordinate has its own addressed PCG64 stream.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = 'ai-race-v11-frozen-worlds/1'
ROLES = {'discovery': ('discovery_world_count', 'discovery_worlds', 'd'),
         'confirmation': ('primary_world_count', 'worlds', 'c'),
         'sensitivity_validation': ('sensitivity_validation_worlds', 'surrogate_validation', 's')}


def encoded(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False,
                       indent=2, allow_nan=False) + '\n').encode('utf-8')


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def integer(value, name, minimum=0):
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError(f'{name} must be an integer >= {minimum}')
    return value


def finite_number(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f'{name} must be a finite number')
    return value


def prepare_priors(priors):
    if not isinstance(priors, dict) or not priors:
        raise ValueError('A nonempty parameter_priors mapping is required')
    prepared = {}
    for name in sorted(priors):
        if not isinstance(name, str) or not name:
            raise ValueError('Parameter names must be nonempty strings')
        source = priors[name]
        if not isinstance(source, dict):
            raise ValueError(f'Invalid prior for {name}')
        kind = source.get('kind')
        item = dict(kind=kind)
        if kind == 'categorical':
            values, weights = source.get('values'), source.get('relative_weights')
            if (not isinstance(values, list) or not values or not isinstance(weights, list)
                    or len(values) != len(weights)):
                raise ValueError(f'Categorical values/weights mismatch: {name}')
            values = [finite_number(value, name) for value in values]
            weights = [finite_number(weight, name) for weight in weights]
            if len(set(values)) != len(values) or min(weights) < 0 or max(weights) <= 0:
                raise ValueError(f'Invalid categorical support/weights: {name}')
            scaled = [weight / max(weights) for weight in weights]
            total = math.fsum(scaled)
            item.update(values=values, probabilities=[weight / total for weight in scaled])
        elif kind == 'uniform':
            lower = finite_number(source.get('lower'), name)
            upper = finite_number(source.get('upper'), name)
            if lower >= upper or not math.isfinite(upper - lower):
                raise ValueError(f'Uniform bounds must have positive finite width: {name}')
            item.update(lower=lower, upper=upper)
        elif kind == 'fixed':
            item['value'] = finite_number(source.get('value'), name)
        elif kind == 'derived':
            expression = source.get('expression')
            if not isinstance(expression, str) or not expression.strip():
                raise ValueError(f'Derived prior needs explicit expression metadata: {name}')
            item['expression'] = expression
            item['resolution'] = ('parameter_alias' if expression in priors
                                  and priors[expression].get('kind') != 'derived'
                                  else 'unevaluated_expression')
        else:
            raise ValueError(f'Unsupported prior kind {kind!r}: {name}')
        prepared[name] = item
    return prepared


def stream_spec(protocol):
    streams = protocol['random_streams']
    master = integer(streams['master_seed'], 'master_seed')
    if master >= 2**64:
        raise ValueError('master_seed must fit an unsigned 64-bit integer')
    salts = streams['namespace_hex_salts']
    if not isinstance(salts, dict) or any(
            not isinstance(value, str) or re.fullmatch(r'[0-9a-fA-F]{16}', value) is None
            for value in salts.values()):
        raise ValueError('Namespace salts must be exact 16-digit hexadecimal strings')
    normalized = {name: value.lower() for name, value in salts.items()}
    if len(set(normalized.values())) != len(normalized):
        raise ValueError('World, discovery and outcome namespaces must have distinct salts')
    for name in ('worlds', 'discovery_worlds', 'final'):
        if name not in normalized:
            raise ValueError(f'Missing independent namespace: {name}')
    return master, normalized


def coordinate_rng(master, salt, world_index, name):
    # Explicit little-endian uint32 words avoid host byte order and Python hash.
    payload = (master.to_bytes(8, 'little') + int(salt, 16).to_bytes(8, 'little')
               + world_index.to_bytes(8, 'little') + hashlib.sha256(name.encode('utf-8')).digest())
    entropy = [int.from_bytes(payload[i:i+4], 'little') for i in range(0, len(payload), 4)]
    return np.random.Generator(np.random.PCG64(np.random.SeedSequence(entropy)))


def draw(prior, rng):
    kind = prior['kind']
    if kind == 'fixed':
        return prior['value']
    u = float(rng.random())
    if kind == 'uniform':
        return float(prior['lower'] + (prior['upper'] - prior['lower']) * u)
    cumulative, last_positive = 0., None
    for value, probability in zip(prior['values'], prior['probabilities']):
        if probability > 0:
            last_positive = value
        cumulative += probability
        if u < cumulative:
            return value
    return last_positive  # Only a final CDF rounding gap; never a zero-mass bin.


def sample_worlds(protocol, role, count=None):
    if role not in ROLES:
        raise ValueError('Unknown world role')
    count_key, namespace, prefix = ROLES[role]
    optional = role == 'sensitivity_validation'
    declared = integer(protocol['world_design'].get(count_key, 0), count_key, 0 if optional else 1)
    count = declared if count is None else integer(count, 'world count', 0 if optional else 1)
    if count > declared:
        raise ValueError('Requested prefix exceeds the frozen role population')
    master, salts = stream_spec(protocol)
    if count and namespace not in salts:
        raise ValueError(f'Missing independent namespace: {namespace}')
    priors = prepare_priors(protocol['world_design']['parameter_priors'])
    worlds = []
    for index in range(count):
        parameters = {name: draw(prior, coordinate_rng(master, salts[namespace], index, name))
                      for name, prior in priors.items() if prior['kind'] != 'derived'}
        derived = {name: parameters[prior['expression']] for name, prior in priors.items()
                   if prior['kind'] == 'derived' and prior['resolution'] == 'parameter_alias'}
        unresolved = [name for name, prior in priors.items()
                      if prior['kind'] == 'derived' and prior['resolution'] == 'unevaluated_expression']
        vector = dict(parameters=parameters, derived=derived, unevaluated_derived=unresolved)
        worlds.append(dict(id=f'{prefix}{index:03d}', role=role, index=index,
                           vector_sha256=digest(vector), **vector))
    return worlds


def anchor_coordinates(priors):
    bounds = {}
    for name, prior in priors.items():
        if prior['kind'] == 'uniform':
            lower, upper = prior['lower'], prior['upper']
        elif prior['kind'] == 'categorical':
            support = [value for value, probability in zip(prior['values'], prior['probabilities'])
                       if probability > 0]
            lower, upper = min(support), max(support)
        else:
            continue
        if lower < upper:
            bounds[name] = dict(lower=lower, upper=upper)
    return bounds


def select_anchors(worlds, count, priors, *, medium_trust=False):
    count = integer(count, 'anchor count', 1)
    eligible = sorted((world for world in worlds
                       if not medium_trust or world['parameters'].get('trust_mean') == .5),
                      key=lambda world: world['id'])
    bounds = anchor_coordinates(priors)
    vectors = {world['id']: [(world['parameters'][name] - bound['lower']) /
                             (bound['upper'] - bound['lower'])
                             for name, bound in bounds.items()] for world in eligible}
    chosen, remaining = [], [world['id'] for world in eligible]
    while remaining and len(chosen) < count:
        if not chosen:
            selected = remaining[0]
        else:
            distance = {candidate: min(math.fsum((a-b)**2 for a, b in
                        zip(vectors[candidate], vectors[old])) for old in chosen)
                        for candidate in remaining}
            selected = min(remaining, key=lambda candidate: (-distance[candidate], candidate))
        chosen.append(selected)
        remaining.remove(selected)
    return dict(world_ids=chosen, requested=count, eligible=len(eligible),
                shortfall=max(0, count-len(chosen)),
                restriction='trust_mean == 0.5' if medium_trust else None,
                population='confirmation', no_resampling=True)


def build_manifest(protocol_bytes):
    protocol = json.loads(protocol_bytes)
    master, salts = stream_spec(protocol)
    design = protocol['world_design']
    priors = prepare_priors(design['parameter_priors'])
    populations = {role: sample_worlds(protocol, role) for role in ROLES}
    total = sum(len(worlds) for worlds in populations.values())
    if 'total_distinct_worlds' in design and design['total_distinct_worlds'] != total:
        raise ValueError('Declared total world count does not match the role populations')
    general_count = integer(protocol['mechanism_attribution']['worlds'], 'general anchor count', 1)
    if protocol['H10_persuasion']['worlds'] != general_count:
        raise ValueError('Linked general panels must declare the same anchor count')
    anchors = dict(
        general=select_anchors(populations['confirmation'], general_count, priors),
        width=select_anchors(populations['confirmation'], protocol['width_panel']['worlds'],
                             priors, medium_trust=True))
    anchors['general']['panels'] = ['H1', 'H4', 'H5', 'H7', 'H8', 'H9', 'H10', 'mechanism_attribution']
    anchors['width']['panels'] = ['width']
    anchors['width']['purpose'] = 'pilot_and_diagnostics_only'
    width_confirmation_ids = sorted(world['id'] for world in populations['confirmation']
                                    if world['parameters'].get('trust_mean') == .5)
    prefixes = {}
    for count in design['prefix_gates']:
        integer(count, 'confirmation prefix', 1)
        if count > len(populations['confirmation']):
            raise ValueError('Confirmation prefix exceeds the declared population')
        prefixes[str(count)] = [world['id'] for world in populations['confirmation'][:count]]
    return dict(
        schema=SCHEMA, status='frozen_inputs_no_economic_outcomes',
        protocol_sha256=hashlib.sha256(protocol_bytes).hexdigest(),
        generator_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        numpy_version=np.__version__,
        rng=dict(bit_generator='PCG64', seed_sequence='NumPy SeedSequence',
                 address='uint32 little-endian words: master64, namespace64, world_index64, SHA256(parameter_name)',
                 master_seed_decimal=str(master), master_seed_hex=f'{master:016x}',
                 role_namespaces={role: dict(name=definition[1], salt_hex=salts[definition[1]])
                                  for role, definition in ROLES.items() if populations[role]},
                 outcome_streams_consumed=False),
        normalized_priors=priors, parameter_priors_sha256=digest(design['parameter_priors']),
        derived_definitions={name: prior for name, prior in design['parameter_priors'].items()
                             if prior['kind'] == 'derived'},
        populations=populations,
        population_sha256={role: digest(worlds) for role, worlds in populations.items()},
        confirmation_prefix_ids=prefixes, primary_world_mass_ids=[world['id'] for world in populations['confirmation']],
        sensitivity_validation_ids=[world['id'] for world in populations['sensitivity_validation']],
        width_confirmation_ids=width_confirmation_ids,
        width_confirmation_count=len(width_confirmation_ids),
        panel_anchors=anchors,
        anchor_method=dict(algorithm='greedy farthest-point max-min squared distance',
                           start='smallest world ID', ties='smallest world ID',
                           coordinates=anchor_coordinates(priors),
                           scaling='equal-weight [0,1] normalization by prior support; fixed/derived coordinates excluded',
                           outcome_data_used=False),
        limitations=['Primary independent-coordinate measure only; no dependent-copula panels generated',
                     'Discovery worlds never enter the primary world-mass population',
                     'Sensitivity-validation worlds are independently held out and require repeated per-world search for optimized effects',
                     'Panel anchors are input-selected subsets, not new IID worlds',
                     'H6 width confirmation uses every confirmation world with trust_mean=0.5; diagnostic max-min anchors cannot estimate that stratum probability mass',
                     'An anchor shortfall is reported; worlds are never redrawn or replaced',
                     'Unresolved derived expressions require an explicit economic adapter; never eval/exec'])


def write_immutable(path, payload):
    """Publish a complete file atomically without replacing a frozen artifact."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != payload:
            raise ValueError(f'Frozen artifact differs; use a new reviewed destination: {path}')
        return False
    fd, temporary = tempfile.mkstemp(prefix=path.name + '.', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != payload:
                raise ValueError(f'Frozen artifact appeared with different contents: {path}')
            return False
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


def freeze(protocol_path, output_path):
    manifest = build_manifest(Path(protocol_path).read_bytes())
    payload = encoded(manifest)
    created = write_immutable(output_path, payload)
    checksum = hashlib.sha256(payload).hexdigest()
    sidecar = Path(str(output_path) + '.sha256')
    write_immutable(sidecar, f'{checksum}  {Path(output_path).name}\n'.encode('utf-8'))
    return dict(path=str(output_path), created=created, sha256=checksum,
                worlds={role: len(worlds) for role, worlds in manifest['populations'].items()},
                anchor_shortfalls={name: plan['shortfall'] for name, plan in manifest['panel_anchors'].items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--protocol', type=Path, default=ROOT / 'versions/v11/protocol.json')
    parser.add_argument('--out', type=Path, default=ROOT / 'versions/v11/worlds.json')
    args = parser.parse_args()
    print(json.dumps(freeze(args.protocol, args.out), ensure_ascii=False))


if __name__ == '__main__':
    main()
