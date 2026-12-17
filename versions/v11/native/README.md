# v11 native components

This module contains the one-level economic ledger, persistent political state,
bounded investment and power decisions, observation boundaries, exact small-game
primitives, and continuation diagnostics. The current CLI supports **component
audits**. It refuses scientific `run-batch`: production posterior filtering,
full political transition closure and the scientific gates remain open. The
annual component adapter composes the actual ordered stages with explicit,
detached value callbacks; a test callback cannot certify production readiness.

From this directory:

```bash
go test -v ./... -count=1
go build -trimpath -o /tmp/v11-native .
/tmp/v11-native capabilities
/tmp/v11-native audit-economy < ../inputs/economic-input.json
```

The audit prints conditional growth envelopes for the three approved discounts.
It keeps `g_finite_passed=false`: the cash/arrears lemma does not certify every
political transition or an accurate fitted continuation. The amended funding
test replays exactly the registered `c022/path2` support history; the original
pre-amendment failure remains an immutable evidence file. An optional fresh
output path supplied with `V11_DEBT_RECEIPT` retains the amended diagnostic,
including any later failure. This support check is not a D/T/H incidence study.

The [readiness report](../../../docs/v11-native-readiness.md) distinguishes
implemented components from unclosed gates. The approved [fiscal amendment](../../../docs/v11-step1-fiscal-amendment-20261214.md)
is enabled for domestic debt, with cash-limited levies, interest-bearing arrears,
and the unchanged arithmetic branch when neither intervention nor arrears exist.
Actual fiscal telemetry keeps initial and payment-time D/T/H classifications,
explicit failed/open paths, and255 fixed per-path numeric columns. The Python
request/result schema3 binds the same fiscal contract and checks denominators.

The same schema makes control-width evidence mandatory even with `trace=false`.
`control_telemetry.go` records the initial state and finalized endpoints0..60,
raw owner shares, political-holder and all-record HHI/effective width, starting
nominal width, initial/current D/T/H, and strict first passage below2. It retains
failed/open prefixes. This is passive observation: the PR17 width baseline's
zero control floor remains zero, no share is repaired or clipped, and a report
ending at60 does not make the game or its continuation end there. See the
[control-width report](../../../docs/v11-control-width-audit-20261214.md) and
[floor provenance](../../../docs/v11-control-floor-provenance-20261214.md).

The committed economic snapshot is the authoritative server-44 freeze. Its
receipt binds the physical source arrays and input SHA256; do not silently
regenerate it with a different floating-point library. The request transport
and immutable-resume machinery in `../engine.py` do not override these gates.
