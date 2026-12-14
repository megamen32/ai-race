package main

import (
	"math"
	"reflect"
	"testing"
)

func TestTrainingCheckpointsEqualIndependentHAnd2HRollouts(t *testing.T) {
	sample, _, m, annual := capturedTrainingRoots(t)
	m.Parameters["H"] = 6
	first := ContinuationFunc(func(v PlannerObservation) ([]float64, error) { return []float64{1. + float64(v.GlobalYear)}, nil })
	second := ContinuationFunc(func(v PlannerObservation) ([]float64, error) { return []float64{2. + float64(v.GlobalYear)}, nil })
	options := TrainingRolloutOptions{Horizon: 12, PolicyHorizon: 6, Paths: 3, Seed: 7319, MaxValueCalls: 1000000, AllowDoubledHorizon: true,
		Year: PlanningYearOptions{Provider: annual.Provider, MaxValueCalls: 50000}, Continuation: first,
		Checkpoints: []TrainingCheckpointSpec{{"H_fit0", 6, first}, {"H_fit1", 6, second}, {"2H_fit0", 12, first}}}
	joined, err := EvaluateTrainingInvestment(sample, m, options)
	if err != nil {
		t.Fatal(err)
	}
	if len(joined.Checkpoints) != 3 || joined.PolicyHorizon != 6 {
		t.Fatal("missing paired checkpoints or changed behavioral horizon")
	}
	reference := options
	reference.Checkpoints = nil
	plain, err := EvaluateTrainingInvestment(sample, m, reference)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(joined.PathValues, plain.PathValues) || !reflect.DeepEqual(joined.Checkpoints[2].PathValues, plain.PathValues) || joined.ValueCalls != plain.ValueCalls {
		t.Fatal("checkpoint observation changed the longer path or recomputed behavioral transitions")
	}
	for k, terminal := range []ContinuationPredictor{first, second} {
		reference.Horizon = 6
		reference.Continuation = terminal
		shorter, err := EvaluateTrainingInvestment(sample, m, reference)
		if err != nil {
			t.Fatal(err)
		}
		if !reflect.DeepEqual(joined.Checkpoints[k].PathValues, shorter.PathValues) ||
			!reflect.DeepEqual(joined.Checkpoints[k].TerminalValues, shorter.TerminalValues) {
			t.Fatal("one-pass checkpoints differ bitwise from separately evaluated paired H paths")
		}
	}
	options.Checkpoints[0].Horizon = 5
	if _, err = EvaluateTrainingInvestment(sample, m, options); err == nil {
		t.Fatal("unregistered forecast checkpoint accepted")
	}
}

func TestTrainingCheckpointsRejectNonfiniteTerminal(t *testing.T) {
	sample, _, m, annual := capturedTrainingRoots(t)
	m.Parameters["H"] = 6
	finite := ContinuationFunc(func(v PlannerObservation) ([]float64, error) { return []float64{0}, nil })
	invalid := ContinuationFunc(func(v PlannerObservation) ([]float64, error) { return []float64{math.NaN()}, nil })
	options := TrainingRolloutOptions{Horizon: 6, PolicyHorizon: 6, Paths: 1, Seed: 7319, MaxValueCalls: 1000000,
		Year: PlanningYearOptions{Provider: annual.Provider, MaxValueCalls: 50000}, Continuation: finite,
		Checkpoints: []TrainingCheckpointSpec{{"H_bad", 6, invalid}}}
	if _, err := EvaluateTrainingInvestment(sample, m, options); err == nil {
		t.Fatal("nonfinite audit checkpoint was hidden")
	}
}
