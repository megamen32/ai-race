package main

import (
	"reflect"
	"testing"
)

func TestConditionalBaselinePreservesEarlierCommitments(t *testing.T) {
	investment, _, _, _ := capturedTrainingRoots(t)
	p := investment.Prepared.Countries[0]
	for _, stage := range []string{"rights", "autonomy", "proposal"} {
		view, err := ProjectSimulation(investment.Prepared, 0, 0, stage)
		if err != nil {
			t.Fatal(err)
		}
		a := DefaultInvestmentAction(p)
		a.Autonomy[0] = .5
		a.Transparency = .5
		a.OwnMove[0] = 1
		a.CentralMove = 1
		a.Compensations[0] = .25
		a.RenewPrograms = true
		before := investmentDecisionClone(a)
		base, err := ConditionalInvestmentBaseline(view, a)
		if err != nil {
			t.Fatal(err)
		}
		if !reflect.DeepEqual(a, before) {
			t.Fatal("baseline changed the disclosed candidate")
		}
		if stage == "rights" {
			if base.Autonomy[0] != p.Holders[0].Autonomy || base.Transparency != p.Transparency {
				t.Fatal("rights baseline failed to retain current public rights")
			}
		} else if !reflect.DeepEqual(base.Autonomy, a.Autonomy) || base.Transparency != a.Transparency {
			t.Fatal("baseline rewrote the earlier rights stage")
		}
		if stage == "autonomy" && base.OwnMove[0] != 0 {
			t.Fatal("autonomy baseline did not retain own investment")
		}
		if stage == "proposal" && !reflect.DeepEqual(base.OwnMove, a.OwnMove) {
			t.Fatal("proposal baseline rewrote autonomous commitments")
		}
		if stage == "proposal" && (base.CentralMove != 0 || base.Compensations[0] != 0 || base.RenewPrograms) {
			t.Fatal("proposal baseline introduced a new reform or transfer")
		}
	}
}

func TestConditionalFeaturesBindCurrentCashAndDisclosedAction(t *testing.T) {
	_, sample, m, _ := capturedTrainingRoots(t)
	x, names, err := ConditionalBaseFeatures(sample.View, m, sample.Context)
	if err != nil {
		t.Fatal(err)
	}
	other := sample.Context
	other.OwnAvailableCash += 1
	y, ynames, err := ConditionalBaseFeatures(sample.View, m, other)
	if err != nil {
		t.Fatal(err)
	}
	if reflect.DeepEqual(x, y) || !reflect.DeepEqual(names, ynames) {
		t.Fatal("own current cash missing from conditional information")
	}
	other = sample.Context
	other.OwnCashCost += 1
	z, _, err := ConditionalBaseFeatures(sample.View, m, other)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(x, z) {
		t.Fatal("candidate cost contaminated a common baseline")
	}
	a, an, err := ConditionalPowerFeatures(sample.View, m, sample.Action, sample.Context)
	if err != nil {
		t.Fatal(err)
	}
	b, bn, err := ConditionalPowerFeatures(sample.View, m, sample.Action, other)
	if err != nil {
		t.Fatal(err)
	}
	if reflect.DeepEqual(a, b) || !reflect.DeepEqual(an, bn) {
		t.Fatal("disclosed cash cost omitted from action features")
	}
	malformed := sample.Action
	malformed.Kind = "invisible_override"
	if _, _, err = ConditionalPowerFeatures(sample.View, m, malformed, sample.Context); err == nil {
		t.Fatal("unknown action was silently encoded")
	}
}

func TestPoliticalBaselineRespectsMandatoryElectionAndExpiry(t *testing.T) {
	_, sample, _, _ := capturedTrainingRoots(t)
	for _, stage := range []string{"election", "emergency_expiry", "amendment", "ordinary"} {
		context := sample.Context
		context.AgendaStage = stage
		context.OwnCashCost = 9
		action, base, err := ConditionalPowerBaseline(sample.View, sample.Action, context)
		if err != nil {
			t.Fatal(err)
		}
		want := "retain"
		if stage == "election" {
			want = "election"
		}
		if stage == "emergency_expiry" {
			want = "emergency_return"
		}
		if action.Kind != want || base.OwnCashCost != 0 || base.OwnAvailableCash != context.OwnAvailableCash || base.ProjectBudget != context.ProjectBudget {
			t.Fatal("baseline bypassed a mandatory political stage or paid an extra cost")
		}
	}
}
