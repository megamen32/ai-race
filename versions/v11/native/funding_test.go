package main

import (
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"testing"
)

func fundingInput() DomesticFundingInput {
	return DomesticFundingInput{GDP: 100, OrdinaryInvestment: 20, BaseProjectBudget: 2, InterestRate: .04, AmortizationRate: .12, DebtCapRatio: .08421052631578947, LoanRequest: 1, ExecuteShare: 1}
}

func TestFundingProjectBudgetPaysFirstThenCurrentIncomeLevy(t *testing.T) {
	in := fundingInput()
	in.Principal = 15
	r, err := CalculateDomesticFunding(in)
	if err != nil {
		t.Fatal(err)
	}
	if r.LegacyBranch || !r.Activated || !r.DomesticOnly || r.Contract != DomesticFundingContract {
		t.Fatal("funding intervention receipt missing")
	}
	economyClose(t, "scheduled service", r.ServiceDue, 2.4, 1e-14)
	economyClose(t, "project source first", r.PaidFromProjectFund, 2, 1e-14)
	economyClose(t, "current-income levy", r.Levy, .4, 1e-14)
	economyClose(t, "pre-receipt household cash", r.PreDebtCash, 78, 1e-14)
	if r.NewBorrowing != 0 || r.ProjectBudget != 0 || r.ArrearsAfter != 0 {
		t.Fatal("funded shortfall borrowed above ceiling, invested or fabricated arrears")
	}
	economyClose(t, "actual creditor receipt", r.ServicePaid, r.PaidFromProjectFund+r.Levy, 1e-14)
	economyClose(t, "owners are debited exactly once", r.PreDebtCash-r.Levy+r.ServicePaid, 80, 1e-14)
	if r.Levy > r.PreDebtCash || r.ServicePaid > r.ServiceDue {
		t.Fatal("unfunded payment")
	}
}

func TestFundingInsufficientCurrentIncomeCarriesSameRateArrears(t *testing.T) {
	in := fundingInput()
	in.Principal = 600
	for year := 0; year < 2; year++ {
		r, err := CalculateDomesticFunding(in)
		if err != nil {
			t.Fatal(err)
		}
		economyClose(t, "capacity excludes recycling new creditor receipts", r.ServicePaid, 80, 1e-14)
		economyClose(t, "levy consumes only current cash", r.Levy, 78, 1e-14)
		if r.NewBorrowing != 0 || r.ProjectBudget != 0 || r.ArrearsAfter <= 0 || r.ArrearsPaid > in.Arrears {
			t.Fatal("arrears paid by invented credit, project money or double claim")
		}
		wantLiabilities := in.Principal + in.Arrears + in.InterestRate*(in.Principal+in.Arrears) - r.ServicePaid
		economyClose(t, "same-rate liabilities without principal duplication", r.PrincipalAfter+r.ArrearsAfter, wantLiabilities, 1e-14)
		economyClose(t, "arrears decomposition", r.ArrearsAfter, in.Arrears-r.ArrearsPaid+r.NewArrears, 1e-14)
		economyClose(t, "paid service decomposition", r.ServicePaid, r.ScheduledPrincipalPaid+r.RegularInterestPaid+r.ArrearsInterestPaid+r.ArrearsPaid, 1e-14)
		if year == 0 {
			economyClose(t, "missed scheduled principal reclassified", r.PrincipalAfter, 528, 1e-14)
			economyClose(t, "first arrears", r.ArrearsAfter, 16, 1e-14)
		} else {
			economyClose(t, "old arrears accrue the same rate once", r.ServiceDue, 101.12, 1e-14)
			economyClose(t, "second arrears", r.ArrearsAfter, 21.12, 1e-14)
		}
		in.Principal, in.Arrears = r.PrincipalAfter, r.ArrearsAfter
	}
}

func TestFundingArrearsCountInCreditRoomAndDoNotDisappear(t *testing.T) {
	in := fundingInput()
	in.Arrears = 100
	in.DebtCapRatio = .1
	r, err := CalculateDomesticFunding(in)
	if err != nil {
		t.Fatal(err)
	}
	if r.CreditRoom != 0 || r.NewBorrowing != 0 || r.PrincipalAfter != 0 {
		t.Fatal("over-cap arrears were refinanced as new principal")
	}
	economyClose(t, "old arrears remain legally outstanding", r.ArrearsAfter, 24, 1e-14)
	economyClose(t, "current arrears interest funded once", r.ArrearsInterestPaid, 4, 1e-14)
	economyClose(t, "old arrears principal actually paid", r.ArrearsPaid, 76, 1e-14)
	if r.NewArrears != 0 {
		t.Fatal("paid interest was capitalized a second time")
	}
}

