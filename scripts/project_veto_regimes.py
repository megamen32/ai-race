#!/usr/bin/env python3
"""Exact local influence intervals for one frozen affine voting game.

Canonical binary64 macro cash, transfer and productive-probability inputs are
frozen first. Cash is distributed with exact rational control shares; influence
advantages come from the exact political continuation table. All indifference
roots, interval samples and boundary ballots are solved without a lambda grid.
"""
from __future__ import annotations

import argparse
import csv
from fractions import Fraction
import hashlib
import itertools
import json
from pathlib import Path
import subprocess
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUTCOMES = ("distributed", "compensated", "central", "pause")
PROOF = [
    "For a fixed observed state, rule and project: U_i(m,lambda)=money_i(m)+lambda*power_i(m).",
    "Each player's ordering can change only when two of its four affine utilities are equal. "
    "There are at most 3*C(4,2)=18 non-identical pairs with a nonnegative indifference root.",
    "Between consecutive distinct roots every player's strict ordering and permanent ties are unchanged. "
    "Backward induction with the fixed first-action tie convention therefore selects the same outcome throughout that interval.",
    "Solve the full 64-leaf ballot tree once inside every open interval and separately at every root, including zero. "
    "The last unbounded interval is covered too; monotonicity of the selected outcome is not assumed.",
    "Macro cash, transfer and current productive probabilities are frozen canonical binary64 inputs. "
    "Private cash allocation and political continuation advantages are rational; their stored coefficients and all boundaries are exact. "
    "This does not certify an ideal-real-arithmetic macro forecast.",
    "This is a local fixed-state game. It proves neither a global equilibrium over time nor an optimal constitution.",
]


def rational(x):
    if isinstance(x, Fraction):
        return x
    if isinstance(x, (int, np.integer)):
        return Fraction(int(x))
    return Fraction.from_float(float(x))


def encoded(x):
    if x is None:
        return None
    x = rational(x)
    return dict(numerator=str(x.numerator), denominator=str(x.denominator), decimal=float(x))


def coefficients(money, power):
    m, p = np.asarray(money, dtype=object), np.asarray(power, dtype=object)
    if m.shape != (4, 3) or p.shape != (4, 3):
        raise ValueError("four outcomes by three players are required")
    return ([[rational(x) for x in row] for row in m],
            [[rational(x) for x in row] for row in p])


def frozen_money_coefficients(game, state, project, cash, transfer):
    """Allocate fixed binary64 macro inputs without rounding private payoffs.

    This is the same allocation as choose_current_exact, before subtraction of
    the common pause payoff. Control shares are exact grid fractions, not the
    rounded entries of game.weights.
    """
    cash, transfer = tuple(map(rational, cash)), tuple(map(rational, transfer))
    if len(cash) != 4 or len(transfer) != 4 or any(value < 0 for value in transfer):
        raise ValueError('four cash values and four nonnegative transfers required')
    donor = game.projects[project][0]
    result = np.empty((4, 3), dtype=object)
    for mode in range(4):
        for player in range(3):
            weight = Fraction(int(game.states[state, player]), game.grid)
            result[mode, player] = cash[mode]*weight + transfer[mode]*(int(player == donor)-weight)
    return result


def exact_ballot(money, power, ballots, rotation, influence):
    """Return the subgame-perfect current vote, including its on-path actions."""
    m, p = coefficients(money, power)
    lam = rational(influence)
    if lam < 0 or rotation not in (0, 1, 2):
        raise ValueError("nonnegative influence and a valid speaking rotation required")
    b = np.asarray(ballots)
    if b.shape != (4, 4, 4) or np.any((b < 0) | (b > 3)) or np.any(b != np.floor(b)):
        raise ValueError("invalid ballot outcome table")
    values = [[m[o][i]+lam*p[o][i] for i in range(3)] for o in range(4)]
    order = tuple((rotation+i) % 3 for i in range(3))

    def recurse(level, votes):
        if level == 3:
            return int(b[tuple(votes)]), list(votes)
        player = order[level]
        best, best_value = None, None
        for action in range(4):
            changed = list(votes)
            changed[player] = action
            child = recurse(level+1, changed)
            utility = values[child[0]][player]
            if best is None or utility > best_value:
                best, best_value = child, utility
        return best

    selected, votes = recurse(0, [0, 0, 0])
    return dict(outcome=selected, outcome_name=OUTCOMES[selected], votes=votes)


