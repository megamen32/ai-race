# Stage F resource inputs

This package prepares the supplied GDP/Forbes archive for the recursive AI Race
model. It does not execute the source analysis scripts, refit distributions,
simulate a regime, or calibrate political behavior.

## Files and schema

All decimal quantities are **JSON strings** so the original decimal tokens are
preserved. Counts/ranks are integers; unavailable fit parameters are `null`.
Read a decimal string with `Decimal(value)` for exact audit work or `float(value)`
when loading a numerical model. Source floating-point accumulation artifacts,
including cumulative shares slightly above/below one, are retained.

| File | Main keys and meaning |
| --- | --- |
| `gdp_2024.json` | `datasets.world_nominal_2024` and `datasets.world_ppp_2024`: `denominators`, `coverage`, `source_summary`, and complete `rows`. Row fields: `rank`, `country_name`, `iso3`, `gdp`, `share_observed_sum`, `cumulative_share_observed_sum`, `share_official_world`, `cumulative_share_official_world`. |
| `forbes_2026.json` | `countries.{USA,CHN,DEU,IND,RUS,JPN}`: original country label, source member, count, source summary without personal names, and complete `rows`. Row fields: `rank_in_country`, `wealth_usd_billion`, `share_in_country`, `cumulative_share`. Each row inherits its country's identity. |
| `distribution_fits.json` | `gdp.datasets` and `forbes.countries` retain all 14 GDP and 42 national Forbes fit rows, not just winners. `params`, likelihood, AIC/AICc, KS statistic, differences and boundary flags are copied; parameter conventions are included. |
| `provenance.json` | Original ZIP name/hash, every original member name/byte size/SHA-256, source metadata, source runtime, inclusion rules, limitations, and integrity checks. Hashes refer to original bytes, including files intentionally not copied here. |
| `prepare_stage_f_inputs.py` | Standard-library-only extraction and integrity checks. |

## Exact selection and transformations

1. GDP: retain **all 200 nominal and 195 PPP economies for 2024** from
   `gdp_results/world_{nominal,ppp}_2024_ranked.csv`, in their supplied order.
   No imputation, top-half truncation, cross-year filling, or rescaling is applied.
   Source eligibility is positive, nonmissing WDI observations for nonaggregate
   economies; regions classified as `NA` are excluded. Countries and separately
   reported economies are both included. Nominal units are current USD; PPP units
   are current international dollars, not inflation-adjusted growth.
2. `share_observed_sum` and its cumulative field are copied verbatim from the
   ranked CSV. The archived observed-sum denominators are **110620750372595.44**
   (nominal) and **196694421769348.66** (PPP). Official-world denominators, from
   `world_denominators.json`, are **111669432109121** and **199814055759344**.
   `share_official_world = gdp / official_world_total`; its cumulative field uses
   cumulative source GDP values. Only these extra shares and integrity/coverage
   ratios are calculated, using Decimal precision 50, round-to-nearest/even.
   Source observed sums differ from exact sums of CSV decimal tokens by tiny
   floating-point amounts; both sums and their differences are recorded.
3. Forbes: retain every ranked entry for the six specified citizenship groups:
   USA 992, China 539, Germany 212, India 229, Russia 149, Japan 44 (**2165 total**).
   Values and shares are copied without recomputation. No record is removed at
   50%, 80%, or 90%. The archive sorted by descending wealth, then ascending name
   for ties; its rank order is preserved without retaining names. Personal names,
   URI, residence, source of wealth, global position, and family flags are omitted.
   The publisher's person-or-family observation unit remains unchanged.
4. Preserve every already-fitted model for these datasets. GDP fit input was
   `x = GDP / arithmetic_mean(GDP)`; its parameters are dimensionless SciPy
   positional parameters. Forbes fits use wealth `w` in **USD billions**, with
   common support `w >= 1`. GP describes excess `w-1`, not excess rank. GDP's
   `pareto_zipf_b1` and Forbes's `pareto_zipf_beta1` are continuous Pareto cases,
   not the deterministic rank sequence `1/r`.
5. GDP 2023/2025, Forbes 2025, and worldwide Forbes rows/fits are outside this
   Stage F 2024/2026 package. They remain in the original ZIP and its hash
   inventory. Figures, source biographies, and redundant raw-data copies are
   omitted. The six-country crosswalk is explicit; Forbes `Russia` maps to WDI
   ISO3 `RUS` / `Russian Federation`.

## Provenance and limits

WDI was updated **2026-11-11** and retrieved **2026-12-13**. Forbes is the annual
2026 endpoint retrieved **2026-12-13**, with wealth valued **2026-03-01** and initial
publication **2026-03-10**. Its 3428-world-entry vintage totals USD 20050.3 billion.
Citizenship metadata can change after publication: this snapshot contains 992 US
and 149 Russian entries, compared with initial publication counts 989 and 147.
China and Hong Kong are separate categories. Do not mix citizenship and residence.

Forbes shares describe listed billionaire wealth, **not all household wealth,
national resources, corporate control, or political power**. Some entries include
family assets. GDP is a flow; wealth is a stock. Their normalized shares can be
combined only as an explicit model index, not a national-accounts identity. These
data do not estimate W, sabotage, entrenchment, leader preferences, coup risks, or
regime performance. AICc rankings are descriptive comparisons, not causal laws;
close alternatives are retained. Japan includes boundary fits with null mu/sigma.

Missing source data: raw `forbes_2026.json` is named and hashed in the supplied
metadata but is **absent from the ZIP** (as is raw Forbes 2025 JSON); cleaned CSVs
are present. GDP coverage is incomplete, including Taiwan and other missing
economies. The package records official-world uncovered mass and cross-series
coverage differences; it does not invent players for that mass. Data on resources
actually controlled, budgets/investment programs, empirical execution W, and
organization/group distributions below the Forbes level are not supplied.

## Choices left to the model

Choose the GDP denominator and treatment of unobserved world mass explicitly;
do not silently renormalize an official-world share vector. Retain all resource
tails even if only the smallest prefix exceeding 50% becomes strategic children.
The source threshold is **strictly greater than** 50%. Decide tie treatment,
block composition/order, leader-control allocation, and how synthetic child counts
and normalized sizes are chosen below the observed levels. Choosing a synthetic
family, especially among near-tied fits, is a scenario choice. Reusing the Forbes
fit below its observed wealth cutoff is an unvalidated extrapolation. This package
chooses none of those political/tree assumptions.

Recreate locally (no network or third-party Python packages):

```bash
python prepare_stage_f_inputs.py /path/to/gdp_forbes_analysis_2026-12-13.zip --output /path/to/stage_f_inputs
```
