#!/usr/bin/env python3
"""Publish verified prescribed-path observations without scientific promotion."""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import gzip
import io
import json
from pathlib import Path
import statistics
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from versions.v11.engine import encoded, file_sha256, object_sha256, strict_json, _atomic_bytes, _immutable_json
from versions.v11.control_width import summarize_control_path
from scripts.run_v11_domain_sweep import validate


def csv_bytes(rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()


def immutable_artifact(path, content):
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError(f"Published artifact changed: {path.name}")
        return
    _atomic_bytes(path, content)


def collect(folder):
    plan = strict_json((folder / "plan.json").read_bytes())
    summary = strict_json((folder / "summary.json").read_bytes())
    plan_sha = object_sha256(plan)
    requests = plan["requests"]
    if len(requests) != 96 or len({r["CaseID"] for r in requests}) != 96:
        raise ValueError("The registered 96-case domain support plan changed")
    if (summary["plan_sha256"] != plan_sha or summary["finished"] != 96 or
            summary["scientific_valid"] is not False or summary["full_solver_benchmark"] is not False):
        raise ValueError("Incomplete or incorrectly promoted component run")
    paths = []
    files = ["plan.json", "summary.json", "launch.json", "installed.service", "capsule/bin/v11-native.build.json"]
    saved = {r["case_id"]: r for r in summary["receipts"]}
    if set(saved) != {r["CaseID"] for r in requests}:
        raise ValueError("Summary dropped or added cases")
    for request in requests:
        prefix = f"cases/{request['CaseID']}"
        payload = folder / prefix / "result.json.gz"
        receipt = strict_json((folder / prefix / "receipt.json").read_bytes())
        if (receipt != saved[request["CaseID"]] or receipt["plan_sha256"] != plan_sha or
                receipt["request_sha256"] != object_sha256(request) or
                receipt["gzip_sha256"] != file_sha256(payload) or
                receipt["native_sha256"] != plan["native"]["native_sha256"]):
            raise ValueError("Saved path provenance does not match the pinned plan")
        result = validate(request, strict_json(gzip.decompress(payload.read_bytes())))
        if result["status"] != receipt["status"]:
            raise ValueError("Saved receipt changed the actual status")
        paths.append(result)
        files.extend([prefix + "/result.json.gz", prefix + "/receipt.json"])
    return plan, paths, files


def report(paths):
    annual_groups, fiscal_groups = defaultdict(list), defaultdict(list)
    passage, fiscal_rows = [], []
    for result in paths:
        control, fiscal = result["control_path"], result["fiscal_path"]
        passage.extend(summarize_control_path(control, validated=True))
        for row in control["records"]:
            for population in ("political", "all_records"):
                for classification in ("initial", "current"):
                    family = control["initial_families"][row["country"]] if classification == "initial" else row["current_family"]
                    key = (classification, family, result["width"], row["country"], row["year"], population)
                    annual_groups[key].append(row[population])
        for row in fiscal["records"]:
            record = dict(case_id=result["case_id"], world_id=result["world_id"],
                          initial_family=fiscal["initial_families"][row["country"]],
                          nominal_width=result["width"], **row)
            fiscal_rows.append(record)
            key = (record["initial_family"], row["current_family"], result["width"], row["country"])
            fiscal_groups[key].append(record)
    annual = []
    for key, rows in sorted(annual_groups.items()):
        classification, family, nominal, country, year, population = key
        widths = [r["effective_width"] for r in rows]
        annual.append(dict(classification=classification, family=family, nominal_width=nominal,
                           country=country, year=year, population=population,
                           observed_country_paths=len(rows), minimum_effective_width=min(widths),
                           median_effective_width=statistics.median(widths),
                           mean_effective_width=statistics.fmean(widths), maximum_effective_width=max(widths),
                           below_two_count=sum(r["below_two"] for r in rows)))
    fiscal_summary = []
    for key, rows in sorted(fiscal_groups.items()):
        initial, current, nominal, country = key
        fiscal_summary.append(dict(initial_family=initial, current_family=current, nominal_width=nominal,
                                   country=country, observed_country_years=len(rows),
                                   project_shortfall_years=sum(r["project_shortfall"] > 0 for r in rows),
                                   owner_levy_years=sum(r["levy"] > 0 for r in rows),
                                   new_arrears_years=sum(r["new_arrears"] > 0 for r in rows),
                                   maximum_levy=max(r["levy"] for r in rows),
                                   maximum_arrears=max(r["arrears_after"] for r in rows)))
    grouped_passage = defaultdict(list)
    for row in passage:
        if row["population"] == "political_holders":
            grouped_passage[(row["initial_family"], row["initial_nominal_width"], row["country"])].append(row)
    concentration = []
    for key, rows in sorted(grouped_passage.items()):
        family, width, country = key
        events = [r["first_below_two_year"] for r in rows if r["first_below_two_year"] is not None]
        concentration.append(dict(initial_family=family, nominal_width=width, country=country,
                                  observed_country_paths=len(rows), initial_effective_width=rows[0]["initial_effective_width"],
                                  end_median_effective_width=statistics.median(r["last_effective_width"] for r in rows),
                                  observed_below_two_paths=len(events), first_observed_below_two=min(events) if events else None,
                                  recovered_paths=sum(r["recovered_after_first"] for r in rows)))
    summary = dict(schema="ai-race-v11-domain-support-report/1", scientific_valid=False,
                   full_solver_benchmark=False, llm_workers=0,
                   scope="96 prescribed development support paths; no regime-superiority, H3 or H6 confirmation claim",
                   paths=len(paths), complete_paths=sum(p["status"] == "complete" for p in paths),
                   failed_paths=sum(p["status"] == "failed" for p in paths),
                   control_endpoints=sum(len(p["control_path"]["records"]) for p in paths),
                   fiscal_country_years=len(fiscal_rows),
                   maximum_fiscal_residual=max(p["maximum_fiscal_residual"] for p in paths),
                   concentration=concentration, fiscal=fiscal_summary)
    return summary, annual, passage, fiscal_rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    folder, out = args.run_dir.resolve(), args.out.resolve()
    plan, paths, files = collect(folder)
    summary, annual, passage, fiscal = report(paths)
    out.mkdir(parents=True, exist_ok=True)
    summary["plan_sha256"] = object_sha256(plan)
    summary["native"] = plan["native"]
    artifacts = {}
    for name, rows in [("control-annual.csv.gz", annual), ("control-first-passage.csv.gz", passage), ("fiscal-observations.csv.gz", fiscal)]:
        immutable_artifact(out / name, gzip.compress(csv_bytes(rows), mtime=0))
        artifacts[name] = file_sha256(out / name)
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as tar:
        for name in sorted(files):
            path = folder / name
            data = path.read_bytes()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            tar.addfile(info, io.BytesIO(data))
    immutable_artifact(out / "observations.tar.gz", gzip.compress(archive.getvalue(), mtime=0))
    artifacts["observations.tar.gz"] = file_sha256(out / "observations.tar.gz")
    summary["artifact_sha256"] = artifacts
    _immutable_json(out / "report.json", summary)
    print(json.dumps({k: summary[k] for k in ("paths", "complete_paths", "failed_paths", "control_endpoints", "fiscal_country_years", "maximum_fiscal_residual", "concentration", "fiscal")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
