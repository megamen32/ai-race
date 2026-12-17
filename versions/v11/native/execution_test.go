package main

import (
	"math"
	"reflect"
	"testing"
)

func executionFixture(t *testing.T) (SimulationState, SimulationModel, [3]InvestmentAction, RandomAddress) {
	t.Helper()
	e, em, _ := economyFixture()
	m := SimulationModel{Economy: em, Normalization: FrozenUtilityNormalization(), WorldID: "execution-fixture", Years: 60, MechanismMask: 63, Parameters: map[string]float64{
		"trust_mean": .5, "trust_concentration": 2, "loyalty_trust_correlation": 0,
		"own_plan_quality": .65, "sabotage_beta": 0, "asset_specificity": 0, "veto_loss_slope": 2,
		"rent_fraction": .001, "attachment_cost": .2, "compensation_cap_fraction": .1,
	}}
	rule := Institution{Power: PowerRuleSpec{S: .67, R: .51, Te: 4, Selector: "all_holders"}, Rights: RightsRuleSpec{QA: .67, Blocker: "none"}}
	address := RandomAddress{Namespace: "execution-test/realized", World: m.WorldID, Path: 13, Event: "year"}
	s, err := InitializeSimulation(e, [3]int{4, 4, 4}, [3]Institution{rule, rule, rule}, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	var actions [3]InvestmentAction
	for j := 0; j < 3; j++ {
		for i := range s.Countries[j].Holders {
			s.Countries[j].Holders[i].Competence = 1
			s.Countries[j].Holders[i].BaseCompetence = 1
		}
		actions[j] = DefaultInvestmentAction(s.Countries[j])
	}
	return s, m, actions, address
}

func TestExecutionLegacyRetentionMatchesSingleMacroLedger(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	before := s.Clone()
	r, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(s, before) {
		t.Fatal("investment execution mutated its input")
	}
	var macro [3]EconomicAction
	for j := range macro {
		macro[j] = EconomicAction{ExecuteShare: 1, Quality: 1, Competence: 1, LoanRequest: 1}
	}
	want, err := AdvanceEconomy(s.Economy, 0, macro, &m.Economy)
	if err != nil {
		t.Fatal(err)
	}
	for j := 0; j < 3; j++ {
		for k := 0; k < 7; k++ {
			economyClose(t, "legacy retention physical state", r.Next.Economy.Stocks[j][k], want.Next.Stocks[j][k], 1e-12)
		}
		cash := 0.
		for _, v := range r.Countries[j].Cash {
			cash += v
		}
		economyClose(t, "private cash conserves national consumption", cash, want.C[j], 1e-12)
		if r.Next.Year != 1 || r.Next.Countries[j].LastGDP != r.Countries[j].GDP {
			t.Fatal("completed GDP/year memory inconsistent")
		}
		if r.Next.ComparisonAvailable[j] {
			t.Fatal("no autonomous experiment cannot provide a learning comparison")
		}
		if err := r.Next.Countries[j].ValidateAgainstPhysical([3]float64{r.Next.Economy.Stocks[j][EconK], r.Next.Economy.Stocks[j][EconH], r.Next.Economy.Stocks[j][EconE]}); err != nil {
			t.Fatal(err)
		}
	}
}

func TestExecutionAggregateOracleSpecializationHasFullQuality(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	s.Countries[0].Oracle = [3]float64{.5, .25, .25}
	s.PerceivedOptimal[0] = s.Countries[0].Oracle
	for i := 0; i < 4; i++ {
		h := &s.Countries[0].Holders[i]
		d := i
		if d > 2 {
			d = 0
		}
		h.Allocation = [3]float64{}
		h.Allocation[d] = h.Control
		actions[0].Autonomy[i] = 1
		actions[0].OwnTargets[i] = [3]float64{}
		actions[0].OwnTargets[i][d] = 1
	}
	r, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	for _, q := range r.Countries[0].Ledger.DirectionConversion {
		if q != 1 {
			t.Fatal("individually specialized holders were penalized despite correct aggregate allocation")
		}
	}
	var macro [3]EconomicAction
	for j := range macro {
		macro[j] = EconomicAction{ExecuteShare: 1, Quality: 1, Competence: 1, LoanRequest: 1}
	}
	want, err := AdvanceEconomy(s.Economy, 0, macro, &m.Economy)
	if err != nil {
		t.Fatal(err)
	}
	for k := 0; k < 5; k++ {
		economyClose(t, "full aggregate conversion", r.Physical.NewProductive[0][k], want.NewProductive[0][k], 1e-12)
	}
}

func TestExecutionRetiresOldAssetsOnceWithoutSecondGDPPenalty(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	m.Parameters["asset_specificity"] = .5
	actions[0].CentralMove = 1
	actions[0].CentralTarget = [3]float64{1, 0, 0}
	r, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	var macro [3]EconomicAction
	for j := range macro {
		macro[j] = EconomicAction{ExecuteShare: 1, Quality: 1, Competence: 1, LoanRequest: 1}
	}
	macro[0].Quality = .65 + .35/3
	want, err := AdvanceEconomy(s.Economy, 0, macro, &m.Economy)
	if err != nil {
		t.Fatal(err)
	}
	retention := [3]float64{.96, .88, .95}
	for k := 0; k < 3; k++ {
		lost := s.Economy.Stocks[0][k] / 3
		economyClose(t, "retire old stock after one ordinary depreciation", r.Next.Economy.Stocks[0][k], want.Next.Stocks[0][k]-retention[k]*lost, 1e-12)
		total := 0.
		for _, v := range r.Countries[0].Ledger.RetiredAssets {
			total += v[k]
		}
		economyClose(t, "owner retirement receipt", total, lost, 1e-12)
	}
	economyClose(t, "no extra GDP-gap penalty", r.Countries[0].GDP, EconomicOutput(r.Next.Economy, 0, 1, &m.Economy), 1e-14)
	economyClose(t, "macro budget uses pre-retirement output", r.Physical.Y[0], EconomicOutput(s.Economy, 0, 0, &m.Economy), 1e-14)
}

func TestExecutionApprovedCompensationIsPrefundedAndConserved(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	actions[0].Compensations[1] = 10
	r, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	sum := 0.
	for i, h := range s.Countries[0].Holders {
		want := h.Control*r.Physical.C[0] - h.Control*10
		if i == 1 {
			want += 10
		}
		economyClose(t, "named payer and recipient", r.Countries[0].Cash[i], want, 1e-12)
		sum += r.Countries[0].Cash[i]
	}
	economyClose(t, "compensation creates no consumption", sum, r.Physical.C[0], 1e-12)
	if r.Countries[0].CompensationTotal != 10 {
		t.Fatal("approved promise was clipped")
	}
	m.Parameters["compensation_cap_fraction"] = 0
	if _, err = ExecuteInvestments(s, actions, &m, address); err == nil {
		t.Fatal("zero cap funded a positive offer")
	}
}

func TestExecutionIntegerVetoEventsBlockOnlyCommonProposal(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	m.Parameters["asset_specificity"] = .5
	s.Countries[0].Holders[0].Vetos = 2
	actions[0].CentralMove = 1
	actions[0].CentralTarget = [3]float64{1, 0, 0}
	actions[0].Compensations[1] = 1
	r, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	if !r.Countries[0].VetoBlocked || len(r.Countries[0].Ledger.VetoEvents) != 2 || r.Countries[0].CompensationTotal != 0 {
		t.Fatal("owned actual veto events did not block/revoke the common offer")
	}
	for i, h := range s.Countries[0].Holders {
		if r.Next.Countries[0].Holders[i].Allocation != h.Allocation {
			t.Fatal("blocked common proposal moved resources")
		}
	}
	if r.Countries[0].RentTotal <= 0 {
		t.Fatal("existing veto objects lost their funded rents")
	}
	actions[0].CentralApproved = false
	actions[0].Autonomy[1] = 1
	actions[0].OwnMove[1] = 1
	actions[0].OwnTargets[1] = [3]float64{0, 1, 0}
	r, err = ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	if r.Countries[0].VetoBlocked || len(r.Countries[0].Ledger.VetoEvents) != 0 || r.Next.Countries[0].Holders[1].Allocation[1] != .25 {
		t.Fatal("acquired veto blocked an independent owner's autonomous slice")
	}
}

func TestExecutionSabotageUsesProposedLossButRetiresRealizedMove(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	m.Parameters["asset_specificity"] = .5
	m.Parameters["sabotage_beta"] = .001
	actions[0].CentralMove = 1
	actions[0].CentralTarget = [3]float64{1, 0, 0}
	r, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	exec := r.Countries[0].Ledger.CentralExecution
	if exec <= 0 || exec >= 1 {
		t.Fatal("fixture did not exercise partial realized common execution")
	}
	for i, h := range s.Countries[0].Holders {
		economyClose(t, "realized e-adjusted resource move", r.Next.Countries[0].Holders[i].Allocation[1], (1-exec)*h.Allocation[1], 1e-12)
	}
	lost := 0.
	for _, v := range r.Countries[0].Ledger.RetiredAssets {
		lost += v[EconK]
	}
	economyClose(t, "only actual retired capital is lost", lost, exec*s.Economy.Stocks[0][EconK]/3, 1e-12)
}

func TestExecutionProgramFundingCutPersistsWithoutDeletingExposure(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	s.Countries[0].Holders[0].Exposure[1] = 100
	actions[0].CentralMove = 1
	actions[0].CentralTarget = [3]float64{1, 0, 0}
	r, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	h := r.Next.Countries[0].Holders[0]
	if h.Exposure[1] != 100 || h.ProgramFunding[1] != 0 || r.Countries[0].ProgramTotal != 0 {
		t.Fatal("program cut erased exposure or kept paying the cut program")
	}
	for j := 0; j < 3; j++ {
		actions[j] = DefaultInvestmentAction(r.Next.Countries[j])
	}
	next, err := ExecuteInvestments(r.Next, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	if next.Countries[0].ProgramTotal != 0 || next.Next.Countries[0].Holders[0].Exposure[1] != 100 {
		t.Fatal("a past funding cut vanished on the next retained year")
	}
	actions[0].CentralMove = 1
	actions[0].CentralTarget = [3]float64{0, 1, 0}
	restart, err := ExecuteInvestments(r.Next, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	if restart.Next.Countries[0].Holders[0].ProgramFunding[1] != 1 || restart.Countries[0].ProgramTotal != 100 {
		t.Fatal("explicit zero-row restart did not restore remembered claim")
	}
}

func TestExecutionSeniorShortfallsAndMaskPreserveCash(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	s.Countries[0].Holders[0].Exposure[0] = 1e9
	s.Countries[0].Holders[1].Vetos = 1
	r, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	if r.Countries[0].Ledger.CompensationCap != 0 || r.Countries[0].Ledger.ProgramShortfall[0] <= 0 {
		t.Fatal("senior obligations did not exhaust a known available funding cap")
	}
	sum := 0.
	for _, cash := range r.Countries[0].Cash {
		if cash < 0 {
			t.Fatal("senior claims overspent owner cash")
		}
		sum += cash
	}
	economyClose(t, "senior claims conserve consumption", sum, r.Physical.C[0], 1e-12)
	m.MechanismMask &^= 4
	r, err = ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	if r.Countries[0].ProgramTotal != 0 || r.Countries[0].RentTotal != 0 {
		t.Fatal("disabled lower-ossification ledger still paid claims/rents")
	}
}

func TestExecutionFundedAttributionAndLearningAvailability(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	for i := 0; i < 4; i++ {
		actions[0].Autonomy[i] = 1
		actions[0].OwnFollows[i] = i%2 == 0
		actions[0].OwnMove[i] = 1
		if i%2 == 0 {
			actions[0].OwnTargets[i] = s.Countries[0].Oracle
		} else {
			actions[0].OwnTargets[i] = [3]float64{1, 0, 0}
		}
	}
	r, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	if !r.Next.ComparisonAvailable[0] {
		t.Fatal("actual funded follower and own-plan experiments were not distinguishable")
	}
	for k := 0; k < 5; k++ {
		total := 0.
		for _, v := range r.Countries[0].Ledger.NewProductive {
			total += v[k]
		}
		economyClose(t, "all actual productive increments attributed exactly once", total, r.Physical.NewProductive[0][k], 1e-12)
	}
	for i := 0; i < 4; i++ {
		if r.Countries[0].AutonomousInvested[i] <= 0 || math.IsNaN(r.Countries[0].AutonomousReturns[i]) {
			t.Fatal("missing actual per-invested-resource return")
		}
	}
	for i, row := range r.Countries[0].InvestedByDirection {
		economyClose(t, "nominal direction spending sums to actual owned investment", row[0]+row[1]+row[2], r.Countries[0].Invested[i], 1e-12)
	}
	bad := actions
	bad[0].Autonomy = append([]float64(nil), actions[0].Autonomy...)
	bad[0].Autonomy[0] = 1.01
	if _, err = ExecuteInvestments(s, bad, &m, address); err == nil {
		t.Fatal("invalid resource fraction was silently accepted")
	}
}

func TestExecutionExpiredProgramNeedsExplicitFundedRenewal(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	s.Countries[0].Rule.Rights.Ts = 4
	s.Countries[0].Holders[0].Exposure[0] = 100
	s.Countries[0].Holders[0].Expiry[0] = 0
	r, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	if r.Countries[0].ProgramTotal != 0 || r.Next.Countries[0].Holders[0].Expiry[0] != 0 || r.Next.Countries[0].Holders[0].Exposure[0] != 100 {
		t.Fatal("ordinary retention silently renewed an expired claim or deleted its beneficiary")
	}
	actions[0].RenewPrograms = true
	r, err = ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	if r.Countries[0].ProgramTotal != 100 || r.Next.Countries[0].Holders[0].Expiry[0] != 4 {
		t.Fatal("approved funded common renewal did not restart the program deadline")
	}
	actions[0].CentralApproved = false
	r, err = ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	if r.Countries[0].ProgramTotal != 0 {
		t.Fatal("rejected common renewal paid an expired claim")
	}
	actions[0].Autonomy[0] = 1
	actions[0].OwnMove[0] = .5
	actions[0].OwnTargets[0] = [3]float64{1, 0, 0}
	r, err = ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	if r.Next.Countries[0].Holders[0].Expiry[0] != 4 || r.Countries[0].ProgramTotal != 100 {
		t.Fatal("funded own project could not renew its own program")
	}
}

func TestExecutionAuthorshipAndBeliefSeparateFromExperimentAvailability(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	leader := s.Countries[0].Leader
	actions[0].OwnFollows[leader] = true
	r, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	if !r.Next.Countries[0].Holders[leader].LastFollowed || !r.Next.Follows[0][leader] {
		t.Fatal("zero-autonomy leader lost its actual oracle allegiance")
	}
	if r.Next.ComparisonAvailable[0] || r.Countries[0].Followers[leader] || r.Countries[0].AutonomousInvested[leader] != 0 {
		t.Fatal("belief was mislabeled as a funded autonomous experiment")
	}
	if r.Next.Countries[0].ProgramAuthors != [3]uint64{} {
		t.Fatal("ordinary retention silently assigned personal authorship")
	}
	actions[0].RenewPrograms = true
	r, err = ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	for d := 0; d < 3; d++ {
		if r.Countries[0].CentralInvestedByDirection[d] <= 0 || r.Next.Countries[0].ProgramAuthors[d] != s.Countries[0].Holders[leader].Person {
			t.Fatal("funded accepted program renewal has no immutable author")
		}
	}
}
