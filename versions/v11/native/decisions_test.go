package main

// Exact scalar fixtures exercise decision logic, privacy and budgets only.
// They do not stand in for dynamic continuation fitting or a v11 model result.
import (
	"math"
	"reflect"
	"testing"
)

func decisionFixture(t *testing.T, width int, residual float64) (SimulationState, *SimulationModel) {
	t.Helper()
	params := map[string]float64{"trust_mean": .5, "trust_concentration": 10, "loyalty_trust_correlation": 0, "compensation_cap_fraction": .1}
	p, err := InitializePoliticalCountry(width, .25, residual, params, RandomAddress{Namespace: "decision-test", World: "fixture", Country: 0, Year: 0}, [3]float64{100, 100, 100})
	if err != nil {
		t.Fatal(err)
	}
	p.LastGDP = 1000
	p.Oracle = [3]float64{0, 1, 0}
	for i := range p.Holders {
		p.Holders[i].OwnTarget = [3]float64{1, 0, 0}
		p.Holders[i].Allocation = [3]float64{p.Holders[i].Control, 0, 0}
	}
	s := SimulationState{Year: 7}
	s.Countries[0] = p
	s.Follows[0] = make([]bool, len(p.Holders))
	m := &SimulationModel{Economy: EconomyModel{N: 3}, Parameters: params, Normalization: FrozenUtilityNormalization(), Years: 60, MechanismMask: 63}
	return s, m
}

func decisionOptions(value func(int, string, InvestmentAction) (float64, error)) InvestmentDecisionOptions {
	return InvestmentDecisionOptions{Country: 0, Value: value, AvailableConsumption: 100, FundingProvided: true}
}

