#!/usr/bin/env python3
"""Execute a frozen v11 native run manifest with strict resumability.

The manifest is prepared separately, before outcomes. This CLI does not choose
policies, change N, reweight worlds or turn benchmark outputs into scientific
results. Use versions.v11.engine.make_manifest/write_manifest to prepare it.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from versions.v11.engine import (NativeEngine, build_native, run_manifest,
                                strict_json, validate_inputs, validate_manifest)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--native', type=Path, help='Use a prebuilt native executable; binary hash is verified')
    parser.add_argument('--native-build-receipt', type=Path, help='Explicit receipt for a prebuilt binary')
    parser.add_argument('--go', help='Actual Go >=1.18 compiler, not any unrelated program named go')
    parser.add_argument('--cache-dir', type=Path)
    parser.add_argument('--input-root', type=Path, default=ROOT)
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--timeout', type=float, default=21600, help='Maximum seconds per immutable batch; at most21600')
    parser.add_argument('--validate-only', action='store_true', help='Validate configuration and binding without a trajectory')
    args = parser.parse_args(argv)
    if not args.validate_only and args.out is None:
        parser.error('--out is required for execution')
    if args.native_build_receipt and not args.native:
        parser.error('--native-build-receipt requires --native')
    if args.native and (args.go or args.cache_dir):
        parser.error('--native cannot be combined with compiler/cache options')
    manifest = strict_json(args.manifest.read_bytes())
    if args.native:
        receipt = strict_json(args.native_build_receipt.read_bytes()) if args.native_build_receipt else None
        native = NativeEngine(args.native, build_receipt=receipt)
    else:
        native = build_native(go=args.go, cache_dir=args.cache_dir)
    validate_manifest(manifest, native)
    if args.validate_only:
        validate_inputs(manifest, args.input_root, args.out)
        result = dict(status='validated_no_trajectories', stage=manifest['stage'],
                      cases=len(manifest['cases']), native_sha256=native.sha256,
                      scientific_results=False)
    else:
        def progress(item):
            print(json.dumps(dict(event='batch', **item), sort_keys=True), file=sys.stderr, flush=True)
        result = run_manifest(manifest, native, args.out, workers=args.workers,
                              input_root=args.input_root, timeout=args.timeout, progress=progress)
    print(json.dumps(result, sort_keys=True, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
