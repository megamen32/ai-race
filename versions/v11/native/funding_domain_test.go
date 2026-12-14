package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"testing"
)

type debtProbeWorld struct {
	ID         string             `json:"id"`
	Parameters map[string]float64 `json:"parameters"`
	VectorSHA  string             `json:"vector_sha256"`
}
type debtProbeFunding struct {
	Country                                                                     int
	GDP, OldDomestic, OldExternal, BaseBudget, DomesticService, ExternalService float64
	BorrowingRoom, NewDomestic, NetProjectEnvelope                              float64
	NationalResourcesAfterOrdinary, ResourcesAfterOrdinaryAndDebtService        float64
	HouseholdCashBeforeUnfundedProjectTopup                                     float64
}
type debtProbeYear struct {
	Year                                 int
	Prepared                             SimulationState
	Actions                              [3]InvestmentAction
	Funding                              [3]debtProbeFunding `json:"legacy_principal_only_diagnostic"`
	EndEconomy                           *Economy            `json:",omitempty"`
	ActualGDP, ActualConsumption         [3]float64
	AmendedFunding                       [3]FundingReceipt
	Error, ErrorStage                    string                       `json:",omitempty"`
	FailedState                          *SimulationState             `json:",omitempty"`
	ControlDiagnostics                   []debtProbeControlDiagnostic `json:",omitempty"`
	ControlTransfers                     [3]ControlTransferAudit
	LegalFiniteGridActions               bool
	TargetsAreFrozenOwnOrCurrentOracle   bool
	PowerRetentionHasNoMandatoryElection bool
}
type debtProbeLegacyPrefixComparison struct {
	HistoricalSourceCommit, HistoricalWitness, Interpretation                          string
	OriginalGDP, CorrectedGDP, AbsoluteChange, RelativeChange, FormerRelativeTolerance float64
	MatchesFormerTolerance                                                             bool
	FirstActivationYear, FirstActivationCountry                                        int
}
type debtProbeReceipt struct {
	LegacyPrefixComparison                                                           debtProbeLegacyPrefixComparison
	Schema, Interpretation, EconomicSHA, WorldsSHA                                   string
	Status                                                                           string
	CompletedYears, ExecutedYears, ActivationCount, AmendmentPathCount, ArrearsCount int
	FailureYear                                                                      int
	FailureStage, Failure                                                            string `json:",omitempty"`
	TriggerYears                                                                     [3][]int
	MinimumConsumption                                                               [3]*float64
	MaximumFiscalResidual, MaximumLiabilityResidual, MaximumOwnerCashResidual        float64
	FiscalPath                                                                       FiscalPathTelemetry
	FiscalFrequencies                                                                FiscalFrequencyReport
	FiscalMetrics                                                                    map[string]float64
	ControlPath                                                                      ControlPathTelemetry
	ControlWidth                                                                     ControlWidthReport
	SourceHashes                                                                     map[string]string
	World                                                                            debtProbeWorld
	Address                                                                          RandomAddress
	Rules                                                                            [3]Institution
	Initial                                                                          SimulationState
	RetainedYears, SearchedAddressesPerWorld                                         int
	ExactReplay                                                                      bool
	Years                                                                            []debtProbeYear
}

