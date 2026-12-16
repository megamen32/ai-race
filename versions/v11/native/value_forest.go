package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
)

const ValueForestSchema = "ai-race-v11/value-forest/1"

type ValueForestNode struct {
	Feature, Left, Right, Samples int
	Threshold, Value              float64
}
type ValueForestArtifact struct {
	Schema, Scope, FeatureSchema, FeatureNamesSHA256, Target, TrainingSplit, TrainingManifestSHA256, PolicyID string
	FeatureCount, BehavioralHorizon                                                                           int
	Trees                                                                                                     [][]ValueForestNode
}
type frozenValueForest struct {
	artifact ValueForestArtifact
	trees    [][]ValueForestNode
}

func featureNamesDigest(names []string) string {
	encoded, _ := json.Marshal(names)
	digest := sha256.Sum256(encoded)
	return hex.EncodeToString(digest[:])
}

func FreezeValueForest(a ValueForestArtifact) (*frozenValueForest, error) {
	if a.Schema != ValueForestSchema || a.FeatureSchema != PermittedFeatureSchema || a.FeatureCount < 1 || a.FeatureCount > 8192 ||
		a.Scope != "development" || len(a.FeatureNamesSHA256) != 64 || len(a.TrainingManifestSHA256) != 64 ||
		a.PolicyID == "" || !plannerHorizon(a.BehavioralHorizon, false) ||
		(a.TrainingSplit != "fit0" && a.TrainingSplit != "fit1") ||
		(a.Target != "continuation_relative_residual" && a.Target != "stage_baseline_relative_residual" && a.Target != "paired_action_relative_gain") || len(a.Trees) < 1 || len(a.Trees) > 256 {
		return nil, fmt.Errorf("invalid source-bound development value forest")
	}
	for _, digest := range []string{a.FeatureNamesSHA256, a.TrainingManifestSHA256} {
		if _, err := hex.DecodeString(digest); err != nil {
			return nil, fmt.Errorf("invalid value-forest digest")
		}
	}
	out := &frozenValueForest{artifact: a, trees: make([][]ValueForestNode, len(a.Trees))}
	out.artifact.Trees = nil
	total := 0
	for k, tree := range a.Trees {
		total += len(tree)
		if len(tree) == 0 || total > 2000000 {
			return nil, fmt.Errorf("invalid or excessive value-forest node count")
		}
		state := make([]uint8, len(tree))
		var visit func(int, int) error
		visit = func(index, depth int) error {
			if index < 0 || index >= len(tree) || depth > 128 {
				return fmt.Errorf("invalid value-forest edge or depth")
			}
			if state[index] != 0 {
				return fmt.Errorf("cyclic or multiply-parented value forest")
			}
			state[index] = 1
			node := tree[index]
			if !gameFinite(node.Value) || !gameFinite(node.Threshold) || node.Samples < 1 {
				return fmt.Errorf("invalid value-forest node payload")
			}
			if node.Feature == -1 {
				if node.Left != -1 || node.Right != -1 {
					return fmt.Errorf("value-forest leaf has children")
				}
			} else {
				if node.Feature < 0 || node.Feature >= a.FeatureCount {
					return fmt.Errorf("value-forest split has an unknown feature")
				}
				if err := visit(node.Left, depth+1); err != nil {
					return err
				}
				if err := visit(node.Right, depth+1); err != nil {
					return err
				}
			}
			state[index] = 2
			return nil
		}
		if err := visit(0, 0); err != nil {
			return nil, err
		}
		for _, visited := range state {
			if visited != 2 {
				return nil, fmt.Errorf("unreachable value-forest node")
			}
		}
		out.trees[k] = simulationCopySlice(tree)
	}
	return out, nil
}

func (f *frozenValueForest) predictFeatures(features []float64) (float64, error) {
	if f == nil || len(features) != f.artifact.FeatureCount {
		return 0, fmt.Errorf("value-forest feature count differs")
	}
	for _, value := range features {
		if !gameFinite(value) {
			return 0, fmt.Errorf("value forest received nonfinite permitted information")
		}
	}
	return f.predictParts(features, nil)
}

