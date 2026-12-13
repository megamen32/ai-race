#!/usr/bin/env python3
"""Independent F1 paired precision protocol. Default is planning, never execution.

Reuses run_study's sealed jobs, recovery and process handling; imports no engine.
Execution requires a frozen build receipt and uses the same study process lock.
No H winner or F1 scientific gate is automatically certified by this harness.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import math
from pathlib import Path
import sys

import run_study as runner

ROOT=Path(__file__).resolve().parents[1]
SEED=20261213041
SUITES=("exact-small","large-d1","large-d2","coverage","noise")


def f1_epoch_id(pins,harness_sha256,protocol):
    # A later documentation/result commit does not change the pinned executable
    # experiment. Keep checkout HEAD as provenance, not as execution identity.
    scientific_pins={key:value for key,value in pins.items() if key!="actual_checkout_revision"}
    return runner.fingerprint(dict(pins=scientific_pins,harness=harness_sha256,protocol=protocol))[:20]


def manifest_cases(args):
    out=[]
    requested=set(args.suite or SUITES)
    def add(identity,base,paths,arms,pairs,kind,scope):
        profiles=[runner.profile([rule]*base["depth"]) for rule in runner.TRANSFER.values()]
        if kind=="exact_small" and base["depth"]==2:
            profiles += [runner.profile([563,75]),runner.profile([75,0])]
        for arm in arms.values():
            arm.setdefault("workers",args.workers)
        out.append(dict(id=identity,case=dict(base,id=identity),paths=paths,profiles=profiles,
                        arms=arms,pairs=pairs,kind=kind,error_scope=scope))
    for measure in args.measure:
        if "exact-small" in requested:
            for depth in (1,2):
                base=runner.default_case(gdp_measure=measure,depth=depth,width=3,grouping="mixed",small_actors=6)
                exact=dict(force_approx=False,pivotal_samples=512,action_candidates=0,coup_grid=33,
                           block_size=1,nonlinear_subproject_values=True,trace_state_digest=True)
                arms={"exact":dict(changes=exact),"block64":dict(changes=dict(exact,block_size=64)),
                      "worker_replay":dict(changes=exact,workers=1),
                      "approx64":dict(changes=dict(exact,force_approx=True,pivotal_samples=64,action_candidates=8,coup_grid=9,block_size=64)),
                      "approx256":dict(changes=dict(exact,force_approx=True,pivotal_samples=256,action_candidates=32,block_size=64)),
                      "linear":dict(changes=dict(exact,nonlinear_subproject_values=False))}
                add(f"F1-small-{measure}-USA-d{depth}",base,args.small_paths,arms,
                    [["exact",key] for key in arms if key!="exact"],"exact_small","small_reference_only")
        if "large-d1" in requested:
            base=runner.default_case(gdp_measure=measure,depth=1,width=5,grouping="interest")
            arms={"coarse64":dict(changes={}),
                  "refined256":dict(changes=dict(pivotal_samples=256,action_candidates=32,coup_grid=33)),
                  "refined512":dict(changes=dict(pivotal_samples=512,action_candidates=32,coup_grid=33))}
            add(f"F1-large-{measure}-USA-d1",base,args.large_paths,arms,
                [["refined512","coarse64"],["refined512","refined256"],["refined256","coarse64"]],
                "large_precision","same_measured_target_refinement")
        if "large-d2" in requested:
            base=runner.default_case(gdp_measure=measure,depth=2,width=3,grouping="mixed",
                                     pivotal_samples=256,action_candidates=32,coup_grid=33)
            arms={"linear":dict(changes={}),"nonlinear":dict(changes=dict(nonlinear_subproject_values=True))}
            add(f"F1-large-{measure}-USA-d2-oracle",base,args.nonlinear_paths,arms,
                [["nonlinear","linear"]],"nonlinear_refinement","partial_target_error")
        if "coverage" in requested:
            base=runner.default_case(gdp_measure=measure,pivotal_samples=256,action_candidates=32,coup_grid=33)
            arms={f"coverage{value}":dict(changes=dict(coverage=value/100)) for value in (50,80,90)}
            add(f"F1-coverage-{measure}-USA-d1",base,args.large_paths,arms,
                [["coverage90","coverage50"],["coverage90","coverage80"]],
                "coverage_same_game","same_measured_target_refinement")
        if "noise" in requested:
            base=runner.default_case(gdp_measure=measure)
            arms={f"rho{value}":dict(changes=dict(interest_correlation=value/100)) for value in (0,20,80)}
            add(f"F1-correlation-{measure}-USA-d1",base,args.noise_paths,arms,
                [["rho20","rho0"],["rho20","rho80"]],"model_sensitivity","not_a_numerical_error_allowance")
    if args.only_case:
        out=[item for item in out if any(fnmatch.fnmatchcase(item["id"],p) for p in args.only_case)]
    if not out:
        raise ValueError("no F1 cases matched the requested suite/measure/filter")
    return out


def semantic_record_differences(reference,other):
    """Strict deterministic-output check, not a claim about unreported state."""
    def keyed(rows):
        return {(r["profile_id"],r["seed"],r["path"]):r for r in rows}
    a,b=keyed(reference),keyed(other)
    if a.keys()!=b.keys():
        raise ValueError("deterministic replay path identities differ")
    ignored={"split","elapsed_ms"}
    fields={}
    for key in sorted(a):
        for field in (a[key].keys()|b[key].keys())-ignored:
            if a[key].get(field)!=b[key].get(field):
                fields[field]=fields.get(field,0)+1
    return dict(compared_paths=len(a),different_fields=fields,exact_output_agreement=not fields,
                ignored_fields=sorted(ignored),state_scope="all recorded path outputs; internal state only when state_digest is supplied")


class F1Study(runner.Study):
    def __init__(self,args):
        super().__init__(args)
        self.f1_cases=manifest_cases(args)
        self.f1_source_sha=runner.sha(__file__)
        self.f1_protocol=dict(schema="recursive-f-independent-f1/1",years=args.years,seed=SEED,
            cases=self.f1_cases,alpha=args.alpha,bootstrap_repetitions=args.bootstrap_repetitions,
            exact_scope="finite small current coalition/action/coup games with nonlinear physical branch oracle; not a 60-year Bellman solution",
            large_scope="finite same-target precision and delivery-oracle refinements; no uniform remaining-error proof",
            noise_scope="correlation changes the modeled joint shocks and is a sensitivity experiment, never a numerical allowance",
            block_scope="computation block and worker count must preserve every recorded outcome exactly",
            state_scope="all complete pathwise engine states remain owned by the engine; terminal outputs do not establish joint intermediate-state equality",
            expected_p5_tail_counts=dict(small=.05*args.small_paths,large=.05*args.large_paths,nonlinear=.05*args.nonlinear_paths),
            gate_scope="measurement completion does not issue the scientific F1 gate or certify an H advantage")
        self.f1_protocol["planned_objective_comparisons"]=sum(4*(len(x["profiles"])*(len(x["profiles"])-1)//2)*len(x["pairs"]) for x in self.f1_cases if x["kind"]!="model_sensitivity")
        self.epoch_id=f1_epoch_id(self.pins,self.f1_source_sha,self.f1_protocol)
        self.epoch=self.output/"epochs"/self.epoch_id
        self.build=runner.read_json(args.build_receipt) if args.build_receipt else None

    def assert_sources_unchanged(self):
        super().assert_sources_unchanged()
        if runner.sha(__file__)!=self.f1_source_sha:
            raise RuntimeError("F1 harness changed during execution; a new source epoch is required")
        if self.build:
            self.verify_build()

    def verify_build(self):
        if not self.build or not self.args.build_receipt:
            raise RuntimeError("execution requires --build-receipt for the frozen binary")
        if runner.read_json(self.args.build_receipt)!=self.build:
            raise RuntimeError("frozen build receipt changed")
        for key in ("binary_sha256","engine_source_sha256","input_sha256","physical_sha256"):
            if self.build.get(key)!=self.pins[key]:
                raise RuntimeError(f"frozen build {key} differs from actual F1 source/input/binary")
        if self.build.get("engine_sources")!=self.pins["engine_sources"]:
            raise RuntimeError("frozen build individual source hashes differ")
        revision=self.build.get("revision","")
        if len(revision)!=40 or any(c not in "0123456789abcdef" for c in revision.lower()):
            raise RuntimeError("F1 frozen build receipt needs its exact Git revision")

    def finalize_job(self,directory,receipt,spec,**kwargs):
        if self.build:
            engine=runner.read_json(Path(spec["output"]+".receipt.json"))
            if engine.get("revision")!=self.build["revision"]:
                raise ValueError("engine reported a revision other than the frozen F1 build")
        return super().finalize_job(directory,receipt,spec,**kwargs)

    def plan(self):
        return dict(schema="recursive-f-independent-f1-plan/1",execution_enabled=self.args.execute,
                    epoch=self.epoch_id,source_pins=self.pins,harness_sha256=self.f1_source_sha,
                    protocol=self.f1_protocol,build_receipt_sha256=runner.sha(self.args.build_receipt) if self.args.build_receipt else None,
                    jobs=sum(len(x["arms"]) for x in self.f1_cases),
                    trajectory_evaluations=sum(len(x["arms"])*len(x["profiles"])*x["paths"] for x in self.f1_cases),
                    world_cases=0,large_target_certification=False)

    def run(self):
        self.verify_build()
        protocol_path=self.output/"f1_protocol.json"
        if protocol_path.exists() and runner.read_json(protocol_path)!=self.f1_protocol:
            raise ValueError("F1 protocol changed; choose another output directory and preserve prior evidence")
        runner.atomic(protocol_path,self.f1_protocol)
        runner.atomic(self.epoch/"source_pins.json",self.pins)
        runner.atomic(self.epoch/"plan.json",self.plan())
        evidence=[]
        audit=runner.auditor(self.root)
        for item in self.f1_cases:
            raw,receipts={},{}
            for arm,settings in item["arms"].items():
                original_workers=self.args.workers
                self.args.workers=settings["workers"]
                try:
                    raw[arm],receipts[arm]=self.run_job("f1",dict(item["case"],**settings["changes"]),
                        item["profiles"],item["paths"],"f1_"+arm,SEED,label=item["id"]+"-"+arm,
                        context=dict(protocol_sha256=runner.fingerprint(self.f1_protocol),arm=arm))
                finally:
                    self.args.workers=original_workers
                if receipts[arm]["engine_receipt"].get("revision")!=self.build["revision"]:
                    raise ValueError("completed F1 artifact has another engine revision")
                # Checks receipt tolerances and every full-world first-hit credit.
                summary=audit.analyze_records(raw[arm],receipt=receipts[arm]["engine_receipt"],
                    rule_catalog=self.catalog,years=self.args.years)
                runner.atomic(self.epoch/"results/f1"/item["id"]/(arm+"-summary.json"),summary)
            comparisons={}
            invariance={}
            for reference,approximate in item["pairs"]:
                label=reference+"--"+approximate
                if item["kind"]=="model_sensitivity":
                    r,a=runner.group_rows(raw[reference]),runner.group_rows(raw[approximate])
                    comparisons[label]=dict(scope="modeled-correlation sensitivity, not numerical error",profiles={
                        p:{goal:audit.compare_records(a[p],r[p],objective=goal,
                            alpha=self.args.alpha/(len(item["profiles"])*len(item["pairs"])*4),
                            bootstrap_repetitions=self.args.bootstrap_repetitions) for goal in runner.OBJECTIVES} for p in r})
                else:
                    comparisons[label]=audit.compare_approximations(raw[reference],raw[approximate],years=self.args.years,
                        alpha=self.args.alpha,planned_comparisons=self.f1_protocol["planned_objective_comparisons"],
                        bootstrap_repetitions=self.args.bootstrap_repetitions)
                    comparisons[label]["error_scope"]=item["error_scope"]
                if approximate in ("block64","worker_replay"):
                    invariance[label]=semantic_record_differences(raw[reference],raw[approximate])
            result=dict(case_id=item["id"],kind=item["kind"],error_scope=item["error_scope"],
                comparison_reports=comparisons,deterministic_checks=invariance,
                jobs={name:r["id"] for name,r in receipts.items()},resources={name:r.get("resources") for name,r in receipts.items()},
                measured_paths_per_profile=item["paths"],source_epoch=self.epoch_id,source_revision=self.build["revision"],
                state_digest_present=all("state_digest" in r for rows in raw.values() for r in rows),
                completed=True,automatic_scientific_gate=False)
            runner.atomic(self.epoch/"results/f1"/item["id"]/"evidence.json",result)
            if any(not x["exact_output_agreement"] for x in invariance.values()):
                raise RuntimeError("F1 computational block/worker replay changed recorded outcomes; evidence preserved")
            evidence.append(dict(case_id=item["id"],evidence_sha256=runner.sha(self.epoch/"results/f1"/item["id"]/"evidence.json")))
            self.journal("f1_case_audited",case=item["id"],paths_per_profile=item["paths"],arms=len(item["arms"]),automatic_gate=False)
        runner.atomic(self.epoch/"results/f1/complete.json",dict(status="measurement_completed",cases=evidence,
            source_epoch=self.epoch_id,source_revision=self.build["revision"],f1_passed_not_automatically_issued=True,
            approximation_scope="same measured fixed-policy structures only; no uniform game or all-policy bound"))


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--suite",action="append",choices=SUITES)
    p.add_argument("--measure",action="append",choices=("nominal","ppp"))
    p.add_argument("--only-case",action="append",default=[])
    p.add_argument("--binary",type=Path,default=ROOT/"recursive-f")
    p.add_argument("--build-receipt",type=Path)
    p.add_argument("--data",type=Path,default=ROOT/"inputs/empirical.json")
    p.add_argument("--physical",type=Path,default=ROOT/"inputs/physical_reference.json")
    p.add_argument("--rules",type=Path,default=ROOT/"inputs/rules.json")
    p.add_argument("--output",type=Path,default=ROOT/"out/f1-independent")
    p.add_argument("--plan-output",type=Path)
    p.add_argument("--years",type=int,default=60)
    p.add_argument("--workers",type=int,default=6)
    p.add_argument("--small-paths",type=int,default=32)
    p.add_argument("--large-paths",type=int,default=128)
    p.add_argument("--nonlinear-paths",type=int,default=32)
    p.add_argument("--noise-paths",type=int,default=32)
    p.add_argument("--bootstrap-repetitions",type=int,default=4000)
    p.add_argument("--alpha",type=float,default=.05)
    p.add_argument("--max-new-jobs",type=int,default=0)
    p.add_argument("--job-timeout-seconds",type=float,default=0)
    p.add_argument("--execute",action="store_true")
    return p


def main(argv=None):
    p=parser();args=p.parse_args(argv)
    args.measure=args.measure or ["nominal"]
    args.budget_file=None;args.timing_receipt=None
    if not 1<=args.workers<=30 or not 1<=args.years<=60:
        p.error("workers1..30 and years1..60 required")
    if min(args.small_paths,args.large_paths,args.nonlinear_paths,args.noise_paths)<2 or args.bootstrap_repetitions<100:
        p.error("each sample needs>=2 paths and bootstrap>=100")
    if not 0<args.alpha<1 or args.max_new_jobs<0 or args.job_timeout_seconds<0 or not math.isfinite(args.job_timeout_seconds):
        p.error("valid alpha, nonnegative job/time limits required")
    study=F1Study(args)
    if args.plan_output:
        runner.atomic(args.plan_output,study.plan())
    if not args.execute:
        plan=study.plan()
        runner.emit("f1_plan_only",epoch=study.epoch_id,cases=len(study.f1_cases),jobs=plan["jobs"],
                    trajectory_evaluations=plan["trajectory_evaluations"],workers=args.workers,
                    planned_objective_comparisons=study.f1_protocol["planned_objective_comparisons"],
                    instruction="No simulations launched. Execution requires the frozen build receipt and coordinated server allocation.")
        return 0
    if not args.binary.is_file() or not args.build_receipt:
        p.error("execution requires the compiled binary and frozen --build-receipt")
    import fcntl
    with (ROOT/".study-execution.lock").open("a+") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("another runner owns the model execution lock")
        try:
            study.run()
        except runner.PauseStudy as error:
            study.journal("f1_paused",reason=str(error));return 3
        except BaseException as error:
            study.journal("f1_incomplete",error=repr(error));raise
    runner.emit("f1_measurement_scope_completed",epoch=study.epoch_id,automatic_scientific_gate=False)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
