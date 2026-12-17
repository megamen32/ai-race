package main

import (
	"encoding/json"
	"testing"
)

func TestPublicHistoryRetainsDisclosedStatesWithoutDuplicatingPrivatePackets(t *testing.T) {
	s, m, o := annualFixture(t)
	r, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	history := r.Next.history[0].forObserver(s.Countries[0].Holders[0].ID, s.Countries[0].Holders[0].Person)
	public := historyEvents(history.public)
	private := historyEvents(history.private)
	if len(public) < 5 || public[0].Stage != "signals_public" || public[4].Stage != "execution_public" {
		t.Fatal("public history lost the disclosed physical and ownership states")
	}
	var fields map[string]json.RawMessage
	if err := json.Unmarshal([]byte(public[0].Payload), &fields); err != nil {
		t.Fatal(err)
	}
	if len(fields) != 3 || fields["Economy"] == nil || fields["Countries"] == nil || fields["CourseChanged"] == nil {
		t.Fatal("public observation contains missing or extraneous information")
	}
	var packet map[string]json.RawMessage
	if err := json.Unmarshal([]byte(private[0].Payload), &packet); err != nil {
		t.Fatal(err)
	}
	if packet["Own"] == nil || packet["PublicDigest"] == nil || packet["Countries"] != nil {
		t.Fatal("private packet lost its own data, or duplicated the shared public data")
	}
}
