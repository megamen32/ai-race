package main

import (
	"reflect"
	"testing"
)

func laterPlanningFixture(t *testing.T, stage string) (SimulationState, *SimulationModel, PlannerObservation, PlanningDraws, InvestmentAction, AnnualValueProvider) {
	t.Helper()
	actual, m := openingBeliefFixture(t, 8972, 0)
	view, err := ProjectSimulation(actual, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	draws := plannerDraws(771, "later-stage-test", 0, view.InformationKey, 1, 0)
	sample, err := SampleOpeningSimulationBelief(view, draws, m)
	if err != nil {
		t.Fatal(err)
	}
	for c := range sample.Countries {
		sample.history[c], err = sample.history[c].withObservations(sample, c, "signals")
		if err != nil {
			t.Fatal(err)
		}
	}
	action := DefaultInvestmentAction(sample.Countries[0])
	for i, h := range sample.Countries[0].Holders {
		action.Autonomy[i] = .5
		action.OwnFollows[i] = sample.Follows[0][i]
		action.OwnTargets[i] = h.OwnTarget
		if action.OwnFollows[i] {
			action.OwnTargets[i] = sample.Countries[0].Oracle
		}
	}
	sample.history[0], err = sample.history[0].withInvestment(sample, 0, "rights", action)
	if err != nil {
		t.Fatal(err)
	}
	if stage == "proposal" {
		for i := range action.OwnMove {
			action.OwnMove[i] = .5
		}
		sample.history[0], err = sample.history[0].withInvestment(sample, 0, "autonomous_commitments", action)
		if err != nil {
			t.Fatal(err)
		}
	}
	view, err = ProjectSimulation(sample, 0, 1, stage)
	if err != nil {
		t.Fatal(err)
	}
	_, _, o := annualFixture(t)
	return sample, m, view, draws, action, o.Provider
}

func TestPlanningAutonomyConditionsOnlyTheFocalChoiceAfterObservedRights(t *testing.T) {
	sample, m, view, draws, action, provider := laterPlanningFixture(t, "autonomy")
	prior := sample.Clone()
	for i := range action.OwnMove {
		action.OwnMove[i] = 1
	}
	condition := PlanningInvestmentCondition{Stage: "autonomy", Actor: 1, Action: action}
	step, err := AdvancePlanningYear(sample, view, m, draws, PlanningYearOptions{Provider: provider, MaxValueCalls: 40000, Condition: &condition})
	if err != nil {
		t.Fatal(err)
	}
	chosen := step.Investment.Decisions[0]
	if chosen.OwnMove[1] != 1 || chosen.OwnMove[0] != 0 || chosen.OwnMove[2] != 0 || chosen.Autonomy[0] != .5 {
		t.Fatal("focal conditional branch forced an unseen simultaneous choice or changed observed rights")
	}
	if !reflect.DeepEqual(sample, prior) {
		t.Fatal("conditional branch mutated its posterior sample")
	}
	counts := map[string]int{}
	for _, event := range historyEvents(step.Next.history[0].public) {
		counts[event.Stage]++
	}
	if counts["signals_public"] != 1 || counts["rights"] != 1 || counts["autonomous_commitments"] != 1 || counts["proposal"] != 1 {
		t.Fatalf("earlier observations were generated again: %+v", counts)
	}
}

func TestPlanningProposalConditionsOnlyTheOfferAndPreservesDisclosedCommitments(t *testing.T) {
	sample, m, view, draws, action, provider := laterPlanningFixture(t, "proposal")
	action.CentralMove = 1
	investment := provider.Investment
	provider.Investment = func(v PlannerObservation, a InvestmentAction, c AnnualInvestmentValueContext) (float64, error) {
		if c.Country == 0 {
			t.Fatal("already observed decisions were reconsidered inside a conditional offer")
		}
		return investment(v, a, c)
	}
	condition := PlanningInvestmentCondition{Stage: "proposal", Actor: 1, Action: action}
	step, err := AdvancePlanningYear(sample, view, m, draws, PlanningYearOptions{Provider: provider, MaxValueCalls: 40000, Condition: &condition})
	if err != nil {
		t.Fatal(err)
	}
	chosen := step.Investment.Decisions[0]
	if chosen.CentralMove != 1 || !reflect.DeepEqual(chosen.OwnMove, action.OwnMove) {
		t.Fatal("conditional offer lost committed autonomous investment")
	}
	condition.Action.OwnMove[2] = 1
	if _, err = AdvancePlanningYear(sample, view, m, draws, PlanningYearOptions{Provider: provider, MaxValueCalls: 40000, Condition: &condition}); err == nil {
		t.Fatal("conditional offer rewrote a previously public commitment")
	}
}

func TestPlanningLaterStageRejectsAChangedEarlierRightsChoice(t *testing.T) {
	sample, m, view, draws, action, provider := laterPlanningFixture(t, "autonomy")
	action.Autonomy[0] = 1
	condition := PlanningInvestmentCondition{Stage: "autonomy", Actor: 1, Action: action}
	if _, err := AdvancePlanningYear(sample, view, m, draws, PlanningYearOptions{Provider: provider, MaxValueCalls: 40000, Condition: &condition}); err == nil {
		t.Fatal("later information set admitted a different past rights choice")
	}
}

func TestPlanningProposalRestoresUnfundedPrivateAdviceFromItsSample(t *testing.T) {
	sample, m, _, draws, action, provider := laterPlanningFixture(t, "autonomy")
	// The sample's first actor accepts advice but makes no autonomous move.
	// This private allegiance is not disclosed in a zero-funded proposal row.
	sample.Follows[0][0] = true
	action.OwnMove[0] = 0
	action.OwnFollows[0] = true
	action.OwnTargets[0] = sample.Countries[0].Oracle
	var err error
	sample.history[0], err = sample.history[0].withInvestment(sample, 0, "autonomous_commitments", action)
	if err != nil {
		t.Fatal(err)
	}
	view, err := ProjectSimulation(sample, 0, 1, "proposal")
	if err != nil {
		t.Fatal(err)
	}
	candidate := investmentDecisionVisible(action, sample.Countries[0], 1, "proposal")
	if candidate.OwnFollows[0] {
		t.Fatal("fixture discloses an unfunded private allegiance")
	}
	condition := PlanningInvestmentCondition{Stage: "proposal", Actor: 1, Action: candidate}
	step, err := AdvancePlanningYear(sample, view, m, draws, PlanningYearOptions{Provider: provider, MaxValueCalls: 40000, Condition: &condition})
	if err != nil {
		t.Fatal(err)
	}
	if !step.Investment.Result.Next.Follows[0][0] || !step.Investment.Decisions[0].OwnFollows[0] {
		t.Fatal("sanitized public proposal overwrote the posterior sample's hidden advice allegiance")
	}
}
