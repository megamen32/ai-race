package main

import (
	"reflect"
	"testing"
)

func assertCurrentSignalBoundary(t *testing.T, view PlannerObservation) {
	t.Helper()
	data, err := simulationObservationData(view)
	if err != nil {
		t.Fatal(err)
	}
	if data.history.private == nil || data.history.public == nil ||
		data.history.private.event.Year != view.GlobalYear || data.history.private.event.Stage != "signals" ||
		data.history.public.event.Year != view.GlobalYear || data.history.public.event.Stage != "signals_public" {
		t.Fatalf("continuation sees stale current-year history at year%d", view.GlobalYear)
	}
	x, names, err := PermittedValueFeatures(view, &SimulationModel{Normalization: FrozenUtilityNormalization()})
	if err != nil {
		t.Fatal(err)
	}
	found := false
	for i, name := range names {
		if name == "history/lag0/age" {
			found = true
			if x[i] != 0 {
				t.Fatal("current signal history is lagged", x[i])
			}
		}
	}
	if !found {
		t.Fatal("current observation age feature missing")
	}
}

func TestPlanningObservationMatchesActualAnnualSignalBoundary(t *testing.T) {
	s, m, o := annualFixture(t)
	step, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	before := step.Next.Clone()
	got, err := PreparePlanningObservation(step.Next, m, o.Address)
	if err != nil {
		t.Fatal(err)
	}
	actual, err := AdvanceSimulationYear(step.Next, m, o)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(got, actual.Prepared) {
		t.Fatal("planning and actual training preparation differ")
	}
	if !reflect.DeepEqual(before, step.Next) {
		t.Fatal("preparing information mutated source history")
	}
	for c, p := range got.Countries {
		for i := range p.Holders {
			view, e := ProjectSimulation(got, c, i, "rights")
			if e != nil {
				t.Fatal(e)
			}
			assertCurrentSignalBoundary(t, view)
		}
	}
}

func TestTrainingContinuationUsesCurrentSignalsAtBothAuditHorizons(t *testing.T) {
	sample, _, m, o := capturedTrainingRoots(t)
	seen := map[int]int{}
	tail := ContinuationFunc(func(view PlannerObservation) ([]float64, error) {
		assertCurrentSignalBoundary(t, view)
		seen[view.GlobalYear]++
		return []float64{0}, nil
	})
	opts := TrainingRolloutOptions{Horizon: 12, PolicyHorizon: 6, Paths: 1, Seed: 910251, MaxValueCalls: 1000000,
		AllowDoubledHorizon: true, Year: PlanningYearOptions{Provider: o.Provider, MaxValueCalls: 50000},
		Continuation: tail, Checkpoints: []TrainingCheckpointSpec{{Name: "H", Horizon: 6, Continuation: tail}, {Name: "2H", Horizon: 12, Continuation: tail}}}
	if _, err := EvaluateTrainingInvestment(sample, m, opts); err != nil {
		t.Fatal(err)
	}
	if seen[6] != 1 || seen[12] != 2 {
		t.Fatal("missing or duplicate audited terminal observations", seen)
	}
}

func TestPosteriorRolloutContinuationUsesCurrentSignals(t *testing.T) {
	sample, _, m, o := capturedTrainingRoots(t)
	model, err := NewSimulationRolloutModel(m, SimulationRolloutOptions{Country: sample.Context.Country, Actor: sample.Context.Actor,
		Posterior: SampleOpeningSimulationBelief, Year: PlanningYearOptions{Provider: o.Provider, MaxValueCalls: 50000}})
	if err != nil {
		t.Fatal(err)
	}
	seen := 0
	tail := ContinuationFunc(func(view PlannerObservation) ([]float64, error) {
		assertCurrentSignalBoundary(t, view)
		seen++
		return []float64{0}, nil
	})
	first := DecisionAction{ID: sample.Key.CandidateID, Data: sample.Action}
	_, err = EvaluateInformationRollouts(model, sample.View, 0, &first, tail,
		RolloutOptions{Horizon: 6, PolicyHorizon: 6, Paths: 1, Seed: 910252, MaxStepEvaluations: 6})
	if err != nil {
		t.Fatal(err)
	}
	if seen != 1 {
		t.Fatal("terminal observation missing", seen)
	}
}
