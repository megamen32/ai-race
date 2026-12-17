package main

import (
	"math"
	"testing"
)

func TestContinuationRejectsGrowingMoneyEvenBelowUnitDiscount(t *testing.T) {
	a, err := AuditMoneyContinuation(.995, .01, .65, 0)
	if err != nil {
		t.Fatal(err)
	}
	if a.Status != "divergent_admissible_path" || a.CertifiedFinite {
		t.Fatalf("positive growing terms cannot have a finite level-money value: %+v", a)
	}
	if a.ElementaryRatio <= 1 || a.BalancedGrowthRatio <= 1 {
		t.Fatal("both the elementary and ordinary-capital witnesses must diverge")
	}
}

func TestContinuationDoesNotMistakeNecessaryCheckForProof(t *testing.T) {
	a, err := AuditMoneyContinuation(.97, .01, .65, 0)
	if err != nil {
		t.Fatal(err)
	}
	if a.Status != "tail_certificate_required" || a.CertifiedFinite {
		t.Fatalf("passing one lower bound is not an upper-tail proof: %+v", a)
	}
	if a.BalancedGrowthRatio >= 1 {
		t.Fatal("legacy .97 should pass the constant-frontier necessary bound")
	}
}

func TestContinuationNumeraireIsExplicitAndCannotAutoApprove(t *testing.T) {
	a, err := AuditMoneyContinuation(.995, .01, .65, .01/(1-.65))
	if err != nil {
		t.Fatal(err)
	}
	if math.Abs(a.BalancedGrowthRatio-.995) > 1e-14 || a.CertifiedFinite {
		t.Fatalf("changing the utility numeraire still needs an explicit tail certificate: %+v", a)
	}
	if a.NumeraireLogGrowth == 0 {
		t.Fatal("do not silently discard the changed objective")
	}
}

func TestContinuationRejectsInvalidInputs(t *testing.T) {
	for _, x := range [][4]float64{{1, .01, .65, 0}, {-.1, .01, .65, 0}, {.97, .01, 1, 0}, {.97, math.NaN(), .65, 0}} {
		if _, err := AuditMoneyContinuation(x[0], x[1], x[2], x[3]); err == nil {
			t.Fatalf("invalid continuation accepted: %v", x)
		}
	}
}

func TestGeometricTailIncludesFirstContinuationPeriodOnce(t *testing.T) {
	got, err := GeometricMoneyTail(2, .9, 0)
	if err != nil || math.Abs(got-18) > 1e-12 {
		t.Fatalf("tail starts one year after current payoff: got%v err%v", got, err)
	}
	if _, err := GeometricMoneyTail(2, .995, .01); err == nil {
		t.Fatal("divergent tail must fail, not clamp, truncate or return zero")
	}
}

func TestContinuationInheritedNoProjectWitness(t *testing.T) {
	// Frozen v7/v10 fiscal/production inputs. No AI, loans, retirements,
	// transfers or political changes are needed for the counterexample.
	const y0 = 30769.700
	k0, k := 5*y0, 5*y0
	previous := 0.0
	for year := 0; year < 500; year++ {
		y := y0 * math.Pow(k/k0, .65) * math.Exp(.01*float64(year))
		term := math.Pow(.995, float64(year)) * .78 * y
		if year > 0 && term <= previous {
			t.Fatalf("term did not grow at year%d", year)
		}
		if k < k0 {
			t.Fatal("ordinary investment keeps capital above its initial stock")
		}
		previous = term
		k = .96*k + .20*y
	}
}