func debtProbeSHA(raw []byte) string { h := sha256.Sum256(raw); return hex.EncodeToString(h[:]) }
func debtProbeFundingAt(s SimulationState, m *SimulationModel, c int) debtProbeFunding {
	constants := m.Economy.Constants
	old := s.Economy.Stocks[c]
	r := debtProbeFunding{Country: c, GDP: EconomicOutput(s.Economy, c, s.Year, &m.Economy), OldDomestic: old[EconLD], OldExternal: old[EconLE]}
	r.BaseBudget = constants[EconFund] * r.GDP
	r.DomesticService = (constants[EconRD] + constants[EconAmort]) * old[EconLD]
	r.ExternalService = (constants[EconRE] + constants[EconAmort]) * old[EconLE]
	r.BorrowingRoom = math.Max(constants[EconDebtCap]*r.GDP-(1-constants[EconAmort])*(old[EconLD]+old[EconLE]), 0)
	r.NewDomestic = math.Min(r.BaseBudget, r.BorrowingRoom)
	r.NetProjectEnvelope = r.BaseBudget + r.NewDomestic - r.DomesticService - r.ExternalService
	r.NationalResourcesAfterOrdinary = (1-m.Economy.Country[c][EconOrdinary])*r.GDP - r.ExternalService
	r.ResourcesAfterOrdinaryAndDebtService = (1-m.Economy.Country[c][EconOrdinary])*r.GDP - r.DomesticService - r.ExternalService
	r.HouseholdCashBeforeUnfundedProjectTopup = (1-m.Economy.Country[c][EconOrdinary])*r.GDP - r.BaseBudget - r.NewDomestic + r.DomesticService
	return r
}

func debtProbeCheckLegal(before, initial SimulationState, actions [3]InvestmentAction, retained int) error {
	for c, p := range before.Countries {
		if p.Rule.Family() != "T" || p.Rule.Power.Te != 0 || p.EmergencyRemaining != 0 || p.EmergencyCaptured {
			return fmt.Errorf("power-retention history has an unhandled mandatory turnover")
		}
		a := actions[c]
		if err := investmentValidateAction(p, a, true); err != nil {
			return err
		}
		if !a.CentralApproved || a.CentralMove != 0 || a.RenewPrograms || a.CentralTarget != p.Oracle || a.Transparency != p.Transparency {
			return fmt.Errorf("stress schedule changed the common program or institutional action")
		}
		for i, h := range p.Holders {
			if h.ID != initial.Countries[c].Holders[i].ID || h.Person != initial.Countries[c].Holders[i].Person || h.OwnTarget != initial.Countries[c].Holders[i].OwnTarget {
				return fmt.Errorf("stress schedule manufactured identity or private plan")
			}
			if !stateGrid(a.Autonomy[i], 0, .25, .5, .75, 1) || !stateGrid(a.OwnMove[i], 0, .25, .5, .75, 1) || a.Compensations[i] != 0 {
				return fmt.Errorf("stress action is outside the declared finite grid or has a payment")
			}
			target := h.OwnTarget
			if before.Follows[c][i] {
				target = p.Oracle
			}
			if a.OwnTargets[i] != target || a.OwnFollows[i] != before.Follows[c][i] {
				return fmt.Errorf("stress action did not use its actual addressed own/oracle choice")
			}
			if before.Year < retained {
				if a.OwnMove[i] != 0 {
					return fmt.Errorf("warmup did not retain allocation")
				}
			} else if a.Autonomy[i] != 1 || a.OwnMove[i] != 1 {
				return fmt.Errorf("post-warmup action differs from declared stress schedule")
			}
		}
	}
	return nil
}

// Diagnostic strings retain subnormal/nonfinite intermediate values without
// making an otherwise useful failed receipt impossible to encode as JSON.
type debtProbeControlOwner struct {
	Owner                                                                          uint64
	Control, Return                                                                float64
	Score, LogWeightedScore, LegacyScaledWeight, ProposedControl, LogSumExpControl string
}
type debtProbeControlDiagnostic struct {
	Country, Leader                                                                                       int
	OldMass, ProposedMass, OldLeaderControl, ProposedLeaderControl, MaximumScore, MaximumLogWeightedScore string
	SelectionError, ApplicationError                                                                      string `json:",omitempty"`
	Owners                                                                                                []debtProbeControlOwner
}

