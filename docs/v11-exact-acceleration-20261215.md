# Exact numerical acceleration and bounded-memory fitting

15 December 2026. Development calculations only; no scientific comparison, benchmark, pilot or final sample has been promoted.

## Exact policy-path replay

Repeated action-feature names are built once. The numeric feature path retains the original validation and operation order. A conditional information set memoizes only a bitwise-identical baseline action, including signed zeros. History validation and private/public causal boundaries remain in place.

The recorded full 60-year width-20 development path `iteration01-d001-n20-D-r2-p00000-fit0` took 107.7494613 seconds before the change and 50.770971956 seconds afterward on server-44. Every result field except elapsed timings is bitwise identical, including the provider identity, economic endpoints, control and fiscal observations, and numerical diagnostic outcomes. Both canonical payloads have SHA256 `53359fab41a01ede50d6d83793ca974978c5a5b9a064a524601692910a0499d3`. All 336 native tests pass. This one-path replay is not the registered 240-path full-solver benchmark or a forecast for the final study.

## Bounded-memory fitting

Training feature vectors are streamed to temporary disk arrays using the same float32 conversion already performed by scikit-learn tree learners. Payoff labels, monetary scales and native economic calculations remain binary64. Immutable compressed trajectory sources remain unchanged. Temporary arrays are removed when the fitting context closes.

All eight H12 conditional forests regenerated from the completed first-iteration data are identical to the previous exported forests. The new tests also compare stored float32 bits and complete fitted tree structures, reject inconsistent/nonfinite rows, and verify cleanup.

The fitter records its actual model parameters. If a larger data set would exceed the existing native two-million-node limit, a data-count-only minimum leaf size enforces that limit. Existing small fits retain leaf size 8. This engineering bound is not an accuracy certificate; subsequent independent audits must still pass.

## Boundary recovery verification

All 54 completed 60-year development paths were rerun with the separately documented control-selection roundoff fix. Their complete non-timing outputs match the originals. The two failed continuation slots were retained and individually replayed; they now complete without changing the prior successful observations.

## Scope and next work

The currently running first continuation iteration uses its frozen source and native hash. It is not edited in place. A later source generation may reuse only completely published stages whose manifests and model hashes are verified. No LLM worker or scheduled LLM supervisor is involved.

Independent conditional-utility and continuation accuracy remain unresolved. Training completion and the registered policy-iteration cap do not establish convergence. No scientific inference may use these development paths.

Evidence: [results](../versions/v11/results/exact-acceleration-20261215/).

## Visible liveness

The numerical controller now refreshes its parent progress every15 seconds with the active child denominator and an explicit trajectory/fitting substage. Earlier parent timestamps advanced only at stage boundaries, even while the child completed new paths. scripts/status_v11_numeric.py reads both the active systemd state and actual child counters, including during an older frozen stage. The root-only service handoff leaves its status readable by the project owner.
