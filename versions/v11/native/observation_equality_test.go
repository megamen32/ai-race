package main

import "testing"

func TestBeliefKnownFactsIgnoreOnlyHistoryCacheState(t *testing.T) {
	s, m := openingBeliefFixture(t, 91275, 0)
	var err error
	for c := range s.Countries {
		s.history[c], err = s.history[c].withObservations(s, c, "signals")
		if err != nil {
			t.Fatal(err)
		}
	}
	view, err := ProjectSimulation(s, 0, s.Countries[0].Leader, "rights")
	if err != nil {
		t.Fatal(err)
	}
	sample, err := SampleOpeningSimulationBelief(view, plannerDraws(32580, "cache-equality", -1, view.InformationKey, 0, 0), m)
	if err != nil {
		t.Fatal(err)
	}
	if _, _, err = PermittedValueFeatures(view, m); err != nil {
		t.Fatal(err)
	}
	if err = CheckSimulationBeliefKnownFacts(view, sample); err != nil {
		t.Fatal("decoding a history changed known facts", err)
	}
	sampledView, err := ProjectSimulation(sample, 0, sample.Countries[0].Leader, "rights")
	if err != nil {
		t.Fatal(err)
	}
	if _, _, err = PermittedValueFeatures(sampledView, m); err != nil {
		t.Fatal(err)
	}
	if err = CheckSimulationBeliefKnownFacts(view, sample); err != nil {
		t.Fatal("independent caches must compare equally", err)
	}
	changed := sample.Clone()
	changed.Countries[0].Holders[0].Control += .01
	if err = CheckSimulationBeliefKnownFacts(view, changed); err == nil {
		t.Fatal("a changed actual fact was ignored")
	}
	// A forged chain with the old advertised digest must still fail validation.
	altered := *sample.history[0].public
	altered.event.Payload += " "
	changed = sample.Clone()
	changed.history[0].public = &altered
	if err = CheckSimulationBeliefKnownFacts(view, changed); err == nil {
		t.Fatal("unvalidated history payload accepted")
	}
}
