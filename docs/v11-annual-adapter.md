# v11 annual transition adapter

[`AdvanceSimulationYear`](../versions/v11/native/annual.go) composes one actual year from the existing decision, execution, power and memory modules. It returns an auditable `AnnualStep`, including completed stages when a later stage fails. It does not supply a calibrated posterior or continuation solver.

## Stage order and shared state

| Stage | Operation | State and timing |
|---|---|---|
| 1 | `InvestmentStage1Funding` | Known funding before the new course and current decisions. |
| 2 | `PrepareSimulationYear` | One preparation of course events and each person's private advice packet. |
| 3–5 | `ChooseInvestments` for each country | Every country starts from the same prepared state. Earlier countries' actual choices are not written into later countries' observations. Existing decision receipts distinguish rights, autonomous choices and disclosed coalition proposals. |
| 6 | `ExecuteInvestments` | Exactly one shared physical transition for all three countries, including the common equipment market and actual fiscal ledger. |
| 7 | `RunPowerPhase` for each country | Every country starts from the same post-investment snapshot. Its local prelude, amendment and ordinary power action execute in the specified order. Only that country's political outcome is merged afterward. |
| 8 | Utility and `FinalizeSimulationMemories` | Current cash costs are posted once; memories, learning and recovery finalize once. The completed state advances from year `t` to `t+1`. |

The physical executor provisionally labels its new stock snapshot `t+1`. Stage7 decisions, their addressed random events and current cash utility still use global year `t`. The adapter restores that label for the political phase and returns `t+1` only after successful finalization. Year60 is a reporting boundary, not an automatic zero continuation; advancing further requires the corresponding schedule rows.

An optional `CountryOrder` changes calculation order only. It must be a permutation of the three countries. It cannot change the public state against which another country chooses. A power phase that modifies another country or global arrays fails explicitly instead of silently introducing an ordering effect.

## Private value-provider boundary

`AnnualValueProvider` requires explicit investment and power callbacks. Each receives only:

- a detached, typed `PlannerObservation` for the relevant person;
- the candidate visible at that stage;
- observer, stage, global year and candidate metadata, with future amendments available;
- for power choices, that person's quoted cash cost.

Callbacks receive neither `SimulationState`, the actual random address, other persons' private utility vectors, nor actual simultaneous choices hidden at the current stage. Investment candidates retain the decision module's privacy projection. Power observations are copied before **every** callback because the power module caches views across candidates; callback mutation cannot corrupt the cached view or actual state.

The actual random address remains in the controller's audit receipt. Planning must use independently addressed planning streams. The actual annual entry point rejects a subjective planning state or planning namespace. Go cannot sandbox a callback that deliberately captures unrelated hidden state in an external closure; the production provider integration must respect this boundary as well.

## What is known at stage7

Stage7 retains the **stage2 advice/report packet**, including its original `ComparisonAvailable` flag. Its historical `LastAutonomous*` records still describe the previous completed experiment and preserve the original performer and category. No additional report noise or learning update is introduced by this adapter.

At the same time, execution has supplied the current public physical state and each person's current own `LastReturn`/`LastInvested`. These are distinct from the previous autonomous experiment. The tests exercise that distinction directly.

A new head cannot inherit the predecessor's private packet. If a later within-phase evaluation needs information for such a replacement before fresh preparation is permitted, the existing stale-packet error propagates. The adapter does not restamp the old packet or rerun the year's preparation to bypass that restriction.

## Cash, owners and partial receipts

`CashAfter` starts from the actually funded investment ledger. Each country's power phase receives those balances and returns the remaining balances and per-owner costs. `ConsumptionBurn` and `TotalCashCost` describe the same posted power cost; the adapter does not debit it twice.

Current-year office and control benefits use the executed, pre-power ownership and office. `UtilityOwnerIDs` and `UtilityPersons` identify those recipients even if a head changes later in stage7. `AnnualPrivateUtility` applies the approved common global-year monetary deflator; the adapter does not add another discount factor.

On a later error, callers must examine the returned receipt as well as `err`:

- `InvestmentCompleted=true` means the one actual macro/fiscal transition is available for telemetry, even if power or memories subsequently fail.
- `CompletedStage`, `FailedStage`, `FailedCountry` and per-country completion flags distinguish completed work from partial calculations.
- `UtilityCompleted` records whether current cash utility was calculated; it does not imply a valid final state.
- The caller may advance its state only when `err==nil` and `NextReady=true`.

A failed path remains failed and stays in the relevant diagnostic denominator. Its completed fiscal observation must not be discarded, and no final economic or political outcome should be manufactured from its partial receipt.

### Fiscal summaries and detailed execution evidence

The audit fields required by [the fiscal amendment, section5](v11-step1-fiscal-amendment-20261214.md) span complementary receipts. The `255` numeric fiscal metrics are incidence and payment summaries; they are not a flattened copy of the complete owner ledger or model inputs.

