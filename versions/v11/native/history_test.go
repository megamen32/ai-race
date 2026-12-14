package main

import (
	"encoding/json"
	"reflect"
	"testing"
)

func TestAnnualHistoryDisclosesOnlyCommittedActionsAtTheirStage(t *testing.T) {
	s, m, o := annualFixture(t)
	observed := map[string][]HistoryEvent{}
	o.Provider.Investment = func(v PlannerObservation, a InvestmentAction, c AnnualInvestmentValueContext) (float64, error) {
		d := annualAssertValueView(t, v, c.Country, c.Actor, s.Year, c.Stage)
		if c.Country == 0 && c.Actor == s.Countries[0].Leader {
			key := c.Stage
			public := d.PublicHistory()
			if previous, ok := observed[key]; ok && !reflect.DeepEqual(previous, public) {
				t.Fatalf("solver candidates changed the actual %s prefix", key)
			}
			observed[key] = public
		}
		if c.Stage == "rights" {
			return a.Autonomy[c.Actor], nil
		}
		if c.Stage == "autonomy" {
			return a.OwnMove[c.Actor], nil
		}
		return 0, nil
	}
	o.Provider.Power = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		d := annualAssertValueView(t, v, c.Country, c.Actor, s.Year, "power")
		if c.Country == 0 && c.Actor == s.Countries[0].Leader {
			events := d.PublicHistory()
			if len(events) < 5 || len(events) > 6 {
				t.Fatal("power callback saw events outside its phase")
			}
			observed["power"] = events
		}
		return 0, nil
	}
	r, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	for stage, want := range map[string][]string{
		"rights":   {"signals_public"},
		"autonomy": {"signals_public", "rights"},
		"proposal": {"signals_public", "rights", "autonomous_commitments"},
		"power":    {"signals_public", "rights", "autonomous_commitments", "proposal", "execution_public", "power_amendment"},
	} {
		events, ok := observed[stage]
		if !ok || len(events) != len(want) {
			t.Fatalf("%s saw %d public events, want %v", stage, len(events), want)
		}
		for i, event := range events {
			if event.Stage != want[i] || event.Year != s.Year {
				t.Fatalf("%s saw prematurely disclosed or mislabelled event %+v", stage, event)
			}
		}
	}
	var got InvestmentAction
	if err := json.Unmarshal([]byte(observed["power"][3].Payload), &got); err != nil {
		t.Fatal(err)
	}
	want := investmentDecisionVisible(r.InvestmentActions[0], s.Countries[0], -1, "proposal")
	if !reflect.DeepEqual(got, want) {
		t.Fatal("committed proposal evidence differs from its public execution projection")
	}
}

func TestAnnualHistoryIsDetachedAndBoundToTheObserverAndKey(t *testing.T) {
	s, m, o := annualFixture(t)
	r, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	next, err := PrepareSimulationYear(r.Next, m, o.Address)
	if err != nil {
		t.Fatal(err)
	}
	view, err := ProjectSimulation(next, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	data := view.Data.(SimulationDecisionData)
	events := data.PrivateHistory()
	if len(events) == 0 {
		t.Fatal("continuing person lost their completed private observations")
	}
	var opening PrivateSimulationObservation
	if err := json.Unmarshal([]byte(events[0].Payload), &opening); err != nil {
		t.Fatal(err)
	}
	owner := next.Countries[0].Holders[1]
	if opening.Own.ID != owner.ID || opening.Own.Person != owner.Person {
		t.Fatal("private history belongs to another person or owner")
	}
	events[0].Payload = "modified"
	if data.PrivateHistory()[0].Payload == "modified" {
		t.Fatal("exported history aliases the actual prefix")
	}
	withoutHistory := next.Clone()
	withoutHistory.history = [3]countryHistory{}
	other, err := ProjectSimulation(withoutHistory, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	if view.InformationKey == other.InformationKey || CheckSimulationBeliefKnownFacts(view, withoutHistory) == nil {
		t.Fatal("information key and exact known-fact check ignored prior history")
	}
	if err = CheckSimulationBeliefKnownFacts(view, next.Clone()); err != nil {
		t.Fatal(err)
	}
	replacement := next.Clone()
	replacement.Countries[0].Holders[1].Person += 1000
	replacement.PreparedObserverPersons[0][1] = replacement.Countries[0].Holders[1].Person
	other, err = ProjectSimulation(replacement, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	successor := other.Data.(SimulationDecisionData)
	if len(successor.PrivateHistory()) != 0 || !reflect.DeepEqual(successor.PublicHistory(), data.PublicHistory()) {
		t.Fatal("replacement inherited private history or lost public facts")
	}
}
