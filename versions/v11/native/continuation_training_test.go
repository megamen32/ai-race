package main

import (
	"math"
	"testing"
)

func TestRandomizedContinuationIntegratesInfiniteDiscountedValue(t *testing.T) {
	for _, beta := range []float64{.9, .97, .995} {
		q, err := ContinuationSurvivalProbability(beta)
		if err != nil {
			t.Fatal(err)
		}
		if q <= beta*beta || q >= 1 {
			t.Fatal("roulette does not have the declared finite-variance survival envelope")
		}
		// Enumerate the exact stopping distribution for a unit perpetual flow.
		probability, value, weight, total := 1-q, 0., 1., 0.
		for length := 1; length <= 20000; length++ {
			value += weight
			total += probability * value
			probability *= q
			weight *= beta / q
		}
		want := 1 / (1 - beta)
		if math.Abs(total-want) > 1e-9*want {
			t.Fatalf("random stopping became an artificial finite horizon: beta=%g got%g want%g", beta, total, want)
		}
	}
}

func TestContinuationTrainingKeepsPersonOwnershipAndSurvivalWeights(t *testing.T) {
	rows := make([]continuationTrainingYear, 3)
	for y := range rows {
		rows[y].survival = .8
		for c := 0; c < 3; c++ {
			rows[y].utility[c] = []float64{1, 2}
			rows[y].persons[c] = []uint64{11, 22}
		}
	}
	rows[0].survival = 1       // guaranteed observational prefix
	rows[2].persons[0][0] = 33 // a replacement owns a separate continuation
	values, err := continuationTrainingReturns(rows, .9)
	if err != nil {
		t.Fatal(err)
	}
	if values[0][0][0] != 1+.9 || values[1][0][0] != 1 || values[2][0][0] != 1 {
		t.Fatal("predecessor inherited a successor's income")
	}
	want := 2 + .9*(2+.9/.8*2)
	if math.Abs(values[0][0][1]-want) > 1e-12 {
		t.Fatal("forced-prefix or roulette likelihood weight was applied incorrectly")
	}
	rows[0].survival = 0
	if _, err = continuationTrainingReturns(rows, .9); err == nil {
		t.Fatal("invalid survival was silently replaced")
	}
}

func TestContinuationControlVariateDoesNotInventTerminalPayoff(t *testing.T) {
	const beta = .97
	baseline := 1 / (1 - beta)
	for _, length := range []int{1, 2, 7, 53} {
		rows := make([]continuationTrainingYear, length)
		for y := range rows {
			rows[y].survival = (1 + beta) / 2
			for c := 0; c < 3; c++ {
				rows[y].utility[c] = []float64{1}
				rows[y].persons[c] = []uint64{41}
				rows[y].baseline[c] = []float64{baseline}
				rows[y].nextBaseline[c] = []float64{baseline}
			}
		}
		values, err := continuationTrainingReturns(rows, beta)
		if err != nil {
			t.Fatal(err)
		}
		if math.Abs(values[0][0][0]-baseline) > 1e-10 {
			t.Fatal("an exact control variate retained random-stop noise or lost tail income")
		}
	}
}