def partition_regimes(money, power, ballots, rotation=0):
    m, p = coefficients(money, power)
    crossings, permanent_ties = {}, []
    for player in range(3):
        for a, b in itertools.combinations(range(4), 2):
            dm, dp = m[a][player]-m[b][player], p[a][player]-p[b][player]
            pair = dict(player=player, outcomes=[a, b])
            if dp == 0:
                if dm == 0:
                    permanent_ties.append(pair)
                continue
            root = -dm/dp
            if root >= 0:
                crossings.setdefault(root, []).append(pair)
    bounds = sorted({Fraction(0), *crossings})
    points, intervals = [], []
    for i, left in enumerate(bounds):
        points.append(dict(influence=encoded(left), ties=crossings.get(left, []),
                           **exact_ballot(m, p, ballots, rotation, left)))
        right = bounds[i+1] if i+1 < len(bounds) else None
        sample = (left+right)/2 if right is not None else left+1
        intervals.append(dict(left=encoded(left), right=encoded(right), sample=encoded(sample),
                              **exact_ballot(m, p, ballots, rotation, sample)))
    return dict(nonnegative_roots=len(crossings), maximum_pair_roots=18,
                ballot_trees_solved=len(points)+len(intervals), maximum_ballot_trees=38,
                roots=[dict(influence=encoded(root), pairs=pairs)
                       for root, pairs in sorted(crossings.items())],
                permanent_ties=permanent_ties, points=points, intervals=intervals,
                money=[[encoded(x) for x in row] for row in m],
                power=[[encoded(x) for x in row] for row in p], proof=PROOF)


def veto_certificate(money, power, control, quorum, influence=1., budget=1., public_best=None):
    """Identify a holder whose consent is necessary and whose alternatives lose.

    Transfer deficits keep the frozen project forecasts unchanged. They are
    marginal utility-equivalent values, not a financed compensation policy.
    """
    m, p = coefficients(money, power)
    control = tuple(map(int, control))
    if len(control) != 3 or min(control) < 1:
        raise ValueError("three positive control shares required")
    # Quorum is a declared decimal policy (0.51/0.67/1), not a measured float.
    q = quorum if isinstance(quorum, Fraction) else Fraction(str(quorum))
    if not 0 < q <= 1:
        raise ValueError('quorum must be in (0, 1]')
    units = q*sum(control)
    required = (units.numerator+units.denominator-1)//units.denominator
    lam = rational(influence)
    result = []
    for player in range(3):
        if sum(control)-control[player] >= required:
            continue
        lower, upper, feasible = Fraction(0), None, True
        differences = []
        for mode in range(3):
            dm, dp = m[mode][player]-m[3][player], p[mode][player]-p[3][player]
            differences.append(dm+lam*dp)
            if dp == 0:
                feasible &= dm <= 0
            elif dp < 0:
                lower = max(lower, -dm/dp)
            else:
                bound = -dm/dp
                upper = bound if upper is None else min(upper, bound)
        feasible &= upper is None or lower <= upper
        if upper is not None and upper < 0:
            feasible = False
        item = dict(player=player, control_units=control[player], required_units=required,
                    other_groups_units=sum(control)-control[player],
                    unilateral_veto=True, influence=encoded(lam),
                    project_minus_pause_utility=[encoded(x) for x in differences],
                    strictly_prefers_pause=all(x < 0 for x in differences),
                    weakly_prefers_pause_region=(dict(lower=encoded(lower), upper=encoded(upper))
                                                 if feasible else None))
        if feasible:
            binding = [mode for mode in range(3)
                       if m[mode][player]-m[3][player]
                       +lower*(p[mode][player]-p[3][player]) == 0]
            item['binding_modes_at_lower_bound'] = binding
            item['binding_mode_names_at_lower_bound'] = [OUTCOMES[mode] for mode in binding]
        if public_best is not None:
            deficit = max(Fraction(0), -differences[public_best])
            item.update(public_best_mode=int(public_best),
                        additional_net_cash_per_fund=encoded(deficit),
                        additional_net_cash_billion_usd=float(deficit*rational(budget)),
                        compensation_scope="Utility-equivalent extra net cash at fixed project NPV; "
                                           "actual additional compensation changes financing and productive investment and must be recomputed")
        result.append(item)
    return result


