package main

import (
	"reflect"
	"testing"
)

func TestPermittedFeaturesDistinguishRightsButCannotReadHiddenTypes(t *testing.T) {
	sample, _, m, _ := capturedTrainingRoots(t)
	x, names, err := PermittedValueFeatures(sample.View, m)
	if err != nil {
		t.Fatal(err)
	}
	changed := sample.Prepared.Clone()
	changed.Countries[0].Holders[1].Trust = .314159
	changed.Countries[0].Holders[1].Loyalty = .271828
	v, err := ProjectSimulation(changed, 0, 0, "rights")
	if err != nil {
		t.Fatal(err)
	}
	same, sameNames, err := PermittedValueFeatures(v, m)
	if err != nil || !reflect.DeepEqual(x, same) || !reflect.DeepEqual(names, sameNames) {
		t.Fatal("features depend on another actor's true hidden types", err)
	}
	changed.Countries[0].Rule.Power.Te = 12
	v, err = ProjectSimulation(changed, 0, 0, "rights")
	if err != nil {
		t.Fatal(err)
	}
	different, newNames, err := PermittedValueFeatures(v, m)
	if err != nil || reflect.DeepEqual(x, different) || !reflect.DeepEqual(names, newNames) {
		t.Fatal("features omit a public institutional coordinate or changed schema", err)
	}
	seen := map[string]bool{}
	for _, name := range names {
		if seen[name] {
			t.Fatal("duplicate feature", name)
		}
		seen[name] = true
	}
	if !seen["country0/holder20/control"] || !seen["history/lag64/present"] || !seen["world_discount"] || len(x) != len(names) {
		t.Fatal("missing width, history or approved discount input")
	}
}

func TestPermittedFeaturesUseObservedPastBeyondTheCurrentSnapshot(t *testing.T) {
	sample, _, m, _ := capturedTrainingRoots(t)
	x, names, err := PermittedValueFeatures(sample.View, m)
	if err != nil {
		t.Fatal(err)
	}
	changed := sample.Prepared.Clone()
	changed.history = [3]countryHistory{}
	v, err := ProjectSimulation(changed, 0, 0, "rights")
	if err != nil {
		t.Fatal(err)
	}
	empty, emptyNames, err := PermittedValueFeatures(v, m)
	if err != nil || reflect.DeepEqual(x, empty) || !reflect.DeepEqual(names, emptyNames) {
		t.Fatal("known causal history was erased from conditional features", err)
	}
}
