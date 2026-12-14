package main

import (
	"fmt"
	"math"
)

const (
	EconK = iota
	EconH
	EconE
	EconD
	EconF
	EconLD
	EconLE
)

const (
	EconFund = iota
	EconComp
	EconSwitch
	EconInertia
	EconRD
	EconRE
	EconAmort
	EconPersistence
	EconDebtCap
	EconResearchCost
	EconResearchFrac
	EconResearchScale
	EconFloor
	EconJump0
	EconJump1
	EconJump2
	EconOver0
	EconOver1
	EconOver2
)

const (
	EconGDP = iota
	EconPPP
	EconK0
	EconHInit
	EconEInit
	EconEC
	EconAccess
	EconExternalAccess
	EconOrdinary
	EconPower
)

type Economy struct {
	Stocks   [3][7]float64
	Previous [3]int
	// All due next year at the inherited domestic rate. These liabilities are
	// separate from regular scheduled principal in Stocks[EconLD].
	DomesticArrears [3]float64
}

type EconomyModel struct {
	N              int
	Constants      []float64
	Country        [3][10]float64
	Supply, Growth []float64
	GridCap        [][3]float64
	Targets        [3]float64
	Discount       float64
	Schedule       *EconomicScheduleContract `json:",omitempty"`
}

type EconomicAction struct {
	Mode int
	// ExecuteShare is a realized resource fraction, not a probability.
	// Quality is investment-weighted productive conversion in [0,1].
	// Competence additionally affects research/frontier progress, as in v10.
	// LoanRequest is measured in base-project-budget units and capped at 2.
	// Mode 1 retains the old COMP transfer only for compatibility; v11 private
	// transfers and their GDP-denominated ceilings belong outside this ledger.
	ExecuteShare, Quality, Competence, FeeRate, LoanRequest, ExternalCreditShare float64
}

type EconomicStep struct {
	Next                      Economy
	Y, C, J, B, B0, O, T      [3]float64
	FiscalError, MarketExcess float64
	// Project-created K/H/E/D/F only. Ordinary K investment is excluded.
	NewProductive [3][5]float64
	Funding       [3]FundingReceipt
}

func econFinite(value float64) bool {
	return !math.IsNaN(value) && !math.IsInf(value, 0)
}

// EconomicOutput has no political or allocation-gap multiplier. A caller may
// request terminal output using the final Growth entry without a supply row.
// Invalid output inputs return NaN; AdvanceEconomy instead returns an error.
func EconomicOutput(e Economy, country, year int, m *EconomyModel) float64 {
	if m == nil || m.N < 1 || m.N > 3 || country < 0 || country >= m.N || year < 0 {
		return math.NaN()
	}
	growth, err := economicGrowthAt(m, year)
	if err != nil {
		return math.NaN()
	}
	v := &m.Country[country]
	for _, value := range []float64{v[EconGDP], v[EconK0], e.Stocks[country][EconK], e.Stocks[country][EconF], growth} {
		if !econFinite(value) || value <= 0 {
			return math.NaN()
		}
	}
	value := v[EconGDP] * math.Pow(e.Stocks[country][EconK]/v[EconK0], .65) * e.Stocks[country][EconF] * growth
	if !econFinite(value) {
		return math.NaN()
	}
	return value
}

