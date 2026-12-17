package main

import (
	"math"
	"math/rand"
	"testing"
)

func TestSpecializedForestPreservesEveryLeafAndSummationBit(t *testing.T) {
	rng := rand.New(rand.NewSource(20261216))
	a := forestFixture()
	a.FeatureCount = 7
	a.Trees = nil
	for k := 0; k < 17; k++ {
		var tree []ValueForestNode
		var grow func(int) int
		grow = func(depth int) int {
			at := len(tree)
			tree = append(tree, ValueForestNode{Feature: -1, Left: -1, Right: -1, Samples: 1})
			if depth == 0 {
				tree[at].Value = math.Ldexp(rng.NormFloat64(), rng.Intn(80)-40)
			} else {
				tree[at].Feature = rng.Intn(a.FeatureCount)
				tree[at].Threshold = float64(rng.Intn(5)-2) / 2
				tree[at].Left = grow(depth - 1)
				tree[at].Right = grow(depth - 1)
			}
			return at
		}
		grow(7)
		a.Trees = append(a.Trees, tree)
	}
	f, err := FreezeValueForest(a)
	if err != nil {
		t.Fatal(err)
	}
	values := []float64{-2, -1, math.Nextafter(-.5, math.Inf(-1)), -.5,
		math.Nextafter(0, math.Inf(-1)), math.Copysign(0, -1), 0,
		math.SmallestNonzeroFloat64, .5, math.Nextafter(.5, math.Inf(1)), 1, 2}
	for k := 0; k < 300; k++ {
		base := []float64{values[rng.Intn(len(values))], values[rng.Intn(len(values))], values[rng.Intn(len(values))]}
		specialized, err := f.specializeBase(base, 100000)
		if err != nil || specialized == nil {
			t.Fatal("specialization failed", err)
		}
		for i := 0; i < 40; i++ {
			action := make([]float64, 4)
			for j := range action {
				action[j] = values[rng.Intn(len(values))]
			}
			want, e1 := f.predictParts(base, action)
			got, e2 := specialized.predictAction(action)
			if e1 != nil || e2 != nil || math.Float64bits(got) != math.Float64bits(want) {
				t.Fatalf("specialization changed prediction bits: %.17g %.17g %v %v", got, want, e1, e2)
			}
		}
	}
}

func TestSpecializedForestBoundFallsBackWithoutChangingOriginal(t *testing.T) {
	a := forestFixture()
	f, err := FreezeValueForest(a)
	if err != nil {
		t.Fatal(err)
	}
	for _, budget := range []int{-1, 0} {
		got, err := f.specializeBase([]float64{12}, budget)
		if err != nil || got != nil {
			t.Fatal("exhausted specialization must preserve original fallback", budget, err)
		}
	}
	got, err := f.specializeBase([]float64{12}, 1)
	if err != nil || got == nil || got.nodes != 1 {
		t.Fatal("exact node budget rejected", err)
	}
	if v, err := got.predictAction([]float64{.5}); err != nil || v != 2 {
		t.Fatal(v, err)
	}
	if _, err := got.predictAction(nil); err == nil {
		t.Fatal("wrong action dimension accepted")
	}
	if _, err := got.predictAction([]float64{math.NaN()}); err == nil {
		t.Fatal("nonfinite tested action accepted")
	}
	if _, err := f.specializeBase([]float64{0, math.Inf(1)}, 3); err == nil {
		t.Fatal("nonfinite static split accepted")
	}
	if _, err := f.specializeBase(make([]float64, 3), 3); err == nil {
		t.Fatal("oversized base accepted")
	}
	a.Trees[0][1].Value = 999
	if v, err := got.predictAction([]float64{.5}); err != nil || v != 2 {
		t.Fatal("source mutation changed specialized tree", v, err)
	}
}

func TestVerifiedPotentialMatchesPublicBoundary(t *testing.T) {
	sample, _, m, _ := capturedTrainingRoots(t)
	data, err := simulationObservationData(sample.View)
	if err != nil {
		t.Fatal(err)
	}
	for _, beta := range []float64{.9, .97, .995} {
		m.Parameters["discount"] = beta
		got, e1 := permittedContinuationPotential(data, sample.View.GlobalYear, m)
		want, e2 := PermittedContinuationPotential(sample.View, m)
		if e1 != nil || e2 != nil || math.Float64bits(got) != math.Float64bits(want) {
			t.Fatal("money potential changed", got, want, e1, e2)
		}
	}
	bad := sample.View
	bad.InformationKey = "wrong"
	if _, err := PermittedContinuationPotential(bad, m); err == nil {
		t.Fatal("public verification was skipped")
	}
}
