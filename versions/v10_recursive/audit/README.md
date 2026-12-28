# Independent Stage F audit

These programs do not import the simulation or search engine. Input checks use
Python's standard library. Statistical analysis additionally uses NumPy/SciPy;
their executing versions are included in every result report.

## Verify empirical inputs

```bash
python audit/audit_inputs.py \
  --inputs ../stage_f_inputs \
  --archive '../upload/gdp_forbes_analysis_2026-12-13(1).zip' \
  --output audit/input_audit.json
```

This compares every retained GDP/wealth/share token against the original archive,
checks hashes, complete actor counts, official denominators, missing-country
sets, and strict coverage prefixes. It never outputs personal names.

## Recompute final statistics

```bash
python audit/audit_results.py summarize \
  --raw results/final.ndjson.gz \
  --selections results/frozen_selections.json \
  --errors results/comparison_error_allowances.json \
  --rule-catalog inputs/rules.json \
  --receipt results/run_receipt.json \
  --planned-comparisons 24 \
  --output results/independent_final_audit.json
```

Paths/counts above are examples, not evidence that these runs exist. The planned
comparison count must be declared for the actual study family. JSON, NDJSON and
CSV are supported, optionally gzip; CSV array columns contain JSON arrays.
See `audit_results.py`'s module docstring for the raw/selection/error schemas.
Calling `analyze_records` without selections returns candidate summaries and
descriptive score rankings for the search runner, without declaring a winner.

Save `gdp_all`, `hit_year_all` and `race_all` for every economic actor, with the
six explicit countries first in the declared order. These let the auditor verify
that an external economy can win the shared race. Supply the actual horizon in
each record's `years`, in the run receipt, or with `--years`; a short pilot's
no-hit sentinel must not be interpreted as a hit in a 60-year experiment.

## Measure approximation error

```bash
python audit/audit_results.py approximation \
  --reference results/small_reference.ndjson.gz \
  --approximate results/small_approximate.ndjson.gz \
  --output results/small_approximation_error.json
```

Reference and approximation must have identical case/profile/seed/path IDs and
policy vectors. The output measures GDP/race/P5/catastrophe errors, W diagnostics
and all candidate-pair contrast errors. Error evidence applies only to the
audited structures/resources/policies, not automatically to larger trees.

Each pair also reports `contrast_error_intervals[objective]` and
`absolute_upper_bound`. These preserve pairing across both policies and both
precision arms. GDP uses an approximate paired Student interval; race and
catastrophe use the known difference-of-errors support [-2,2]; P5 uses a paired
four-arm bootstrap. All retain the point error and distinguish a finite
refinement from the unknown error to an exact large game. Sparse P5 tails or
insufficient bootstrap resolution set `eligible_for_error_allowance=false`.
The API accepts `contrast_pairs`, `planned_comparisons`, `alpha` and bootstrap
settings. Its default Bonferroni family includes all reported four-objective
contrasts; a protocol-wide prospective count can be supplied.

`path_factor_average` and `naive_product` use the same political-factor
denominator in the current engine; `gate_covariance_gap` must equal their
difference. Physical `will` and `path_accounting_w` have the current physical
budget/schedule denominator and are audited separately. An old proxy's distance
from physical W alone does not demonstrate a multilevel factorization error.

## Independent F1 harness

```bash
python scripts/f1_audit.py --plan-output out/f1-plan.json
python scripts/f1_audit.py --suite exact-small --measure nominal --measure ppp \
  --binary out/f-build-COMMIT/recursive-f \
  --build-receipt out/f-build-COMMIT/build.json \
  --output out/f1-small --execute
```

The second command is an execution example, not a record of execution. A frozen
build receipt must identify the exact Git revision, binary hash, individual
engine-source hashes, canonical engine-source-map hash, and runtime input hashes.
The harness reuses the runner's recoverable sealed jobs and shared execution
lock. It does not automatically issue a scientific gate.

The default nominal plan has exact-small d1/d2 controls, block/worker replay,
real-weight USA d1 precision 64/8/9 → 256/32/33 → 512/32/33, a real-weight d2
nonlinear-delivery refinement, coverage50/80/90, and a separately labeled
correlation sensitivity. `--suite`, `--measure` and `--only-case` restrict planned
coverage explicitly. Full-state distribution equivalence cannot be inferred
from terminal outcome agreement; no hidden-state certification is claimed.

```bash
cd audit
python -m unittest -v test_audit_statistics test_audit_results \
  test_runner_integrity test_f1_harness
```

`PROTOCOL.md` records experiment semantics and gates. `NODE_REVIEW.md` separates
mathematical/source review from caller-dependent integration requirements. A
passing auditor-unit test does not constitute a passing Stage F experiment.