// Separate immutable observation features from short per-action features, so
// hundreds of candidates do not repeatedly copy the same public history.
func (f *frozenValueForest) predictParts(base, action []float64) (float64, error) {
	return f.predictPartsFrom(base, action, nil)
}

func (f *frozenValueForest) predictPartsFrom(base, action []float64, roots []int) (float64, error) {
	if f == nil || len(base)+len(action) != f.artifact.FeatureCount {
		return 0, fmt.Errorf("value-forest feature dimension differs")
	}
	value := 0.
	for k, tree := range f.trees {
		index := 0
		if roots != nil {
			index = roots[k]
		}
		for tree[index].Feature >= 0 {
			node := tree[index]
			x := 0.
			if node.Feature < len(base) {
				x = base[node.Feature]
			} else {
				x = action[node.Feature-len(base)]
			}
			if !gameFinite(x) {
				return 0, fmt.Errorf("value forest received nonfinite split information")
			}
			if x <= node.Threshold {
				index = node.Left
			} else {
				index = node.Right
			}
		}
		value += tree[index].Value / float64(len(f.trees))
	}
	if !gameFinite(value) {
		return 0, fmt.Errorf("nonfinite fitted conditional value")
	}
	return value, nil
}

func PermittedContinuationPotential(view PlannerObservation, m *SimulationModel) (float64, error) {
	data, err := simulationObservationData(view)
	if err != nil {
		return 0, err
	}
	return permittedContinuationPotential(data, view.GlobalYear, m)
}

// Internal callers must first validate the exact observation and history.
// Reusing those verified facts avoids serializing the same immutable view twice.
func permittedContinuationPotential(data SimulationDecisionData, year int, m *SimulationModel) (float64, error) {
	if m == nil || m.Normalization != FrozenUtilityNormalization() {
		return 0, fmt.Errorf("continuation potential requires the common monetary units")
	}
	c := data.Country
	p := data.Countries[c]
	control := p.Holders[data.Actor].Control
	beta := m.Param("discount")
	if err := gameDiscount(beta); err != nil {
		return 0, err
	}
	income := control * math.Max(0, 1-m.Economy.Country[c][EconOrdinary]-2*m.Economy.Constants[EconFund]) * EconomicOutput(data.Economy, c, year, &m.Economy)
	cash, err := MoneyFlowUtility(income, year, m.Normalization)
	if err != nil {
		return 0, err
	}
	power := m.Param("influence") * control
	if p.Leader == data.Actor {
		power += m.Param("office_value")
	}
	office, err := MoneyFlowUtility(m.Normalization.InitialScale*power, year, m.Normalization)
	if err != nil {
		return 0, err
	}
	value := cash/(1-beta) + office/(1-beta*math.Exp(-m.Normalization.LogGrowth))
	if !gameFinite(value) {
		return 0, fmt.Errorf("nonfinite permitted variance-control potential")
	}
	return value, nil
}

func NewFittedContinuation(m *SimulationModel, a ValueForestArtifact) (ContinuationPredictor, error) {
	forest, err := FreezeValueForest(a)
	if err != nil {
		return nil, err
	}
	if m == nil || a.Target != "continuation_relative_residual" || m.Param("H") != float64(a.BehavioralHorizon) {
		return nil, fmt.Errorf("fitted continuation has a different target or behavioral horizon")
	}
	return ContinuationFunc(func(view PlannerObservation) ([]float64, error) {
		features, names, err := PermittedValueFeatures(view, m)
		if err != nil {
			return nil, err
		}
		if featureNamesDigest(names) != a.FeatureNamesSHA256 {
			return nil, fmt.Errorf("fitted continuation names differ from the frozen feature schema")
		}
		residual, err := forest.predictFeatures(features)
		if err != nil {
			return nil, err
		}
		potential, err := permittedContinuationPotential(view.Data.(SimulationDecisionData), view.GlobalYear, m)
		if err != nil {
			return nil, err
		}
		value := potential + math.Max(1, math.Abs(potential))*residual
		if !gameFinite(value) {
			return nil, fmt.Errorf("nonfinite restored common-unit continuation value")
		}
		return []float64{value}, nil
	}), nil
}
