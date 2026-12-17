package main

import (
	"encoding/json"
	"errors"
	"reflect"
	"strings"
	"testing"
)

func beliefFixture(t *testing.T) (SimulationState, SimulationModel) {
	t.Helper()
	params := map[string]float64{"trust_mean": .5, "trust_concentration": 2, "loyalty_trust_correlation": .25}
	m := SimulationModel{Parameters: params, Normalization: FrozenUtilityNormalization(), WorldID: "belief-fixture", Years: 60, MechanismMask: 63}
	m.Economy.N = 3
	s := SimulationState{Year: 7, BeliefObserverCountry: -1, BeliefObserverActor: -1}
	for c := 0; c < 3; c++ {
		s.Economy.Stocks[c] = [7]float64{1000, 10, 20, 3, 1, 7, 0}
		p, err := InitializePoliticalCountry(4, .25, 0, params, RandomAddress{Namespace: "belief-test/initial-types", World: m.WorldID, Country: c}, [3]float64{1000, 10, 20})
		if err != nil {
			t.Fatal(err)
		}
		p.LastGDP = 200
		p.Tenure = 7
		for i := range p.Holders {
			p.Holders[i].LastReturn = float64(i + 1)
			p.Holders[i].LastInvested = 10
			p.Holders[i].LastFollowed = i%2 == 0
		}
		s.Countries[c] = p
		s.PerceivedOptimal[c] = p.Oracle
		n := len(p.Holders)
		s.Reports[c] = make([][]float64, n)
		s.ObservedAdvantage[c] = make([]float64, n)
		s.PreparedObserverPersons[c] = make([]uint64, n)
		s.Follows[c] = make([]bool, n)
		s.LastAutonomousReturns[c] = make([]float64, n)
		s.LastAutonomousInvested[c] = make([]float64, n)
		s.LastAutonomousPersons[c] = make([]uint64, n)
		s.LastAutonomousFollowers[c] = make([]bool, n)
		for i := 0; i < n; i++ {
			s.Reports[c][i] = []float64{.1, .2, .3, .4, 0}
			s.ObservedAdvantage[c][i] = .123
			s.PreparedObserverPersons[c][i] = p.Holders[i].Person
			s.Follows[c][i] = i%2 == 1
			s.LastAutonomousPersons[c][i] = p.Holders[i].Person
			s.LastAutonomousFollowers[c][i] = p.Holders[i].LastFollowed
		}
		s.LastAutonomousReturns[c][1] = .9
		s.LastAutonomousInvested[c][1] = 4
	}
	s.Countries[0].Holders[1].Exposure = [3]float64{3, 5, 7}
	s.Countries[0].Holders[1].ProgramFunding = [3]float64{.2, .3, .4}
	s.Countries[0].Holders[1].OwnInvestment = [3]float64{11, 13, 17}
	return s, m
}

func beliefHiddenChanges(s SimulationState) SimulationState {
	out := s.Clone()
	for c := 0; c < 3; c++ {
		for i := range out.Countries[c].Holders {
			if c == 0 && i == 1 {
				continue
			}
			h := &out.Countries[c].Holders[i]
			h.Trust = .23
			h.Loyalty = .87
			h.Competence = .6
			h.BaseCompetence = 1.3
			h.OwnTarget = [3]float64{.1, .6, .3}
			h.Exposure = [3]float64{41, 43, 47}
			h.ProgramFunding = [3]float64{.2, .7, .9}
			h.OwnInvestment = [3]float64{53, 59, 61}
			h.LastReturn = 12345
			h.LastInvested = 567
			for d := 0; d < 3; d++ {
				for k := 0; k < 3; k++ {
					h.Assets[d][k] *= .5
				}
			}
			if out.LastAutonomousInvested[c][i] == 0 {
				h.LastFollowed = !h.LastFollowed
			}
			out.Follows[c][i] = !out.Follows[c][i]
			out.LastAutonomousReturns[c][i] = 98765
			if out.LastAutonomousInvested[c][i] > 0 {
				out.LastAutonomousInvested[c][i] *= 7
			}
			out.ObservedAdvantage[c][i] = -987
			for j := range out.Reports[c][i] {
				out.Reports[c][i][j] = 54321
			}
		}
	}
	out.PerceivedOptimal[2] = [3]float64{.1, .2, .7}
	out.BeliefObserverCountry = 2
	out.BeliefObserverActor = 0
	return out
}

