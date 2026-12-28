"""Explicitly route a disabled-leader compatibility check to unchanged v9.

This adapter does not execute the coalition kernel. It preserves the legacy
replayer's arguments, numerical decisions, output files, and exit status.
It is routing compatibility, not an algebraic reduction of the new game.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import math
import sys


SCOPE = (
    "Routing compatibility, not algebraic reduction: the new coalition leader "
    "and political mechanisms are disabled explicitly; unchanged archived v9 "
    "profiles are replayed by versions.v10.compatibility. No new optimization "
    "or equilibrium claim follows from a matching historical replay."
)


@dataclass(frozen=True)
class DisabledLeader:
    leader: bool = False
    beta: float = 0.0
    purges: bool = False
    sigma: float = 0.0
    turnover: bool = False
    automatic_return: bool = True

    def validate(self):
        for name in ("leader", "purges", "turnover", "automatic_return"):
            value = getattr(self, name)
            expected = name == "automatic_return"
            if type(value) is not bool or value != expected:
                raise ValueError(f"legacy route requires {name}={expected}")
        for name in ("beta", "sigma"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"legacy route requires numeric {name}=0")
            if not math.isfinite(value) or value != 0:
                raise ValueError(f"legacy route requires exactly {name}=0")


def replay_legacy(argv, *, switches=DisabledLeader()):
    """Validate the route and return the untouched legacy driver's status.

    The historical driver itself validates archive provenance, output
    isolation, full catalogues, random-tape layout, and optional bitwise match.
    A drift status is passed through; it is never converted into success.
    """
    switches.validate()
    from versions.v10 import compatibility
    return compatibility.main(list(argv))


def main(argv=None):
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    for name in ("leader", "purges", "turnover", "automatic-return"):
        parser.add_argument("--" + name, action=argparse.BooleanOptionalAction,
                            default=name == "automatic-return")
    parser.add_argument("--beta", type=float, default=0.0)
    parser.add_argument("--sigma", type=float, default=0.0)
    route, legacy_args = parser.parse_known_args(sys.argv[1:] if argv is None else argv)
    switches = DisabledLeader(**vars(route))
    try:
        switches.validate()
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps({"adapter": "v10_coalition_disabled_leader",
                      "scope": SCOPE, "switches": asdict(switches),
                      "algebraic_reduction_proven": False}, ensure_ascii=False), flush=True)
    return replay_legacy(legacy_args, switches=switches)


if __name__ == "__main__":
    raise SystemExit(main())
