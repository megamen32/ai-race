package main

import (
	"fmt"
	"math"
	"math/big"
	"reflect"
	"strings"
	"testing"
)

func gameNear(t *testing.T, got, want, tol float64) {
	t.Helper()
	if math.IsNaN(got) || math.Abs(got-want) > tol {
		t.Fatalf("got %.17g, want %.17g (tolerance %g)", got, want, tol)
	}
}

func gameCoalitionFixture() CoalitionRequest {
	return CoalitionRequest{
		Weights: []float64{.4, .35, .25}, Members: []bool{true, true, false},
		Proposer: 0, CurrentQuorum: .67,
		Baseline: []float64{0, 0, 0}, Proposed: []float64{1, 1, -100},
	}
}

func TestGameCoalitionQuorumIsNotUnanimity(t *testing.T) {
	r, err := CheckCoalition(gameCoalitionFixture())
	if err != nil || !r.Passed {
		t.Fatalf("a consenting .75 coalition must pass .67 despite a nonmember loss: %+v %v", r, err)
	}
	gameNear(t, r.Support, .75, 1e-14)
}

func TestGameCoalitionIndividualAcceptanceNotAggregate(t *testing.T) {
	q := gameCoalitionFixture()
	q.Proposed = []float64{1000, -1, 1000}
	r, err := CheckCoalition(q)
	if err != nil || r.Passed || r.Reason != "individual_participation" {
		t.Fatalf("aggregate gains cannot buy an unpaid consenting player's loss: %+v %v", r, err)
	}
	q.Proposed = []float64{0, 0, -1}
	r, err = CheckCoalition(q)
	if err != nil || r.Passed || r.Reason != "no_strict_gain" {
		t.Fatalf("at least one consenting player must strictly gain: %+v %v", r, err)
	}
}

func TestGameCoalitionProposerMustParticipate(t *testing.T) {
	q := gameCoalitionFixture()
	q.Proposer = 2
	r, err := CheckCoalition(q)
	if err != nil || r.Passed || r.Reason != "proposer_not_member" {
		t.Fatalf("proposer cannot outsource personal acceptance: %+v %v", r, err)
	}
}

func TestGameProtectedVetoWinsAtEquality(t *testing.T) {
	q := CoalitionRequest{Weights: []float64{.67, .33}, Members: []bool{true, false},
		Proposer: 0, CurrentQuorum: .67, Baseline: []float64{0, 0}, Proposed: []float64{1, -1}}
	r, err := CheckCoalition(q)
	if err != nil || !r.Passed {
		t.Fatalf("ordinary approval uses >= current quorum: %+v %v", r, err)
	}
	q.ProtectedRepeal = true
	q.ProtectedDissent = []bool{false, true}
	r, err = CheckCoalition(q)
	if err != nil || r.Passed || r.Reason != "protected_veto" {
		t.Fatalf("protected .33 dissent must defeat .67 support at equality: %+v %v", r, err)
	}
}

func TestGameNoLeaderOrRegimeShortcut(t *testing.T) {
	q := gameCoalitionFixture()
	q.CurrentQuorum = .8
	r, err := CheckCoalition(q)
	if err != nil || r.Passed || r.Reason != "quorum" {
		t.Fatalf("proposer 0 has no automatic constitutional shortcut: %+v %v", r, err)
	}
	q.DelegatedAuthority = true
	r, err = CheckCoalition(q)
	if err != nil || !r.Passed {
		t.Fatalf("explicit current delegation permits an ordinary action: %+v %v", r, err)
	}
	q.ProtectedRepeal = true
	q.ProtectedDissent = []bool{false, false, false}
	r, err = CheckCoalition(q)
	if err != nil || r.Passed || r.Reason != "quorum" {
		t.Fatalf("ordinary delegation cannot repeal protected coordinates: %+v %v", r, err)
	}
}

