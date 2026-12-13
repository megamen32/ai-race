"""Deterministic PRE-RUN catalog and resource arithmetic for AI Race v11.

This module contains no model transition, optimizer, simulation or result.
The power and rights grids implement the agreed Step 1 specification. Counts
refer to finite catalog entries, not to an exhaustive search commitment.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import asdict, dataclass
from functools import lru_cache
import hashlib
import itertools
import json
import math
from numbers import Integral, Real
from typing import Any, Iterator


CATALOG_SCHEMA = "ai-race-v11-catalog/1"
SUPPORT = (.3, .4, .5, .67, .8)
REMOVAL = (0., .51, .67)  # 0 denotes coup-only removal.
TERMS = (0, 4, 8, 12)  # 0 denotes no scheduled replacement.
SELECTORS = ("all_holders", "inner_circle")
EMERGENCY_SUPPORT = (.3, .4)
EMERGENCY_TERMS = (1, 2, 4, 8)
AUTONOMY_FLOORS = (0., .25, .5)
TRANSPARENCY_FLOORS = (0., .5, 1.)
SUNSETS = (0, 4, 8)  # 0 denotes no automatic expiry.
AMENDMENT_QUORUMS = (.51, .67, .8)
BLOCKERS = ("none", "opposition_quorum")
FAMILIES = ("D", "T", "H")
WIDTH_GRID = (2, 3, 4, 6, 8, 12, 20)
DISCOUNT_SENSITIVITY = (.9, .97, .995)
COMPENSATION_CAP_SENSITIVITY = (0., .05, .1, .2)
FORESIGHT_SENSITIVITY = (6, 12, 24)
SHAPLEY_OFF_TRUST = {"perfect_trust_off": 1., "middle_trust_off": .5}
PRIMARY_PREFIXES = (16, 32, 64)
COMMON_REFERENCE_BUDGET = 615.394  # Billion constant-2025 USD; common to all actors.
COMMON_REFERENCE_LOG_GROWTH = 1. / 35.  # Exact-real .01/(1-.65), rounded once.
OPTIONAL_DEFERRAL_ORDER = (
    "sensitivity_additional_training_batches",
    "selected_reoptimization",
    "dependent_prior_stress",
)
SECONDARY_DEFERRAL_ORDER = (
    "shapley_middle_trust", "shapley", "global_sensitivity_validation",
    "H9", "H8", "H10", "H7", "H5", "H4", "H1",
    "imitation_control_factorial", "robust_regret",
    "discount_compensation", "H6",
)


def _number(value: Any, allowed: tuple, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite grid number")
    if value not in allowed:
        raise ValueError(f"{name} must be one of {allowed}")
    return float(value)


def _integer(value: Any, allowed: tuple, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, Integral) or value not in allowed:
        raise ValueError(f"{name} must be one of the integer values {allowed}")
    return int(value)


def _canonical(value: Any) -> Any:
    """Use a documented decimal representation, never binary-float repr drift."""
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("nonfinite value in catalog identity")
        # A tagged decimal keeps a literal string distinct from a grid float.
        return {"decimal": format(value, ".12g")}
    if isinstance(value, Mapping):
        return {str(key): _canonical(item) for key, item in sorted(value.items())}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if isinstance(value, (str, bool, int)) or value is None:
        return value
    raise TypeError(f"unsupported identity type: {type(value).__name__}")


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(_canonical(value), sort_keys=True, ensure_ascii=True,
                      separators=(",", ":"), allow_nan=False).encode("ascii")


def _identity(prefix: str, values: Mapping) -> str:
    payload = {"schema": CATALOG_SCHEMA, "axis": prefix, "values": values}
    return prefix + "-" + hashlib.sha256(canonical_bytes(payload)).hexdigest()[:24]


@dataclass(frozen=True, order=True)
class PowerRule:
    s: float
    r: float
    te: int
    selector: str
    purge: bool
    se: float = 0.
    tau: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "s", _number(self.s, SUPPORT, "s"))
        object.__setattr__(self, "r", _number(self.r, REMOVAL, "r"))
        object.__setattr__(self, "te", _integer(self.te, TERMS, "te"))
        if self.selector not in SELECTORS or not isinstance(self.purge, bool):
            raise ValueError("invalid selector or purge flag")
        object.__setattr__(self, "se", _number(self.se, (0.,) + EMERGENCY_SUPPORT, "se"))
        object.__setattr__(self, "tau", _integer(self.tau, (0,) + EMERGENCY_TERMS, "tau"))
        if self.se == 0:
            if self.tau != 0:
                raise ValueError("inactive emergency must have tau=0")
        elif self.se >= self.s or self.tau == 0:
            raise ValueError("emergency requires se<s and a positive finite term")

    @property
    def id(self) -> str:
        return _identity("power", asdict(self))

    @property
    def family(self) -> str:
        return classify_power(self)

    @property
    def emergency(self) -> bool:
        return self.se > 0

    def describe(self) -> dict:
        return dict(asdict(self), id=self.id, family=self.family, E=self.emergency)


@dataclass(frozen=True, order=True)
class RightsRule:
    a_min: float
    o_min: float
    ts: int
    q_a: float
    blocker: str

    def __post_init__(self) -> None:
        a = _number(self.a_min, AUTONOMY_FLOORS, "a_min")
        o = _number(self.o_min, TRANSPARENCY_FLOORS, "o_min")
        object.__setattr__(self, "ts", _integer(self.ts, SUNSETS, "ts"))
        object.__setattr__(self, "q_a", _number(self.q_a, AMENDMENT_QUORUMS, "q_a"))
        if self.blocker not in BLOCKERS:
            raise ValueError("invalid rights blocker")
        # A unilateral promise is not a protected floor. Keep the nominal
        # input in a caller's manifest, not as a duplicate effective rule.
        object.__setattr__(self, "a_min", a if self.blocker != "none" else 0.)
        object.__setattr__(self, "o_min", o if self.blocker != "none" else 0.)

    @property
    def id(self) -> str:
        return _identity("rights", asdict(self))

    def describe(self) -> dict:
        return dict(asdict(self), id=self.id)


def classify_power(rule: PowerRule | Mapping) -> str:
    """Assign exactly one class; emergency delegation is a separate flag."""
    if isinstance(rule, Mapping):
        names = ("s", "r", "te", "selector", "purge", "se", "tau")
        rule = PowerRule(**{name: rule[name] for name in names if name in rule})
    if not isinstance(rule, PowerRule):
        raise TypeError("PowerRule or its field mapping required")
    if rule.r > 0 and rule.te > 0 and not rule.purge:
        return "D"
    if rule.r == 0 and rule.te == 0:
        return "T"
    return "H"


def iter_power_rules() -> Iterator[PowerRule]:
    for s, r, te, selector, purge in itertools.product(
            SUPPORT, REMOVAL, TERMS, SELECTORS, (False, True)):
        yield PowerRule(s, r, te, selector, purge)
        for se, tau in itertools.product(EMERGENCY_SUPPORT, EMERGENCY_TERMS):
            if se < s:
                yield PowerRule(s, r, te, selector, purge, se, tau)


def iter_rights_rules() -> Iterator[RightsRule]:
    seen = set()
    for a, o, ts, q, blocker in itertools.product(
            AUTONOMY_FLOORS, TRANSPARENCY_FLOORS, SUNSETS, AMENDMENT_QUORUMS, BLOCKERS):
        rule = RightsRule(a, o, ts, q, blocker)
        if rule not in seen:
            seen.add(rule)
            yield rule


def policy_id(power: PowerRule, rights: RightsRule) -> str:
    if not isinstance(power, PowerRule) or not isinstance(rights, RightsRule):
        raise TypeError("PowerRule and RightsRule required")
    return _identity("policy", {"power": asdict(power), "rights": asdict(rights)})


@lru_cache(maxsize=1)
def _catalog_summary_payload() -> bytes:
    powers, rights = tuple(iter_power_rules()), tuple(iter_rights_rules())
    by_class = Counter(rule.family for rule in powers)
    # Hashing the ordered, factorized axes binds their complete Cartesian
    # product without storing 142,560 duplicate composite records.
    factorized = dict(schema=CATALOG_SCHEMA,
                      classifier="D:r>0,te>0,!purge;T:r=0,te=0;H:otherwise;E:se>0",
                      power=[asdict(rule) for rule in powers],
                      rights=[asdict(rule) for rule in rights])
    raw_rights = (len(AUTONOMY_FLOORS) * len(TRANSPARENCY_FLOORS) * len(SUNSETS)
                  * len(AMENDMENT_QUORUMS) * len(BLOCKERS))
    result = dict(
        schema=CATALOG_SCHEMA, power_rules=len(powers), raw_rights_rules=raw_rights,
        canonical_rights_rules=len(rights), raw_policies=len(powers) * raw_rights,
        canonical_policies=len(powers) * len(rights),
        power_by_class={family: by_class[family] for family in FAMILIES},
        canonical_policies_by_class={family: by_class[family] * len(rights) for family in FAMILIES},
        power_without_emergency=sum(not rule.emergency for rule in powers),
        power_with_emergency=sum(rule.emergency for rule in powers),
        catalog_sha256=hashlib.sha256(canonical_bytes(factorized)).hexdigest(),
        hash_scope="ordered factorized axes and classifier; complete Cartesian product",
        float_identity="finite tagged decimal, 12 significant digits; input must match an exact declared grid value",
    )
    return json.dumps(result, sort_keys=True, separators=(",", ":")).encode("ascii")


def catalog_summary() -> dict:
    """Return a fresh summary, so callers cannot mutate the cached identity."""
    return json.loads(_catalog_summary_payload())


def normalized_monetary_utility(money_components: Mapping,
                               cash_equivalent_weights: Mapping,
                               year: int) -> float:
    """One exogenous deflator for every monetary component of utility.

    money_components already use the inherited real-money unit. Every
    dimensionless cash-equivalent component (including office, influence and
    attachment when present) is first converted at the same fixed B_ref(0).
    Physical GDP, budgets and fiscal ledgers are not rescaled by this helper.
    There is deliberately no country-, world- or regime-specific argument.
    """
    if isinstance(year, bool) or not isinstance(year, Integral) or year < 0:
        raise ValueError("year must be a nonnegative integer")
    for components in (money_components, cash_equivalent_weights):
        if not isinstance(components, Mapping):
            raise TypeError("utility components must be mappings")
        if any(isinstance(v, bool) or not isinstance(v, Real) or not math.isfinite(v)
               for v in components.values()):
            raise ValueError("utility components must be finite numbers")
    # Multiply by exp(-g*t), avoiding overflow of the positive denominator.
    initial_units = (math.fsum(money_components.values()) / COMMON_REFERENCE_BUDGET
                     + math.fsum(cash_equivalent_weights.values()))
    return initial_units * math.exp(-COMMON_REFERENCE_LOG_GROWTH * int(year))


def compensation_pool(last_completed_gdp: float, available_consumption: float,
                      cap_fraction: float = .1) -> float:
    """Finite cap before current decisions; affordability is never relaxed."""
    for value, name in ((last_completed_gdp, "last_completed_gdp"),
                        (available_consumption, "available_consumption")):
        if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value) or value < 0:
            raise ValueError(f"{name} must be finite and nonnegative")
    fraction = _number(cap_fraction, COMPENSATION_CAP_SENSITIVITY, "cap_fraction")
    return min(fraction * float(last_completed_gdp), float(available_consumption))


def discount_compensation_settings(base_parameters: Mapping) -> list[dict]:
    """Concrete 3x4x3 interventions; never modify the frozen world/prior.

    Every entry is a full effective parameter mapping. The numeric cap is
    consumed by compensation_pool; it is not merely a table annotation.
    """
    if not isinstance(base_parameters, Mapping):
        raise TypeError("base_parameters must be a mapping")
    baseline = deepcopy(dict(base_parameters))
    result = []
    for discount, cap, horizon in itertools.product(
            DISCOUNT_SENSITIVITY, COMPENSATION_CAP_SENSITIVITY, FORESIGHT_SENSITIVITY):
        overrides = dict(discount=discount, compensation_cap_fraction=cap, H=horizon)
        effective = deepcopy(baseline)
        effective.update(overrides)
        result.append(dict(
            id=_identity("discount-compensation", overrides),
            overrides=overrides, parameters=effective,
            base_parameters_sha256=hashlib.sha256(canonical_bytes(baseline)).hexdigest(),
            terminal_solvability_required=True,
        ))
    return result


def discount_compensation_budget(worlds: int = 8) -> dict:
    """The separate 3x4 panel; the original E-duration H8 stays unchanged."""
    if isinstance(worlds, bool) or not isinstance(worlds, Integral) or worlds < 1:
        raise ValueError("worlds must be a positive integer")
    worlds = int(worlds)
    discounts, caps, horizons, classes = 3, 4, 3, 3
    pairs = math.comb(classes, 2)
    slots = worlds * discounts * caps * horizons * classes
    components = dict(
        within_cell_class_pairs=worlds * discounts * caps * horizons * pairs,
        discount_response_differences=worlds * (discounts-1) * caps * horizons * pairs,
        cap_response_differences=worlds * discounts * (caps-1) * horizons * pairs,
        horizon_gap_differences=worlds * discounts * caps * pairs,
        discount_horizon_DT_interactions=worlds * (discounts-1) * caps,
    )
    paths_per_slot = 44*16 + 3*(64-16) + (256-64) + 256
    return dict(
        worlds=worlds, policy_slots=slots, contrast_components=components,
        contrast_slots=sum(components.values()),
        search_validation_paths_per_slot=paths_per_slot,
        search_validation_paths=slots * paths_per_slot,
    )


def shapley_belief_parameters(full_parameters: Mapping, mask: str,
                             baseline: str = "perfect_trust_off") -> dict:
    """Change ONLY the block-2 OFF intervention, never a full-model endpoint.

    A static .5 intervention is a middle-trust baseline, not the sampled
    world's mean. Static trust overrides initial Beta draws and subsequent
    belief dynamics whenever block 2 is OFF. Metadata identifying the
    decomposition is deliberately absent from the effective parameters, so
    all block-2 ON configurations share identities and random streams.
    """
    if not isinstance(full_parameters, Mapping):
        raise TypeError("full_parameters must be a mapping")
    if not isinstance(mask, str) or len(mask) != 6 or set(mask) - {"0", "1"}:
        raise ValueError("mask must contain exactly six binary digits")
    if baseline not in SHAPLEY_OFF_TRUST:
        raise ValueError("unknown Shapley OFF baseline")
    effective = deepcopy(dict(full_parameters))
    if mask[1] == "0":
        trust = SHAPLEY_OFF_TRUST[baseline]
        effective.update(
            exogenous_static_trust=trust, trust_mean=trust,
            imitation_eta=0., revision_nu=0., selection_rate=0.,
            loyalty_trust_correlation=0., candidate_competence_value=1.,
            candidate_loyalty_value=.5,
        )
    return effective


def second_shapley_budget(worlds: int = 8) -> dict:
    if isinstance(worlds, bool) or not isinstance(worlds, Integral) or worlds < 1:
        raise ValueError("worlds must be a positive integer")
    worlds = int(worlds)
    summaries_per_outcome = 1 + 6 + 2  # Empty gap, contributions, interactions.
    own_contrasts = worlds * 2 * summaries_per_outcome
    return dict(
        worlds=worlds, masks=64, policy_slots=worlds*64*2,
        own_summary_contrasts=own_contrasts,
        paired_summary_contrasts=own_contrasts,
        contrast_slots=2*own_contrasts,
        identical_block2_on_policy_slots=worlds*32*2,
        unique_additional_policy_slots_at_common_N=worlds*32*2,
        savings_counted_in_reservation=False,
    )


def primary_prefix_scope(frozen_ids: list[str], count: int) -> dict:
    """Prespecified nested scope; this does not choose a run from outcomes."""
    if not isinstance(frozen_ids, list) or len(frozen_ids) != 64 or len(set(frozen_ids)) != 64:
        raise ValueError("the complete frozen 64-world ID sequence is required")
    if any(not isinstance(identifier, str) or not identifier for identifier in frozen_ids):
        raise ValueError("invalid frozen world ID")
    count = _integer(count, PRIMARY_PREFIXES, "count")
    mass_alpha = .01 / (48 * len(PRIMARY_PREFIXES))
    return dict(
        worlds=count, world_ids=frozen_ids[:count],
        primary_contrasts_evaluated=count*15,
        primary_family_cap=960,
        mass_statements_per_look=48, mass_looks=len(PRIMARY_PREFIXES),
        mass_family_cap=48*len(PRIMARY_PREFIXES), mass_alpha_per_statement=mass_alpha,
        all_positive_one_sided_mass_lower=mass_alpha**(1/count),
        general_superiority_claim_allowed=count == 64,
        scope="full_frozen_population" if count == 64 else "partial_prespecified_prefix",
        years=60, regimes=list(FAMILIES), matched_rights_cells=4,
        paths_per_policy="unchanged_locked_power_N",
        selected_by_outcomes=False,
    )


def compute_fallback_ladder() -> list[dict]:
    """A fixed deferral order, used only after the required native benchmark."""
    ladder = [
        dict(order=i, tier="optional", defer=name, primary_worlds=64)
        for i, name in enumerate(OPTIONAL_DEFERRAL_ORDER, 1)
    ]
    for name in SECONDARY_DEFERRAL_ORDER:
        ladder.append(dict(order=len(ladder)+1, tier="secondary", defer=name,
                           primary_worlds=64))
    for count in (32, 16):
        ladder.append(dict(order=len(ladder)+1, tier="primary_prefix",
                           defer=None, primary_worlds=count))
    ladder.append(dict(order=len(ladder)+1, tier="stop", defer=None,
                       primary_worlds=16, action="no_scientific_run_if_still_unaffordable"))
    return ladder


def freeze_width_neighbors(validation_scores: Mapping[int, float]) -> dict:
    """Freeze refinement from a COMPLETE validation grid, before final data.

    The largest mean validation GDP wins; an exact score tie selects the
    smaller width. Existing adjacent integers remain in the final test set;
    only genuinely new neighbors add evaluation slots. This function merely
    records supplied validation scores and cannot evaluate a model.
    """
    if not isinstance(validation_scores, Mapping):
        raise TypeError("mapping of width to validation mean GDP required")
    if any(isinstance(n, bool) or not isinstance(n, Integral) for n in validation_scores):
        raise ValueError("width keys must be integers")
    if set(validation_scores) != set(WIDTH_GRID):
        raise ValueError("complete prespecified width grid required before refinement")
    scores = {}
    for width in WIDTH_GRID:
        score = validation_scores[width]
        if isinstance(score, bool) or not isinstance(score, Real) or not math.isfinite(score):
            raise ValueError("finite numeric validation GDP scores required")
        scores[width] = float(score)
    selected = min(WIDTH_GRID, key=lambda n: (-scores[n], n))
    adjacent = [n for n in (selected-1, selected+1) if WIDTH_GRID[0] <= n <= WIDTH_GRID[-1]]
    new = [n for n in adjacent if n not in WIDTH_GRID]
    payload = dict(
        schema="ai-race-v11-width-validation-freeze/1",
        data_role="validation_only_no_final_selection",
        tested_widths=list(WIDTH_GRID),
        validation_scores={str(n): scores[n] for n in WIDTH_GRID},
        selected_width=selected,
        interior_of_original_grid=WIDTH_GRID[0] < selected < WIDTH_GRID[-1],
        adjacent_integer_widths=adjacent,
        new_neighbor_widths=new,
        final_tested_widths=sorted(set(WIDTH_GRID) | set(new)),
        selection_rule="largest validation mean GDP; exact ties choose smaller n",
        final_outcomes_used=False,
        freeze_requirement="Persist this receipt and independent source-validation artifact hash before evaluating any final path.",
    )
    return dict(payload, selection_sha256=hashlib.sha256(canonical_bytes(payload)).hexdigest())


def stage_budgets(worlds: int, n_final: int) -> dict:
    """Exact RESERVED primary-study slots, not a v11 runtime prediction.

    Search: at most 672 candidates at 16 paths, 144 at 64, 48 at 256.
    Validation: 48 candidates, independent 256-path stream.
    Final: 4 matched-rights triples plus 3 best-package slots = 15 policies.
    Duplicate final policies may be cached; savings are not subtracted here.
    Secondary width/persuasion/Shapley/probe/audit costs are explicitly excluded.
    """
    for value, name, minimum in ((worlds, "worlds", 1), (n_final, "n_final", 2)):
        if isinstance(value, bool) or not isinstance(value, Integral) or value < minimum:
            raise ValueError(f"{name} must be an integer >= {minimum}")
    worlds, n_final = int(worlds), int(n_final)
    stages = (
        ("search_initial", 672, 16, 0),
        ("search_rung_2", 144, 64, 16),
        ("search_rung_3", 48, 256, 64),
    )
    rungs = [dict(name=name, candidates_per_world=candidates, paths_per_candidate=paths,
                  reused_prefix_paths=old, new_paths_per_candidate=paths-old,
                  trajectories_per_world=candidates*(paths-old),
                  trajectories=worlds*candidates*(paths-old))
             for name, candidates, paths, old in stages]
    search = sum(rung["trajectories"] for rung in rungs)
    validation = worlds * 48 * 256
    final = worlds * 15 * n_final
    return dict(
        scope="reserved primary study only; not computational results",
        worlds=worlds, n_final=n_final, search_rungs=rungs,
        search_per_world=search//worlds, search_trajectories=search,
        validation_policies_per_world=48, validation_paths=256,
        validation_per_world=48*256, validation_trajectories=validation,
        final_policy_slots_per_world=15, final_per_world=15*n_final,
        final_trajectories=final, total_trajectories=search+validation+final,
        trajectory_years=60*(search+validation+final),
        primary_comparisons_per_world=4*3+3,
        primary_comparison_family=worlds*(4*3+3),
        deduplication_savings_counted=False,
        excluded=["separate 16-world discovery search/validation", "robust-rule discovery cross-evaluation",
                  "robust-rule independent-world holdout",
                  "calibration", "terminal-value training", "numerical audit",
                  "probe-turn branches", "width panel", "persuasion panel",
                  "mechanism Shapley", "second Shapley baseline",
                  "discount-compensation sensitivity",
                  "selected reoptimization", "sensitivity validation"],
        v11_runtime=None,
    )
