#!/usr/bin/env python3
"""Prospective, resumable Stage F study runner. Planning is the default.

Source base: a5a36afa8c7f3a60197a9d0d7ee02e0312b1c333. Historical A-E and source
archives are not modified or rerun. Actual jobs require --execute; F2/F3/F4
require source-matched smoke/F1 evidence and completed preceding-stage inputs.

Examples (run from versions/v10_recursive or the standalone stage-f directory):
  python scripts/run_study.py --stage all --list-cases
  python scripts/run_study.py --stage pilot --execute --binary ./recursive-f
  python scripts/run_study.py --stage f1 --execute --binary ./recursive-f
  python scripts/run_study.py --stage all --execute --binary ./recursive-f \
      --gates out/study/gates.json --workers 30 --search-paths 4 \
      --validation-paths 16 --final-paths 128 --baseline-final-paths 1024

Gate receipt (scientific execution evidence, not user approval):
  {"smoke_passed":true,"f1_passed":true,"binary_sha256":"...",
   "input_sha256":"...","physical_sha256":"...","engine_source_sha256":"...",
   "smoke_evidence":"...","f1_evidence":"..."}

Optional budget file must declare basis="pilot_timing_only", identify its pilot
receipt, and supply paths_by_case. It is frozen before outcome selection. A code
change starts a distinct execution epoch: old partial files and failures survive,
and source epochs are never mixed. The runner never merges or opens a PR.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import fnmatch
import gzip
import hashlib
import importlib
import itertools
import json
import math
import os
from pathlib import Path
import selectors
import shutil
import signal
import statistics
import subprocess
import sys
import time
import traceback

SOURCE_BASE = "a5a36afa8c7f3a60197a9d0d7ee02e0312b1c333"
COUNTRIES = ("USA", "CHN", "DEU", "JPN", "IND", "RUS")
FAMILIES = ("D", "T", "H")
OBJECTIVES = ("gdp", "race", "p5", "catastrophe")
TRANSFER = {"D": 563, "T": 0, "H": 75}
SEEDS = {"search": 2026121301, "validation": 2026121302, "final": 2026121303,
         "f1": 2026121304, "pilot": 2026121305, "precision": 2026121306,
         "transfer": 2026121307}
SCHEMA = "recursive-f-study-v1"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def digest_bytes(payload):
    return hashlib.sha256(payload).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def fingerprint(value):
    return digest_bytes(canonical(value))


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".tmp.{os.getpid()}")
    with temporary.open("w", encoding="utf-8") as target:
        json.dump(value, target, indent=2, ensure_ascii=False, allow_nan=False)
        target.write("\n")
        target.flush()
        os.fsync(target.fileno())
    os.replace(temporary, path)


def emit(event, **details):
    print(json.dumps(dict(event=event, utc=now(), **details), ensure_ascii=False, allow_nan=False), flush=True)


def profile(rule_ids):
    ids = list(rule_ids)
    return {"id": "p-" + "-".join(f"{ident:04d}" for ident in ids), "rule_ids": ids}


def profiles_unique(profiles):
    found = {item["id"]: item for item in profiles}
    return [found[key] for key in sorted(found)]


def default_case(**changes):
    case = dict(gdp_measure="nominal", focal="USA", depth=1, width=5, grouping="interest",
                world="independent", world_leader="largest", country_leader="weighted",
                equal_votes=False, coverage=.8, interest_correlation=.2, missing_players=32,
                pivotal_samples=64, action_candidates=8, coup_grid=9, block_size=64,
                exact_limit=6, force_approx=False, nonlinear_subproject_values=False,
                cost_per_stage=False, small_actors=0, trades=0, course_rate=.25, trace_state_digest=False,
                gdp_resource_model="empirical", wealth_resource_model="empirical",
                residual_response="adaptive")
    case.update(changes)
    return case


def case_id(case):
    world = "independent" if case["world"] == "independent" else "hegemon-" + case["world_leader"]
    value = f"{case['gdp_measure']}-{case['focal']}-d{case['depth']}-w{case['width']}-{case['grouping']}-{world}"
    for field, base, label in (("coverage", .8, "coverage"), ("interest_correlation", .2, "rho"),
                               ("missing_players", 32, "missing"), ("trades", 0, "trades")):
        if case[field] != base:
            value += f"-{label}{case[field]:g}"
    if case["equal_votes"]:
        value += "-equalvotes"
    if case["cost_per_stage"]:
        value += "-cost-per-stage"
    for field, base, label in (("gdp_resource_model", "empirical", "gdp"),
                               ("wealth_resource_model", "empirical", "wealth"),
                               ("residual_response", "adaptive", "residual")):
        if case[field] != base:
            value += "-" + label + "-" + case[field]
    return value.replace(".", "p")


def catalogue_cases():
    found = {}

    def add(case, phases, tags=(), aliases=()):
        identity = case_id(case)
        case = dict(case, id=identity)
        if identity not in found:
            found[identity] = dict(id=identity, case=case, phases=list(phases), tags=[], aliases=[],
                                   country_physical_depth=case["depth"],
                                   including_world_physical_depth=case["depth"] + (case["world"] == "hegemon"))
        item = found[identity]
        item["tags"] = sorted(set(item["tags"]) | set(tags))
        item["aliases"] = sorted(set(item["aliases"]) | set(aliases))
        return item

    for gdp in ("nominal", "ppp"):
        largest = "USA" if gdp == "nominal" else "CHN"
        for focal in COUNTRIES:
            add(default_case(gdp_measure=gdp, focal=focal), ("f2", "f3"), ("primary",))
            for leader in ("USA", "CHN"):
                add(default_case(gdp_measure=gdp, focal=focal, world="hegemon", world_leader=leader),
                    ("f2", "f3"), ("primary", "world_leader_control"),
                    ("largest", "fixed-" + leader) if leader == largest else ("fixed-" + leader,))
        for coverage in (.5, .8, .9):
            add(default_case(gdp_measure=gdp, coverage=coverage), ("f2", "f3"), ("coverage_same_game",))
        for correlation in (0., .2, .8):
            add(default_case(gdp_measure=gdp, interest_correlation=correlation), ("f2", "f3"), ("interest_correlation",))
        for missing in (16, 32):
            add(default_case(gdp_measure=gdp, missing_players=missing), ("f2", "f3"), ("missing_mass_microplayers",))
        add(default_case(gdp_measure=gdp, equal_votes=True), ("f2", "f3"), ("separate_resource_vote_weights",))
        add(default_case(gdp_measure=gdp, gdp_resource_model="lognormal"), ("f2", "f3"), ("synthetic_gdp_fitted_law",))
        for law in ("pareto", "gpd", "lognormal"):
            add(default_case(gdp_measure=gdp, wealth_resource_model=law), ("f2", "f3"), ("synthetic_wealth_fitted_law",))
        add(default_case(gdp_measure=gdp, residual_response="project_only"), ("f2", "f3"), ("residual_response_control",))
        for depth in (2, 3, 4):
            for grouping in ("interest", "random", "mixed"):
                add(default_case(gdp_measure=gdp, depth=depth, grouping=grouping), ("f4",), ("depth_grouping_factorial",))
        for width in (3, 5, 8):
            add(default_case(gdp_measure=gdp, depth=3, grouping="mixed", width=width), ("f4",), ("width_factorial",))
        add(default_case(gdp_measure=gdp, depth=3, grouping="mixed", cost_per_stage=True), ("f4",), ("cost_per_stage",))
        for depth in (2, 3):
            add(default_case(gdp_measure=gdp, depth=depth, grouping="mixed", trades=1), ("f4",), ("cross_branch_transactions",))
    for item in found.values():
        c = item["case"]
        item["mixed_sequences"] = (c["focal"] == "USA" and c["world"] == "independent" and
                                    c["depth"] <= 3 and c["width"] == 5 and c["coverage"] == .8 and
                                    c["interest_correlation"] == .2 and c["missing_players"] == 32 and
                                    not c["equal_votes"] and not c["cost_per_stage"] and not c["trades"] and
                                    c["gdp_resource_model"] == "empirical" and c["wealth_resource_model"] == "empirical" and
                                    c["residual_response"] == "adaptive" and
                                    (c["depth"] == 1 or c["grouping"] == "mixed"))
        item["class_sequences"] = ["".join(x) for x in itertools.product(FAMILIES, repeat=c["depth"])] if item["mixed_sequences"] else [f * c["depth"] for f in FAMILIES]
        item["f3_dependency"] = case_id(default_case(gdp_measure=c["gdp_measure"], focal=c["focal"]))
    return {key: found[key] for key in sorted(found)}


def evenly_spaced(ids, count, include=(), midpoints=False):
    ids = sorted(ids)
    count = min(count, len(ids))
    indices = ([min(len(ids)-1, int((i+.5)*len(ids)/count)) for i in range(count)] if midpoints
               else [round(i*(len(ids)-1)/max(1, count-1)) for i in range(count)])
    selected = {ids[index] for index in indices}
    protected = set(include)
    for ident in include:
        if ident not in selected:
            removable = sorted(selected - protected, key=lambda x: (abs(x-ident), x))
            if len(selected) >= count and removable:
                selected.remove(removable[0])
            selected.add(ident)
    if len(selected) < count:
        selected.update(x for x in ids if x not in selected and len(selected) < count)
    return sorted(selected)


def candidate_rules(catalog):
    classes = {family: [int(row["id"]) for row in catalog if row["family"] == family] for family in FAMILIES}
    if {key: len(value) for key, value in classes.items()} != {"D": 18, "T": 96, "H": 2526}:
        raise ValueError("unexpected canonical D/T/H catalogue")
    selected = dict(D=classes["D"], T=evenly_spaced(classes["T"], 24, (0,)),
                    H=evenly_spaced(classes["H"], 24, (75,), midpoints=True))
    return classes, selected


def quantile(values, q=.05):
    values = sorted(values)
    position = (len(values)-1)*q
    lo = int(math.floor(position))
    hi = min(lo+1, len(values)-1)
    return values[lo] + (position-lo)*(values[hi]-values[lo])


def scores(rows):
    if not rows:
        raise ValueError("no paths to score")
    focal = COUNTRIES.index(rows[0]["focal"])
    gdp = [float(row["gdp"][focal]) for row in rows]
    return dict(gdp=statistics.fmean(gdp), race=statistics.fmean(row["race"][focal] for row in rows),
                p5=quantile(gdp), catastrophe=-statistics.fmean(row["catastrophe"][focal] for row in rows))


def ranking(pool, objective):
    measured = {identity: scores(rows) for identity, rows in pool.items()}
    scale = max([1.] + [abs(value[objective]) for value in measured.values()])
    def key(identity):
        value = measured[identity]
        primary = -round(value[objective]/(scale*1e-10))
        secondary = (-value["p5"], -value["gdp"]) if objective == "catastrophe" else ()
        return (primary, *secondary, tuple(pool[identity][0]["rule_ids"]))
    return sorted(pool, key=key)


def load_raw(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as source:
        return [json.loads(line) for line in source if line.strip()]


def group_rows(rows):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["profile_id"]].append(row)
    for values in grouped.values():
        values.sort(key=lambda row: (row["seed"], row["path"]))
    return dict(grouped)


def auditor(root):
    path = str(root / "audit")
    if path not in sys.path:
        sys.path.insert(0, path)
    return importlib.import_module("audit_results")


class PauseStudy(RuntimeError):
    pass


class Study:
    def __init__(self, args):
        self.args = args
        self.root = Path(__file__).resolve().parents[1]
        self.output = args.output.resolve()
        self.catalog = read_json(args.rules)
        self.family = {row["id"]: row["family"] for row in self.catalog}
        self.classes, self.candidates = candidate_rules(self.catalog)
        self.cases = catalogue_cases()
        self.new_jobs = 0
        self.budget_override = read_json(args.budget_file) if args.budget_file else {}
        if self.budget_override and (self.budget_override.get("basis") != "pilot_timing_only" or not self.budget_override.get("pilot_receipt_sha256")):
            raise ValueError("budget file needs pilot_timing_only basis and pilot_receipt_sha256")
        unknown = set(self.budget_override.get("paths_by_case", {})) - self.cases.keys()
        if unknown:
            raise ValueError(f"budget override names unknown cases: {sorted(unknown)}")
        self.timing = read_json(args.timing_receipt) if args.timing_receipt else None
        if self.timing:
            benchmark = self.timing.get("receipt", self.timing)
            if any(not isinstance(benchmark.get(k), (int, float)) or benchmark[k] <= 0 for k in ("records", "seconds", "workers", "years")):
                raise ValueError("timing receipt needs positive records, seconds, workers, years")
        empirical = read_json(args.data)
        for item in self.cases.values():
            c = item["case"]
            count = empirical["gdp"][c["gdp_measure"]]["n_observed"] + c["missing_players"]
            if count > 256:
                raise ValueError(f"{item['id']}: {count} economic actors exceed physical limit")
        self.planned_comparisons = sum(8*len(item["phases"]) + (12 if item["mixed_sequences"] and item["case"]["depth"] > 1 else 0) for item in self.cases.values())
        self.pins = self.source_pins()
        self.epoch_id = fingerprint({key: self.pins[key] for key in ("binary_sha256", "input_sha256", "physical_sha256", "rules_sha256", "engine_source_sha256", "orchestrator_sha256", "audit_sources")})[:20]
        self.epoch = self.output / "epochs" / self.epoch_id

    def source_pins(self):
        engine = {str(p.relative_to(self.root)): sha(p) for p in sorted((self.root / "engine").glob("*")) if p.suffix in (".go", ".cpp", ".h")}
        audit = {str(p.relative_to(self.root)): sha(p) for p in sorted((self.root / "audit").glob("*.py"))}
        revision = None
        try:
            revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=self.root, text=True, stderr=subprocess.DEVNULL).strip()
        except (OSError, subprocess.CalledProcessError):
            pass
        return dict(source_base=SOURCE_BASE, actual_checkout_revision=revision, engine_sources=engine,
                    engine_source_sha256=fingerprint(engine), audit_sources=audit,
                    orchestrator_sha256=sha(__file__), binary_sha256=sha(self.args.binary) if self.args.binary.is_file() else None,
                    input_sha256=sha(self.args.data), physical_sha256=sha(self.args.physical), rules_sha256=sha(self.args.rules))

    def budget(self, item):
        c = item["case"]
        baseline = (c == dict(default_case(gdp_measure=c["gdp_measure"]), id=item["id"]))
        result = dict(search=self.args.search_paths, validation=self.args.validation_paths,
                      final=self.args.baseline_final_paths if baseline else self.args.final_paths,
                      precision=self.args.precision_paths)
        override = self.budget_override.get("paths_by_case", {}).get(item["id"], {})
        if set(override) - result.keys():
            raise ValueError(f"unknown path-budget keys in {item['id']}")
        result.update(override)
        if any(type(value) is not int or value < 2 for value in result.values()):
            raise ValueError("search/validation/final/precision path counts must be integers >=2")
        return result

    def protocol(self):
        return dict(schema=SCHEMA, source_base=SOURCE_BASE, cases=list(self.cases.values()),
                    objectives=list(OBJECTIVES), candidate_rules=self.candidates,
                    search_method="heuristic: all18 D,24 evenly spaced T,24 canonical-order H strata, forced prior GDP winners; bounded coordinate beams at depth>1",
                    classification="operational model classes, not freedoms or empirical political power",
                    coordinate_rounds=self.args.coordinate_rounds, coordinate_beam=self.args.coordinate_beam,
                    mixed_finalists=self.args.mixed_finalists,
                    shortlist=3, seeds=SEEDS, years=self.args.years, pilot_years=self.args.pilot_years,
                    pilot_paths=self.args.pilot_paths, f1_paths=self.args.f1_paths,
                    budgets={key: self.budget(item) for key, item in self.cases.items()}, budget_override=self.budget_override,
                    budget_adaptation="prospective pilot timing only; never final outcomes",
                    timing_reference_sha256=sha(self.args.timing_receipt) if self.args.timing_receipt else None,
                    timing_depth_multipliers=self.args.planning_depth_multipliers,
                    timing_hegemon_multiplier=self.args.planning_hegemon_multiplier,
                    max_workers=30, workers=self.args.workers, one_job_at_a_time=True,
                    planned_comparisons=self.planned_comparisons, bootstrap_repetitions=self.args.bootstrap_repetitions,
                    inferential_alpha=dict(combined=.05, final_effect_family=.025, refinement_error_family=.025,
                                           combination="union bound across effect and approximation-error evidence families"),
                    multiplicity="Bonferroni over prospective F2/F3/F4 comparison count; unresolved P5 resolution/tail flags retained",
                    tie_rule="relative1e-10 quantization; catastrophe ties then P5,GDP; finally canonical rule vector",
                    accuracy="64 pivotal/8 power candidates vs256/32 at same target/paths; no extrapolation of small-model error",
                    mixed_search="all3^d class sequences at main USA independent mixed-group structures,d<=3; coordinate parameter search remains heuristic",
                    final_rule="validation selects; atomic selection hash precedes final job; descriptive final ranks never reselect",
                    historical_archives="unchanged; no A-E re-execution")

    def selected(self, stage):
        items = [item for item in self.cases.values() if stage in item["phases"]]
        if self.args.only_case:
            requested = {item["id"] for item in self.cases.values() if any(fnmatch.fnmatchcase(item["id"], pattern) for pattern in self.args.only_case)}
            dependencies = {self.cases[key]["f3_dependency"] for key in requested if "f4" in self.cases[key]["phases"]}
            if stage in ("f2", "f3"):
                requested |= dependencies
            items = [item for item in items if item["id"] in requested]
        return items

    def plan(self):
        output = dict(schema=SCHEMA, execution_enabled=self.args.execute, epoch=self.epoch_id,
                      sources=self.pins, protocol=self.protocol(), selected_by_stage={s: [x["id"] for x in self.selected(s)] for s in ("f2", "f3", "f4")},
                      gate_requirements="root smoke+F1 source-pinned receipt; F3 requires matching F2; F4 requires baseline F3",
                      scope="planned coverage is not completed evidence", evaluation_budget=self.evaluation_plan())
        return output

    def evaluation_plan(self):
        """Count paths times policies, never report candidate count as path count."""
        stage_rows, all_rows = {}, []
        for stage in ("f2", "f3", "f4"):
            entries = []
            for item in self.selected(stage):
                c, budget = item["case"], self.budget(item)
                depth, sequences = c["depth"], len(item["class_sequences"])
                if stage == "f2":
                    n_search, n_validation, n_final = 0, 0, 3
                else:
                    initial = sum(map(len, self.candidates.values())) + max(0, sequences-3)
                    coordinate = 0 if depth == 1 else self.args.coordinate_rounds*sequences*len(OBJECTIVES)*depth*self.args.coordinate_beam
                    n_search = initial + coordinate
                    n_validation = min(n_search, sequences*len(OBJECTIVES)*3)
                    final_upper = sequences*len(OBJECTIVES)
                    if self.args.mixed_finalists == "best-per-objective" and sequences > 3:
                        final_upper = (len(FAMILIES)+1)*len(OBJECTIVES)
                    n_final = min(n_validation, final_upper)
                counts = dict(search=n_search*budget["search"], validation=n_validation*budget["validation"],
                              final=n_final*budget["final"], precision=2*n_final*budget["precision"])
                entry = dict(case_id=item["id"], profiles_upper=dict(search=n_search, validation=n_validation, final=n_final),
                             trajectory_evaluations_upper=sum(counts.values()), trajectories_by_split_upper=counts,
                             fixed_count=stage == "f2", class_sequences=sequences,
                             structural_timing_multiplier=self.args.planning_depth_multipliers[depth-1]*(self.args.planning_hegemon_multiplier if c["world"] == "hegemon" else 1.))
                entries.append(entry)
            stage_rows[stage] = dict(cases=len(entries), trajectory_evaluations_upper=sum(x["trajectory_evaluations_upper"] for x in entries),
                                    trajectories_by_split_upper={split:sum(x["trajectories_by_split_upper"][split] for x in entries) for split in ("search", "validation", "final", "precision")}, cases_detail=entries)
            all_rows.extend(entries)
        pilot = 3*self.args.pilot_paths
        f1 = 4*5*3*self.args.f1_paths
        total = sum(row["trajectory_evaluations_upper"] for row in all_rows)
        result = dict(stages=stage_rows, pilot_trajectory_evaluations=pilot, f1_trajectory_evaluations=f1,
                      f2_f3_f4_trajectory_evaluations_upper=total, all_stages_trajectory_evaluations_upper=total+pilot+f1,
                      upper_count_scope="parameter/validation/final unions can overlap and reduce counts; F2 is exact, F3/F4 are prospective upper bounds",
                      search_upper_scope="all proposed beam coordinates counted before deduplication; evaluated profiles can be substantially fewer",
                      runtime_scope="timing uses no outcome scores; exact-small F1 and pilot require their own measured times",
                      structural_multiplier_scope="declared planning scenario, unmeasured; world/deep/action-dependent costs require additional timing pilots")
        if self.timing:
            benchmark = self.timing.get("receipt", self.timing)
            wall_per_record = benchmark["seconds"]/benchmark["records"]
            scale = self.args.years/benchmark["years"] * benchmark["workers"]/self.args.workers
            rates = dict(receipt_sha256=sha(self.args.timing_receipt), source_receipt_sha256=self.timing.get("sha256"),
                         source_path=self.timing.get("path", str(self.args.timing_receipt)), case=benchmark.get("case"),
                         measured_records=benchmark["records"], measured_seconds=benchmark["seconds"], measured_workers=benchmark["workers"],
                         measured_wall_seconds_per_record=wall_per_record, linear_worker_year_scaling=scale,
                         source_revision=benchmark.get("revision"), source_input_sha256=benchmark.get("input_sha256"),
                         current_input_matches=benchmark.get("input_sha256") == self.pins["input_sha256"])
            for stage, detail in stage_rows.items():
                detail["flat_pilot_rate_hours"] = detail["trajectory_evaluations_upper"]*wall_per_record*scale/3600
                detail["declared_structural_scenario_hours"] = sum(x["trajectory_evaluations_upper"]*x["structural_timing_multiplier"] for x in detail["cases_detail"])*wall_per_record*scale/3600
            rates["flat_pilot_rate_hours"] = sum(x["flat_pilot_rate_hours"] for x in stage_rows.values())
            rates["declared_structural_scenario_hours"] = sum(x["declared_structural_scenario_hours"] for x in stage_rows.values())
            rates["limitations"] = "prospective scenario, not runtime guarantee or confidence interval; excludes auditing/bootstrap/startup; current structural sources and H/T/D behavior can differ"
            result["timing_projection"] = rates
        return result

    def journal(self, event, **details):
        self.epoch.mkdir(parents=True, exist_ok=True)
        payload = dict(event=event, utc=now(), **details)
        with (self.epoch / "journal.ndjson").open("a", encoding="utf-8") as target:
            target.write(json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n")
            target.flush()
            os.fsync(target.fileno())
        emit(event, **details)

    def freeze_protocol(self):
        protocol_path = self.output / "protocol.json"
        expected = self.protocol()
        if protocol_path.exists() and read_json(protocol_path) != expected:
            raise ValueError("prospective protocol/budget changed; choose a new output directory, preserving old results")
        if not protocol_path.exists():
            if any(path.parent.name.startswith(("f2-", "f3-", "f4-")) for path in (self.epoch/"jobs").glob("*/job.attempt*.json")):
                raise RuntimeError("main-stage jobs exist without their frozen protocol; restore original provenance")
            atomic(protocol_path, expected)

    def initialize(self):
        # Pilot/F1 evidence may precede the timing-informed budget. Freeze the
        # full prospective protocol only immediately before the first F2+ job.
        atomic(self.epoch / "prospective_protocol.draft.json", self.protocol())
        atomic(self.epoch / "source_pins.json", self.pins)
        atomic(self.epoch / "plan.json", self.plan())
        atomic(self.output / "active_epoch.json", dict(epoch=self.epoch_id, source_pins=str(self.epoch / "source_pins.json")))

    def require_gates(self):
        path = self.args.gates or self.output / "gates.json"
        if not path.is_file():
            raise RuntimeError(f"scientific smoke/F1 gate receipt missing: {path}")
        gate = read_json(path)
        for key in ("smoke_passed", "f1_passed"):
            if gate.get(key) is not True:
                raise RuntimeError(f"scientific gate {key} has not passed")
        for key in ("binary_sha256", "input_sha256", "physical_sha256", "engine_source_sha256"):
            if gate.get(key) != self.pins[key]:
                raise RuntimeError(f"scientific gate uses another {key}")
        if not gate.get("smoke_evidence") or not gate.get("f1_evidence"):
            raise RuntimeError("gate must identify actual smoke and F1 evidence")

    def assert_sources_unchanged(self):
        current = self.source_pins()
        for key in ("binary_sha256", "input_sha256", "physical_sha256", "rules_sha256", "engine_source_sha256", "audit_sources", "orchestrator_sha256"):
            if current[key] != self.pins[key]:
                raise RuntimeError(f"{key} changed during this study process; stop and restart in a separate execution epoch")

    def case_dir(self, stage, identity):
        return self.epoch / "results" / stage / identity

    def require_previous(self, stage, item):
        if stage == "f3":
            path = self.case_dir("f2", item["id"]) / "complete.json"
        elif stage == "f4":
            path = self.case_dir("f3", item["f3_dependency"]) / "complete.json"
        else:
            return
        if not path.is_file() or read_json(path).get("status") != "completed":
            raise RuntimeError(f"{stage} requires completed preceding-stage evidence: {path}")

    @staticmethod
    def process_live(receipt):
        pid = receipt.get("pid")
        if not isinstance(pid, int) or pid <= 0:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        stat = Path(f"/proc/{pid}/stat")
        if receipt.get("pid_start_ticks") is not None and stat.is_file():
            try:
                # The command field can contain spaces: split after its final ')'.
                ticks = stat.read_text().rsplit(")", 1)[1].split()[19]
                return ticks == receipt["pid_start_ticks"]
            except (OSError, IndexError):
                return True
        return True

    def finalize_job(self, directory, receipt, spec, *, elapsed=None, recovered=False):
        """Idempotently validate and seal a complete engine artifact, no rerun."""
        raw = Path(spec["output"])
        compressed = raw.with_suffix(raw.suffix + ".gz")
        engine_path = Path(str(raw) + ".receipt.json")
        engine_receipt = read_json(engine_path)
        for field in ("case", "profiles", "paths", "years", "seed", "split", "workers"):
            if engine_receipt.get(field) != spec[field]:
                raise ValueError(f"engine receipt {field} differs from its frozen job")
        for field in ("input_sha256", "physical_sha256"):
            if engine_receipt.get(field) != self.pins[field]:
                raise ValueError(f"engine receipt {field} differs from pinned input")
        if raw.exists():
            if engine_receipt.get("output_sha256") != sha(raw):
                raise ValueError("engine raw output hash mismatch")
            rows = load_raw(raw)
        elif compressed.exists():
            rows = load_raw(compressed)
        else:
            raise ValueError("complete engine output is missing")
        self.validate_rows(rows, spec, engine_receipt)
        if not compressed.exists():
            temporary = compressed.with_name(compressed.name + f".tmp.{os.getpid()}")
            with raw.open("rb") as source, temporary.open("wb") as target:
                with gzip.GzipFile(filename="", fileobj=target, mode="wb", mtime=0) as zipped:
                    shutil.copyfileobj(source, zipped, 1 << 20)
                target.flush()
                os.fsync(target.fileno())
            os.replace(temporary, compressed)
        h = hashlib.sha256()
        with gzip.open(compressed, "rb") as check:
            for chunk in iter(lambda: check.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != engine_receipt["output_sha256"]:
            raise ValueError("gzip roundtrip hash mismatch")
        resources = None
        memory_path = directory/f"resources.attempt{receipt['attempt']}.json"
        if memory_path.exists():
            for line in memory_path.read_text().splitlines():
                if line.startswith("{"):
                    resources = json.loads(line)
        receipt.update(status="completed", completed_utc=now(), seconds=engine_receipt.get("seconds") if elapsed is None else elapsed,
                       engine_receipt=engine_receipt, engine_receipt_sha256=sha(engine_path),
                       raw_gzip=compressed.name, raw_gzip_sha256=sha(compressed), raw_sha256=h.hexdigest(),
                       records=len(rows), resources=resources, memory_scope="GNU time peak child RSS" if resources else "unavailable",
                       recovered_without_engine_rerun=recovered)
        atomic(directory/"receipt.json", receipt)
        # A crash from here leaves both copies, which is safe and recoverable.
        if raw.exists():
            raw.unlink()
        self.journal("job_recovered" if recovered else "job_completed", job=receipt["id"], records=len(rows), seconds=receipt["seconds"], resources=resources)
        return rows, receipt

    def run_job(self, stage, case, profiles, paths, split, seed, *, label, years=None, context=None):
        self.assert_sources_unchanged()
        profiles = profiles_unique(profiles)
        years = self.args.years if years is None else years
        semantic = dict(stage=stage, case=case, profiles=profiles, paths=paths, years=years, split=split,
                        seed=seed, workers=self.args.workers, execution_epoch=self.epoch_id, context=context or {})
        ident = f"{stage}-{label}-{fingerprint(semantic)[:20]}"
        directory = self.epoch / "jobs" / ident
        receipt_path = directory / "receipt.json"
        if receipt_path.exists():
            old = read_json(receipt_path)
            if old.get("semantic") != semantic:
                raise ValueError("job identity collision or altered receipt")
            if old["status"] == "completed":
                raw = directory / old["raw_gzip"]
                if sha(raw) != old["raw_gzip_sha256"]:
                    raise ValueError(f"completed raw data changed: {raw}")
                return load_raw(raw), old
            if old["status"] == "failed":
                raise RuntimeError(f"job {ident} has {old['status']} receipt; preserve partials and resolve it before execution; failed jobs require changed engine/source epoch")
            if old["status"] in ("running", "prepared", "interrupted"):
                if self.process_live(old):
                    raise RuntimeError(f"job {ident} still has a live process; no duplicate launch")
                previous_job = directory/f"job.attempt{old['attempt']}.json"
                if sha(previous_job) != old["job_sha256"]:
                    raise ValueError("interrupted job specification changed")
                previous_spec = read_json(previous_job)
                previous_raw = Path(previous_spec["output"])
                if Path(str(previous_raw)+".receipt.json").is_file() and (previous_raw.is_file() or Path(str(previous_raw)+".gz").is_file()):
                    try:
                        return self.finalize_job(directory, old, previous_spec, recovered=True)
                    except BaseException as error:
                        if old.get("status") != "completed":
                            old.update(status="failed", ended_utc=now(), error=repr(error), partial_files_preserved=True)
                            atomic(receipt_path, old)
                        raise
                if old["status"] in ("running", "prepared"):
                    # The prior return code is unknown. A source change is required
                    # before retrying instead of silently replaying the same error.
                    raise RuntimeError(f"job {ident} ended without a final engine receipt; its return code is unknown, partials retained, source change required")
            attempt = int(old.get("attempt", 0)) + 1
        else:
            attempt = 1
        if self.args.max_new_jobs and self.new_jobs >= self.args.max_new_jobs:
            raise PauseStudy("prospective --max-new-jobs budget reached between jobs")
        directory.mkdir(parents=True, exist_ok=True)
        raw = directory / f"raw.attempt{attempt}.ndjson"
        spec = dict(case=case, profiles=profiles, paths=paths, years=years, seed=seed, split=split,
                    workers=self.args.workers, data=str(self.args.data.resolve()), physical=str(self.args.physical.resolve()), output=str(raw))
        job_path = directory / f"job.attempt{attempt}.json"
        atomic(job_path, spec)
        receipt = dict(schema=SCHEMA, id=ident, status="prepared", attempt=attempt, semantic=semantic,
                       source_pins=self.pins, job_sha256=sha(job_path), prepared_utc=now())
        atomic(receipt_path, receipt)
        self.new_jobs += 1
        command = [str(self.args.binary.resolve()), "-job", str(job_path)]
        memory_path = directory / f"resources.attempt{attempt}.json"
        timer = Path("/usr/bin/time")
        if timer.is_file():
            command = [str(timer), "-f", '{"peak_rss_kb":%M,"user_seconds":%U,"system_seconds":%S,"elapsed_seconds":%e}', "-o", str(memory_path), *command]
        self.journal("job_started", job=ident, case=case["id"], split=split, profiles=len(profiles), paths=paths, total_trajectory_evaluations=len(profiles)*paths, workers=self.args.workers)
        started = time.monotonic()
        process = None
        try:
            process = subprocess.Popen(command, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
            receipt.update(status="running", started_utc=now(), pid=process.pid, command=command)
            procstat = Path(f"/proc/{process.pid}/stat")
            if procstat.is_file():
                receipt["pid_start_ticks"] = procstat.read_text().rsplit(")", 1)[1].split()[19]
            atomic(receipt_path, receipt)
            select = selectors.DefaultSelector()
            logs = {}
            buffers = {}
            for name in ("stdout", "stderr"):
                pipe = getattr(process, name)
                select.register(pipe, selectors.EVENT_READ, name)
                logs[name] = (directory / f"{name}.attempt{attempt}.log").open("wb")
                buffers[name] = b""
            try:
                while select.get_map():
                    if self.args.job_timeout_seconds and time.monotonic()-started > self.args.job_timeout_seconds:
                        os.killpg(process.pid, signal.SIGTERM)
                        raise TimeoutError("prospective per-job timeout reached")
                    for key, _ in select.select(timeout=1):
                        chunk = os.read(key.fileobj.fileno(), 65536)
                        name = key.data
                        if not chunk:
                            select.unregister(key.fileobj)
                            continue
                        logs[name].write(chunk)
                        logs[name].flush()
                        buffers[name] += chunk
                        while b"\n" in buffers[name]:
                            line, buffers[name] = buffers[name].split(b"\n", 1)
                            try:
                                checkpoint = json.loads(line)
                            except (ValueError, UnicodeDecodeError):
                                continue
                            if isinstance(checkpoint, dict) and "completed" in checkpoint:
                                self.journal("job_checkpoint", job=ident, checkpoint=checkpoint)
                returncode = process.wait()
            finally:
                select.close()
                for log in logs.values():
                    log.close()
            if returncode:
                raise RuntimeError(f"engine exited {returncode}; inspect stderr.attempt{attempt}.log")
            return self.finalize_job(directory, receipt, spec, elapsed=time.monotonic()-started)
        except BaseException as error:
            if process is not None and process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
            if receipt.get("status") == "completed":
                raise
            receipt.update(status="interrupted" if isinstance(error, KeyboardInterrupt) else "failed", ended_utc=now(),
                           seconds=time.monotonic()-started, error=repr(error), traceback=traceback.format_exc(),
                           partial_files_preserved=True)
            atomic(receipt_path, receipt)
            self.journal("job_"+receipt["status"], job=ident, error=repr(error))
            raise

    @staticmethod
    def validate_rows(rows, spec, receipt):
        expected = {(p["id"], path) for p in spec["profiles"] for path in range(spec["paths"])}
        actual = {(row["profile_id"], row["path"]) for row in rows}
        if len(rows) != len(expected) or actual != expected or receipt.get("records") != len(rows):
            raise ValueError("missing, repeated, or unexpected independent path records")
        signatures = {p["id"]: p["rule_ids"] for p in spec["profiles"]}
        for row in rows:
            if row["case_id"] != spec["case"]["id"] or row["focal"] != spec["case"]["focal"] or row["split"] != spec["split"] or row["seed"] != spec["seed"] or row["rule_ids"] != signatures[row["profile_id"]] or row.get("years", spec["years"]) != spec["years"]:
                raise ValueError("raw path identity differs from frozen job")
            for field in ("gdp", "gdp_ratio", "race", "catastrophe", "will"):
                if len(row[field]) != 6 or not all(math.isfinite(x) for x in row[field]):
                    raise ValueError("invalid six-country metric array")
            for field, tolerance in (("max_mass_error", 1e-10), ("max_ledger_error", 1e-8), ("max_chip_excess", 1e-7), ("trade_net", 1e-8), ("world_transfer_net", 1e-8)):
                if field not in row or not math.isfinite(row[field]) or abs(row[field]) > tolerance:
                    raise ValueError(f"failed physical/political invariant {field}")

    def frozen_profiles(self, depth):
        return [profile([TRANSFER[family]]*depth) for family in FAMILIES]

    def precision_audit(self, stage, item, finalists, selection):
        paths = self.budget(item)["precision"]
        frozen_hash = sha(self.case_dir(stage, item["id"])/"selection.json")
        reference = dict(item["case"], pivotal_samples=256, action_candidates=32)
        coarse, cr = self.run_job(stage, item["case"], finalists, paths, "precision_base", SEEDS["precision"], label="precision64", context={"selection_sha256": frozen_hash})
        refined, rr = self.run_job(stage, reference, finalists, paths, "precision_refined", SEEDS["precision"], label="precision256", context={"selection_sha256": frozen_hash})
        contrasts = []
        for objective, choices in selection["by_case"][item["id"]].items():
            contrasts.extend((f"{item['id']}|final|{objective}|H-{pole}", objective, choices["H"], choices[pole]) for pole in ("D", "T"))
            best = selection.get("mixed_best_found", {}).get(objective)
            if best is not None and item["case"]["depth"] > 1:
                contrasts.extend((f"{item['id']}|final|{objective}|mixed-best-{family}", objective, best, pure) for family,pure in choices.items())
        pairs = sorted({tuple(sorted((a,b))) for _,_,a,b in contrasts if a != b})
        report = auditor(self.root).compare_approximations(refined, coarse, country_order=COUNTRIES, years=self.args.years,
                    contrast_pairs=pairs, planned_comparisons=self.planned_comparisons,
                    bootstrap_repetitions=self.args.bootstrap_repetitions, alpha=.025)
        report.update(reference_job=rr["id"], approximate_job=cr["id"], selection_sha256=frozen_hash,
                      independence="separate precision seed; identical selected policies and paired paths; no reselection",
                      certification="finite refinement comparison, not proof of convergence or full action-space optimality")
        atomic(self.case_dir(stage, item["id"]) / "approximation.json", report)
        by_contrast = {(row["a"], row["b"]): row for row in report["contrasts"]}
        allowances = {}
        same_target = item["case"]["depth"] == 1 and item["case"]["world"] == "independent"
        for ident, objective, a, b in contrasts:
            row = by_contrast.get((a,b), by_contrast.get((b,a)))
            if row is None and a != b:
                raise ValueError("target refinement omitted a selected class contrast")
            interval = row.get("contrast_error_intervals", {}).get(objective, {}) if row else dict(absolute_upper_bound=0., eligible_for_error_allowance=True, method="identical profile")
            point = row["contrast_absolute_errors"][objective] if row else 0.
            bound = interval.get("absolute_upper_bound", point)
            eligible = interval.get("eligible_for_error_allowance", False) and math.isfinite(bound)
            allowances[ident] = dict(absolute_error=bound if math.isfinite(bound) else point,
                units="gdp_input_units" if objective in ("gdp", "p5") else "probability", case_id=item["id"],
                scope="same_target" if same_target and eligible else "partial_target_error",
                evidence=dict(report="approximation.json", reference_job=rr["id"], approximate_job=cr["id"],
                              point_absolute_error=point, error_interval=interval,
                              limits="finite paired refinement envelope with sampling uncertainty; higher-level joint/delivery compression remains unbounded by small-model evidence"))
        atomic(self.case_dir(stage, item["id"]) / "approximation_allowances.json", allowances)
        return allowances

    def finish_case(self, stage, item, selection, finalists, earlier_rows=()):
        directory = self.case_dir(stage, item["id"])
        frozen = directory / "selection.json"
        if frozen.exists():
            old = read_json(frozen)
            comparable = lambda x: {k:v for k,v in x.items() if k != "frozen_utc"}
            if comparable(old) != comparable(selection):
                raise ValueError("frozen validation selection changed; final sample cannot be reused for reselection")
            selection = old
        else:
            for prior_path in (self.epoch/"jobs").glob("*/receipt.json"):
                prior = read_json(prior_path)
                context = prior.get("semantic", {})
                if context.get("stage") == stage and context.get("split") == "final" and context.get("case", {}).get("id") == item["id"]:
                    raise RuntimeError("a final job was prepared without its frozen selection; partial outcomes must not be used to reconstruct a new selection")
            for prior_path in (self.epoch/"jobs").glob(f"{stage}-*/job.attempt*.json"):
                prior = read_json(prior_path)
                if prior.get("split") == "final" and prior.get("case", {}).get("id") == item["id"]:
                    raise RuntimeError("final job specification exists without its frozen selection; recover original provenance instead of reselecting")
            selection = dict(selection, frozen_utc=now())
            atomic(frozen, selection)
        final_rows, receipt = self.run_job(stage, item["case"], finalists, self.budget(item)["final"], "final", SEEDS["final"] if stage != "f2" else SEEDS["transfer"], label="final", context={"selection_sha256": sha(frozen)})
        allowances = self.precision_audit(stage, item, finalists, selection)
        additional = []
        if item["case"]["depth"] > 1:
            for objective, best in selection.get("mixed_best_found", {}).items():
                for family, pure in selection["by_case"][item["id"]][objective].items():
                    additional.append(dict(case_id=item["id"], split="final", objective=objective, a=best, b=pure,
                                           id=f"{item['id']}|final|{objective}|mixed-best-{family}"))
        audited_selection = dict(selection, selection_file_sha256=sha(frozen), final_job=receipt["id"], final_started_utc=receipt.get("started_utc"))
        report = auditor(self.root).analyze_records(list(earlier_rows)+final_rows, country_order=COUNTRIES,
                    selections=audited_selection, comparisons=additional, approximation_errors=allowances,
                    planned_comparisons=self.planned_comparisons, bootstrap_repetitions=self.args.bootstrap_repetitions, alpha=.025,
                    receipt=receipt["engine_receipt"], rule_catalog=self.catalog, years=self.args.years)
        atomic(directory / "audit.json", report)
        complete = dict(status="completed", stage=stage, case_id=item["id"], source_epoch=self.epoch_id,
                        selection_sha256=sha(frozen), final_job=receipt["id"], audit_sha256=sha(directory/"audit.json"),
                        approximation_sha256=sha(directory/"approximation.json"),
                        approximation_allowances_sha256=sha(directory/"approximation_allowances.json"),
                        completed_utc=now(), verdict_scope="best found in recorded heuristic search; unresolved error/tail flags remain unresolved")
        atomic(directory / "complete.json", complete)
        self.journal("case_completed", stage=stage, case=item["id"], final_job=receipt["id"])

    def transfer_case(self, item):
        self.require_gates()
        profiles = self.frozen_profiles(item["case"]["depth"])
        selections = {objective: {family: profile([TRANSFER[family]]*item["case"]["depth"])["id"] for family in FAMILIES} for objective in OBJECTIVES}
        selection = dict(selection_split="historical_gdp_transfer", evaluation_split="final", by_case={item["id"]: selections},
                         experiment="portability of previous GDP-selected rules; not new race/tail/risk optimization",
                         prior_rule_ids=TRANSFER, source_epoch=self.epoch_id, selection_frozen_before_final=True)
        self.finish_case("f2", item, selection, profiles)

    def search_case(self, stage, item):
        self.require_gates()
        self.require_previous(stage, item)
        depth = item["case"]["depth"]
        sequences = item["class_sequences"] if stage == "f4" or depth == 1 else [f*depth for f in FAMILIES]
        budget = self.budget(item)
        pool, search_receipts = {}, []
        def evaluate(profiles, label):
            pending = [p for p in profiles_unique(profiles) if p["id"] not in pool]
            if not pending:
                return
            rows, receipt = self.run_job(stage, item["case"], pending, budget["search"], "search", SEEDS["search"], label=label)
            pool.update(group_rows(rows));search_receipts.append(receipt["id"])
        seeds = [profile([ident]*depth) for family in FAMILIES for ident in self.candidates[family]]
        seeds.extend(profile([TRANSFER[family] for family in sequence]) for sequence in sequences)
        evaluate(seeds, "search-initial")
        beams = {}
        for objective in OBJECTIVES:
            beams[objective] = {}
            for family in FAMILIES:
                homogeneous = {key: rows for key, rows in pool.items() if len(set(rows[0]["rule_ids"])) == 1 and self.family[rows[0]["rule_ids"][0]] == family}
                best = ranking(homogeneous, objective)[:self.args.coordinate_beam]
                ids = [homogeneous[key][0]["rule_ids"][0] for key in best]
                if TRANSFER[family] not in ids:
                    ids[-1] = TRANSFER[family]
                beams[objective][family] = sorted(set(ids))
        def sequence_pool(sequence):
            return {key:rows for key,rows in pool.items() if "".join(self.family[x] for x in rows[0]["rule_ids"]) == sequence}
        if depth > 1:
            for round_index in range(self.args.coordinate_rounds):
                proposals = []
                for sequence in sequences:
                    subset = sequence_pool(sequence)
                    for objective in OBJECTIVES:
                        best = subset[ranking(subset, objective)[0]][0]["rule_ids"]
                        for level, family in enumerate(sequence):
                            for ident in beams[objective][family]:
                                changed = list(best);changed[level] = ident;proposals.append(profile(changed))
                evaluate(proposals, f"coordinate-{round_index+1}")
        shortlists = {sequence: {objective: ranking(sequence_pool(sequence), objective)[:3] for objective in OBJECTIVES} for sequence in sequences}
        validation_ids = sorted({identity for goals in shortlists.values() for shortlist in goals.values() for identity in shortlist})
        validation_profiles = [profile(pool[identity][0]["rule_ids"]) for identity in validation_ids]
        validation_rows, vr = self.run_job(stage, item["case"], validation_profiles, budget["validation"], "validation", SEEDS["validation"], label="validation")
        validation = group_rows(validation_rows)
        chosen = {sequence: {objective: ranking({key:validation[key] for key in shortlists[sequence][objective]}, objective)[0] for objective in OBJECTIVES} for sequence in sequences}
        pure = {objective: {family: chosen[family*depth][objective] for family in FAMILIES} for objective in OBJECTIVES}
        mixed_sequences = [sequence for sequence in sequences if len(set(sequence)) > 1]
        mixed_best = {objective: ranking({chosen[sequence][objective]:validation[chosen[sequence][objective]] for sequence in mixed_sequences}, objective)[0] for objective in OBJECTIVES} if item["mixed_sequences"] and mixed_sequences else {}
        counts = Counter("".join(self.family[x] for x in rows[0]["rule_ids"]) for rows in pool.values())
        completeness = {sequence: dict(evaluated_profiles=counts[sequence], finite_class_space=math.prod(len(self.classes[f]) for f in sequence),
                                      fraction=counts[sequence]/math.prod(len(self.classes[f]) for f in sequence)) for sequence in sequences}
        selection = dict(selection_split="validation", evaluation_split="final", by_case={item["id"]: pure},
                         mixed_by_sequence=chosen if item["mixed_sequences"] else {}, mixed_best_found=mixed_best,
                         source_epoch=self.epoch_id, method="bounded heuristic common-rule starts plus joint coordinate beams",
                         search_candidate_profiles={key:rows[0]["rule_ids"] for key,rows in sorted(pool.items())},
                         search_jobs=search_receipts, validation_job=vr["id"], search_shortlists=shortlists,
                         parameter_beams=beams, search_completeness=completeness, paths=budget,
                         mixed_finalists=self.args.mixed_finalists,
                         selection_frozen_before_final=True, objectives_selected_separately=True)
        if self.args.mixed_finalists == "all-sequences":
            final_ids = sorted({identity for goals in chosen.values() for identity in goals.values()})
        else:
            final_ids = sorted({identity for goals in pure.values() for identity in goals.values()} | set(mixed_best.values()))
        finalists = [profile(validation[identity][0]["rule_ids"]) for identity in final_ids]
        previous = [row for rows in pool.values() for row in rows] + validation_rows
        self.finish_case(stage, item, selection, finalists, previous)

    def pilot(self):
        case = default_case(small_actors=4, id="pilot-small-nominal-USA")
        rows, receipt = self.run_job("pilot", case, self.frozen_profiles(1), self.args.pilot_paths, "pilot", SEEDS["pilot"], label="timing", years=self.args.pilot_years)
        atomic(self.epoch/"pilot_timing.json", dict(status="completed", job=receipt["id"], paths=len(rows),
                seconds=receipt["seconds"], seconds_per_path=receipt["seconds"]/len(rows), resources=receipt.get("resources"),
                extrapolation_limit="small synthetic game timing is not a large-tree performance bound", no_substantive_verdict=True))

    def f1(self):
        evidence = []
        identities = [f"F1-{gdp}-USA-d{depth}-small6" for gdp in ("nominal", "ppp") for depth in (1, 2)]
        filter_f1 = self.args.only_case and (self.args.stage == "f1" or any(fnmatch.fnmatchcase(identity, pattern) for identity in identities for pattern in self.args.only_case))
        for gdp in ("nominal", "ppp"):
            for depth in (1, 2):
                identity = f"F1-{gdp}-USA-d{depth}-small6"
                if filter_f1 and not any(fnmatch.fnmatchcase(identity, pattern) for pattern in self.args.only_case):
                    continue
                base = default_case(gdp_measure=gdp, depth=depth, width=3, grouping="mixed", small_actors=6, id=identity)
                variants = dict(reference=dict(force_approx=False,pivotal_samples=256,action_candidates=0,block_size=1,nonlinear_subproject_values=True),
                                block64=dict(force_approx=False,pivotal_samples=256,action_candidates=0,block_size=64,nonlinear_subproject_values=True),
                                linear=dict(force_approx=False,pivotal_samples=256,action_candidates=0,block_size=1,nonlinear_subproject_values=False),
                                coarse=dict(force_approx=True,pivotal_samples=64,action_candidates=8,block_size=64,nonlinear_subproject_values=False),
                                refined=dict(force_approx=True,pivotal_samples=256,action_candidates=32,block_size=64,nonlinear_subproject_values=False))
                raw, receipts = {}, {}
                for name, changes in variants.items():
                    raw[name], receipts[name] = self.run_job("f1", dict(base,**changes), self.frozen_profiles(depth), self.args.f1_paths, "f1_"+name, SEEDS["f1"], label=name)
                reports = {}
                for name in variants:
                    if name != "reference":
                        reports[name] = auditor(self.root).compare_approximations(raw["reference"],raw[name],country_order=COUNTRIES,years=self.args.years)
                block_errors = [metric.get("max_path_absolute_error",abs(metric.get("signed_error",0.))) for p in reports["block64"]["profiles"] for metric in p["metrics"].values()]
                if any(error != 0 for error in block_errors):
                    atomic(self.epoch/"results/f1"/identity/"failed_block_neutrality.json", reports["block64"])
                    raise RuntimeError("computational block size changed the fixed small political game")
                evidence.append(dict(case_id=identity, reports=reports, jobs={key:value["id"] for key,value in receipts.items()},
                                     resources={key:value.get("resources") for key,value in receipts.items()},
                                     exact_scope="finite small current coalition/action games with nonlinear physical branch oracle; not full Bellman game",
                                     gate="measured evidence; root must assess approximation before issuing source-pinned F1 gate"))
                atomic(self.epoch/"results/f1"/identity/"evidence.json", evidence[-1])
        if not evidence:
            raise ValueError("no F1 cases matched --only-case")
        atomic(self.epoch/"results/f1/complete.json", dict(status="completed", source_epoch=self.epoch_id,
                coverage=[x["case_id"] for x in evidence], full_coverage=len(evidence)==4,
                no_large_target_certification=True, root_gate_not_automatically_issued=True))

    def run(self):
        self.initialize()
        stages = ("pilot","f1","f2","f3","f4") if self.args.stage == "all" else (self.args.stage,)
        if self.args.stage == "all":
            try:
                self.require_gates()
                stages = ("f2", "f3", "f4")
                self.journal("existing_smoke_f1_evidence_reused", gate=str(self.args.gates or self.output/"gates.json"))
            except RuntimeError:
                pass
        for stage in stages:
            if stage == "pilot":
                self.pilot();continue
            if stage == "f1":
                self.f1()
                if self.args.stage == "all":
                    try:
                        self.require_gates()
                    except RuntimeError as error:
                        raise PauseStudy("F1 evidence prepared; a source-matched root smoke/F1 scientific gate is required before F2") from error
                continue
            selected = self.selected(stage)
            if not selected:
                if self.args.stage == "all" and self.args.only_case:
                    continue
                raise ValueError(f"no {stage} cases matched --only-case")
            self.require_gates()
            self.freeze_protocol()
            self.journal("stage_started", stage=stage, requested_cases=len(selected), trajectory_evaluations_upper=self.evaluation_plan()["stages"][stage]["trajectory_evaluations_upper"])
            for item in selected:
                done = self.case_dir(stage,item["id"])/"complete.json"
                if done.exists() and read_json(done).get("status") == "completed":
                    record = read_json(done)
                    for name, key in (("selection.json","selection_sha256"),("audit.json","audit_sha256"),("approximation.json","approximation_sha256"),("approximation_allowances.json","approximation_allowances_sha256")):
                        if sha(done.parent/name) != record[key]:
                            raise ValueError(f"completed case evidence changed: {done.parent/name}")
                    continue
                if stage == "f2":
                    self.transfer_case(item)
                else:
                    self.search_case(stage,item)
                finished = sum((self.case_dir(stage, other["id"])/"complete.json").exists() and read_json(self.case_dir(stage, other["id"])/"complete.json").get("status") == "completed" for other in selected)
                self.journal("stage_progress", stage=stage, completed_cases=finished, requested_cases=len(selected))
            total = sum(stage in item["phases"] for item in self.cases.values())
            covered = [item["id"] for item in self.cases.values() if stage in item["phases"] and (self.case_dir(stage,item["id"])/"complete.json").exists() and read_json(self.case_dir(stage,item["id"])/"complete.json").get("status") == "completed"]
            atomic(self.epoch/"stages"/(stage+".json"), dict(status="completed", covered=covered, requested=[x["id"] for x in selected], full_coverage=len(covered)==total,
                    source_epoch=self.epoch_id, completed_utc=now(), subset_scope=bool(self.args.only_case)))


def main(argv=None):
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stage",choices=("pilot","f1","f2","f3","f4","all"),default="all")
    parser.add_argument("--only-case",action="append",default=[],help="repeatable fnmatch pattern over stable case IDs")
    parser.add_argument("--binary",type=Path,default=root/"recursive-f")
    parser.add_argument("--data",type=Path,default=root/"inputs/empirical.json")
    parser.add_argument("--physical",type=Path,default=root/"inputs/physical_reference.json")
    parser.add_argument("--rules",type=Path,default=root/"inputs/rules.json")
    parser.add_argument("--output",type=Path,default=root/"out/study")
    parser.add_argument("--gates",type=Path)
    parser.add_argument("--budget-file",type=Path)
    parser.add_argument("--timing-receipt",type=Path,help="existing full-actor pilot receipt or {path,sha256,receipt} snapshot; used only for prospective timing")
    parser.add_argument("--planning-depth-multipliers",type=lambda x:[float(v) for v in x.split(",")],default=[1.,2.,4.,8.],help="explicit unmeasured runtime scenario for depths1..4, default1,2,4,8")
    parser.add_argument("--planning-hegemon-multiplier",type=float,default=2.,help="explicit unmeasured multiplier for world-parent scenarios")
    parser.add_argument("--workers",type=int,default=30)
    parser.add_argument("--years",type=int,default=60)
    parser.add_argument("--pilot-years",type=int,default=6)
    parser.add_argument("--pilot-paths",type=int,default=2)
    parser.add_argument("--f1-paths",type=int,default=16)
    parser.add_argument("--search-paths",type=int,default=4)
    parser.add_argument("--validation-paths",type=int,default=16)
    parser.add_argument("--final-paths",type=int,default=128)
    parser.add_argument("--baseline-final-paths",type=int,default=1024)
    parser.add_argument("--precision-paths",type=int,default=16)
    parser.add_argument("--coordinate-beam",type=int,choices=(2,3,4),default=3)
    parser.add_argument("--coordinate-rounds",type=int,default=2)
    parser.add_argument("--mixed-finalists",choices=("best-per-objective", "all-sequences"),default="best-per-objective",help="search/validate all class sequences; final uses pure-family finalists plus best mixed per objective by default")
    parser.add_argument("--bootstrap-repetitions",type=int,default=4000)
    parser.add_argument("--job-timeout-seconds",type=float,default=0)
    parser.add_argument("--max-new-jobs",type=int,default=0)
    parser.add_argument("--execute",action="store_true",help="actually launch simulations after scientific gates")
    parser.add_argument("--plan",action="store_true",help="explicitly request the default plan-only mode")
    parser.add_argument("--list-cases",action="store_true")
    parser.add_argument("--plan-output",type=Path)
    args = parser.parse_args(argv)
    if args.plan and args.execute:
        parser.error("--plan and --execute are mutually exclusive")
    if not 1<=args.workers<=30 or not 1<=args.years<=60 or not 1<=args.pilot_years<=60:
        parser.error("workers must be1..30 and horizons1..60")
    if min(args.pilot_paths,args.f1_paths,args.search_paths,args.validation_paths,args.final_paths,args.baseline_final_paths,args.precision_paths)<2 or args.coordinate_rounds<0:
        parser.error("each sample needs>=2 paths; coordinate rounds must be nonnegative")
    if len(args.planning_depth_multipliers) != 4 or any(not math.isfinite(x) or x <= 0 for x in args.planning_depth_multipliers) or not math.isfinite(args.planning_hegemon_multiplier) or args.planning_hegemon_multiplier <= 0:
        parser.error("timing scenario needs four finite positive depth multipliers and a positive hegemon multiplier")
    if args.job_timeout_seconds < 0 or args.max_new_jobs < 0 or args.bootstrap_repetitions < 2:
        parser.error("timeouts/job limits must be nonnegative; bootstrap repetitions must be>=2")
    study = Study(args)
    matchable = list(study.cases) + [f"F1-{gdp}-USA-d{depth}-small6" for gdp in ("nominal", "ppp") for depth in (1, 2)] + ["pilot-small-nominal-USA"]
    if any(not any(fnmatch.fnmatchcase(identity, pattern) for identity in matchable) for pattern in args.only_case):
        parser.error("--only-case contains a pattern that matches no declared case")
    if args.list_cases:
        for item in study.cases.values():
            print(json.dumps(dict(id=item["id"],phases=item["phases"],tags=item["tags"],aliases=item["aliases"],class_sequences=item["class_sequences"],budget=study.budget(item))))
        return 0
    if args.plan_output:
        atomic(args.plan_output,study.plan())
    if not args.execute:
        budget = study.evaluation_plan()
        emit("plan_only",source_base=SOURCE_BASE,source_pins=study.pins,
             cases_by_phase={s:len(study.selected(s)) for s in ("f2","f3","f4")},
             candidates_by_class={k:len(v) for k,v in study.candidates.items()},
             planned_comparisons=study.planned_comparisons,
             trajectory_evaluations_upper=budget["all_stages_trajectory_evaluations_upper"],
             stages={k:{field:value for field,value in v.items() if field != "cases_detail"} for k,v in budget["stages"].items()},
             timing_projection=budget.get("timing_projection"),
             instruction="No simulations launched. Use --execute after the documented scientific gates.")
        return 0
    if not args.binary.is_file():
        parser.error("compiled experiment binary is missing")
    # One runner for this model directory, including across output epochs.
    import fcntl
    lock_path = root/".study-execution.lock"
    with lock_path.open("a+") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("another study runner owns the model execution lock; maximum30 total workers")
        try:
            study.run()
        except PauseStudy as error:
            study.journal("study_paused",reason=str(error));return 3
        except BaseException as error:
            study.journal("study_incomplete",error=repr(error));raise
    emit("requested_scope_completed",epoch=study.epoch_id,stage=args.stage,only_case=args.only_case)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
