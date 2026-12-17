# Numerical ownership transfer and the c022 fiscal witness

## Scope

The domestic senior-payment amendment exposed a separate numerical defect in
v11 ownership transfer. The amendment successfully funded the formerly undefined
project-budget deficit, after which the legal c022/path2 history reached a
control-validation failure at zero-based year 56. This note distinguishes that
numerical repair from both the fiscal amendment and the unchanged inherited
physical equations.

The old failed witness remains historical evidence. Corrected political dynamics
are not required to reproduce a state already corrupted by the old ownership
arithmetic. The 17 immutable fixed-action macro fixtures and the archived PR17
fiscal-boundary comparison remain separate, unchanged compatibility requirements.

## Reproduced corruption

The failed receipt retained 57 executed years, all 171 corresponding country-year
fiscal rows, and 56 successfully finalized years. Its control mass was valid; the
incumbent's represented control became zero.

1. At prepared year 15 in country 1 (China), the leader still had control
   `3.121977767110712e-96`, but its allocation row and owned assets were zero.
   Computing retained property as `old - old * lostFraction` had rounded a nearly
   total loss to a complete loss. The absolute row-validation tolerance did not
   detect a tiny owner's large relative error.
2. At year 55 to 56, the dominant owner's stored control decreased from
   `0.9999999999999999` to `0.9999999999999998`, one binary64 unit at that scale.
   The other owners' genuine represented gains totaled approximately `1.0581e-77`.
   Dividing the full one-unit donor pool by that tiny gain total allocated an
   artificial amount of property to the microscopic recipients.
3. The leader entered year 56 with control `1.5577641176212236e-77`, allocation
   mass `1.110223024625155e-16`, and total tagged assets approximately `1.306877e-12`.
   Its next legal allocation change wrote off those artificial assets, while its
   investment denominator was only `2.1314899372044774e-75`. Its computed return
   became `-1.3021012943798294e62`.
4. Both the old softmax normalization and normalization using
   `log(control) + rate * return` rounded the resulting leader share to zero.
   Changing softmax centering alone could not repair this corrupted input.

No debt-service or household-cash deficit caused that failure. In the failed
history the fiscal amendment activated only in China at years 15 and 16, and
both payments were fully funded from current income.

## Balanced transfer representation

`ApplyControlReceiptAudited` preserves the stored selection targets. It chooses
the largest existing owner as a deterministic balancing anchor, with owner ID
breaking ties. For every other owner it computes the signed target transfer;
the anchor's transfer is the negative sum of those transfers. This transfer is
stored separately from the subtraction of the anchor's two rounded control values.

Exact rational sums of binary64 inputs calculate the target-mass discrepancy and
the non-anchor transfer sum. The implementation accepts only a machine-roundoff
discrepancy, bounded by `(8*n + 8) * 2^-52 * oldTotalControl`, and rejects a
substantive mass mismatch. This bound is a numerical admission rule, not a minimum
economic share. All physical stocks, control targets, and simulation arithmetic
otherwise remain binary64.

Donor property is pooled using the actual balanced transfer mass. Microscopic
recipients therefore never receive a large owner's unrelated rounding remainder.
A nearly total donor loss retains its property directly through
`oldProperty * (targetControl / oldControl)`. For a large anchor's small outflow,
subtracting the actual transferred property retains the large balance safely.
The ordinary proportional donor-pool mixture is unchanged: assets are not
renormalized to national stocks or forced to be proportional to control.

Relative allocation-row/control checks apply to positive owners before and after
the transfer. `ControlTransferAudit` records target and anchor residuals, donor
and recipient totals, and allocation/asset residuals. Every annual state stores
these in `LastControlTransfers`. They are diagnostics, excluded from the permitted
player observation. The older two-result transfer API remains available.

There is no control floor, payoff clipping, deletion of a holder, or relaxation
of incumbent eligibility. A genuinely unrepresentable positive share, an
overdrawn donor, or an unexplained mass discrepancy still fails explicitly.

## Regressions and the completed history

Three focused regressions first failed against the old transfer: retaining a
`1e-100` positive share; the exact year-55 rounding amplification; and a genuine
`1e-200` gain whose large donor's stored decrement rounded to zero. Additional
checks cover the mirrored rounded recipient, rejection of substantive mass
creation, and heterogeneous direction/asset ownership against an exact rational
reference for the original donor-pool rule.

The isolated Go 1.18 verification passed all 14 dynamics tests, the complete
60-year c022 replay, and all 17 immutable fixed-action macro fixtures. The replay
contains all 180 fiscal country-years and all 255 declared fiscal numeric fields.
Only China years 15 and 16 required current-income levies, respectively
`7.443178902431185` and `16.608620009111476`; neither created arrears. Maximum
relative fiscal, liability, and owner-cash residuals were approximately
`2.24e-16`, `2.49e-16`, and `5.44e-16`.

The largest observed target-control and anchor residuals were `2.88e-16` and
`2.50e-16`. The largest allocation residual was `1.46e-16`; the largest absolute
tagged-asset residual was `6.11e-12`, in the relevant physical stock units. These
are observations from this replay, not universal error guarantees.

## Explicit historical-prefix comparison

The [source-bound comparison](../versions/v11/results/fiscal-amendment/control-prefix-comparison.json)
records both receipts and their source hashes. Gross output matches bitwise
through year 9 in this particular comparison. Later ownership arithmetic changes
the trajectory before the first fiscal intervention. At the start of year 15:

| Country index | Historical GDP | Corrected GDP | Absolute change | Relative change |
| --- | ---: | ---: | ---: | ---: |
| 0, USA | 18089.300351134934 | 18089.21157803348 | -0.0887731014554447 | -4.907492259637064e-6 |
| 1, China | 6819.310938372067 | 6819.310938319863 | -5.2203176892362535e-8 | -7.655198210513729e-12 |
| 2, inherited third country | 2190.8452742634086 | 2190.8452742634154 | +6.821210263296962e-12 | +3.1135061628623426e-15 |

The old China scalar comparison used a relative tolerance of `1e-12`; corrected
political arithmetic does not satisfy it. That tolerance was not enlarged.
`LegacyPrefixComparison` records `MatchesFormerTolerance=false`, the historical
source commit `6b6ef4c`, both values, and the unchanged first activation at
year 15/country 1. The regression instead requires the canonical input hashes,
the same addressed legal action schedule, and the actual financial and ownership
invariants. It does not equate corrected arithmetic to known-bug output.

The final isolated verification resides under
`out/v11-control-transfer-final-hb4iufqj/`: `green-test.log`, `replay.json`,
`prefix-comparison.json`, and `summary.json`. The receipt SHA-256 is
`2dc9ea310c9e1fb791dda4534d828eb369e257a560c203983e35d35161147c63`;
the comparison SHA-256 is
`d85f17e0a0e826403f7ae7fa78b88621a331af2f12302e4c9ad4327a12db8578`.
Canonical integration receives a separate source-bound receipt after formatting.

One completed stress history establishes neither a regime comparison nor global
numerical readiness. It does not calibrate the posterior, certify the fitted
continuation, or close G3. Other representability limits remain explicit gates.
