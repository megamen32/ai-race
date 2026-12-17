package main

import (
	"reflect"
	"testing"
)

func planningPowerFixture(t *testing.T, actor int) (PlanningPowerStart, PlannerObservation, *SimulationModel, AnnualOptions, AnnualStep) {
	t.Helper()
	s, m, o := annualFixture(t)
	s.Countries[0].Rule.Power.Te = 4
	s.Countries[0].Tenure = 3
	actual, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	current := annualPowerBase(actual.Prepared, actual.Investment)
	for c := range current.Countries {
		h := actual.Prepared.history[c]
		for _, stage := range []string{"rights", "autonomous_commitments", "proposal"} {
			h, err = h.withInvestment(actual.Prepared, c, stage, actual.InvestmentActions[c])
			if err != nil {
				t.Fatal(err)
			}
		}
		current.history[c] = h
		current.history[c], err = h.withObservations(current, c, "execution")
		if err != nil {
			t.Fatal(err)
		}
	}
	current.BeliefObserverCountry, current.BeliefObserverActor = 0, actor
	start := PlanningPowerStart{Prepared: actual.Prepared, Current: current, Investment: actual.Investment}
	for c := range start.Cash {
		start.Cash[c] = simulationCopySlice(actual.Investment.Countries[c].Cash)
	}
	view, err := ProjectSimulation(current, 0, actor, "power")
	if err != nil {
		t.Fatal(err)
	}
	return start, view, m, o, actual
}

func TestPlanningPowerYearAdvancesOnlyTheUnfinishedAnnualStages(t *testing.T) {
	start, view, m, o, actual := planningPowerFixture(t, 1)
	before := start.Current.Clone()
	draws := plannerDraws(8874, "power-remainder", 0, view.InformationKey, 1, 0)
	a := PowerMove{Kind: "election", Proposer: 0, Target: 1}
	ctx := PowerValueContext{Actor: 1, Country: 0, GlobalYear: 0, Stage: "power", AgendaStage: "election", FutureAmendments: true,
		OwnAvailableCash: start.Cash[0][1], ProjectBudget: start.Investment.Physical.B0[0]}
	step, err := AdvancePlanningPowerYear(start, view, a, ctx, m, draws, PlanningYearOptions{Provider: o.Provider, MaxValueCalls: 40000})
	if err != nil {
		t.Fatal(err)
	}
	if step.Next.Year != 1 || step.Next.Countries[0].Leader != 1 || !reflect.DeepEqual(step.Next.Economy, actual.Next.Economy) {
		t.Fatal("power continuation repeated physical investment or lost the conditional election")
	}
	if !reflect.DeepEqual(step.RawUtility, actual.RawUtility) {
		t.Fatal("new office was paid before next year or current private cash was lost")
	}
	if !reflect.DeepEqual(before, start.Current) {
		t.Fatal("conditional power year mutated its sample")
	}
	if step.Next.BeliefObserverCountry != 0 || step.Next.BeliefObserverActor != 1 {
		t.Fatal("conditional power year lost the focal identity")
	}
	ctx.OwnAvailableCash++
	if _, err = AdvancePlanningPowerYear(start, view, a, ctx, m, draws, PlanningYearOptions{Provider: o.Provider, MaxValueCalls: 40000}); err == nil {
		t.Fatal("power sample changed the observer's known current cash")
	}
}

func TestNativeSimulationFeaturesFitTheContinuationInterface(t *testing.T) {
	s, m := openingBeliefFixture(t, 921, 0)
	view, err := ProjectSimulation(s, 0, 0, "rights")
	if err != nil {
		t.Fatal(err)
	}
	_, _, o := annualFixture(t)
	model, err := NewSimulationRolloutModel(m, SimulationRolloutOptions{Country: 0, Actor: 0, Posterior: SampleOpeningSimulationBelief,
		Year: PlanningYearOptions{Provider: o.Provider, MaxValueCalls: 40000}})
	if err != nil {
		t.Fatal(err)
	}
	x, err := plannerFeatures(model, view, 0)
	if err != nil || len(x) != simulationContinuationFeatures {
		t.Fatalf("native continuation rejected its own feature map: %v", err)
	}
}
