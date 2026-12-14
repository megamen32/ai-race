package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
)

type TailAssumptions struct {
	SupplyLogGrowth, ExogenousLogGrowth float64
	ReferenceBudget, ReferenceLogGrowth float64
	MaxCompetence                       float64
}
type TailCountryEnvelope struct {
	HBar, DBar, FBar, KBar, GDPPolynomialCoefficient float64
}
type TailCertificate struct {
	InputSHA256                                                         string
	FundingContract                                                     string
	Countries                                                           []TailCountryEnvelope
	Assumptions                                                         TailAssumptions
	GrowthRate, PolynomialExponent, MaxAdoptionGain, InvestmentFraction float64
	SupplyEnvelope0, GrowthEnvelope0                                    float64
	Conditions                                                          []string
}
type TailUtilityAssumptions struct {
	AbsoluteCashWeight, AttachmentPerHistoricalInvestment, OtherBoundedUtility float64
}
type TailSeriesBound struct {
	Start                        int
	Discount, EffectiveRootLimit float64
	LogUpperBound, UpperBound    *float64
	ProvenFinite                 bool
}

const (
	tailCapitalExponent   = .65
	tailCapitalRetention  = .96
	tailHardwareRetention = .88
)

// CertifyEconomyTail establishes a sufficient upper-growth bound, conditional
// on the listed invariants being enforced for ALL future years. It is not a
// certificate of fitted-continuation accuracy, policy quality or equilibrium.
// The certified model must remain immutable. A different model needs a new
// certificate; the input hash includes every supplied array and assumption.
func CertifyEconomyTail(initial Economy, m *EconomyModel, a TailAssumptions) (TailCertificate, error) {
	var c TailCertificate
	if err := econValidate(initial, 0, [3]EconomicAction{}, m); err != nil {
		return c, err
	}
	// This is the approved domestic-only transition domain. Foreign claims
	// cannot be cleared with domestic creditor receipts. For every legal
	// domestic request, N<=fY, hence (1-ordinary-2f)Y is a lower bound on
	// owner cash BEFORE any current debt-service receipt. Arrears never
	// increase that cash base or release new borrowing room.
	for j := 0; j < m.N; j++ {
		if initial.Stocks[j][EconLE] != 0 {
			return c, fmt.Errorf("country %d has external debt outside the domestic funding certificate", j)
		}
		if m.Country[j][EconOrdinary]+2*m.Constants[EconFund] > 1 {
			return c, fmt.Errorf("country %d cannot fund the baseline and maximum domestic credit from current owner income", j)
		}
	}
	c.FundingContract = DomesticFundingContract
	for _, v := range []float64{a.SupplyLogGrowth, a.ExogenousLogGrowth, a.ReferenceBudget} {
		if !econFinite(v) || v <= 0 {
			return c, fmt.Errorf("tail certificate requires positive growth-envelope rates and a common reference budget")
		}
	}
	if !econFinite(a.ReferenceLogGrowth) || a.ReferenceLogGrowth < 0 || !econFinite(a.MaxCompetence) || a.MaxCompetence < 0 || !econFinite(m.Discount) || m.Discount < 0 || m.Discount >= 1 {
		return c, fmt.Errorf("invalid tail numeraire, competence bound or discount")
	}
	c.Assumptions = a
	c.GrowthRate = a.ExogenousLogGrowth / (1 - tailCapitalExponent)
	c.PolynomialExponent = 1 / (1 - tailCapitalExponent)
	c.InvestmentFraction = 3 * m.Constants[EconFund]
	c.MaxAdoptionGain = a.MaxCompetence * (-math.Expm1(-20 * .15 * c.InvestmentFraction))
	if !econFinite(c.MaxAdoptionGain) || c.MaxAdoptionGain > 1 {
		return TailCertificate{}, fmt.Errorf("frontier adoption can overshoot; this convexity proof does not apply")
	}
	c.SupplyEnvelope0 = m.Supply[0]
	c.GrowthEnvelope0 = 1
	// Absorb only floating-point-level schedule construction differences into
	// explicitly reported prefactors. A materially faster schedule is rejected.
	for year, v := range m.Supply {
		if !econFinite(v) || v <= 0 {
			return TailCertificate{}, fmt.Errorf("nonpositive/nonfinite future supply")
		}
		logRatio := math.Log(v) - math.Log(m.Supply[0]) - a.SupplyLogGrowth*float64(year)
		if logRatio > 1e-12 {
			return TailCertificate{}, fmt.Errorf("supplied chip schedule exceeds exponential contract at year %d", year)
		}
		c.SupplyEnvelope0 = math.Max(c.SupplyEnvelope0, math.Exp(math.Log(v)-a.SupplyLogGrowth*float64(year)))
	}
	for year, v := range m.Growth {
		if !econFinite(v) || v <= 0 {
			return TailCertificate{}, fmt.Errorf("nonpositive/nonfinite exogenous growth")
		}
		logLevel := math.Log(v) - a.ExogenousLogGrowth*float64(year)
		if logLevel > 1e-12 {
			return TailCertificate{}, fmt.Errorf("supplied exogenous-growth schedule exceeds contract at year %d", year)
		}
		c.GrowthEnvelope0 = math.Max(c.GrowthEnvelope0, math.Exp(logLevel))
	}
	chipDenominator := math.Exp(a.SupplyLogGrowth) - tailHardwareRetention
	researchDenominator := math.Expm1(a.SupplyLogGrowth)
	capitalDenominator := math.Exp(c.GrowthRate) - tailCapitalRetention
	for _, v := range []float64{chipDenominator, researchDenominator, capitalDenominator, c.GrowthRate, c.PolynomialExponent} {
		if !econFinite(v) || v <= 0 {
			return TailCertificate{}, fmt.Errorf("tail envelope constants are numerically unresolved")
		}
	}
	jumps := m.Constants[EconJump0] + m.Constants[EconJump1] + m.Constants[EconJump2]
	c.Countries = make([]TailCountryEnvelope, m.N)
	for j := 0; j < m.N; j++ {
		old, v := initial.Stocks[j], m.Country[j]
		f := &c.Countries[j]
		f.HBar = math.Max(old[EconH], c.SupplyEnvelope0/chipDenominator)
		f.DBar = old[EconD] + a.MaxCompetence*m.Constants[EconResearchFrac]*f.HBar/researchDenominator
		f.FBar = math.Max(old[EconF], math.Max(1+jumps+.1*math.Log1p(f.DBar/m.Constants[EconResearchScale]), .1*a.SupplyLogGrowth))
		logC := math.Log(v[EconGDP]) - tailCapitalExponent*math.Log(v[EconK0]) + math.Log(f.FBar) + math.Log(c.GrowthEnvelope0)
		logK := math.Log(old[EconK])
		investment := v[EconOrdinary] + c.InvestmentFraction
		if investment > 0 {
			logK = math.Max(logK, (math.Log(investment)+math.Log(v[EconPPP])+logC-math.Log(capitalDenominator))/(1-tailCapitalExponent))
		}
		f.KBar = math.Exp(logK)
		f.GDPPolynomialCoefficient = math.Exp(logC + tailCapitalExponent*logK)
		for _, value := range []float64{f.HBar, f.DBar, f.FBar, f.KBar, f.GDPPolynomialCoefficient} {
			if !econFinite(value) || value < 0 {
				return TailCertificate{}, fmt.Errorf("country %d tail prefactor is numerically unresolved", j)
			}
		}
	}
	c.Conditions = []string{
		"The inherited physical economy.go equations and the named domestic funding contract remain in force; no additional positive stock or output shocks are introduced.",
		"For every future t, supply <= SupplyEnvelope0*exp(SupplyLogGrowth*t) and exogenous growth <= GrowthEnvelope0*exp(ExogenousLogGrowth*t).",
		"Every realized action has ExecuteShare and Quality in [0,1], Competence in [0,MaxCompetence], the inherited request cap of 2 base budgets, and ExternalCreditShare exactly zero; validate actions at runtime.",
		"External debt remains exactly zero. The initial domestic loan and arrears stocks are finite and nonnegative; all claims due are either actually funded or carried once as arrears at the same domestic rate.",
		"Old debt service precedes project spending. Levies use current owner cash before debt receipts, with fixed pre-power control shares; only funded payments enter creditor income. Deficit years have zero project spending, overhead and legacy project transfers.",
		"Scheduled principal transferred to arrears is removed from regular principal. Both liabilities count in the credit ceiling; involuntary arrears never produce cash, release credit room or permit debt forgiveness.",
		"New credit, nonnegative fees and actually paid debt service, the shared chip ceiling and project cash conservation are enforced; stock retirement may only reduce old stocks.",
		"Private transfers are prefunded and conserved; private utility coefficients and nonmonetary components satisfy any explicit utility envelope passed by the caller.",
		"Book debt and unpaid arrears are not cash utility, an extra private asset payoff or terminal salvage. Their stock need not obey the GDP envelope; this certificate bounds actual cash flows and specified private utility.",
		"Finiteness and an upper-growth envelope do not establish fitted-tail accuracy, stationarity, best responses or equilibrium.",
	}
	if _, err := c.DiscountedTailBound(0, m.Discount, 1); err != nil {
		return TailCertificate{}, err
	}
	encoded, err := json.Marshal(struct {
		FundingContract string
		Initial         Economy
		Model           *EconomyModel
		Assumptions     TailAssumptions
	}{c.FundingContract, initial, m, a})
	if err != nil {
		return TailCertificate{}, err
	}
	digest := sha256.Sum256(append([]byte("ai-race-v11-finite-tail/2\x00"), encoded...))
	c.InputSHA256 = hex.EncodeToString(digest[:])
	return c, nil
}

