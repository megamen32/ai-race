# Explicit continuation of inherited economic schedules

The stored 512 supply/grid rows and 513 growth rows are an immutable prefix, not an economic terminal date. `BindInheritedEconomicSchedules` validates them against the existing v7/v10 laws, preserves their binary64 values, and explicitly binds later global years to supply `6 exp(.06t)`, exogenous output growth `exp(.01t)`, and grid capacity `.025 power exp(.02t)/8.76`. A finite fixture without this binding still rejects missing years. Overflow is an explicit numerical error; neither a shorter horizon nor a protected minimum control share is inserted.

All inherited fixed-action bit fixtures and the full native suite passed after the change. The original frozen files and hashes are unchanged. The executor now accepts the same schedule contract in actual and subjective annual transitions.

The conditional utility-growth certificate gives a conservative absolute tail omission error below 0.005 at global year 304 for beta=.9, 1222 for beta=.97, and 8915 for beta=.995, valued from year zero. From decision year 60 the corresponding cutoffs are 370,1287,8979. The clock and discount are not reset at a continuation branch. These are loose upper bounds, not optimal foresight horizons or forecasts of the economy.

No zero terminal payoff at year60 is used. This supplies a reproducible truncation-error bound conditional on the existing envelope assumptions; it does not supply a continuation estimate. Complete political transition-domain closure and conditional private-value calibration remain required. Consequently `g_finite_passed` and `scientific_run_available` remain false in this component audit.

Evidence: [audit](../versions/v11/results/scheduled-tail/scheduled-tail-audit.json), [verification](../versions/v11/results/scheduled-tail/verification.json), [full tests](../versions/v11/results/scheduled-tail/native-tests.jsonl.gz).
