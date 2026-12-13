#!/usr/bin/env python3
"""Reproduce the reason for the accepted v11 monetary-numeraire amendment.

This is a deterministic audit of the inherited no-project path, not a v11
political simulation or a certificate for fitted continuation accuracy.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from fractions import Fraction
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def audit() -> dict:
    from solvers.fast_country import load_reference
    reference = load_reference("v7")
    c = reference.cfg("base")
    y0 = float(reference.GDP[0])
    elasticity = .65
    growth = c["base_growth"]
    trend = float(Fraction(str(growth)) / (1-Fraction(str(elasticity))))
    common_b0 = c["fund"] * y0
    k0 = c["capital_ratio"] * y0
    k = k0
    previous = None
    witness = []
    monotone = True
    for year in range(500):
        y = y0 * (k/k0)**elasticity * math.exp(growth*year)
        cash_lower = (1-c["ordinary"]-c["fund"]) * y
        term = .995**year * cash_lower
        monotone = monotone and (previous is None or term > previous)
        if year in (0, 1, 59, 60, 100, 250, 499):
            witness.append(dict(year=year, capital=k, gdp=y,
                                absolute_discounted_cash_lower_bound=term))
        previous = term
        k = .96*k + c["ordinary"]*y
    rows = []
    for beta in (.9, .97, .995):
        old_q = beta*math.exp(trend)
        rows.append(dict(
            discount=beta, absolute_constant_frontier_ratio=old_q,
            absolute_effective_discount=1-old_q,
            absolute_geometric_tail_from_year60=old_q**60 if old_q < 1 else None,
            absolute_status="convergent_geometric_reference" if old_q < 1 else "divergent_reference",
            normalized_constant_frontier_ratio=beta,
            normalized_geometric_tail_from_year60=beta**60,
        ))
    sources = ("versions/v7/economy.py", "solvers/project_kernel.cpp",
               "versions/v11/protocol.json", "scripts/audit_v11_monetary_tail.py")
    return dict(
        schema="ai-race-v11-monetary-tail-audit/1",
        status="deterministic_reference_audit_not_v11_outcomes",
        common_reference=dict(initial_scale=common_b0, log_growth=trend,
                              scope="same curve for all countries, worlds and rules"),
        inherited_inputs=dict(gdp0=y0, capital0=k0, capital_elasticity=elasticity,
                              depreciation=.04, ordinary=c["ordinary"],
                              fund=c["fund"], base_log_growth=growth),
        elementary_0995_ratio=.995*math.exp(growth),
        witness_500_terms_strictly_increasing=monotone,
        witness=witness, discount_comparison=rows,
        source_sha256={p: hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in sources},
        limitations=["The geometric tail shares describe a fixed-frontier benchmark, not an observed political game's utility.",
                     "The new numeraire still needs a full-process finite-value proof and independent continuation audits.",
                     "The reporting boundary is year60; neither monetary time nor utility ends or restarts there."],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = audit()
    text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+"\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
    print(json.dumps({"status":result["status"],
                      "common_reference":result["common_reference"],
                      "discount_comparison":result["discount_comparison"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
