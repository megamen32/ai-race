package main

import (
	"encoding/json"
	"reflect"
	"testing"
)

func historyObservationFixture(t *testing.T) (SimulationState, PlannerObservation) {
	t.Helper()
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
	return next, view
}

func TestObservedHistoryReconstructsOnlyCausalOwnPackets(t *testing.T) {
	_, view := historyObservationFixture(t)
	frames, err := ObservedSimulationHistory(view)
	if err != nil {
		t.Fatal(err)
	}
	if len(frames) != 2 {
		t.Fatalf("got %d packets, want signals and execution", len(frames))
	}
	for i, frame := range frames {
		data, err := simulationObservationData(frame.Observation)
		if err != nil {
			t.Fatal(err)
		}
		if frame.Observation.GlobalYear != 0 || data.Stage != []string{"signals", "execution"}[i] {
			t.Fatal("an observation was moved to a later decision or year")
		}
		if data.Country != 0 || data.Actor != 1 || data.Own.ID != 2 || data.Own.Person != 2 {
			t.Fatal("reconstructed another observer's private packet")
		}
		if data.HistoryPrefix.Public != frame.PublicDigest || data.HistoryPrefix.Private == frame.PacketDigest {
			t.Fatal("packet was counted in its own preceding conditioning history")
		}
		for _, event := range data.PublicHistory() {
			if event.Stage == "power_amendment" || event.Stage == "power_ordinary" {
				t.Fatal("a past signal received later action-selection evidence")
			}
		}
	}
	first := frames[0].Observation.Data.(SimulationDecisionData)
	first.Reports[0] = 123456
	first.Countries[0].Holders[0].Control = 123456
	again, err := ObservedSimulationHistory(view)
	if err != nil || reflect.DeepEqual(again[0].Observation.Data, first) {
		t.Fatal("decoded observations alias a saved public or private prefix", err)
	}
}

func TestObservedHistoryRejectsBrokenHashesAndMissingPublicLinks(t *testing.T) {
	s, _ := historyObservationFixture(t)
	h := s.Countries[0].Holders[1]
	identity := observerIdentity{Owner: h.ID, Person: h.Person}
	for _, kind := range []string{"public_hash", "private_hash", "public_link"} {
		t.Run(kind, func(t *testing.T) {
			bad := s.Clone()
			bad.history[0].private = make(map[observerIdentity]*historyNode)
			for k, n := range s.history[0].private {
				bad.history[0].private[k] = n
			}
			if kind == "public_hash" {
				node := *bad.history[0].public
				node.event.Payload = "{}"
				bad.history[0].public = &node
			} else {
				node := *bad.history[0].private[identity]
				if kind == "private_hash" {
					node.event.Payload = "{}"
					bad.history[0].private[identity] = &node
				} else {
					var packet PrivateSimulationObservation
					if err := json.Unmarshal([]byte(node.event.Payload), &packet); err != nil {
						t.Fatal(err)
					}
					packet.PublicDigest = "absent-snapshot"
					bad.history[0].private[identity], _ = appendHistory(node.previous, node.event.Year, node.event.Stage, packet)
				}
			}
			v, err := ProjectSimulation(bad, 0, 1, "rights")
			if err != nil {
				t.Fatal(err)
			}
			if _, err = ObservedSimulationHistory(v); err == nil {
				t.Fatal("accepted corrupted or causally unbound history")
			}
		})
	}
}

func TestObservedHistoryDoesNotGiveTheSuccessorPrivatePackets(t *testing.T) {
	s, view := historyObservationFixture(t)
	s.Countries[0].Holders[1].Person += 1000
	s.PreparedObserverPersons[0][1] = s.Countries[0].Holders[1].Person
	successor, err := ProjectSimulation(s, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	frames, err := ObservedSimulationHistory(successor)
	if err != nil || len(frames) != 0 {
		t.Fatal("successor inherited private packets", err)
	}
	if !reflect.DeepEqual(view.Data.(SimulationDecisionData).PublicHistory(), successor.Data.(SimulationDecisionData).PublicHistory()) {
		t.Fatal("successor lost public institutional and economic history")
	}
}