func TestFundingClearedArrearsResumeOrdinaryProjectAndLegacyBranch(t *testing.T) {
	e, m, acts := economyFixture()
	m.N = 1
	acts[0].ExternalCreditShare = 0
	y := EconomicOutput(e, 0, 0, &m)
	e.DomesticArrears[0] = .001 * y
	step, err := AdvanceEconomy(e, 0, acts, &m)
	if err != nil {
		t.Fatal(err)
	}
	f := step.Funding[0]
	if !f.Activated || f.LegacyBranch || f.Levy != 0 || f.ArrearsAfter != 0 || f.NewArrears != 0 || step.J[0] <= 0 {
		t.Fatal("small old arrears did not clear inside the funded project envelope")
	}
	economyClose(t, "old arrears actually paid", f.ArrearsPaid, e.DomesticArrears[0], 1e-14)
	economyClose(t, "arrears interest paid once", f.ArrearsInterestPaid, .04*e.DomesticArrears[0], 1e-14)
	next, err := AdvanceEconomy(step.Next, 1, acts, &m)
	if err != nil {
		t.Fatal(err)
	}
	if !next.Funding[0].LegacyBranch || next.Funding[0].Activated || next.Next.DomesticArrears[0] != 0 {
		t.Fatal("cleared arrears permanently changed the legacy arithmetic branch")
	}
}

func TestFundingFixedArchiveCreditIsNotAggregatedTwice(t *testing.T) {
	in := fundingInput()
	in.ExecuteShare = .3
	fixed := .4321987654321
	in.FixedNewBorrowing = &fixed
	r, err := CalculateDomesticFunding(in)
	if err != nil {
		t.Fatal(err)
	}
	if math.Float64bits(r.NewBorrowing) != math.Float64bits(fixed) || !r.LegacyBranch || r.Activated {
		t.Fatal("archived financing amount was rounded or multiplied by execution again")
	}
	in.Principal = 600
	if _, err = CalculateDomesticFunding(in); err == nil {
		t.Fatal("fixed archived action bypassed current arrears-aware borrowing cap")
	}
}

func TestFundingRejectsInvalidInputsAndUnfundableCashBase(t *testing.T) {
	cases := []func(*DomesticFundingInput){
		func(v *DomesticFundingInput) { v.Arrears = -1 },
		func(v *DomesticFundingInput) { v.Principal = math.Inf(1) },
		func(v *DomesticFundingInput) { v.InterestRate = -.1 },
		func(v *DomesticFundingInput) { v.ExecuteShare = 1.1 },
		func(v *DomesticFundingInput) { v.Principal = 600; v.OrdinaryInvestment = 99 },
	}
	for i, change := range cases {
		in := fundingInput()
		change(&in)
		if _, err := CalculateDomesticFunding(in); err == nil {
			t.Fatalf("invalid funding input %d accepted", i)
		}
	}
}

func TestFundingMacroZeroesProjectsAndCreditsOnlyFundedService(t *testing.T) {
	e, m, acts := economyFixture()
	m.N = 1
	acts[0].ExternalCreditShare = 0
	acts[0].Mode = 1
	y := EconomicOutput(e, 0, 0, &m)
	e.Stocks[0][EconLD] = 6 * y
	r, err := AdvanceEconomy(e, 0, acts, &m)
	if err != nil {
		t.Fatal(err)
	}
	f := r.Funding[0]
	if !f.Activated || r.J[0] != 0 || r.O[0] != 0 || r.T[0] != 0 || r.B[0] != 0 {
		t.Fatal("senior shortfall allowed project/overhead/legacy COMP spending")
	}
	economyClose(t, "only ordinary investment with no project", r.Next.Stocks[0][EconK], .96*e.Stocks[0][EconK]+.2*y, 1e-14)
	economyClose(t, "net domestic consumption", r.C[0], .8*y, 1e-14)
	economyClose(t, "same-rate unpaid arrears", r.Next.DomesticArrears[0], .16*y, 1e-14)
	economyClose(t, "funded service", f.ServicePaid, .8*y, 1e-14)
	if r.FiscalError > 1e-12 || f.LiabilityResidual > 1e-12 {
		t.Fatal("fiscal or liability conservation failed")
	}
	next, err := AdvanceEconomy(r.Next, 1, acts, &m)
	if err != nil {
		t.Fatal(err)
	}
	if next.Funding[0].ArrearsInterest <= 0 || next.Funding[0].NewBorrowing != 0 {
		t.Fatal("carried arrears did not accrue once or were refinanced above cap")
	}
}