func TestBeliefProjectionIgnoresOthersHiddenStateAndCurrentAdvice(t *testing.T) {
	s, _ := beliefFixture(t)
	changed := beliefHiddenChanges(s)
	for _, stage := range []string{"rights", "autonomy", "proposal", "power", "continuation"} {
		first, err := ProjectSimulation(s, 0, 1, stage)
		if err != nil {
			t.Fatal(err)
		}
		second, err := ProjectSimulation(changed, 0, 1, stage)
		if err != nil {
			t.Fatal(err)
		}
		if first.InformationKey != second.InformationKey || !reflect.DeepEqual(first.Data, second.Data) {
			t.Fatalf("%s projection leaked another person's types, history, true returns, reports or current allegiance", stage)
		}
	}
}

func TestBeliefProjectionSeparatesOwnFactsAndPublicExperiments(t *testing.T) {
	s, _ := beliefFixture(t)
	view, err := ProjectSimulation(s, 0, 1, "autonomy")
	if err != nil {
		t.Fatal(err)
	}
	d, ok := view.Data.(SimulationDecisionData)
	if !ok {
		t.Fatal("projection did not return the exact typed observation")
	}
	expected, err := BuildDecisionView(s.Countries[0], 1, s.Reports[0][1], s.ObservedAdvantage[0][1])
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(d.Own, expected.Own) {
		t.Fatal("simulation boundary dropped a field from the actor's exact private view")
	}
	if d.Own.ProgramFunding != s.Countries[0].Holders[1].ProgramFunding || d.Own.BaseCompetence != s.Countries[0].Holders[1].BaseCompetence || d.Own.Assets != s.Countries[0].Holders[1].Assets || d.Own.Exposure != s.Countries[0].Holders[1].Exposure || d.Own.OwnInvestment != s.Countries[0].Holders[1].OwnInvestment {
		t.Fatal("own remembered rights, assets or capability were dropped")
	}
	if !d.OwnCurrentFollows || d.OwnPreviousFollowed || d.OwnAutonomousReturn != .9 || d.OwnAutonomousInvested != 4 {
		t.Fatal("own known allegiance and experimental outcome not preserved")
	}
	if d.Countries[0].Holders[0].LastFollowed || d.Countries[0].AutonomousExperimentAvailable[0] {
		t.Fatal("unfunded leader's latent allegiance became public")
	}
	if !d.Countries[0].AutonomousExperimentAvailable[1] || d.Countries[0].Holders[1].LastFollowed {
		t.Fatal("funded own-plan experimental category changed")
	}
	raw, err := json.Marshal(d)
	if err != nil {
		t.Fatal(err)
	}
	for _, forbidden := range []string{"\"Path\"", "\"Namespace\"", "\"PerceivedOptimal\"", "\"BeliefObserverCountry\"", "\"LastAutonomousReturns\""} {
		if strings.Contains(string(raw), forbidden) {
			t.Fatalf("internal/future state field leaked: %s", forbidden)
		}
	}
}

