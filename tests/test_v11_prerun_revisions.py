"""Pre-run scientific invariants: immutable inputs, matching and reserve scope.

These tests evaluate declarations and exact arithmetic, not economic outcomes
or convergence of the unimplemented full dynamic solver.
"""
from copy import deepcopy
import hashlib
import itertools
import json
import math
from pathlib import Path
import unittest

from scripts import freeze_v11_design as freeze
from scripts import plan_v11_study as planner
from versions.v11 import design

ROOT = Path(__file__).resolve().parents[1]
WORLD_SHA = '2b1880883cb523e4a42746471d221cb495c7364722848bbd2269bf4043a017d3'


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True).encode()


class PrerunRevisions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw_protocol = (ROOT / 'versions/v11/protocol.json').read_bytes()
        cls.protocol = json.loads(cls.raw_protocol)
        cls.panels_path = ROOT / 'versions/v11/panels.json'
        cls.panels = json.loads(cls.panels_path.read_bytes())
        cls.raw_worlds = (ROOT / 'versions/v11/worlds.json').read_bytes()
        cls.worlds = json.loads(cls.raw_worlds)

    def test_primary_draws_and_frozen_file_are_preserved_byte_for_byte(self):
        self.assertEqual(hashlib.sha256(self.raw_worlds).hexdigest(), WORLD_SHA)
        self.assertEqual((ROOT / 'versions/v11/worlds.json.sha256').read_text(),
                         WORLD_SHA+'  worlds.json\n')
        receipt = planner.validate_frozen_world_binding(self.raw_protocol, self.raw_worlds)
        self.assertEqual(receipt['mode'], 'preserved_inputs_after_explicit_amendment')
        self.assertTrue(receipt['all_frozen_input_fields_reproduced'])
        self.assertFalse(receipt['frozen_files_written'])
        for role, population in self.worlds['populations'].items():
            self.assertEqual(freeze.sample_worlds(self.protocol, role), population)

    def test_preserved_hash_receipt_cannot_hide_a_changed_prior_or_namespace(self):
        for mutation in ('prior', 'namespace', 'anchor_count', 'receipt'):
            p = deepcopy(self.protocol)
            if mutation == 'prior':
                p['world_design']['parameter_priors']['discount']['value'] = .9
            elif mutation == 'namespace':
                p['random_streams']['namespace_hex_salts']['worlds'] = '0000000000000002'
            elif mutation == 'anchor_count':
                p['width_panel']['worlds'] = 7
            else:
                p['pre_run_amendments']['preserved_world_protocol_sha256'] = '0'*64
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                planner.validate_frozen_world_binding(encoded(p), self.raw_worlds)
        for mutation in ('generator', 'draw'):
            f = deepcopy(self.worlds)
            if mutation == 'generator':
                f['generator_sha256'] = '0'*64
            else:
                f['populations']['confirmation'][0]['parameters']['discount'] = .9
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                planner.validate_frozen_world_binding(self.raw_protocol, encoded(f))

    def test_original_exact_protocol_binding_still_works(self):
        current = freeze.encoded(freeze.build_manifest(self.raw_protocol))
        receipt = planner.validate_frozen_world_binding(self.raw_protocol, current)
        self.assertEqual(receipt['mode'], 'exact_protocol_hash')
        self.assertTrue(receipt['all_frozen_input_fields_reproduced'])

    def test_all_36_effective_settings_are_numeric_and_leave_base_untouched(self):
        base = deepcopy(self.worlds['populations']['confirmation'][0]['parameters'])
        before = deepcopy(base)
        settings = design.discount_compensation_settings(base)
        expected = set(itertools.product((.9, .97, .995), (0., .05, .1, .2), (6, 12, 24)))
        observed = {(row['parameters']['discount'], row['parameters']['compensation_cap_fraction'],
                     row['parameters']['H']) for row in settings}
        self.assertEqual(observed, expected)
        self.assertEqual(len(settings), 36)
        self.assertEqual(len({row['id'] for row in settings}), 36)
        self.assertEqual(base, before)
        for row in settings:
            self.assertTrue(row['terminal_solvability_required'])
            self.assertEqual(row['parameters'], before | row['overrides'])
        settings[0]['parameters']['trust_mean'] = -1
        self.assertEqual(base, before)
        self.assertNotEqual(settings[1]['parameters']['trust_mean'], -1)

    def test_compensation_does_not_spend_beyond_available_consumption(self):
        self.assertEqual([design.compensation_pool(400., 35., cap)
                          for cap in (0., .05, .1, .2)], [0., 20., 35., 35.])
        self.assertEqual(design.compensation_pool(0., 35., .2), 0.)
        for args in ((True, 35., .1), (400., -1., .1), (400., 35., .15),
                     (float('nan'), 35., .1), (400., float('inf'), .1), (400., 35., True)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                design.compensation_pool(*args)

    def test_sensitivity_budget_counts_the_registered_comparisons(self):
        worlds, betas, caps, horizons = range(8), (.9, .97, .995), (0., .05, .1, .2), (6, 12, 24)
        pairs = ('D-T', 'H-D', 'H-T')
        counts = {
            'within_cell_class_pairs': len(list(itertools.product(worlds, betas, caps, horizons, pairs))),
            'discount_response_differences': len(list(itertools.product(worlds, (.9, .995), caps, horizons, pairs))),
            'cap_response_differences': len(list(itertools.product(worlds, betas, (0., .05, .2), horizons, pairs))),
            'horizon_gap_differences': len(list(itertools.product(worlds, betas, caps, pairs))),
            'discount_horizon_DT_interactions': len(list(itertools.product(worlds, (.9, .995), caps))),
        }
        budget = design.discount_compensation_budget()
        self.assertEqual(counts, budget['contrast_components'])
        self.assertEqual(list(counts.values()), [864, 576, 648, 288, 64])
        self.assertEqual(sum(counts.values()), 2440)
        self.assertEqual(budget['policy_slots'], 864)
        search = set()
        for candidates, n in ((44, 16), (3, 64), (1, 256)):
            search.update(itertools.product(range(candidates), range(n)))
        self.assertEqual(len(search)+256, 1296)
        self.assertEqual(budget['search_validation_paths'], 864*(len(search)+256))
        panel = self.protocol['discount_compensation_sensitivity']
        self.assertEqual(panel['contrast_components'], counts)
        self.assertEqual(panel['anchor_world_ids'], self.worlds['panel_anchors']['general']['world_ids'])
        self.assertEqual(panel['matched_rights'], self.protocol['dimensions']['reference_rights'])
        self.assertEqual(panel['regimes'], ['D', 'T', 'H'])

    def test_new_panels_do_not_cross_the_original_H8_or_change_its_budget(self):
        panels = {p['id']: p for p in self.panels['panels']}
        self.assertEqual((panels['H8']['worlds'], panels['H8']['policy_slots'],
                          panels['H8']['contrast_slots'], panels['H8']['search_validation_paths']),
                         (8, 168, 192, 217728))
        self.assertEqual(panels['discount_compensation']['policy_slots'], 864)
        self.assertEqual(panels['shapley_middle_trust']['policy_slots'], 1024)
        self.assertEqual(panels['shapley_middle_trust']['contrast_slots'], 288)
        self.assertEqual(sum(p['policy_slots'] for p in panels.values()), 4862)
        self.assertEqual(sum(p['contrast_slots'] for p in panels.values()), 6616)
        self.assertEqual(sum(p.get('search_validation_paths', 0) for p in panels.values()), 2072304)
        self.assertEqual(sum(p.get('continuation_branch_slots', 0) for p in panels.values()), 384)
        self.assertEqual(self.panels['total_policy_slots']*16384, 79659008)
        self.assertEqual(self.panels['inference_family_cap'], 8192)
        self.assertEqual(self.protocol['inference']['secondary_family_cap'], 8192)
        self.assertEqual(self.protocol['secondary_panels_manifest']['sha256'],
                         hashlib.sha256(self.panels_path.read_bytes()).hexdigest())

    def test_second_shapley_changes_only_the_off_belief_baseline(self):
        base = deepcopy(self.worlds['populations']['confirmation'][0]['parameters'])
        before = deepcopy(base)
        identical = 0
        for bits in itertools.product('01', repeat=6):
            mask = ''.join(bits)
            a = design.shapley_belief_parameters(base, mask, 'perfect_trust_off')
            b = design.shapley_belief_parameters(base, mask, 'middle_trust_off')
            if mask[1] == '1':
                self.assertEqual(a, b)
                self.assertEqual(a, base)
                identical += 1
            else:
                self.assertEqual({key for key in a if a[key] != b[key]},
                                 {'exogenous_static_trust', 'trust_mean'})
                self.assertEqual((a['exogenous_static_trust'], b['exogenous_static_trust']), (1., .5))
                for key in ('imitation_eta', 'revision_nu', 'selection_rate', 'loyalty_trust_correlation'):
                    self.assertEqual(a[key], 0.)
                    self.assertEqual(b[key], 0.)
                self.assertEqual(b['candidate_competence_value'], 1.)
                self.assertEqual(b['candidate_loyalty_value'], .5)
        self.assertEqual(identical, 32)
        self.assertEqual(base, before)
        budget = design.second_shapley_budget()
        self.assertEqual(budget['identical_block2_on_policy_slots'], 512)
        self.assertEqual(budget['own_summary_contrasts'], 8*2*(1+6+2))
        self.assertEqual(budget['contrast_slots'], 288)
        self.assertFalse(budget['savings_counted_in_reservation'])

    def test_invalid_shapley_masks_cannot_accidentally_turn_blocks_off(self):
        for mask in ('', '00000', '0000000', '00x000', 0):
            with self.subTest(mask=mask), self.assertRaises(ValueError):
                design.shapley_belief_parameters({}, mask)
        with self.assertRaises(ValueError):
            design.shapley_belief_parameters({}, '111111', 'world_mean')

    def test_fallback_keeps_width_last_and_primary_prefixes_after_all_panels(self):
        ladder = design.compute_fallback_ladder()
        self.assertEqual(ladder, self.protocol['compute_fallback']['ordered_ladder'])
        secondary = [row['defer'] for row in ladder if row['tier'] == 'secondary']
        self.assertEqual(secondary[-2:], ['discount_compensation', 'H6'])
        self.assertEqual(secondary[:2], ['shapley_middle_trust', 'shapley'])
        first_secondary = min(row['order'] for row in ladder if row['tier'] == 'secondary')
        self.assertTrue(all(row['order'] < first_secondary for row in ladder if row['tier'] == 'optional'))
        last_secondary = max(row['order'] for row in ladder if row['tier'] == 'secondary')
        self.assertTrue(all(row['order'] > last_secondary for row in ladder if row['tier'] == 'primary_prefix'))
        self.assertEqual([r['primary_worlds'] for r in ladder if r['tier'] == 'primary_prefix'], [32, 16])
        self.assertEqual(ladder[-1]['tier'], 'stop')
        self.assertEqual(self.protocol['compute_fallback']['benchmark_trajectories'], 240)

    def test_prefix_mass_correction_is_fixed_across_three_nested_looks(self):
        ids = self.worlds['primary_world_mass_ids']
        for n in (16, 32, 64):
            scope = design.primary_prefix_scope(ids, n)
            self.assertEqual(scope['world_ids'], self.worlds['confirmation_prefix_ids'][str(n)])
            self.assertEqual(scope['primary_family_cap'], 960)
            self.assertEqual(scope['mass_family_cap'], 144)
            self.assertEqual(scope['mass_alpha_per_statement'], .01/144)
            self.assertEqual(scope['general_superiority_claim_allowed'], n == 64)
            self.assertEqual((scope['years'], scope['regimes'], scope['matched_rights_cells']),
                             (60, ['D', 'T', 'H'], 4))
            self.assertEqual(scope['paths_per_policy'], 'unchanged_locked_power_N')
        self.assertAlmostEqual((.01/144)**(1/21), .6338445178846773)
        self.assertEqual(self.protocol['width_panel']['all_positive_mass_lower_at_complete_stratum'],
                         (.01/144)**(1/21))
        self.assertEqual(self.protocol['inference']['world_mass_alpha_per_statement'], .01/144)

    def test_common_exogenous_numeraire_deflates_every_cash_equivalent_term(self):
        declaration = self.protocol['normalization']['common_monetary_numeraire']
        self.assertEqual(declaration['B_ref0'], 615.394)
        self.assertEqual(declaration['g_ref'], 1/35)
        self.assertFalse(declaration['endogenous_inputs_allowed'])
        money = {'income': 400., 'net_transfers': -30., 'rents': 12.}
        private = {'influence': 2., 'office': 3., 'attachment_cost': -1.}
        total0 = 382./615.394 + 4.
        self.assertAlmostEqual(design.normalized_monetary_utility(money, private, 0), total0)
        self.assertAlmostEqual(design.normalized_monetary_utility(money, private, 60),
                               total0*math.exp(-60/35))
        # A purely private office/influence flow is also deflated, never indexed separately.
        self.assertAlmostEqual(design.normalized_monetary_utility({}, {'office': 3.}, 35), 3./math.e)
        # The same nominal amount is identical whether represented as actual cash or a cash equivalent.
        self.assertAlmostEqual(design.normalized_monetary_utility({'rent': 615.394}, {}, 60),
                               design.normalized_monetary_utility({}, {'office': 1.}, 60))
        self.assertEqual(money, {'income': 400., 'net_transfers': -30., 'rents': 12.})

    def test_approval_is_not_a_terminal_finiteness_certificate(self):
        gate = self.protocol['dynamic_solution']['terminal_solvability']
        self.assertEqual(gate['status'], 'approved_normalization_finite_tail_certificate_and_audit_pending')
        self.assertTrue(gate['mandatory'])
        self.assertTrue(gate['numerical_tail_fit_is_not_a_finiteness_proof'])
        self.assertEqual(set(gate['checked_discount_status']), {'0.9', '0.97', '0.995'})
        self.assertTrue(all(value == 'amended_model_tail_certificate_required'
                            for value in gate['checked_discount_status'].values()))
        self.assertIn('power_N_lock', gate['blocked_operations'])
        self.assertIn('full_game_scientific_pilot', gate['blocked_operations'])
        self.assertIn('explicitly_labeled_component_benchmarks', gate['allowed_operations'])
        diagnostic = gate['legacy_discount_diagnostic']
        r = .97*math.exp(1/35)
        self.assertAlmostEqual(diagnostic['effective_ratio'], r)
        self.assertAlmostEqual(diagnostic['tail_fraction_after_60'], r**60)
        self.assertEqual(self.protocol['discount_compensation_sensitivity']['axes']['discount'], [.9, .97, .995])


if __name__ == '__main__':
    unittest.main()
