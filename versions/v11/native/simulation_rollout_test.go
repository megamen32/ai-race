package main

import (
	"reflect"
	"testing"
)

func TestOpeningRolloutUsesProductionTransitionPrimitivesAndCommonClock(t *testing.T) {
	actual, m := openingBeliefFixture(t, 7301, 0)
	for len(m.Economy.Supply) < 6 {
		last := len(m.Economy.Supply) - 1
		m.Economy.Supply = append(m.Economy.Supply, m.Economy.Supply[last])
		m.Economy.GridCap = append(m.Economy.GridCap, m.Economy.GridCap[last])
	}
	for len(m.Economy.Growth) < 7 {
		m.Economy.Growth = append(m.Economy.Growth, m.Economy.Growth[len(m.Economy.Growth)-1])
	}
	v, err := ProjectSimulation(actual, 0, 0, "rights")
	if err != nil {
		t.Fatal(err)
	}
	_, _, o := annualFixture(t)
	model, err := NewSimulationRolloutModel(m, SimulationRolloutOptions{
		Country: 0, Actor: 0, Posterior: SampleOpeningSimulationBelief,
		Year: PlanningYearOptions{Provider: o.Provider, MaxValueCalls: 40000},
	})
	if err != nil {
		t.Fatal(err)
	}
	var terminalYears []int
	tail := ContinuationFunc(func(v PlannerObservation) ([]float64, error) {
		terminalYears = append(terminalYears, v.GlobalYear)
		if features, err := model.Features(v); err != nil || len(features) != simulationContinuationFeatures {
			t.Fatalf("terminal permitted feature map failed: %v", err)
		}
		return []float64{1}, nil
	})
	a := DefaultInvestmentAction(actual.Countries[0])
	a.Autonomy[0] = 1
	before := actual.Clone()
	result, err := EvaluateRollouts(model, actual, 0, &DecisionAction{ID: "focal-rights", Data: a}, tail,
		RolloutOptions{Paths: 1, Horizon: 6, PolicyHorizon: 6, Seed: 3801, MaxStepEvaluations: 6, StartGlobalYear: 0})
	if err != nil {
		t.Fatal(err)
	}
	if result.InformationKey != v.InformationKey || result.StepEvaluations != 6 || !reflect.DeepEqual(terminalYears, []int{6}) || !reflect.DeepEqual(actual, before) {
		t.Fatal("rollout lost its information start, independent path clock or actual-state isolation")
	}
}
