package main

import (
	"math"
	"reflect"
	"testing"
)

func powerTestFixture(t *testing.T, width int, leaderShare float64) (SimulationState, *SimulationModel, PowerPhaseOptions) {
	t.Helper()
	params := map[string]float64{"trust_mean": .5, "trust_concentration": 2, "loyalty_trust_correlation": 0, "contest_m": 2, "purge_cost": .01, "purge_competence_loss": .1, "leader_choice_temperature": .1}
	m := &SimulationModel{Parameters: params, Normalization: FrozenUtilityNormalization(), WorldID: "power-test", Years: 60, MechanismMask: 63, OffTrust: 1}
	m.Economy.N = 3
	var s SimulationState
	for c := 0; c < 3; c++ {
		p, e := InitializePoliticalCountry(width, leaderShare, 0, params, RandomAddress{Namespace: "component-test", World: "power-test", Country: c, Event: "initial"}, [3]float64{100, 20, 30})
		if e != nil {
			t.Fatal(e)
		}
		p.LastGDP = 1000
		p.Rule.Power.Purge = true
		s.Countries[c] = p
		s.Economy.Stocks[c][EconK] = 100
		s.Economy.Stocks[c][EconH] = 20
		s.Economy.Stocks[c][EconE] = 30
	}
	opts := PowerPhaseOptions{Country: 0, ProjectBudget: 100, AvailableCash: make([]float64, width+1), DrawNamespace: "component-actual",
		Draw: func(event string, actor uint64, index uint64) float64 { return .123456789 },
		Project: func(state SimulationState, country, actor int) (PlannerObservation, error) {
			p := state.Countries[country]
			reports := make([]float64, len(p.Holders))
			v, e := BuildDecisionView(p, actor, reports, 0)
			return PlannerObservation{InformationKey: v.InformationKey, GlobalYear: state.Year, Data: v}, e
		},
		Value: func(view PlannerObservation, move PowerMove, ctx PowerValueContext) (float64, error) { return 0, nil },
	}
	for i := 0; i < width; i++ {
		opts.AvailableCash[i] = 100
	}
	return s, m, opts
}

func powerTestSupport(s SimulationState, country int) PowerMove {
	n := len(s.Countries[country].Holders)
	members := make([]bool, n)
	base := make([]float64, n)
	proposed := make([]float64, n)
	for i, h := range s.Countries[country].Holders {
		members[i] = h.Political && h.Control > 0
		proposed[i] = 1
	}
	return PowerMove{Kind: "amend", Proposer: s.Countries[country].Leader, Members: members, Baseline: base, Proposed: proposed, NewRule: s.Countries[country].Rule}
}

func TestPowerEffectiveProjectQuorumHasNoOwnershipEffect(t *testing.T) {
	s, _, _ := powerTestFixture(t, 4, .25)
	p := s.Countries[0]
	p.Rule.Power.Se = .3
	p.Rule.Power.Tau = 4
	if EffectiveProjectSupport(p) != p.Rule.Power.S {
		t.Fatal("ordinary support changed")
	}
	before := p.Clone()
	p.EmergencyRemaining = 2
	if EffectiveProjectSupport(p) != .3 {
		t.Fatal("temporary E did not lower project support")
	}
	p.EmergencyRemaining = 0
	p.EmergencyCaptured = true
	if EffectiveProjectSupport(p) != .3 {
		t.Fatal("captured E did not retain lowered support")
	}
	for i := range p.Holders {
		if p.Holders[i] != before.Holders[i] {
			t.Fatal("authority helper changed resource ownership")
		}
	}
}

func TestPowerAmendmentUsesCurrentQuorumAndIndividualAcceptance(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	s.Countries[0].Rule.Rights.QA = .8
	a := powerTestSupport(s, 0)
	a.NewRule.Rights.QA = .51
	a.Members[3] = false
	if _, r, e := ApplyPowerMove(s, a, m, o); e != nil || r.Accepted {
		t.Fatalf("proposed lower quorum bypassed current .8: %+v %v", r, e)
	}
	a.Members[3] = true
	a.Proposed[2] = -1
	if _, r, e := ApplyPowerMove(s, a, m, o); e != nil || r.Accepted {
		t.Fatalf("aggregate gains substituted for personal acceptance: %+v %v", r, e)
	}
}