func (c TailCertificate) validate() error {
	if c.FundingContract != DomesticFundingContract {
		return fmt.Errorf("tail certificate does not bind the approved domestic funding contract")
	}
	if len(c.Countries) < 1 || len(c.Countries) > 3 || !econFinite(c.GrowthRate) || c.GrowthRate <= 0 || !econFinite(c.PolynomialExponent) || c.PolynomialExponent <= 0 || !econFinite(c.Assumptions.ReferenceBudget) || c.Assumptions.ReferenceBudget <= 0 || !econFinite(c.Assumptions.ReferenceLogGrowth) || c.Assumptions.ReferenceLogGrowth < 0 || !econFinite(c.Assumptions.MaxCompetence) || c.Assumptions.MaxCompetence < 0 {
		return fmt.Errorf("invalid generated tail certificate")
	}
	for _, f := range c.Countries {
		if !econFinite(f.GDPPolynomialCoefficient) || f.GDPPolynomialCoefficient <= 0 {
			return fmt.Errorf("invalid tail GDP coefficient")
		}
	}
	return nil
}

func (c TailCertificate) ValidateActions(acts [3]EconomicAction) error {
	if err := c.validate(); err != nil {
		return err
	}
	for j := range c.Countries {
		a := acts[j]
		for _, v := range []float64{a.ExecuteShare, a.Quality, a.Competence, a.FeeRate, a.LoanRequest, a.ExternalCreditShare} {
			if !econFinite(v) {
				return fmt.Errorf("nonfinite certified action")
			}
		}
		if a.Mode < 0 || a.Mode > 3 || a.ExecuteShare < 0 || a.ExecuteShare > 1 || a.Quality < 0 || a.Quality > 1 || a.Competence < 0 || a.Competence > c.Assumptions.MaxCompetence || a.FeeRate < 0 || a.ExternalCreditShare != 0 {
			return fmt.Errorf("country %d action exceeds the certified physical bounds", j)
		}
	}
	return nil
}

