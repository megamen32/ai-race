package main

import (
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
)

type FrozenModelFile struct{ Path, SHA256 string }
type NumericalPolicySource struct {
	Kind     string
	Artifact FrozenModelFile
	// Only for Kind rollout_decision_v1, which run-evaluated-path alone executes.
	Rollout *RolloutDecisionConfig `json:",omitempty"`
}

func readFrozenModel(file FrozenModelFile, target any) error {
	if !filepath.IsAbs(file.Path) || len(file.SHA256) != 64 {
		return fmt.Errorf("a frozen model requires its absolute path and checksum")
	}
	if _, err := hex.DecodeString(file.SHA256); err != nil {
		return fmt.Errorf("invalid frozen model checksum")
	}
	stream, err := os.Open(file.Path)
	if err != nil {
		return err
	}
	defer stream.Close()
	raw, err := io.ReadAll(io.LimitReader(stream, 128<<20+1))
	if err != nil {
		return err
	}
	if len(raw) > 128<<20 {
		return fmt.Errorf("compressed model exceeds explicit128MiB input bound")
	}
	digest := sha256.Sum256(raw)
	if hex.EncodeToString(digest[:]) != file.SHA256 {
		return fmt.Errorf("frozen model checksum changed")
	}
	var reader io.Reader = bytes.NewReader(raw)
	if len(raw) >= 2 && raw[0] == 0x1f && raw[1] == 0x8b {
		zipped, e := gzip.NewReader(reader)
		if e != nil {
			return e
		}
		defer zipped.Close()
		reader = zipped
	}
	decoder := json.NewDecoder(io.LimitReader(reader, 768<<20))
	decoder.DisallowUnknownFields()
	if err = decoder.Decode(target); err != nil {
		return err
	}
	var extra any
	if err = decoder.Decode(&extra); err != io.EOF {
		return fmt.Errorf("exactly one source-bound model object required")
	}
	return nil
}

func LoadNumericalPolicy(m *SimulationModel, source NumericalPolicySource) (AnnualValueProvider, error) {
	if source.Rollout != nil || source.Kind == RolloutDecisionKind {
		return AnnualValueProvider{}, fmt.Errorf("rollout decision policy is executable only as an evaluated-path decision mode")
	}
	switch source.Kind {
	case "bootstrap_indifference_v1":
		if source.Artifact.Path != "" || source.Artifact.SHA256 != "" {
			return AnnualValueProvider{}, fmt.Errorf("bootstrap provider cannot impersonate a fitted artifact")
		}
		return bootstrapTrainingProvider(), nil
	case "bootstrap_exploration_v1":
		if source.Artifact.Path != "" || source.Artifact.SHA256 != "" {
			return AnnualValueProvider{}, fmt.Errorf("exploration bootstrap cannot impersonate a fitted artifact")
		}
		return bootstrapExplorationProvider(), nil
	case "conditional_private_value_v1":
		var artifact ConditionalPolicyArtifact
		if err := readFrozenModel(source.Artifact, &artifact); err != nil {
			return AnnualValueProvider{}, err
		}
		return NewConditionalValueProvider(m, artifact)
	default:
		return AnnualValueProvider{}, fmt.Errorf("explicit supported numerical policy source required")
	}
}

func LoadNumericalContinuation(m *SimulationModel, file FrozenModelFile, policyID string) (ContinuationPredictor, ValueForestArtifact, error) {
	var artifact ValueForestArtifact
	if err := readFrozenModel(file, &artifact); err != nil {
		return nil, artifact, err
	}
	if artifact.PolicyID != policyID {
		return nil, artifact, fmt.Errorf("continuation was fitted under a different future policy")
	}
	predictor, err := NewFittedContinuation(m, artifact)
	return predictor, artifact, err
}