func TestFundingMacroRejectsInvalidArrearsAndMixedExternalExtension(t *testing.T) {
	for _, arrears := range []float64{-1, math.NaN(), math.Inf(1)} {
		e, m, acts := economyFixture()
		e.DomesticArrears[0] = arrears
		if _, err := AdvanceEconomy(e, 0, acts, &m); err == nil {
			t.Fatal("invalid arrears stock accepted")
		}
	}
	e, m, acts := economyFixture()
	e.DomesticArrears[0] = 1
	if _, err := AdvanceEconomy(e, 0, acts, &m); err == nil {
		t.Fatal("domestic arrears extension silently applied to external-credit action")
	}
	acts[0].ExternalCreditShare = 0
	e.Stocks[0][EconLE] = 1
	if _, err := AdvanceEconomy(e, 0, acts, &m); err == nil {
		t.Fatal("domestic arrears extension silently paid an external liability")
	}
}

type fundingLegacyFixture struct {
	Name    string
	Initial Economy
	Model   EconomyModel
	Actions [3]EconomicAction
	Year    int
	Bits    []string
}
type fundingLegacyFixtures struct {
	Schema, SourceCommit, SourceSHA256 string
	Cases                              []fundingLegacyFixture
}

func fundingLegacyBits(step EconomicStep, n int) []string {
	out := []string{}
	add := func(v float64) { out = append(out, fmt.Sprintf("%016x", math.Float64bits(v))) }
	for c := 0; c < n; c++ {
		for _, v := range step.Next.Stocks[c] {
			add(v)
		}
		out = append(out, fmt.Sprintf("mode:%d", step.Next.Previous[c]))
		for _, v := range []float64{step.Y[c], step.C[c], step.J[c], step.B[c], step.B0[c], step.O[c], step.T[c]} {
			add(v)
		}
		for _, v := range step.NewProductive[c] {
			add(v)
		}
	}
	add(step.FiscalError)
	add(step.MarketExcess)
	return out
}

func TestFundingNondeficitLegacyBitwiseFixtures(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("testdata", "economy-legacy-bits.json"))
	if err != nil {
		t.Fatal("capture immutable fixtures from the pre-amendment Go source first:", err)
	}
	var fixtures fundingLegacyFixtures
	if err = json.Unmarshal(raw, &fixtures); err != nil {
		t.Fatal(err)
	}
	if fixtures.Schema != "v11-pre-amendment-go-bits/1" || fixtures.SourceCommit == "" || len(fixtures.SourceSHA256) != 64 || len(fixtures.Cases) < 6 {
		t.Fatal("missing legacy fixture provenance or branch coverage")
	}
	for _, row := range fixtures.Cases {
		t.Run(row.Name, func(t *testing.T) {
			got, e := AdvanceEconomy(row.Initial, row.Year, row.Actions, &row.Model)
			if e != nil {
				t.Fatal(e)
			}
			bits := fundingLegacyBits(got, row.Model.N)
			if len(bits) != len(row.Bits) {
				t.Fatal("legacy fixture shape changed")
			}
			for i, b := range bits {
				if b != row.Bits[i] {
					t.Fatalf("legacy float/mode %d changed bits: %s vs %s", i, b, row.Bits[i])
				}
			}
			for c := 0; c < row.Model.N; c++ {
				if got.Next.DomesticArrears[c] != 0 || got.Funding[c].Activated || !got.Funding[c].LegacyBranch {
					t.Fatal("nondeficit legacy path activated the amendment")
				}
			}
		})
	}
}
