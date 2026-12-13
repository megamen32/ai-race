# Independent political-node review

Reviewed `engine/node.go` after its first implementation. This is a source review,
not evidence that the full economic/structural experiment has passed its gates.
The engine owner's 12 primitive tests are separate evidence and must be retained
with the executing source hashes.

## Checked mathematical claims

For project endorsement, each invited actor compares two final outcomes, pass or
fail, and its utility does not depend on coalition membership. Every actor whose
pass utility is nonpositive can decline without making passage more attractive.
For strictly willing actors, backward induction gives the suffix-support test
implemented by `SequentialEndorsement`. Therefore enumerating every ballot
history is unnecessary for this restricted game. The largest-weight cover gives
the smallest number of willing invitees. Alternative minimum covers can differ
in identity; their equivalence relies on the stated absence of membership effects.

Pivotal influence correctly models the incumbent as mandatory for passage. Small
nodes enumerate the complete subset game. Large nodes use common permutation
samples. Every permutation assigns one pivotal actor and therefore preserves the
sum of pivotal weights. Fixed nested numerical samples are independent of
trajectory event draws; the approximation affects incentives and must still be
tested at higher sample counts. It is not harmless because sample totals sum to one.

For coup actor i, utility is affine in the implied success probability:

`u_i(p) = p * utility_success_i + (1-p) * utility_failure_i - resource_i * cost`.

When every actor's slope is nonnegative, pruning unwilling actors from the full
opposition is safe: every subset has no greater success probability, so a removed
actor cannot become willing inside a smaller coalition. The fixed point contains
every feasible coalition and maximizes an increasing candidate utility. With
mixed slopes this argument fails. The implemented probability-grid starts and
pruning are a declared feasible-coalition heuristic, not an exact solver. The
engine owner's reported utility gap is a primitive diagnostic and cannot be
substituted for GDP/race/P5/catastrophe approximation error.

## Source-level positive checks

- `Resource` is an immutable money claim, separate from mutable `Control`; no
  leader resource is added. Every actor remains in the arrays, including zero
  control actors. There is no obligatory .1 floor in the main configuration.
- Newly requested emergency authority is authorized under the pre-grant
  threshold. Already active authority uses the emergency threshold.
- Transfers are allocated as `-resource_i * transfer + recipient_i * transfer`,
  whose aggregate is zero, provided the physical branch includes aggregate
  consumption exactly once.
- Opposition recall excludes the incumbent and uses the original full-unit
  political denominator, without renormalizing opposition votes.
- Capture of finite emergency authority and authority that was indefinite from
  its creation have separate semantics. `CaptureEver` survives later turnover.
- Power transitions follow investment. A failed purge, failed retention, legal
  challenge or successful coup can replace at most one incumbent in a year.

## Caller-dependent risks requiring integration tests

1. Subtree money normalization. If physical gain scales with subtree mass while
   the local accounting fund also divides by depth, cash relative to fixed power
   and office utility grows with depth. Normalize to the same economic stake or
   disclose and test this depth-dependent preference closure.
2. Political action costs. If every level receives only 1/d of the administration
   budget, adding physical leaders does not automatically add aggregate cost.
   This is a fixed-total-budget structure experiment, not evidence that physical
   levels are free. Compare a cost-per-stage control if it affects the winner.
3. Parent rejection must cancel a child's speculative productive transitions and
   conditionally promised payments. The child's general political clock and power
   stage may still run, but approved-future branches cannot be committed as fact.
4. Parent-to-child compensation must debit and credit the same transfer once.
   Its recipient, timing and availability belong in conditional response/cache
   keys. Returned child compensation cannot create a second national cash inflow.
5. Cache validity requires every state/input dependency, including current physical
   values, near/behind flags, available funds, the bonus recipient and candidate
   action. A year-only or state-only key is insufficient when offers change.
6. Nonlinear physical continuation multiplied by subtree mass and mean child
   delivery is a valuation approximation. Recomputing representative partial
   deliveries is needed to measure its influence on actual regime comparisons.
7. All power costs across nodes must fit actual country consumption and must be
   deducted only once. Node-local affordability alone does not establish this.

The initial source used `mass + epsilon < coverage` to form a target-search
prefix. That stops on exact equality, whereas the supplied archive uses strictly
more than 50/80/90%. This minor shortlist convention was reported to the author
for correction; it must not be interpreted as removal of any tail ballots.

