"""Diagnostics use the same numerical contract and forecast inputs as the race."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import numpy as np

from scripts.project_cost_mechanism import same_state
from scripts.project_mechanism import build


class DiagnosticInputs(unittest.TestCase):
    def test_single_observation_can_forecast_twenty_four_years(self):
        # A v7 evaluator with years=1 has an insufficient time-array buffer.
        # Executing the real farthest-horizon diagnostic catches that regression.
        result=build(horizons=(24,),offsets=(-1.,))
        self.assertEqual(len(result['initial_values']),6)
        self.assertEqual(len(result['threshold_values']),6)
        self.assertTrue(all(np.isfinite(row['expected_net_pv_per_fund'])
                            for row in result['threshold_values']))
        self.assertIn('versions/v9/exact.py',result['source_sha256'])
        self.assertIn('solvers/project_country.py',result['source_sha256'])

    def test_same_state_fee_uses_production_decision_api(self):
        value=dict(cash=np.array([.1,.2,.3]),pause_cash=0.,transfer=np.zeros(3),
                   success=np.ones(3),baseline_pv=20.,branch_pv=np.ones((3,3)))
        # Display utilities would choose a different mode. They must not be used
        # to replace the production evaluator's exact current decision.
        game=SimpleNamespace(current_values=Mock(return_value=np.zeros((4,3))),
                             power_outcome_values=Mock(return_value=np.zeros((4,3))))
        e=SimpleNamespace(politics=game,current_decision=Mock(return_value={
            'mode':2,'valuation':value,'constitution':0,'fee_fraction':.1}))
        record=dict(year=3,observed_macro_state=np.zeros((3,7)).tolist(),previous_modes=[0,0,0],
                    observed=[dict(climate=0,streak=0.,control_index=4,project_index=1,
                                   previous_constitution=0)])
        result=same_state(e,record,0,.1)
        self.assertEqual(result['mode'],2)
        self.assertEqual(e.current_decision.call_args.kwargs['fee_override'],.1)
        self.assertEqual(e.current_decision.call_args.kwargs['previous_constitution'],0)


if __name__=='__main__':unittest.main()
