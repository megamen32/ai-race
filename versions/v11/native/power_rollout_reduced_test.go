package main

import "testing"

func TestReducedPowerProposerShortlistAndFittedVotes(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	o.Phase = "amendment"
	for _, r := range []int{0, 4, 8, 12} {
		rule := s.Countries[0].Rule
		rule.Power.R = .67
		rule.Power.Te = r
		o.Rules = append(o.Rules, rule)
	}
	o.rolloutTopN = 2
	o.rolloutOwnOnly = true
	rolled := map[int]bool{}
	fittedVoters := map[int]bool{}
	o.Value = func(_ PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if a.Kind == "retain" {
			return 100, nil
		}
		if c.Actor != 0 {
			fittedVoters[c.Actor] = true
		}
		return 100 + float64(a.NewRule.Power.Te), nil
	}
	o.rolloutValue = func(_ SimulationState, _ []float64, _ PlannerObservation, a PowerMove, c PowerValueContext, _ *rolloutDecisionCache) (float64, error) {
		if c.Actor != 0 {
			t.Fatalf("nonproposer vote rolled: %d", c.Actor)
		}
		if a.Kind == "retain" {
			return 0, nil
		}
		rolled[a.NewRule.Power.Te] = true
		if a.NewRule.Power.Te == 8 {
			return 2, nil
		}
		if a.NewRule.Power.Te == 12 {
			return 1, nil
		}
		return 1000, nil // unselected alternatives would win if admitted
	}
	a, r, e := ChoosePowerMove(s, m, o)
	if e != nil || !r.Accepted || a.NewRule.Power.Te != 8 {
		t.Fatalf("shortlist/private gain did not govern choice: %+v %v", a, e)
	}
	if len(rolled) != 2 || !rolled[8] || !rolled[12] || len(fittedVoters) != 3 || a.Baseline[0] != 100 || a.Proposed[0] != 108 {
		t.Fatalf("wrong rolled candidates or votes: %v %v", rolled, fittedVoters)
	}
}

func TestReducedPowerSelectorOwnOnlyKeepsFittedVotes(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	m.Parameters["leader_choice_temperature"] = 0
	o.rolloutTopN = 2
	o.rolloutOwnOnly = true
	o.Value = func(_ PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		return float64(a.Target), nil
	}
	o.rolloutValue = func(_ SimulationState, _ []float64, _ PlannerObservation, _ PowerMove, c PowerValueContext, _ *rolloutDecisionCache) (float64, error) {
		t.Fatalf("selector vote rolled: %d", c.Actor)
		return 0, nil
	}
	a, r, e := powerSelectLeader(s, m, o, "election", false)
	if e != nil || a.Target != 3 || r.CandidateCount != 4 {
		t.Fatalf("collective fitted choice changed: %+v %+v %v", a, r, e)
	}
}

func TestReducedPowerSelectorShortlistKeepsIncumbentBaseline(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	m.Parameters["leader_choice_temperature"] = 0
	o.rolloutTopN = 2
	o.Value = func(_ PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		return float64(a.Target), nil
	}
	rolled := map[int]bool{}
	o.rolloutValue = func(_ SimulationState, _ []float64, _ PlannerObservation, a PowerMove, c PowerValueContext, _ *rolloutDecisionCache) (float64, error) {
		rolled[a.Target] = true
		if a.Target == 0 {
			return 10, nil
		}
		if a.Target == 1 {
			return 100, nil
		}
		return 0, nil
	}
	a, r, e := powerSelectLeader(s, m, o, "election", false)
	if e != nil || a.Target != 0 || len(rolled) != 3 || !rolled[0] || !rolled[2] || !rolled[3] || r.CandidateCount != 3 {
		t.Fatalf("incumbent baseline or shortlist lost: target %d rolled %v receipt %+v err %v", a.Target, rolled, r, e)
	}
}

func TestPowerTopIndicesTieOrder(t *testing.T) {
	scores := []float64{2, 2, 1, 3}
	chosen := powerTopIndices([]int{0, 1, 2, 3}, scores, 2, func(i, j int) bool { return i > j })
	if len(chosen) != 2 || !chosen[3] || !chosen[1] {
		t.Fatalf("wrong top tie order: %v", chosen)
	}
}

