package main

import (
	"encoding/json"
	"errors"
	"math"
	"reflect"
	"testing"
)

func annualFixture(t *testing.T) (SimulationState, *SimulationModel, AnnualOptions) {
	t.Helper()
	s, m, _, address := executionFixture(t)
	for key, value := range map[string]float64{
		"course_rate": 0, "course_shift_alpha": 2, "course_shift_beta": 2,
		"signal_noise_ratio": 0, "learning_scale": .05, "tenure_noise_rate": 0,
		"fear_bias_ratio": 0, "transparency_bias_ratio": 0, "fear_decay": .25,
		"imitation_eta": 0, "revision_nu": 0, "learning_tenure_scale": 8,
		"selection_rate": 0, "entrenchment_delta": 0, "beneficiary_creation": 0,
		"beneficiary_decay": 0, "veto_arrival": 0, "contest_m": 2,
		"purge_cost": .01, "purge_competence_loss": .1, "leader_choice_temperature": 0,
		"influence": 2, "office_value": 1,
	} {
		m.Parameters[key] = value
	}
	address.Namespace = "annual-test/actual"
	o := AnnualOptions{Mode: AnnualComponentMode, Address: address, Provider: AnnualValueProvider{
		ID: "explicit-zero-component-provider",
		Investment: func(v PlannerObservation, a InvestmentAction, c AnnualInvestmentValueContext) (float64, error) {
			return 0, nil
		},
		Power: func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) { return 0, nil },
	}}
	return s, &m, o
}

func annualAssertValueView(t *testing.T, v PlannerObservation, country, actor, year int, stage string) SimulationDecisionData {
	t.Helper()
	d, err := simulationObservationData(v)
	if err != nil {
		t.Fatal(err)
	}
	if d.Country != country || d.Actor != actor || d.Stage != stage || v.GlobalYear != year {
		t.Fatalf("wrong observer/stage/global-year boundary: %+v", v)
	}
	return d
}

func TestAnnualStagesUseCurrentYearAndOneSharedPhysicalTransition(t *testing.T) {
	s, m, o := annualFixture(t)
	before := s.Clone()
	investmentCalls, powerCalls := 0, 0
	o.Provider.Investment = func(v PlannerObservation, a InvestmentAction, c AnnualInvestmentValueContext) (float64, error) {
		annualAssertValueView(t, v, c.Country, c.Actor, s.Year, c.Stage)
		if !c.FutureAmendments || c.CandidateID == "" {
			t.Fatal("investment continuation lost its dynamic amendment/candidate contract")
		}
		investmentCalls++
		return 0, nil
	}
	o.Provider.Power = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		annualAssertValueView(t, v, c.Country, c.Actor, s.Year, "power")
		if !c.FutureAmendments || len(a.Baseline) != 0 || len(a.Proposed) != 0 {
			t.Fatal("power provider received private utility vectors or a frozen-amendment branch")
		}
		powerCalls++
		return 0, nil
	}
	r, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	if !r.NextReady || r.CompletedStage != 8 || !r.InvestmentCompleted || !r.UtilityCompleted || r.MacroTransitions != 1 || r.Next.Year != s.Year+1 || r.Prepared.Year != s.Year {
		t.Fatalf("annual stages or year counter incorrect: %+v", r)
	}
	if r.Scientific || r.Mode != AnnualComponentMode || investmentCalls == 0 || powerCalls == 0 {
		t.Fatal("component provider was promoted or stage callbacks were skipped")
	}
	if !reflect.DeepEqual(s, before) {
		t.Fatal("annual adapter mutated the caller's state")
	}
	want, err := ExecuteInvestments(r.Prepared, r.InvestmentActions, m, o.Address)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(r.Investment.Physical, want.Physical) || !reflect.DeepEqual(r.Next.Economy, want.Next.Economy) {
		t.Fatal("actual physics differs from one shared three-country execution")
	}
	for c := 0; c < 3; c++ {
		if !r.DecisionCompleted[c] || !r.PowerCompleted[c] || r.Next.Countries[c].Tenure != 1 {
			t.Fatal("country phase omitted or memories finalized more than once")
		}
	}
}

