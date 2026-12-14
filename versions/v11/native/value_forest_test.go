package main

import (
	"strings"
	"testing"
)

func forestFixture() ValueForestArtifact {
	return ValueForestArtifact{Schema: ValueForestSchema, Scope: "development", FeatureSchema: PermittedFeatureSchema,
		FeatureNamesSHA256: strings.Repeat("a", 64), TrainingManifestSHA256: strings.Repeat("b", 64),
		Target: "continuation_relative_residual", TrainingSplit: "fit0", PolicyID: "fixture", FeatureCount: 2, BehavioralHorizon: 6,
		Trees: [][]ValueForestNode{{
			{Feature: 1, Left: 1, Right: 2, Threshold: .5, Samples: 20},
			{Feature: -1, Left: -1, Right: -1, Value: 2, Samples: 10},
			{Feature: -1, Left: -1, Right: -1, Value: 7, Samples: 10},
		}}}
}

func TestFrozenForestChecksItsGraphAndDetachesSource(t *testing.T) {
	artifact := forestFixture()
	f, err := FreezeValueForest(artifact)
	if err != nil {
		t.Fatal(err)
	}
	artifact.Trees[0][1].Value = -999
	lo, err := f.predictFeatures([]float64{12, .5})
	if err != nil || lo != 2 {
		t.Fatal("frozen forest changed through a caller alias", err)
	}
	hi, err := f.predictParts([]float64{12}, []float64{.6})
	if err != nil || hi != 7 {
		t.Fatal("split feature evaluation disagrees with the full vector", err)
	}
	artifact = forestFixture()
	artifact.Trees[0][0].Left = 0
	if _, err = FreezeValueForest(artifact); err == nil {
		t.Fatal("cyclic predictor accepted")
	}
	artifact = forestFixture()
	artifact.Scope = "scientific"
	if _, err = FreezeValueForest(artifact); err == nil {
		t.Fatal("training metadata self-certified scientific readiness")
	}
}

func TestFittedContinuationRestoresApprovedMoneyUnits(t *testing.T) {
	sample, _, m, _ := capturedTrainingRoots(t)
	m.Parameters["H"] = 6
	features, names, err := PermittedValueFeatures(sample.View, m)
	if err != nil {
		t.Fatal(err)
	}
	artifact := forestFixture()
	artifact.FeatureCount = len(features)
	artifact.FeatureNamesSHA256 = featureNamesDigest(names)
	artifact.Trees = [][]ValueForestNode{{{Feature: -1, Left: -1, Right: -1, Value: 0, Samples: 10}}}
	continuation, err := NewFittedContinuation(m, artifact)
	if err != nil {
		t.Fatal(err)
	}
	got, err := continuation.Predict(sample.View)
	if err != nil {
		t.Fatal(err)
	}
	want, err := bootstrapContinuationPotential(sample.Prepared, m, 0, 0)
	if err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 || got[0] != want {
		t.Fatal("the learning scale altered the common-unit value or monetary preferences")
	}
}
