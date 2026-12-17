package main

import (
	"reflect"
	"testing"
)

func TestLaggedPermittedFeaturesEqualCompleteHistoryDecoder(t *testing.T) {
	s, m, o := annualFixture(t)
	for len(m.Economy.Growth) < 40 {
		m.Economy.Growth = append(m.Economy.Growth, m.Economy.Growth[len(m.Economy.Growth)-1])
	}
	for len(m.Economy.Supply) < 39 {
		m.Economy.Supply = append(m.Economy.Supply, m.Economy.Supply[len(m.Economy.Supply)-1])
		m.Economy.GridCap = append(m.Economy.GridCap, m.Economy.GridCap[len(m.Economy.GridCap)-1])
	}
	for year := 0; year < 34; year++ {
		step, err := AdvanceSimulationYear(s, m, o)
		if err != nil {
			t.Fatal(err)
		}
		if year == 0 || year == 3 || year == 16 || year == 33 {
			for actor := 0; actor < 2; actor++ {
				view, err := ProjectSimulation(step.Prepared, 0, actor, "rights")
				if err != nil {
					t.Fatal(err)
				}
				full, fn, err := permittedValueFeatures(view, m, false)
				if err != nil {
					t.Fatal(err)
				}
				for repeat := 0; repeat < 2; repeat++ {
					fast, fastn, err := PermittedValueFeatures(view, m)
					if err != nil {
						t.Fatal(err)
					}
					if !reflect.DeepEqual(full, fast) || !reflect.DeepEqual(fn, fastn) {
						t.Fatal("lagged decoding changed the finite permitted feature map", year, actor)
					}
				}
			}
		}
		s = step.Next
	}
}

func TestVerifiedHistoryCacheStillDetectsOlderAncestorMutation(t *testing.T) {
	s, _ := historyObservationFixture(t)
	view, err := ProjectSimulation(s, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	if _, err = ObservedSimulationHistory(view); err != nil {
		t.Fatal(err)
	}
	node := s.history[0].public
	for node.previous != nil {
		node = node.previous
	}
	original := node.event.Payload
	node.event.Payload = "{}"
	defer func() { node.event.Payload = original }()
	if _, err = checkedHistoryNodes(s.history[0].public, s.Year); err == nil {
		t.Fatal("verified descendant hid corrupted content in an old ancestor")
	}
}
