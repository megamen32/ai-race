"""Independent, passive validation and reporting of realized control widths.

This module never changes a control share, chooses an action, or fills a missing
endpoint. It measures the exact rational values of the recorded binary64 shares
and rounds each displayed statistic once. In particular, a displayed width of
2 can have an exact value just below 2; the exact ``below_two`` flag is retained.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from fractions import Fraction
import math
import struct

CONTROL_WIDTH_CONTRACT = "ai-race-v11-control-width/1"
CONTROL_PATH_SCHEMA = "ai-race-v11-control-path/1"
CONTROL_REPORT_SCHEMA = "ai-race-v11-control-report/1"
FAMILIES = ("D", "T", "H")
POPULATIONS = ("political_holders", "all_owner_records")
UINT64_MAX = 2**64-1


def _uint64(value, label):
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal():
        raise ValueError(f"{label} must be a canonical uint64 string")
    number = int(value)
    if number > UINT64_MAX or str(number) != value:
        raise ValueError(f"{label} must be a canonical uint64 string")
    return value


def _int(value, label, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} is outside its integer range")
    return value


def _text(value, label):
    if (not isinstance(value, str) or not value.strip() or len(value.encode("utf-8")) > 256 or
            any(ord(c) < 32 for c in value)):
        raise ValueError(f"{label} must be explicit printable text")
    return value


def _fraction(value, label):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f"{label} must be a finite share in [0,1]")
    return Fraction.from_float(float(value))


def _extended_fraction(value, extended, label):
    projection = _fraction(value, label)
    if extended is None:
        return projection
    if not isinstance(extended, dict) or set(extended) != {"Mantissa", "Exponent"}:
        raise ValueError(f"{label} has an invalid extended representation")
    mantissa, exponent = extended["Mantissa"], extended["Exponent"]
    _int(exponent, label+" exponent", -10_000_000, 10_000_000)
    if type(mantissa) not in (int, float) or not math.isfinite(mantissa):
        raise ValueError(f"{label} has a nonfinite extended significand")
    if not (mantissa == 0 and exponent == 0) and not .5 <= mantissa < 1:
        raise ValueError(f"{label} has a noncanonical extended significand")
    exact = Fraction.from_float(float(mantissa))
    exact = exact * (1 << exponent) if exponent >= 0 else exact / (1 << -exponent)
    if not 0 <= exact <= 1 or not _same_float(value, float(exact)):
        raise ValueError(f"{label} projection differs from its extended value")
    return exact


def _owner_fraction(owner):
    return _extended_fraction(owner.get("control"), owner.get("extended_control"), "owner control")


def _same_float(actual, expected):
    return (type(actual) in (int, float) and math.isfinite(actual) and
            struct.pack(">d", float(actual)) == struct.pack(">d", expected))


def measure_concentration(owners, population):
    """Return 1/HHI for a named, explicitly normalized population.

    ``all_owner_records`` includes the single grouped nonvoting residual. It is
    a ledger diagnostic, never a count of the unknown persons inside that group.
    Political holders, including the leader and zero-share holders, are the
    population corresponding to nominal n in H6.
    """
    if population not in POPULATIONS or not isinstance(owners, list) or not owners:
        raise ValueError("a named nonempty concentration population is required")
    fractions = []
    seen, seen_persons = set(), set()
    for owner in owners:
        if not isinstance(owner, dict):
            raise ValueError("control owner must be an object")
        key = _uint64(owner.get("owner_id"), "owner_id")
        person = _uint64(owner.get("person_id"), "person_id")
        if key == "0" or person == "0" or key in seen or person in seen_persons:
            raise ValueError("control owner/person identities must be nonzero and unique")
        seen.add(key)
        seen_persons.add(person)
        if type(owner.get("political")) is not bool:
            raise ValueError("political membership must be boolean")
        value = _owner_fraction(owner)
        if population == "all_owner_records" or owner["political"]:
            fractions.append(value)
    mass = sum(fractions, Fraction())
    if not fractions or mass <= 0:
        raise ValueError("concentration has no positive control mass")
    squares = sum((x*x for x in fractions), Fraction())
    squared_mass = mass*mass
    return dict(population=population, holder_count=len(fractions),
                positive_holders=sum(x > 0 for x in fractions),
                total_control=float(mass), hhi=float(squares/squared_mass),
                effective_width=float(squared_mass/squares),
                below_two=2*squares > squared_mass,
                minimum_share=float(min(fractions)/mass),
                maximum_share=float(max(fractions)/mass))


def _check_concentration(given, expected):
    if not isinstance(given, dict) or set(given) != set(expected):
        raise ValueError("concentration fields differ from the contract")
    for key, value in expected.items():
        observed = given[key]
        if type(value) is float:
            matches = _same_float(observed, value)
        else:
            matches = type(observed) is type(value) and observed == value
        if not matches:
            raise ValueError(f"concentration {key} does not match recorded shares")


def validate_control_path(path):
    """Validate and detach a native path without changing any recorded value.

    Complete paths require every finalized endpoint t=0,...,60 in all three
    countries. Failed/open paths retain the observed prefix and its status.
    A caller requiring a successful scientific path must additionally require
    ``status == 'complete'`` and the independent scientific readiness gates.
    """
    if not isinstance(path, dict):
        raise ValueError("control path must be an object")
    if (path.get("schema") != CONTROL_PATH_SCHEMA or
            path.get("contract") != CONTROL_WIDTH_CONTRACT):
        raise ValueError("unsupported control path schema or contract")
    for name in ("case_id", "world_id", "namespace"):
        _text(path.get(name), name)
    if "/planning/" in "/"+path["namespace"]+"/":
        raise ValueError("planning paths cannot be reported as actual control evidence")
    _uint64(path.get("path_id"), "path_id")
    families = path.get("initial_families")
    widths = path.get("initial_nominal_widths")
    if not isinstance(families, list) or len(families) != 3 or any(f not in FAMILIES for f in families):
        raise ValueError("three initial D/T/H families are required")
    if not isinstance(widths, list) or len(widths) != 3:
        raise ValueError("three nominal initial widths are required")
    for number in widths:
        _int(number, "initial nominal width", 1, 20)
    status = path.get("status")
    if status not in ("open", "failed", "complete"):
        raise ValueError("unknown control path status")
    failure = path.get("failure", "")
    if not isinstance(failure, str):
        raise ValueError("failure explanation must be a string")
    if status == "failed":
        if not failure.strip():
            raise ValueError("failed control path needs its failure explanation")
    elif failure:
        raise ValueError("nonfailed control path has a hidden failure")
    records = path.get("records")
    if not isinstance(records, list) or not 3 <= len(records) <= 183 or len(records) % 3:
        raise ValueError("control snapshots require atomic three-country endpoint batches")
    next_year = [0, 0, 0]
    identities = [None, None, None]
    for position, record in enumerate(records):
        if not isinstance(record, dict):
            raise ValueError("control snapshot must be an object")
        country = _int(record.get("country"), "country", 0, 2)
        year = _int(record.get("year"), "year", 0, 60)
        if year != next_year[country] or year != position//3 or country != position % 3:
            raise ValueError("duplicate, missing or unordered control endpoint")
        if record.get("current_family") not in FAMILIES:
            raise ValueError("snapshot current family must be D/T/H")
        if year == 0 and record["current_family"] != families[country]:
            raise ValueError("initial family differs from actual initial rule")
        if record.get("nominal_width") != widths[country] or type(record.get("nominal_width")) is not int:
            raise ValueError("nominal width changed within an assigned path")
        values = record.get("owners")
        political = measure_concentration(values, "political_holders")
        all_records = measure_concentration(values, "all_owner_records")
        if political["holder_count"] != widths[country]:
            raise ValueError("nominal width differs from political owner identities")
        if len(values) != widths[country]+1 or values[-1]["political"]:
            raise ValueError("exactly one final nonvoting residual record is required")
        if any(not x["political"] for x in values[:-1]):
            raise ValueError("only the last control record may be nonvoting")
        if abs(all_records["total_control"]-1) > 1e-12:
            raise ValueError("recorded total control is not conserved")
        identity = [(x["owner_id"], x["political"]) for x in values]
        if identities[country] is not None and identities[country] != identity:
            raise ValueError("persistent owner identity or political membership changed")
        identities[country] = identity
        leader = _uint64(record.get("leader_owner_id"), "leader owner")
        by_id = {x["owner_id"]: x for x in values}
        if leader not in by_id or not by_id[leader]["political"] or _owner_fraction(by_id[leader]) <= 0:
            raise ValueError("leader must be a positive persistent political owner")
        leader_value = _extended_fraction(record.get("leader_control"),
                                          record.get("extended_leader_control"), "leader control")
        if leader_value != _owner_fraction(by_id[leader]):
            raise ValueError("leader control differs from owner ledger")
        _check_concentration(record.get("political"), political)
        _check_concentration(record.get("all_records"), all_records)
        next_year[country] += 1
    if status == "complete" and next_year != [61, 61, 61]:
        raise ValueError("complete control path requires all 61 endpoints in every country")
    if next_year == [0, 0, 0]:
        raise ValueError("control path is missing its initial observations")
    return deepcopy(path)


def _identity(path):
    return {key: path[key] for key in ("case_id", "world_id", "namespace", "path_id")}


def _path_key(path):
    return tuple(path[k] for k in ("case_id", "world_id", "namespace", "path_id"))


def summarize_control_path(path, *, validated=False):
    if not validated:
        path = validate_control_path(path)
    result = []
    for country in range(3):
        records = [r for r in path["records"] if r["country"] == country]
        for field in ("political", "all_records"):
            population = "political_holders" if field == "political" else "all_owner_records"
            first = next((r for r in records if r[field]["below_two"]), None)
            initial = records[0] if records else None
            last = records[-1] if records else None
            if first is not None:
                event = "initially_below_two" if first["year"] == 0 else "observed_crossing"
            else:
                event = "not_observed_by_horizon" if path["status"] == "complete" else "not_observed_in_partial_path"
            row = dict(_identity(path), country=country, population=population,
                       path_status=path["status"], initial_family=path["initial_families"][country],
                       initial_nominal_width=path["initial_nominal_widths"][country],
                       initial_effective_width=initial[field]["effective_width"] if initial else None,
                       last_effective_width=last[field]["effective_width"] if last else None,
                       last_observed_year=last["year"] if last else None,
                       observed_endpoints=len(records), event=event,
                       first_below_two_year=first["year"] if first else None,
                       family_at_first_below_two=first["current_family"] if first else None,
                       first_strict_crossing_after_baseline=first["year"] if first and first["year"] > 0 else None,
                       right_censored=first is None,
                       censoring_reason=("horizon_end" if path["status"] == "complete" else path["status"])
                                        if first is None else None,
                       below_two_observed_endpoints=sum(r[field]["below_two"] for r in records),
                       recovered_after_first=bool(first and any(r["year"] > first["year"] and not r[field]["below_two"] for r in records)))
            result.append(row)
    return result


def aggregate_control_paths(paths):
    validated = []
    seen = set()
    for original in paths:
        path = validate_control_path(original)
        key = _path_key(path)
        if key in seen:
            raise ValueError("duplicate control path; a resumed receipt must not be counted twice")
        seen.add(key)
        validated.append(path)
    annual, raw, passage = [], [], []
    groups = defaultdict(list)
    coverage = {(classification, family): {"observations": 0, "paths": set()}
                for classification in ("initial", "current") for family in FAMILIES}
    for path in validated:
        passage.extend(summarize_control_path(path, validated=True))
        for record in path["records"]:
            country = record["country"]
            common = dict(_identity(path), path_status=path["status"], country=country,
                          year=record["year"], initial_family=path["initial_families"][country],
                          current_family=record["current_family"],
                          initial_nominal_width=path["initial_nominal_widths"][country])
            for field in ("political", "all_records"):
                concentration = record[field]
                annual.append(dict(common, **concentration,
                                   leader_owner_id=record["leader_owner_id"],
                                   leader_control=record["leader_control"]))
                for classification in ("initial", "current"):
                    family = common[classification+"_family"]
                    for row_family in FAMILIES:
                        key = (path["case_id"], path["world_id"], path["namespace"], country,
                               common["initial_nominal_width"], classification, row_family,
                               record["year"], concentration["population"])
                        if row_family == family:
                            groups[key].append((path, concentration))
                        else:
                            groups[key]  # Explicit empty regime rows have null, not zero, widths.
            for classification in ("initial", "current"):
                entry = coverage[classification, common[classification+"_family"]]
                entry["observations"] += 1
                entry["paths"].add(_path_key(path)+(country,))
            political_mass = sum((_owner_fraction(x) for x in record["owners"] if x["political"]), Fraction())
            total_mass = sum((_owner_fraction(x) for x in record["owners"]), Fraction())
            for owner in record["owners"]:
                value = _owner_fraction(owner)
                raw.append(dict(common, **owner,
                                normalized_political_share=float(value/political_mass) if owner["political"] else None,
                                normalized_all_record_share=float(value/total_mass)))
                if owner.get("extended_control") is not None:
                    raw[-1]["control_mantissa"] = owner["extended_control"]["Mantissa"]
                    raw[-1]["control_exponent"] = owner["extended_control"]["Exponent"]
    grouped = []
    for key, values in sorted(groups.items()):
        case, world, namespace, country, nominal, classification, family, year, population = key
        count = len(values)
        widths = [v[1]["effective_width"] for v in values]
        hhis = [v[1]["hhi"] for v in values]
        below = sum(v[1]["below_two"] for v in values)
        grouped.append(dict(case_id=case, world_id=world, namespace=namespace,
                            country=country, initial_nominal_width=nominal,
                            classification=classification, family=family, year=year,
                            population=population, observed_country_paths=count,
                            completed_path_observations=sum(v[0]["status"] == "complete" for v in values),
                            failed_path_observations=sum(v[0]["status"] == "failed" for v in values),
                            open_path_observations=sum(v[0]["status"] == "open" for v in values),
                            mean_effective_width=float(sum((Fraction.from_float(x) for x in widths), Fraction())/count) if count else None,
                            minimum_effective_width=min(widths) if count else None,
                            maximum_effective_width=max(widths) if count else None,
                            mean_hhi=float(sum((Fraction.from_float(x) for x in hhis), Fraction())/count) if count else None,
                            below_two_count=below, below_two_fraction=below/count if count else None))
    regime_coverage = []
    for (classification, family), value in coverage.items():
        regime_coverage.append(dict(classification=classification, family=family,
                                    observations=value["observations"],
                                    country_paths=len(value["paths"]),
                                    status="observed" if value["observations"] else "not_observed"))
    return dict(schema=CONTROL_REPORT_SCHEMA, contract=CONTROL_WIDTH_CONTRACT,
                scope="Descriptive observed control endpoints; no optimizing-policy, regime-superiority, H3 or H6 confirmation claim.",
                population_note="Political shares are normalized within political holders, including the incumbent. The all-owner-record companion includes one grouped nonvoting residual and is not a count of persons inside that group.",
                time_note="t=0 is the initial state; t=1..60 are states after full annual finalization. A value already below two at t=0 is not an endogenous collapse.",
                threshold_note="Strict effective width <2 is evaluated from exact rationals of stored significands and binary exponents, including binary64 controls. Recovery remains visible.",
                inference_note="H6 compares assigned initial n. Realized width is an endogenous outcome and mechanism diagnostic; do not filter, stratify or reselect primary H6 paths by realized width. Collapse is relevant to H3 but does not independently establish its full causal mechanism.",
                paths=len(validated), complete_paths=sum(p["status"] == "complete" for p in validated),
                failed_paths=sum(p["status"] == "failed" for p in validated),
                open_paths=sum(p["status"] == "open" for p in validated),
                all_paths_complete=bool(validated) and all(p["status"] == "complete" for p in validated),
                records=sum(len(p["records"]) for p in validated),
                annual=annual, annual_groups=grouped, first_passage=passage,
                owner_shares=raw, regime_coverage=regime_coverage)
