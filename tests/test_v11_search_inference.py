import copy
import json
from pathlib import Path
import unittest

import numpy as np

from versions.v11.search import (fixed_search_design,additional_search_proposals,
    balanced_rung,freeze_primary_finalists,freeze_robust_rule)
from versions.v11.inference import freeze_power,paired_contrast,world_mass

ROOT=Path(__file__).resolve().parents[1]


class SearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.design,cls.pool=fixed_search_design(json.loads((ROOT/'versions/v11/protocol.json').read_bytes()))

    def scores(self,policies,stage,n):
        return {p['id']:dict(stage=stage,completed_paths=n,failed_paths=0,mean_gdp=float(100+i)) for i,p in enumerate(policies)}

    def test_complete_balanced_search_and_validation(self):
        initial=self.design['initial'];self.assertEqual(len(initial),576)
        scores=self.scores(initial,'search',16)
        extras=additional_search_proposals(self.design,self.pool,scores,'d000')
        self.assertEqual(len(extras),96)
        for family in ('D','T','H'):
            self.assertEqual(sum(p['family']==family for p in initial),192)
            self.assertEqual(sum(p['family']==family for p in extras),32)
        policies=initial+extras
        rung2=balanced_rung(policies,self.scores(policies,'search',16),paths=16,per_cell=3)
        self.assertEqual(len(rung2),144)
        rung3=balanced_rung(rung2,self.scores(rung2,'search',64),paths=64,per_cell=1)
        self.assertEqual(len(rung3),48)
        selection=freeze_primary_finalists(rung3,self.scores(rung3,'validation',256))
        self.assertEqual(selection['slot_count'],15)
        self.assertEqual(len(selection['slots']),15)
        for cell in range(4):
            rights=[selection['slots'][f'rights{cell}:{f}']['rights'] for f in ('D','T','H')]
            self.assertEqual(rights,[rights[0]]*3)
        with self.assertRaises(ValueError):freeze_primary_finalists(rung3,self.scores(rung3,'final',256))
        broken=self.scores(rung3,'validation',256);broken[rung3[0]['id']]['failed_paths']=1
        with self.assertRaises(ValueError):freeze_primary_finalists(rung3,broken)

    def test_missing_and_duplicate_candidates_cannot_rank(self):
        p=self.design['initial']
        with self.assertRaises(ValueError):balanced_rung(p,self.scores(p[:-1],'search',16),paths=16,per_cell=3)
        with self.assertRaises(ValueError):balanced_rung(p+[p[0]],self.scores(p,'search',16),paths=16,per_cell=3)

    def test_robust_rectangle_minimax_not_average_and_no_confirmation(self):
        initial=self.design['initial'];policies=[p for f in ('D','T','H') for p in [r for r in initial if r['family']==f][:4]]
        shortlist=dict(candidates=[dict(policy=p) for p in policies],selection_sha256='a'*64)
        worlds=[f'd{i:03d}' for i in range(16)]
        rectangle={w:self.scores(policies,'validation',256) for w in worlds}
        for rows in rectangle.values():
            for row in rows.values():row['mean_gdp']=90.
            rows[policies[0]['id']]['mean_gdp']=99.
            rows[policies[1]['id']]['mean_gdp']=98.
        rectangle['d015'][policies[0]['id']]['mean_gdp']=0.
        benchmark={w:dict(stage='validation',completed_paths=256,failed_paths=0,mean_gdp=100.) for w in worlds}
        result=freeze_robust_rule(shortlist,rectangle,benchmark,dict.fromkeys(worlds,100.))
        self.assertEqual(result['policy']['id'],policies[1]['id'])
        self.assertFalse(result['confirmation_outcomes_used'])
        rectangle['c000']=rectangle.pop('d000')
        with self.assertRaises(ValueError):freeze_robust_rule(shortlist,rectangle,benchmark,dict.fromkeys(worlds,100.))


class InferenceTests(unittest.TestCase):
    def test_power_floor_cap_zero_variance_and_fixed_family(self):
        def lock(values):return freeze_power({'x':dict(differences=values,reference_gdp=100)},family='primary',expected_ids=['x'],stage='pilot')
        small=lock(np.tile([-.01,.01],256));self.assertEqual(small['locked_n'],2048)
        self.assertEqual(small['multiplicity'],960)
        high=lock(np.tile([-1000.,1000.],256));self.assertIsNone(high['locked_n'])
        zero=lock(np.zeros(512));self.assertEqual(zero['proposed_n'],8192);self.assertIsNone(zero['locked_n'])
        with self.assertRaises(ValueError):freeze_power({'x':dict(differences=np.ones(512),reference_gdp=100)},family='primary',expected_ids=['x'],stage='final')
        with self.assertRaises(ValueError):lock(np.ones(511))

    def test_numerical_uncertainty_can_remove_statistical_win(self):
        kwargs=dict(family='primary',locked_n=2048,reference_gdp=100.,stage='final')
        passed=paired_contrast(np.ones(2048),np.zeros(128),**kwargs)
        self.assertEqual(passed['verdict'],'positive')
        uncertain=paired_contrast(np.ones(2048),np.full(128,.3),**kwargs)
        self.assertEqual(uncertain['verdict'],'unresolved')
        self.assertFalse(uncertain['numerical_precision_passed'])
        with self.assertRaises(ValueError):paired_contrast(np.ones(2047),np.zeros(128),**kwargs)

    def test_prefix_scope_width_mass_and_denominators(self):
        partial=world_mass(['positive']*32)
        self.assertGreater(partial['positive_mass_lower_bound'],.7)
        self.assertFalse(partial['positive_mass_claim'])
        complete=world_mass(['positive']*64);self.assertTrue(complete['positive_mass_claim'])
        width=world_mass(['positive']*21,conditional_width=True,expected_worlds=21)
        self.assertAlmostEqual(width['positive_mass_lower_bound'],.6338445178846773)
        self.assertTrue(width['positive_mass_claim']);self.assertEqual(width['statements_consumed'],1)
        missing=world_mass(['positive']*20+['unresolved'],conditional_width=True,expected_worlds=21)
        self.assertLess(missing['positive_mass_lower_bound'],width['positive_mass_lower_bound'])
        with self.assertRaises(ValueError):world_mass(['positive']*20,conditional_width=True,expected_worlds=21)


if __name__=='__main__':unittest.main()