func TestAnnualReceiptContainsBothControlEndpointsWithoutChangingTheState(t *testing.T) {
	s, m, o := annualFixture(t)
	before := s.Clone()
	r, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	raw, err := json.Marshal(r)
	if err != nil {
		t.Fatal(err)
	}
	var receipt map[string]json.RawMessage
	if err = json.Unmarshal(raw, &receipt); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"ControlBefore", "ControlAfter"} {
		var records []struct {
			Year    int `json:"year"`
			Country int `json:"country"`
		}
		if err = json.Unmarshal(receipt[name], &records); err != nil || len(records) != 3 {
			t.Fatalf("annual receipt dropped mandatory control endpoint %s: %v", name, err)
		}
		wantYear := s.Year
		if name == "ControlAfter" {
			wantYear++
		}
		for c, record := range records {
			if record.Year != wantYear || record.Country != c {
				t.Fatalf("control snapshot has the wrong endpoint: %s %+v", name, record)
			}
		}
	}
	if !reflect.DeepEqual(s, before) {
		t.Fatal("passive control observations changed the caller state")
	}
}

func TestAnnualControlObservationDoesNotTurnTheReportingHorizonIntoATerminalYear(t *testing.T) {
	for _, year := range []int{60, 61} {
		s, m, o := annualFixture(t)
		s.Year = year
		for len(m.Economy.Growth) <= year+1 {
			m.Economy.Growth = append(m.Economy.Growth, m.Economy.Growth[len(m.Economy.Growth)-1])
		}
		for len(m.Economy.Supply) <= year {
			m.Economy.Supply = append(m.Economy.Supply, m.Economy.Supply[len(m.Economy.Supply)-1])
			m.Economy.GridCap = append(m.Economy.GridCap, m.Economy.GridCap[len(m.Economy.GridCap)-1])
		}
		r, err := AdvanceSimulationYear(s, m, o)
		if err != nil {
			t.Fatalf("passive reporting incorrectly terminated actual year%d: %v", year, err)
		}
		if !r.NextReady || r.Next.Year != year+1 {
			t.Fatal("post-report continuation lost its actual transition")
		}
		if r.ControlBeforeReady != (year == 60) || r.ControlAfterReady {
			t.Fatal("an out-of-report endpoint was falsely labelled as a declared observation")
		}
	}
}

func TestAnnualCountriesChooseAgainstCommonSnapshotsRegardlessOfOrder(t *testing.T) {
	s, m, o := annualFixture(t)
	for c := 0; c < 3; c++ {
		rule := s.Countries[c].Rule
		rule.Power.R = .67
		o.AmendmentRules[c] = []Institution{rule}
	}
	o.Provider.Investment = func(v PlannerObservation, a InvestmentAction, c AnnualInvestmentValueContext) (float64, error) {
		d := annualAssertValueView(t, v, c.Country, c.Actor, s.Year, c.Stage)
		for foreign := 0; foreign < 3; foreign++ {
			if foreign == c.Country {
				continue
			}
			for _, h := range d.Countries[foreign].Holders {
				if h.Autonomy != 0 {
					t.Fatal("later country saw an earlier country's actual rights choice")
				}
			}
		}
		if c.Stage == "rights" {
			sum := 0.
			for _, x := range a.Autonomy {
				sum += x
			}
			return sum, nil
		}
		return 0, nil
	}
	o.Provider.Power = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		d := annualAssertValueView(t, v, c.Country, c.Actor, s.Year, "power")
		for foreign := 0; foreign < 3; foreign++ {
			if foreign != c.Country && d.Countries[foreign].Rule != s.Countries[foreign].Rule {
				t.Fatal("country ordering disclosed an already executed foreign amendment")
			}
		}
		if a.Kind == "amend" {
			return 1, nil
		}
		return 0, nil
	}
	x, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	o.CountryOrder = []int{2, 0, 1}
	y, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(x.Next, y.Next) || !reflect.DeepEqual(x.CashAfter, y.CashAfter) || !reflect.DeepEqual(x.InvestmentActions, y.InvestmentActions) || !reflect.DeepEqual(x.Power, y.Power) {
		t.Fatal("calculation order changed actual annual outcomes")
	}
	for c := 0; c < 3; c++ {
		if x.Next.Countries[c].Rule.Power.R != .67 {
			t.Fatal("country-local approved amendment was lost during merge")
		}
	}
}

