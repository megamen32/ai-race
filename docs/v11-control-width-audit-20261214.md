# Effective control width: annual evidence and interpretation

Date: 14 December 2026. Comparison baseline: `5cd1bec146c222b366b887ebcfbdcc42aeadb5ce`.

This amendment makes concentration an explicit reported outcome. It does not
insert a control-share floor, change a player's action, or relabel a concentrated
democracy as a tyranny. The [provenance audit](v11-control-floor-provenance-20261214.md)
establishes that the immediately preceding PR17 width study used
`control_floor=0`; the earlier coalition model's positive floor was a different
configuration. A future protected minimum belongs to the rights axis, alongside
`a_min` and `o_min`, under the same definition and effective protection for D/T/H.

## The quantity being measured

For political holders with recorded control shares `c_i`, define
`s_i = c_i / sum_political(c_i)`, `HHI = sum(s_i²)` and
`N_eff = 1 / HHI`. The population includes the incumbent and every persistent
political holder, including holders with zero control. Nominal starting `n`
remains the number of these holders; it is not replaced by `N_eff`.

The companion `all_owner_records` series normalizes across every ownership
record. That includes the single grouped, nonvoting residual. Treating this
record as one block is an explicit bookkeeping diagnostic; it does not assert
that the dispersed residual has one ultimate owner or give it an additional
political vote. Raw shares, stable owner IDs, current person IDs, political
membership, leader ID and leader control are retained. The currently frozen
initializer has zero residual mass, so the two effective-width series coincide.

The initial leader has one quarter of control and the other `n−1` political
holders split three quarters equally. Consequently, in exact arithmetic,
`N_eff(0) = 16(n−1)/(n+8)`. Even before any endogenous redistribution, nominal
and effective width differ:

| Starting nominal n | Initial effective width under this initializer |
| ---: | ---: |
| 2 | 1.6 |
| 3 | 2.9090909091 |
| 4 | 4 |
| 6 | 5.7142857143 |
| 8 | 7 |
| 12 | 8.8 |
| 20 | 10.8571428571 |

These are initialization identities, not experimental H6 results. Published
statistics are calculated from each actual stored binary64 control vector,
which can differ by a rounding unit from the displayed algebraic identity.
In particular, `n=2` starts below effective width two; that is recorded as
`initially_below_two`, not called an endogenous collapse at year zero.

## Time, regimes and first passage

Each path records the initial state at `t=0`, then the state after all annual
stages, including power transitions and control selection, at `t=1,...,60`.
A completed path therefore has 183 country-endpoint records. Intermediate
pre-power payment states and subjective planning states are not substituted
for completed annual endpoints.

Rows keep the case, world, namespace, exact path ID, country and initial nominal
width. They are grouped separately by **initial assigned regime** and by
**current regime** at the observation. Every observed cell/year has D, T and H
rows; an unobserved class has zero observations and null width/frequency, never
an invented zero width. Means average individual path effective widths; they
are not computed as the reciprocal of pooled mean HHI. Distinct worlds or
starting-width experiments are not silently pooled.

First passage is the first observed endpoint with strictly `N_eff < 2`, together
with the current regime at that endpoint. Initially below, later crossing,
subsequent recovery, no crossing by the report horizon, and an unfinished
observed prefix are distinguishable. Failed and open paths retain their actual
observations and failure status. A missing future is right-censored at the last
observed endpoint; it does not count as a path that never collapses. Annual
observations do not establish the phase of a crossing inside a year, and no
interpolation fills it in.

HHI, normalized minimum/maximum shares and effective width are evaluated as
exact rationals of the recorded floating-point inputs, then rounded once for
display. The strict threshold is evaluated before rounding. For example,
shares `0.5 + 2^-52` and `0.5 − 2^-52` yield an exact effective width below two
even though the displayed binary64 width rounds to `2.0`. No tolerance or
numerical floor changes that decision.

## H6 and H3

The primary H6 comparison remains the effect of the **assigned initial nominal
width** on GDP under its existing frozen worlds, widths, rivals, searches and
simultaneous comparison rules. Initial effective width, annual realized width,
and first-passage time are reported alongside it. They cannot be used to drop
collapsed trajectories, reselect a maximum, replace worlds, or condition the
primary comparison on a post-decision outcome.

Endogenous concentration is a substantive political outcome relevant to H3,
including the proposed bottom-up ossification mechanism. It is not discarded
as numerical noise. H3 nevertheless retains its original comparisons of
reform cost `C`, its change, and contributions of the upper and lower mechanism
blocks. Concentration alone does not identify which mechanism caused it or
confirm the full compound hypothesis. These new descriptive series do not
introduce an unregistered confirmatory test or spend a new significance budget.

## Implementation and evidence