func TestGameCoalitionRejectsInvalidInputs(t *testing.T) {
	q := gameCoalitionFixture()
	q.Weights[0] = math.NaN()
	if _, err := CheckCoalition(q); err == nil {
		t.Fatal("NaN control accepted")
	}
	q = gameCoalitionFixture()
	q.ProtectedRepeal = true
	q.ProtectedDissent = []bool{true, false, true}
	if _, err := CheckCoalition(q); err == nil {
		t.Fatal("the same holder cannot consent and exercise a dissent veto")
	}
}

func TestGameAmendmentUsesContinuationInBothBranches(t *testing.T) {
	visited := map[string]int{}
	continuation := func(state string) ([]float64, error) {
		visited[state]++
		if state == "retain_then_reform" {
			return []float64{10, 10}, nil
		}
		if state == "reform_then_capture" {
			return []float64{-10, 12}, nil
		}
		return nil, fmt.Errorf("unexpected state %q", state)
	}
	q := CoalitionRequest{Weights: []float64{.5, .5}, Members: []bool{true, true},
		Proposer: 0, CurrentQuorum: .67}
	r, err := EvaluateAmendment(AmendmentRequest{Coalition: q, Discount: .9,
		StatusQuo: MarkovOutcome{Immediate: []float64{0, 0}, Transitions: []MarkovTransition{{Next: "retain_then_reform", Probability: 1}}},
		Proposal:  MarkovOutcome{Immediate: []float64{1, 1}, Transitions: []MarkovTransition{{Next: "reform_then_capture", Probability: 1}}},
	}, continuation)
	if err != nil || r.Approval.Passed {
		t.Fatalf("a superficially profitable reform loses once future capture is active: %+v %v", r, err)
	}
	gameNear(t, r.Baseline[0], 9, 1e-14)
	gameNear(t, r.Proposed[0], -8, 1e-14)
	if visited["retain_then_reform"] == 0 || visited["reform_then_capture"] == 0 {
		t.Fatalf("both branches must use the shared continuation: %v", visited)
	}
}

func gameDecisionFixture() DecisionProblem {
	return DecisionProblem{Players: 2, Player: 1, InformationKey: "holder1:public_and_own_signal", CurrentID: "keep",
		Candidates: []DecisionAction{{ID: "social"}, {ID: "keep"}, {ID: "personal"}},
		Evaluate: func(key string, a DecisionAction) ([]float64, error) {
			if key != "holder1:public_and_own_signal" {
				return nil, fmt.Errorf("unexpected information key %s", key)
			}
			switch a.ID {
			case "social":
				return []float64{1000, -1}, nil
			case "personal":
				return []float64{-2, 2}, nil
			default:
				return []float64{0, 0}, nil
			}
		}}
}

func TestGameDecisionUsesOwnUtilityAndInformationKey(t *testing.T) {
	r, err := BestResponse(gameDecisionFixture())
	if err != nil || r.Action.ID != "personal" || r.Evaluated != 3 {
		t.Fatalf("wrong individual best response: %+v %v", r, err)
	}
	gameNear(t, r.BestFoundGain, 2, 0)
	if r.GlobalEquilibrium {
		t.Fatal("a local finite candidate search is not a global equilibrium")
	}
}

func TestGameDecisionDeterministicTiesAndCandidateValidation(t *testing.T) {
	p := gameDecisionFixture()
	p.Evaluate = func(_ string, _ DecisionAction) ([]float64, error) { return []float64{0, 0}, nil }
	r, err := Solve(p)
	if err != nil || r.Action.ID != "keep" {
		t.Fatalf("an incumbent tie must not manufacture turnover: %+v %v", r, err)
	}
	p.Candidates = append(p.Candidates, DecisionAction{ID: "keep"})
	if _, err := Solve(p); err == nil {
		t.Fatal("duplicate candidate IDs accepted")
	}
}

