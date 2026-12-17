# Recovery of control-selection boundary roundoff

The first continuation evaluation of the learned policy completed 1,150 of 1,152 development paths. Two paths failed in country 1 after years 150 and 145 because the selected dominant share rounded to 1.0000000000000009 and 1.0000000000000002. The input owner ledger already contained a few ulps of total-mass roundoff.

The fix applies only when a newly selected share exceeds one. It computes the dominant share as the exact rational complement of every unchanged minority target and accepts the correction only within (8*n+8)*2^-52*total. It does not impose a lower bound, change the rights axis, redistribute minority shares, rescale ordinary paths, or change the selection rate. Substantive excess still fails.

ControlSelectionReceipt records the corrected owner and signed correction; ControlTransferAudit carries them into annual diagnostics. Both new fields are omitted when zero. Selection disabled at rate zero retains the previous binary64 representation.

## Actual replays

- fit1-d000-n4-D-r1-p00000-focal: previously failed after 150 years; now completes 169 years.
- fit1-d000-n4-H-r2-p00000-focal: previously failed after 145 years; now completes 169 years.
- fit0-d000-n4-D-r0-p00000-focal: completes the same 127 years. Every non-timing output field and every training row are bitwise identical.

For the previously failed paths, all stored observation features, information keys, identities, potentials, scales and current utilities remain identical. Only their eventual value labels change because the future can now be completed.

All 336 native tests pass, including the actual near-one witness, preservation of microscopic positive minority shares, refusal of substantive excess and exact selection-off behavior.

The original failed run and payloads remain immutable. The new evaluation of development labels uses a new native build and a new run manifest; failures are not dropped from denominators or overwritten. Full scientific D/T/H execution is still gated on independent value/continuation accuracy and the registered subsequent stages.
