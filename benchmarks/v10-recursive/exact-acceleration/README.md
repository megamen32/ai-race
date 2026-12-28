# Exact acceleration evidence

This directory preserves the completed isolated comparison of the frozen
2ad06a83c6fc engine and the combined exact optimization. It is not a scientific
F1 gate and does not migrate earlier study receipts to the optimized build.

- `matrix-plan.json` pins the actually measured binaries and jobs.
- `matrix-complete.json` records CPU and wall timings for eight cases and20 records.
- `raw/` preserves all40 baseline/candidate records in16 compressed files;
  `raw-manifest.json` pins both compressed bytes and original record bytes.
- `combined-build.json` identifies the measured candidate and explicit market=1 compiler flag.
- `adopted-source.json` identifies the later default-market=1 source; it does not rename the measured binary.
- `server-regression.json` records bounded comparisons of the actual adopted C++ implementation.
- `source-audit.md` explains cache sufficiency, error preservation and the market certificate.

The full record comparison removes only elapsed_ms; it preserves floating-point
spellings, signed zero, all scientific output fields and complete state digests.
These single-path timings are not confidence intervals or a whole-study ETA.
The optimized production binary receives its own frozen build receipt and full F1.

Reproduce a comparison using explicit baseline/candidate binaries and
`versions/v10_recursive/scripts/benchmark_matrix.py --template
benchmarks/v10-recursive/exact-acceleration/template.json --baseline <old>
--candidate <new> --output <new-empty-directory>`. The preserved baseline C++
for bounded CI is under `versions/v10_recursive/tests/physics_exact/frozen`.
