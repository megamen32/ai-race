package main

import (
	"math"
	"testing"
)

func TestUtilityOneExogenousNumeraireAcrossCountriesWorldsAndRegimes(t *testing.T) {
	n := FrozenUtilityNormalization()
	if n.InitialScale != 615.394 || n.LogGrowth != .01/(1-.65) {
		t.Fatal("frozen common curve changed")
	}
	x, e := MoneyFlowUtility(n.InitialScale*math.Exp(n.LogGrowth*60), 60, n)
	if e != nil || math.Abs(x-1) > 1e-12 {
		t.Fatalf("common reference failed: %v %v", x, e)
	}
	// Neither country GDP, own growth, class nor world is an API argument.
	better, _ := MoneyFlowUtility(2*n.InitialScale*math.Exp(n.LogGrowth*60), 60, n)
	if better != 2*x {
		t.Fatal("own growth was normalized away")
	}
}

func TestUtilityAllMoneyTermsUseSameDeflatorOnce(t *testing.T) {
	n := FrozenUtilityNormalization()
	year := 60
	terms := []float64{1000, 30, -20, 10, -10, 50, 25, -5} // income, transfers, rent, office, influence, attachment
	direct, sum := 0., 0.
	for _, v := range terms {
		direct += v
		x, e := MoneyFlowUtility(v, year, n)
		if e != nil {
			t.Fatal(e)
		}
		sum += x
	}
	want, e := MoneyFlowUtility(direct, year, n)
	if e != nil || math.Abs(sum-want) > 1e-12 {
		t.Fatal("money terms used different deflators or were deflated twice")
	}
}

func TestUtilityDiscountIsAppliedBySolverOnly(t *testing.T) {
	n := FrozenUtilityNormalization()
	a, _ := MoneyFlowUtility(615.394, 0, n)
	b, _ := MoneyFlowUtility(615.394, 1, n)
	if a != 1 || math.Abs(b-math.Exp(-n.LogGrowth)) > 1e-14 {
		t.Fatal("flow helper silently applied beta")
	}
}

func TestUtilityRejectsNonfiniteOrEndogenousScale(t *testing.T) {
	for _, n := range []UtilityNormalization{{0, .01}, {-1, .01}, {1, math.NaN()}} {
		if _, e := MoneyFlowUtility(1, 1, n); e == nil {
			t.Fatal("invalid numeraire accepted")
		}
	}
	if _, e := MoneyFlowUtility(math.Inf(1), 0, FrozenUtilityNormalization()); e == nil {
		t.Fatal("nonfinite money accepted")
	}
	if _, e := MoneyFlowUtility(1, -1, FrozenUtilityNormalization()); e == nil {
		t.Fatal("negative global year accepted")
	}
}