func TestGameDecisionRefinementIsDiagnosticNotBound(t *testing.T) {
	coarse := gameDecisionFixture()
	coarse.Candidates = []DecisionAction{{ID: "keep"}, {ID: "social"}}
	fine := gameDecisionFixture()
	r, err := RefineDecision(coarse, fine)
	if err != nil {
		t.Fatal(err)
	}
	gameNear(t, r.ImprovementOverCoarseChoice, 2, 0)
	gameNear(t, r.MaxCommonUtilityChange, 0, 0)
	if r.OmittedActionBoundAvailable {
		t.Fatal("refinement cannot certify omitted actions")
	}
	fine.Candidates = []DecisionAction{{ID: "keep"}, {ID: "personal"}}
	if _, err := RefineDecision(coarse, fine); err == nil {
		t.Fatal("refinement must retain the coarse candidate IDs")
	}
}

func TestGameCompensationExactCountsAndLattice(t *testing.T) {
	for _, x := range []struct {
		n, m  int
		count string
	}{{2, 4, "15"}, {2, 16, "153"}, {4, 16, "4845"}, {20, 16, "7307872110"}} {
		got, err := CompensationCount(x.n, x.m)
		if err != nil || got.String() != x.count {
			t.Fatalf("C(%d+%d,%d): %v %v", x.n, x.m, x.m, got, err)
		}
	}
	r, err := CompensationLattice(2, 4, 15)
	if err != nil || !r.Exhaustive || len(r.Vectors) != 15 {
		t.Fatalf("microgame lattice incomplete: %+v %v", r, err)
	}
	seen := map[string]bool{}
	for _, v := range r.Vectors {
		if v[0] < 0 || v[1] < 0 || v[0]+v[1] > 4 {
			t.Fatalf("invalid vector: %v", v)
		}
		key := fmt.Sprint(v)
		if seen[key] {
			t.Fatalf("duplicate monetary vector: %v", v)
		}
		seen[key] = true
	}
}

func TestGameWideCompensationBoundedAndDeterministic(t *testing.T) {
	seed := make([]int, 20)
	seed[4], seed[9] = 3, 5
	a, err := CompensationCandidates(20, 16, 128, [][]int{seed})
	if err != nil || a.Exhaustive || len(a.Vectors) != 128 {
		t.Fatalf("wrong bounded receipt: %+v %v", a, err)
	}
	b, err := CompensationCandidates(20, 16, 128, [][]int{seed})
	if err != nil || !reflect.DeepEqual(a, b) {
		t.Fatal("candidate generation is not deterministic")
	}
	found := false
	for _, v := range a.Vectors {
		if reflect.DeepEqual(v, seed) {
			found = true
		}
		s := 0
		for _, n := range v {
			if n < 0 {
				t.Fatal("negative payment")
			}
			s += n
		}
		if s > 16 {
			t.Fatal("compensation exceeds the single shared pool")
		}
	}
	if !found {
		t.Fatal("explicit feasible seed was omitted")
	}
	z, err := CompensationPoolCandidates(0, 20, 16, 128, nil)
	if err != nil || !z.Exhaustive || len(z.Vectors) != 1 {
		t.Fatalf("zero pool has exactly one effective transfer vector: %+v %v", z, err)
	}
}

func gameTerminal() FiniteGameState {
	return FiniteGameState{ID: "end", TerminalValues: []float64{0, 0}}
}

func TestGamePolicyEvaluationDiscountAndResidual(t *testing.T) {
	g := FiniteMarkovGame{Players: 2, Discount: .9,
		States:  []FiniteGameState{{ID: "s", Player: 0, InformationKey: "public:s"}},
		Actions: func(_ string) ([]DecisionAction, error) { return []DecisionAction{{ID: "stay"}}, nil },
		Outcome: func(_ string, _ DecisionAction) (MarkovOutcome, error) {
			return MarkovOutcome{Immediate: []float64{2, -1}, Transitions: []MarkovTransition{{Next: "s", Probability: 1}}}, nil
		}}
	r, err := EvaluatePolicy(g, map[string]string{"s": "stay"})
	if err != nil {
		t.Fatal(err)
	}
	gameNear(t, r.Values["s"][0], 20, 1e-12)
	gameNear(t, r.Values["s"][1], -10, 1e-12)
	if r.Residual > 1e-12 {
		t.Fatalf("large fixed-policy equation residual: %g", r.Residual)
	}
	g.Discount = 1
	if _, err = EvaluatePolicy(g, map[string]string{"s": "stay"}); err == nil {
		t.Fatal("undiscounted singular cycle accepted")
	}
}