func econValidate(e Economy, year int, acts [3]EconomicAction, m *EconomyModel) error {
	if m == nil || m.N < 1 || m.N > 3 {
		return fmt.Errorf("economy requires 1..3 countries")
	}
	if len(m.Constants) <= EconOver2 || year < 0 {
		return fmt.Errorf("economy constants or year arrays are incomplete")
	}
	schedule, scheduleErr := EconomicScheduleAt(m, year)
	if scheduleErr != nil {
		return scheduleErr
	}
	c := m.Constants
	for _, value := range c {
		if !econFinite(value) {
			return fmt.Errorf("nonfinite economic constant")
		}
	}
	for _, index := range []int{EconFund, EconComp, EconAmort} {
		if c[index] < 0 || c[index] > 1 {
			return fmt.Errorf("economic fraction %d is outside [0,1]", index)
		}
	}
	for _, index := range []int{EconSwitch, EconRD, EconRE, EconDebtCap, EconResearchFrac, EconJump0, EconJump1, EconJump2, EconOver0, EconOver1, EconOver2} {
		if c[index] < 0 {
			return fmt.Errorf("negative economic rate %d", index)
		}
	}
	for _, index := range []int{EconResearchCost, EconResearchScale, EconFloor} {
		if c[index] <= 0 {
			return fmt.Errorf("economic divisor %d must be positive", index)
		}
	}
	if !econFinite(schedule.Supply) || schedule.Supply <= 0 || !econFinite(schedule.Growth) || schedule.Growth <= 0 {
		return fmt.Errorf("supply and growth must be positive finite values")
	}
	for j := 0; j < m.N; j++ {
		for _, value := range m.Country[j] {
			if !econFinite(value) {
				return fmt.Errorf("nonfinite country input %d", j)
			}
		}
		v := &m.Country[j]
		if v[EconGDP] <= 0 || v[EconPPP] <= 0 || v[EconK0] <= 0 || v[EconEC] <= 0 || v[EconAccess] < 0 || v[EconExternalAccess] < 0 || v[EconOrdinary] < 0 || v[EconOrdinary] > 1 {
			return fmt.Errorf("invalid country economic input %d", j)
		}
		if !econFinite(e.DomesticArrears[j]) || e.DomesticArrears[j] < 0 {
			return fmt.Errorf("invalid domestic arrears in country %d", j)
		}
		if !econFinite(schedule.GridCap[j]) || schedule.GridCap[j] < 0 || e.Previous[j] < 0 || e.Previous[j] > 2 {
			return fmt.Errorf("invalid grid or previous financing mode %d", j)
		}
		for _, value := range e.Stocks[j] {
			if !econFinite(value) || value < 0 {
				return fmt.Errorf("invalid stock in country %d", j)
			}
		}
		if e.Stocks[j][EconK] <= 0 || e.Stocks[j][EconF] <= 0 {
			return fmt.Errorf("positive capital and productivity required in country %d", j)
		}
		a := acts[j]
		for _, value := range []float64{a.ExecuteShare, a.Quality, a.Competence, a.FeeRate, a.LoanRequest, a.ExternalCreditShare} {
			if !econFinite(value) {
				return fmt.Errorf("nonfinite economic action %d", j)
			}
		}
		if a.Mode < 0 || a.Mode > 3 || a.ExecuteShare < 0 || a.ExecuteShare > 1 || a.Quality < 0 || a.Quality > 1 || a.Competence < 0 || a.FeeRate < 0 || a.ExternalCreditShare < 0 || a.ExternalCreditShare > 1 {
			return fmt.Errorf("invalid economic action %d", j)
		}
	}
	return nil
}

func econDemand(price float64, n int, weights, available, caps, costs *[3]float64) float64 {
	total := 0.
	for j := 0; j < n; j++ {
		total += math.Min(caps[j], math.Min(weights[j]/price, available[j]/(price+costs[j])))
	}
	return total
}

// The same dyadic 36-step bracket as project_kernel.cpp with analytic=false.
// The floor shortcut returns the identical final upper dyadic endpoint.
func econMarket(n int, weights, available, caps, costs *[3]float64, supply, floor float64) float64 {
	total := 0.
	for j := 0; j < n; j++ {
		total += weights[j]
	}
	hi := math.Max(floor, total/supply)
	if hi == floor {
		return floor
	}
	if econDemand(floor, n, weights, available, caps, costs) <= supply {
		return floor + math.Ldexp(hi-floor, -36)
	}
	lo := floor
	for iteration := 0; iteration < 36; iteration++ {
		mid := (lo + hi) * .5
		if econDemand(mid, n, weights, available, caps, costs) > supply {
			lo = mid
		} else {
			hi = mid
		}
	}
	return hi
}

