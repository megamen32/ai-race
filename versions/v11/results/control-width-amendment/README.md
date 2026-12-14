# Observed effective control width

Descriptive observed control endpoints; no optimizing-policy, regime-superiority, H3 or H6 confirmation claim.

## Coverage

| Classification | Regime | Country-paths | Endpoints | Status |
|---|---|---:|---:|---|
| initial | D | 0 | 0 | not_observed |
| initial | T | 3 | 183 | observed |
| initial | H | 0 | 0 | not_observed |
| current | D | 0 | 0 | not_observed |
| current | T | 3 | 183 | observed |
| current | H | 0 | 0 | not_observed |

Country indices follow the frozen economic order: 0 = USA, 1 = CHN, 2 = RUS.

## First passage: political holders

| Case / world / path | Country | Initial regime | Initial n | Initial effective width | First <2 | Last observed t | Last width | Event |
|---|---:|---|---:|---:|---:|---:|---:|---|
| funding-domain-c022/c022/2 | 0 | T | 4 | 4 | 9 | 60 | 1.000001314 | observed_crossing |
| funding-domain-c022/c022/2 | 1 | T | 4 | 4 | 9 | 60 | 1 | observed_crossing |
| funding-domain-c022/c022/2 | 2 | T | 4 | 4 | 9 | 60 | 1.003236082 | observed_crossing |

## Interpretation

Political shares are normalized within political holders, including the incumbent. The all-owner-record companion includes one grouped nonvoting residual and is not a count of persons inside that group.

t=0 is the initial state; t=1..60 are states after full annual finalization. A value already below two at t=0 is not an endogenous collapse.

Strict effective width <2 is evaluated from exact rationals of stored binary64 controls, not rounded displayed widths. Recovery remains visible.

H6 compares assigned initial n. Realized width is an endogenous outcome and mechanism diagnostic; do not filter, stratify or reselect primary H6 paths by realized width. Collapse is relevant to H3 but does not independently establish its full causal mechanism.

The current initializer fixes the leader at 1/4 and splits 3/4 equally among the other n−1 political holders, with zero nonvoting residual. In exact arithmetic this gives initial effective width 16(n−1)/(n+8). Thus nominal n=2 starts at 1.6, already below two; nominal n=20 starts at 76/7 ≈10.857. These are initialization identities, not H6 results. The actual recorded binary64 controls remain the source of each reported value.

## Files

- `annual.csv`: every observed path/country/year, both populations.
- `annual-by-regime.csv`: observed paths grouped separately by initial/current D/T/H, country, initial n, case, world and year. Means average individual effective widths; they are not the reciprocal of pooled mean HHI.
- `owner-shares.csv`: persistent owner/person identities and unmodified raw controls at every observed endpoint.
- `first-passage.csv`: strict first passage, initial-below status, recovery and censoring.
- `report.json`: full evidence, source hashes and definitions.

## Telemetry-only replay parity

Compared 77976 retained leaves; differences: 0. Bitwise equality: True.