func gameCycleFixture() FiniteMarkovGame {
	return FiniteMarkovGame{Players: 2, Discount: .9,
		States:  []FiniteGameState{{ID: "a", Player: 0, InformationKey: "a"}, {ID: "b", Player: 1, InformationKey: "b"}, gameTerminal()},
		Actions: func(_ string) ([]DecisionAction, error) { return []DecisionAction{{ID: "exit"}, {ID: "go"}}, nil },
		Outcome: func(s string, a DecisionAction) (MarkovOutcome, error) {
			if a.ID == "exit" {
				return MarkovOutcome{Immediate: []float64{0, 0}, Transitions: []MarkovTransition{{Next: "end", Probability: 1}}}, nil
			}
			if s == "a" {
				return MarkovOutcome{Immediate: []float64{1, -2}, Transitions: []MarkovTransition{{Next: "b", Probability: 1}}}, nil
			}
			return MarkovOutcome{Immediate: []float64{-2, 1}, Transitions: []MarkovTransition{{Next: "a", Probability: 1}}}, nil
		}}
}

func TestGamePolicyIterationReportsCycleAndCapHonestly(t *testing.T) {
	g := gameCycleFixture()
	r, err := PolicyIteration(g, PolicyIterationOptions{})
	if err != nil || r.Status != "cycle_detected" || r.CycleLength != 2 || r.StoppedWithinTolerance || r.GlobalEquilibrium {
		t.Fatalf("synchronous improvement cycle must stay visible: %+v %v", r, err)
	}
	eval, err := EvaluatePolicy(g, r.Policy)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(eval.Values, r.Values) {
		t.Fatal("reported values do not evaluate the returned policy")
	}
	capped, err := PolicyIteration(g, PolicyIterationOptions{MaxIterations: 1})
	if err != nil || capped.Status != "iteration_cap" || capped.MaxRelativeDeviation <= .005 || capped.StoppedWithinTolerance {
		t.Fatalf("iteration cap cannot count as convergence: %+v %v", capped, err)
	}
	if _, err = BackwardInduction(g); err == nil {
		t.Fatal("acyclic exact reference accepted a cyclic candidate graph")
	}
}

func TestGameInformationSetsCannotUseHiddenState(t *testing.T) {
	g := FiniteMarkovGame{Players: 2, Discount: .97,
		States:  []FiniteGameState{{ID: "left", Player: 0, InformationKey: "same_observation"}, {ID: "right", Player: 0, InformationKey: "same_observation"}, gameTerminal()},
		Actions: func(_ string) ([]DecisionAction, error) { return []DecisionAction{{ID: "a"}, {ID: "b"}}, nil },
		Outcome: func(s string, a DecisionAction) (MarkovOutcome, error) {
			u := 0.0
			if s == "left" && a.ID == "a" {
				u = 1
			}
			if s == "right" && a.ID == "b" {
				u = 2
			}
			return MarkovOutcome{Immediate: []float64{u, 0}, Transitions: []MarkovTransition{{Next: "end", Probability: 1}}}, nil
		}}
	if _, err := PolicyIteration(g, PolicyIterationOptions{}); err == nil {
		t.Fatal("a shared information set without declared beliefs was accepted")
	}
	g.InformationWeights = map[string]float64{"left": .5, "right": .5}
	r, err := PolicyIteration(g, PolicyIterationOptions{})
	if err != nil {
		t.Fatal(err)
	}
	if r.Policy["left"] != "b" || r.Policy["right"] != "b" {
		t.Fatalf("clairvoyant state-specific actions leaked through an information set: %+v", r.Policy)
	}
	gameNear(t, .5*(r.Values["left"][0]+r.Values["right"][0]), 1, 1e-12)
	if _, err = EvaluatePolicy(g, map[string]string{"left": "a", "right": "b"}); err == nil {
		t.Fatal("policy with inconsistent shared-information actions accepted")
	}
	if _, err = BackwardInduction(g); err == nil {
		t.Fatal("public backward reference claimed an exact private-information solution")
	}
}

