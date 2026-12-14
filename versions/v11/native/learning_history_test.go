package main

import "testing"

func TestLearningHistoryRetainsTheReportActuallyUsedForTrust(t *testing.T) {
	s, m, o := annualFixture(t)
	m.Parameters["imitation_eta"] = .2
	m.Parameters["revision_nu"] = .01
	step, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	next, err := PrepareSimulationYear(step.Next, m, o.Address)
	if err != nil {
		t.Fatal(err)
	}
	view, err := ProjectSimulation(next, 0, 0, "rights")
	if err != nil {
		t.Fatal(err)
	}
	packets, err := ObservedLearningHistory(view)
	if err != nil {
		t.Fatal(err)
	}
	if len(packets) != 1 {
		t.Fatalf("stage-eight observed learning report was lost: %d", len(packets))
	}
	packet := packets[0].Packet
	if packets[0].Year != 0 || packet.TrustBefore != step.Prepared.Countries[0].Holders[0].Trust ||
		packet.TrustAfter != step.Next.Countries[0].Holders[0].Trust || packet.Owner != s.Countries[0].Holders[0].ID ||
		packet.Person != s.Countries[0].Holders[0].Person || packet.OwnInvested != step.Investment.Countries[0].AutonomousInvested[0] {
		t.Fatal("retained learning packet is not the actor's actual observed update")
	}
	if _, err = ObservedSimulationHistory(view); err != nil {
		t.Fatal("learning packet broke causal observation reconstruction", err)
	}
	packets[0].Packet.Reports[0] = 987
	again, err := ObservedLearningHistory(view)
	if err != nil || again[0].Packet.Reports[0] == 987 {
		t.Fatal("decoded report alias changed private history", err)
	}
	replacement := step.Next.Clone()
	replacement.Countries[0].Holders[0].Person += 100000
	replacement, err = PrepareSimulationYear(replacement, m, o.Address)
	if err != nil {
		t.Fatal(err)
	}
	view, err = ProjectSimulation(replacement, 0, 0, "rights")
	if err != nil {
		t.Fatal(err)
	}
	inherited, err := ObservedLearningHistory(view)
	if err != nil || len(inherited) != 0 {
		t.Fatal("replacement inherited a predecessor's private learning observations", err)
	}
}
