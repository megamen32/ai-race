# Portable exact physical regression

## Proposed installation

Copy these six source files into `versions/v10_recursive/tests/physics_exact/`:

- `check_physics_exact.py`
- `regression.cpp`
- `README.md`
- `frozen/manifest.json`
- `frozen/physics.cpp`
- `frozen/physics.h`

The reference is only the preserved physical C++ translation unit and its
header, not a second Go engine. The manifest and the runner independently pin
their hashes to revision `2ad06a83c6fc78a2d7aac9dfe73139a835b60058`.
The test compiles the **actual** `versions/v10_recursive/engine/physics.cpp`.
No source patching, copied candidate engine, network, scientific trajectories,
NumPy, or SciPy is required. Prerequisites are Python 3, a POSIX environment,
and a C++17 compiler such as GCC.

From the repository root, the default CI command is:

```sh
python3 versions/v10_recursive/tests/physics_exact/check_physics_exact.py
```

Optional `--output out/physics-exact-regression.json` saves the machine-readable
receipt. Compiler outputs live in a temporary directory and are removed.
Default workload is **1,000 deterministic generated market fixtures plus 20
fixed cases**, not 100,000. `--market-fixtures 100000` is available for a separate
stress run; no benchmark or model simulation runs in this test.

The parent owns Go, build, and workflow changes. A focused CI integration is:

```yaml
- name: Exact physical C++ regression
  run: python3 versions/v10_recursive/tests/physics_exact/check_physics_exact.py --output /tmp/physics-exact-regression.json
- name: Recursive Go tests
  working-directory: versions/v10_recursive/engine
  run: go test -count=1 ./...
```

## Enabled-path checks

Normal CI requires the source defaults `F_MARKET_ANALYTIC=1` and
`F_EXACT_CONTINUATION_MEMO=1`. The runner reads the actual preprocessor
definitions before compiling. It also explicitly enables both switches in
its comparison builds, and the C++ harness checks `make_model().analytic==1`.
Thus a direct test of the helper alone cannot hide a disabled physical adapter.
The ordinary Go tests exercise the production source default. Retain the
source's `#ifndef` guards so `-DF_MARKET_ANALYTIC=0` remains an override for
separate diagnostic builds.

Source default 1 is cleaner for reproduction: acceleration no longer depends
on an unrecorded environment flag. Compiler and build flags should still be
recorded in the production build receipt. This test records source/header/
physical-input hashes, compiler/version/flags, source defaults, explicit
comparison flags, and regression-source hashes. It rechecks sources at the end.

## What is verified

1. Both candidate market branches, `analytic=0` and `analytic=1`, match the
   literal preserved baseline function's default endpoint **bit for bit**.
   Randomized cases cover actor counts 1, 3, 6, 16, 64, 227, 232, 256, varied positive
   inputs, zero investments, equal/unequal EC, and wide finite scales. Fixed
   and generated boundaries cover exact equality, one-ULP brackets, rounded
   midpoints, root overflow/underflow, and invalid-domain fallback.
2. Test-only counters require actual certificate hits, analytic fallbacks,
   and floor-clearing shortcuts. A vacuous implementation that always uses
   the original loop fails this coverage check. Instrumentation is absent
   from the shared-library comparison builds and ordinary production builds.
3. Continuation-context comparisons check every stock and alignment
   coordinate, one-ULP changes, positive versus negative zero, and the exact
   `previous0/previous2` equivalence. A change to `previous1` must be distinct.
   These keys are only valid inside one valuation whose remaining context
   is fixed; this is not permission for a global cache.
4. The actual enabled combined physical adapter is compared with a shared
   library compiled from the unmodified frozen source. There are 328 paired
   comparisons of return status and all 20 output doubles **as bytes**.
   These span 1, 3, 232 economies; horizons 1/12; previous modes 0/1/2; debt 0/.9/
   1.05; grants off/on; delivery 0/.35/1; and four invalid deliveries.
   Success, physical failure, and invalid-input return codes must all occur.
   Partial output buffers on failure must match too.

This verifies the physical primitives and continuation key. It complements
the existing Go tests and full-path/state-digest matrix; it does not certify
political approximation convergence, transfer an F1 gate, or replace a new F1.

## Local pre-adoption validation

The actual combined source tested in staging has SHA:

`815b0088db615f251f4f2756d55e62d6d361f70ccb9337a0724d396a3ea433d1`.

It still defaults the market to 0. For that specific pre-adoption source,
the local validation command is:

```sh
python -B stage-f/optimization/portable-regression/check_physics_exact.py \
  --candidate stage-f/optimization/combined/physics.cpp \
  --header stage-f/optimization/baseline/physics.h \
  --physical-reference stage-f/optimization/inputs/physical_reference.json \
  --expect-market-default 0 \
  --output stage-f/optimization/portable-regression/local-report.json
```

The source-default exception is recorded in that receipt. The tested adapter
and comparison build still use explicit market 1 and memo 1. After the parent
changes the production source default to 1, ordinary CI should use no exception.
Local validation performs 1,020 market comparisons, 1,900 context-key checks,
and 328 paired physical valuations. Initial measured total runtime including
three C++ compilations was about 18 seconds on the local GCC 14 environment.

`local-report.json` is staging evidence, not a required installed test file.
