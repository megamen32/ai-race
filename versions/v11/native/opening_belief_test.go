package main

import (
	"math"
	"reflect"
	"strconv"
	"testing"
)

func openingBeliefFixture(t *testing.T, seed uint64, path uint64) (SimulationState, *SimulationModel) {
	t.Helper()
	s, m, o := annualFixture(t)
	address := o.Address
	address.Path = path
	address.Namespace = "opening-belief-observations/" + strconv.FormatUint(seed, 10)
	m.Parameters["course_rate"] = 1.5
	m.Parameters["discount"] = m.Economy.Discount
	var rules [3]Institution
	for c, p := range s.Countries {
		rules[c] = p.Rule
	}
	initial, err := InitializeSimulation(s.Economy, [3]int{4, 4, 4}, rules, m, address)
	if err != nil {
		t.Fatal(err)
	}
	out, err := PrepareSimulationYear(initial, m, address)
	if err != nil {
		t.Fatal(err)
	}
	return out, m
}

func TestOpeningBeliefPreservesExactKnownFactsAndUsesIndependentHiddenDraws(t *testing.T) {
	s, m := openingBeliefFixture(t, 7301, 0)
	history, err := s.history[0].withObservations(s, 0, "signals")
	if err != nil {
		t.Fatal(err)
	}
	s.history[0] = history
	view, err := ProjectSimulation(s, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	draws := plannerDraws(1520, "initial-posterior-test", 0, view.InformationKey, 1, 0)
	sample, err := SampleOpeningSimulationBelief(view, draws, m)
	if err != nil {
		t.Fatal(err)
	}
	if err = CheckSimulationBeliefKnownFacts(view, sample); err != nil {
		t.Fatal(err)
	}
	if sample.BeliefObserverCountry != 0 || sample.BeliefObserverActor != 1 {
		t.Fatal("opening draw is missing its subjective observer")
	}
	if sample.Countries[0].Holders[2] == s.Countries[0].Holders[2] ||
		sample.Countries[0].Holders[2].OwnTarget == s.Countries[0].Holders[2].OwnTarget {
		t.Fatal("sample reused actual hidden type or target")
	}
	again, err := SampleOpeningSimulationBelief(view, draws, m)
	if err != nil || !reflect.DeepEqual(sample, again) {
		t.Fatal("addressed opening draws are not reproducible", err)
	}
	other := plannerDraws(1520, "initial-posterior-test", 0, view.InformationKey, 2, 0)
	different, err := SampleOpeningSimulationBelief(view, other, m)
	if err != nil || different.Countries[0].Holders[2] == sample.Countries[0].Holders[2] {
		t.Fatal("different draw reused a hidden type", err)
	}
}

func TestOpeningBeliefRejectsDisclosedSelectionAndUnfoundedPrivateFacts(t *testing.T) {
	s, m := openingBeliefFixture(t, 7301, 1)
	p := s.Countries[0]
	s.history[0].public, _ = appendHistory(nil, 0, "rights", DefaultInvestmentAction(p))
	for _, stage := range []string{"rights", "autonomy"} {
		view, err := ProjectSimulation(s, 0, 1, stage)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := SampleOpeningSimulationBelief(view, plannerDraws(1520, "initial-posterior-test", 0, view.InformationKey, 1, 0), m); err == nil {
			t.Fatal("opening draw accepted a view with action-selection evidence")
		}
	}
	s.history[0] = countryHistory{}
	s.Countries[0].Holders[1].ProgramFunding[2] = .25
	view, err := ProjectSimulation(s, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := SampleOpeningSimulationBelief(view, plannerDraws(1520, "initial-posterior-test", 0, view.InformationKey, 1, 0), m); err == nil {
		t.Fatal("opening sampler manufactured a prior inconsistent with a known private fact")
	}
}

func TestOpeningBeliefPredictsIndependentHiddenTypesAndAdvice(t *testing.T) {
	s, m := openingBeliefFixture(t, 4494, 0)
	v, err := ProjectSimulation(s, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	const n = 512
	var reference, predicted [4]float64
	add := func(totals *[4]float64, state SimulationState) {
		holder := state.Countries[0].Holders[2]
		totals[0] += holder.Trust
		totals[1] += holder.Competence
		totals[2] += holder.OwnTarget[0]
		if state.Follows[0][2] {
			totals[3]++
		}
	}
	for i := uint64(0); i < n; i++ {
		actual, _ := openingBeliefFixture(t, 75012354, i)
		add(&reference, actual)
		draws := plannerDraws(511009618, "initial-predictive-holdout", 1, v.InformationKey, i, 0)
		belief, err := SampleOpeningSimulationBelief(v, draws, m)
		if err != nil {
			t.Fatal(err)
		}
		add(&predicted, belief)
	}
	expected := [4]float64{m.Param("trust_mean"), 1, 1.0 / 3, m.Param("trust_mean")}
	// Preassigned broad moment bounds for this component smoke test.
	tolerance := [4]float64{.055, .055, .055, .10}
	for i, limit := range tolerance {
		if math.Abs((predicted[i]-reference[i])/n) > limit || math.Abs(predicted[i]/n-expected[i]) > limit {
			t.Fatalf("opening predictive moment %d differs: draws %v, independent generator %v", i, predicted[i]/n, reference[i]/n)
		}
	}
}
