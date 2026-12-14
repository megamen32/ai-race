package main

import "testing"

func TestTrainingConfigurationPreservesFixedRivals(t *testing.T) {
	s, _, _ := powerTestFixture(t, 4, .25)
	focal := s.Countries[0].Rule
	rival := focal
	rival.Power.R = .51
	rival.Power.Te = 4
	rival.Power.Purge = false
	widths := [3]int{20, 4, 4}
	rules := [3]Institution{focal, rival, rival}
	w, r, err := trainingConfiguration(20, focal, &widths, &rules)
	if err != nil || w != widths || r != rules {
		t.Fatalf("focal training changed its rivals: %v", err)
	}
	oldW, oldR, err := trainingConfiguration(20, focal, nil, nil)
	if err != nil || oldW != [3]int{20, 20, 20} || oldR != [3]Institution{focal, focal, focal} {
		t.Fatal("recorded homogeneous bootstrap no longer replays")
	}
	if _, _, err := trainingConfiguration(4, focal, &widths, &rules); err == nil {
		t.Fatal("mismatched focal label accepted")
	}
	if _, _, err := trainingConfiguration(20, focal, &widths, nil); err == nil {
		t.Fatal("missing rival institutions filled silently")
	}
}
