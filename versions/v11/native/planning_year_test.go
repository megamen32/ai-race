package main

import (
	"reflect"
	"testing"
)

func TestPlanningYearKeepsSampledStateAndFocalCounterfactualIsLocal(t *testing.T) {
	actual, m := openingBeliefFixture(t, 7301, 0)
	v, err := ProjectSimulation(actual, 0, actual.Countries[0].Leader, "rights")
	if err != nil {
		t.Fatal(err)
	}
	draws := plannerDraws(1520, "planning-year-test", 0, v.InformationKey, 1, 0)
	sample, err := SampleOpeningSimulationBelief(v, draws, m)
	if err != nil {
		t.Fatal(err)
	}
	prior := sample.Clone()
	_, _, actualOptions := annualFixture(t)
	fixed := DefaultInvestmentAction(sample.Countries[0])
	fixed.Autonomy[0] = 1
	investmentCalls := 0
	provider := actualOptions.Provider
	provider.Investment = func(view PlannerObservation, action InvestmentAction, context AnnualInvestmentValueContext) (float64, error) {
		data := annualAssertValueView(t, view, context.Country, context.Actor, 0, context.Stage)
		if context.Country != 0 || context.Actor != 0 {
			want := prior.Countries[context.Country].Holders[context.Actor]
			if data.Own.Trust != want.Trust || data.Own.Person != want.Person {
				t.Fatal("future actor received the focal observer's view or an actual hidden packet")
			}
			investmentCalls++
		}
		return 0, nil
	}
	options := PlanningYearOptions{Provider: provider, MaxValueCalls: 40000}
	options.Rights = &fixed
	step, err := AdvancePlanningYear(sample, v, m, draws, options)
	if err != nil {
		t.Fatal(err)
	}
	if step.Next.Year != 1 || step.Next.BeliefObserverCountry != 0 || step.Investment.Decisions[0].Autonomy[0] != 1 ||
		step.Investment.Decisions[1].Autonomy[0] != sample.Countries[1].Holders[0].Autonomy || investmentCalls == 0 {
		t.Fatal("planning transition changed the clock, observer or local-action scope")
	}
	if !reflect.DeepEqual(sample, prior) {
		t.Fatal("planned choice mutated a posterior sample")
	}
	if _, err := AdvanceSimulationYear(sample, m, actualOptions); err == nil {
		t.Fatal("actual entry point accepted a subjective state")
	}
	options.MaxValueCalls = 1
	if _, err := AdvancePlanningYear(sample, v, m, draws, options); err == nil {
		t.Fatal("value-call cap failed to stop an expensive planning branch")
	}
}
