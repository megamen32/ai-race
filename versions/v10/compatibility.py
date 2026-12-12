#!/usr/bin/env python3
"""Replay frozen v9 comparisons without modifying v9 or reselecting a winner.

Run with the Python/NumPy runtime to be audited. A short replay preserves the
original random-tape layout by constructing all original paths before slicing.
Only files below the explicitly supplied archive directory are discovered.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import sys
import time


NOTICE = (
    "This replays archived selected v9 profiles through untouched legacy code; "
    "it is not a reduction proof for the new v10 game, a new policy search, or "
    "an equilibrium proof. Near-tied legacy decisions depend on floating-point "
    "rounding. The historical +2.0650394404% was measured in its original runtime. "
    "Do not force a match with an arbitrary tolerance or change old tie rules."
)
REQUIRED = ("manifest.json", "policy_space.npz", "training-selections.json",
            "heldout-indices.json", "heldout-selected.npy")


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text())


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def command(args, cwd=None):
    try:
        return subprocess.check_output(args, cwd=cwd, text=True, stderr=subprocess.STDOUT).strip()
    except (OSError, subprocess.CalledProcessError) as error:
        return {"unavailable": type(error).__name__}


def case_metadata(folder):
    folder = Path(folder)
    if not all((folder / f).is_file() for f in REQUIRED):
        return None
    m = read_json(folder / "manifest.json")
    if m.get("version") != "v9" or m.get("kind") != "coordination":
        return None
    n = len(m["countries"])
    horizon = int(m["forecast_horizon"])
    cost = float(m["rule_cost"])
    return {"id": f"n{n}-h{horizon}-cost{cost:g}", "directory": str(folder.resolve()),
            "countries": n, "horizon": horizon, "cost": cost,
            "valuation": m["valuation"], "rules": len(m["rules"]),
            "rule_class": m["rule_class"], "finance": m["finance"],
            "years": int(m["years"]), "paths": int(m["heldout_paths"]),
            "manifest_sha256": sha(folder / "manifest.json")}


def source_hashes(root):
    # Source files only: legacy compilation caches are deliberately excluded.
    paths = []
    for sub in ("solvers", "versions/v6", "versions/v7", "versions/v8", "versions/v9"):
        directory = root / sub
        for suffix in ("*.py", "*.cpp", "*.hpp"):
            paths.extend(directory.rglob(suffix))
    for name in ("requirements.txt", "requirements-solver.txt"):
        if (root / name).is_file():
            paths.append(root / name)
    return {str(p.relative_to(root)): sha(p) for p in sorted(set(paths))}


def runtime(root, np, scipy):
    return {"python": sys.version, "executable": sys.executable,
            "numpy": np.__version__, "scipy": scipy.__version__,
            "platform": platform.platform(), "machine": platform.machine(),
            "libc": platform.libc_ver(),
            "compiler": command([os.environ.get("CXX", "g++"), "--version"]),
            "git_head": command(["git", "rev-parse", "HEAD"], cwd=root),
            "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS"),
            "OPENBLAS_NUM_THREADS": os.environ.get("OPENBLAS_NUM_THREADS")}


def canonical(obj, np):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      default=lambda x: x.tolist() if isinstance(x, np.ndarray) else x.item())


def difference(a, b, np):
    if a.shape != b.shape:
        raise ValueError(f"Array shapes differ: {a.shape} versus {b.shape}")
    if not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError("Nonfinite old or new outcome")
    x = np.ascontiguousarray(a)
    y = np.ascontiguousarray(b)
    return {"shape": list(a.shape), "values": int(a.size),
            "bitwise_equal": x.dtype == y.dtype and x.tobytes() == y.tobytes(),
            "numeric_equal": bool(np.array_equal(a, b)),
            "max_absolute_difference": float(np.max(np.abs(a - b), initial=0)),
            "different_values": int(np.count_nonzero(a != b))}


def comparison(candidate, baseline, field, np, stats):
    # Countries share a path and are summed BEFORE computing the paired SE.
    a = candidate[:, :, field].sum(axis=1)
    b = baseline[:, :, field].sum(axis=1)
    d = a - b
    if not float(b.mean()) > 0:
        raise ValueError("Nonpositive comparator GDP")
    ratio = float(a.mean() / b.mean())
    result = {"paths": len(d), "candidate_mean": float(a.mean()),
              "baseline_mean": float(b.mean()), "mean_difference": float(d.mean()),
              "gain_percent": 100 * (ratio - 1), "paired_se": None,
              "paired_difference_ci95": None, "gain_percent_delta_ci95": None}
    if len(d) > 1:
        crit = float(stats.t.ppf(.975, len(d) - 1))
        se = float(d.std(ddof=1) / math.sqrt(len(d)))
        # Delta method for ratio of means, using their within-path covariance.
        rse = float((a - ratio * b).std(ddof=1) / math.sqrt(len(d)) / b.mean())
        result.update(paired_se=se,
                      paired_difference_ci95=[float(d.mean() - crit * se), float(d.mean() + crit * se)],
                      gain_percent_delta_ci95=[100 * (ratio - 1 - crit * rse),
                                               100 * (ratio - 1 + crit * rse)])
    return result


def worker(job):
    root = Path(job["source_root"]).resolve()
    folder = Path(job["case_directory"]).resolve()
    sys.path.insert(0, str(root))
    import numpy as np
    import scipy
    from scipy import stats
    import solvers.project_country as legacy
    from versions.v9.politics import CONSTITUTIONS

    if not Path(legacy.__file__).resolve().is_relative_to(root):
        raise RuntimeError("Wrong legacy module imported; source-root isolation failed")
    started = time.monotonic()
    before = source_hashes(root)
    m = read_json(folder / "manifest.json")
    selection = read_json(folder / "training-selections.json")[job["criterion"]]
    index = read_json(folder / "heldout-indices.json")
    if not index.get("selection_frozen"):
        raise ValueError("Archive does not attest frozen selection")
    ids = list(map(int, index["indices"]))
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate held-out indices")
    n = len(m["countries"])
    original_paths = int(index["paths"])
    seed = int(index["seed"])
    if original_paths != int(m["heldout_paths"]) or seed != int(m["heldout_seed"]):
        raise ValueError("Held-out manifest and index disagree")
    paths = original_paths if job["paths"] is None else int(job["paths"])
    if not 1 <= paths <= original_paths:
        raise ValueError(f"Requested paths must be between 1 and {original_paths}")
    inputs = {f: sha(folder / f) for f in REQUIRED}
    result_path = folder / "result.json"
    if result_path.exists():
        archived_result = read_json(result_path)
        for name, actual in inputs.items():
            expected = archived_result.get("files_sha256", {}).get(name)
            if expected is not None and actual != expected:
                raise ValueError(f"Archived file checksum mismatch: {name}")
        if archived_result.get("training", {}).get(job["criterion"]) != selection:
            raise ValueError("Result and selection file disagree")
    with np.load(folder / "policy_space.npz", allow_pickle=False) as space:
        policies = space["policies"].copy()
        tables = space["rule_tables"].copy()
    candidate, baseline = int(selection["best_index"]), int(selection["static_index"])
    if candidate not in ids or baseline not in ids:
        raise ValueError("Selected comparison missing from held-out archive")
    if not 0 <= min(candidate, baseline) <= max(candidate, baseline) < len(policies):
        raise ValueError("Selected policy indices out of range")
    g_base = int(policies[baseline, 7])
    if len(np.unique(tables[g_base])) != 1:
        raise ValueError("Archived static comparator is not a constant constitution")
    archived = np.load(folder / "heldout-selected.npy", mmap_mode="r", allow_pickle=False)
    expected_shape = (len(ids), original_paths, n, len(m["metrics"]))
    if archived.shape != expected_shape:
        raise ValueError(f"Unexpected archive shape: {archived.shape}, expected {expected_shape}")

    # Pass exact archived political settings and full rule catalogue. Rebuilding
    # a reduced two-rule catalogue would change the political continuation game.
    e = legacy.ProjectCountryEvaluator(
        n=n, env=m["environment"], paths=original_paths, seed=seed,
        years=int(m["years"]), workers=int(job["workers"]), rules=m["rules"],
        rule_cost=float(m["rule_cost"]), political_base=m["political_base"],
        nominal=bool(m["nominal"]), analytic=True, valuation=m["valuation"],
        forecast_horizon=int(m["forecast_horizon"]), forecast_credit=bool(m["forecast_credit"]))
    if list(e.metrics) != m["metrics"] or list(e.ref.COUNTRIES[:n]) != m["countries"]:
        raise ValueError("Country or metric ordering changed")
    if canonical(e.config, np) != canonical(m["config"], np):
        raise ValueError("Legacy configuration differs from archived inputs")
    if e.rules != m["rules"] or not np.array_equal(e.politics.selectors, tables):
        raise ValueError("Full rule catalogue or selection tables changed")
    if canonical(e.forecast_spec, np) != canonical(m["forecast_spec"], np):
        raise ValueError("Technical forecasting semantics changed")
    original_tape_shapes = {key: list(getattr(e, key).shape) for key in ("initial", "tape", "projects")}
    if paths < original_paths:
        e.initial = np.ascontiguousarray(e.initial[:paths])
        e.tape = np.ascontiguousarray(e.tape[:, :, :paths, :])
        e.projects = np.ascontiguousarray(e.projects[:, :paths, :])
        e.paths = paths
    tape_hashes = {key: hashlib.sha256(np.ascontiguousarray(getattr(e, key)).tobytes()).hexdigest()
                   for key in ("initial", "tape", "projects")}
    chosen = np.repeat(policies[[candidate, baseline], None, :], n, axis=1)
    fresh = e.outcomes(chosen, pathwise=True)
    old = np.stack([archived[ids.index(candidate), :paths], archived[ids.index(baseline), :paths]])
    field = list(e.metrics).index(selection["metric"])
    if selection["metric"] != "gdp":
        raise ValueError("Compatibility verdict is defined for sum_final_gdp only")
    old_full = comparison(archived[ids.index(candidate)], archived[ids.index(baseline)], field, np, stats)
    def description(i):
        gid = int(policies[i, 7]); rule = m["rules"][gid]
        return {"index": i, "policy": policies[i].tolist(), "rule_id": gid, "rule": rule,
                "off_quorum_authority": list(CONSTITUTIONS[int(rule["off"])]),
                "on_quorum_authority": list(CONSTITUTIONS[int(rule["on"])])}
    after = source_hashes(root)
    if before != after:
        raise RuntimeError("Legacy source files changed during replay")
    source_mismatches = [{"path": name, "archive_sha256": expected,
                          "current_sha256": before.get(name)}
                         for name, expected in m.get("source_sha256", {}).items()
                         if before.get(name) != expected]
    check = difference(fresh, old, np)
    result = {
        "case": case_metadata(folder), "notice": NOTICE, "runtime": runtime(root, np, scipy),
        "source_root": str(root), "source_sha256": before,
        "source_unchanged_during_replay": True, "archive_source_mismatches": source_mismatches,
        "inputs_sha256": inputs, "criterion": job["criterion"],
        "candidate": description(candidate), "baseline": description(baseline),
        "original_paths": original_paths, "replayed_paths": paths,
        "full_replay": paths == original_paths, "seed": seed,
        "random_tape_policy": "Original full layout generated before prefix slicing",
        "original_random_tape_shapes": original_tape_shapes, "random_tape_sha256": tape_hashes,
        "all_27_metrics": check,
        "archive_full_comparison": old_full,
        "archive_prefix_comparison": comparison(old[0], old[1], field, np, stats),
        "replayed_comparison": comparison(fresh[0], fresh[1], field, np, stats),
        "verdict": "bitwise_match" if check["bitwise_equal"] else "environment_or_source_drift",
        "optimality_rechecked": False, "v10_reduction_proven": False,
        "scope": "Same selected profiles, full archived catalogue, fixed historical random paths",
        "elapsed_seconds": time.monotonic() - started,
    }
    if job.get("save_arrays"):
        path = Path(job["output_directory"]) / (job["case_id"] + "-replayed.npy")
        np.save(path, fresh, allow_pickle=False)
        result["replayed_array"] = {"path": str(path), "sha256": sha(path)}
    return result


def main(argv=None):
    if argv is None and sys.argv[1:] == ["--_worker"]:
        result = worker(json.load(sys.stdin))
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--archives", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--case", action="append", help="e.g. n3-h12-cost0; repeat for windows")
    parser.add_argument("--case-dir", type=Path, action="append", help="Exact case directory if discovery is ambiguous")
    parser.add_argument("--list", action="store_true", help="Only list available cases; no model imports")
    parser.add_argument("--paths", type=int, help="Replay first N original paths; omit for full archive")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--criterion", choices=["sum_final_gdp"], default="sum_final_gdp")
    parser.add_argument("--save-arrays", action="store_true", help="Optional new replay arrays; never copy raw archive")
    parser.add_argument("--require-bitwise", action="store_true", help="Exit 3 on drift; normally report drift without hiding it")
    args = parser.parse_args(argv)
    root, archive = args.source_root.resolve(), args.archives.resolve()
    if not (root / "solvers/project_country.py").is_file() or not archive.is_dir():
        parser.error("Explicit source root and archive directory must exist")
    if args.workers < 1 or (args.paths is not None and args.paths < 1):
        parser.error("workers and paths must be positive")
    candidates = []
    for manifest in sorted(archive.rglob("manifest.json")):
        row = case_metadata(manifest.parent)
        if row is not None:
            candidates.append(row)
    if args.list:
        print(json.dumps(candidates, ensure_ascii=False, indent=2))
        return 0
    if args.case and args.case_dir:
        parser.error("Use either --case or --case-dir, not both")
    if args.case_dir:
        selected = []
        for directory in args.case_dir:
            folder = directory.resolve() if directory.is_absolute() else (archive / directory).resolve()
            if not folder.is_relative_to(archive):
                parser.error("case-dir must be inside the explicitly supplied archive directory")
            row = case_metadata(folder)
            if row is None:
                parser.error(f"Not a complete coordination archive: {folder}")
            selected.append(row)
    else:
        requested = args.case or ["n3-h6-cost0", "n3-h12-cost0", "n3-h24-cost0"]
        selected = []
        for key in requested:
            found = [r for r in candidates if r["id"] == key and r["valuation"] == "macro"
                     and r["rule_class"] == "project" and r["finance"] == "fixed"]
            if len(found) != 1:
                parser.error(f"{key}: expected one matching archive, found {len(found)}; use --list and --case-dir")
            selected.append(found[0])
    if len({r["id"] for r in selected}) != len(selected):
        parser.error("Duplicate case IDs; run ambiguous variants in separate output directories")
    if args.out is None:
        parser.error("--out is required when replaying")
    out = args.out.resolve()
    if out.is_relative_to(archive):
        parser.error("Output must be outside the historical archive directory")
    out.mkdir(parents=True, exist_ok=False)
    results = []
    for row in selected:
        print(json.dumps({"phase": "replay", "case": row["id"], "paths": args.paths or row["paths"]}), flush=True)
        job = {"source_root": str(root), "case_directory": row["directory"], "case_id": row["id"],
               "output_directory": str(out), "criterion": args.criterion, "paths": args.paths,
               "workers": args.workers, "save_arrays": args.save_arrays}
        process = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--_worker"],
                                 input=json.dumps(job), text=True, capture_output=True)
        if process.returncode:
            write_json(out / (row["id"] + "-failure.json"),
                       {"case": row, "returncode": process.returncode, "stderr": process.stderr,
                        "stdout": process.stdout, "notice": NOTICE})
            raise RuntimeError(f"Legacy replay failed for {row['id']}: {process.stderr[-3000:]}")
        result = json.loads(process.stdout)
        if process.stderr:
            result["runtime_stderr"] = process.stderr
        write_json(out / (row["id"] + ".json"), result)
        results.append(result)
        write_json(out / "summary.json", {"notice": NOTICE, "results": results})
        print(json.dumps({"case": row["id"], "verdict": result["verdict"],
                          "archive_gain_percent": result["archive_full_comparison"]["gain_percent"],
                          "replayed_gain_percent": result["replayed_comparison"]["gain_percent"],
                          "full_replay": result["full_replay"]}), flush=True)
    return 3 if args.require_bitwise and any(r["verdict"] != "bitwise_match" for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
