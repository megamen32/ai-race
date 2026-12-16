package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
)

const ConditionalPolicySchema = "ai-race-v11/conditional-policy/1"

type ConditionalStageArtifact struct{ Baseline, Gain ValueForestArtifact }
type ConditionalPolicyArtifact struct {
	Schema, Scope, TrainingSplit, TrainingManifestSHA256, FuturePolicyID string
	BehavioralHorizon, Iteration                                         int
	Stages                                                               map[string]ConditionalStageArtifact
}
type frozenConditionalStage struct{ baseline, gain *frozenValueForest }
type conditionalBaselinePrediction struct {
	features    []float64
	value       float64
	initialized bool
}
type conditionalCachedObservation struct {
	features                   []float64
	names                      []string
	potential, scale, baseline float64
	data                       SimulationDecisionData
	year                       int
	baselinePrediction         *conditionalBaselinePrediction
	actionForest               *specializedValueForest
}

func sameConditionalFeatureBits(a, b []float64) bool {
	if len(a) != len(b) {
		return false
	}
	for i, v := range a {
		if math.Float64bits(v) != math.Float64bits(b[i]) {
			return false
		}
	}
	return true
}

// This is the executable greedy policy for independently fitted conditional
// private utilities. It does not claim that its finite feature map is a
// posterior sufficient statistic, or that policy iteration has converged.
// Production eligibility requires separate independent audit evidence.
func NewConditionalValueProvider(m *SimulationModel, a ConditionalPolicyArtifact) (AnnualValueProvider, error) {
	if m == nil || m.Normalization != FrozenUtilityNormalization() || a.Schema != ConditionalPolicySchema || a.Scope != "development" ||
		(a.TrainingSplit != "fit0" && a.TrainingSplit != "fit1") || len(a.TrainingManifestSHA256) != 64 || a.FuturePolicyID == "" ||
		a.Iteration < 1 || a.Iteration > GamePolicyIterationCap || !plannerHorizon(a.BehavioralHorizon, false) ||
		m.Param("H") != float64(a.BehavioralHorizon) || len(a.Stages) != len(conditionalStages) {
		return AnnualValueProvider{}, fmt.Errorf("incomplete source-bound conditional policy")
	}
	stages := map[string]frozenConditionalStage{}
	for _, stage := range conditionalStages {
		pair, ok := a.Stages[stage]
		if !ok {
			return AnnualValueProvider{}, fmt.Errorf("conditional policy omitted stage %s", stage)
		}
		for _, f := range []ValueForestArtifact{pair.Baseline, pair.Gain} {
			if f.TrainingSplit != a.TrainingSplit || f.TrainingManifestSHA256 != a.TrainingManifestSHA256 || f.PolicyID != a.FuturePolicyID || f.BehavioralHorizon != a.BehavioralHorizon {
				return AnnualValueProvider{}, fmt.Errorf("conditional policy mixes source, horizon, fit or future behavior")
			}
		}
		if pair.Baseline.Target != "stage_baseline_relative_residual" || pair.Gain.Target != "paired_action_relative_gain" {
			return AnnualValueProvider{}, fmt.Errorf("conditional policy has incorrect value targets")
		}
		base, err := FreezeValueForest(pair.Baseline)
		if err != nil {
			return AnnualValueProvider{}, err
		}
		gain, err := FreezeValueForest(pair.Gain)
		if err != nil {
			return AnnualValueProvider{}, err
		}
		stages[stage] = frozenConditionalStage{base, gain}
	}
	payload, err := json.Marshal(a)
	if err != nil {
		return AnnualValueProvider{}, err
	}
	digest := sha256.Sum256(payload)
	cache := map[string]conditionalCachedObservation{}
	checkedNames := map[string]bool{}
	var baseFeatureNames []string
	baseFeatureNamesDigest := ""
	cached := func(view PlannerObservation, stage string, context PowerValueContext) (conditionalCachedObservation, error) {
		key := fmt.Sprintf("%s/%s/%x/%x", view.InformationKey, stage, math.Float64bits(context.OwnAvailableCash), math.Float64bits(context.ProjectBudget))
		if stored, ok := cache[key]; ok {
			if stored.year != view.GlobalYear {
				return stored, fmt.Errorf("cached information key changed its year")
			}
			return stored, nil
		}
		features, names, e := conditionalBaseFeatures(view, m, context, baseFeatureNames != nil)
		if e != nil {
			return conditionalCachedObservation{}, e
		}
		forest := stages[stage].baseline
		if baseFeatureNames == nil {
			baseFeatureNames = names
			baseFeatureNamesDigest = featureNamesDigest(names)
		} else {
			names = baseFeatureNames
		}
		if len(features) != len(names) || baseFeatureNamesDigest != forest.artifact.FeatureNamesSHA256 {
			return conditionalCachedObservation{}, fmt.Errorf("conditional baseline feature names differ")
		}
		residual, e := forest.predictFeatures(features)
		if e != nil {
			return conditionalCachedObservation{}, e
		}
		data := view.Data.(SimulationDecisionData) // verified by conditionalBaseFeatures
		potential, e := permittedContinuationPotential(data, view.GlobalYear, m)
		if e != nil {
			return conditionalCachedObservation{}, e
		}
		scale := math.Max(1, math.Abs(potential))
		detached := annualCloneVerifiedObservation(view, data)
		entry := conditionalCachedObservation{features: features, names: names, potential: potential, scale: scale, baseline: potential + scale*residual, data: detached.Data.(SimulationDecisionData), year: view.GlobalYear, baselinePrediction: &conditionalBaselinePrediction{}}
		if !gameFinite(entry.baseline) {
			return entry, fmt.Errorf("nonfinite conditional baseline value")
		}
		if len(cache) >= 512 {
			cache = map[string]conditionalCachedObservation{}
		}
		// At most one root index per original tree (maximum256). Reuse only
		// the initial observation-only prefix; all later comparisons still
		// execute in the original forest with its exact summation order.
		entry.actionForest, e = stages[stage].gain.specializeBase(features, 256)
		if e != nil {
			return conditionalCachedObservation{}, e
		}
		cache[key] = entry
		return entry, nil
	}
	predict := func(entry conditionalCachedObservation, stage string, features, baseline []float64, names []string) (float64, error) {
		forest := stages[stage].gain
		if !checkedNames[stage] {
			joined := append(simulationCopySlice(entry.names), names...)
			if featureNamesDigest(joined) != forest.artifact.FeatureNamesSHA256 {
				return 0, fmt.Errorf("conditional action feature names differ")
			}
			checkedNames[stage] = true
		}
		predictAction := func(action []float64) (float64, error) {
			if entry.actionForest != nil {
				return entry.actionForest.predictAction(action)
			}
			return forest.predictParts(entry.features, action)
		}
		gain, err := predictAction(features)
		if err != nil {
			return 0, err
		}
		// Candidates in one information set often share an identical baseline.
		// Retain the exact previous evaluation, including signed-zero bits; never
		// reuse it across observations, agenda stages or a changed action vector.
		memo := entry.baselinePrediction
		zero := memo.value
		if !memo.initialized || !sameConditionalFeatureBits(memo.features, baseline) {
			zero, err = predictAction(baseline)
			if err != nil {
				return 0, err
			}
			memo.features = append(memo.features[:0], baseline...)
			memo.value, memo.initialized = zero, true
		}
		value := entry.baseline + entry.scale*(gain-zero)
		if !gameFinite(value) {
			return 0, fmt.Errorf("nonfinite restored private conditional utility")
		}
		return value, nil
	}
	provider := AnnualValueProvider{ID: "conditional-greedy/" + hex.EncodeToString(digest[:]), immutableViews: true, proposerScreen: true}
	provider.Investment = func(view PlannerObservation, action InvestmentAction, context AnnualInvestmentValueContext) (float64, error) {
		if context.Stage != "rights" && context.Stage != "autonomy" && context.Stage != "proposal" {
			return 0, fmt.Errorf("unknown conditional investment stage")
		}
		entry, err := cached(view, context.Stage, PowerValueContext{})
		if err != nil {
			return 0, err
		}
		data := entry.data
		if data.Stage != context.Stage || context.Actor != data.Actor || context.Country != data.Country || context.GlobalYear != view.GlobalYear || !context.FutureAmendments {
			return 0, fmt.Errorf("investment conditional value changed stage or observer")
		}
		baseline, err := conditionalInvestmentBaseline(data, action)
		if err != nil {
			return 0, err
		}
		features, err := conditionalInvestmentValues(data, view.GlobalYear, m, action)
		if err != nil {
			return 0, err
		}
		base, err := conditionalInvestmentValues(data, view.GlobalYear, m, baseline)
		if err != nil {
			return 0, err
		}
		return predict(entry, context.Stage, features, base, conditionalInvestmentNames)
	}
	provider.Power = func(view PlannerObservation, action PowerMove, context PowerValueContext) (float64, error) {
		stage := "power:" + context.AgendaStage
		if !conditionalStageKnown(stage) {
			return 0, fmt.Errorf("unknown political agenda stage")
		}
		entry, err := cached(view, stage, context)
		if err != nil {
			return 0, err
		}
		if context.Actor != entry.data.Actor || context.Country != entry.data.Country || context.GlobalYear != entry.year || !context.FutureAmendments {
			return 0, fmt.Errorf("political conditional value changed observer or year")
		}
		features, err := conditionalPowerValues(entry.data, view.GlobalYear, m, action, context)
		if err != nil {
			return 0, err
		}
		baseAction, baseContext, err := conditionalPowerBaseline(entry.data, view.GlobalYear, action, context)
		if err != nil {
			return 0, err
		}
		base, err := conditionalPowerValues(entry.data, view.GlobalYear, m, baseAction, baseContext)
		if err != nil {
			return 0, err
		}
		return predict(entry, stage, features, base, conditionalPowerNames)
	}
	return provider, nil
}