func debtProbeSelectionDiagnostics(s SimulationState, inv InvestmentResult, m *SimulationModel) []debtProbeControlDiagnostic {
	out := make([]debtProbeControlDiagnostic, 3)
	format := func(v float64) string { return fmt.Sprintf("%.17g", v) }
	rate := m.Param("selection_rate")
	for c, p := range s.Countries {
		d := debtProbeControlDiagnostic{Country: c, Leader: p.Leader, OldLeaderControl: format(p.Holders[p.Leader].Control)}
		records := make([]ControlRecord, len(p.Holders))
		total, maxScore, maxWeighted := 0., math.Inf(-1), math.Inf(-1)
		for i, h := range p.Holders {
			records[i] = ControlRecord{h.ID, h.Control, inv.Countries[c].Returns[i]}
			total += h.Control
			if h.Control > 0 {
				score := rate * records[i].Return
				maxScore = math.Max(maxScore, score)
				maxWeighted = math.Max(maxWeighted, math.Log(h.Control)+score)
			}
		}
		d.OldMass, d.MaximumScore, d.MaximumLogWeightedScore = format(total), format(maxScore), format(maxWeighted)
		_, r, err := SelectControl(records, rate)
		if err != nil {
			d.SelectionError = err.Error()
		} else {
			_, err = ApplyControlReceipt(p, r)
			if err != nil {
				d.ApplicationError = err.Error()
			}
		}
		denominator := 0.
		for _, h := range records {
			if h.Control > 0 {
				denominator += math.Exp(math.Log(h.Control) + rate*h.Return - maxWeighted)
			}
		}
		newTotal := 0.
		for _, h := range records {
			score := rate * h.Return
			weighted := math.Inf(-1)
			legacy, stable := 0., 0.
			if h.Control > 0 {
				weighted = math.Log(h.Control) + score
				legacy = h.Control * math.Exp(score-maxScore)
				stable = total * math.Exp(weighted-maxWeighted) / denominator
			}
			next := r.New[h.Owner]
			newTotal += next
			d.Owners = append(d.Owners, debtProbeControlOwner{h.Owner, h.Control, h.Return, format(score), format(weighted), format(legacy), format(next), format(stable)})
		}
		d.ProposedMass, d.ProposedLeaderControl = format(newTotal), format(r.New[p.Holders[p.Leader].ID])
		out[c] = d
	}
	return out
}

