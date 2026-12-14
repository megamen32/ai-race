package main

import (
	"reflect"
	"testing"
)

func TestReadOnlyNativeProviderPreservesTheCompleteAnnualResult(t *testing.T) {
	s, m, o := annualFixture(t)
	o.Provider = bootstrapTrainingProvider()
	o.DynamicAmendments = true
	want, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	o.Provider.immutableViews = false
	got, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(got, want) {
		t.Fatal("read-only view reuse changed a decision, private value, random outcome or annual receipt")
	}
}

func TestPrivateProposerScreenPreservesAdoptedMovesAndPhysicalOutcomes(t *testing.T) {
	for _, gain := range []float64{0, GameUtilityTieTolerance, 1.5 * GameUtilityTieTolerance, 2.5 * GameUtilityTieTolerance, 1} {
		s, m, o := annualFixture(t)
		o.Provider = bootstrapTrainingProvider()
		for c, p := range s.Countries {
			r := p.Rule
			r.Power.Te = 12
			o.AmendmentRules[c] = []Institution{r}
		}
		o.Provider.Power = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
			if a.Kind == "amend" && a.NewRule.Power.Te == 12 {
				return gain, nil
			}
			return 0, nil
		}
		screened, err := AdvanceSimulationYear(s, m, o)
		if err != nil {
			t.Fatal(err)
		}
		o.Provider.proposerScreen = false
		reference, err := AdvanceSimulationYear(s, m, o)
		if err != nil {
			t.Fatal(err)
		}
		if !reflect.DeepEqual(screened.Next, reference.Next) || !reflect.DeepEqual(screened.Utility, reference.Utility) ||
			!reflect.DeepEqual(screened.InvestmentActions, reference.InvestmentActions) {
			t.Fatalf("private proposer screen changed the game at gain %.17g", gain)
		}
		for c := range screened.Power {
			if !reflect.DeepEqual(screened.Power[c].Moves, reference.Power[c].Moves) {
				t.Fatal("a screened proposal changed the accepted political moves")
			}
		}
	}
}
