package main

import "testing"

func TestLaterInvestmentRolloutConditionsFirstStepThenReturnsToRights(t *testing.T) {
	for _, stage := range []string{"autonomy", "proposal"} {
		t.Run(stage, func(t *testing.T) {
			sample, m, view, _, action, provider := laterPlanningFixture(t, stage)
			for len(m.Economy.Supply) < 6 {
				m.Economy.Supply = append(m.Economy.Supply, m.Economy.Supply[0])
				m.Economy.GridCap = append(m.Economy.GridCap, m.Economy.GridCap[0])
			}
			for len(m.Economy.Growth) < 7 {
				m.Economy.Growth = append(m.Economy.Growth, 1)
			}
			calls := 0
			model, err := NewSimulationRolloutModel(m, SimulationRolloutOptions{
				Country: 0, Actor: 1, Stage: stage,
				Posterior: func(v PlannerObservation, d PlanningDraws, _ *SimulationModel) (SimulationState, error) {
					calls++
					if v.InformationKey != view.InformationKey || d.GlobalYear() != 0 {
						t.Fatal("wrong opening information set")
					}
					return sample.Clone(), nil
				}, Year: PlanningYearOptions{Provider: provider, MaxValueCalls: 40000},
			})
			if err != nil {
				t.Fatal(err)
			}
			terminal := ContinuationFunc(func(v PlannerObservation) ([]float64, error) {
				data, err := simulationObservationData(v)
				if err != nil {
					return nil, err
				}
				if data.Stage != "rights" || v.GlobalYear != 6 {
					t.Fatal("later initial stage leaked into a later year's starting stage")
				}
				return []float64{1}, nil
			})
			_, err = EvaluateRollouts(model, sample, 0, &DecisionAction{ID: "conditional-later-choice", Data: action}, terminal,
				RolloutOptions{Paths: 1, Horizon: 6, PolicyHorizon: 6, Seed: 8991, MaxStepEvaluations: 6, StartGlobalYear: 0})
			if err != nil {
				t.Fatal(err)
			}
			if calls != 1 {
				t.Fatal("posterior was reset between consecutive planning years")
			}
		})
	}
}
