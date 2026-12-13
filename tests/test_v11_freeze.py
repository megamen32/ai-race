"""Input-only tests for IID worlds, namespace isolation and frozen anchors."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts import freeze_v11_design as freeze


ROOT = Path(__file__).resolve().parents[1]


def protocol():
    return json.loads((ROOT / 'versions/v11/protocol.json').read_text())


class FrozenWorlds(unittest.TestCase):
    def test_exact_role_populations_are_disjoint_and_prefix_stable(self):
        plan = protocol()
        confirmation = freeze.sample_worlds(plan, 'confirmation')
        discovery = freeze.sample_worlds(plan, 'discovery')
        self.assertEqual([world['id'] for world in confirmation], [f'c{i:03d}' for i in range(64)])
        self.assertEqual([world['id'] for world in discovery], [f'd{i:03d}' for i in range(16)])
        self.assertEqual(freeze.encoded(confirmation[:16]),
                         freeze.encoded(freeze.sample_worlds(plan, 'confirmation', 16)))
        self.assertTrue(set(world['id'] for world in confirmation).isdisjoint(
            world['id'] for world in discovery))

    def test_outcome_namespace_and_other_coordinates_cannot_shift_world_draws(self):
        original = protocol()
        expected = freeze.sample_worlds(original, 'confirmation', 16)
        changed = deepcopy(original)
        changed['random_streams']['namespace_hex_salts']['final'] = '0000000000000001'
        self.assertEqual(expected, freeze.sample_worlds(changed, 'confirmation', 16))
        changed['world_design']['parameter_priors']['extra_coordinate'] = dict(kind='uniform', lower=0., upper=1.)
        observed = freeze.sample_worlds(changed, 'confirmation', 16)
        for before, after in zip(expected, observed):
            self.assertEqual(before['parameters'],
                             {key: value for key, value in after['parameters'].items() if key != 'extra_coordinate'})
        changed = deepcopy(original)
        changed['random_streams']['namespace_hex_salts']['worlds'] = '0000000000000002'
        self.assertNotEqual(expected, freeze.sample_worlds(changed, 'confirmation', 16))
        self.assertEqual(freeze.sample_worlds(original, 'discovery'), freeze.sample_worlds(changed, 'discovery'))

    def test_optional_32_sensitivity_worlds_have_separate_ids_and_streams(self):
        plan = protocol()
        plan['world_design'].pop('sensitivity_validation_worlds', None)
        self.assertEqual(freeze.sample_worlds(plan, 'sensitivity_validation'), [])
        confirmations = freeze.sample_worlds(plan, 'confirmation')
        discoveries = freeze.sample_worlds(plan, 'discovery')
        plan['world_design']['sensitivity_validation_worlds'] = 32
        independent = freeze.sample_worlds(plan, 'sensitivity_validation')
        self.assertEqual([world['id'] for world in independent], [f's{i:03d}' for i in range(32)])
        self.assertEqual(confirmations, freeze.sample_worlds(plan, 'confirmation'))
        self.assertEqual(discoveries, freeze.sample_worlds(plan, 'discovery'))
        manifest = freeze.build_manifest(json.dumps(plan).encode())
        self.assertFalse(set(manifest['sensitivity_validation_ids']) & set(manifest['primary_world_mass_ids']))
        plan['random_streams']['namespace_hex_salts']['surrogate_validation'] = '0000000000000003'
        self.assertNotEqual(independent, freeze.sample_worlds(plan, 'sensitivity_validation'))
        self.assertEqual(confirmations, freeze.sample_worlds(plan, 'confirmation'))

    def test_every_value_obeys_its_prior_and_only_exact_aliases_are_resolved(self):
        plan = protocol()
        priors = freeze.prepare_priors(plan['world_design']['parameter_priors'])
        for world in freeze.sample_worlds(plan, 'confirmation'):
            for name, value in world['parameters'].items():
                prior = priors[name]
                if prior['kind'] == 'categorical':
                    self.assertIn(value, prior['values'])
                elif prior['kind'] == 'uniform':
                    self.assertGreaterEqual(value, prior['lower'])
                    self.assertLess(value, prior['upper'])
                else:
                    self.assertEqual(value, prior['value'])
            self.assertEqual(world['derived']['entrenchment_kappa'], world['parameters']['entrenchment_delta'])
            self.assertIn('asset_depreciation', world['unevaluated_derived'])
            self.assertNotIn('asset_depreciation', world['parameters'])

    def test_bytes_checksums_and_immutable_rerun_are_deterministic(self):
        raw = (ROOT / 'versions/v11/protocol.json').read_bytes()
        first = freeze.encoded(freeze.build_manifest(raw))
        self.assertEqual(first, freeze.encoded(freeze.build_manifest(raw)))
        decoded = json.loads(first)
        self.assertEqual(decoded['protocol_sha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(len(decoded['primary_world_mass_ids']), 64)
        self.assertTrue(all(name.startswith('c') for name in decoded['primary_world_mass_ids']))
        with tempfile.TemporaryDirectory() as temporary:
            source, out = Path(temporary) / 'protocol.json', Path(temporary) / 'worlds.json'
            source.write_bytes(raw)
            self.assertTrue(freeze.freeze(source, out)['created'])
            self.assertFalse(freeze.freeze(source, out)['created'])
            self.assertEqual(out.read_bytes(), first)
            self.assertEqual(Path(str(out)+'.sha256').read_text(),
                             hashlib.sha256(first).hexdigest()+'  worlds.json\n')
            changed = json.loads(raw)
            changed['random_streams']['master_seed'] += 1
            source.write_text(json.dumps(changed))
            with self.assertRaisesRegex(ValueError, 'Frozen artifact differs'):
                freeze.freeze(source, out)
            self.assertEqual(out.read_bytes(), first)


class PriorValidation(unittest.TestCase):
    def test_relative_weights_are_normalized_and_zero_mass_bins_never_draw(self):
        class Uniform:
            def __init__(self, value): self.value = value
            def random(self): return self.value
        prior = freeze.prepare_priors({'x': dict(kind='categorical', values=[1, 2, 3],
                                                 relative_weights=[0, 2, 6])})['x']
        self.assertEqual(prior['probabilities'], [0., .25, .75])
        for u, expected in [(0., 2), (.249, 2), (.25, 3), (.999999999, 3)]:
            self.assertEqual(freeze.draw(prior, Uniform(u)), expected)
        scaled = freeze.prepare_priors({'x': dict(kind='categorical', values=[1, 2, 3],
                                                  relative_weights=[0, 20, 60])})['x']
        self.assertEqual(prior, scaled)

    def test_invalid_distributions_and_seed_transport_fail(self):
        invalid = [dict(kind='categorical', values=[], relative_weights=[]),
                   dict(kind='categorical', values=[1, 2], relative_weights=[1]),
                   dict(kind='categorical', values=[1, 2], relative_weights=[1, -1]),
                   dict(kind='categorical', values=[1, 2], relative_weights=[0, 0]),
                   dict(kind='categorical', values=[1, 1], relative_weights=[1, 1]),
                   dict(kind='categorical', values=[1], relative_weights=[float('nan')]),
                   dict(kind='uniform', lower=2, upper=1),
                   dict(kind='uniform', lower=1, upper=1),
                   dict(kind='fixed', value=float('inf')), dict(kind='fixed', value=True),
                   dict(kind='derived', expression=''), dict(kind='python', expression='1+1')]
        for prior in invalid:
            with self.subTest(prior=prior), self.assertRaises(ValueError):
                freeze.prepare_priors({'x': prior})
        for bad in (True, 1.5, -1, 2**64):
            plan = protocol()
            plan['random_streams']['master_seed'] = bad
            with self.assertRaises(ValueError):
                freeze.sample_worlds(plan, 'confirmation', 1)
        plan = protocol()
        salts = plan['random_streams']['namespace_hex_salts']
        salts['worlds'] = salts['final']
        with self.assertRaisesRegex(ValueError, 'distinct salts'):
            freeze.sample_worlds(plan, 'confirmation', 1)

    def test_non_alias_derived_text_is_metadata_not_executable(self):
        with tempfile.TemporaryDirectory() as temporary:
            sentinel = Path(temporary) / 'must_not_exist'
            expression = f"__import__('pathlib').Path({str(sentinel)!r}).touch()"
            plan = protocol()
            plan['world_design']['parameter_priors']['expression_probe'] = dict(kind='derived', expression=expression)
            prepared = freeze.prepare_priors(plan['world_design']['parameter_priors'])
            self.assertEqual(prepared['expression_probe']['expression'], expression)
            self.assertIn('expression_probe', freeze.sample_worlds(plan, 'confirmation', 1)[0]['unevaluated_derived'])
            self.assertFalse(sentinel.exists())


class InputAnchors(unittest.TestCase):
    def test_normalization_max_min_and_world_id_ties(self):
        priors = freeze.prepare_priors({'x': dict(kind='uniform', lower=0, upper=100),
                                        'y': dict(kind='uniform', lower=0, upper=1)})
        worlds = [dict(id=f'c{i:03d}', parameters=dict(x=x, y=y, trust_mean=trust))
                  for i, (x, y, trust) in enumerate([(0, 0, .5), (100, 0, .2),
                                                    (0, 1, .5), (50, .5, .2)])]
        selected = freeze.select_anchors(worlds, 3, priors)
        self.assertEqual(selected['world_ids'], ['c000', 'c001', 'c002'])
        selected = freeze.select_anchors(worlds, 8, priors, medium_trust=True)
        self.assertEqual(selected['world_ids'], ['c000', 'c002'])
        self.assertEqual(selected['shortfall'], 6)
        changed = [dict(world, arbitrary_outcome=1e9*(3-i)) for i, world in enumerate(reversed(worlds))]
        self.assertEqual(selected, freeze.select_anchors(changed, 8, priors, medium_trust=True))

    def test_real_panel_ids_are_confirmation_subsets_and_width_is_medium_trust(self):
        manifest = freeze.build_manifest((ROOT / 'versions/v11/protocol.json').read_bytes())
        worlds = {world['id']: world for world in manifest['populations']['confirmation']}
        for plan in manifest['panel_anchors'].values():
            self.assertEqual(plan['requested'], 8)
            self.assertTrue(set(plan['world_ids']) <= worlds.keys())
            self.assertEqual(len(plan['world_ids'])+plan['shortfall'], 8)
        for identifier in manifest['panel_anchors']['width']['world_ids']:
            self.assertEqual(worlds[identifier]['parameters']['trust_mean'], .5)

    def test_width_confirmation_is_the_complete_midtrust_stratum_not_the_anchor_subset(self):
        manifest = freeze.build_manifest((ROOT / 'versions/v11/protocol.json').read_bytes())
        expected = sorted(world['id'] for world in manifest['populations']['confirmation']
                          if world['parameters']['trust_mean'] == .5)
        self.assertEqual(manifest['width_confirmation_ids'], expected)
        self.assertEqual(manifest['width_confirmation_count'], len(expected))
        self.assertEqual(len(expected), 21)
        anchors = manifest['panel_anchors']['width']
        self.assertEqual(anchors['purpose'], 'pilot_and_diagnostics_only')
        self.assertTrue(set(anchors['world_ids']) < set(expected))
        self.assertTrue(set(expected) <= set(manifest['primary_world_mass_ids']))


if __name__ == '__main__':
    unittest.main()