The native [control telemetry](../versions/v11/native/control_telemetry.go)
is a passive observer of actual states. Snapshot construction does not write
to the simulation. Country triples are committed atomically, in time order.
Persistent ownership identities and political membership must remain stable;
head replacement can change person IDs. The independent Python
[validator](../versions/v11/control_width.py) recomputes concentrations from
raw shares, checks exact threshold flags and validates completion status.
The contract is `ai-race-v11-control-width/1`.

The [report command](../scripts/report_v11_control_width.py) publishes:

- `annual.csv`: every observed path/country/year, for both populations.
- `annual-by-regime.csv`: D/T/H rows, initial and current classifications,
  observed denominators and missing-class indicators.
- `first-passage.csv`: initial width, first strict crossing, recovery and
  censoring for every country/path and population.
- `owner-shares.csv`: unmodified owner-level controls and exact string IDs.
- `report.json` and `README.md`: definitions, coverage, input hashes and
  replay parity; an optional SVG plots the observed histories.

The numerical baseline already completed the prescribed c022 support history
under the accepted fiscal and control-transfer corrections. The new live replay
completed the same 60 transitions, then passed the independent Python report
validator with all **61 endpoints per country**, **183 country-endpoint records**.
It compared **77,976 retained values**, including **71,039 numeric values**, with
**zero differences**. The comparison covers the old initial/prepared states,
actions, economic outputs, funding receipts and transfer audits. Monetary and
control outcomes already present in the baseline are therefore bitwise unchanged
on this history. Outer diagnostic fields are excluded because they are newly
added outputs. This is a same-history compatibility result, not a claim about
unrun optimizing-policy trajectories. The full comparison is in
[report.json](../versions/v11/results/control-width-amendment/report.json).

The old published c022 replay stores `Initial` and `Prepared` states through
`t=59`, but no final ownership vector at `t=60`. Transfer audits contain
residuals and pool totals, not the missing vector. The historical importer
therefore labels its series as an observed prefix, even though the original
economic run completed all 60 transitions. A new complete native receipt
supplies the actual endpoint at 60. Failed candidate states are never promoted
to finalized observations.

## Observed c022 history, including the final endpoint

This is the previously specified support history `c022`, path 2, starting with
four political holders in every country. Country indices follow the inherited
[`versions/v7/economy.py`](../versions/v7/economy.py): 0 = USA, 1 = CHN,
2 = RUS. All three countries are assigned T and remain classified T throughout
this history. D/H are explicitly `not_observed`, with null means in their
annual rows; they were not run for this diagnostic.

| Country | Initial nominal n | Initial effective width | First observed width <2 | Effective width at t=60 | Endpoints below 2 |
| --- | ---: | ---: | ---: | ---: | ---: |
| USA | 4 | 4 | 9 | 1.0000013140932253 | 52 of 61 |
| CHN | 4 | 4 | 9 | 1.0 | 51 of 61 |
| RUS | 4 | 4 | 9 | 1.0032360821769006 | 52 of 61 |

The first crossing is after nine completed annual transitions. It is not a
permanent-collapse time: CHN temporarily returns above two at **t=10**, with
effective width **2.4631115607057397**, then is below two again at t=11 and every
later observed endpoint. USA and RUS remain below two at every observed endpoint
after their first crossing. The report retains this recovery instead of replacing
the annual series with a single absorbing event.

At t=60 in CHN, the incumbent's raw control is approximately
`3.7230580375022336e-117`; the smallest positive political share is approximately
`3.009195976623337e-240`. The largest stored share and the displayed effective
width both round to `1.0`, while all four political holders still have positive
recorded shares. A displayed width of one must not be read as a claim that the
other holders have literally vanished. The raw controls remain available for
inspection in the owner-level file.

![Observed c022 effective control widths](../versions/v11/results/control-width-amendment/effective-width.svg)

The full annual data and denominators are in
[annual.csv](../versions/v11/results/control-width-amendment/annual.csv),
[annual-by-regime.csv](../versions/v11/results/control-width-amendment/annual-by-regime.csv),
[first-passage.csv](../versions/v11/results/control-width-amendment/first-passage.csv)
and [owner-shares.csv](../versions/v11/results/control-width-amendment/owner-shares.csv).
The [new full replay](../versions/v11/results/control-width-amendment/authorized-funding-replay.json.gz)
contains the live native telemetry. The
[original fiscal replay](../versions/v11/results/fiscal-amendment/authorized-funding-replay.json.gz)
remains unchanged.

## Verification and remaining scope

The final source passed **214 native top-level tests, 260 including subtests,
with no skips**, the native build, and **109 Python tests**. The actual Go
receipt then passed the Python concentration/identity/completion checks and
the baseline parity comparison above. See
[verification.json](../versions/v11/results/control-width-amendment/verification.json).

This observed concentration is a substantive outcome of the prescribed political
dynamics. Because this history uses T everywhere and specified actions, it
supplies no D/H incidence estimate, equilibrium claim, H6 optimum or confirmation
of H3's comparative causal mechanism. Production calibration, continuation
validation, the qualifying benchmark and the scientific pilot remain separate
gates.
