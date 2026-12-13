package main

import (
	"math"
	"reflect"
	"testing"
)

func parentAssertBitwiseValues(t *testing.T, a, b PhysicalValues, aa, ba ParentValuationAudit) {
	t.Helper()
	x := []float64{a.Baseline, a.Fund, aa.BaselineParentRefund, aa.MaxRefundDeviation, aa.Fund}
	y := []float64{b.Baseline, b.Fund, ba.BaselineParentRefund, ba.MaxRefundDeviation, ba.Fund}
	for mode := 0; mode < 3; mode++ {
		for branch := 0; branch < 2; branch++ {
			x = append(x, a.BranchPV[mode][branch], a.Transfer[mode][branch])
			y = append(y, b.BranchPV[mode][branch], b.Transfer[mode][branch])
		}
	}
	for i := range x {
		if math.Float64bits(x[i]) != math.Float64bits(y[i]) {
			t.Fatalf("cached/original monetary coordinate%d differs bitwise: %.17g vs %.17g", i, x[i], y[i])
		}
	}
	if a.Productive != b.Productive || !reflect.DeepEqual(a.ActorBranchPV, b.ActorBranchPV) || !reflect.DeepEqual(a.ActorTransferRefund, b.ActorTransferRefund) {
		t.Fatal("cached/original branch flags or actor fields differ")
	}
}

func TestParentContinuationCacheBitwiseOriginalAcrossWorldsAndContracts(t *testing.T) {
	cases := []struct {
		name                                string
		n, previous, parentMode             int
		parentGrant, ownGrant               bool
		debtFraction, delivery, parentAlign float64
	}{
		{"singleton-zero-parent", 1, 0, -1, false, false, 0, 1, 1},
		{"three-parent-comp", 3, 1, 1, false, false, .4, .35, .7},
		{"three-both-grants", 3, 2, 2, true, true, .9, 1, .5},
		{"full232-prev0-local-grant", 232, 0, 1, false, true, .9, .7, .6},
		{"full232-prev1-parent-grant", 232, 1, 1, true, false, .2, .5, .8},
		{"full232-prev2-both-grants", 232, 2, 0, true, true, .9, .3, .9},
		{"full232-zero-delivery", 232, 0, 2, true, true, .9, 0, .8},
		{"full232-no-debt-no-parent", 232, 1, -1, false, false, 0, 1, 1},
	}
	for _, test := range cases {
		t.Run(test.name, func(t *testing.T) {
			q := make([]float64, test.n)
			for j := range q {
				q[j] = float64(j + 1)
			}
			q = normalizeWeights(q)
			m, w, err := NewPhysicalModel(physicsReferencePath(t), q, 60)
			if err != nil {
				t.Fatal(err)
			}
			align, skill := make([]float64, test.n), make([]float64, test.n)
			for j := range q {
				align[j] = float64(j%5) / 4
				skill[j] = .7 + .15*float64(j%3)
				w.Previous[j] = (j + test.previous) % 3
				w.Stocks[j][StockLE] = test.debtFraction * m.Country[j][0] * m.Constants[0] / (m.Constants[6] + m.Constants[5])
			}
			focal := test.n / 3
			w.Previous[focal] = test.previous
			originalWorld := w.Clone()
			var cached, original parentContinuationStats
			a, aa, err := m.valuesUnderParentContextCached(w, 0, focal, align, skill, test.ownGrant, test.parentMode, test.parentGrant, 2, test.delivery, test.parentAlign, true, &cached)
			if err != nil {
				t.Fatal(err)
			}
			b, ba, err := m.valuesUnderParentContextCached(w, 0, focal, align, skill, test.ownGrant, test.parentMode, test.parentGrant, 2, test.delivery, test.parentAlign, false, &original)
			if err != nil {
				t.Fatal(err)
			}
			parentAssertBitwiseValues(t, a, b, aa, ba)
			if cached.Calls != 5 || cached.Hits != 2 || original.Calls != 7 || original.Hits != 0 {
				t.Fatalf("expected exactly two duplicate futures removed: cached=%+v original=%+v", cached, original)
			}
			if !reflect.DeepEqual(w, originalWorld) {
				t.Fatal("local cache changed the frozen physical world")
			}
		})
	}
}

func TestParentContinuationEqualityChecksAllStocksAndMemoryBits(t *testing.T) {
	w := World{Stocks: [][7]float64{{1, 2, 3, 4, 5, 6, 7}, {8, 9, 10, 11, 12, 13, 14}}, Previous: []int{0, 1}}
	a := []float64{.4, .7}
	x := w.Clone()
	x.Previous[0] = 2
	if !parentContinuationEqual(w, a, x, a) {
		t.Fatal("mode0 and2 are equivalent for the mode1 technical continuation")
	}
	x.Previous[1] = 0
	if parentContinuationEqual(w, a, x, a) {
		t.Fatal("same-mode and switching-mode histories were conflated")
	}
	for j := range w.Stocks {
		for k := range w.Stocks[j] {
			x = w.Clone()
			x.Stocks[j][k] = math.Nextafter(x.Stocks[j][k], math.Inf(1))
			if parentContinuationEqual(w, a, x, a) {
				t.Fatalf("one-ULP stock change skipped at %d/%d", j, k)
			}
		}
	}
	for j := range a {
		b := append([]float64(nil), a...)
		b[j] = math.Nextafter(b[j], math.Inf(1))
		if parentContinuationEqual(w, a, w, b) {
			t.Fatal("one-ULP alignment change skipped", j)
		}
	}
	plus, minus := []float64{0, .7}, []float64{math.Copysign(0, -1), .7}
	if parentContinuationEqual(w, plus, w, minus) {
		t.Fatal("equality must compare complete float bits")
	}
}

func TestParentPreviousModeEquivalenceInActualContinuation(t *testing.T) {
	m, w, err := NewPhysicalModel(physicsReferencePath(t), []float64{.6, .3, .1}, 60)
	if err != nil {
		t.Fatal(err)
	}
	a, s := []float64{.2, .6, 1}, []float64{.7, .8, .9}
	zero, err := m.Continuation(w, 0, 11, a, s)
	if err != nil {
		t.Fatal(err)
	}
	for j := range w.Previous {
		w.Previous[j] = 2
	}
	two, err := m.Continuation(w, 0, 11, a, s)
	if err != nil {
		t.Fatal(err)
	}
	for j := range zero {
		if math.Float64bits(zero[j]) != math.Float64bits(two[j]) {
			t.Fatal("0/2 history changes actual technical continuation", j)
		}
	}
	for j := range w.Previous {
		w.Previous[j] = 1
	}
	one, err := m.Continuation(w, 0, 11, a, s)
	if err != nil {
		t.Fatal(err)
	}
	different := false
	for j := range one {
		different = different || math.Float64bits(one[j]) != math.Float64bits(zero[j])
	}
	if !different {
		t.Fatal("fixture did not exercise the first-year switching charge")
	}
}
