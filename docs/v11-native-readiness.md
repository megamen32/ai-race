# v11 native implementation: readiness and remaining gates

**Status: component implementation; scientific execution remains blocked.**
The focused prerun amendments are recorded in [PR 19](https://github.com/megamen32/ai-race/pull/19), commit [71daf371](https://github.com/megamen32/ai-race/commit/71daf371f3706e5e6d9c6eb8a9ca069c7f21b591). This report concerns the subsequent native implementation, not a completed v11 study or a D/T/H result.

## Implemented scope

| Component | Current scope |
| --- | --- |
| Physical and monetary accounting | Inherited economic equations, explicit ownership and funded-transfer ledgers, asset retirement, program expiry/renewal, and separate nominal and productive investment attribution. See [accounting note](v11-native-accounting.md). |
| Private annual utility | One approved common `B_ref(t)=615.394*exp(t/35)` for all countries, worlds, regimes and cash-equivalent terms. Income already includes funded transfers; office/influence are converted using the same initial scale; attachment costs already expressed in money are not multiplied by that scale again. Rollouts apply beta separately, once. See [accepted Step 1 amendment](v11-step1-amendment-20261214.md). |
| Investment and power decisions | Bounded candidate search, individual participation, current legal authority, explicit funding, stable identities and information restrictions. Ordinary investment grids and nested half-step audit grids are implemented. The receipts disclose search caps and found deviations; they do not establish a global equilibrium. |
| Continuation components | Finite-game primitives, conditional growth envelopes and approximate continuation-fit/audit machinery. The component observation interfaces do not yet constitute a calibrated production posterior/history filter or an integrated annual solver. See [tail certificate assumptions](v11-tail-certificate.md) and [original monetary-tail audit](v11-terminal-value-audit.md). |
| Execution interface | The Python wrapper has immutable manifests, paired path identifiers, checksums and verified resume. The actual [native CLI](../versions/v11/native/main.go) currently exposes `capabilities` and `audit-economy`, and explicitly refuses `run-batch`. Wrapper I/O tests do not establish native scientific execution. |

## Pre-results implementation assumptions

These are explicit implementation definitions requiring consistency review before production. They are not independently user-approved, preregistered scientific claims.

- **Flattery:** [dynamics](../versions/v11/native/dynamics.go) uses magnitude `scale*max(0, gammaFear*fear - gammaTransparency*transparency)`, directed toward the incumbent's believed program. Transparency suppresses this bias to zero without reversing it into systematic anti-flattery.
- **O4 crisis:** the current veto-reset trigger is GDP below 80% of the previous completed year's GDP, or research-based intelligence below 80% of the best rival's positive level. The intelligence measure is `log(1 + D/research_scale)`. These thresholds operationalize a crisis; they are not estimated crisis frequencies or established causal effects.
- **Ordinary coup:** there is no additional invented cash fee or confiscation of the loser's assets. Its specified political consequences enter individual continuation values; purge and emergency actions retain their separately declared costs. This assumption does not claim that real coups are costless.

## Verification checkpoint

Final verification with the real Go toolchain passed **161 native top-level tests, 186 tests including subtests, and the native build**. The **70 Python v11 tests also passed**. These verify components and the execution wrapper; they do not close the scientific gates below.

Recorded evidence:

- [Component verification and build](../versions/v11/results/native-components/component-verification.json).
- [Conditional growth-envelope audit](../versions/v11/results/native-components/growth-envelope.json).
- [Native CLI capabilities](../versions/v11/results/native-components/capabilities.json).
- [Funding-gap summary](../versions/v11/results/native-components/funding-gap-summary.json).
- [Compressed funding-gap witness](../versions/v11/results/native-components/reachable-funding-gap.json.gz).

The common normalization is implemented and its component checks pass. That result cannot certify a stochastic game whose admissible transition domain is still incomplete.

## Concrete transition-domain blocker

A support probe starting from **zero initial debt**, with eight years of retention followed by legal autonomous moves using the actual oracle and private own plans, reached an unfunded project budget. Its canonical economic input SHA256 is:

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

Aggregate resources remain positive, but the earmarked project budget cannot meet its existing service obligation. The grandfathering check described in the accounting note preserves old principal after a GDP decline; it does not define default, debt forgiveness or a transfer from another fiscal account. Execution stops at the failure, with no later outcomes produced.

This probe establishes a gap in the supported transition domain. It estimates neither the frequency of such states nor whether an optimizing policy would choose this path. A conditional summable growth envelope cannot supply the missing transition rule. Resolving this case requires an explicit funded economic rule and its validation before the complete-game gate can pass.

The [proposed project-funding decision](v11-project-funding-decision.md) describes domestic-only simultaneous clearing with explicit payers and recipients. It is a proposal awaiting an explicit decision and is **not enabled** in the verified kernel.

## Unclosed gates and next steps

1. **Transition domain / G_FINITE:** resolve unfunded admissible states, bind the resulting accounting rules to the frozen inputs, and enforce the tail assumptions throughout every future transition. Current growth-audit output keeps `g_finite_passed=false`.
2. **Information and annual integration:** complete calibrated production private posterior/history filtering and the full annual decision adapter. Earlier-stage callbacks must forecast others from permitted information, not read their actual private future choices.
3. **Numerical G3:** validate the integrated solver's continuation fits, independent holdout, doubled horizon, expanded action search and residual profitable deviations. Component fixtures do not close this gate.
4. **Full-solver performance / G2:** the required 240 trajectories of 60 years have **not been run**: 192 at width 4 and 48 at width 20. Preliminary component or native timings do not qualify this benchmark or determine the scientific budget.
5. **Power and scientific execution:** the independent 512-path v11 pilot has **not been run**. Complete it after the prerequisite gates, freeze the resulting scientific sample sizes and final manifests, then proceed to search and confirmation only under the [computation protocol](v11-computation-protocol.md).

No v11 regime ranking, optimal width, incidence estimate or confirmed scientific trajectory result is established by this implementation checkpoint.