func TestReducedPowerTopOneRetainsFittedBaseline(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	o.Phase = "amendment"
	rule := s.Countries[0].Rule
	rule.Power.Te = 12
	o.Rules = []Institution{rule}
	o.rolloutTopN = 1
	o.rolloutOwnOnly = true
	o.Value = func(_ PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) { return 0, nil }
	o.rolloutValue = func(_ SimulationState, _ []float64, _ PlannerObservation, a PowerMove, c PowerValueContext, _ *rolloutDecisionCache) (float64, error) {
		t.Fatal("rolled an excluded proposal or unnecessary retain comparator")
		return 0, nil
	}
	a, r, e := ChoosePowerMove(s, m, o)
	if e != nil || r.Accepted || a.Kind != "retain" {
		t.Fatalf("fitted baseline lost: %+v %v", a, e)
	}
}

func TestReducedPowerTopOneScreensFittedConsent(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	o.Phase = "amendment"
	o.rolloutOwnOnly = true
	o.rolloutTopN = 1
	for _, term := range []int{8, 12} {
		rule := s.Countries[0].Rule
		rule.Power.Te = term
		o.Rules = append(o.Rules, rule)
	}
	o.Value = func(_ PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if a.Kind == "retain" {
			return 0, nil
		}
		if a.NewRule.Power.Te == 12 && c.Actor != 0 {
			return -10, nil
		}
		return float64(a.NewRule.Power.Te), nil
	}
	o.rolloutValue = func(_ SimulationState, _ []float64, _ PlannerObservation, a PowerMove, c PowerValueContext, _ *rolloutDecisionCache) (float64, error) {
		if a.Kind == "retain" {
			return 0, nil
		}
		if c.Actor != 0 || a.NewRule.Power.Te != 8 {
			t.Fatalf("rolled nonconsenting or nonproposer candidate: %+v %+v", a, c)
		}
		return 1, nil
	}
	a, r, e := ChoosePowerMove(s, m, o)
	if e != nil || !r.Accepted || a.NewRule.Power.Te != 8 || a.Proposed[0] != 8 {
		t.Fatalf("fitted consent/choice lost: %+v %v", a, e)
	}
}

func TestReducedPowerTopOneSelectorKeepsBestFittedIncumbent(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	o.rolloutTopN = 1
	m.Parameters["leader_choice_temperature"] = 0
	o.Value = func(_ PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if a.Target == 0 {
			return 1, nil
		}
		return 0, nil
	}
	o.rolloutValue = func(_ SimulationState, _ []float64, _ PlannerObservation, a PowerMove, c PowerValueContext, _ *rolloutDecisionCache) (float64, error) {
		if a.Target != 0 {
			t.Fatal("rolled alternative outside fitted top one")
		}
		return 0, nil
	}
	a, r, e := powerSelectLeader(s, m, o, "election", false)
	if e != nil || a.Target != 0 || r.CandidateCount != 1 {
		t.Fatalf("fitted incumbent lost: %+v %+v %v", a, r, e)
	}
}

func TestReducedPowerEmergencyTopOneUsesFittedRank(t *testing.T) {
	for _, tc := range []struct {
		n                    int
		fitCapture, wantRoll bool
	}{
		{1, false, false}, {1, true, true}, {2, false, true}, {0, false, true},
	} {
		s, m, o := powerTestFixture(t, 4, .25)
		p := &s.Countries[0]
		p.Rule.Power.Se = .3
		p.Rule.Power.Tau = 4
		p.EmergencyRemaining = 1
		o.rolloutTopN = tc.n
		o.rolloutOwnOnly = true
		rolled := map[string]bool{}
		o.Value = func(_ PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
			if tc.fitCapture && a.Kind == "emergency_capture" {
				return 1, nil
			}
			return 0, nil
		}
		o.rolloutValue = func(_ SimulationState, _ []float64, _ PlannerObservation, a PowerMove, c PowerValueContext, _ *rolloutDecisionCache) (float64, error) {
			if c.AgendaStage == "emergency_expiry" {
				rolled[a.Kind] = true
				if a.Kind == "emergency_capture" {
					return 1, nil
				}
			}
			return 0, nil
		}
		_, r, e := RunPowerPhase(s, m, o)
		if e != nil || len(r.Moves) == 0 || (r.Moves[0].Kind == "emergency_capture") != tc.wantRoll ||
			(tc.wantRoll && (!rolled["emergency_return"] || !rolled["emergency_capture"])) ||
			(!tc.wantRoll && len(rolled) != 0) {
			t.Fatalf("emergency top%d fitted capture %v rolled %v receipt %+v err %v", tc.n, tc.fitCapture, rolled, r, e)
		}
	}
}