def find_example(forecast_horizon=12, influence=1.):
    """Bounded reproducible search: initial or explicitly synthetic near-threshold world."""
    from solvers.project_country import ProjectCountryEvaluator
    from solvers.project_economy import D
    from versions.v9.politics import rule_catalog

    e = ProjectCountryEvaluator(n=3, paths=1, years=1, workers=1,
                                rules=rule_catalog('constant')[:1],
                                forecast_horizon=forecast_horizon)
    g = e.politics
    pol = np.zeros((3, 8)); pol[:, 4] = 1.
    previous = np.zeros(3, dtype=np.int32)
    control = (5, 3, 2)
    s = g.initial(control)
    for scenario in ('initial', 'synthetic_near_first_threshold'):
        for country in range(3):
            state = e.economy.initial_state()
            if scenario != 'initial':
                state[country, D] = e.targets[0]-1.
            for climate in range(2):
                v = e.project_values(state, 0, previous, pol, country, climate=climate, compiled=True)
                cash, transfer = np.r_[v['cash'], v['pause_cash']], np.r_[v['transfer'], 0.]
                if max(cash[:3]) <= cash[3]:
                    continue
                for rotation, project in itertools.product(range(3), range(g.P)):
                    args = (0, rotation, climate, s, 0, project)
                    money = frozen_money_coefficients(g, s, project, cash, transfer)
                    power = g.power_advantages_exact(0, rotation, climate, s, project, v['success'])
                    cid = g.current_constitution(0, climate, s, project)
                    ballots = g.ballots[s, cid]
                    exact = exact_ballot(money, power, ballots, rotation, influence)
                    numerical = g.choose_current_exact(*args, cash, transfer, v['success'], influence=influence)
                    at_zero = exact_ballot(money, power, ballots, rotation, 0)
                    if exact['outcome'] != 3 or numerical != 3 or at_zero['outcome'] == 3:
                        continue
                    public_best = int(np.argmax(cash[:3]))
                    budget = float(e.config['fund']*e.economy.output(state, 0)[country])
                    veto = veto_certificate(money, power, control, g.quorums[cid],
                                            influence, budget, public_best)
                    if not any(row['strictly_prefers_pause'] for row in veto):
                        continue
                    partition = partition_regimes(money, power, ballots, rotation)
                    public_gain = float(cash[public_best]-cash[3])
                    return dict(
                        scope="Exact local affine voting analysis of canonical binary64 macro inputs and exact rational political continuation; not a certificate for ideal real-number macro forecasts",
                        coefficient_contract=dict(
                            money="Canonical binary64 macro cash/transfer atoms, allocated with exact rational control shares.",
                            power="Exact political continuation advantages over pause, evaluated at frozen binary64 current productive probabilities.",
                            pause_baseline="A common influence payoff is subtracted from all four outcomes for each group; it cannot change any vote.",
                            reference_outcome="floating_reference_outcome is retained for schema compatibility; the supplied atoms are now compared exactly.",
                            numerical_contract=getattr(e, 'numerical_contract', None)),
                        scenario=scenario, country=e.ref.COUNTRIES[country],
                        synthetic_state=scenario != 'initial', observed_macro_state=state.tolist(),
                        macro_stock_columns=['K', 'H', 'E', 'D', 'F', 'domestic_debt', 'external_debt'],
                        control=list(control), project=list(g.projects[project]),
                        control_interpretation="Abstract 5/3/2 allocation, not an empirical estimate of US, Chinese or Russian political groups",
                        rotation=rotation, speaking_order=[(rotation+i) % 3 for i in range(3)],
                        climate=climate, previous_modes=previous.tolist(),
                        constitution=dict(id=cid, quorum=float(g.quorums[cid]), authority=float(g.authorities[cid])),
                        finance_policy=pol.tolist(), forecast=e.forecast_spec,
                        political_horizon=g.horizon, influence_reference=influence,
                        current_budget_billion_usd=budget,
                        cash_per_fund=cash.tolist(), expected_transfer_per_fund=transfer.tolist(),
                        current_productive_probability=v['success'].tolist(),
                        public_best_mode=public_best, public_best_mode_name=OUTCOMES[public_best],
                        public_net_gain_per_fund=public_gain,
                        public_net_gain_billion_usd=public_gain*budget,
                        reference_vote=exact, frozen_reference_outcome=int(numerical),
                        floating_reference_outcome=int(numerical),
                        vote_at_zero=at_zero, veto_groups=veto, partition=partition,
                        private_utility_vs_pause_at_reference=np.asarray(
                            money-money[3]+rational(influence)*(power-power[3]), dtype=float).tolist(),
                        note="Control groups are abstract, not identified real individuals. Currency values are model units "
                             "in billion constant 2025 US dollars. Lambda measures the specified value of influence, not an observed political statistic.")
    raise RuntimeError("no positive-project veto example in the declared bounded state search")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--forecast-horizon', type=int, default=12)
    parser.add_argument('--influence', type=float, default=1.)
    args = parser.parse_args(argv)
    if args.forecast_horizon < 1 or not np.isfinite(args.influence) or args.influence < 0:
        parser.error('positive forecast horizon and finite nonnegative influence required')
    args.out.mkdir(parents=True, exist_ok=False)
    result = find_example(args.forecast_horizon, args.influence)
    from solvers.project_exhaustive import source_hashes
    result['source_sha256'] = source_hashes()
    result['source_sha256']['scripts/project_veto_regimes.py'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    result['commit'] = subprocess.check_output(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], text=True).strip()
    (args.out/'local-veto.json').write_text(json.dumps(result, indent=2, ensure_ascii=False,
                                                     allow_nan=False)+'\n')
    with (args.out/'regimes.csv').open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=['kind', 'left', 'right', 'sample', 'outcome', 'outcome_name'])
        writer.writeheader()
        for point, interval in zip(result['partition']['points'], result['partition']['intervals']):
            x = point['influence']['decimal']
            writer.writerow(dict(kind='point', left=x, right=x, sample=x,
                                 outcome=point['outcome'], outcome_name=point['outcome_name']))
            writer.writerow(dict(kind='open_interval', left=interval['left']['decimal'],
                                 right=interval['right']['decimal'] if interval['right'] else 'infinity',
                                 sample=interval['sample']['decimal'], outcome=interval['outcome'],
                                 outcome_name=interval['outcome_name']))
    print(json.dumps(dict(output=str(args.out), country=result['country'], scenario=result['scenario'],
                          public_gain_per_fund=result['public_net_gain_per_fund'],
                          roots=result['partition']['nonnegative_roots'], veto_groups=result['veto_groups']),
                     ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
