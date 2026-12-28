#!/usr/bin/env python3
"""Portable paired runtime/output check. This program never creates an F1 gate.

Run the preserved eight-case, twenty-record, sixty-year matrix against two
explicit binaries. Only the elapsed_ms value is removed from raw record bytes.
No shell, network, service control, parameter search, or source mutation.
"""
import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

try:
    import resource
except ImportError:  # CPU accounting is optional outside POSIX.
    resource = None


SPECS = (
    ("linear-independent-nominal-d1", "nominal", "independent", 1, False, 0, [[563], [0], [75], [12]]),
    ("linear-independent-ppp-d1", "ppp", "independent", 1, False, 0, [[563], [0], [75], [12]]),
    ("linear-hegemon-nominal-d1", "nominal", "hegemon", 1, False, 0, [[563], [0], [75]]),
    ("linear-hegemon-ppp-d1", "ppp", "hegemon", 1, False, 0, [[563], [0], [75]]),
    ("linear-independent-nominal-d3", "nominal", "independent", 3, False, 0, [[75, 75, 75], [75, 12, 563]]),
    ("linear-independent-nominal-d4", "nominal", "independent", 4, False, 0, [[75, 12, 563, 0]]),
    ("nonlinear-independent-ppp-d2", "ppp", "independent", 2, True, 6, [[75, 75], [12, 12]]),
    ("nonlinear-independent-nominal-d2", "nominal", "independent", 2, True, 6, [[75, 75]]),
)
ELAPSED = re.compile(rb'("elapsed_ms"\s*:\s*)-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?(?=\s*[,}])')
DIGEST = re.compile(r"[0-9a-f]{64}\Z")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def read_json(raw):
    def invalid(value):
        raise ValueError(f"nonfinite JSON constant: {value}")
    return json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid)


def write_json(path, value):
    """Atomic publication of this run's status; no existing run is overwritten."""
    path = Path(path)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as handle:
        temporary = Path(handle.name)
        json.dump(value, handle, indent=2, allow_nan=False)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def resolve_input(value, template_path):
    if not isinstance(value, str) or not value:
        raise ValueError("template data and physical must name files")
    path = Path(value).expanduser()
    return (path if path.is_absolute() else template_path.parent / path).resolve(strict=True)


def make_cases(template):
    if not isinstance(template, dict) or not isinstance(template.get("case"), dict):
        raise ValueError("template must contain a case object")
    if template.get("years") != 60:
        raise ValueError("this preserved comparison matrix requires a sixty-year template")
    if type(template.get("seed")) is not int or template["seed"] < 0:
        raise ValueError("template must declare its nonnegative integer CRN seed")
    cases = []
    for name, measure, world, depth, nonlinear, small, vectors in SPECS:
        job = copy.deepcopy(template)
        job.update(paths=1, workers=1, profiles=[
            {"id": "p-" + "-".join(f"{rule:04d}" for rule in vector), "rule_ids": vector[:]}
            for vector in vectors
        ])
        job["case"].update(
            id="performance-" + name, gdp_measure=measure, world=world,
            world_leader="USA", depth=depth, width=3 if depth > 1 else 5,
            grouping="mixed" if depth > 1 else "interest", small_actors=small,
            nonlinear_subproject_values=nonlinear, pivotal_samples=64,
            action_candidates=8, coup_grid=9, block_size=64,
            trace_state_digest=True,
        )
        cases.append((name, job))
    return cases


def normalized_record(line):
    raw = line.strip()
    record = read_json(raw)
    if not isinstance(record, dict):
        raise ValueError("NDJSON record must be an object")
    elapsed = record.get("elapsed_ms")
    if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < 0:
        raise ValueError("missing or invalid elapsed_ms")
    if not isinstance(record.get("state_digest"), str) or not DIGEST.fullmatch(record["state_digest"]):
        raise ValueError("missing complete state_digest")
    if type(record.get("path")) is not int or not isinstance(record.get("profile_id"), str):
        raise ValueError("missing typed path/profile identity")
    normalized, count = ELAPSED.subn(rb'\g<1>0', raw)
    if count != 1:
        raise ValueError("elapsed_ms must appear exactly once")
    return record, normalized


def load_records(path, job):
    expected = {(profile["id"], number) for profile in job["profiles"] for number in range(job["paths"])}
    records = {}
    for number, line in enumerate(Path(path).read_bytes().splitlines(), 1):
        if not line.strip():
            raise ValueError(f"blank record at line {number}")
        record, normalized = normalized_record(line)
        key = (record["profile_id"], record["path"])
        if key in records:
            raise ValueError(f"duplicate record {key}")
        if record.get("years") != job["years"] or record.get("seed") != job["seed"] or record.get("case_id") != job["case"]["id"]:
            raise ValueError(f"record context differs from job: {key}")
        records[key] = normalized
    if records.keys() != expected:
        raise ValueError(f"record coverage differs: expected {len(expected)}, got {len(records)}")
    return records


def verify_pins(pins):
    for path, digest in pins.items():
        if sha(path) != digest:
            raise ValueError(f"input or binary changed during comparison: {path}")


def usage_snapshot():
    if resource is None:
        return None
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime, usage.ru_maxrss


