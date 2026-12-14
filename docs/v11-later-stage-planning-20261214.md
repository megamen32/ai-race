# Conditional investment planning, 14 December 2026

## Status

This change connects all three investment information sets to the existing
sampled annual rollout: rights, simultaneous autonomy, and disclosed proposals.
It does **not** implement or certify the production posterior/history filter.
It does not supply a fitted monetary continuation, a political-stage rollout,
the 240-path full-solver benchmark, the independent 512-pair variance pilot,
policy search, a final sample-size lock, or confirmation results.

`run-batch` and production annual mode retain their scientific rejection. The
only posterior callable in the existing opening fixture remains explicitly
limited to the initial rights information set. A supplied test posterior is
not a validated production posterior.

## Conditional branches

`PlanningInvestmentCondition` identifies a stage, the focal actor and the
candidate action. `PlanningYearOptions.Condition` is mutually exclusive with
the retained `Rights` compatibility field.

- **Rights:** only the incumbent's current autonomy vector and transparency
  are forced. Hypothetical later actors choose from their own permitted views.
- **Autonomy:** previously disclosed rights must match the authenticated
  public history exactly. Only the focal actor's own current autonomous move
  is fixed. Other simultaneous choices are generated from the sampled world;
  sanitized placeholders in the candidate do not force them to remain idle.
- **Proposal:** earlier rights and disclosed autonomous commitments are fixed.
  The new central offer is valued conditional on its adoption. Actual
  negotiation separately checks individual values and coalition consent, so
  the value calculation does not recursively ask for its own consent result.

Earlier stages are not selected or committed again. A currently recorded
private autonomous commitment no longer causes the adapter to regenerate an
earlier signal packet merely because that signal is not the latest event.

The public proposal deliberately hides the allegiance and target of an
unfunded autonomous choice. Those sanitized fields must not overwrite the
sampled actor's hidden memory. The conditional branch restores the already
chosen private commitment from the posterior sample's owner/person stream.
Missing or mismatched private commitments are rejected. This branch has no
handle to the actual trajectory's hidden choices.

`SimulationRolloutOptions.Stage` selects the initial information set. After
the first completed annual transition, subsequent planning years start at
rights as usual. The posterior is sampled once per rollout, not reset at
every future year. The approved foresight grid, global clock, monetary
normalization and reporting horizon are unchanged.

## Verification

The added tests first failed on missing APIs and then exposed a concrete
behavioral error: a sanitized zero-funded public row erased the sampled
owner's private acceptance of advice. The corrected branch preserves it.

The focused checks cover simultaneous-action privacy, rejection of changed
past rights/commitments, one-time history events, immutable sample inputs,
preserved private allegiance, and correct next-year stages without resetting
the posterior. The full native suite has 240 passing top-level tests and
291 passing test events including subtests, with no failures or skips.

Machine-readable source hashes and the test log are stored in
[`results/later-stage-planning`](../versions/v11/results/later-stage-planning/).

## Prescribed transition support evidence

The separate [96-path support experiment](v11-domain-support-sweep-20261214.md)
finished using its own pinned pre-change execution capsule. Every case ran
60 years. Its observed data are published in
[`results/domain-support-20261214`](../versions/v11/results/domain-support-20261214/).
The experiment uses prescribed component scores, not these conditional
monetary values, and does not validate this missing production solver.

A complete prescribed path containing a real debt-service shortfall (`domain-d012-n4-D`)
was replayed through the updated actual annual entry point. Every result field
except measured runtime seconds is identical, including every ownership share,
fiscal amount, choice-call count and completion identity. The old/new build
identities and deterministic output checksums are retained with the test receipt.
