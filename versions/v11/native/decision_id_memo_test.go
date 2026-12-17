package main

import (
	"math"
	"testing"
)

func TestMemoizedInvestmentIDsPreserveExactHistoricalTieKeys(t *testing.T) {
	s, _, _ := annualFixture(t)
	p := s.Countries[0]
	for k := 0; k < 600; k++ {
		a := DefaultInvestmentAction(p)
		a.CentralMove = float64(k%9) / 8
		a.Transparency = float64(k%5) / 4
		a.RenewPrograms = k%2 == 0
		for i := range a.Autonomy {
			a.Autonomy[i] = float64((i+k)%5) / 4
			a.OwnMove[i] = float64((2*i+k)%5) / 4
			a.Compensations[i] = math.Ldexp(float64(k+i+1), -(k % 1050))
			a.OwnFollows[i] = (i+k)%2 == 0
		}
		if k%31 == 0 {
			a.Compensations[0] = math.Copysign(0, -1)
		}
		want, err := investmentDecisionIDUncached(a, p)
		if err != nil {
			t.Fatal(err)
		}
		for repeat := 0; repeat < 2; repeat++ {
			got, err := investmentDecisionID(a, p)
			if err != nil || got != want {
				t.Fatal("memoization changed original action identity or tie order", k, err)
			}
		}
		a.CentralTarget[0] = math.Nextafter(a.CentralTarget[0], math.Inf(1))
		changed, err := investmentDecisionIDUncached(a, p)
		if err != nil {
			t.Fatal(err)
		}
		got, err := investmentDecisionID(a, p)
		if err != nil || got != changed {
			t.Fatal("memoization failed to bind the modified candidate")
		}
	}
	a := DefaultInvestmentAction(p)
	a.Transparency = math.NaN()
	if _, err := investmentDecisionID(a, p); err == nil {
		t.Fatal("memoization hid an original nonfinite serialization error")
	}
}
