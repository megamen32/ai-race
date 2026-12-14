package main

import (
	"encoding/json"
	"math"
	"reflect"
	"strings"
	"testing"
)

func conditionalPolicyFixture(t *testing.T, view PlannerObservation, m *SimulationModel, action InvestmentAction) ConditionalPolicyArtifact {
	t.Helper()
	m.Parameters["H"] = 6
	base, names, err := ConditionalBaseFeatures(view, m, PowerValueContext{})
	if err != nil {
		t.Fatal(err)
	}
	features, an, err := ConditionalInvestmentFeatures(view, m, action)
	if err != nil {
		t.Fatal(err)
	}
	b := forestFixture()
	b.FeatureCount = len(base)
	b.FeatureNamesSHA256 = featureNamesDigest(names)
	b.Target = "stage_baseline_relative_residual"
	b.Trees = [][]ValueForestNode{{{Feature: -1, Left: -1, Right: -1, Value: .1, Samples: 20}}}
	g := b
	g.FeatureCount += len(features)
	g.FeatureNamesSHA256 = featureNamesDigest(append(simulationCopySlice(names), an...))
	g.Target = "paired_action_relative_gain"
	// Candidate rights are observable and may affect private continuation.
	g.Trees = [][]ValueForestNode{{{Feature: len(base), Left: 1, Right: 2, Threshold: .25, Samples: 20}, {Feature: -1, Left: -1, Right: -1, Value: 0, Samples: 10}, {Feature: -1, Left: -1, Right: -1, Value: .2, Samples: 10}}}
	result := ConditionalPolicyArtifact{Schema: ConditionalPolicySchema, Scope: "development", TrainingSplit: "fit0", TrainingManifestSHA256: strings.Repeat("b", 64), FuturePolicyID: "fixture", BehavioralHorizon: 6, Iteration: 1, Stages: map[string]ConditionalStageArtifact{}}
	for _, stage := range conditionalStages {
		result.Stages[stage] = ConditionalStageArtifact{b, g}
	}
	return result
}

func TestZeroConditionalAdvantagesPreserveWholeAnnualChoices(t *testing.T) {
	investment, power, m, annual := capturedTrainingRoots(t)
	artifact := conditionalPolicyFixture(t, investment.View, m, investment.Action)
	base, bnames, err := ConditionalBaseFeatures(power.View, m, power.Context)
	if err != nil {
		t.Fatal(err)
	}
	af, anames, err := ConditionalPowerFeatures(power.View, m, power.Action, power.Context)
	if err != nil {
		t.Fatal(err)
	}
	for _, stage := range conditionalStages {
		pair := artifact.Stages[stage]
		pair.Baseline.Trees = [][]ValueForestNode{{{Feature: -1, Left: -1, Right: -1, Value: 0, Samples: 20}}}
		pair.Gain.Trees = [][]ValueForestNode{{{Feature: -1, Left: -1, Right: -1, Value: 0, Samples: 20}}}
		if strings.HasPrefix(stage, "power:") {
			pair.Gain.FeatureCount = len(base) + len(af)
			pair.Gain.FeatureNamesSHA256 = featureNamesDigest(append(simulationCopySlice(bnames), anames...))
		}
		artifact.Stages[stage] = pair
	}
	fitted, err := NewConditionalValueProvider(m, artifact)
	if err != nil {
		t.Fatal(err)
	}
	original, _, _ := annualFixture(t)
	left, right := original, original.Clone()
	known := annual
	known.Provider = bootstrapTrainingProvider()
	known.DynamicAmendments = true
	learned := known
	learned.Provider = fitted
	for year := 0; year < 6; year++ {
		a, err := AdvanceSimulationYear(left, m, known)
		if err != nil {
			t.Fatal(err)
		}
		b, err := AdvanceSimulationYear(right, m, learned)
		if err != nil {
			t.Fatal(err)
		}
		xa, _ := json.Marshal(a.Next)
		xb, _ := json.Marshal(b.Next)
		if string(xa) != string(xb) || !reflect.DeepEqual(a.Utility, b.Utility) || !reflect.DeepEqual(a.InvestmentActions, b.InvestmentActions) {
			t.Fatal("zero relative forecasts changed economic decisions or payoffs", year)
		}
		for c := 0; c < 3; c++ {
			if !reflect.DeepEqual(a.Power[c].Moves, b.Power[c].Moves) || !reflect.DeepEqual(historyEvents(a.Next.history[c].public), historyEvents(b.Next.history[c].public)) {
				t.Fatal("fitted provider or caching changed political choices/history", year, c)
			}
		}
		left, right = a.Next, b.Next
	}
}

func TestConditionalProviderReturnsTotalPrivateUtilityInCommonUnits(t *testing.T) {
	sample, _, m, _ := capturedTrainingRoots(t)
	artifact := conditionalPolicyFixture(t, sample.View, m, sample.Action)
	provider, err := NewConditionalValueProvider(m, artifact)
	if err != nil {
		t.Fatal(err)
	}
	potential, err := PermittedContinuationPotential(sample.View, m)
	if err != nil {
		t.Fatal(err)
	}
	scale := math.Max(1, math.Abs(potential))
	baseline, err := ConditionalInvestmentBaseline(sample.View, sample.Action)
	if err != nil {
		t.Fatal(err)
	}
	got, err := provider.Investment(sample.View, baseline, sample.Context)
	if err != nil {
		t.Fatal(err)
	}
	if got != potential+.1*scale {
		t.Fatal("baseline money scale changed", got, potential+.1*scale)
	}
	candidate := investmentDecisionClone(baseline)
	candidate.Transparency = 1
	next, err := provider.Investment(sample.View, candidate, sample.Context)
	if err != nil {
		t.Fatal(err)
	}
	if math.Abs((next-got)-.2*scale) > 1e-12 {
		t.Fatal("paired conditional advantage was lost", next-got, .2*scale)
	}
	if provider.Evidence.PosteriorCalibrated || provider.Evidence.ContinuationValidated {
		t.Fatal("a fitted policy certified its own scientific validity")
	}
	artifact.Stages["rights"].Gain.Trees[0][2].Value = 999
	again, err := provider.Investment(sample.View, candidate, sample.Context)
	if err != nil || again != next {
		t.Fatal("caller mutation changed frozen policy", err)
	}
}

func TestConditionalProviderRejectsMissingStageAndMixedFuturePolicy(t *testing.T) {
	sample, _, m, _ := capturedTrainingRoots(t)
	artifact := conditionalPolicyFixture(t, sample.View, m, sample.Action)
	delete(artifact.Stages, "power:amendment")
	if _, err := NewConditionalValueProvider(m, artifact); err == nil {
		t.Fatal("policy omitted future institutional amendments")
	}
	artifact = conditionalPolicyFixture(t, sample.View, m, sample.Action)
	stage := artifact.Stages["rights"]
	stage.Gain.PolicyID = "another-policy"
	artifact.Stages["rights"] = stage
	if _, err := NewConditionalValueProvider(m, artifact); err == nil {
		t.Fatal("conditional gain fitted under another future policy was accepted")
	}
}
