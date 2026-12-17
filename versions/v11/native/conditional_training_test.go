package main

import (
	"reflect"
	"testing"
)

func TestPairedConditionalLabelUsesSameFutureForIdenticalMove(t *testing.T) {
	investment, power, m, annual := capturedTrainingRoots(t)
	m.Parameters["H"] = 6
	options := TrainingRolloutOptions{Horizon: 6, PolicyHorizon: 6, Paths: 2, Seed: 7319, MaxValueCalls: 1000000,
		Year: PlanningYearOptions{Provider: annual.Provider, MaxValueCalls: 50000}, Continuation: ContinuationFunc(func(v PlannerObservation) ([]float64, error) { return []float64{float64(v.GlobalYear)}, nil })}
	investment.Action, _ = ConditionalInvestmentBaseline(investment.View, investment.Action)
	investment.Key.CandidateID, _ = investmentDecisionID(investment.Action, investment.Prepared.Countries[0])
	investment.Context.CandidateID = investment.Key.CandidateID
	row, _, _, err := EvaluateConditionalInvestmentPair(investment, m, options)
	if err != nil {
		t.Fatal(err)
	}
	if row.Gain != 0 || row.GainStandardError != 0 || !reflect.DeepEqual(row.Baseline, row.Action) {
		t.Fatal("identical paired intervention acquired a Monte Carlo gain")
	}
	power.Action, power.Context, err = ConditionalPowerBaseline(power.View, power.Action, power.Context)
	if err != nil {
		t.Fatal(err)
	}
	power.Key.CandidateID = power.Context.CandidateID
	other, _, _, err := EvaluateConditionalPowerPair(power, m, options)
	if err != nil {
		t.Fatal(err)
	}
	if other.Gain != 0 || !reflect.DeepEqual(other.Baseline, other.Action) {
		t.Fatal("political retain comparison lost common random events")
	}
	if row.Baseline.Scientific || row.Action.PosteriorSample || row.Scale < 1 {
		t.Fatal("generative labels promoted to a posterior or changed the scale")
	}
}

func TestConditionalRootSelectionDoesNotDependOnEvaluationOrder(t *testing.T) {
	collect := func(reverse bool) []conditionalCapturedRoot {
		r := conditionalTrainingReservoir{limit: 3, salt: "independent-fixture", buckets: map[string][]conditionalCapturedRoot{}}
		for k := 0; k < 30; k++ {
			i := k
			if reverse {
				i = 29 - k
			}
			key := TrainingSampleKey{Stage: "rights", GlobalYear: 20, Country: 1, Actor: i % 3, InformationKey: string(rune('A' + i)), CandidateID: string(rune('a' + i))}
			if r.selectRoot(key) {
				r.add(conditionalCapturedRoot{key: key})
			}
		}
		return r.ordered()
	}
	a, b := collect(false), collect(true)
	if len(a) != 3 || !reflect.DeepEqual(a, b) {
		t.Fatal("hash-ranked independent training roots depend on callback iteration order")
	}
}