func TestAnnualRightsCallbackDoesNotReadOtherPrivateTypesOrChoices(t *testing.T) {
	s, m, o := annualFixture(t)
	record := func(input SimulationState) []string {
		out := []string{}
		opts := o
		opts.Provider.Investment = func(v PlannerObservation, a InvestmentAction, c AnnualInvestmentValueContext) (float64, error) {
			if c.Country == 0 && c.Actor == 0 && c.Stage == "rights" {
				raw, err := json.Marshal(struct {
					View    PlannerObservation
					Action  InvestmentAction
					Context AnnualInvestmentValueContext
				}{v, a, c})
				if err != nil {
					t.Fatal(err)
				}
				out = append(out, string(raw))
			}
			return 0, nil
		}
		if _, err := AdvanceSimulationYear(input, m, opts); err != nil {
			t.Fatal(err)
		}
		return out
	}
	x := record(s)
	other := s.Clone()
	other.Countries[0].Holders[1].Trust = 1
	other.Countries[0].Holders[1].Loyalty = 1
	other.Countries[0].Holders[1].OwnTarget = [3]float64{.1, .2, .7}
	y := record(other)
	if len(x) == 0 || !reflect.DeepEqual(x, y) {
		t.Fatal("rights callback or candidate identities leaked another actor's private target/trust/allegiance")
	}
}

func TestAnnualCallbackArgumentsAreDetachedFromStateAndCandidates(t *testing.T) {
	s, m, o := annualFixture(t)
	want, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	o.Provider.Investment = func(v PlannerObservation, a InvestmentAction, c AnnualInvestmentValueContext) (float64, error) {
		d := v.Data.(SimulationDecisionData)
		d.Countries[(c.Country+1)%3].Holders[0].Control = .9
		if len(d.Reports) > 0 {
			d.Reports[0] = 12345
		}
		for i := range a.Autonomy {
			a.Autonomy[i] = .875
			a.OwnTargets[i] = [3]float64{1, 0, 0}
		}
		return 0, nil
	}
	o.Provider.Power = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		d := v.Data.(SimulationDecisionData)
		d.Countries[(c.Country+1)%3].Holders[0].Control = .9
		if len(d.Reports) > 0 {
			d.Reports[0] = 12345
		}
		return 0, nil
	}
	got, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(got.Next, want.Next) || !reflect.DeepEqual(got.InvestmentActions, want.InvestmentActions) {
		t.Fatal("callback mutation changed actual state, later views or selected candidates")
	}
}

func TestAnnualPowerViewRetainsPreparedAdviceAndCurrentOwnOutcome(t *testing.T) {
	s, m, o := annualFixture(t)
	m.Parameters["signal_noise_ratio"] = .5
	s.LastAutonomousInvested[0][1], s.LastAutonomousInvested[0][2] = 10, 10
	s.LastAutonomousReturns[0][1], s.LastAutonomousReturns[0][2] = .91, .2
	s.LastAutonomousFollowers[0][1] = true
	s.Countries[0].Holders[1].LastReturn = 999
	expected, err := PrepareSimulationYear(s, m, o.Address)
	if err != nil {
		t.Fatal(err)
	}
	if !expected.ComparisonAvailable[0] {
		t.Fatal("fixture did not prepare a previous-experiment comparison")
	}
	seen := false
	o.Provider.Power = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if c.Country == 0 && c.Actor == 1 {
			seen = true
			d := annualAssertValueView(t, v, 0, 1, s.Year, "power")
			if !reflect.DeepEqual(d.Reports, expected.Reports[0][1]) || d.OwnSignal != expected.ObservedAdvantage[0][1] || d.ComparisonAvailable != expected.ComparisonAvailable[0] {
				t.Fatal("power stage redrew or mixed the earlier private advice packet")
			}
			if d.OwnAutonomousReturn != .91 || d.OwnAutonomousInvested != 10 || d.Countries[0].AutonomousExperimentPersons[1] != s.Countries[0].Holders[1].Person {
				t.Fatal("power stage relabeled the prior completed experiment")
			}
			if d.Own.LastReturn == 999 || d.Own.LastInvested <= 0 {
				t.Fatal("power actor did not observe its own current realized outcome")
			}
		}
		return 0, nil
	}
	if _, err = AdvanceSimulationYear(s, m, o); err != nil {
		t.Fatal(err)
	}
	if !seen {
		t.Fatal("power-stage observer was never evaluated")
	}
}