func TestPowerProtectedVetoWinsEqualityEvenForCapturedLeader(t *testing.T) {
	s, m, o := powerTestFixture(t, 2, .67)
	p := &s.Countries[0]
	p.Rule.Rights = RightsRuleSpec{AMin: .25, QA: .67, Blocker: "opposition_quorum"}
	p.Rule.Power.Se = .3
	p.Rule.Power.Tau = 4
	p.EmergencyCaptured = true
	for i := range p.Holders {
		p.Holders[i].Autonomy = .25
	}
	a := powerTestSupport(s, 0)
	a.NewRule.Rights.AMin = 0
	a.Members[1] = false
	a.Proposed[1] = -1
	next, r, e := ApplyPowerMove(s, a, m, o)
	if e != nil || r.Accepted || r.Coalition.Reason != "protected_veto" {
		t.Fatalf("captured incumbent bypassed .33 protected dissent: %+v %v", r, e)
	}
	if !reflect.DeepEqual(next, s) {
		t.Fatal("failed protected amendment changed state")
	}
}

func TestPowerElectionCanReelectWithoutResettingPerson(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	p := &s.Countries[0]
	p.Rule.Power.Te = 4
	p.Tenure = 3
	p.Fear = .7
	p.Holders[p.Leader].OwnInvestment = [3]float64{2, 3, 4}
	before := p.Holders[p.Leader]
	next, r, e := ApplyPowerMove(s, PowerMove{Kind: "election", Proposer: p.Leader, Target: p.Leader}, m, o)
	if e != nil || !r.Accepted || r.LeaderChanged {
		t.Fatalf("reelection rejected or treated as replacement: %+v %v", r, e)
	}
	if next.Countries[0].Tenure != 3 || next.Countries[0].Fear != .7 || next.Countries[0].Holders[p.Leader] != before {
		t.Fatal("reelection reset persistent person, trust, tenure or attachment")
	}
}

func TestPowerReplacementPreservesPersonsAndResetsOfficeMemory(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	p := &s.Countries[0]
	p.Rule.Power.Te = 4
	p.Tenure = 3
	p.Fear = .7
	p.EmergencyRemaining = 2
	p.Rule.Power.Se = .3
	p.Rule.Power.Tau = 4
	p.Holders[1].OwnInvestment = [3]float64{2, 3, 4}
	old := p.Holders[1]
	next, r, e := ApplyPowerMove(s, PowerMove{Kind: "election", Proposer: p.Leader, Target: 1}, m, o)
	if e != nil || !r.Accepted || !r.LeaderChanged {
		t.Fatalf("scheduled replacement failed: %+v %v", r, e)
	}
	p = &next.Countries[0]
	if p.Leader != 1 || p.Tenure != 0 || p.Fear != 0 || p.EmergencyRemaining != 0 || p.Holders[1].Person != old.Person || p.Holders[1].Trust != old.Trust || p.Holders[1].OwnInvestment != ([3]float64{}) {
		t.Fatal("office replacement changed a latent person or retained office-only memory")
	}
}

func TestPowerRecallRequiresActualCurrentPermission(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	a := powerTestSupport(s, 0)
	a.Kind = "recall"
	a.NewRule = Institution{}
	a.Proposer = 1
	a.Target = 1
	a.Members[0] = false
	s.Countries[0].Rule.Power.R = 0
	if _, r, e := ApplyPowerMove(s, a, m, o); e != nil || r.Accepted {
		t.Fatalf("recall bypassed r=0: %+v %v", r, e)
	}
	s.Countries[0].Rule.Power.R = .51
	s.Countries[0].Rule.Power.Se = .3
	s.Countries[0].Rule.Power.Tau = 4
	s.Countries[0].EmergencyCaptured = true
	if _, r, e := ApplyPowerMove(s, a, m, o); e != nil || r.Accepted {
		t.Fatalf("ordinary recall bypassed captured authority: %+v %v", r, e)
	}
}

