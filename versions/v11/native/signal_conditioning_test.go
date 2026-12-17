package main

import (
	"math"
	"reflect"
	"testing"
)

func TestSignalConditioningUsesLikelihoodAndReproducesExactKnownFacts(t *testing.T) {
	s, m, o := annualFixture(t)
	s.LastAutonomousInvested[0][0] = 4
	s.LastAutonomousReturns[0][0] = .25
	s.LastAutonomousFollowers[0][0] = true
	s.LastAutonomousInvested[0][1] = 4
	s.LastAutonomousReturns[0][1] = .05
	m.Parameters["signal_noise_ratio"] = 1
	actual, err := PrepareSimulationYear(s, m, o.Address)
	if err != nil {
		t.Fatal(err)
	}
	address := o.Address
	address.Namespace = "ai-race-v11/planning/signal-conditioning-test"
	latent := s.Clone()
	latent.LastAutonomousReturns[0][0] = .22
	candidate, err := PrepareSimulationYear(latent, m, address)
	if err != nil {
		t.Fatal(err)
	}
	view, err := ProjectSimulation(actual, 0, 1, "signals")
	if err != nil {
		t.Fatal(err)
	}
	before := candidate.Clone()
	got, weight, err := ConditionPreparedSimulationSignal(view, candidate, m)
	if err != nil || math.IsInf(weight, 0) || math.IsNaN(weight) {
		t.Fatal("latent candidate did not receive a valid signal likelihood", weight, err)
	}
	if err = CheckSimulationBeliefKnownFacts(view, got); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(before, candidate) ||
		!reflect.DeepEqual(got.Reports[0][0], candidate.Reports[0][0]) ||
		got.LastAutonomousReturns[0][0] != latent.LastAutonomousReturns[0][0] {
		t.Fatal("conditioning changed an independent private packet or overwrote latent dynamics")
	}

	candidate.LastAutonomousReturns[0][1] = .051
	if _, weight, err = ConditionPreparedSimulationSignal(view, candidate, m); err != nil || !math.IsInf(weight, -1) {
		t.Fatal("candidate with a different exact own reward retained weight", weight, err)
	}
}