func TestAnnualProductionCannotBeUnlockedBySelfCertifiedFixture(t *testing.T) {
	s, m, o := annualFixture(t)
	calls := 0
	o.Mode = AnnualProductionMode
	o.Gates = AnnualReadiness{FiniteDomainCertified: true, NumericalAuditPassed: true, EvidenceID: "fixture-claims-ready"}
	o.Provider.Evidence = AnnualProviderEvidence{PosteriorCalibrated: true, ContinuationValidated: true, EvidenceID: "fixture-claims-calibrated"}
	o.Provider.Investment = func(v PlannerObservation, a InvestmentAction, c AnnualInvestmentValueContext) (float64, error) {
		calls++
		return 0, nil
	}
	for c := 0; c < 3; c++ {
		o.AmendmentRules[c] = []Institution{s.Countries[c].Rule}
	}
	r, err := AdvanceSimulationYear(s, m, o)
	if !errors.Is(err, ErrSimulationPosteriorUncalibrated) || r.InvestmentCompleted || r.NextReady || r.CompletedStage != 0 || calls != 0 {
		t.Fatalf("test provider bypassed the real production posterior gate: %+v %v", r, err)
	}
}

func TestAnnualLaterFailuresRetainActualFiscalObservationWithoutFinalOutcome(t *testing.T) {
	for _, stage := range []string{"power", "memories"} {
		t.Run(stage, func(t *testing.T) {
			s, m, o := annualFixture(t)
			before := s.Clone()
			failure := errors.New("fixture power continuation failed")
			if stage == "power" {
				o.Provider.Power = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
					if c.Country == 1 {
						return 0, failure
					}
					return 0, nil
				}
			} else {
				m.Parameters["learning_scale"] = 0
			}
			r, err := AdvanceSimulationYear(s, m, o)
			if err == nil || !r.InvestmentCompleted || r.MacroTransitions != 1 || r.NextReady || r.FailedStage != stage || r.Investment.Physical.Y[0] <= 0 {
				t.Fatalf("lost completed actual fiscal transition or fabricated a final outcome: %+v %v", r, err)
			}
			if stage == "power" {
				if !errors.Is(err, failure) || r.CompletedStage != 6 || r.FailedCountry != 1 || !r.PowerCompleted[0] || r.PowerCompleted[1] {
					t.Fatal("power partial-stage receipt is inaccurate")
				}
			} else if r.CompletedStage != 7 || !r.UtilityCompleted {
				t.Fatal("memory failure lost completed cash utility")
			}
			if !reflect.DeepEqual(s, before) {
				t.Fatal("failed annual adapter mutated the input")
			}
		})
	}
}

func TestAnnualDecisionFailureDoesNotInventFiscalObservation(t *testing.T) {
	s, m, o := annualFixture(t)
	failure := errors.New("fixture decision failure")
	o.Provider.Investment = func(v PlannerObservation, a InvestmentAction, c AnnualInvestmentValueContext) (float64, error) {
		return 0, failure
	}
	r, err := AdvanceSimulationYear(s, m, o)
	if !errors.Is(err, failure) || r.CompletedStage != 2 || r.InvestmentCompleted || r.MacroTransitions != 0 || r.NextReady {
		t.Fatalf("pre-execution decision error produced a fiscal observation: %+v %v", r, err)
	}
}