func TestPowerPurgePermissionFundingAndConservedOwnership(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	a := PowerMove{Kind: "purge", Proposer: 0, Target: 1}
	s.Countries[0].Rule.Power.Purge = false
	if _, r, e := ApplyPowerMove(s, a, m, o); e != nil || r.Accepted {
		t.Fatalf("purge invented permission: %+v %v", r, e)
	}
	s.Countries[0].Rule.Power.Purge = true
	o.AvailableCash[1] = 0
	if _, r, e := ApplyPowerMove(s, a, m, o); e != nil || r.Accepted || r.Reason != "unfunded_cost" {
		t.Fatalf("purge borrowed from future income: %+v %v", r, e)
	}
	o.AvailableCash[1] = 100
	o.Draw = func(event string, actor uint64, index uint64) float64 { return .01 }
	before := s.Clone()
	next, r, e := ApplyPowerMove(s, a, m, o)
	if e != nil || !r.Accepted || !r.Success || len(r.ReplacedHeads) != 1 {
		t.Fatalf("legal funded purge failed: %+v %v", r, e)
	}
	if !reflect.DeepEqual(s, before) {
		t.Fatal("executor mutated the caller's state")
	}
	p := next.Countries[0]
	if math.Abs(p.Holders[0].Control-.375) > 1e-12 || math.Abs(p.Holders[1].Control-.125) > 1e-12 {
		t.Fatal("purge did not transfer exactly half target control")
	}
	if p.Holders[1].Person == before.Countries[0].Holders[1].Person {
		t.Fatal("purge reused the previous persistent head")
	}
	if e = p.ValidateAgainstPhysical([3]float64{100, 20, 30}); e != nil {
		t.Fatal(e)
	}
	if math.Abs(r.TotalCashCost-10) > 1e-12 || r.ControlResidual > 1e-12 || r.AssetResidual > 1e-12 {
		t.Fatalf("incorrect cost or conservation receipt: %+v", r)
	}
	for _, h := range p.Holders {
		if h.Competence < 0 || h.Competence > h.BaseCompetence {
			t.Fatal("purge competence exceeds its persistent base")
		}
	}
}

func TestPowerGrantUsesCurrentFundingWithoutChangingOwners(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	s.Countries[0].Rule.Power.Se = .3
	s.Countries[0].Rule.Power.Tau = 4
	a := powerTestSupport(s, 0)
	a.Kind = "emergency_grant"
	a.NewRule = Institution{}
	next, r, e := ApplyPowerMove(s, a, m, o)
	if e != nil || !r.Accepted || next.Countries[0].EmergencyRemaining != 4 {
		t.Fatalf("funded legal E grant failed: %+v %v", r, e)
	}
	if !reflect.DeepEqual(next.Countries[0].Holders, s.Countries[0].Holders) {
		t.Fatal("delegation transferred ownership instead of authority")
	}
	if math.Abs(r.TotalCashCost-2) > 1e-12 {
		t.Fatal("delegation is not .02 of the known current project budget")
	}
	for i, cost := range r.CashCosts {
		if cost > o.AvailableCash[i]+1e-12 {
			t.Fatal("grant spent an unavailable private balance")
		}
	}
}

func TestPowerReturnAndRefusalCannotSmuggleRightsAmendment(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	p := &s.Countries[0]
	p.Rule.Power.Se = .3
	p.Rule.Power.Tau = 4
	p.EmergencyRemaining = 1
	for _, kind := range []string{"emergency_return", "emergency_capture"} {
		bad := PowerMove{Kind: kind, Proposer: 0, NewRule: p.Rule}
		bad.NewRule.Rights.QA = .51
		if _, r, e := ApplyPowerMove(s, bad, m, o); e != nil || r.Accepted {
			t.Fatalf("%s smuggled a constitutional rewrite: %+v %v", kind, r, e)
		}
	}
}

func TestPowerCoupInheritsCapturedAuthorityAndTrust(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	p := &s.Countries[0]
	p.Rule.Power.Se = .3
	p.Rule.Power.Tau = 4
	p.EmergencyCaptured = true
	a := powerTestSupport(s, 0)
	a.Kind = "coup"
	a.NewRule = Institution{}
	a.Proposer = 1
	a.Target = 1
	a.Members[0] = false
	o.Draw = func(event string, actor uint64, index uint64) float64 { return .01 }
	person, trust := p.Holders[1].Person, p.Holders[1].Trust
	next, r, e := ApplyPowerMove(s, a, m, o)
	if e != nil || !r.Accepted || !r.Success || !next.Countries[0].EmergencyCaptured {
		t.Fatalf("successful coup automatically democratized captured authority: %+v %v", r, e)
	}
	if next.Countries[0].Holders[1].Person != person || next.Countries[0].Holders[1].Trust != trust {
		t.Fatal("coup rewrote a surviving person's latent beliefs")
	}
}

func TestPowerBindingAmendmentRestoresNominalRule(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	p := &s.Countries[0]
	p.Rule.Power.Se = .3
	p.Rule.Power.Tau = 4
	p.EmergencyCaptured = true
	a := powerTestSupport(s, 0)
	a.NewRule.Power.R = .67
	next, r, e := ApplyPowerMove(s, a, m, o)
	if e != nil || !r.Accepted || next.Countries[0].EmergencyCaptured {
		t.Fatalf("binding constitutional change failed to end capture: %+v %v", r, e)
	}
}

