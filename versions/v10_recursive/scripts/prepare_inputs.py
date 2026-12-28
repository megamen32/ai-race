#!/usr/bin/env python3
"""Freeze Stage F empirical inputs; standard library only, no fitting/simulation.

Source decimals remain byte-for-byte in inputs/source. Runtime quantities are
binary64 JSON numbers computed from Decimal source resources without flooring.
The legacy Rule/catalog definition is evaluated in an isolated AST containing
only those finite data definitions; no solver import or dependency is executed.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter
from dataclasses import asdict, dataclass
from decimal import Decimal, localcontext
import hashlib
from itertools import product
import json
import math
from pathlib import Path
import re
import shutil

COUNTRIES = ("USA", "CHN", "DEU", "JPN", "IND", "RUS")
COUNTS = dict(zip(COUNTRIES, (992, 539, 212, 44, 229, 149)))
EXPECTED_K50 = dict(zip(COUNTRIES, (40, 68, 32, 3, 25, 18)))
SUPPORT = (.3, .4, .5, .67, .8)
TRIGGERS = ("donor_largest", "near_threshold", "behind")
SOURCE_FILES = ("gdp_2024.json", "forbes_2026.json", "distribution_fits.json",
                "provenance.json", "README.md")
SCHEMA_VERSION = "stage-f-inputs-1.0"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value, *, compact=False):
    options = dict(ensure_ascii=False, allow_nan=False)
    options.update(dict(separators=(",", ":")) if compact else dict(indent=2))
    Path(path).write_text(json.dumps(value, **options) + "\n", encoding="utf-8")


def numeric(value):
    """Convert only numeric tokens in the fit data, preserving null and labels."""
    if isinstance(value, dict):
        return {k: numeric(v) for k, v in value.items()}
    if isinstance(value, list):
        return [numeric(v) for v in value]
    if isinstance(value, str) and re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", value):
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("nonfinite fit parameter")
        return result
    return value


def coverage_partition(values, total, threshold):
    cumulative = Decimal(0)
    count = 0
    for value in values:
        cumulative += value
        count += 1
        if cumulative > threshold * total:
            break
    if cumulative <= threshold * total:
        raise ValueError("coverage threshold cannot be attained")
    return dict(n_explicit=count, n_rest=len(values) - count,
                mass_explicit=float(cumulative / total),
                mass_rest=float((total - cumulative) / total),
                explicit_slice=[0, count], rest_slice=[count, len(values)])


DECIMAL_PI = Decimal("3.1415926535897932384626433832795028841971693993751058209749445923078164062862")


def decimal_normal_cdf(z):
    """Deterministic normal CDF for the finite quantile range used here.

    Integral of the normal density: Phi(z)-1/2 = phi(z) times
    [z+z^3/3+z^5/(3*5)+...]. Decimal exp/sqrt avoid host libm last-bit drift.
    """
    z2 = z*z
    term = total = z
    odd = 3
    while True:
        term *= z2/odd
        updated = total + term
        if updated == total:
            break
        total = updated
        odd += 2
        if odd > 2001:
            raise ValueError("normal CDF series did not converge")
    density = (-z2/2).exp()/(2*DECIMAL_PI).sqrt()
    return Decimal(".5") + density*total


def decimal_normal_ppf(p):
    """Safeguarded Newton inverse; all operations use fixed decimal precision."""
    if not 0 < p < 1:
        raise ValueError("normal quantile requires 0<p<1")
    if p == Decimal(".5"):
        return Decimal(0)
    if p > Decimal(".5"):
        return -decimal_normal_ppf(1-p)
    lo, hi = Decimal(-12), Decimal(0)
    z = -(-2*(2*p).ln()).sqrt()
    for _ in range(32):
        error = decimal_normal_cdf(z)-p
        if abs(error) < Decimal("1e-52"):
            return z
        if error < 0:
            lo = z
        else:
            hi = z
        density = (-z*z/2).exp()/(2*DECIMAL_PI).sqrt()
        candidate = z-error/density
        z = candidate if lo < candidate < hi else (lo+hi)/2
    raise ValueError("normal quantile did not converge at fixed precision")


def fitted_midquantiles(n, model, params):
    """Fixed decreasing resources at survival probabilities (rank-.5)/n.

    This is deterministic quantile matching of supplied fits, not refitting or
    new stochastic wealth at each depth/path. Truncated-lognormal a,b are the
    authoritative archived density coordinates; b=0 is their Pareto boundary.
    """
    output = []
    for rank in range(1, n+1):
        survival = (Decimal(rank)-Decimal(".5"))/n
        if model == "lognormal":
            sigma, loc, scale = map(Decimal, params)
            value = loc + scale*(-sigma*decimal_normal_ppf(survival)).exp()
        else:
            p = {key: None if value is None else Decimal(value) for key,value in params.items()}
            xmin = p["xmin"]
            if model == "pareto":
                value = xmin*(-survival.ln()/p["survival_beta"]).exp()
            elif model == "generalized_pareto":
                xi, scale = p["xi"], p["scale"]
                excess = -scale*survival.ln() if xi == 0 else scale*((-xi*survival.ln()).exp()-1)/xi
                value = xmin + excess
            elif model == "truncated_lognormal":
                a, b = p["a"], p["b"]
                if b == 0:
                    if a <= 0:
                        raise ValueError("improper truncated-lognormal Pareto boundary")
                    value = xmin*(-survival.ln()/a).exp()
                elif b > 0:
                    mu, sigma = -a/(2*b), 1/(2*b).sqrt()
                    zmin = (xmin.ln()-mu)/sigma
                    tail = decimal_normal_cdf(-zmin)
                    value = (mu-sigma*decimal_normal_ppf(survival*tail)).exp()
                else:
                    raise ValueError("negative archived truncated-lognormal b")
            else:
                raise ValueError(f"unsupported fixed-fit model {model}")
        if not value.is_finite() or value <= 0:
            raise ValueError("invalid fixed-fit midpoint resource")
        output.append(value)
    return output


def fixed_fit_weights(ranks, model, params, mass=1.):
    n = len(ranks)
    if sorted(ranks) != list(range(1, n+1)):
        raise ValueError("source ranks are not a complete fixed actor population")
    with localcontext() as ctx:
        ctx.prec = 60
        values = fitted_midquantiles(n, model, params)
        total = sum(values)
        mass = Decimal(str(mass))
        return [float(mass*values[rank-1]/total) for rank in ranks]


def prepare_empirical(gdp_source, forbes_source, fits_source, provenance):
    forbes = {}
    for iso in COUNTRIES:
        src = forbes_source["countries"][iso]
        rows = src["rows"]
        assert len(rows) == COUNTS[iso]
        assert [x["rank_in_country"] for x in rows] == list(range(1, len(rows) + 1))
        wealth = [Decimal(x["wealth_usd_billion"]) for x in rows]
        assert all(w > 0 for w in wealth)
        assert wealth == sorted(wealth, reverse=True)
        total = sum(wealth)
        q = [float(w / total) for w in wealth]
        coverage = {str(percent): coverage_partition(wealth, total, Decimal(percent) / 100)
                    for percent in (50, 80, 90)}
        assert coverage["50"]["n_explicit"] == EXPECTED_K50[iso]
        forbes[iso] = dict(
            n=len(rows), actor_ids=[f"{iso}:{rank:04d}" for rank in range(1, len(rows) + 1)],
            wealth=[float(w) for w in wealth], q=q, vote_q=list(q),
            total_wealth_usd_billion=float(total), exact_total_wealth_usd_billion=str(total),
            source_member=src["source_member"], coverage=coverage,
            min_q=min(q), max_q=max(q),
        )
        country_fits = {row["model"]: row for row in fits_source["forbes"]["countries"][iso]["fits"]}
        forbes[iso]["alternative_q"] = {
            name: fixed_fit_weights(list(range(1, len(rows)+1)), source_name, country_fits[source_name]["params"])
            for name,source_name in (("pareto", "pareto"), ("gpd", "generalized_pareto"), ("lognormal", "truncated_lognormal"))
        }

    gdp = {}
    for scenario in ("nominal", "ppp"):
        src = gdp_source["datasets"][f"world_{scenario}_2024"]
        rows = src["rows"]
        values = [Decimal(row["gdp"]) for row in rows]
        official = Decimal(src["denominators"]["official_world_total"])
        observed = sum(values)
        assert 0 < observed < official
        by_iso = {row["iso3"]: (row, value) for row, value in zip(rows, values)}
        assert len(by_iso) == len(rows)
        assert all(iso in by_iso for iso in COUNTRIES)
        rest_indices = [i for i, row in enumerate(rows) if row["iso3"] not in COUNTRIES]
        q = [float(value / official) for value in values]
        q_six = [float(by_iso[iso][1] / official) for iso in COUNTRIES]
        rest_q = [q[i] for i in rest_indices]
        missing_q = float((official - observed) / official)
        gdp[scenario] = dict(
            year=2024, units=src["resource_unit"], n_observed=len(rows),
            official_world_total=float(official), official_world_total_exact=str(official),
            observed_sum=float(observed), observed_sum_exact=str(observed),
            observed_sum_archived=src["denominators"]["observed_sum"],
            official_world_denominator_source=src["denominators"]["source_member"],
            source_member=src["source_member"],
            q_six=q_six, vote_q_six=list(q_six),
            gdp_six=[float(by_iso[iso][1]) for iso in COUNTRIES],
            rank_six=[by_iso[iso][0]["rank"] for iso in COUNTRIES],
            observed_q=float(observed / official),
            explicit_six_q=math.fsum(q_six),
            rest=dict(n=len(rest_indices), iso3=[rows[i]["iso3"] for i in rest_indices],
                      q=rest_q, vote_q=list(rest_q),
                      gdp=[float(values[i]) for i in rest_indices],
                      source_rank=[rows[i]["rank"] for i in rest_indices]),
            observed_rest_q=math.fsum(rest_q), missing_q=missing_q,
            missing_resource=float(official - observed),
            missing_resource_exact=str(official - observed),
            missing_component=dict(observed=False, political_weights_observed=False,
                                   individual_identities=None,
                                   model_treatment="must_be_declared_by_scenario",
                                   no_imputed_single_coordinated_voter=True),
            all_observed=dict(iso3=[row["iso3"] for row in rows], q=q, vote_q=list(q),
                              gdp=[float(value) for value in values]),
        )
        assert abs(math.fsum(q_six + rest_q + [missing_q]) - 1) < 2e-15
        lognormal = next(fit for fit in fits_source["gdp"]["datasets"][f"world_{scenario}_2024"] if fit["model"] == "lognormal")
        runtime_ranks = gdp[scenario]["rank_six"] + gdp[scenario]["rest"]["source_rank"]
        gdp[scenario]["alternative_q"] = {"lognormal": fixed_fit_weights(runtime_ranks, "lognormal", lognormal["params"], mass=observed/official)}

    nominal_set = set(gdp["nominal"]["all_observed"]["iso3"])
    ppp_set = set(gdp["ppp"]["all_observed"]["iso3"])
    fit_scenarios = dict(
        no_refitting_performed=True,
        empirical_main_run=True,
        synthetic_scope="sensitivity_only; fixed deterministic terminal resources, counts and totals; no new assets by depth or path",
        synthetic_generation=dict(
            method="decreasing midpoint quantiles at survival=(source_rank-.5)/N; original rank-to-actor assignment",
            numerical_method="60-digit decimal exp/ln/sqrt and safeguarded normal-CDF inversion; binary64 conversion after normalization",
            draws_per_path=0, refitting=False,
            gdp_model="lognormal", gdp_array_order="explicit country_order followed by gdp[scenario].rest.iso3",
            gdp_mass="sum observed GDP/official world total; missing_q remains unchanged and is excluded from alternative_q",
            wealth_models=dict(pareto="pareto", gpd="generalized_pareto", lognormal="truncated_lognormal"),
            wealth_array_order="unchanged Forbes source rank/actor_ids", wealth_mass="one within each country; total wealth unchanged",
            truncated_lognormal_coordinates="a,b define density of log wealth; mu=-a/(2*b), sigma=1/sqrt(2*b); b=0 uses Pareto beta=a",
            vote_weight_scope="alternative resource q may initialize a separate proxy vote scenario; no observed political-power claim",
        ),
        gdp=numeric(fits_source["gdp"]),
        forbes=numeric(fits_source["forbes"]),
        primary_gdp_family="lognormal",
        country_preferred={iso: forbes_source["countries"][iso]["source_summary"]["best_AICc"]
                           for iso in COUNTRIES},
        country_close_alternatives={iso: forbes_source["countries"][iso]["source_summary"]["competitive_models_delta_lt2"]
                                    for iso in COUNTRIES},
    )
    return dict(
        schema_version=SCHEMA_VERSION, country_order=list(COUNTRIES),
        total_forbes_actors=sum(COUNTS.values()),
        source_archive_sha256=provenance["archive"]["sha256"],
        proxy_scenario=dict(
            name="listed_wealth_proportional_resource_and_initial_voting_proxy",
            q="immutable terminal resource weight, exact source wealth / exact sum",
            vote_q="initial voting/control proxy equal to q; separately stored, not measured political power",
            leader_extra_owned_resource=0, leader_extra_votes=0,
            leader_assignment="scenario-defined office among actors; no empirical c_L=.3 assumption",
            minimum_share=0, source_rank_order_preserved=True,
            all_actors_retain_rights_at_all_coverages=True,
            coverage_definition="smallest source-ranked prefix strictly exceeding threshold",
            tail="individual actors retained; no common residual leader or coordinated ballot",
            depth="same terminal actors and q at every physical depth; grouping is a structural scenario",
            stock_flow="GDP flow and wealth stock are separate normalized indices, not additive accounts",
        ),
        forbes=forbes, gdp=gdp, fit_scenarios=fit_scenarios,
        coverage_comparison=dict(
            identical_explicit_countries=True, same_observed_country_set=False,
            common_observed_count=len(nominal_set & ppp_set),
            nominal_only=sorted(nominal_set - ppp_set),
            ppp_only=sorted(ppp_set - nominal_set),
            missing_treatment="official denominator retained; no cross-year filling or leader renormalization",
        ),
    )


def family(s, purge, r, te, se):
    if s >= .5 and not purge and r and te and not se:
        return "D"
    if s <= .5 and not r and not te:
        return "T"
    return "H"


def build_rules():
    ordinary = [(s, p, r, te, 0., 0, TRIGGERS[0]) for s, p, r, te in
                product(SUPPORT, (False, True), (0., .51, .67), (0, 4, 8, 12))]
    emergency = [(s, p, r, te, se, tau, trigger)
                 for s, p, r, te, se, tau, trigger in
                 product(SUPPORT, (False, True), (0., .51, .67), (0, 4, 8, 12),
                         (.3, .4), (0, 1, 2, 4, 8), TRIGGERS) if se < s]
    result = []
    for ident, (s, purge, r, te, se, tau, trigger) in enumerate(sorted(ordinary + emergency)):
        result.append(dict(id=ident, s=s, purge=purge, r=r, te=te, se=se, tau=tau,
                           trigger=trigger, family=family(s, purge, r, te, se)))
    assert len(result) == 2640
    assert Counter(row["family"] for row in result) == {"D": 18, "T": 96, "H": 2526}
    return result


def verify_reference_catalog(path, rows):
    """Execute only finite Rule/catalog definitions, never source module imports."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"), filename=str(path))
    selected = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in ("SUPPORT", "TRIGGERS") for t in node.targets):
            selected.append(node)
        elif isinstance(node, (ast.ClassDef, ast.FunctionDef)) and node.name in ("Rule", "catalog"):
            selected.append(node)
    assert len(selected) == 4
    namespace = dict(dataclass=dataclass, asdict=asdict, product=product)
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(path), "exec"), namespace)
    expected = [dict(id=i, **r.describe()) for i, r in enumerate(namespace["catalog"]())]
    assert rows == expected, "canonical rule IDs differ from original reference"


