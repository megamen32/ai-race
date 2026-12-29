"""Focused checks of the local affine proof and its macro-valued example."""
from fractions import Fraction
import itertools
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

import numpy as np

from scripts.project_veto_regimes import (
    exact_ballot, find_example, frozen_money_coefficients, partition_regimes, veto_certificate,
)


def decode(value):
    return Fraction(int(value['numerator']), int(value['denominator']))


def ballots(control=(4, 3, 3), required=6):
    """Independent integer vote-counting table with first-outcome tie order."""
    result = np.empty((4, 4, 4), dtype=int)
    for vote in itertools.product(range(4), repeat=3):
        totals = [sum(w for w, v in zip(control, vote) if v == mode)
                  for mode in range(4)]
        winner = max(range(4), key=totals.__getitem__)
        result[vote] = winner if totals[winner] >= required else 3
    return result


class LocalAffineRegimeTests(unittest.TestCase):
    def test_frozen_macro_atoms_use_exact_control_shares_and_preserve_cash(self):
        game=SimpleNamespace(grid=10,states=np.array([[5,3,2]]),projects=[(0,1)])
        cash=[.1,.2,Fraction(1,3),0.];transfer=[0.,.1,0.,0.]
        money=frozen_money_coefficients(game,0,0,cash,transfer)
        self.assertEqual(money[1,1],(Fraction.from_float(.2)-Fraction.from_float(.1))*Fraction(3,10))
        self.assertEqual(money[2,1],Fraction(1,10))
        for row,value in zip(money,cash):
            expected=value if isinstance(value,Fraction) else Fraction.from_float(value)
            self.assertEqual(sum(row),expected)

    def test_decimal_quorum_does_not_round_an_exact_integer_up(self):
        money=np.zeros((4,3));power=np.zeros((4,3))
        result=veto_certificate(money,power,(51,30,19),.51)
        self.assertEqual(result[0]['required_units'],51)

    def test_exact_boundary_and_permanent_tie(self):
        # A dictator has two active options: 1 and lambda. Their exact tie is 1.
        b = np.indices((4, 4, 4))[0]
        money = [[1, 0, 0], [0, 0, 0], [-2, 0, 0], [-3, 0, 0]]
        power = [[0, 0, 0], [1, 0, 0], [0, 0, 0], [0, 0, 0]]
        r = partition_regimes(money, power, b)
        self.assertEqual([decode(x['influence']) for x in r['roots']], [Fraction(1)])
        self.assertEqual(len(r['permanent_ties']), 12)
        self.assertEqual([x['outcome'] for x in r['points']], [0, 0])
        self.assertEqual([x['outcome'] for x in r['intervals']], [0, 1])
        self.assertIsNone(r['intervals'][-1]['right'])
        self.assertEqual(exact_ballot(money, power, b, 0, 1)['votes'], [0, 0, 0])
        self.assertEqual(exact_ballot(money, power, b, 0, Fraction(1)+Fraction(1, 10**30))['outcome'], 1)

    def test_zero_boundary_and_no_crossings(self):
        b = np.indices((4, 4, 4))[0]
        zero = np.zeros((4, 3), dtype=int)
        power = zero.copy(); power[1, 0] = 1
        r = partition_regimes(zero, power, b)
        self.assertEqual(r['nonnegative_roots'], 1)
        self.assertEqual(decode(r['roots'][0]['influence']), 0)
        self.assertEqual(len(r['points']), 1)
        self.assertEqual(r['points'][0]['outcome'], 0)
        self.assertEqual(r['intervals'][0]['outcome'], 1)
        r = partition_regimes(zero, zero, b)
        self.assertEqual(r['nonnegative_roots'], 0)
        self.assertEqual(len(r['permanent_ties']), 18)
        self.assertEqual(r['intervals'][0]['outcome'], 0)

    def test_outcome_can_return_to_previous_mode(self):
        # Positive power coefficients with the same total at every outcome.
        # This finite game goes central -> compensated -> central as lambda rises.
        money = [[-3, 4, 4], [2, 0, 4], [5, -4, 5], [-1, -4, 0]]
        power = [[3, 6, 1], [5, 2, 3], [5, 4, 1], [1, 8, 1]]
        b = ballots()
        r = partition_regimes(money, power, b)
        self.assertLessEqual(r['nonnegative_roots'], 18)
        self.assertEqual([decode(x['influence']) for x in r['roots']],
                         [Fraction(0), Fraction(1, 2), Fraction(2, 3), Fraction(1), Fraction(2), Fraction(4)])
        compressed = []
        for interval in r['intervals']:
            if not compressed or compressed[-1] != interval['outcome']:
                compressed.append(interval['outcome'])
            lo = decode(interval['left'])
            hi = decode(interval['right']) if interval['right'] else None
            samples = [lo+Fraction(1, 7), lo+1000] if hi is None else [
                lo+(hi-lo)/7, lo+6*(hi-lo)/7,
            ]
            for sample in samples:
                self.assertEqual(exact_ballot(money, power, b, 0, sample)['outcome'],
                                 interval['outcome'])
        self.assertEqual(compressed, [2, 1, 2])

    def test_structural_veto_and_exact_binding_threshold(self):
        # Group 0 needs lambda >= max(2/2, 3/1, 1/3)=3 to prefer pause.
        money = [[2, 1, 1], [3, 1, 1], [1, 1, 1], [0, 0, 0]]
        power = [[2, 0, 0], [3, 0, 0], [1, 0, 0], [4, 0, 0]]
        result = veto_certificate(money, power, (5, 3, 2), .51,
                                  influence=4, budget=10, public_best=1)
        self.assertEqual(len(result), 1)
        v = result[0]
        self.assertEqual(v['player'], 0)
        self.assertEqual(v['other_groups_units'], 5)
        self.assertEqual(v['required_units'], 6)
        self.assertTrue(v['strictly_prefers_pause'])
        self.assertEqual(decode(v['weakly_prefers_pause_region']['lower']), 3)
        self.assertIsNone(v['weakly_prefers_pause_region']['upper'])
        self.assertEqual(v['binding_modes_at_lower_bound'], [1])
        self.assertEqual(decode(v['additional_net_cash_per_fund']), 1)
        self.assertEqual(v['additional_net_cash_billion_usd'], 10)
        self.assertEqual(veto_certificate(money, power, (4, 3, 3), .51), [])
        b = ballots((5, 3, 2))
        for rotation in range(3):
            self.assertEqual(exact_ballot(money, power, b, rotation, 4)['outcome'], 3)

    def test_actual_project_has_positive_public_npv_but_is_blocked(self):
        x = find_example()
        self.assertEqual(x['scenario'], 'initial')
        self.assertEqual(x['country'], 'USA')
        self.assertEqual(x['project'], [0, 1])
        self.assertEqual(x['reference_vote']['outcome'], 3)
        self.assertEqual(x['floating_reference_outcome'], 3)
        self.assertEqual(x['vote_at_zero']['outcome'], 1)
        self.assertGreater(x['public_net_gain_per_fund'], .6)
        m = [[decode(v) for v in row] for row in x['partition']['money']]
        p = [[decode(v) for v in row] for row in x['partition']['power']]
        np.testing.assert_allclose([float(sum(row)) for row in m], x['cash_per_fund'], atol=1e-14)
        v = x['veto_groups'][0]
        cutoff = decode(v['weakly_prefers_pause_region']['lower'])
        # Live macro/power coefficients can differ at continuation-game ties
        # across numerical runtimes. Their algebraic cutoff must still be exact.
        player = v['player']
        dm = m[1][player]-m[3][player]
        dp = p[1][player]-p[3][player]
        self.assertGreater(dm, 0)
        self.assertLess(dp, 0)
        self.assertEqual(cutoff, -dm/dp)
        self.assertGreater(cutoff, 0)
        self.assertLess(cutoff, 1)
        for mode in range(3):
            self.assertLessEqual(m[mode][player]-m[3][player]
                                 +cutoff*(p[mode][player]-p[3][player]), 0)
        self.assertEqual(v['binding_modes_at_lower_bound'], [1])
        b = ballots(x['control'])
        self.assertEqual(exact_ballot(m, p, b, x['rotation'], cutoff)['outcome'], 1)
        self.assertEqual(exact_ballot(m, p, b, x['rotation'], cutoff+Fraction(1, 10**30))['outcome'], 3)
        for interval in x['partition']['intervals']:
            sample = decode(interval['sample'])
            self.assertEqual(interval['outcome'], 1 if sample < cutoff else 3)

    def test_published_frozen_coefficients_certify_all_exact_regimes(self):
        # This pins the published numerical example, independently of NumPy's
        # live continuation calculations. No floating forecast is recomputed.
        path = (Path(__file__).resolve().parents[1] / 'benchmarks/solver'
                / 'project-valued-20261212/local-veto.json')
        x = json.loads(path.read_text())
        stored = x['partition']
        m = [[decode(v) for v in row] for row in stored['money']]
        p = [[decode(v) for v in row] for row in stored['power']]
        v = x['veto_groups'][0]
        cutoff = decode(v['weakly_prefers_pause_region']['lower'])
        self.assertEqual(cutoff, Fraction(8121404018116951, 9354284260915216))
        player = v['player']
        self.assertEqual(cutoff, -(m[1][player]-m[3][player])/(p[1][player]-p[3][player]))
        result = partition_regimes(m, p, ballots(x['control'], v['required_units']), x['rotation'])
        self.assertEqual(result['nonnegative_roots'], 11)
        self.assertEqual(result['roots'], stored['roots'])
        self.assertEqual(result['points'], stored['points'])
        self.assertEqual(result['intervals'], stored['intervals'])


if __name__ == '__main__':
    unittest.main()
