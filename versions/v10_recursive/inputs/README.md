# Stage F frozen inputs

`empirical.json` is the compact numerical runtime input. `country_order` is USA,
CHN, DEU, JPN, IND, RUS in both GDP scenarios. `forbes[ISO].q` and `vote_q` contain
all 2165 entries with continuous positive weights; a coverage partition is only
a prefix boundary and never removes a voter. Actor IDs are country/rank IDs,
without names. `wealth` is in USD billions. `q` is immutable physical resource;
`vote_q` is an explicit initial political-weight scenario, not measured power.

`gdp[scenario].q_six`, all `rest.q`, and `missing_q` sum to one relative to the
official world total. Every observed residual economy is retained individually.
The missing component has no observed identities or political weights. A runtime
must declare how it represents that component; this input never makes it one
coordinated residual voter. Nominal has 200 observed economies, PPP has 195; the
five nominal-only IDs are recorded explicitly. GDP and wealth are separate
normalized resource indices, not an accounting identity.

All source decimal tokens, archived cumulative shares, metadata, fit parameters,
and source hashes are retained unchanged under `source/`. Numeric q is computed
from exact Decimal resource sums; source floating accumulation artifacts are not
used to discard or inflate actors. No refit or A-E simulation is performed.
`fit_scenarios` retains every archived fit, units, support and parameterization.
`alternative_q` supplies fitted-law sensitivities as fixed midpoint quantiles,
rank-matched to the original actors. GDP `alternative_q.lognormal` is ordered as
the explicit six followed by `rest.iso3`, excludes missing actors, and preserves
the original observed mass. Forbes `alternative_q.pareto`, `.gpd`, and
`.lognormal` each contain every original actor and sum to one within the country.
The latter is the archived truncated-lognormal a,b law; Japan's b=0 boundary is
exactly Pareto with beta=a. Source parameters remain unchanged. No draw or refit
occurs per path or depth. These laws change the resource scenario, not the actor
population or total resource; coverage partitions above describe empirical q.

`rules.json` is the sorted legacy catalogue: 2640 rows with original IDs,
D=18/T=96/H=2526. `protocol.json` records GDP-transfer IDs D563/T0/H75, the prior
configuration read as AST literals, no .1 share floor in F, and required runtime
search-budget fields. These transferred rules are prior GDP selections only;
the new study must record separate searches by objective/class/structure.
`manifest.json` hashes all frozen files and the preparation script.

Rebuild from the frozen source snapshots:

```bash
python scripts/prepare_inputs.py
python -m unittest discover -s tests -p 'test_inputs.py' -v
```

Rules are verified against the isolated original Rule/catalog definitions.
No original solver modules or dependencies are imported. The original catalogue
sets tau=0 to indefinite emergency duration when se>0; when se=0, tau=0 is an
inactive canonical coordinate. D/T/H are model classifications and do not
measure civil rights or political freedoms.