func TestPowerInnerCircleUsesPublicRuleNotHiddenLoyalty(t *testing.T) {
	s, _, _ := powerTestFixture(t, 4, .25)
	p := s.Countries[0]
	p.Rule.Power.Selector = "inner_circle"
	support := []float64{0, .1, .9, .8, 0}
	a, e := PowerSelectors(p, support)
	if e != nil {
		t.Fatal(e)
	}
	if !reflect.DeepEqual(a, []int{0, 2, 3}) {
		t.Fatalf("wrong minimal incumbent-containing public coalition: %v", a)
	}
	p.Holders[1].Loyalty = 1
	p.Holders[2].Loyalty = 0
	p.Holders[3].Loyalty = 0
	b, e := PowerSelectors(p, support)
	if e != nil || !reflect.DeepEqual(a, b) {
		t.Fatalf("selector saw hidden loyalty: %v %v", b, e)
	}
}

func TestPowerChooserQueriesEachActorsOwnInformation(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	proposed := s.Countries[0].Rule
	proposed.Power.R = .67
	o.Rules = []Institution{proposed}
	o.Phase = "amendment"
	seen := map[int]bool{}
	o.Value = func(view PlannerObservation, a PowerMove, ctx PowerValueContext) (float64, error) {
		v := view.Data.(DecisionView)
		if ctx.Actor != v.Actor || !ctx.FutureAmendments || len(a.Baseline) != 0 || len(a.Proposed) != 0 {
			t.Fatal("private utility callback received another actor's view, private value vector, or a frozen-amendment branch")
		}
		seen[v.Actor] = true
		if a.Kind == "amend" {
			if v.Actor == 3 {
				return -100, nil
			}
			return 1, nil
		}
		return 0, nil
	}
	a, r, e := ChoosePowerMove(s, m, o)
	if e != nil || !r.Accepted || a.Kind != "amend" || a.Proposer != 0 {
		t.Fatalf("profitable incumbent agenda amendment not selected: %+v %+v %v", a, r, e)
	}
	if a.Members[3] || len(seen) != 4 {
		t.Fatalf("nonmember loss forced unanimity, or residual got a private vote: members%v seen%v", a.Members, seen)
	}
}

func TestPowerOrderedAgendaAllowsOppositionAmendment(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	newRule := s.Countries[0].Rule
	newRule.Power.R = .67
	o.Rules = []Institution{newRule}
	o.Phase = "amendment"
	o.Value = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if a.Kind == "amend" {
			if c.Actor == 0 {
				return -1, nil
			}
			return 1, nil
		}
		return 0, nil
	}
	a, r, e := ChoosePowerMove(s, m, o)
	if e != nil || !r.Accepted || a.Proposer == 0 || a.Members[0] {
		t.Fatalf("leader rejection incorrectly vetoed the ordinary opposition quorum: %+v %+v %v", a, r, e)
	}
}

func TestPowerRunPhaseAppliesAtMostOneAmendment(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	r1 := s.Countries[0].Rule
	r1.Power.R = .67
	r2 := r1
	r2.Power.Te = 8
	o.Rules = []Institution{r1, r2}
	o.Value = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if a.Kind == "amend" {
			if a.NewRule.Power.Te == 8 {
				return 2, nil
			}
			return 1, nil
		}
		return 0, nil
	}
	next, r, e := RunPowerPhase(s, m, o)
	if e != nil {
		t.Fatal(e)
	}
	amendments := 0
	for _, move := range r.Moves {
		if move.Kind == "amend" {
			amendments++
		}
	}
	if amendments != 1 || next.Countries[0].Rule.Power.Te != 8 {
		t.Fatalf("amendment agenda applied %d amendments: %+v", amendments, r)
	}
}

func TestPowerPreviewIsConditionalAndRequiresPlanningNamespace(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	a := PowerMove{Kind: "amend", Proposer: 0, NewRule: s.Countries[0].Rule}
	a.NewRule.Power.R = .67
	if _, _, e := PreviewPowerMove(s, a, m, o); e == nil {
		t.Fatal("conditional utility preview consumed an actual-event random namespace")
	}
	o.DrawNamespace = "ai-race-v11/planning/component"
	next, r, e := PreviewPowerMove(s, a, m, o)
	if e != nil || !r.Accepted || next.Countries[0].Rule.Power.R != .67 {
		t.Fatalf("conditional approval branch demanded utilities before they could be evaluated: %+v %v", r, e)
	}
	if _, actual, e := ApplyPowerMove(s, a, m, o); e != nil || actual.Accepted {
		t.Fatalf("actual executor accepted an unproved quorum: %+v %v", actual, e)
	}
}

