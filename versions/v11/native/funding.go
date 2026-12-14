package main

import (
	"fmt"
	"math"
)

const DomesticFundingContract = "domestic_senior_cash_arrears_v1"
const FundingCreditAdmissionRelativeTolerance = 1e-12

type DomesticFundingInput struct {
	GDP, OrdinaryInvestment, BaseProjectBudget                       float64
	Principal, Arrears, InterestRate, AmortizationRate, DebtCapRatio float64
	LoanRequest, ExecuteShare                                        float64
	// Optional already aggregated archived financing action. It is not
	// multiplied by ExecuteShare a second time and must pass all credit caps.
	FixedNewBorrowing *float64 `json:",omitempty"`
}

type FundingReceipt struct {
	Contract                                                                                         string
	DomesticOnly, LegacyBranch, Activated                                                            bool
	GDP, OrdinaryInvestment, IncomeAfterOrdinary, BaseProjectBudget, PreDebtCash                     float64
	PrincipalBefore, ArrearsBefore, ScheduledPrincipal, RegularInterest, ArrearsInterest, ServiceDue float64
	DebtForCreditRoom, CreditRoom, NewBorrowing                                                      float64
	PaidFromProjectFund, Levy, ServicePaid, ProjectBudgetBeforeLevy, ProjectBudget, ServiceShortfall float64
	ScheduledPrincipalPaid, RegularInterestPaid, ArrearsInterestPaid, ArrearsPaid, NewArrears        float64
	PrincipalAfter, ArrearsAfter, LiabilityResidual                                                  float64
}