func gameFutureReformFixture() FiniteMarkovGame {
	g := FiniteMarkovGame{Players: 2, Discount: .9,
		States: []FiniteGameState{{ID: "now", Player: 0, InformationKey: "now"}, {ID: "retained", Player: 1, InformationKey: "retained"}, {ID: "changed", Player: 1, InformationKey: "changed"}, gameTerminal()},
		Actions: func(s string) ([]DecisionAction, error) {
			if s == "now" {
				return []DecisionAction{{ID: "retain"}, {ID: "reform"}}, nil
			}
			return []DecisionAction{{ID: "stay"}, {ID: "future_reform"}}, nil
		},
		Outcome: func(s string, a DecisionAction) (MarkovOutcome, error) {
			next := "end"
			u := []float64{0, 0}
			switch s {
			case "now":
				next = "retained"
				if a.ID == "reform" {
					next = "changed"
					u = []float64{1, 1}
				}
			case "retained":
				if a.ID == "future_reform" {
					u = []float64{5, 5}
				}
			case "changed":
				if a.ID == "future_reform" {
					u = []float64{-10, 10}
				}
			}
			return MarkovOutcome{Immediate: u, Transitions: []MarkovTransition{{Next: next, Probability: 1}}}, nil
		}}
	g.Feasible = func(info GameInformation, a DecisionAction, proposed []float64, cont Continuation) (bool, error) {
		if info.Key != "now" || a.ID == "retain" {
			return true, nil
		}
		q := CoalitionRequest{Weights: []float64{.5, .5}, Members: []bool{true, true}, Proposer: 0, CurrentQuorum: .67}
		base, _ := g.Outcome("now", DecisionAction{ID: "retain"})
		prop, _ := g.Outcome("now", a)
		r, err := EvaluateAmendment(AmendmentRequest{Coalition: q, Discount: g.Discount, StatusQuo: base, Proposal: prop}, cont)
		return r.Approval.Passed, err
	}
	return g
}

func TestGameFutureReformTrapAgainstOneStepApproval(t *testing.T) {
	g := gameFutureReformFixture()
	exact, err := BackwardInduction(g)
	if err != nil {
		t.Fatal(err)
	}
	if exact.Policy["now"] != "retain" || exact.Policy["retained"] != "future_reform" || exact.Policy["changed"] != "future_reform" {
		t.Fatalf("future amendments must stay active in both branches: %+v", exact.Policy)
	}
	gameNear(t, exact.Values["now"][0], 4.5, 1e-12)
	approx, err := PolicyIteration(g, PolicyIterationOptions{})
	if err != nil {
		t.Fatal(err)
	}
	if approx.Status != "no_profitable_deviation_found" || !reflect.DeepEqual(approx.Policy, exact.Policy) {
		t.Fatalf("bounded solver disagrees with this exact finite reference: %+v", approx)
	}
}

func TestGameExplicitTerminalContinuationNotReportingDeath(t *testing.T) {
	g := FiniteMarkovGame{Players: 2, Discount: .5,
		States:  []FiniteGameState{{ID: "before_boundary", Player: 0, InformationKey: "public"}, {ID: "tail", TerminalValues: []float64{100, 20}}},
		Actions: func(_ string) ([]DecisionAction, error) { return []DecisionAction{{ID: "continue"}}, nil },
		Outcome: func(_ string, _ DecisionAction) (MarkovOutcome, error) {
			return MarkovOutcome{Immediate: []float64{1, 2}, Transitions: []MarkovTransition{{Next: "tail", Probability: 1}}}, nil
		}}
	r, err := BackwardInduction(g)
	if err != nil {
		t.Fatal(err)
	}
	gameNear(t, r.Values["before_boundary"][0], 51, 0)
	gameNear(t, r.Values["before_boundary"][1], 12, 0)
}

