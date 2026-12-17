# v11 native implementation: readiness and remaining gates

Latest numerical repair: [extended ownership without an economic floor, 17 December](v11-control-extension-20261217.md). All three original Q5/Q6 failures complete under exact original requests; three ordinary D/T/H paths retain bitwise identity. The corrected series blocks on every failed training or validation case. Scientific precision remains unproved.

Latest implementation correction: [current-signal history and audited restart, 16 December](v11-information-boundary-recovery-20261216.md). Corrected numerical training resumes at iteration 4; scientific execution remains blocked.

[Verified running processes and automatic stage sequence](v11-current-run.md).

**Status: component implementation; scientific execution remains blocked.**
The focused prerun amendments are recorded in [PR 19](https://github.com/megamen32/ai-race/pull/19), commit [71daf371](https://github.com/megamen32/ai-race/commit/71daf371f3706e5e6d9c6eb8a9ca069c7f21b591). This report concerns the subsequent native implementation, not a completed v11 study or a D/T/H result.

## Implemented scope

| Component | Current scope |
| --- | --- |
| Physical and monetary accounting | Inherited economic equations, explicit ownership and funded-transfer ledgers, asset retirement, program expiry/renewal, and separate nominal and productive investment attribution. The [approved fiscal amendment](v11-step1-fiscal-amendment-20261214.md) adds cash-funded senior domestic debt, a control-proportional levy and interest-bearing arrears without forgiving claims or exceeding the new-credit cap. See [accounting history](v11-native-accounting.md). |
| Private annual utility | One approved common `B_ref(t)=615.394*exp(t/35)` for all countries, worlds, regimes and cash-equivalent terms. Income already includes funded transfers; office/influence are converted using the same initial scale; attachment costs already expressed in money are not multiplied by that scale again. Rollouts apply beta separately, once. See [accepted Step 1 amendment](v11-step1-amendment-20261214.md). |
| Investment and power decisions | Bounded candidate search, individual participation, current legal authority, explicit funding, stable identities and information restrictions. Ordinary investment grids and nested half-step audit grids are implemented. The receipts disclose search caps and found deviations; they do not establish a global equilibrium. |
| Annual integration | The [annual component adapter](v11-annual-adapter.md) executes ordered stages against shared country snapshots, attributes current-year cash to current-year recipients, and preserves actual fiscal observations on later failure. Explicit test value providers do not unlock production. |
| Continuation components | Finite-game primitives, conditional growth envelopes including domestic arrears, and approximate continuation-fit/audit machinery. A calibrated production posterior/history filter and numerical continuation evidence are still required. See [tail certificate assumptions](v11-tail-certificate.md) and [original monetary-tail audit](v11-terminal-value-audit.md). |
| Fiscal incidence | Actual payment receipts retain initial and pre-power D/T/H classifications, separate levy-only/new/carried/cleared arrears counters, observed denominators and failed/open path status. The 255 numeric per-path columns are checked by Python request/result schema3 and bound to the fiscal-rule ID. Detailed funding and owner flows remain in execution receipts. |
| Effective control width | Mandatory passive endpoint observations preserve raw owner shares, political-holder HHI and effective width, and an explicitly labelled all-record companion. Initial nominal width, initial effective width and actual yearly width are distinct. Initial/current D/T/H, strict first passage below2, failed/open prefixes and observation denominators remain visible. Request/result schema3 binds the observation contract even when optional traces are disabled. The [floor provenance](v11-control-floor-provenance-20261214.md) confirms the PR17 width baseline was already zero; no positive floor or economic intervention was added. |
| Execution interface | The Python wrapper has immutable manifests, paired path identifiers, checksums and verified resume. The actual [native CLI](../versions/v11/native/main.go) currently exposes `capabilities` and `audit-economy`, and explicitly refuses `run-batch`. Wrapper I/O tests do not establish native scientific execution. |

## Pre-results implementation assumptions

These are explicit implementation definitions requiring consistency review before production. They are not independently user-approved, preregistered scientific claims.

- **Flattery:** [dynamics](../versions/v11/native/dynamics.go) uses magnitude `scale*max(0, gammaFear*fear - gammaTransparency*transparency)`, directed toward the incumbent's believed program. Transparency suppresses this bias to zero without reversing it into systematic anti-flattery.
- **O4 crisis:** the current veto-reset trigger is GDP below 80% of the previous completed year's GDP, or research-based intelligence below 80% of the best rival's positive level. The intelligence measure is `log(1 + D/research_scale)`. These thresholds operationalize a crisis; they are not estimated crisis frequencies or established causal effects.
- **Ordinary coup:** there is no additional invented cash fee or confiscation of the loser's assets. Its specified political consequences enter individual continuation values; purge and emergency actions retain their separately declared costs. This assumption does not claim that real coups are costless.

## Verification checkpoint

The original `6b6ef4c` checkpoint passed **161 native top-level tests, 186 tests including subtests, and the native build**, plus **70 Python v11 tests**. Those historical verification files remain unchanged. The fiscal amendment and annual adapter have additional checks, recorded separately in the [fiscal audit](v11-pr17-fiscal-audit-20261214.md) and [annual adapter report](v11-annual-adapter.md). Component and wrapper checks do not close the scientific gates below.

Canonical verification of the amended, formatted source passed **203 native top-level tests, 249 including subtests, with no skips**, the native build, and **86 Python tests**. The exact support replay completes all 60 annual transitions and retains all 180 fiscal country-years. Evidence: [verification receipt](../versions/v11/results/fiscal-amendment/component-verification.json), [replay summary](../versions/v11/results/fiscal-amendment/funding-replay-summary.json), and [compressed full replay](../versions/v11/results/fiscal-amendment/authorized-funding-replay.json.gz).

That fiscal verification remains an immutable historical checkpoint. The
subsequent [control-width audit](v11-control-width-audit-20261214.md) adds
endpoint observations and independent Python validation; its own replay
comparison discloses whether the economic/political path changed. The 60-year
observation window does not truncate the game's continuation: actual annual
transitions beyond year60 remain available when their required schedules exist,
and are simply outside this report's declared endpoint series.

The control-width checkpoint passed **214 native top-level tests, 260 including
subtests, with no skips**, the native build and **109 Python tests**. The complete
61-endpoint control receipt also passed the real Go-to-Python validation boundary.
All **77,976 compared retained fields** of the accepted c022 replay match, including
bitwise checks on numeric values. Its 60-year economics and retained political
states did not move. See the [verification receipt](../versions/v11/results/control-width-amendment/verification.json)
and [annual data/report](../versions/v11/results/control-width-amendment/README.md).
This remains one prescribed T support history; D/H outcome panels and the
scientific width/power pilot have not run.

The longer replay also exposed and led to repair of a distinct numerical ownership-transfer defect. Its source, regressions, residuals and explicitly changed pre-intervention GDP are documented in the [numerics note](v11-control-transfer-numerics.md). Corrected v11 political dynamics are not labelled bitwise identical to that known-bug trajectory; the 17 fixed-action macro fixtures and archived PR17 financial checks retain their original equality requirements.

Recorded evidence:

- [Component verification and build](../versions/v11/results/native-components/component-verification.json).
- [Conditional growth-envelope audit](../versions/v11/results/native-components/growth-envelope.json).
- [Native CLI capabilities](../versions/v11/results/native-components/capabilities.json).
- [Funding-gap summary](../versions/v11/results/native-components/funding-gap-summary.json).
- [Compressed funding-gap witness](../versions/v11/results/native-components/reachable-funding-gap.json.gz).

The common normalization and domestic cash/arrears transition are implemented. Their conditional cash-growth bound cannot by itself certify the complete political transition domain or fitted decision values.

## Historical funding blocker and its approved extension

A support probe on code `6b6ef4c`, starting from **zero initial debt**, with eight years of retention followed by legal autonomous moves using the actual oracle and private own plans, reached an unfunded project budget. Its canonical economic input SHA256 is:

```text
3b8fa10a033454716d9c467972e05df0f05293efde67503a9835010d08d24dbe
```

The failing state is **world `c022`, path `2`, year index `15` (the sixteenth year), CHN**. Replay on the final formatted native code reproduced `B=-7.4431789013871423` with the same input hash. Monetary values are billions of constant 2025 US dollars, in the inherited physical model's units.

| Quantity | Value |
| --- | ---: |
| Current GDP `Y` | 6819.3109383720666 |
| Outstanding domestic debt `LD` | 898.93373543017799 |
| Base project budget `B0` | 136.38621876744133 |
| Domestic debt service | 143.82939766882848 |
| Borrowing room / new credit | 0 / 0 |
| Project budget after debt service `B` | -7.4431789013871423 |
| Aggregate resources after ordinary investment | 5455.448750697654 |

Aggregate resources remain positive, but the earmarked project budget cannot meet its existing service obligation. The original grandfathering check preserved old principal after a GDP decline but did not define a transfer from another account. That historical execution stopped at the failure, with no later outcomes produced; its evidence is retained unchanged.

This probe established a gap in the old transition domain. It estimates neither the frequency of such states nor whether an optimizing policy would choose this path. On the old recorded state, the approved extension pays the missing 7.4431789013871423 from current owner income, preserves the scheduled principal and interest, and sets project investment to zero. If current income is also exhausted, the unpaid balance is carried with the same rate and included in credit-cap accounting. The corrected ownership replay has slightly changed states and records levies of 7.443178902431185 and 16.608620009111476 at year indices 15 and 16, both in China; neither creates arrears.

The [funding decision](v11-project-funding-decision.md) is approved and enabled for the declared domestic-only domain. It changes decision consequences and is explicitly bound in the protocol, requests and receipts. The [PR17 compatibility audit](v11-pr17-fiscal-audit-20261214.md) reports zero differences in 8,467,200 financial-output bit comparisons on retained nondeficit inputs; that is distinct from full v11 political-path equivalence.

## Unclosed gates and next steps

1. **Transition domain / G_FINITE:** the domestic debt/arrears cash rule and its conditional tail lemma are implemented. Full political-state closure and numerical behavior under concentrated control still require the appropriate audit. Growth-audit output therefore keeps `g_finite_passed=false`.
2. **Information and production decisions:** complete calibrated private posterior/history filtering and connect actual continuation values to the tested annual adapter. Earlier-stage callbacks must forecast others from permitted information, not read their actual private future choices.
3. **Numerical G3:** validate the integrated solver's continuation fits, independent holdout, doubled horizon, expanded action search and residual profitable deviations. Component fixtures do not close this gate.
4. **Full-solver performance / G2:** the required 240 trajectories of 60 years have **not been run**: 192 at width 4 and 48 at width 20. Preliminary component or native timings do not qualify this benchmark or determine the scientific budget.
5. **Power and scientific execution:** the independent 512-path v11 pilot has **not been run**. Complete it after the prerequisite gates, freeze the resulting scientific sample sizes and final manifests, then proceed to search and confirmation only under the [computation protocol](v11-computation-protocol.md).

No v11 regime ranking, optimal width, incidence estimate or confirmed scientific trajectory result is established by this implementation checkpoint.


## Direct history checkpoint, 2026-12-14

The external Codex worker was stopped and masked at the user's request. Direct implementation now records shared public economic/institutional snapshots and observer-only private packets, reconstructs their causal observation boundaries, and preserves successor privacy. The full native suite passed 279 test events; six supervisor checks also pass without model calls. [Evidence](../versions/v11/results/direct-history/README.md). These changes do not certify the full selected-history posterior or unlock scientific execution.

## Direct implementation checkpoint, 14 December 2026

The [96-case prescribed transition support experiment](../versions/v11/results/domain-support-20261214/README.md)
completed all 60-year paths without a numerical failure. The [later-stage planning adapter](v11-later-stage-planning-20261214.md)
now preserves public commitments and sampled private histories at rights,
autonomy and proposal information sets. All 240 native top-level tests pass.

The production posterior/history filter and calibrated monetary continuation
remain absent. No qualifying full-solver benchmark, independent variance pilot,
policy search, final N or confirmation run has been launched. The component
service completed successfully; it does not automatically advance to these
unimplemented scientific stages. The external LLM worker remains revoked.

## Independent continuation training, 14 December 2026

Conditional investment and political rollouts now preserve the full stage and global clock. Independent development paths use randomized infinite continuation with a certified deterministic tail omission bound; two frozen regression fits are prepared from separate training streams. The current provider is explicitly bootstrap indifference, not optimized private utility. Production posterior, continuation, numerical and full-solver benchmark gates remain closed pending the complete conditional decision solver and independent accuracy checks. Stage-eight observed learning reports are retained in the existing observer-specific history; successor privacy is unchanged. See [implementation and evidence](v11-direct-value-training-20261214.md).

The complete native test run passed 314 events, including package events. Three development paths completed 134, 140 and 179 years. The new native provider optimizations preserve all numerical labels on an exact 134-year replay. These are integration checks, not the qualifying 240-path benchmark and not regime results.
