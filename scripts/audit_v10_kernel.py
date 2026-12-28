"""Independent material-risk probes against a frozen copy of v10 kernel.cpp.

No production source is changed. The turnover fixture changes only initial
political state and the contest draw; the country-order fixture reverses only
the order in which simultaneous choices are computed.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np


ROOT = (Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]).resolve()
DEST = ROOT / "out/v10-kernel-probes"
DEST.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT))

from versions.v10.engine import Config, Evaluator, METRICS, TRACE_FIELDS
from versions.v10.politics import Rule


def build(name, source):
    cpp = DEST / f"{name}.cpp"
    so = DEST / f"{name}.so"
    cpp.write_text(source)
    subprocess.run(
        ["g++", "-O3", "-std=c++17", "-fPIC", "-shared", "-ffp-contract=off", "-fopenmp", str(cpp), "-o", str(so)],
        check=True, capture_output=True, text=True,
    )
    return ctypes.CDLL(str(so))


def attach(evaluator, library):
    library.evaluate_v10.argtypes = evaluator.lib.evaluate_v10.argtypes
    library.evaluate_v10.restype = ctypes.c_int
    evaluator.lib = library


canonical = ROOT / "versions/v10/kernel.cpp"
source = canonical.read_text()
source_hashes = {
    name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
    for name in (
        "versions/v10/kernel.cpp", "versions/v10/engine.py", "versions/v10/politics.py",
        "solvers/project_kernel.cpp", "solvers/fast_country.py", "versions/v7/economy.py",
    )
}
source = source.replace(
    '#include "../../solvers/project_kernel.cpp"',
    '#include "' + str(ROOT / "solvers/project_kernel.cpp") + '"',
)
probe = r'''
extern "C" void probe_expected_utility(int sole, double *out) {
    double p[v10::CONTROL_WEIGHT+1]{};
    p[v10::HORIZON]=12; p[v10::SPEED]=.25; p[v10::SHIFT]=.1;
    p[v10::INFLUENCE]=1; p[v10::OFFICE]=1; p[v10::EXPONENT]=2;
    p[v10::CONTROL_WEIGHT]=.5;
    v10::State s; s.c[0]=.03;s.c[1]=.47;s.c[2]=.5;
    s.donor=0;s.recipient=1;
    v10::Rule r{bool(sole),false,.51,0,0,0,0,0};
    Valuation v{};v.success[0]=.1;
    v10::utilities(s,r,v,0,false,p,.97,0,out);
}
'''
baseline = build("frozen_baseline", source + probe)
baseline.probe_expected_utility.argtypes = [ctypes.c_int, np.ctypeslib.ndpointer(dtype=np.float64, flags="C_CONTIGUOUS")]
baseline.probe_expected_utility.restype = None

results = {}
old = np.array([.03, .47, .5])
success = np.array([.02, .48, .5])
old_hold = old**2 / (old**2 + (1 - old)**2)
new_hold = success**2 / (success**2 + (1 - success)**2)
annuity = sum(.97**t for t in range(12))
for sole in (0, 1):
    observed = np.empty(3)
    baseline.probe_expected_utility(sole, observed)
    # Full bounded move .01, mixed with probability .1. No clamp after mixing.
    rights_change = np.zeros(3) if sole else success - old
    expected = .1 * (.5 * (success - old) + .5 * rights_change) * annuity + .1 * (new_hold - old_hold)
    np.testing.assert_allclose(observed, expected, rtol=0, atol=1e-14)
    results[f"bounded_expectation_{'leader' if sole else 'vote'}"] = {
        "passed": True, "observed": observed.tolist(), "expected": expected.tolist(),
    }

e = Evaluator(Config(years=6, horizon=6, sigma=100, influence=0, office_value=0,
                     course_rate=0, beta=0, elections_enabled=False, purges_enabled=False),
              paths=12, seed=94622, workers=2)
attach(e, baseline)
e.constants[16:19] = 2.0   # execution costs consume the entire available fund
e.constants[2] = 0.0      # no separate switching overhead
e.constants[19:25] = 1.0  # proposals are accepted whenever chosen
e.constants[25:31] = 1.0  # execution attempts always occur
out, trace = e.trace([Rule(decision="leader")] * 3)
attempts = int(np.sum(trace[..., TRACE_FIELDS.index("mode")] < 3))
assert attempts > 0, "adversarial no-fund case did not exercise an execution attempt"
alignment = trace[..., TRACE_FIELDS.index("alignment")]
np.testing.assert_array_equal(alignment, np.zeros_like(alignment))
for index, expected in enumerate((.5, .3, .2)):
    np.testing.assert_array_equal(trace[..., TRACE_FIELDS.index(f"control{index}")],
                                  np.full(trace.shape[:-1], expected))
results["no_fund_no_progress"] = {"passed": True, "attempted_projects": attempts,
                                    "max_alignment": float(np.max(alignment))}

start = source.index("State observed[3]")
position = source.index("for(int j=0;j<n;++j)", start)
reverse_source = source[:position] + source[position:].replace("for(int j=0;j<n;++j)", "for(int j=n-1;j>=0;--j)", 1)
reverse = build("reverse_choice_order", reverse_source)
e = Evaluator(Config(years=12, chi=0, xi=0, symmetric_countries=True), paths=6, seed=73849, workers=2)
profiles = [[Rule(decision="leader", purge=True)] * 3,
            [Rule(a=.5, tau=2, qr=.51, te=4, purge=True)] * 3]
attach(e, baseline)
forward = e.evaluate(profiles)
attach(e, reverse)
backward = e.evaluate(profiles)
np.testing.assert_array_equal(forward, backward)
results["simultaneous_choice_order"] = {
    "passed": True, "max_absolute_difference": float(np.max(np.abs(forward - backward))),
    "total_purges": int(np.sum(forward[..., METRICS.index("purges")])),
}

needle = "states[j].recipient=(states[j].donor+1+pair%2)%3;"
assert source.count(needle) == 1
fixture = source.replace(needle, needle + r'''
  states[j].c[0]=.7;states[j].c[1]=.2;states[j].c[2]=.1;
  states[j].k[0]=1;states[j].authority=.5;states[j].holder=0;
  states[j].leader=0;states[j].expiry=4;states[j].age=1;
''')
assert fixture.count("uniform(seed,path,t,j,8)") == 1
fixture = fixture.replace("uniform(seed,path,t,j,8)", "1.0")  # an attempted retention loses
turnover = build("single_turnover_fixture", fixture)
e = Evaluator(Config(years=5, horizon=12, sigma=0, course_rate=0,
                     office_value=10, resistance_cost=0, purges_enabled=False),
              paths=2, seed=912, workers=1)
attach(e, turnover)
out, trace = e.trace([Rule(a=.5, tau=4, qr=0, te=4)] * 3)
assert np.all(out[..., METRICS.index("resistance")] == 1), "fixture did not attempt retention exactly once"
assert np.all(trace[:, 4, :, TRACE_FIELDS.index("leader")] != 0), "a second turnover restored the defeated incumbent"
assert np.all(trace[..., TRACE_FIELDS.index("captured")] == 0)
results["single_turnover_on_failed_retention_and_election"] = {
    "passed": True,
    "leaders_after_contest": trace[:, 4, :, TRACE_FIELDS.index("leader")].tolist(),
}

report = {
    "passed": True,
    "numpy": np.__version__,
    "compiler": subprocess.check_output(["g++", "--version"], text=True).splitlines()[0],
    "source_sha256": source_hashes,
    "probe_script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    "results": results,
}
(DEST / "audit.json").write_text(json.dumps(report, indent=2))
print(json.dumps(report, indent=2))