func (c TailCertificate) logGDPBound(country, year int, normalized bool) (float64, error) {
	if err := c.validate(); err != nil {
		return 0, err
	}
	if country < 0 || country >= len(c.Countries) || year < 0 {
		return 0, fmt.Errorf("invalid envelope country or year")
	}
	t := float64(year)
	logValue := math.Log(c.Countries[country].GDPPolynomialCoefficient) + c.GrowthRate*t + c.PolynomialExponent*math.Log1p(t)
	if normalized {
		logValue -= math.Log(c.Assumptions.ReferenceBudget) + c.Assumptions.ReferenceLogGrowth*t
	}
	if !econFinite(logValue) {
		return 0, fmt.Errorf("nonfinite log GDP envelope")
	}
	return logValue, nil
}

func (c TailCertificate) GDPBound(country, year int) (float64, error) {
	v, err := c.logGDPBound(country, year, false)
	if err != nil {
		return 0, err
	}
	out := math.Exp(v)
	if !econFinite(out) {
		return 0, fmt.Errorf("GDP envelope exceeds floating-point range")
	}
	return out, nil
}
func (c TailCertificate) NormalizedGDPBound(country, year int) (float64, error) {
	v, err := c.logGDPBound(country, year, true)
	if err != nil {
		return 0, err
	}
	out := math.Exp(v)
	if !econFinite(out) {
		return 0, fmt.Errorf("normalized GDP envelope exceeds floating-point range")
	}
	return out, nil
}

