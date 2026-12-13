#!/usr/bin/env python3
"""Independent, standard-library audit of Stage F empirical input preservation.

This program reads the prepared JSON and original archive. It does not import
the input-preparation program or any political/economic engine.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from decimal import Decimal, localcontext
from pathlib import Path
import zipfile

COUNTRIES = ("USA", "CHN", "DEU", "JPN", "IND", "RUS")
COUNTS = {"USA": 992, "CHN": 539, "DEU": 212, "JPN": 44, "IND": 229, "RUS": 149}
MAJORITY = {"USA": 40, "CHN": 68, "DEU": 32, "JPN": 3, "IND": 25, "RUS": 18}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def prefix_count(weights, cutoff):
    """Strictly more than cutoff, matching the supplied archive's definition."""
    cumulative = Decimal(0)
    for index, value in enumerate(weights, 1):
        cumulative += Decimal(value)
        if cumulative > Decimal(cutoff):
            return index, cumulative
    raise AssertionError(f"weights do not strictly exceed {cutoff}")


def audit(inputs: Path, archive: Path | None = None):
    provenance = json.loads((inputs / "provenance.json").read_text())
    gdp = json.loads((inputs / "gdp_2024.json").read_text())["datasets"]
    forbes = json.loads((inputs / "forbes_2026.json").read_text())["countries"]
    checks = []

    def check(label, condition):
        if not condition:
            raise AssertionError(label)
        checks.append(label)

    for record in provenance["prepared_artifacts"]:
        source = inputs / record["filename"]
        check(f"prepared hash: {source.name}", sha256(source.read_bytes()) == record["sha256"])

    original = None
    if archive:
        check("archive bytes", archive.stat().st_size == provenance["archive"]["bytes"])
        check("archive hash", sha256(archive.read_bytes()) == provenance["archive"]["sha256"])
        original = zipfile.ZipFile(archive)

    try:
        with localcontext() as ctx:
            ctx.prec = 60
            report = {"forbes": {}, "world": {}}
            leaves = []
            for iso in sorted(COUNTS):
                dataset = forbes[iso]
                rows = dataset["rows"]
                check(f"{iso} complete row count", len(rows) == dataset["count"] == COUNTS[iso])
                check(f"{iso} rank identities", [r["rank_in_country"] for r in rows] == list(range(1, len(rows) + 1)))
                wealth = [Decimal(r["wealth_usd_billion"]) for r in rows]
                shares = [Decimal(r["share_in_country"]) for r in rows]
                check(f"{iso} positive resource weights", all(w > 0 for w in shares))
                check(f"{iso} ranked wealth", all(a >= b for a, b in zip(wealth, wealth[1:])))
                check(f"{iso} unrounded resource sum", abs(sum(shares) - 1) < Decimal("1e-12"))
                total_wealth = sum(wealth)
                check(f"{iso} wealth-share agreement", max(abs(a / total_wealth - b) for a, b in zip(wealth, shares)) < Decimal("1e-12"))
                check(f"{iso} strict half prefix", prefix_count(shares, ".5")[0] == MAJORITY[iso])
                if original:
                    source_rows = list(csv.DictReader(io.StringIO(original.read(dataset["source_member"]).decode())))
                    check(f"{iso} archive row count", len(source_rows) == len(rows))
                    for row, source_row in zip(rows, source_rows):
                        for key in ("wealth_usd_billion", "share_in_country", "cumulative_share"):
                            check(f"{iso} row {row['rank_in_country']} preserved {key}", row[key] == source_row[key])
                leaves.extend((iso, row["rank_in_country"], row["wealth_usd_billion"], row["share_in_country"]) for row in rows)
                report["forbes"][iso] = {
                    "count": len(rows), "sum_shares": str(sum(shares)),
                    "total_wealth_usd_billion": str(total_wealth),
                    "strict_prefix_counts": {cutoff: prefix_count(shares, cutoff)[0] for cutoff in (".5", ".8", ".9")},
                }

            for name, dataset in gdp.items():
                rows = dataset["rows"]
                by_iso = {r["iso3"]: r for r in rows}
                check(f"{name} no repeated economy", len(by_iso) == len(rows))
                check(f"{name} complete observed rows", len(rows) == dataset["count"] == (200 if "nominal" in name else 195))
                check(f"{name} all six explicit", all(iso in by_iso for iso in COUNTRIES))
                check(f"{name} rank identities", [r["rank"] for r in rows] == list(range(1, len(rows) + 1)))
                official = Decimal(dataset["denominators"]["official_world_total"])
                exact_observed = sum(Decimal(r["gdp"]) for r in rows)
                check(f"{name} exact observed denominator", exact_observed == Decimal(dataset["denominators"]["exact_sum_of_source_decimal_values"]))
                missing = 1 - exact_observed / official
                check(f"{name} positive missing component", 0 <= missing < 1)
                check(f"{name} official shares", max(abs(Decimal(r["gdp"]) / official - Decimal(r["share_official_world"])) for r in rows) < Decimal("1e-45"))
                if original:
                    source_rows = list(csv.DictReader(io.StringIO(original.read(dataset["source_member"]).decode())))
                    check(f"{name} archive row count", len(source_rows) == len(rows))
                    for row, source_row in zip(rows, source_rows):
                        check(f"{name} {row['iso3']} identity/value", row["iso3"] == source_row["iso3"] and row["gdp"] == source_row["gdp"])
                        check(f"{name} {row['iso3']} observed share token", row["share_observed_sum"] == source_row["share"])
                leaders = sum(Decimal(by_iso[iso]["gdp"]) / official for iso in COUNTRIES)
                observed_rest = exact_observed / official - leaders
                check(f"{name} six + observed rest + missing = full resource", abs(leaders + observed_rest + missing - 1) < Decimal("1e-55"))
                report["world"][name] = {
                    "count": len(rows), "official_denominator": str(official),
                    "exact_observed_total": str(exact_observed),
                    "six_explicit_share": str(leaders), "observed_rest_share": str(observed_rest),
                    "unobserved_share": str(missing),
                    "six_country_shares": {iso: str(Decimal(by_iso[iso]["gdp"]) / official) for iso in COUNTRIES},
                    "official_majority_count": prefix_count((Decimal(r["gdp"]) / official for r in rows), ".5")[0],
                }
            nominal_ids = {r["iso3"] for r in gdp["world_nominal_2024"]["rows"]}
            ppp_ids = {r["iso3"] for r in gdp["world_ppp_2024"]["rows"]}
            check("GDP common set and five nominal-only observations", ppp_ids <= nominal_ids and nominal_ids - ppp_ids == {"LIE", "MCO", "NCL", "PYF", "VEN"})
            report["coverage_difference"] = {"nominal_only": sorted(nominal_ids - ppp_ids), "ppp_only": sorted(ppp_ids - nominal_ids)}
            report["immutable_forbes_leaf_count"] = len(leaves)
            report["immutable_forbes_leaf_fingerprint"] = sha256(json.dumps(leaves, separators=(",", ":")).encode())
            report["fingerprint_contract"] = "sha256 compact JSON of sorted-ISO [ISO3,rank,original wealth token,original share token] rows"
            report["passed"] = True
            report["independent_checks_passed"] = len(checks)
            return report
    finally:
        if original:
            original.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = audit(args.inputs, args.archive)
    text = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
