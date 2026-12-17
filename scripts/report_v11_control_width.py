#!/usr/bin/env python3
"""Publish observed annual control widths without rerunning or changing a game.

Native path receipts are preferred. Older c022 receipts preserve prepared
states only through t=59, so their final t=60 endpoint is explicitly unobserved.
That archive gap is never filled by inference from a transfer audit or by a
fresh simulation hidden inside this reporting script.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from versions.v11.control_width import (CONTROL_PATH_SCHEMA, CONTROL_WIDTH_CONTRACT,
                                       aggregate_control_paths, measure_concentration,
                                       validate_control_path)


def load(path):
    path = Path(path)
    raw = gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError(f"duplicate JSON key {key}")
            value[key] = item
        return value
    def invalid(value):
        raise ValueError(f"nonfinite JSON value {value}")
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)


def _family(country):
    if country.get("EmergencyCaptured"):
        return "T"
    power = country["Rule"]["power"]
    if power["r"] > 0 and power["te"] > 0 and not power["purge"]:
        return "D"
    if power["r"] == 0 and power["te"] == 0:
        return "T"
    return "H"


def _snapshots_from_saved_state(state):
    if state.get("BeliefObserverCountry") != -1 or state.get("BeliefObserverActor") != -1:
        raise ValueError("a historical control observation must be an actual state")
    year = state["Year"]
    if type(year) is not int or not 0 <= year <= 60 or len(state["Countries"]) != 3:
        raise ValueError("historical state has an invalid endpoint")
    rows = []
    for country, value in enumerate(state["Countries"]):
        owners = [dict(owner_id=str(h["ID"]), person_id=str(h["Person"]),
                       political=h["Political"], control=h["Control"])
                  for h in value["Holders"]]
        for owner, holder in zip(owners, value["Holders"]):
            if holder.get("Extended") is not None:
                owner["extended_control"] = holder["Extended"]["Control"]
        leader = owners[value["Leader"]]
        rows.append(dict(year=year, country=country, current_family=_family(value),
                         nominal_width=sum(h["political"] for h in owners),
                         leader_owner_id=leader["owner_id"], leader_control=leader["control"],
                         owners=owners,
                         political=measure_concentration(owners, "political_holders"),
                         all_records=measure_concentration(owners, "all_owner_records")))
        if "extended_control" in leader:
            rows[-1]["extended_leader_control"] = leader["extended_control"]
    return rows


def historical_replay_path(document):
    """Extract only saved real states from a known historical replay schema."""
    if document.get("Schema") not in ("v11-authorized-funding-replay/2", "v11-authorized-funding-replay/3"):
        raise ValueError("unsupported historical replay schema")
    initial = _snapshots_from_saved_state(document["Initial"])
    if any(r["year"] != 0 for r in initial):
        raise ValueError("historical initial state is not t=0")
    by_endpoint = {(r["year"], r["country"]): r for r in initial}
    completed = document["CompletedYears"]
    for row in document["Years"]:
        if row.get("ErrorStage") == "prepare":
            continue
        state = row["Prepared"]
        if state["Year"] != row["Year"] or state["Year"] > completed:
            raise ValueError("saved prepared state is not a finalized annual boundary")
        for snapshot in _snapshots_from_saved_state(state):
            key = snapshot["year"], snapshot["country"]
            if key in by_endpoint and by_endpoint[key] != snapshot:
                raise ValueError("initial and prepared ownership disagree at the same endpoint")
            by_endpoint[key] = snapshot
    address = document["Address"]
    fiscal = document.get("FiscalPath", {})
    failed = document.get("Status") == "failed"
    value = dict(schema=CONTROL_PATH_SCHEMA, contract=CONTROL_WIDTH_CONTRACT,
                 case_id=fiscal.get("case_id", "funding-domain-"+document["World"]["id"]),
                 world_id=document["World"]["id"], namespace=address["Namespace"],
                 path_id=str(address["Path"]), initial_families=[r["current_family"] for r in initial],
                 initial_nominal_widths=[r["nominal_width"] for r in initial],
                 status="failed" if failed else "open",
                 records=[by_endpoint[k] for k in sorted(by_endpoint)])
    if failed:
        value["failure"] = document.get("Failure") or "historical replay failed; see retained original receipt"
    # A completed run can still have an incomplete saved diagnostic series.
    # The original archive has no final state; do not promote telemetry to complete.
    return validate_control_path(value), dict(
        source_kind="historical_saved_prepared_states",
        source_run_status=document.get("Status"), source_completed_years=completed,
        telemetry_status=value["status"],
        last_saved_endpoint=max(r["year"] for r in value["records"]),
        limitation="Only Initial and saved actual Prepared states are observations. Transfer residual audits do not contain endpoint owner vectors; missing t=60 remains unobserved.")


def extract_paths(document):
    """Return (native-compatible paths, source-coverage metadata)."""
    if isinstance(document, dict) and document.get("schema") == CONTROL_PATH_SCHEMA:
        return [validate_control_path(document)], dict(source_kind="native_control_path")
    if isinstance(document, list):
        return [validate_control_path(p) for p in document], dict(source_kind="native_control_path_list")
    if not isinstance(document, dict):
        raise ValueError("control report input must contain explicit native paths")
    for key in ("ControlPath", "ControlWidthPath", "control_path"):
        if key in document:
            return [validate_control_path(document[key])], dict(source_kind="native_path_in_replay", field=key)
    if "control_paths" in document:
        return [validate_control_path(p) for p in document["control_paths"]], dict(source_kind="native_result_paths")
    if document.get("Schema") in ("v11-authorized-funding-replay/2", "v11-authorized-funding-replay/3"):
        path, metadata = historical_replay_path(document)
        return [path], metadata
    raise ValueError("no supported actual control path in input; implicit reconstruction is forbidden")


def compare_replay_outputs(before, after):
    """Bit-check retained economics, controls and actions of the prescribed run.

    Extra telemetry fields on the outer receipt are irrelevant. Every selected
    legacy state/action/output is compared without treating a small delta as zero.
    """
    count, numeric, differences = 0, 0, []
    def walk(a, b, where):
        nonlocal count, numeric
        if isinstance(a, dict):
            if not isinstance(b, dict) or set(a) != set(b):
                differences.append(dict(path=where, reason="object fields differ"))
                return
            for key in sorted(a):
                walk(a[key], b[key], where+"/"+key)
        elif isinstance(a, list):
            if not isinstance(b, list) or len(a) != len(b):
                differences.append(dict(path=where, reason="array shape differs"))
                return
            for i, (x, y) in enumerate(zip(a, b)):
                walk(x, y, where+"/"+str(i))
        else:
            count += 1
            if type(a) is float or type(b) is float:
                numeric += 1
                same = type(a) in (int, float) and type(b) in (int, float) and struct.pack(">d", float(a)) == struct.pack(">d", float(b))
            else:
                same = type(a) is type(b) and a == b
                numeric += type(a) is int
            if not same:
                differences.append(dict(path=where, before=a, after=b))
    for key in ("EconomicSHA", "WorldsSHA", "World", "Address", "Rules", "Initial", "CompletedYears", "ExecutedYears"):
        if key not in before or key not in after:
            raise ValueError(f"replay comparison missing {key}")
        walk(before[key], after[key], key)
    if len(before["Years"]) != len(after["Years"]):
        differences.append(dict(path="Years", reason="retained year count differs"))
    for i, (old, new) in enumerate(zip(before["Years"], after["Years"])):
        for key in ("Year", "Prepared", "Actions", "EndEconomy", "ActualGDP", "ActualConsumption", "AmendedFunding", "ControlTransfers"):
            if key in old:
                if key not in new:
                    differences.append(dict(path=f"Years/{i}/{key}", reason="field missing"))
                else:
                    walk(old[key], new[key], f"Years/{i}/{key}")
    return dict(schema="ai-race-v11-control-width-replay-parity/1",
                scope="All retained original initial/prepared states, actions, economy/funding outputs and control-transfer audits in the same prescribed c022 history; outer reporting fields excluded.",
                compared_leaves=count, numeric_leaves=numeric, different=len(differences),
                bitwise_equal=not differences, first_differences=differences[:20])


def _csv(path, rows):
    keys = list(rows[0]) if rows else []
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=keys, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _markdown(result):
    lines = ["# Observed effective control width", "", result["scope"], "",
             "## Coverage", "", "| Classification | Regime | Country-paths | Endpoints | Status |",
             "|---|---|---:|---:|---|"]
    for row in result["regime_coverage"]:
        lines.append(f"| {row['classification']} | {row['family']} | {row['country_paths']} | {row['observations']} | {row['status']} |")
    lines.extend(["", "Country indices follow the frozen economic order: 0 = USA, 1 = CHN, 2 = RUS.",
                  "", "## First passage: political holders", "",
                  "| Case / world / path | Country | Initial regime | Initial n | Initial effective width | First <2 | Last observed t | Last width | Event |",
                  "|---|---:|---|---:|---:|---:|---:|---:|---|"])
    fmt = lambda x: "unobserved" if x is None else format(x, ".10g")
    for row in result["first_passage"]:
        if row["population"] != "political_holders":
            continue
        ident = "/".join(row[k] for k in ("case_id", "world_id", "path_id"))
        lines.append(f"| {ident} | {row['country']} | {row['initial_family']} | {row['initial_nominal_width']} | {fmt(row['initial_effective_width'])} | {fmt(row['first_below_two_year'])} | {fmt(row['last_observed_year'])} | {fmt(row['last_effective_width'])} | {row['event']} |")
    lines.extend(["", "## Interpretation", "", result["population_note"], "",
                  result["time_note"], "", result["threshold_note"], "", result["inference_note"], "",
                  "The current initializer fixes the leader at 1/4 and splits 3/4 equally among the other n−1 political holders, with zero nonvoting residual. In exact arithmetic this gives initial effective width 16(n−1)/(n+8). Thus nominal n=2 starts at 1.6, already below two; nominal n=20 starts at 76/7 ≈10.857. These are initialization identities, not H6 results. The actual recorded binary64 controls remain the source of each reported value.", "",
                  "## Files", "", "- `annual.csv`: every observed path/country/year, both populations.",
                  "- `annual-by-regime.csv`: observed paths grouped separately by initial/current D/T/H, country, initial n, case, world and year. Means average individual effective widths; they are not the reciprocal of pooled mean HHI.",
                  "- `owner-shares.csv`: persistent owner/person identities and unmodified raw controls at every observed endpoint.",
                  "- `first-passage.csv`: strict first passage, initial-below status, recovery and censoring.",
                  "- `report.json`: full evidence, source hashes and definitions.", ""])
    if result.get("replay_parity"):
        value = result["replay_parity"]
        lines.extend(["## Telemetry-only replay parity", "",
                      f"Compared {value['compared_leaves']} retained leaves; differences: {value['different']}. Bitwise equality: {value['bitwise_equal']}.", ""])
    for source in result["sources"]:
        if source.get("limitation"):
            lines.extend(["## Historical coverage limitation", "", source["limitation"], ""])
    return "\n".join(lines)


def publish(inputs, output, *, baseline=None, plot=False):
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise ValueError("use a new empty report output directory")
    documents, paths, sources = [], [], []
    for source in inputs:
        source = Path(source).resolve()
        if output.resolve() == source or source in output.resolve().parents:
            raise ValueError("report output must not overwrite an input")
        document = load(source)
        observed, metadata = extract_paths(document)
        documents.append(document)
        paths.extend(observed)
        sources.append(dict(path=str(source), sha256=hashlib.sha256(source.read_bytes()).hexdigest(), **metadata))
    result = aggregate_control_paths(paths)
    result["sources"] = sources
    if baseline is not None:
        if len(documents) != 1:
            raise ValueError("replay parity requires exactly one new replay input")
        baseline = Path(baseline).resolve()
        result["replay_parity"] = compare_replay_outputs(load(baseline), documents[0])
        result["replay_parity"]["baseline"] = str(baseline)
        result["replay_parity"]["baseline_sha256"] = hashlib.sha256(baseline.read_bytes()).hexdigest()
        if not result["replay_parity"]["bitwise_equal"]:
            # Preserve the numerical differences in the published report. The
            # command's final status below remains nonzero for a claimed passive change.
            result["passive_change_parity_passed"] = False
        else:
            result["passive_change_parity_passed"] = True
    output.mkdir(parents=True, exist_ok=True)
    (output/"report.json").write_text(json.dumps(result, indent=2, sort_keys=True, allow_nan=False)+"\n")
    for name, key in (("annual.csv", "annual"), ("annual-by-regime.csv", "annual_groups"),
                      ("first-passage.csv", "first_passage"), ("owner-shares.csv", "owner_shares")):
        _csv(output/name, result[key])
    (output/"README.md").write_text(_markdown(result))
    if plot:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        matplotlib.rcParams["svg.hashsalt"] = "ai-race-v11-control-width/1"
        fig, ax = plt.subplots(figsize=(9, 5), layout="constrained")
        groups = {}
        for row in result["annual"]:
            if row["population"] != "political_holders":
                continue
            key = tuple(row[k] for k in ("case_id", "world_id", "path_id", "country", "initial_family"))
            groups.setdefault(key, []).append(row)
        for key, rows in groups.items():
            rows.sort(key=lambda r: r["year"])
            label = f"{('USA', 'CHN', 'RUS')[key[3]]}, initial {key[4]}"
            ax.plot([r["year"] for r in rows], [r["effective_width"] for r in rows], label=label)
        ax.axhline(2, color="#555555", linestyle="--", linewidth=1)
        ax.set(xlabel="Finalized annual endpoint (t=0 is initial)", ylabel="Effective political width (1/HHI)",
               title="Observed control concentration; prescribed support histories")
        if groups:
            ax.legend(fontsize=8)
        svg = output/"effective-width.svg"
        fig.savefig(svg, metadata={"Date": None})
        svg.write_text("\n".join(line.rstrip() for line in svg.read_text().splitlines())+"\n")
        plt.close(fig)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--plot", action="store_true")
    args = parser.parse_args(argv)
    result = publish(args.inputs, args.out, baseline=args.baseline, plot=args.plot)
    print(json.dumps({key: result[key] for key in ("paths", "complete_paths", "failed_paths", "open_paths", "records")}, sort_keys=True))
    return 0 if result.get("passive_change_parity_passed", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