def config_literals(path):
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    config = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "Config")
    return {node.target.id: ast.literal_eval(node.value) for node in config.body
            if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None}


README = """# Stage F frozen inputs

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
"""


def prepare(args):
    out = args.output.resolve()
    snapshot = out / "source"
    snapshot.mkdir(parents=True, exist_ok=True)
    sources = args.source.resolve()
    for name in SOURCE_FILES:
        src, dest = sources / name, snapshot / name
        if src.resolve() != dest.resolve():
            shutil.copyfile(src, dest)
    references = {
        "reference_politics.py": args.reference_politics,
        "reference_physical_config.py": args.reference_physical_config,
        "reference_coalition_config.py": args.reference_coalition_config,
    }
    for name, src in references.items():
        dest = snapshot / name
        if Path(src).resolve() != dest.resolve():
            shutil.copyfile(src, dest)
    handoff = args.handoff
    if handoff is None and (sources / "authorized_handoff.md").is_file():
        handoff = sources / "authorized_handoff.md"
    if handoff is not None:
        if handoff.resolve() != (snapshot / "authorized_handoff.md").resolve():
            shutil.copyfile(handoff, snapshot / "authorized_handoff.md")
    provenance = read_json(snapshot / "provenance.json")
    expected_hashes = {x["filename"]: x["sha256"] for x in provenance["prepared_artifacts"]}
    for name, digest in expected_hashes.items():
        assert sha(snapshot / name) == digest, f"prepared source changed: {name}"
    if args.archive is not None:
        assert sha(args.archive) == provenance["archive"]["sha256"], "source ZIP hash differs"
    with localcontext() as ctx:
        ctx.prec = 60
        empirical = prepare_empirical(read_json(snapshot / "gdp_2024.json"),
                                      read_json(snapshot / "forbes_2026.json"),
                                      read_json(snapshot / "distribution_fits.json"), provenance)
    write_json(out / "empirical.json", empirical, compact=True)
    rules = build_rules()
    verify_reference_catalog(snapshot / "reference_politics.py", rules)
    write_json(out / "rules.json", rules, compact=True)
    previous_config = config_literals(snapshot / "reference_physical_config.py")
    previous_config.update(config_literals(snapshot / "reference_coalition_config.py"))
    transfer_ids = {"D": 563, "T": 0, "H": 75}
    protocol = dict(
        schema_version=SCHEMA_VERSION,
        catalog=dict(count=len(rules), counts=dict(Counter(row["family"] for row in rules)),
                     sorted_fields=["s", "purge", "r", "te", "se", "tau", "trigger"],
                     trigger_vector_order=list(TRIGGERS), reference_full_equality=True,
                     tau_zero="indefinite when se>0; inactive when se=0",
                     classification_scope="operational model rules, not civil rights or freedoms"),
        transfer=dict(experiment="portability of previous GDP-selected rules",
                      objective="gdp", rule_ids=transfer_ids,
                      rules={key: rules[ident] for key, ident in transfer_ids.items()},
                      prior_config_literals=previous_config,
                      prior_study_baseline_override=dict(symmetric_countries=True),
                      scope="parameters only; new empirical actor populations and no .1 floor"),
        normalization=dict(empirical_resources="continuous source proportions",
                           control_floor=0, leader_added_resource=0,
                           leader_added_vote_weight=0, political_discretization="separate runtime approximation",
                           prior_positive_lattice_counts=dict(four_actors=84, six_actors=126),
                           prior_continuous_floor=.1,
                           legacy_floor_compatible_with_2165_actors=False),
        search_requirements=dict(method="heuristic unless runtime proves full enumeration",
                                 must_record=["candidate_rule_ids_by_class", "evaluated_count_by_class",
                                              "catalog_fraction_by_class", "search_paths", "validation_paths",
                                              "final_paths", "search_seed", "validation_seed", "final_seed",
                                              "elapsed_seconds", "peak_memory_bytes", "approximation_error"],
                                 disjoint_search_validation_final=True, common_random_numbers=True,
                                 full_catalog_does_not_prove_expected_value_optimality=True),
        structural_requirements=dict(physical_depths=[1, 2, 3, 4], explicit_coverages=[.5, .8, .9],
                                     grouping_controls=["interest", "random", "mixed"],
                                     fixed_terminal_actors_and_resources=True,
                                     computational_blocks_have_no_political_offices=True,
                                     homogeneous_and_all_mixed_class_sequences_up_to_depth=3,
                                     missing_world_weight_treatment="runtime declared, not observed"),
        fitted_resource_sensitivities=dict(gdp=["empirical", "lognormal"], wealth=["empirical", "pareto", "gpd", "lognormal"],
                                          fixed_midquantiles=True, constant_actor_count=True, preserve_total_mass=True,
                                          no_per_path_or_per_depth_draws=True),
        no_source_fits_refitted=True, no_prior_stage_simulations_executed=True,
    )
    write_json(out / "protocol.json", protocol)
    (out / "README.md").write_text(README, encoding="utf-8")
    managed = [out / name for name in ("empirical.json", "rules.json", "protocol.json", "README.md")]
    managed.extend(snapshot / name for name in (*SOURCE_FILES, *references))
    if (snapshot / "authorized_handoff.md").is_file():
        managed.append(snapshot / "authorized_handoff.md")
    files = sorted(managed)
    manifest = dict(schema_version=SCHEMA_VERSION, source_archive=provenance["archive"],
                    scope="converter-managed frozen files; extra runtime inputs require separate run-manifest hashes",
                    files={str(p.relative_to(out)): dict(bytes=p.stat().st_size, sha256=sha(p)) for p in files},
                    preparation_script_sha256=sha(__file__),
                    runtime_numeric_format="JSON finite numbers; binary64 shares",
                    source_numeric_format="original decimal strings unchanged",
                    no_timestamp_in_deterministic_artifacts=True)
    write_json(out / "manifest.json", manifest)
    print(json.dumps(dict(output=str(out), actors=empirical["total_forbes_actors"],
                          rules=len(rules), class_counts=protocol["catalog"]["counts"],
                          compact_empirical_bytes=(out / "empirical.json").stat().st_size,
                          source_sha256=provenance["archive"]["sha256"])))


def main():
    root = Path(__file__).resolve().parents[1]
    source = root / "inputs" / "source"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=source)
    parser.add_argument("--output", type=Path, default=root / "inputs")
    parser.add_argument("--reference-politics", type=Path, default=source / "reference_politics.py")
    parser.add_argument("--reference-physical-config", type=Path, default=source / "reference_physical_config.py")
    parser.add_argument("--reference-coalition-config", type=Path, default=source / "reference_coalition_config.py")
    parser.add_argument("--handoff", type=Path)
    parser.add_argument("--archive", type=Path)
    prepare(parser.parse_args())


if __name__ == "__main__":
    main()
