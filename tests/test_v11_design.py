"""Pre-run v11 design tests; no economic model or trajectories are executed."""
from __future__ import annotations

from collections import Counter
from dataclasses import FrozenInstanceError, asdict, replace
import itertools
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from versions.v11.design import (
    PowerRule, RightsRule, catalog_summary, classify_power,
    freeze_width_neighbors, iter_power_rules, iter_rights_rules, policy_id, stage_budgets,
)


class CatalogDesign(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.powers = tuple(iter_power_rules())
        cls.rights = tuple(iter_rights_rules())

    def test_exact_approved_counts_and_disjoint_classes(self):
        # These are independently derived from the agreed grid, including
        # strict se<s and the absence of an emergency-class override.
        self.assertEqual(len(self.powers), 1584)
        self.assertEqual(len(self.rights), 90)
        classes = {name: {rule for rule in self.powers if classify_power(rule) == name}
                   for name in ('D', 'T', 'H')}
        self.assertEqual({name: len(group) for name, group in classes.items()},
                         {'D': 396, 'T': 132, 'H': 1056})
        for left, right in itertools.combinations(classes, 2):
            self.assertFalse(classes[left] & classes[right])
        self.assertEqual(set.union(*classes.values()), set(self.powers))
        summary = catalog_summary()
        self.assertEqual(summary['raw_rights_rules'], 162)
        self.assertEqual(summary['raw_policies'], 256608)
        self.assertEqual(summary['canonical_policies'], 142560)
        self.assertEqual(summary['canonical_policies_by_class'],
                         {'D': 35640, 'T': 11880, 'H': 95040})

    def test_emergencies_are_strict_and_do_not_change_class(self):
        options = {}
        for support in (.3, .4, .5, .67, .8):
            options[support] = {(rule.se, rule.tau) for rule in self.powers if rule.s == support}
        self.assertEqual([len(options[support]) for support in options], [1, 5, 9, 9, 9])
        self.assertEqual(sum(not rule.emergency for rule in self.powers), 240)
        for rule in self.powers:
            if rule.emergency:
                self.assertLess(rule.se, rule.s)
                self.assertIn(rule.tau, (1, 2, 4, 8))
                self.assertEqual(rule.family, replace(rule, se=0., tau=0).family)
            else:
                self.assertEqual(rule.tau, 0)
        democratic_emergency = PowerRule(.67, .51, 4, 'all_holders', False, .3, 2)
        self.assertEqual(democratic_emergency.family, 'D')
        self.assertTrue(democratic_emergency.emergency)

    def test_same_complete_rights_axis_is_available_to_every_class(self):
        representatives = [next(rule for rule in self.powers if rule.family == family)
                           for family in ('D', 'T', 'H')]
        expected = {right.id for right in self.rights}
        observed = {}
        for power in representatives:
            # Rights cannot enter the power classifier or become a
            # class-specific catalog restriction.
            observed[power.family] = {right.id for right in iter_rights_rules()}
            self.assertEqual(observed[power.family], expected)
            self.assertEqual(len({policy_id(power, right) for right in self.rights}), 90)
        self.assertEqual(observed['D'], observed['T'])
        self.assertEqual(observed['T'], observed['H'])

    def test_false_guarantees_canonicalize_but_real_protections_do_not(self):
        raw = [RightsRule(a, o, term, quorum, blocker) for a, o, term, quorum, blocker in
               itertools.product((0., .25, .5), (0., .5, 1.), (0, 4, 8),
                                 (.51, .67, .8), ('none', 'opposition_quorum'))]
        self.assertEqual(len(raw), 162)
        self.assertEqual(len(set(raw)), 90)
        self.assertEqual(Counter(rule.blocker for rule in set(raw)),
                         {'none': 9, 'opposition_quorum': 81})
        for term, quorum in itertools.product((0, 4, 8), (.51, .67, .8)):
            base = RightsRule(0., 0., term, quorum, 'none')
            for a, o in itertools.product((0., .25, .5), (0., .5, 1.)):
                nominal = RightsRule(a, o, term, quorum, 'none')
                self.assertEqual(nominal, base)
                self.assertEqual(nominal.id, base.id)
                protected = RightsRule(a, o, term, quorum, 'opposition_quorum')
                self.assertEqual((protected.a_min, protected.o_min), (a, o))

    def test_unique_stable_axis_and_composite_identities(self):
        self.assertEqual(len(set(self.powers)), len(self.powers))
        self.assertEqual(len({rule.id for rule in self.powers}), 1584)
        self.assertEqual(len({rule.id for rule in self.rights}), 90)
        # Unique immutable axes imply a unique full Cartesian catalog.
        self.assertEqual(len({(p, b) for p in self.powers for b in self.rights}), 142560)
        for rule in self.powers[::97]:
            self.assertEqual(rule.id, PowerRule(**dict(reversed(list(asdict(rule).items())))).id)
            self.assertEqual(classify_power(rule.describe()), rule.family)
        power, rights = self.powers[0], self.rights[0]
        self.assertEqual(policy_id(power, rights), policy_id(PowerRule(**asdict(power)), RightsRule(**asdict(rights))))
        self.assertNotEqual(policy_id(power, rights), policy_id(power, self.rights[1]))
        self.assertEqual(catalog_summary()['catalog_sha256'],
                         '4b1c314f2012689ede382bab5df5e4f389257c238f420128844fedc3c1e0e0f0')

    def test_invalid_or_noncanonical_actions_are_rejected(self):
        base = dict(s=.67, r=.51, te=4, selector='all_holders', purge=False)
        invalid = [dict(s=True), dict(s=.30000000000000004), dict(s=float('nan')),
                   dict(r=.6), dict(te=4.), dict(te=True), dict(selector='class_name'),
                   dict(purge=1), dict(se=.67), dict(se=.3, tau=0), dict(se=0., tau=2)]
        for change in invalid:
            with self.subTest(change=change), self.assertRaises(ValueError):
                PowerRule(**(base | change))
        with self.assertRaises(ValueError):
            PowerRule(.3, 0., 0, 'inner_circle', True, .3, 1)
        with self.assertRaises(ValueError):
            RightsRule(.9, 1., 0, .67, 'none')
        with self.assertRaises(ValueError):
            RightsRule(.5, 1., 0, .67, 'leader_promise')

    def test_frozen_records_and_summary_cannot_change_cached_identity(self):
        with self.assertRaises(FrozenInstanceError):
            self.powers[0].s = .8
        summary = catalog_summary()
        expected = summary['catalog_sha256']
        summary['power_by_class']['D'] = -1
        summary['catalog_sha256'] = 'mutated'
        self.assertEqual(catalog_summary()['power_by_class']['D'], 396)
        self.assertEqual(catalog_summary()['catalog_sha256'], expected)


class BudgetDesign(unittest.TestCase):
    def test_cached_search_counts_unique_candidate_path_pairs(self):
        # Explicit union independently detects charging reused paths twice.
        observed = set()
        for candidates, paths in ((672, 16), (144, 64), (48, 256)):
            observed.update(itertools.product(range(candidates), range(paths)))
        budget = stage_budgets(1, 32)
        self.assertEqual(len(observed), 26880)
        self.assertEqual(budget['search_trajectories'], len(observed))
        self.assertEqual([row['trajectories_per_world'] for row in budget['search_rungs']],
                         [10752, 6912, 9216])
        self.assertEqual(budget['validation_trajectories'], 12288)
        self.assertEqual(budget['final_trajectories'], 480)

    def test_primary_64_world_reserved_totals_at_three_sample_sizes(self):
        expected = {2048: (1966080, 4472832), 4096: (3932160, 6438912),
                    8192: (7864320, 10371072)}
        for n_final, (final, total) in expected.items():
            budget = stage_budgets(64, n_final)
            self.assertEqual(budget['search_trajectories'], 1720320)
            self.assertEqual(budget['validation_trajectories'], 786432)
            self.assertEqual(budget['final_trajectories'], final)
            self.assertEqual(budget['total_trajectories'], total)
            self.assertEqual(budget['trajectory_years'], 60*total)
            self.assertEqual(budget['primary_comparison_family'], 960)
            self.assertIsNone(budget['v11_runtime'])
            self.assertIn('numerical audit', budget['excluded'])

    def test_world_prefix_batches_are_additive_and_do_not_recharge_history(self):
        full = stage_budgets(64, 2048)
        increments = [stage_budgets(n, 2048) for n in (16, 16, 32)]
        for field in ('search_trajectories', 'validation_trajectories',
                      'final_trajectories', 'total_trajectories'):
            self.assertEqual(full[field], sum(item[field] for item in increments))

    def test_invalid_sizes_fail_instead_of_truncating_or_coercing(self):
        for worlds, paths in ((0, 2), (-1, 2), (True, 2), (16., 2),
                              (16, 1), (16, True), (16, 4096.5)):
            with self.subTest(worlds=worlds, paths=paths), self.assertRaises(ValueError):
                stage_budgets(worlds, paths)


class WidthValidationFreeze(unittest.TestCase):
    def test_interior_validation_winner_adds_both_new_integer_neighbors(self):
        scores = {2: 90., 3: 94., 4: 97., 6: 105., 8: 100., 12: 98., 20: 96.}
        receipt = freeze_width_neighbors(scores)
        self.assertEqual(receipt['selected_width'], 6)
        self.assertEqual(receipt['new_neighbor_widths'], [5, 7])
        self.assertEqual(receipt['final_tested_widths'], [2, 3, 4, 5, 6, 7, 8, 12, 20])
        self.assertTrue(receipt['interior_of_original_grid'])
        self.assertFalse(receipt['final_outcomes_used'])
        self.assertEqual(receipt, freeze_width_neighbors(dict(reversed(list(scores.items())))))

    def test_ties_boundaries_and_existing_neighbors_are_not_fake_new_widths(self):
        equal = dict.fromkeys((2, 3, 4, 6, 8, 12, 20), 100.)
        low = freeze_width_neighbors(equal)
        self.assertEqual(low['selected_width'], 2)
        self.assertEqual(low['adjacent_integer_widths'], [3])
        self.assertEqual(low['new_neighbor_widths'], [])
        self.assertFalse(low['interior_of_original_grid'])
        high = freeze_width_neighbors(equal | {20: 101.})
        self.assertEqual(high['adjacent_integer_widths'], [19])
        self.assertEqual(high['new_neighbor_widths'], [19])
        self.assertFalse(high['interior_of_original_grid'])
        interior = freeze_width_neighbors(equal | {3: 102.})
        self.assertEqual(interior['adjacent_integer_widths'], [2, 4])
        self.assertEqual(interior['new_neighbor_widths'], [])

    def test_incomplete_or_nonfinite_validation_cannot_freeze_refinement(self):
        scores = dict.fromkeys((2, 3, 4, 6, 8, 12, 20), 100.)
        for invalid in ({2: 1., 20: 2.}, scores | {5: 1.}, scores | {4: float('nan')},
                        {str(k): v for k, v in scores.items()}, scores | {6: True}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                freeze_width_neighbors(invalid)


class FrozenProtocol(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.protocol = json.loads((ROOT / 'versions/v11/protocol.json').read_text())

    def test_protocol_is_planning_only_and_matches_catalog_and_budget_code(self):
        protocol = self.protocol
        self.assertEqual(protocol['status'], 'pre_run_design_no_v11_results')
        self.assertEqual(protocol['catalog'], catalog_summary())
        self.assertIsNone(protocol['runtime']['v11_seconds_per_trajectory'])
        self.assertIsNone(protocol['runtime']['v11_total_seconds'])
        self.assertIsNone(protocol['search']['n_final'])
        for n in (2048, 4096, 8192):
            self.assertEqual(protocol['primary_budget_scenarios'][str(n)], stage_budgets(64, n))

    def test_worlds_errors_and_rng_are_frozen_before_outcomes(self):
        protocol = self.protocol
        self.assertEqual(protocol['world_design']['primary_world_count'], 64)
        self.assertEqual(protocol['world_design']['prefix_gates'], [16, 32, 64])
        inference = protocol['inference']
        self.assertEqual(inference['primary_family_size'], 64*(4*3+3))
        self.assertAlmostEqual(sum(inference[name] for name in
            ('alpha_effect', 'alpha_numerical_audit', 'alpha_world_sampling', 'alpha_secondary_hypotheses')),
            inference['overall_alpha'], places=14)
        salts = protocol['random_streams']['namespace_hex_salts']
        self.assertEqual(len(set(salts.values())), len(salts))
        for salt in salts.values():
            self.assertEqual(len(salt), 16)
            self.assertGreaterEqual(int(salt, 16), 0)

    def test_discovery_worlds_are_separate_from_confirmation_and_charged_separately(self):
        world = self.protocol['world_design']
        self.assertEqual(world['discovery_world_count'], 16)
        self.assertEqual(world['primary_world_count'], 64)
        self.assertEqual(world['total_discovery_and_confirmation_worlds'], 80)
        self.assertEqual(world['sensitivity_validation_worlds'], 32)
        self.assertEqual(world['total_distinct_worlds'], 112)
        self.assertTrue(world['discovery_excluded_from_primary_mass'])
        self.assertTrue(world['discovery_excluded_from_robust_generalization'])
        salts = self.protocol['random_streams']['namespace_hex_salts']
        self.assertNotEqual(salts['discovery_worlds'], salts['worlds'])
        reservation = self.protocol['additional_budget_reservations']
        self.assertEqual(reservation['discovery_total_without_final'], 626688)
        self.assertEqual(reservation['robust_discovery_cross_evaluation_trajectories'], 49152)
        self.assertEqual(reservation['robust_holdout_final_slots'], 64)
        expected = {2048: 5279744, 4096: 7376896, 8192: 11571200, 16384: 19959808}
        for n, total in expected.items():
            self.assertEqual(reservation['scenarios'][str(n)]['primary_plus_discovery_plus_robust'], total)
            self.assertIsNone(reservation['scenarios'][str(n)]['runtime'])

    def test_program_directions_are_not_new_or_duplicated_physical_stocks(self):
        dimensions = self.protocol['dimensions']
        self.assertEqual(dimensions['policy_directions'], 3)
        self.assertEqual(len(dimensions['policy_direction_labels']), 3)
        self.assertFalse(set(dimensions['policy_direction_labels']) & set(dimensions['economic_stock_labels']))
        accounting = dimensions['direction_to_stock_accounting']
        self.assertFalse(accounting['directions_are_K_H_E'])
        self.assertFalse(accounting['directions_create_extra_capital'])
        self.assertTrue(accounting['direction_assets_partition_existing_stocks'])
        self.assertFalse(accounting['diagnostic_g_adds_output_penalty'])

    def test_money_grid_is_finite_and_amendment_quorum_is_not_unanimity(self):
        money = self.protocol['finite_actions']['compensation']
        self.assertEqual(money['main_money_units'], 16)
        self.assertEqual(money['audit_money_units'], 32)
        self.assertEqual(money['microgame_money_units'], 4)
        for actors in (2, 4, 20):
            self.assertEqual(money[f'main_vectors_n{actors}'], math.comb(actors+16,16))
        support = self.protocol['dynamic_solution']['amendment_support']
        self.assertEqual(support['individual_gain_condition_applies_to'], 'consenting_coalition_only')
        self.assertTrue(support['nonmember_losses_permitted'])
        self.assertTrue(support['explicit_veto_respected'])
        self.assertFalse(support['unfunded_side_payments_permitted'])

    def test_mechanism_masks_preserve_legal_succession_and_future_amendments(self):
        attribution = self.protocol['mechanism_attribution']
        self.assertEqual(len(attribution['mask_order']), 6)
        self.assertEqual(set(attribution['mask_order']), set(attribution['switches']))
        switches = attribution['switches']
        self.assertTrue(switches['belief_and_selection_channels']['legal_succession_retained'])
        self.assertTrue(switches['purges_and_emergency']['future_amendments_retained'])
        self.assertTrue(switches['lower_ossification']['constitutional_veto_retained'])
        empty = attribution['empty_mask']
        self.assertTrue(empty['legal_succession_enabled'])
        self.assertTrue(empty['future_amendments_enabled'])
        self.assertEqual(empty['effective_autonomy'], 0.)
        self.assertFalse(empty['emergency_enabled'])

    def test_explicit_stress_priors_are_valid_and_shared_by_classes(self):
        design = self.protocol['world_design']
        priors = design['parameter_priors']
        assigned = [name for block in design['sensitivity_blocks'].values() for name in block]
        self.assertEqual(len(assigned), len(set(assigned)))
        self.assertEqual(set(assigned), set(priors))
        for name, prior in priors.items():
            with self.subTest(parameter=name):
                self.assertTrue(prior['same_for_all_classes'])
                self.assertTrue(prior['units'])
                if prior['kind'] == 'categorical':
                    self.assertEqual(len(prior['values']), len(prior['relative_weights']))
                    self.assertTrue(all(weight > 0 for weight in prior['relative_weights']))
                    self.assertEqual(len(prior['values']), len(set(prior['values'])))
                elif prior['kind'] == 'uniform':
                    self.assertLess(prior['lower'], prior['upper'])
        self.assertIn(0., priors['revision_nu']['values'])
        self.assertIn(0., priors['imitation_eta']['values'])
        self.assertIn(0., priors['course_rate']['values'])

    def test_matched_rights_cells_are_valid_distinct_and_not_class_specific(self):
        cells = [RightsRule(**record) for record in self.protocol['search']['primary_matched_rights_cells']]
        self.assertEqual(len(cells), 4)
        self.assertEqual(len(set(cells)), 4)
        self.assertTrue(set(cells).issubset(set(iter_rights_rules())))
        self.assertEqual(self.protocol['dimensions']['reference_actors'], [4, 4])
        self.assertTrue(self.protocol['dimensions']['focal_only_width'])


if __name__ == '__main__':
    unittest.main()