// Current income excludes this year's creditor receipts. Payment cannot be
// recursively recycled through a second levy in the same annual transition.
// Both sources and receipts use the same pre-power ownership shares outside
// this aggregate helper. Scheduled principal exits regular L even if unpaid:
// its unpaid part is reclassified into A, not retained in both liabilities.
//
// Credit room includes the unpaid closing arrears. Since B0+N plus pre-service
// household cash R-B0-N equals R, the actual payment min(S,R) is independent of
// N. Thus determining closing arrears before N creates no credit fixed point.
// The untouched legacy branch is selected first when A=0 and its original
// project budget is nonnegative; original arithmetic is retained by the caller.
func CalculateDomesticFunding(in DomesticFundingInput) (FundingReceipt, error) {
	var r FundingReceipt
	for _, v := range []float64{in.GDP, in.OrdinaryInvestment, in.BaseProjectBudget, in.Principal, in.Arrears, in.InterestRate, in.AmortizationRate, in.DebtCapRatio, in.LoanRequest, in.ExecuteShare} {
		if !econFinite(v) {
			return r, fmt.Errorf("nonfinite domestic funding input")
		}
	}
	if in.GDP <= 0 || in.OrdinaryInvestment < 0 || in.OrdinaryInvestment > in.GDP || in.BaseProjectBudget < 0 || in.Principal < 0 || in.Arrears < 0 || in.InterestRate < 0 || in.AmortizationRate < 0 || in.AmortizationRate > 1 || in.DebtCapRatio < 0 || in.ExecuteShare < 0 || in.ExecuteShare > 1 {
		return r, fmt.Errorf("invalid domestic funding input")
	}
	r = FundingReceipt{Contract: DomesticFundingContract, DomesticOnly: true, GDP: in.GDP, OrdinaryInvestment: in.OrdinaryInvestment, IncomeAfterOrdinary: in.GDP - in.OrdinaryInvestment, BaseProjectBudget: in.BaseProjectBudget, PrincipalBefore: in.Principal, ArrearsBefore: in.Arrears}
	r.ScheduledPrincipal = in.AmortizationRate * in.Principal
	r.RegularInterest = in.InterestRate * in.Principal
	r.ArrearsInterest = in.InterestRate * in.Arrears
	r.ServiceDue = r.ScheduledPrincipal + r.RegularInterest + (in.Arrears + r.ArrearsInterest)
	if !econFinite(r.ServiceDue) {
		return FundingReceipt{}, fmt.Errorf("domestic service exceeds finite arithmetic")
	}
	credit := func(room float64) (float64, error) {
		if in.FixedNewBorrowing != nil {
			value := *in.FixedNewBorrowing
			limit := math.Min(room, in.BaseProjectBudget)
			tolerance := FundingCreditAdmissionRelativeTolerance * math.Max(1, math.Max(math.Abs(limit), math.Abs(value)))
			if !econFinite(value) || value < 0 || value > limit+tolerance {
				return 0, fmt.Errorf("fixed domestic borrowing exceeds the arrears-aware credit limit")
			}
			return value, nil
		}
		request := math.Max(0, math.Min(in.LoanRequest, 2)) * in.BaseProjectBudget
		loan := math.Min(request, room)
		return in.ExecuteShare * math.Min(loan, in.BaseProjectBudget), nil
	}
	// Keep the original source-model no-arrears branch, even for an unusual
	// out-of-certificate model. The current-income solvability contract for
	// amended paths separately requires a nonnegative pre-receipt cash base.
	if in.Arrears == 0 {
		r.DebtForCreditRoom = in.Principal - r.ScheduledPrincipal
		r.CreditRoom = math.Max(in.DebtCapRatio*in.GDP-r.DebtForCreditRoom, 0)
		var err error
		r.NewBorrowing, err = credit(r.CreditRoom)
		if err != nil {
			return FundingReceipt{}, err
		}
		r.ProjectBudgetBeforeLevy = in.BaseProjectBudget + r.NewBorrowing - r.ServiceDue
		r.LegacyBranch = r.ProjectBudgetBeforeLevy >= 0
	}
	if r.LegacyBranch {
		r.ServicePaid = r.ServiceDue
	} else {
		r.ServicePaid = math.Min(r.ServiceDue, r.IncomeAfterOrdinary)
		r.ArrearsAfter = r.ServiceDue - r.ServicePaid
		r.DebtForCreditRoom = in.Principal - r.ScheduledPrincipal + r.ArrearsAfter
		r.CreditRoom = math.Max(in.DebtCapRatio*in.GDP-r.DebtForCreditRoom, 0)
		var err error
		r.NewBorrowing, err = credit(r.CreditRoom)
		if err != nil {
			return FundingReceipt{}, err
		}
		r.ProjectBudgetBeforeLevy = in.BaseProjectBudget + r.NewBorrowing - r.ServiceDue
	}
	r.Activated = !r.LegacyBranch
	availableProject := in.BaseProjectBudget + r.NewBorrowing
	r.PreDebtCash = r.IncomeAfterOrdinary - availableProject
	if r.Activated && r.PreDebtCash < 0 {
		return FundingReceipt{}, fmt.Errorf("current-income cash base cannot fund the inherited project envelope and new borrowing")
	}
	r.PaidFromProjectFund = math.Min(r.ServicePaid, availableProject)
	r.Levy = math.Max(r.ServicePaid-availableProject, 0)
	r.ProjectBudget = math.Max(r.ProjectBudgetBeforeLevy, 0)
	r.ServiceShortfall = r.ArrearsAfter
	r.PrincipalAfter = in.Principal + (r.NewBorrowing - r.ScheduledPrincipal)
	// Bookkeeping only: old arrears interest, old arrears principal, regular
	// interest, then scheduled principal. All unpaid components carry the
	// same rate and creditor weights, so this split changes no aggregate flow.
	if r.ServicePaid == r.ServiceDue {
		r.ArrearsInterestPaid, r.ArrearsPaid, r.RegularInterestPaid, r.ScheduledPrincipalPaid = r.ArrearsInterest, in.Arrears, r.RegularInterest, r.ScheduledPrincipal
	} else {
		remaining := r.ServicePaid
		take := func(due float64) float64 { paid := math.Min(remaining, due); remaining -= paid; return paid }
		r.ArrearsInterestPaid = take(r.ArrearsInterest)
		r.ArrearsPaid = take(in.Arrears)
		r.RegularInterestPaid = take(r.RegularInterest)
		r.ScheduledPrincipalPaid = take(r.ScheduledPrincipal)
		r.NewArrears = (r.ArrearsInterest - r.ArrearsInterestPaid) + (r.RegularInterest - r.RegularInterestPaid) + (r.ScheduledPrincipal - r.ScheduledPrincipalPaid)
	}
	dueLiabilities := in.Principal + in.Arrears + r.RegularInterest + r.ArrearsInterest + r.NewBorrowing - r.ServicePaid
	r.LiabilityResidual = math.Abs(r.PrincipalAfter+r.ArrearsAfter-dueLiabilities) / math.Max(1, math.Abs(dueLiabilities))
	for _, value := range []float64{r.IncomeAfterOrdinary, r.PreDebtCash, r.DebtForCreditRoom, r.CreditRoom, r.NewBorrowing, r.ServicePaid, r.PaidFromProjectFund, r.Levy, r.ProjectBudget, r.PrincipalAfter, r.ArrearsAfter, r.NewArrears, r.LiabilityResidual} {
		if !econFinite(value) {
			return FundingReceipt{}, fmt.Errorf("nonfinite domestic funding receipt")
		}
	}
	tolerance := 1e-12 * math.Max(1, math.Max(r.ServiceDue, r.IncomeAfterOrdinary))
	if r.PrincipalAfter < 0 || r.ArrearsAfter < 0 || r.Levy > math.Max(r.PreDebtCash, 0)+tolerance || math.Abs(r.PaidFromProjectFund+r.Levy-r.ServicePaid) > tolerance || r.LiabilityResidual > 1e-12 {
		return FundingReceipt{}, fmt.Errorf("domestic cash/liability conservation failed")
	}
	return r, nil
}

func AssessDomesticFunding(e Economy, country, year int, executeShare, loanRequest float64, m *EconomyModel) (FundingReceipt, error) {
	if m == nil || country < 0 || country >= m.N || m.N > 3 || len(m.Constants) <= EconDebtCap || e.Stocks[country][EconLE] != 0 {
		return FundingReceipt{}, fmt.Errorf("funding assessment requires a domestic-only economic state")
	}
	y := EconomicOutput(e, country, year, m)
	return CalculateDomesticFunding(DomesticFundingInput{GDP: y, OrdinaryInvestment: m.Country[country][EconOrdinary] * y, BaseProjectBudget: m.Constants[EconFund] * y, Principal: e.Stocks[country][EconLD], Arrears: e.DomesticArrears[country], InterestRate: m.Constants[EconRD], AmortizationRate: m.Constants[EconAmort], DebtCapRatio: m.Constants[EconDebtCap], LoanRequest: loanRequest, ExecuteShare: executeShare})
}