| Evidence | Source |
|---|---|
| Observed country-years, initial/current class, levy and arrears categories, path completion and failure status | `FiscalYearRecord`, `FiscalPathTelemetry` and their numeric/frequency summaries. |
| Scheduled and paid service, both debt stocks, credit room, new borrowing, project shortfall and actual funding | `AnnualStep.Investment.Physical.Funding[c]`. |
| Immutable owner IDs and each owner's current-income base, debt levy and funded creditor receipt | `AnnualStep.Investment.Countries[c].Ledger`. |
| Pre-power control shares and the rule in force for payment | `AnnualStep.Prepared.Countries[c]`, joined by country and immutable owner ID. |
| Chosen actions and actual random address | `AnnualStep.InvestmentActions`, decision receipts and `AnnualStep.Address`, joined to the case/world/path manifest. |
| Interest rate and other fixed economic inputs | The hash-bound simulation model/input manifest; the rate is `Economy.Constants[EconRD]` and is not separately copied into `FundingReceipt`. |

`RecordInvestmentFiscalYear` validates all three actual country receipts before adding any of them to the incidence denominator. It rejects a subjective planning state and checks the debt states and owner ordering. Keeping only the numeric summaries would therefore retain incidence evidence but would not, by itself, reproduce the detailed audit required in section5. The adapter exposes the detailed evidence for the caller to retain under the same provenance; this document does not assert that every production path has already been persisted.

### Effective width at actual annual endpoints

`ControlBefore` records the public ownership state at `t`; `ControlAfter`
records the state at `t+1` only after all political phases and memories have
finished. `ControlBeforeReady` and `ControlAfterReady` distinguish real
observations from a failed or out-of-report stage. These detached receipts are
passive: no share, action, utility or random draw changes when they are computed.

The declared report contains `t=0..60`. An actual transition starting at60
therefore has an observed `ControlBefore` but no report endpoint61; transitions
after60 remain possible with adequate model schedules. The report window is not
a terminal value or a restriction on the continuation game. First passage below2
uses exact rational arithmetic on recorded shares, never rounded display values.

The path recorder keeps all three countries' initial and finalized snapshots,
raw owner identities, initial nominal width and initial/current power families.
A failed finalization cannot contribute a manufactured endpoint. Mandatory
request/result schema3 checks this evidence even when verbose traces are disabled.
See [effective-width definitions and results](v11-control-width-audit-20261214.md).

## Tested scope and scientific launch boundary

The real Go1.18 run recorded in `annual-first-green.log` passed all **10 new annual tests**, including two late-failure subcases, plus the **5 existing annual-utility tests**. The reported duration was `11.951s`. This is a correctness test runtime with explicit component value providers, not a forecast of the production solver's cost.

The [new tests](../versions/v11/native/annual_test.go) cover one shared macro step, year timing, country-order invariance, privacy under changes to another actor's hidden types, callback mutation isolation, old advice versus current outcomes, partial fiscal receipts, funded power costs, current-year office ownership, and once-only purge/identity updates. Run them with:

```bash
cd versions/v11/native
go test . -run '^TestAnnual' -count=1
```

Component mode is available for the authorized implementation checks. Its receipts always have `Scientific=false`. Production mode checks the **actual** `SimulationPosteriorStatus`, then independent domain/numerical and provider-continuation evidence. A fixture claiming all evidence flags are true cannot override the currently uncalibrated native posterior; production returns `ErrSimulationPosteriorUncalibrated` before execution.

This adapter therefore does not authorize the scientific pilot, regime comparisons, sample-size selection or confirmation run. A complete posterior/history filter and validated continuation remain prerequisites. The bounded decision primitives also retain their candidate-cap and unresolved-deviation disclosures; annual composition establishes neither a global equilibrium nor accuracy of a hidden-information solution. Closure of the fiscal transition alone does not establish a successful sixty-year path or resolve a later control-selection precision failure.

## Next implementation boundary

The next information component is an **observer-owned causal history**, keyed by both immutable ownership ID and person ID. It should append detached permitted observations and actual decisions only when those decisions become public at their approved stage. Hypothetical candidates, rejected alternatives inspected by the solver and another person's hidden packet must never become observed events merely because a value callback evaluated them.

Reelection preserves the same person's history. A purge closes the predecessor's private history and starts the successor with permitted public facts and its own information; it cannot copy the old packet or relabel its performer. The history prefix needs a digest bound to the planner's information key, because equal current snapshots need not imply equal information about persistent hidden states.

This is the next implementation boundary, not a posterior model supplied by the fiscal amendment. A conditional filter must subsequently use the approved transition and observation process, including action/selection information, and pass independent calibration and exact known-fact checks. Resetting hidden states from their initial priors, or storing a history without validating that filter, cannot set `PosteriorCalibrated=true`. No history or posterior module is implemented by this checkpoint; production remains blocked.