def run_arm(binary, job, job_path, log_path, output, timeout, gogc):
    write_json(job_path, job)
    before = usage_snapshot()
    started = time.monotonic()
    with log_path.open("x", encoding="utf-8") as log:
        completed = subprocess.run(
            [str(binary), "-job", str(job_path)], cwd=str(output),
            env=dict(os.environ, GOGC=str(gogc)), stdout=log,
            stderr=subprocess.STDOUT, timeout=timeout, check=False,
        )
    after = usage_snapshot()
    timing = {
        "wall_seconds": time.monotonic() - started,
        "cpu_seconds": None if before is None else after[0] - before[0],
        "returncode": completed.returncode,
        # RUSAGE_CHILDREN reports a cumulative high-water mark, not per-arm RSS.
        "peak_rss_cumulative_native_units": None if after is None else after[1],
    }
    if completed.returncode:
        raise RuntimeError(f"{job_path.stem} failed with {completed.returncode}; log preserved")
    return timing, load_records(job["output"], job)


def ratio(numerator, denominator):
    return None if numerator is None or denominator is None or denominator <= 0 else numerator / denominator


def execute(args):
    baseline = args.baseline.expanduser().resolve(strict=True)
    candidate = args.candidate.expanduser().resolve(strict=True)
    template_path = args.template.expanduser().resolve(strict=True)
    for path in (baseline, candidate):
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError(f"binary is not an executable file: {path}")
    template = read_json(template_path.read_bytes())
    # Resolve relative data paths from the supplied template, not this script
    # or the caller's current working directory. No host paths are embedded.
    for key in ("data", "physical"):
        template[key] = str(resolve_input(template.get(key), template_path))
    cases = make_cases(template)
    output = args.output.expanduser().resolve()
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("--output must be a new or empty directory; earlier evidence is preserved")
    output.mkdir(parents=True, exist_ok=True)
    pins = {str(path): sha(path) for path in (baseline, candidate, template_path, Path(template["data"]), Path(template["physical"]))}
    plan = {
        "schema": "recursive-exact-benchmark/1", "role": "performance and exact output parity only; no F1 gate",
        "paths_per_profile": 1, "years": 60, "workers": 1, "gogc": args.gogc,
        "cases": [{"name": name, "job": job} for name, job in cases],
        "baseline": str(baseline), "candidate": str(candidate), "source_pins": pins,
        "platform": sys.platform, "python": sys.version,
        "comparison": "raw bytes after replacing only elapsed_ms numeric value with0",
    }
    write_json(output / "matrix-plan.json", plan)
    if args.plan_only:
        return {"status": "planned_only", "cases": len(cases), "records": 20, "model_jobs_started": 0}
    results = []
    active = None
    try:
        for name, source in cases:
            timings, records = {}, {}
            for label, binary in (("baseline", baseline), ("candidate", candidate)):
                active = f"{name}/{label}"
                verify_pins(pins)
                job = copy.deepcopy(source)
                job["output"] = str(output / f"{name}-{label}.ndjson")
                timings[label], records[label] = run_arm(
                    binary, job, output / f"{name}-{label}.job.json", output / f"{name}-{label}.log",
                    output, args.timeout, args.gogc,
                )
                verify_pins(pins)
            left, right = records["baseline"], records["candidate"]
            if left.keys() != right.keys():
                raise ValueError(f"different coverage in {name}")
            unequal = [key for key in left if left[key] != right[key]]
            result = {
                "case": name, "records": len(left), "all_record_bytes_except_elapsed_equal": not unequal,
                "unequal_records": unequal, "timings": timings,
                "cpu_speedup": ratio(timings["baseline"]["cpu_seconds"], timings["candidate"]["cpu_seconds"]),
                "wall_speedup": ratio(timings["baseline"]["wall_seconds"], timings["candidate"]["wall_seconds"]),
                "record_hashes": {str(key): hashlib.sha256(value).hexdigest() for key, value in right.items()},
            }
            results.append(result)
            write_json(output / "matrix-progress.json", {"completed_cases": len(results), "planned_cases": len(cases), "results": results})
            print(json.dumps({key: value for key, value in result.items() if key != "record_hashes"}), flush=True)
            if unequal:
                raise RuntimeError(f"scientific byte parity failed in {name}")
        verify_pins(pins)
        result = {"completed": True, "cases": len(cases), "records": sum(row["records"] for row in results), "all_equal": True, "results": results}
        write_json(output / "matrix-complete.json", result)
        return {"status": "completed", "cases": result["cases"], "records": result["records"], "all_equal": True}
    except Exception as error:
        write_json(output / "matrix-failed.json", {"completed": False, "active": active, "error": str(error), "completed_cases": len(results)})
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline", "candidate", "template", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=420, help="maximum seconds per binary/case, default420")
    parser.add_argument("--gogc", type=int, default=200)
    parser.add_argument("--plan-only", action="store_true", help="write pinned plan without starting either binary")
    args = parser.parse_args(argv)
    if not math.isfinite(args.timeout) or args.timeout <= 0 or args.gogc < 1:
        parser.error("timeout and gogc must be positive finite values")
    try:
        result = execute(args)
    except Exception as error:
        print(f"benchmark_matrix: {error}", file=sys.stderr)
        return 2
    print(json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