func TestBeliefInformationKeyChangesWithKnownFacts(t *testing.T) {
	s, _ := beliefFixture(t)
	view, err := ProjectSimulation(s, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	changes := []func(*SimulationState){
		func(x *SimulationState) { x.Countries[0].Holders[1].Trust = .123 },
		func(x *SimulationState) { x.Reports[0][1][2] += .01 },
		func(x *SimulationState) { x.Follows[0][1] = false },
		func(x *SimulationState) { x.Countries[2].Oracle = [3]float64{.2, .3, .5} },
		func(x *SimulationState) { x.Economy.Stocks[1][EconD] += 1 },
		func(x *SimulationState) { x.Year++ },
		func(x *SimulationState) { x.Countries[1].Rule.Power.Te = 8 },
		func(x *SimulationState) { x.LastAutonomousInvested[0][0] = 1 },
	}
	for i, change := range changes {
		x := s.Clone()
		change(&x)
		other, e := ProjectSimulation(x, 0, 1, "rights")
		if e != nil {
			t.Fatal(e)
		}
		if other.InformationKey == view.InformationKey {
			t.Fatalf("known fact change %d did not change the key", i)
		}
	}
	other, err := ProjectSimulation(s, 0, 1, "autonomy")
	if err != nil {
		t.Fatal(err)
	}
	if other.InformationKey == view.InformationKey {
		t.Fatal("decision stage not bound into information key")
	}
}

func TestBeliefProjectionHasNoMutableAliases(t *testing.T) {
	s, _ := beliefFixture(t)
	before := s.Clone()
	view, err := ProjectSimulation(s, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	d := view.Data.(SimulationDecisionData)
	d.Countries[0].Holders[0].Control = .9
	d.Countries[1].AutonomousExperimentAvailable[0] = true
	d.Countries[1].AutonomousExperimentPersons[1] = 9000
	d.Countries[1].AutonomousExperimentFollowers[1] = true
	d.Reports[0] = 999
	d.Own.Assets[0][0] = 999
	if !reflect.DeepEqual(before, s) {
		t.Fatal("mutable observation aliases actual private state")
	}
}

func TestBeliefKnownFactRoundTripRejectsChangedPublicOrOwnFacts(t *testing.T) {
	s, _ := beliefFixture(t)
	view, err := ProjectSimulation(s, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	if err = CheckSimulationBeliefKnownFacts(view, s); err != nil {
		t.Fatal(err)
	}
	if err = CheckSimulationBeliefKnownFacts(view, beliefHiddenChanges(s)); err != nil {
		t.Fatal("consistent alternative hidden state was rejected", err)
	}
	changed := s.Clone()
	changed.Countries[0].Holders[1].ProgramFunding[1] = .1
	if CheckSimulationBeliefKnownFacts(view, changed) == nil {
		t.Fatal("sample changed actor's private program history")
	}
	changed = s.Clone()
	changed.Countries[2].LastGDP++
	if CheckSimulationBeliefKnownFacts(view, changed) == nil {
		t.Fatal("sample changed public completed GDP")
	}
	forged := view
	forged.InformationKey = "forged"
	if CheckSimulationBeliefKnownFacts(forged, s) == nil {
		t.Fatal("unchecked forged information key")
	}
	forged = view
	forged.GlobalYear++
	if CheckSimulationBeliefKnownFacts(forged, s) == nil {
		t.Fatal("unchecked global clock")
	}
}

func TestBeliefProjectionRejectsIncompleteObservationInputs(t *testing.T) {
	s, _ := beliefFixture(t)
	if _, err := ProjectSimulation(s, 0, 1, ""); err == nil {
		t.Fatal("empty decision stage accepted")
	}
	if _, err := ProjectSimulation(s, 0, 99, "rights"); err == nil {
		t.Fatal("invalid observer accepted")
	}
	bad := s.Clone()
	bad.Reports[0][1] = nil
	if _, err := ProjectSimulation(bad, 0, 1, "rights"); err == nil {
		t.Fatal("missing prepared observer reports silently manufactured")
	}
	bad = s.Clone()
	bad.LastAutonomousInvested[1] = nil
	if _, err := ProjectSimulation(bad, 0, 1, "rights"); err == nil {
		t.Fatal("public experiment availability silently manufactured")
	}
	bad = s.Clone()
	bad.LastAutonomousPersons[1] = nil
	if _, err := ProjectSimulation(bad, 0, 1, "rights"); err == nil {
		t.Fatal("public experiment performer silently inferred from current head")
	}
}

func TestBeliefPredecessorExperimentRemainsPublicButNotSuccessorPrivate(t *testing.T) {
	s, _ := beliefFixture(t)
	oldPerson := s.Countries[0].Holders[1].Person
	s.LastAutonomousFollowers[0][1] = true
	s.LastAutonomousReturns[0][1] = 99999
	current := &s.Countries[0].Holders[1]
	current.Person = 9001
	current.LastFollowed = false
	current.LastReturn = 0
	current.LastInvested = 0
	current.OwnInvestment = [3]float64{}
	s.Follows[0][1] = false
	// The observation model already supplied a noisy report about the old
	// performer. The projection must not replace it by the old true return.
	s.Reports[0][1][1] = .1234
	s.PreparedObserverPersons[0][1] = current.Person
	view, err := ProjectSimulation(s, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	d := view.Data.(SimulationDecisionData)
	p := d.Countries[0]
	if d.OwnAutonomousReturn != 0 || d.OwnAutonomousInvested != 0 || d.Own.LastReturn != 0 || d.Reports[1] != .1234 {
		t.Fatal("successor inherited predecessor's private experimental experience")
	}
	if len(p.AutonomousExperimentPersons) != len(p.Holders) || len(p.AutonomousExperimentFollowers) != len(p.Holders) {
		t.Fatal("public historical performer/category metadata missing")
	}
	if !p.AutonomousExperimentAvailable[1] || p.AutonomousExperimentPersons[1] != oldPerson || !p.AutonomousExperimentFollowers[1] || p.Holders[1].Person != 9001 || p.Holders[1].LastFollowed {
		t.Fatal("purge erased or misattributed the publicly performed old experiment")
	}
	changed := s.Clone()
	changed.LastAutonomousReturns[0][1] = -98765
	again, err := ProjectSimulation(changed, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	if again.InformationKey != view.InformationKey || !reflect.DeepEqual(again.Data, view.Data) {
		t.Fatal("successor's information key leaked old performer's true return with reports fixed")
	}
	other, err := ProjectSimulation(s, 0, 0, "rights")
	if err != nil {
		t.Fatal(err)
	}
	public := other.Data.(SimulationDecisionData).Countries[0]
	if !public.AutonomousExperimentAvailable[1] || public.AutonomousExperimentPersons[1] != oldPerson || !public.AutonomousExperimentFollowers[1] {
		t.Fatal("other observers lost the completed public experiment")
	}
	changed = s.Clone()
	changed.LastAutonomousFollowers[0][1] = false
	again, err = ProjectSimulation(changed, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	if again.InformationKey == view.InformationKey {
		t.Fatal("public experimental category still taken from current head instead of historical record")
	}
}

func TestBeliefExperimentMetadataInitializedAndCloned(t *testing.T) {
	template, m := beliefFixture(t)
	rules := [3]Institution{template.Countries[0].Rule, template.Countries[1].Rule, template.Countries[2].Rule}
	s, err := InitializeSimulation(template.Economy, [3]int{4, 4, 4}, rules, &m, RandomAddress{Namespace: "belief-test/metadata", World: m.WorldID})
	if err != nil {
		t.Fatal(err)
	}
	for c, p := range s.Countries {
		for i, h := range p.Holders {
			if s.LastAutonomousPersons[c][i] != h.Person || s.LastAutonomousFollowers[c][i] || s.PreparedObserverPersons[c][i] != h.Person {
				t.Fatal("initial experiment/private packet metadata does not identify the initial head")
			}
		}
	}
	clone := s.Clone()
	clone.LastAutonomousPersons[0][0] = 9000
	clone.LastAutonomousFollowers[1][1] = true
	clone.PreparedObserverPersons[2][1] = 9001
	if s.LastAutonomousPersons[0][0] == 9000 || s.LastAutonomousFollowers[1][1] || s.PreparedObserverPersons[2][1] == 9001 {
		t.Fatal("experiment/private packet history aliases cloned state")
	}
	var empty SimulationState
	empty.LastAutonomousPersons[0] = []uint64{}
	empty.LastAutonomousFollowers[0] = []bool{}
	empty.PreparedObserverPersons[0] = []uint64{}
	if !reflect.DeepEqual(empty, empty.Clone()) {
		t.Fatal("experiment metadata clone changes nil/empty information shape")
	}
}

func TestBeliefRejectsStalePrivatePacketAfterHeadReplacement(t *testing.T) {
	s, _ := beliefFixture(t)
	oldPerson := s.Countries[0].Holders[1].Person
	s.Countries[0].Holders[1].Person = 9001
	if s.PreparedObserverPersons[0][1] != oldPerson {
		t.Fatal("fixture did not retain predecessor's prepared reports/advice packet")
	}
	// Shapes are valid and old private reports/Follows remain present. An
	// identity check, rather than a shape check or silent reset, is required.
	if _, err := ProjectSimulation(s, 0, 1, "continuation"); !errors.Is(err, ErrStaleSimulationPrivatePacket) {
		t.Fatalf("successor received a predecessor packet instead of an explicit stale-private-packet error: %v", err)
	}
	s.PreparedObserverPersons[0][1] = 9001
	s.Follows[0][1] = false
	s.Reports[0][1] = []float64{.3, .7, .4, .5, 0}
	s.ObservedAdvantage[0][1] = .2
	if _, err := ProjectSimulation(s, 0, 1, "continuation"); err != nil {
		t.Fatal("fresh correctly owned prepared packet was rejected", err)
	}
}

func TestBeliefProductionSamplerRejectsUncalibratedPriorReset(t *testing.T) {
	s, m := beliefFixture(t)
	view, err := ProjectSimulation(s, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	draws := plannerDraws(871, "belief-test", -1, view.InformationKey, 0, view.GlobalYear)
	if _, err = SampleSimulationBelief(view, draws, &m); !errors.Is(err, ErrSimulationPosteriorUncalibrated) {
		t.Fatalf("production silently manufactured a hidden-history posterior: %v", err)
	}
	status := SimulationPosteriorStatus()
	if status.PosteriorCalibrated || status.Method == "" || len(status.RequiredEvidence) == 0 {
		t.Fatal("missing explicit unclosed posterior gate")
	}
	raw, err := json.Marshal(status)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(raw), "\"posterior_calibrated\":false") {
		t.Fatal("receipt omits false calibration flag")
	}
}