// AdvanceEconomy preserves the v10 fiscal ledger and shared physical market.
// Executed and unexecuted tranches share old debt service and ordinary funds;
// only executed tranches borrow. All new credit that remains after servicing
// an existing funding gap belongs to those tranches, not to nonexecutors.
// Model Discount is carried for the caller's continuation, never hardcoded.
func AdvanceEconomy(e Economy, year int, acts [3]EconomicAction, m *EconomyModel) (EconomicStep, error) {
	if err := econValidate(e, year, acts, m); err != nil {
		return EconomicStep{}, err
	}
	var result EconomicStep
	result.Next = e
	schedule, scheduleErr := EconomicScheduleAt(m, year)
	if scheduleErr != nil {
		return EconomicStep{}, scheduleErr
	}
	c, n := m.Constants, m.N
	var ordinary, amortDomestic, amortExternal, serviceDomestic, serviceExternal [3]float64
	var newDomestic, newExternal, costs, share [3]float64
	var mode [3]int
	pool, externalTotal := 0., 0.
	for j := 0; j < n; j++ {
		a, old, v := acts[j], &e.Stocks[j], &m.Country[j]
		mode[j], share[j] = a.Mode, a.ExecuteShare
		if a.Mode == 3 {
			mode[j], share[j] = e.Previous[j], 0
		}
		result.Y[j] = EconomicOutput(e, j, year, m)
		if !econFinite(result.Y[j]) || result.Y[j] <= 0 {
			return EconomicStep{}, fmt.Errorf("invalid GDP in country %d", j)
		}
		result.B0[j] = c[EconFund] * result.Y[j]
		ordinary[j] = v[EconOrdinary] * result.Y[j]
		amortDomestic[j], amortExternal[j] = c[EconAmort]*old[EconLD], c[EconAmort]*old[EconLE]
		serviceDomestic[j] = amortDomestic[j] + c[EconRD]*old[EconLD]
		serviceExternal[j] = amortExternal[j] + c[EconRE]*old[EconLE]
		request := math.Max(0, math.Min(a.LoanRequest, 2)) * result.B0[j]
		room := math.Max(c[EconDebtCap]*result.Y[j]-(old[EconLD]-amortDomestic[j]+old[EconLE]-amortExternal[j]), 0)
		loan := math.Min(request, room)
		newDomestic[j] = share[j] * math.Min(loan*(1-a.ExternalCreditShare), result.B0[j])
		newExternal[j] = share[j] * math.Min(loan*a.ExternalCreditShare, result.B0[j]*v[EconExternalAccess])
		if old[EconLE] == 0 && a.ExternalCreditShare == 0 {
			funding, err := CalculateDomesticFunding(DomesticFundingInput{GDP: result.Y[j], OrdinaryInvestment: ordinary[j], BaseProjectBudget: result.B0[j], Principal: old[EconLD], Arrears: e.DomesticArrears[j], InterestRate: c[EconRD], AmortizationRate: c[EconAmort], DebtCapRatio: c[EconDebtCap], LoanRequest: a.LoanRequest, ExecuteShare: share[j]})
			if err != nil {
				return EconomicStep{}, fmt.Errorf("domestic funding country %d: %w", j, err)
			}
			result.Funding[j] = funding
			if funding.Activated {
				newDomestic[j] = funding.NewBorrowing
			}
		} else if e.DomesticArrears[j] != 0 {
			return EconomicStep{}, fmt.Errorf("domestic arrears extension excludes external debt/credit in country %d", j)
		}
		pool += result.B0[j]
		externalTotal += newExternal[j]
		costs[j] = v[EconEC]
	}
	externalRatio := 1.
	if externalTotal > 0 {
		externalRatio = math.Min(1, .5*pool/externalTotal)
	}
	var weights, h0, e0, ecap, available, caps [3]float64
	for j := 0; j < n; j++ {
		a, old, v := acts[j], &e.Stocks[j], &m.Country[j]
		newExternal[j] *= externalRatio
		result.B[j] = result.B0[j] + newDomestic[j] + newExternal[j] - serviceDomestic[j] - serviceExternal[j]
		funding := result.Funding[j]
		if funding.Activated {
			serviceDomestic[j] = funding.ServiceDue
			result.B[j] = funding.ProjectBudget
		}
		if !econFinite(result.B[j]) || result.B[j] < -1e-9 {
			return EconomicStep{}, fmt.Errorf("negative/nonfinite net budget outside the approved domestic funding domain in country %d", j)
		}
		if !funding.DomesticOnly {
			// Foreign-financing compatibility retains the original arithmetic;
			// its receipt does not claim coverage by the domestic-only amendment.
			result.Funding[j] = FundingReceipt{Contract: DomesticFundingContract, LegacyBranch: true, GDP: result.Y[j], OrdinaryInvestment: ordinary[j], IncomeAfterOrdinary: result.Y[j] - ordinary[j], BaseProjectBudget: result.B0[j], PreDebtCash: result.Y[j] - ordinary[j] - result.B0[j] - newDomestic[j], PrincipalBefore: old[EconLD], ScheduledPrincipal: amortDomestic[j], RegularInterest: c[EconRD] * old[EconLD], ServiceDue: serviceDomestic[j], ServicePaid: serviceDomestic[j], NewBorrowing: newDomestic[j], ProjectBudgetBeforeLevy: result.B[j], ProjectBudget: result.B[j], PrincipalAfter: old[EconLD] + (newDomestic[j] - amortDomestic[j])}
		}
		unborrowed := math.Max(result.B0[j]-serviceDomestic[j]-serviceExternal[j], 0)
		debtGap := math.Max(serviceDomestic[j]+serviceExternal[j]-result.B0[j], 0)
		credit := newDomestic[j] + newExternal[j]
		spendableCredit := math.Max(credit-debtGap, 0)
		executedBudget := share[j]*unborrowed + spendableCredit
		unexecutedBudget := (1 - share[j]) * unborrowed
		if funding.Activated && funding.ProjectBudgetBeforeLevy < 0 {
			// Senior service consumes the year: no project, overhead or legacy
			// COMP tranche may survive through floating cancellation of F-S.
			executedBudget, unexecutedBudget = 0, 0
		}
		fee := math.Min(unborrowed, a.FeeRate*result.B0[j])
		overhead := 0.
		if a.Mode != 3 {
			rate := c[EconOver0+mode[j]]
			if mode[j] != e.Previous[j] {
				rate += c[EconSwitch]
			}
			overhead = rate * result.B0[j]
		}
		executedOverhead := math.Min(executedBudget, share[j]*(fee+overhead))
		unexecutedOverhead := math.Min(unexecutedBudget, (1-share[j])*(fee+overhead))
		result.O[j] = executedOverhead + unexecutedOverhead
		if a.Mode != 3 && mode[j] == 1 && share[j] > 0 {
			result.T[j] = math.Min(c[EconComp]*executedBudget, math.Max(executedBudget-executedOverhead, 0))
		}
		result.J[j] = math.Max(executedBudget-executedOverhead-result.T[j], 0)
		refund := result.B[j] - result.O[j] - result.T[j] - result.J[j]
		if funding.Activated {
			// B already includes the explicit levy source. Debit that levy once
			// here and credit only actual funded service, never the gross claim.
			result.C[j] = result.Y[j] - ordinary[j] - result.B0[j] - newDomestic[j] + funding.ServicePaid - funding.Levy + result.T[j] + refund
			result.Next.DomesticArrears[j] = funding.ArrearsAfter
		} else {
			// Exact pre-amendment arithmetic/order, covered by immutable bit fixtures.
			result.C[j] = result.Y[j] - ordinary[j] - result.B0[j] - newDomestic[j] + serviceDomestic[j] + result.T[j] + refund
		}
		result.Next.Stocks[j][EconLD] = old[EconLD] + (newDomestic[j] - amortDomestic[j])
		result.Next.Stocks[j][EconLE] = old[EconLE] + (newExternal[j] - amortExternal[j])
		residual := result.Y[j] + newExternal[j] - serviceExternal[j] - result.C[j] - ordinary[j] - result.O[j] - result.J[j]
		fraction := math.Abs(residual) / math.Max(1, result.Y[j])
		result.FiscalError = math.Max(result.FiscalError, fraction)
		// A fall in GDP cannot retroactively erase outstanding principal.
		// The room calculation already forbids new credit above the current
		// GDP ceiling. Existing principal and involuntary arrears may exceed
		// it, but new borrowing cannot exceed the remaining room.
		postAmortizationDebt := old[EconLD] - amortDomestic[j] + old[EconLE] - amortExternal[j]
		allowedOutstanding := math.Max(c[EconDebtCap], postAmortizationDebt/result.Y[j])
		debtInvalid := (result.Next.Stocks[j][EconLD]+result.Next.Stocks[j][EconLE])/result.Y[j] > allowedOutstanding+1e-8
		if funding.Activated {
			allowed := math.Max(c[EconDebtCap]*result.Y[j], funding.DebtForCreditRoom)
			debtInvalid = result.Next.Stocks[j][EconLD]+result.Next.DomesticArrears[j] > allowed+1e-8*math.Max(1, result.Y[j])
		}
		if !econFinite(result.C[j]) || result.C[j] < -1e-8 || !econFinite(fraction) || fraction > 1e-7 || debtInvalid {
			return EconomicStep{}, fmt.Errorf("fiscal/debt invariant failed in country %d", j)
		}
		weights[j], h0[j], e0[j] = .40*result.J[j], .88*old[EconH], .95*old[EconE]
		ecap[j] = math.Max(e0[j], schedule.GridCap[j])
		available[j] = math.Max(weights[j]+costs[j]*(e0[j]-h0[j]), 0)
		caps[j] = math.Min(v[EconAccess]*schedule.Supply, math.Max(ecap[j]-h0[j], 0))
		for _, value := range []float64{weights[j], h0[j], e0[j], ecap[j], available[j], caps[j]} {
			if !econFinite(value) {
				return EconomicStep{}, fmt.Errorf("nonfinite chip-market input in country %d", j)
			}
		}
	}
	price := econMarket(n, &weights, &available, &caps, &costs, schedule.Supply, c[EconFloor])
	quantitySum := 0.
	for j := 0; j < n; j++ {
		a, old, v := acts[j], &e.Stocks[j], &m.Country[j]
		quantity := math.Min(caps[j], math.Min(weights[j]/price, available[j]/(price+costs[j])))
		quantitySum += quantity
		chips := quantity * price
		energy := math.Min(math.Max(weights[j]-chips, 0), math.Max(ecap[j]-e0[j], 0)*costs[j])
		work := math.Min(.15*result.J[j]*v[EconPPP]/c[EconResearchCost], math.Min(old[EconH], old[EconE])*c[EconResearchFrac])
		research := work * c[EconResearchCost] / v[EconPPP]
		intelligence := math.Log1p(old[EconD] / c[EconResearchScale])
		frontier := 1 + .1*intelligence
		for k := 0; k < 3; k++ {
			if intelligence >= float64(k+1) {
				frontier += c[EconJump0+k]
			}
		}
		adoption := 0.
		if frontier > old[EconF]+1e-12 {
			adoption = .15 * result.J[j]
		}
		extra := result.J[j] - chips - energy - research - adoption
		if !econFinite(extra) || extra < -1e-7 {
			return EconomicStep{}, fmt.Errorf("physical spending exceeds investment in country %d", j)
		}
		result.NewProductive[j][EconK] = a.Quality * extra * v[EconPPP]
		result.NewProductive[j][EconH] = a.Quality * quantity
		result.NewProductive[j][EconE] = a.Quality * energy / costs[j]
		result.NewProductive[j][EconD] = a.Quality * a.Competence * work
		result.NewProductive[j][EconF] = a.Quality * a.Competence * (frontier - old[EconF]) * (-math.Expm1(-20 * adoption / result.Y[j]))
		result.Next.Stocks[j][EconK] = .96*old[EconK] + (ordinary[j]+a.Quality*extra)*v[EconPPP]
		result.Next.Stocks[j][EconH] = h0[j] + result.NewProductive[j][EconH]
		result.Next.Stocks[j][EconE] = e0[j] + result.NewProductive[j][EconE]
		result.Next.Stocks[j][EconD] = old[EconD] + result.NewProductive[j][EconD]
		result.Next.Stocks[j][EconF] = old[EconF] + result.NewProductive[j][EconF]
		result.Next.Previous[j] = mode[j]
		for _, value := range result.Next.Stocks[j] {
			if !econFinite(value) || value < 0 {
				return EconomicStep{}, fmt.Errorf("nonfinite/negative next stock in country %d", j)
			}
		}
	}
	result.MarketExcess = math.Max(0, quantitySum-schedule.Supply)
	if !econFinite(result.MarketExcess) || result.MarketExcess > 1e-7 {
		return EconomicStep{}, fmt.Errorf("shared chip market exceeds supply")
	}
	return result, nil
}
