# v11 native components

This module contains the one-level economic ledger, persistent political state,
bounded investment and power decisions, observation boundaries, exact small-game
primitives, and continuation diagnostics. The current CLI supports **component
audits**. It refuses scientific `run-batch`: production posterior filtering,
annual solver integration and the scientific gates remain open.

From this directory:

```bash
go test -v ./... -count=1
go build -trimpath -o /tmp/v11-native .
/tmp/v11-native capabilities
/tmp/v11-native audit-economy < ../inputs/economic-input.json
```

The audit prints conditional growth envelopes for the three approved discounts.
It keeps `g_finite_passed=false`; a bound on funded paths does not define an
unfunded transition. `TestReachableProjectEnvelopeDeficit` replays exactly the
registered `c022/path2` support witness by default. It expects the existing
funding error, not a completed scientific path. An optional fresh output path
can be supplied with `V11_DEBT_RECEIPT` to retain the complete witness.

The [readiness report](../../../docs/v11-native-readiness.md) distinguishes
implemented components from unclosed gates. The [funding decision](../../../docs/v11-project-funding-decision.md)
is a proposed common economic rule, currently **not enabled**.

The committed economic snapshot is the authoritative server-44 freeze. Its
receipt binds the physical source arrays and input SHA256; do not silently
regenerate it with a different floating-point library. The request transport
and immutable-resume machinery in `../engine.py` do not override these gates.
