# Approved fiscal amendment: verification evidence

These are component and accounting checks. No v11 regime comparison, width result, full-solver benchmark or independent power pilot is certified.

- [Component verification](component-verification.json): 203 native top-level tests, 249 including subtests, no skips; native build; 86 Python tests; exact source hashes.
- [Fiscal support replay summary](funding-replay-summary.json) and [full 60-year receipt](authorized-funding-replay.json.gz): all 180 executed country-years; two funded China levies; zero arrears in this particular history.
- [Real Go-to-Python fiscal validation](real-fiscal-transport-validation.json): 255 numeric columns checked on an actual complete path and an actual failed path; incomplete coverage cannot be promoted to completion.
- [Final PR17 funding parity](pr17-funding-boundary-parity.json), [completion](pr17-final-funding-completion.json), and [provenance](pr17-audit-provenance.json): 1,693,440 archived country-years, 8,467,200 bit comparisons, no differences.
- [Historical trace scan](pr17-historical-traces.json.gz), [confirmation coverage limits](pr17-confirmation-coverage.json), [retained attempts](pr17-retained-attempts.json), and [legacy guards](pr17-legacy-rejection-guards.json).
- [Original C++ replay](pr17-legacy-replay.json) and [completion](pr17-replay-completion.json): nine selected profiles, 4,665,600 trace values and 5,184 final metrics, no bit differences.
- [Initial funding check](pr17-funding-boundary-parity-initial.json) and [initial source-mismatch stop](pr17-initial-audit-stop.log) remain visible; the source guard was not weakened.
- [Control-failure receipt](c022-control-failure.json.gz), [corrected isolated replay](control-transfer-verified-replay.json.gz), [isolated summary](control-transfer-isolated-summary.json), and [explicit changed prefix](control-prefix-comparison.json): evidence for the separate numerical ownership-transfer repair.
- [Native test log](native-tests.jsonl.gz), [Python test log](python-tests.log.gz), [replay log](c022-replay.log), [capabilities](capabilities.json), and [conditional growth bound](growth-envelope.json).

The original pre-amendment witness and verification under ../native-components/ are unchanged. The new fiscal rule is domestic_senior_cash_arrears_v1; the 112-world population and economic snapshot retain their original SHA-256 values.