func TestInvestmentDecisionPrivateValueNotAggregateWelfare(t *testing.T) {
	s, m := decisionFixture(t, 3, 0)
	s.Countries[0].Rule.Power.S = .5
	m.Parameters["compensation_cap_fraction"] = 0
	v := func(actor int, stage string, a InvestmentAction) (float64, error) {
		if stage != "proposal" {
			return 0, nil
		}
		if a.CentralMove == 0 {
			return 0, nil
		}
		if a.CentralTarget[0] == 1 {
			if actor == s.Countries[0].Leader {
				return 10 * a.CentralMove, nil
			}
			return a.CentralMove, nil
		}
		if actor == s.Countries[0].Leader {
			return 2 * a.CentralMove, nil
		}
		return 100 * a.CentralMove, nil
	}
	a, r, err := ChooseInvestments(s, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	if a.CentralMove != 1 || a.CentralTarget != ([3]float64{1, 0, 0}) || !a.CentralApproved {
		t.Fatalf("leader did not optimize own value: %+v", a)
	}
	if r.GlobalEquilibrium || r.OmittedActionBoundAvailable {
		t.Fatal("bounded responses were overstated")
	}
}

func TestInvestmentDecisionLossesOutsideConsentingCoalitionDoNotVeto(t *testing.T) {
	s, m := decisionFixture(t, 3, 0)
	s.Countries[0].Rule.Power.S = .5
	m.Parameters["compensation_cap_fraction"] = 0
	v := func(actor int, stage string, a InvestmentAction) (float64, error) {
		if stage != "proposal" {
			return 0, nil
		}
		if actor == 2 {
			return -100 * a.CentralMove, nil
		}
		return a.CentralMove, nil
	}
	a, r, err := ChooseInvestments(s, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	if a.CentralMove != 1 || !a.CentralApproved {
		t.Fatalf("unanimity was imposed: %+v", a)
	}
	if math.Abs(r.SelectedSupport-.625) > 1e-12 {
		t.Fatalf("wrong support %.17g", r.SelectedSupport)
	}
	for _, id := range r.ConsentingIDs {
		if id == s.Countries[0].Holders[2].ID {
			t.Fatal("losing outsider counted as consenting")
		}
	}
}

func TestInvestmentDecisionProposerMustBenefitAndJoin(t *testing.T) {
	s, m := decisionFixture(t, 3, 0)
	s.Countries[0].Rule.Power.S = .5
	m.Parameters["compensation_cap_fraction"] = 0
	v := func(actor int, stage string, a InvestmentAction) (float64, error) {
		if stage != "proposal" {
			return 0, nil
		}
		if actor == s.Countries[0].Leader {
			return -a.CentralMove, nil
		}
		return 100 * a.CentralMove, nil
	}
	a, _, err := ChooseInvestments(s, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	if a.CentralMove != 0 || a.RenewPrograms {
		t.Fatal("a losing proposer was forced by other voters")
	}
}

func TestInvestmentDecisionResidualActsButNeverDonatesPoliticalVotes(t *testing.T) {
	s, m := decisionFixture(t, 2, .4)
	s.Countries[0].Rule.Power.S = .67
	m.Parameters["compensation_cap_fraction"] = 0
	residual := len(s.Countries[0].Holders) - 1
	v := func(actor int, stage string, a InvestmentAction) (float64, error) {
		if stage == "autonomy" {
			return a.OwnMove[actor], nil
		}
		if stage == "rights" {
			sum := 0.
			for _, x := range a.Autonomy {
				sum += x
			}
			return sum, nil
		}
		if stage == "proposal" {
			return a.CentralMove, nil
		}
		return 0, nil
	}
	a, r, err := ChooseInvestments(s, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	if a.Autonomy[residual] != 1 || a.OwnMove[residual] != 1 {
		t.Fatal("positive residual lost its economic decision")
	}
	if a.CentralMove != 0 {
		t.Fatal("nonpolitical residual donated votes or denominator was renormalized")
	}
	for _, id := range r.ConsentingIDs {
		if id == s.Countries[0].Holders[residual].ID {
			t.Fatal("residual voted")
		}
	}
}

func TestInvestmentDecisionAffordableIndifferenceUsesFundedNetTransfers(t *testing.T) {
	s, m := decisionFixture(t, 2, 0)
	s.Countries[0].Rule.Power.S = .67
	mu, err := MoneyFlowUtility(1, s.Year, m.Normalization)
	if err != nil {
		t.Fatal(err)
	}
	v := func(actor int, stage string, a InvestmentAction) (float64, error) {
		if stage != "proposal" {
			return 0, nil
		}
		total := 0.
		for _, payment := range a.Compensations {
			total += payment
		}
		base := .04 * a.CentralMove
		if actor == 1 {
			base = -.01 * a.CentralMove
		}
		return base + mu*(a.Compensations[actor]-s.Countries[0].Holders[actor].Control*total), nil
	}
	a, r, err := ChooseInvestments(s, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	total := 0.
	for _, p := range a.Compensations {
		if p < 0 {
			t.Fatal("negative payment")
		}
		total += p
	}
	if a.CentralMove != 1 || total <= 0 || total > 100+1e-10 || r.IndifferenceCandidates == 0 {
		t.Fatalf("affordable counteroffer was missed: %+v %+v", a, r)
	}
	for actor := 0; actor < 2; actor++ {
		u, e := v(actor, "proposal", a)
		if e != nil || u < -GameUtilityTieTolerance {
			t.Fatalf("member%d lost after funding: %g %v", actor, u, e)
		}
	}
	m.Parameters["compensation_cap_fraction"] = 0
	a, _, err = ChooseInvestments(s, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	if a.CentralMove != 0 {
		t.Fatal("unfunded compensation enabled reform")
	}
}

func TestInvestmentDecisionZeroCapStillAllowsFreeBeneficialProject(t *testing.T) {
	s, m := decisionFixture(t, 2, 0)
	m.Parameters["compensation_cap_fraction"] = 0
	v := func(actor int, stage string, a InvestmentAction) (float64, error) {
		if stage == "proposal" {
			return a.CentralMove, nil
		}
		return 0, nil
	}
	a, r, err := ChooseInvestments(s, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	if a.CentralMove != 1 || r.CompensationPool != 0 {
		t.Fatal("zero compensation cap disabled free reform")
	}
	for _, p := range a.Compensations {
		if p != 0 {
			t.Fatal("zero pool paid compensation")
		}
	}
}

func TestInvestmentDecisionRenewalIsSeparateVotedProposal(t *testing.T) {
	s, m := decisionFixture(t, 2, 0)
	m.Parameters["compensation_cap_fraction"] = 0
	v := func(actor int, stage string, a InvestmentAction) (float64, error) {
		if stage == "proposal" && a.RenewPrograms && a.CentralMove == 0 {
			return 1, nil
		}
		return 0, nil
	}
	a, _, err := ChooseInvestments(s, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	if !a.RenewPrograms || a.CentralMove != 0 {
		t.Fatal("renewal was conflated with retention or forced reallocation")
	}
	losing := func(actor int, stage string, a InvestmentAction) (float64, error) {
		if stage == "proposal" && a.RenewPrograms {
			if actor == 0 {
				return 1, nil
			}
			return -1, nil
		}
		return 0, nil
	}
	a, _, err = ChooseInvestments(s, m, decisionOptions(losing))
	if err != nil {
		t.Fatal(err)
	}
	if a.RenewPrograms || a.CentralMove != 0 || !a.CentralApproved {
		t.Fatal("failed renewal bypassed support or destroyed continued activity")
	}
}

func TestInvestmentDecisionStagePrivacyAndSimultaneousChoices(t *testing.T) {
	s, m := decisionFixture(t, 3, 0)
	s.Follows[0][1] = true
	stageOrder := 0
	v := func(actor int, stage string, a InvestmentAction) (float64, error) {
		rank := map[string]int{"rights": 1, "autonomy": 2, "proposal": 3}[stage]
		if rank < stageOrder {
			t.Fatal("earlier stage revisited after later private information")
		}
		stageOrder = rank
		if stage == "rights" || stage == "autonomy" {
			for i, h := range s.Countries[0].Holders {
				if stage == "autonomy" && i == actor {
					continue
				}
				if a.OwnMove[i] != 0 || a.OwnFollows[i] {
					t.Fatal("another simultaneous private action leaked")
				}
				expected := [3]float64{1, 0, 0}
				if h.Control == 0 {
					expected = s.Countries[0].Oracle
				}
				if a.OwnTargets[i] != expected {
					t.Fatal("another private target leaked")
				}
			}
			if a.CentralMove != 0 || a.RenewPrograms {
				t.Fatal("future proposal leaked into an earlier stage")
			}
		}
		if stage == "rights" {
			score := -math.Abs(a.Transparency - .5)
			for _, x := range a.Autonomy {
				score -= math.Abs(x - .5)
			}
			return score, nil
		}
		if stage == "autonomy" {
			return -math.Abs(a.OwnMove[actor] - .75), nil
		}
		return 0, nil
	}
	before := s.Clone()
	a, r, err := ChooseInvestments(s, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(s, before) {
		t.Fatal("solver mutated source state")
	}
	if a.OwnTargets[1] != s.Countries[0].Oracle || !a.OwnFollows[1] {
		t.Fatal("holder ignored its own accepted oracle")
	}
	if a.OwnTargets[0] != s.Countries[0].Holders[0].OwnTarget || a.OwnFollows[0] {
		t.Fatal("nonfollower lost own target")
	}
	if !r.EarlierStagePrivacySanitized || r.RevisitedEarlierStage {
		t.Fatal("missing timing/privacy receipt")
	}
}

func TestInvestmentDecisionHiddenOtherTargetsCannotChangeStage3Choice(t *testing.T) {
	s, m := decisionFixture(t, 3, 0)
	v := func(actor int, stage string, a InvestmentAction) (float64, error) {
		if stage == "rights" {
			return a.Autonomy[0] + a.OwnTargets[1][0]*a.Transparency, nil
		}
		if stage == "autonomy" {
			return a.OwnMove[actor], nil
		}
		return 0, nil
	}
	a, _, err := ChooseInvestments(s, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	changed := s.Clone()
	changed.Countries[0].Holders[1].OwnTarget = [3]float64{0, 0, 1}
	changed.Follows[0][1] = true
	b, _, err := ChooseInvestments(changed, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(a.Autonomy, b.Autonomy) || a.Transparency != b.Transparency {
		t.Fatal("stage3 used another holder's latent current choice")
	}
}

func TestInvestmentDecisionFloorsAndExplicitAutonomyMask(t *testing.T) {
	s, m := decisionFixture(t, 3, 0)
	s.Countries[0].Rule.Rights = RightsRuleSpec{AMin: .5, OMin: .5, Ts: 8, QA: .67, Blocker: "opposition_quorum"}
	s.Countries[0].Transparency = .5
	for i := range s.Countries[0].Holders {
		s.Countries[0].Holders[i].Autonomy = .5
	}
	v := func(actor int, stage string, a InvestmentAction) (float64, error) {
		score := -a.Transparency
		for _, x := range a.Autonomy {
			score -= x
		}
		return score, nil
	}
	a, _, err := ChooseInvestments(s, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	for _, x := range a.Autonomy {
		if x < .5 {
			t.Fatal("protected autonomy floor was bypassed")
		}
	}
	if a.Transparency < .5 {
		t.Fatal("protected transparency floor was bypassed")
	}
	s.Countries[0].AutonomyDisabled = true
	for i := range s.Countries[0].Holders {
		s.Countries[0].Holders[i].Autonomy = 0
	}
	a, _, err = ChooseInvestments(s, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	for _, x := range a.Autonomy {
		if x != 0 {
			t.Fatal("explicit mechanism mask was reversed by the legal floor")
		}
	}
}

func TestInvestmentDecisionCurrentEmergencyAuthorityUsesSharedHelper(t *testing.T) {
	s, m := decisionFixture(t, 3, 0)
	p := &s.Countries[0]
	p.Rule.Power.S = .8
	p.Rule.Power.Se = .3
	p.Rule.Power.Tau = 2
	m.Parameters["compensation_cap_fraction"] = 0
	v := func(actor int, stage string, a InvestmentAction) (float64, error) {
		if stage != "proposal" {
			return 0, nil
		}
		if actor == 2 {
			return -a.CentralMove, nil
		}
		return a.CentralMove, nil
	}
	a, _, err := ChooseInvestments(s, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	if a.CentralMove != 0 {
		t.Fatal("inactive emergency lowered current quorum")
	}
	p.EmergencyRemaining = 1
	a, r, err := ChooseInvestments(s, m, decisionOptions(v))
	if err != nil {
		t.Fatal(err)
	}
	if a.CentralMove != 1 || r.EffectiveSupport != EffectiveProjectSupport(*p) {
		t.Fatal("effective emergency authority ignored")
	}
}

func TestInvestmentDecisionWideSearchBoundedAndTiesRetainCurrent(t *testing.T) {
	s, m := decisionFixture(t, 20, 0)
	calls := 0
	v := func(actor int, stage string, a InvestmentAction) (float64, error) { calls++; return 0, nil }
	options := decisionOptions(v)
	a, r, err := ChooseInvestments(s, m, options)
	if err != nil {
		t.Fatal(err)
	}
	if calls > 20000 || !r.CandidateCapHit || r.MaxResponseIterations > 20 || r.GlobalEquilibrium {
		t.Fatalf("unbounded or overstated search: calls%d %+v", calls, r)
	}
	if a.CentralMove != 0 || a.RenewPrograms || a.Transparency != s.Countries[0].Transparency {
		t.Fatal("ties changed the status quo")
	}
	for _, move := range a.OwnMove {
		if move != 0 {
			t.Fatal("tie changed an autonomous move")
		}
	}
	b, again, err := ChooseInvestments(s, m, options)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(a, b) || r.SelectedActionID != again.SelectedActionID {
		t.Fatal("tie or candidate identities are unstable")
	}
	options.Audit = true
	_, audit, err := ChooseInvestments(s, m, options)
	if err != nil {
		t.Fatal(err)
	}
	if audit.CandidateCap != 512 || audit.MoneyUnits != 32 {
		t.Fatal("audit budgets not used")
	}
}

func TestInvestmentDecisionRejectsMissingFundingAndNonfiniteValues(t *testing.T) {
	s, m := decisionFixture(t, 2, 0)
	value := func(int, string, InvestmentAction) (float64, error) { return 0, nil }
	options := decisionOptions(value)
	options.FundingProvided = false
	if _, _, err := ChooseInvestments(s, m, options); err == nil {
		t.Fatal("missing stage1 funding silently invented")
	}
	options = decisionOptions(value)
	options.AvailableConsumption = -1
	if _, _, err := ChooseInvestments(s, m, options); err == nil {
		t.Fatal("negative funding accepted")
	}
	options = decisionOptions(func(int, string, InvestmentAction) (float64, error) { return math.NaN(), nil })
	if _, _, err := ChooseInvestments(s, m, options); err == nil {
		t.Fatal("nonfinite private value accepted")
	}
}

func TestInvestmentDecisionAuditFindsNestedHalfStepOptimum(t *testing.T) {
	s, m := decisionFixture(t, 3, 0)
	m.Parameters["compensation_cap_fraction"] = 0
	audit := false
	value := func(actor int, stage string, a InvestmentAction) (float64, error) {
		if !audit {
			for _, x := range a.Autonomy {
				if x*4 != math.Trunc(x*4) {
					t.Fatal("ordinary autonomy grid changed")
				}
			}
			if a.Transparency*2 != math.Trunc(a.Transparency*2) {
				t.Fatal("ordinary transparency grid changed")
			}
			if a.CentralMove*4 != math.Trunc(a.CentralMove*4) {
				t.Fatal("ordinary common-move grid changed")
			}
			for _, x := range a.OwnMove {
				if x*4 != math.Trunc(x*4) {
					t.Fatal("ordinary autonomous-move grid changed")
				}
			}
		}
		if stage == "rights" {
			score := -math.Abs(a.Transparency - .25)
			for i, h := range s.Countries[0].Holders {
				if h.Control > 0 {
					score -= math.Abs(a.Autonomy[i] - .375)
				}
			}
			return score, nil
		}
		if stage == "autonomy" {
			return -math.Abs(a.OwnMove[actor] - .625), nil
		}
		return -math.Abs(a.CentralMove - .375), nil
	}
	options := decisionOptions(value)
	coarse, _, err := ChooseInvestments(s, m, options)
	if err != nil {
		t.Fatal(err)
	}
	if coarse.Transparency == .25 || coarse.CentralMove == .375 {
		t.Fatal("audit-only point appeared in ordinary search")
	}
	audit = true
	options.Audit = true
	refined, receipt, err := ChooseInvestments(s, m, options)
	if err != nil {
		t.Fatal(err)
	}
	if refined.Transparency != .25 || refined.CentralMove != .375 {
		t.Fatalf("intermediate optimum missed: %+v", refined)
	}
	for i, h := range s.Countries[0].Holders {
		if h.Control > 0 && (refined.Autonomy[i] != .375 || refined.OwnMove[i] != .625) {
			t.Fatalf("holder %d intermediate optimum missed", i)
		}
	}
	if receipt.CandidateCap != 512 || receipt.MoneyUnits != 32 || receipt.OmittedActionBoundAvailable {
		t.Fatal("audit budget or bound disclosure changed")
	}
}