// The historical failure receipt is immutable. This separate authorized replay
// continues the same legal c022/path2 history under the explicit funding rule.
// One completed history is neither a regime study nor a G_FINITE certificate.
func TestFundingAuthorizedC022HistoryCompletes60Years(t *testing.T) {
	source := os.Getenv("V11_DEBT_SOURCE")
	if source == "" {
		source = filepath.Clean("../../..")
	}
	output := os.Getenv("V11_DEBT_RECEIPT")
	if output == "" {
		output = filepath.Join(t.TempDir(), "authorized-funding-replay.json")
	}
	economicRaw, err := os.ReadFile(filepath.Join(source, "versions/v11/inputs/economic-input.json"))
	if err != nil {
		t.Fatal(err)
	}
	worldsRaw, err := os.ReadFile(filepath.Join(source, "versions/v11/worlds.json"))
	if err != nil {
		t.Fatal(err)
	}
	var economic struct {
		Initial Economy      `json:"initial"`
		Model   EconomyModel `json:"model"`
	}
	if err = json.Unmarshal(economicRaw, &economic); err != nil {
		t.Fatal(err)
	}
	var worlds struct {
		Populations struct {
			Confirmation []debtProbeWorld `json:"confirmation"`
		} `json:"populations"`
	}
	if err = json.Unmarshal(worldsRaw, &worlds); err != nil {
		t.Fatal(err)
	}
	var world debtProbeWorld
	for _, candidate := range worlds.Populations.Confirmation {
		if candidate.ID == "c022" {
			world = candidate
		}
	}
	if world.ID == "" {
		t.Fatal("frozen c022 missing")
	}
	if debtProbeSHA(economicRaw) != "3b8fa10a033454716d9c467972e05df0f05293efde67503a9835010d08d24dbe" || world.VectorSHA != "8d3f6e0918cb0644be9ebb9f449169edf62d4ef0182605deaf71ef68fc99ed65" {
		t.Fatal("canonical economic input or frozen c022 vector changed")
	}
	params := map[string]float64{}
	for k, v := range world.Parameters {
		params[k] = v
	}
	params["compensation_cap_fraction"] = .1
	model := SimulationModel{Economy: economic.Model, Parameters: params, Normalization: FrozenUtilityNormalization(), WorldID: world.ID, Years: 60, MechanismMask: 63, LeaderPerfectCountry: -1}
	rule := Institution{Power: PowerRuleSpec{S: .3, R: 0, Te: 0, Selector: "all_holders"}, Rights: RightsRuleSpec{QA: .67, Blocker: "none"}}
	rules := [3]Institution{rule, rule, rule}
	address := RandomAddress{Namespace: "v11/legal-project-funding-support-check", World: world.ID, Path: 2}
	s, err := InitializeSimulation(economic.Initial, [3]int{4, 4, 4}, rules, &model, address)
	if err != nil {
		t.Fatal(err)
	}
	initialFamilies := [3]string{rules[0].Family(), rules[1].Family(), rules[2].Family()}
	fiscal, err := NewFiscalTelemetry("funding-domain-c022", world.ID, address.Namespace, "2", initialFamilies)
	if err != nil {
		t.Fatal(err)
	}
	control, err := NewControlTelemetry("funding-domain-c022", world.ID, address.Namespace, "2", s)
	if err != nil {
		t.Fatal(err)
	}
	hashes := map[string]string{}
	for _, name := range []string{"economy.go", "funding.go", "funding_domain_test.go", "execution.go", "mechanisms.go", "model.go", "state.go", "utility.go", "dynamics.go", "power.go", "fiscal_telemetry.go", "fiscal_execution.go", "control_telemetry.go"} {
		raw, e := os.ReadFile(name)
		if e != nil {
			t.Fatal(e)
		}
		hashes[name] = debtProbeSHA(raw)
	}
	receipt := debtProbeReceipt{Schema: "v11-authorized-funding-replay/3", Interpretation: "Exact previously admissible stress-action history continued under the approved domestic current-income/arrears rule; no probability, optimality or global-domain certificate claim. ExecutedYears retains paid country-years even when later stage8 fails; CompletedYears requires successful finalization. ControlPath adds passive initial and fully finalized control endpoints; it does not introduce a floor or change dynamics.", EconomicSHA: debtProbeSHA(economicRaw), WorldsSHA: debtProbeSHA(worldsRaw), SourceHashes: hashes, World: world, Address: address, Rules: rules, Initial: s.Clone(), RetainedYears: 8, SearchedAddressesPerWorld: 1, ExactReplay: true, Status: "running", FailureYear: -1}
	for c := 0; c < 3; c++ {
		receipt.TriggerYears[c] = []int{}
	}
	save := func() {
		receipt.FiscalPath = fiscal.Snapshot()
		receipt.ControlPath = control.Snapshot()
		var e error
		receipt.ControlWidth, e = AggregateControlTelemetry([]ControlPathTelemetry{receipt.ControlPath})
		if e != nil {
			t.Fatal(e)
		}
		receipt.FiscalFrequencies, e = AggregateFiscalTelemetry([]FiscalPathTelemetry{receipt.FiscalPath})
		if e != nil {
			t.Fatal(e)
		}
		receipt.FiscalMetrics, e = FiscalNumericMetrics(receipt.FiscalPath)
		if e != nil {
			t.Fatal(e)
		}
		raw, e := json.MarshalIndent(receipt, "", "  ")
		if e != nil {
			t.Fatal(e)
		}
		raw = append(raw, '\n')
		f, e := os.OpenFile(output, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
		if e != nil {
			t.Fatal(e)
		}
		if _, e = f.Write(raw); e != nil {
			f.Close()
			t.Fatal(e)
		}
		if e = f.Close(); e != nil {
			t.Fatal(e)
		}
	}
	fail := func(row *debtProbeYear, year int, stage string, cause error, candidate *SimulationState) {
		receipt.Status, receipt.FailureYear, receipt.FailureStage, receipt.Failure = "failed", year, stage, cause.Error()
		if row != nil {
			row.Error, row.ErrorStage = cause.Error(), stage
			if candidate != nil {
				copy := candidate.Clone()
				row.FailedState = &copy
			}
			receipt.Years = append(receipt.Years, *row)
		}
		if fiscal.Snapshot().Status == "open" {
			if e := fiscal.Finish(fmt.Sprintf("year%d/%s: %v", year, stage, cause)); e != nil {
				t.Fatal(e)
			}
		}
		if control.Snapshot().Status == "open" {
			if e := control.Finish(fmt.Sprintf("year%d/%s: %v", year, stage, cause)); e != nil {
				t.Fatal(e)
			}
		}
		save()
		t.Fatalf("authorized replay failed at year%d stage=%s: %v; receipt=%s", year, stage, cause, output)
	}
	firstYear, firstCountry := -1, -1
	for year := 0; year < 60; year++ {
		address.Year = year
		before, e := PrepareSimulationYear(s, &model, address)
		row := debtProbeYear{Year: year, Prepared: before.Clone()}
		if e != nil {
			fail(&row, year, "prepare", e, &before)
		}
		for c, p := range before.Countries {
			a := DefaultInvestmentAction(p)
			for i, h := range p.Holders {
				a.OwnFollows[i] = before.Follows[c][i]
				a.OwnTargets[i] = h.OwnTarget
				if a.OwnFollows[i] {
					a.OwnTargets[i] = p.Oracle
				}
				if year >= 8 {
					a.Autonomy[i] = 1
					a.OwnMove[i] = 1
				}
			}
			row.Actions[c] = a
			row.Funding[c] = debtProbeFundingAt(before, &model, c)
		}
		if e = debtProbeCheckLegal(before, receipt.Initial, row.Actions, 8); e != nil {
			fail(&row, year, "action_legality", e, &before)
		}
		row.LegalFiniteGridActions, row.TargetsAreFrozenOwnOrCurrentOracle, row.PowerRetentionHasNoMandatoryElection = true, true, true
		inv, e := ExecuteInvestments(before, row.Actions, &model, address)
		if e != nil {
			fail(&row, year, "execute", e, &inv.Next)
		}
		receipt.ExecutedYears++
		row.EndEconomy = &inv.Next.Economy
		row.AmendedFunding = inv.Physical.Funding
		for c := 0; c < 3; c++ {
			row.ActualGDP[c], row.ActualConsumption[c] = inv.Countries[c].GDP, inv.Countries[c].Consumption
		}
		if e = RecordInvestmentFiscalYear(fiscal, before, inv); e != nil {
			fail(&row, year, "fiscal_telemetry", e, &inv.Next)
		}
		for c := 0; c < 3; c++ {
			f := inv.Physical.Funding[c]
			if !f.LegacyBranch {
				receipt.AmendmentPathCount++
			}
			if f.ProjectBudgetBeforeLevy < 0 {
				receipt.ActivationCount++
				receipt.TriggerYears[c] = append(receipt.TriggerYears[c], year)
				if firstYear < 0 {
					firstYear, firstCountry = year, c
				}
			}
			if f.ArrearsAfter > 0 {
				receipt.ArrearsCount++
			}
			cash := inv.Countries[c].Consumption
			if receipt.MinimumConsumption[c] == nil || cash < *receipt.MinimumConsumption[c] {
				value := cash
				receipt.MinimumConsumption[c] = &value
			}
			ownerCash := 0.
			for _, value := range inv.Countries[c].Cash {
				ownerCash += value
			}
			receipt.MaximumOwnerCashResidual = math.Max(receipt.MaximumOwnerCashResidual, math.Abs(ownerCash-inv.Physical.C[c])/math.Max(1, math.Abs(inv.Physical.C[c])))
			receipt.MaximumFiscalResidual = math.Max(receipt.MaximumFiscalResidual, inv.Physical.FiscalError)
			receipt.MaximumLiabilityResidual = math.Max(receipt.MaximumLiabilityResidual, f.LiabilityResidual)
			if f.ServicePaid > f.PaidFromProjectFund+f.Levy+1e-10 || f.Levy > f.PreDebtCash+1e-10 || f.LiabilityResidual > 1e-10 || inv.Physical.FiscalError > 1e-10 {
				fail(&row, year, "funding_conservation", fmt.Errorf("unfunded service/liability residual in country%d", c), &inv.Next)
			}
			if f.ProjectBudgetBeforeLevy < 0 && (inv.Physical.J[c] != 0 || inv.Physical.O[c] != 0 || inv.Physical.T[c] != 0) {
				fail(&row, year, "funding_seniority", fmt.Errorf("country%d shortfall financed a project or legacy COMP", c), &inv.Next)
			}
		}
		s, e = FinalizeSimulationMemories(before, inv.Next, inv, &model, address, [3]int{})
		row.ControlTransfers = s.LastControlTransfers
		if e != nil {
			row.ControlDiagnostics = debtProbeSelectionDiagnostics(inv.Next, inv, &model)
			fail(&row, year, "finalize", e, &s)
		}
		if e = control.RecordState(s); e != nil {
			fail(&row, year, "control_telemetry", e, &s)
		}
		receipt.Years = append(receipt.Years, row)
		receipt.CompletedYears++
	}
	if firstYear != 15 || firstCountry != 1 {
		fail(nil, 60, "legacy_prefix", fmt.Errorf("known legacy prefix changed: first activation year/country=%d/%d", firstYear, firstCountry), &s)
	}
	witness := receipt.Years[15].AmendedFunding[1].GDP
	receipt.LegacyPrefixComparison = debtProbeLegacyPrefixComparison{HistoricalSourceCommit: "6b6ef4c", HistoricalWitness: "out/v11/debt-probe/reachable-deficit.json", Interpretation: "The historical scalar was produced by the now-demonstrably corrupt ownership transfer. Its immutable source remains evidence of the project-envelope gap, not an equality target for corrected political arithmetic. Macro/fiscal fixed-action parity is a separate immutable-fixture contract.", OriginalGDP: 6819.3109383720666, CorrectedGDP: witness, AbsoluteChange: witness - 6819.3109383720666, RelativeChange: (witness - 6819.3109383720666) / 6819.3109383720666, FormerRelativeTolerance: 1e-12, MatchesFormerTolerance: math.Abs(witness-6819.3109383720666) <= 1e-12*math.Max(1, math.Abs(witness)), FirstActivationYear: firstYear, FirstActivationCountry: firstCountry}
	if receipt.MaximumOwnerCashResidual > 1e-10 {
		fail(nil, 60, "owner_cash_conservation", fmt.Errorf("owner cash no longer sums to actual aggregate consumption"), &s)
	}
	if err = fiscal.Finish(""); err != nil {
		fail(nil, 60, "fiscal_completion", err, &s)
	}
	if err = control.Finish(""); err != nil {
		fail(nil, 60, "control_completion", err, &s)
	}
	receipt.Status = "completed_60_years"
	save()
	if !receipt.FiscalFrequencies.AllPathsComplete || len(receipt.FiscalPath.Records) != 180 || len(receipt.FiscalMetrics) != 255 {
		t.Fatal("completed diagnostic dropped a country-year or a declared numeric field")
	}
	if !receipt.ControlWidth.AllPathsComplete || len(receipt.ControlPath.Records) != 183 {
		t.Fatal("completed diagnostic dropped an initial or finalized control endpoint")
	}
	t.Logf("Authorized c022/path2 completed60 years; trigger years=%v; intervention country-years=%d, arrears country-years=%d, max fiscal/liability/owner residuals=%.5g/%.5g/%.5g; receipt=%s", receipt.TriggerYears, receipt.ActivationCount, receipt.ArrearsCount, receipt.MaximumFiscalResidual, receipt.MaximumLiabilityResidual, receipt.MaximumOwnerCashResidual, output)
}