func TestAnnualPowerCostsAndOfficeBelongToTheirExecutedYear(t *testing.T) {
	s, m, o := annualFixture(t)
	s.Countries[0].Tenure = 3
	s.Countries[0].Rule.Power.Se = .3
	s.Countries[0].Rule.Power.Tau = 4
	o.Provider.Power = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if c.Country == 0 && a.Kind == "election" && a.Target == 1 {
			return 10, nil
		}
		if c.Country == 0 && a.Kind == "emergency_grant" {
			return 1, nil
		}
		return 0, nil
	}
	r, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	if r.Next.Countries[0].Leader != 1 || r.Next.Countries[0].EmergencyRemaining != 4 {
		t.Fatal("scheduled selection and funded delegation were not composed")
	}
	wantCost := PowerDelegationCostBudget * r.Investment.Physical.B0[0]
	economyClose(t, "one funded delegation cost", r.Power[0].TotalCashCost, wantCost, 1e-12)
	paid := 0.
	for i, h := range r.Investment.Next.Countries[0].Holders {
		cash := r.Investment.Countries[0].Cash[i] - r.Power[0].CashCosts[i]
		economyClose(t, "power costs debited once", r.CashAfter[0][i], cash, 1e-12)
		paid += r.CashAfter[0][i]
		office := 0.
		if i == s.Countries[0].Leader {
			office = m.Parameters["office_value"]
		}
		want := cash + m.Normalization.InitialScale*(m.Parameters["influence"]*h.Control+office) - r.Investment.Countries[0].AttachmentCost[i]
		economyClose(t, "executed-year office and control", r.RawUtility[0][i], want, 1e-12)
		economyClose(t, "current global-year deflator", r.Utility[0][i], want/m.Normalization.InitialScale, 1e-12)
	}
	economyClose(t, "national cash after actual power costs", paid, r.Investment.Physical.C[0]-wantCost, 1e-12)
}

func TestAnnualSuccessfulPurgeFinalizesFearAndIdentityOnce(t *testing.T) {
	s, m, o := annualFixture(t)
	s.Countries[0].Rule.Power.Purge = true
	s.Countries[0].Fear = .7
	oldPerson := s.Countries[0].Holders[1].Person
	o.Provider.Power = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if c.Country == 0 && a.Kind == "purge" && a.Target == 1 {
			return 10, nil
		}
		return 0, nil
	}
	found := false
	for path := uint64(0); path < 256; path++ {
		a := o.Address
		a.Path = path
		a.Country = 0
		a.Year = s.Year
		a.Actor = oldPerson
		a.Event = "power/purge/contest"
		a.Index = 0
		if AddressedUniform(a) < .5 {
			o.Address.Path = path
			found = true
			break
		}
	}
	if !found {
		t.Fatal("component fixture did not find a successful addressed contest")
	}
	r, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	p := r.Next.Countries[0]
	if r.Power[0].PurgeCount != 1 || p.Holders[1].Person == oldPerson || p.Tenure != 1 {
		t.Fatal("successful head replacement or once-only tenure update lost")
	}
	economyClose(t, "fear decay then fresh purge shock", p.Fear, .7*(1-m.Parameters["fear_decay"])+1, 1e-14)
	for _, h := range p.Holders {
		want := h.BaseCompetence * (1 - m.Parameters["purge_competence_loss"])
		want += PowerCompetenceRecovery * (h.BaseCompetence - want)
		economyClose(t, "one competence recovery", h.Competence, want, 1e-13)
	}
	if r.Next.LastAutonomousPersons[0][1] != oldPerson {
		t.Fatal("successor overwrote the recorded experiment performer")
	}
	if _, err = ProjectSimulation(r.Next, 0, 1, "boundary"); !errors.Is(err, ErrStaleSimulationPrivatePacket) {
		t.Fatal("successor received the predecessor's private observation packet")
	}
	if math.IsNaN(r.Utility[0][1]) {
		t.Fatal("completed cash utility missing after replacement")
	}
	prepared, err := PrepareSimulationYear(r.Next, m, o.Address)
	if err != nil {
		t.Fatal(err)
	}
	successor, err := ProjectSimulation(prepared, 0, 1, "rights")
	if err != nil {
		t.Fatal(err)
	}
	data := successor.Data.(SimulationDecisionData)
	if len(data.PrivateHistory()) != 0 || data.Own.Person != p.Holders[1].Person {
		t.Fatal("purged predecessor's history was visible to their successor")
	}
	public := data.PublicHistory()
	var purge struct {
		Success       bool
		ReplacedHeads []PowerHeadReplacement
	}
	if len(public) == 0 || json.Unmarshal([]byte(public[len(public)-1].Payload), &purge) != nil ||
		!purge.Success || len(purge.ReplacedHeads) != 1 || purge.ReplacedHeads[0].OldPerson != oldPerson {
		t.Fatal("successor lost the public replacement event")
	}
	continuing, err := ProjectSimulation(prepared, 0, p.Leader, "rights")
	if err != nil || len(continuing.Data.(SimulationDecisionData).PrivateHistory()) == 0 {
		t.Fatal("surviving officeholder lost their private prefix", err)
	}
}