func TestPowerNoFundsMeansNoRefusalAndNoFutureBorrowing(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	p := &s.Countries[0]
	p.Rule.Power.Se = .3
	p.Rule.Power.Tau = 4
	p.EmergencyRemaining = 1
	for i := range o.AvailableCash {
		o.AvailableCash[i] = 0
	}
	o.Value = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if a.Kind == "emergency_capture" {
			return 100, nil
		}
		return 0, nil
	}
	next, r, e := RunPowerPhase(s, m, o)
	if e != nil {
		t.Fatal(e)
	}
	if next.Countries[0].EmergencyCaptured || next.Countries[0].EmergencyRemaining != 0 || r.TotalCashCost != 0 {
		t.Fatalf("unfunded refusal was financed from future output: %+v", r)
	}
}

func TestPowerSelectorTieKeepsIncumbent(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	s.Countries[0].Tenure = 3
	s.Countries[0].Rule.Power.Te = 4
	next, r, e := RunPowerPhase(s, m, o)
	if e != nil || next.Countries[0].Leader != 0 || r.LeaderChanged {
		t.Fatalf("equal selector utilities manufactured forced turnover: %+v %v", r, e)
	}
	if next.Countries[0].Tenure != 3 {
		t.Fatal("phase double-counted finalization's tenure increment")
	}
}

func TestPowerRecallUsesTheCurrentSelectorRatherThanProposerPreference(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	o.Phase = "ordinary"
	o.Value = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if a.Kind != "recall" {
			return 0, nil
		}
		if a.Proposer == 0 {
			t.Fatal("conditional recall nominee was assigned an ineligible incumbent proposer")
		}
		if a.Target == 2 && c.Actor == 1 {
			return 100, nil
		}
		if a.Target == 3 {
			if c.Actor == 1 {
				return 5, nil
			}
			return 1000, nil
		}
		return 0, nil
	}
	a, r, e := ChoosePowerMove(s, m, o)
	if e != nil || !r.Accepted || a.Kind != "recall" || a.Target != 3 {
		t.Fatalf("proposer bypassed the constitution's common selector: %+v %+v %v", a, r, e)
	}
}

func TestPowerAmendmentUtilityCacheDoesNotScaleWithProposerCount(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	o.Phase = "amendment"
	r1 := s.Countries[0].Rule
	r1.Power.R = .67
	r2 := r1
	r2.Power.Te = 8
	o.Rules = []Institution{r1, r2}
	o.Value = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) { return 0, nil }
	_, r, e := ChoosePowerMove(s, m, o)
	if e != nil {
		t.Fatal(e)
	}
	if r.ValueCalls > 4*(len(o.Rules)+1) {
		t.Fatalf("same conditional rule outcome was reevaluated for every ceremonial proposer: %d calls", r.ValueCalls)
	}
}

func TestPowerPhaseCountsOnlySuccessfulPurgesInFearShock(t *testing.T) {
	for _, success := range []bool{false, true} {
		name := "failed"
		if success {
			name = "successful"
		}
		t.Run(name, func(t *testing.T) {
			s, m, o := powerTestFixture(t, 4, .25)
			s.Countries[0].Fear = .7
			o.Value = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
				if a.Kind == "purge" && c.Actor == 0 {
					return 10, nil
				}
				return 0, nil
			}
			o.Draw = func(event string, actor uint64, index uint64) float64 {
				if event == "power/purge/contest" && !success {
					return .99
				}
				return .01
			}
			next, r, e := RunPowerPhase(s, m, o)
			if e != nil {
				t.Fatal(e)
			}
			want := 0
			if success {
				want = 1
			}
			purgeMoves, childCount := 0, 0
			childShock := 0.0
			for _, child := range r.Children {
				childCount += child.PurgeCount
				childShock += child.FearShock
				for _, move := range child.Moves {
					if move.Kind == "purge" {
						purgeMoves++
						if child.Success != success {
							t.Fatal("wrong force-contest branch")
						}
					}
				}
			}
			if purgeMoves != 1 || r.PurgeCount != want || r.FearShock != float64(want) || childCount != r.PurgeCount || childShock != r.FearShock {
				t.Fatalf("purge success/shock was lost, doubled, or inferred from an attempt: %+v", r)
			}
			if success {
				if next.Countries[0].Fear != 1.7 {
					t.Fatal("successful purge did not preserve the stage7 state shock")
				}
			} else if next.Countries[0].Fear != 0 {
				t.Fatal("failed purge retained displaced incumbent's fear")
			}
			if s.Countries[0].Fear != .7 {
				t.Fatal("power phase mutated pre-phase fear used by the annual decay")
			}
		})
	}
}