func TestGameMicrogamePublicSignalMomentsAndActionCount(t *testing.T) {
	if got := len(MicrogameActions()); got != 135 {
		t.Fatalf("3² autonomy vectors times15 payment vectors should be135, got%d", got)
	}
	m := PublicMicrogame{Discount: .9, InitialState: "same",
		Controller: func(p MicrogamePosition) (int, error) { return p.Period % 2, nil },
		Actions:    func(_ MicrogamePosition) ([]MicrogameAction, error) { return []MicrogameAction{{ID: "one"}}, nil },
		Step: func(p MicrogamePosition, _ MicrogameAction) (MicrogameStep, error) {
			return MicrogameStep{Immediate: [2]float64{p.PublicSignal, p.PublicSignal * p.PublicSignal}, NextState: "same"}, nil
		},
		Terminal: func(_ string) ([2]float64, error) { return [2]float64{10, 20}, nil }}
	r, err := MicrogameReference(m)
	if err != nil {
		t.Fatal(err)
	}
	gameNear(t, r.Values[0], .81*10, 1e-12)
	gameNear(t, r.Values[1], 1+.9+.81*20, 1e-12)
	if !strings.Contains(r.Scope, "PUBLIC") || r.Periods != 2 {
		t.Fatalf("microgame scope mislabeled: %+v", r)
	}
}

func TestGameMicrogameEnumeratesWholeDefaultActionSet(t *testing.T) {
	m := PublicMicrogame{Discount: .9, InitialState: "same",
		Controller: func(_ MicrogamePosition) (int, error) { return 0, nil },
		Step: func(_ MicrogamePosition, a MicrogameAction) (MicrogameStep, error) {
			return MicrogameStep{Immediate: [2]float64{a.Autonomy[0] + float64(a.Compensation[0]), -float64(a.Compensation[0])}, NextState: "same"}, nil
		},
		Terminal: func(_ string) ([2]float64, error) { return [2]float64{}, nil }}
	r, err := MicrogameReference(m)
	if err != nil {
		t.Fatal(err)
	}
	gameNear(t, r.Values[0], 5*(1+.9), 1e-12)
	if r.Evaluated != 2*3*135 {
		t.Fatalf("unexpected exact microgame enumeration count: %d", r.Evaluated)
	}
}

