package main

import (
	"reflect"
	"testing"
)

func TestPowerValuesBindAgendaAndOwnCurrentFunding(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	p := &s.Countries[0]
	p.Rule.Power.Te, p.Tenure = 4, 3
	p.Rule.Power.Se, p.Rule.Power.Tau, p.EmergencyRemaining = .3, 4, 1
	rule := p.Rule
	rule.Rights.QA = .8
	o.Rules = []Institution{rule}
	seen := map[string]bool{}
	o.Value = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if c.OwnAvailableCash != o.AvailableCash[c.Actor] || c.ProjectBudget != o.ProjectBudget {
			t.Fatal("power value omitted the observer's current funded balance or public budget")
		}
		seen[c.AgendaStage] = true
		return 0, nil
	}
	if _, _, err := RunPowerPhase(s, m, o); err != nil {
		t.Fatal(err)
	}
	for _, stage := range []string{"emergency_expiry", "election", "amendment", "ordinary"} {
		if !seen[stage] {
			t.Fatalf("missing decision context for %s: %+v", stage, seen)
		}
	}
}

func TestPlanningPowerRemainderPreservesEarlierStages(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	p := &s.Countries[0]
	p.Rule.Power.Te, p.Tenure = 4, 3
	p.Rule.Power.Se, p.Rule.Power.Tau, p.EmergencyRemaining = .3, 4, 2
	o.DrawNamespace = "ai-race-v11/planning/power-test"
	a := PowerMove{Kind: "retain", Proposer: p.Leader}
	before := s.Clone()
	var stages []string
	o.commit = func(stage string, _ PowerReceipt) error { stages = append(stages, stage); return nil }
	o.Value = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if c.AgendaStage != "ordinary" {
			t.Fatalf("already observed agenda stage was revisited: %s", c.AgendaStage)
		}
		return 0, nil
	}
	next, r, err := RunPlanningPowerRemainder(s, a, "amendment", m, o)
	if err != nil {
		t.Fatal(err)
	}
	if !r.Conditional || !r.Accepted || next.Countries[0].Rule != before.Countries[0].Rule || next.Countries[0].EmergencyRemaining != 2 || next.Countries[0].Tenure != 3 {
		t.Fatalf("conditional power branch replayed earlier events or lost its current action: %+v", r)
	}
	if !reflect.DeepEqual(stages, []string{"power_amendment", "power_ordinary"}) || !reflect.DeepEqual(before, s) {
		t.Fatalf("conditional branch changed history order or mutated its input: %v", stages)
	}
}

func TestPlanningPowerRemainderKeepsLaterAmendmentsActive(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	s.Countries[0].Rule.Power.Te = 4
	s.Countries[0].Tenure = 3
	rule := s.Countries[0].Rule
	rule.Rights.QA = .8
	o.Rules = []Institution{rule}
	o.DrawNamespace = "ai-race-v11/planning/power-test"
	o.Value = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if c.AgendaStage == "amendment" && a.Kind == "amend" && a.NewRule == rule {
			return 1, nil
		}
		return 0, nil
	}
	a := PowerMove{Kind: "election", Proposer: 0, Target: 0}
	next, r, err := RunPlanningPowerRemainder(s, a, "election", m, o)
	if err != nil {
		t.Fatal(err)
	}
	if next.Countries[0].Rule != rule || !r.Conditional {
		t.Fatal("future amendments were frozen after the conditional election")
	}
	o.DrawNamespace = "actual-final-events"
	if _, _, err = RunPlanningPowerRemainder(s, a, "election", m, o); err == nil {
		t.Fatal("planning branch accepted actual future-event randomness")
	}
	o.DrawNamespace = "ai-race-v11/planning/power-test"
	if _, _, err = RunPlanningPowerRemainder(s, a, "amendment", m, o); err == nil {
		t.Fatal("conditional action was applied in the wrong agenda stage")
	}
}
