package main

import (
	"math"
	"reflect"
	"testing"
)

func TestInheritedSchedulePreservesFrozenRowsAndContinuesPastTheirEnd(t *testing.T) {
	initial, model, _, actions := tailFixture()
	before := model
	extended, receipt, err := BindInheritedEconomicSchedules(model)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(model, before) || extended.Schedule == nil || receipt.FrozenYears != len(model.Supply) {
		t.Fatal("schedule binding mutated the frozen input or omitted its exact prefix")
	}
	for year := range model.Supply {
		got, err := EconomicScheduleAt(&extended, year)
		if err != nil || math.Float64bits(got.Supply) != math.Float64bits(model.Supply[year]) ||
			math.Float64bits(got.Growth) != math.Float64bits(model.Growth[year]) || got.GridCap != model.GridCap[year] {
			t.Fatalf("frozen schedule row changed at %d: %v", year, err)
		}
	}
	for year := 0; year <= 520; year++ {
		if _, err := EconomicScheduleAt(&extended, year); err != nil {
			t.Fatal(err)
		}
		step, err := AdvanceEconomy(initial, year, actions, &extended)
		if err != nil {
			t.Fatalf("year%d: %v", year, err)
		}
		initial = step.Next
	}
	row, err := EconomicScheduleAt(&extended, 520)
	if err != nil || row.Supply != model.Supply[0]*math.Exp(.06*520) || row.Growth != math.Exp(.01*520) {
		t.Fatal("continuation did not use the inherited global-year law", err)
	}
	if _, err := EconomicScheduleAt(&model, 520); err == nil {
		t.Fatal("a finite unbound fixture silently invented future rows")
	}
}

func TestInheritedScheduleRejectsChangedFrozenInputAndUnrepresentableYears(t *testing.T) {
	for _, field := range []string{"supply", "growth", "grid", "partial"} {
		_, model, _, _ := tailFixture()
		switch field {
		case "supply":
			model.Supply[200] *= 1.001
		case "growth":
			model.Growth[200] *= 1.001
		case "grid":
			model.GridCap[200][1] *= 1.001
		case "partial":
			model.GridCap = model.GridCap[:10]
		}
		if _, _, err := BindInheritedEconomicSchedules(model); err == nil {
			t.Fatalf("accepted changed %s", field)
		}
	}
	_, model, _, _ := tailFixture()
	bound, _, err := BindInheritedEconomicSchedules(model)
	if err != nil {
		t.Fatal(err)
	}
	for _, year := range []int{-1, 20000} {
		if _, err := EconomicScheduleAt(&bound, year); err == nil {
			t.Fatalf("invalid numeric year%d accepted", year)
		}
	}
}

func TestCertifiedTailStoppingYearUsesGlobalClockAndReturnsAnErrorBound(t *testing.T) {
	e, m, a, _ := tailFixture()
	certificate, err := CertifyEconomyTail(e, &m, a)
	if err != nil {
		t.Fatal(err)
	}
	coefficient, err := certificate.UtilityCoefficient(TailUtilityAssumptions{1, .2, 3})
	if err != nil {
		t.Fatal(err)
	}
	for _, beta := range []float64{.9, .97, .995} {
		for _, now := range []int{0, 60, 120} {
			result, err := certificate.TailStoppingYear(now, beta, coefficient, .005)
			if err != nil {
				t.Fatal(err)
			}
			if result.GlobalStart <= now || result.GlobalStart <= 60 || result.BoundAtDecision > .005 || result.BoundAtDecision <= 0 {
				t.Fatalf("invalid certified stopping year: %+v", result)
			}
			prior, err := certificate.DiscountedTailBound(result.GlobalStart-1, beta, coefficient)
			if err != nil || prior.LogUpperBound == nil || *prior.LogUpperBound-float64(now)*math.Log(beta) <= math.Log(.005) {
				t.Fatal("stopping year was not the first certified year", err)
			}
		}
	}
}