func TestGameIndependentMicrogameAgreesWithGenericSolvers(t *testing.T) {
	// The public microgame solver and the general graph solver use independent
	// backward implementations. Future signal draws are not visible at period0.
	payoff := func(period, signal int, a MicrogameAction) [2]float64 {
		z := []float64{-math.Sqrt(3), 0, math.Sqrt(3)}[signal]
		x := float64(a.Compensation[0] - a.Compensation[1])
		return [2]float64{a.Autonomy[0]*(2+z) + x, a.Autonomy[1]*(2-z) - x}
	}
	m := PublicMicrogame{Discount: .97, InitialState: "public",
		Controller: func(p MicrogamePosition) (int, error) { return p.Period, nil },
		Step: func(p MicrogamePosition, a MicrogameAction) (MicrogameStep, error) {
			return MicrogameStep{Immediate: payoff(p.Period, p.SignalIndex, a), NextState: "public"}, nil
		},
		Terminal: func(_ string) ([2]float64, error) { return [2]float64{3, 7}, nil }}
	micro, err := MicrogameReference(m)
	if err != nil {
		t.Fatal(err)
	}
	catalog := MicrogameActions()
	states := []FiniteGameState{{ID: "tail", TerminalValues: []float64{3, 7}}}
	positions := map[string][2]int{}
	for period := 0; period < 2; period++ {
		for signal := 0; signal < 3; signal++ {
			id := fmt.Sprintf("p%d_z%d", period, signal)
			states = append(states, FiniteGameState{ID: id, Player: period, InformationKey: id})
			positions[id] = [2]int{period, signal}
		}
	}
	g := FiniteMarkovGame{Players: 2, Discount: .97, States: states,
		Actions: func(_ string) ([]DecisionAction, error) {
			out := make([]DecisionAction, len(catalog))
			for i, a := range catalog {
				out[i] = DecisionAction{ID: a.ID, Data: a}
			}
			return out, nil
		},
		Outcome: func(state string, a DecisionAction) (MarkovOutcome, error) {
			p := positions[state]
			u := payoff(p[0], p[1], a.Data.(MicrogameAction))
			tr := []MarkovTransition{{Next: "tail", Probability: 1}}
			if p[0] == 0 {
				tr = []MarkovTransition{{Next: "p1_z0", Probability: 1.0 / 6}, {Next: "p1_z1", Probability: 2.0 / 3}, {Next: "p1_z2", Probability: 1.0 / 6}}
			}
			return MarkovOutcome{Immediate: []float64{u[0], u[1]}, Transitions: tr}, nil
		}}
	backward, err := BackwardInduction(g)
	if err != nil {
		t.Fatal(err)
	}
	iterated, err := PolicyIteration(g, PolicyIterationOptions{})
	if err != nil {
		t.Fatal(err)
	}
	if iterated.Status != "no_profitable_deviation_found" {
		t.Fatalf("unexpected finite-game stop: %+v", iterated)
	}
	for player := 0; player < 2; player++ {
		v := backward.Values["p0_z0"][player]/6 + 2*backward.Values["p0_z1"][player]/3 + backward.Values["p0_z2"][player]/6
		gameNear(t, v, micro.Values[player], 1e-12)
		for state := range backward.Policy {
			gameNear(t, iterated.Values[state][player], backward.Values[state][player], 1e-12)
		}
	}
}

func TestGameCompensationRankCoverageMatchesEnumeration(t *testing.T) {
	for n := 1; n <= 4; n++ {
		for m := 0; m <= 5; m++ {
			all, err := CompensationLattice(n, m, 1000)
			if err != nil || !all.Exhaustive {
				t.Fatal(err)
			}
			for rank, want := range all.Vectors {
				got := gameCompensationUnrank(n, m, big.NewInt(int64(rank)))
				if !reflect.DeepEqual(got, want) {
					t.Fatalf("n%d m%d rank%d: got%v want%v", n, m, rank, got, want)
				}
			}
		}
	}
}

func TestGameRefinementDetectsContinuationFitDrift(t *testing.T) {
	coarse := gameDecisionFixture()
	fine := gameDecisionFixture()
	base := fine.Evaluate
	fine.Evaluate = func(key string, a DecisionAction) ([]float64, error) { u, e := base(key, a); u[0] += 3; return u, e }
	r, err := RefineDecision(coarse, fine)
	if err != nil {
		t.Fatal(err)
	}
	gameNear(t, r.MaxCommonUtilityChange, 3, 0)
	gameNear(t, r.ImprovementOverCoarseChoice, 0, 0)
}

func TestGameTransitionAndDenseBudgetGuards(t *testing.T) {
	g := gameCycleFixture()
	g.MaxDenseStates = 2
	if _, err := PolicyIteration(g, PolicyIterationOptions{}); err == nil {
		t.Fatal("dense state-budget limit silently ignored")
	}
	g = gameCycleFixture()
	original := g.Outcome
	g.Outcome = func(s string, a DecisionAction) (MarkovOutcome, error) {
		o, e := original(s, a)
		o.Transitions[0].Probability = .9
		return o, e
	}
	if _, err := PolicyIteration(g, PolicyIterationOptions{}); err == nil {
		t.Fatal("missing probability mass silently renormalized")
	}
}
