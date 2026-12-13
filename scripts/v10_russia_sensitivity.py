#!/usr/bin/env python3
"""One-at-a-time assumptions behind the stage-E satellite's frontier."""

import argparse
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from versions.v10.russia import RaceSpec, capacity_paths, critical_w, gdp_critical_w, shock_paths
from scripts.run_v10_russia import encoded, quantile_certificate


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', default='benchmarks/v10/russia')
    args = parser.parse_args()
    out = Path(args.out)
    manifest = json.loads((out / 'manifest.json').read_text())
    counts, seeds = manifest['paths'], manifest['seeds']
    base = RaceSpec(focus=True)
    shocks = {k: shock_paths(counts[k], base.years, seeds[k], manifest['shock_sigma']) for k in seeds}
    designs = [('baseline', {})]
    designs += [('follower_growth', {'growth': (.03, .04, g)}) for g in [.03, .05, .10]]
    designs += [('stock_threshold', {'stock_threshold': x}) for x in [2.5, 10.]]
    designs += [('domains', {'domains': x}) for x in [1, 2, 8]]
    designs += [('depreciation', {'depreciation': x}) for x in [0., .10]]
    designs += [('second_rival_size', {'second_rival_size': x}) for x in [.5, 1.]]
    estimates = []
    for label, changed in designs:
        for focus in [False, True]:
            spec = replace(base, focus=focus, **changed)
            bounds = {k: critical_w(spec, capacity_paths(spec, shocks[k])) for k in seeds}
            estimates.append({'name': label, 'parameters': asdict(spec),
                'results': [quantile_certificate(bounds['search'], bounds['validation'], bounds['final'], p)
                            for p in [.05, .25, .50]]})
    for sigma in [0., .3]:
        altered = {k: shock_paths(counts[k], base.years, seeds[k], sigma) for k in seeds}
        for focus in [False, True]:
            spec = replace(base, focus=focus)
            bounds = {k: critical_w(spec, capacity_paths(spec, altered[k])) for k in seeds}
            estimates.append({'name': 'shock_sigma', 'shock_sigma': sigma, 'parameters': asdict(spec),
                'results': [quantile_certificate(bounds['search'], bounds['validation'], bounds['final'], p)
                            for p in [.05, .25, .50]]})
    gdp_cases = []
    for gamma in [0., .01, .02, .04]:
        for focus in [False, True]:
            spec = replace(base, focus=focus)
            bounds = {k: gdp_critical_w(spec, capacity_paths(spec, shocks[k]), ai_productivity=gamma) for k in seeds}
            gdp_cases.append({'ai_productivity': gamma, 'focus': focus,
                'results': [quantile_certificate(bounds['search'], bounds['validation'], bounds['final'], p)
                            for p in [.05, .25, .50]]})
    payload = {'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
               'base_manifest': 'manifest.json', 'ai_cases': estimates, 'gdp_cases': gdp_cases,
               'scope': 'one-at-a-time structural sensitivity; not empirical parameter uncertainty'}
    (out / 'assumption-sensitivity.json').write_text(encoded(payload))
    print(encoded({'ai_cases': len(estimates), 'gdp_cases': len(gdp_cases)}))


if __name__ == '__main__':
    main()