// All coefficients are absolute upper bounds. CashWeight multiplies actual
// money, AttachmentPerHistoricalInvestment multiplies cumulative money spent
// on projects, and OtherBoundedUtility is in initial-reference-budget units.
// Legacy attachment stocks, if nonzero at initialization, must be included in
// that last bound. No fitted value or regime-specific scaling is introduced.
func (c TailCertificate) UtilityCoefficient(a TailUtilityAssumptions) (float64, error) {
	if err := c.validate(); err != nil {
		return 0, err
	}
	for _, v := range []float64{a.AbsoluteCashWeight, a.AttachmentPerHistoricalInvestment, a.OtherBoundedUtility} {
		if !econFinite(v) || v < 0 {
			return 0, fmt.Errorf("utility envelope coefficients must be finite and nonnegative")
		}
	}
	y := 0.
	for _, f := range c.Countries {
		y += f.GDPPolynomialCoefficient / c.Assumptions.ReferenceBudget
	}
	// Domestic funded clearing gives C<=Y even if the unpaid book-debt stock
	// grows faster than GDP. Keep the former, looser (1+2*fund)*Y prefactor;
	// pooling all countries covers any funded redistribution across holders.
	cash := (1 + 2*c.InvestmentFraction/3) * y
	historical := c.InvestmentFraction * y / (-math.Expm1(-c.GrowthRate))
	out := a.AbsoluteCashWeight*cash + a.AttachmentPerHistoricalInvestment*historical + a.OtherBoundedUtility
	if !econFinite(out) {
		return 0, fmt.Errorf("utility envelope coefficient overflow")
	}
	return out, nil
}

// Bounds sum_{t=start}^infinity discount^t * coefficient *
// exp((r-reference_r)*t) * (1+t)^b. This is measured at year 0; a value at
// the reporting boundary must adjust the discount convention explicitly.
// For q=discount*exp(r-reference_r)<1, let e=-log(q)/2. The maximum of
// (1+t)^b exp(-e*t) on t>=start is attained at max(start,b/e-1). The
// remaining exp(-e*t) has an explicit convergent geometric sum.
func (c TailCertificate) DiscountedTailBound(start int, discount, coefficient float64) (TailSeriesBound, error) {
	var result TailSeriesBound
	if err := c.validate(); err != nil {
		return result, err
	}
	if start < 0 || !econFinite(discount) || discount < 0 || discount >= 1 || !econFinite(coefficient) || coefficient < 0 {
		return result, fmt.Errorf("invalid tail start, discount or coefficient")
	}
	result.Start, result.Discount = start, discount
	logQ := math.Inf(-1)
	if discount > 0 {
		logQ = math.Log(discount) + c.GrowthRate - c.Assumptions.ReferenceLogGrowth
		if !econFinite(logQ) || logQ >= 0 {
			return result, fmt.Errorf("discounted growth root is not below one")
		}
	}
	result.EffectiveRootLimit = math.Exp(logQ)
	result.ProvenFinite = true
	if coefficient == 0 || (discount == 0 && start > 0) {
		zero := 0.
		result.UpperBound = &zero
		return result, nil
	}
	if discount == 0 {
		logValue := math.Log(coefficient)
		result.LogUpperBound = &logValue
		value := coefficient
		result.UpperBound = &value
		return result, nil
	}
	epsilon := -logQ / 2
	t := float64(start)
	peak := math.Max(t, c.PolynomialExponent/epsilon-1)
	logMaximum := c.PolynomialExponent*math.Log1p(peak) - epsilon*peak
	logValue := math.Log(coefficient) + logMaximum - epsilon*t - math.Log(-math.Expm1(-epsilon))
	if !econFinite(logValue) {
		return TailSeriesBound{}, fmt.Errorf("tail log envelope is numerically unresolved")
	}
	// Conservative rounding allowance for reporting this analytic majorant;
	// this is ordinary float arithmetic, not interval-arithmetic verification.
	logValue += 64 * (math.Nextafter(1, 2) - 1) * math.Max(1, math.Abs(logValue))
	result.LogUpperBound = &logValue
	if logValue <= math.Log(math.MaxFloat64) {
		value := math.Max(math.SmallestNonzeroFloat64, math.Exp(logValue))
		result.UpperBound = &value
	}
	return result, nil
}
