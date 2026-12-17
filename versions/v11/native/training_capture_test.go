package main

import (
	"errors"
	"reflect"
	"strings"
	"testing"
)

func TestTrainingCaptureIsIndependentDetachedAndStageConditioned(t *testing.T) {
	s, m, o := annualFixture(t)
	for c := range s.Countries {
		s.Countries[c].Rule.Rights.Blocker = "opposition_quorum"
		s.Countries[c].Rule.Rights.AMin = .5
		for i := range s.Countries[c].Holders {
			s.Countries[c].Holders[i].Autonomy = .5
		}
	}
	o.Address.Namespace = NumericTrainingNamespace + "capture-test"
	reference, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	before := s.Clone()
	selected := map[string]bool{}
	counts := map[string]int{}
	o.TrainingCapture = &AnnualTrainingCapture{
		Select: func(k TrainingSampleKey) bool {
			if k.InformationKey == "" || k.CandidateID == "" || k.GlobalYear != s.Year {
				t.Fatal("incomplete public training key")
			}
			if k.Country != 0 || k.Actor != 0 || selected[k.Stage] {
				return false
			}
			selected[k.Stage] = true
			return true
		},
		Investment: func(sample TrainingInvestmentSample) error {
			if err := CheckSimulationBeliefKnownFacts(sample.View, sample.Prepared); err != nil {
				return err
			}
			d := sample.View.Data.(SimulationDecisionData)
			if sample.Prepared.BeliefObserverCountry != d.Country || sample.Prepared.BeliefObserverActor != d.Actor {
				t.Fatal("sample lost its focal observer")
			}
			counts[sample.Key.Stage]++
			sample.Prepared.Countries[0].Holders[0].Trust = -100
			sample.Prepared.Reports[0][0][0] = -101
			sample.Action.Autonomy[0] = -102
			sample.View.Data.(SimulationDecisionData).Reports[0] = -103
			return nil
		},
		Power: func(sample TrainingPowerSample) error {
			if err := CheckSimulationBeliefKnownFacts(sample.View, sample.Start.Current); err != nil {
				return err
			}
			if sample.Start.Prepared.Year != s.Year || sample.Start.Investment.Next.Year != s.Year+1 ||
				sample.Start.Cash[0][0] != sample.Context.OwnAvailableCash || sample.Context.AgendaStage == "" {
				t.Fatal("power capture changed executed funding or agenda")
			}
			counts[sample.Key.Stage]++
			sample.Start.Current.Countries[0].Holders[0].Trust = -110
			sample.Start.Prepared.Countries[0].Holders[0].Trust = -111
			sample.Start.Cash[0][0] = -112
			sample.Start.Investment.Countries[0].Cash[0] = -113
			sample.Start.Investment.Countries[0].Ledger.BaseCash[0] = -114
			sample.Start.Investment.Next.Reports[0][0][0] = -115
			return nil
		},
	}
	got, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	for _, stage := range []string{"rights", "autonomy", "proposal", "power:ordinary"} {
		if counts[stage] != 1 {
			t.Fatalf("stage %s was not independently captured once: %v", stage, counts)
		}
	}
	if !reflect.DeepEqual(got, reference) || !reflect.DeepEqual(s, before) {
		t.Fatal("training captures changed the actual annual result or caller state")
	}
}

func TestTrainingCaptureRejectsProductionAndActualNamespaces(t *testing.T) {
	s, m, o := annualFixture(t)
	called := false
	capture := &AnnualTrainingCapture{Select: func(TrainingSampleKey) bool { called = true; return false }, Investment: func(TrainingInvestmentSample) error { return nil }, Power: func(TrainingPowerSample) error { return nil }}
	for _, mode := range []string{AnnualComponentMode, AnnualProductionMode} {
		for _, namespace := range []string{"ai-race-v11/actual/final", NumericTrainingNamespace + "unit"} {
			if mode == AnnualComponentMode && strings.HasPrefix(namespace, NumericTrainingNamespace) {
				continue
			}
			o.Mode, o.Address.Namespace, o.TrainingCapture = mode, namespace, capture
			_, err := AdvanceSimulationYear(s, m, o)
			if err == nil || !strings.Contains(err.Error(), "training capture") {
				t.Fatalf("training hook accepted a nontraining/production stream: %s %s %v", mode, namespace, err)
			}
		}
	}
	if called {
		t.Fatal("forbidden training collector read actual or production state")
	}
}

func TestTrainingCaptureFailureIsNotSilentlyDropped(t *testing.T) {
	s, m, o := annualFixture(t)
	o.Address.Namespace = NumericTrainingNamespace + "failure-test"
	want := errors.New("training sink unavailable")
	o.TrainingCapture = &AnnualTrainingCapture{Select: func(TrainingSampleKey) bool { return true }, Investment: func(TrainingInvestmentSample) error { return want }, Power: func(TrainingPowerSample) error { return want }}
	result, err := AdvanceSimulationYear(s, m, o)
	if !errors.Is(err, want) || result.NextReady {
		t.Fatalf("capture failure was hidden: %v", err)
	}
}
