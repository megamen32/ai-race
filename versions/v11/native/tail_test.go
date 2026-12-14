package main

import (
	"math"
	"testing"
)

func tailFixture() (Economy, EconomyModel, TailAssumptions, [3]EconomicAction) {
	constants := make([]float64, 31)
	constants[EconFund], constants[EconComp], constants[EconSwitch] = .02, .12, .04
	constants[EconRD], constants[EconRE], constants[EconAmort] = .04, .07, .12
	constants[EconDebtCap] = .8 * .02 / (.12 + .07)
	constants[EconResearchCost], constants[EconResearchFrac], constants[EconResearchScale] = 10, .25, 30
	constants[EconFloor] = 25
	constants[EconJump0], constants[EconJump1], constants[EconJump2] = .25, .5, 1
	constants[EconOver0], constants[EconOver1], constants[EconOver2] = .005, .025, .22
	m := EconomyModel{N: 3, Constants: constants, Discount: .995}
	gdp := [3]float64{30769.7, 19498.03939, 2561.31017}
	hardware := [3]float64{9.7, 1.39, .01}
	power := [3]float64{4536, 10573, 1176}
	var e Economy
	var actions [3]EconomicAction
	for j := 0; j < 3; j++ {
		energy := math.Min(1.1*hardware[j], .025*power[j]/8.76)
		access, external := 1., 1.
		if j == 2 {
			access, external = .02, .25
		}
		m.Country[j] = [10]float64{gdp[j], 1, 5 * gdp[j], hardware[j], energy, 5, access, external, .2, power[j]}
		e.Stocks[j] = [7]float64{5 * gdp[j], hardware[j], energy, 0, 1, 0, 0}
		actions[j] = EconomicAction{ExecuteShare: 1, Quality: 1, Competence: 1.5, LoanRequest: 2, ExternalCreditShare: 0}
	}
	for year := 0; year <= 500; year++ {
		m.Growth = append(m.Growth, math.Exp(.01*float64(year)))
		if year == 500 {
			break
		}
		m.Supply = append(m.Supply, 6*math.Exp(.06*float64(year)))
		var grid [3]float64
		for j := 0; j < 3; j++ {
			grid[j] = .025 * power[j] * math.Exp(.02*float64(year)) / 8.76
		}
		m.GridCap = append(m.GridCap, grid)
	}
	for i := range m.Targets {
		m.Targets[i] = 30 * math.Expm1(float64(i+1))
	}
	a := TailAssumptions{SupplyLogGrowth: .06, ExogenousLogGrowth: .01, ReferenceBudget: 615.394, ReferenceLogGrowth: 1. / 35, MaxCompetence: 1.5}
	return e, m, a, actions
}

func TestTailConstantsAndNoOvershootGate(t *testing.T) {
	e, m, a, _ := tailFixture()
	c, err := CertifyEconomyTail(e, &m, a)
	if err != nil {
		t.Fatal(err)
	}
	if math.Abs(c.GrowthRate-1./35) > 1e-16 || math.Abs(c.PolynomialExponent-1/.35) > 1e-14 {
		t.Fatal("wrong capital/output induction exponents")
	}
	want := 1.5 * (1 - math.Exp(-.18))
	if math.Abs(c.MaxAdoptionGain-want) > 1e-14 || c.MaxAdoptionGain >= 1 {
		t.Fatal("inherited adoption update is not a convex interpolation")
	}
	if len(c.InputSHA256) != 64 {
		t.Fatal("tail inputs lack provenance hash")
	}
	m.Constants[EconFund] = .2
	if _, err = CertifyEconomyTail(e, &m, a); err == nil {
		t.Fatal("large adoption overshoot accepted without a new proof")
	}
}

func TestTailEnvelopeContains500ActualMacroTransitions(t *testing.T) {
	e, m, a, acts := tailFixture()
	c, err := CertifyEconomyTail(e, &m, a)
	if err != nil {
		t.Fatal(err)
	}
	if err = c.ValidateActions(acts); err != nil {
		t.Fatal(err)
	}
	maxRatio := 0.
	for year := 0; year <= 500; year++ {
		for j := 0; j < m.N; j++ {
			bound, err := c.GDPBound(j, year)
			if err != nil {
				t.Fatal(err)
			}
			y := EconomicOutput(e, j, year, &m)
			if !econFinite(y) || y > bound*(1+1e-12) {
				t.Fatalf("actual GDP exceeds certificate at year %d country %d: %g > %g", year, j, y, bound)
			}
			maxRatio = math.Max(maxRatio, y/bound)
			f := c.Countries[j]
			tt := float64(year)
			limits := [4]float64{f.KBar * math.Exp(c.GrowthRate*tt) * math.Pow(1+tt, c.PolynomialExponent), f.HBar * math.Exp(a.SupplyLogGrowth*tt), f.DBar * math.Exp(a.SupplyLogGrowth*tt), f.FBar * (1 + tt)}
			for k, stock := range []int{EconK, EconH, EconD, EconF} {
				if e.Stocks[j][stock] > limits[k]*(1+1e-12) {
					t.Fatalf("stock %d exceeds certificate at year %d", stock, year)
				}
			}
			normalized, err := c.NormalizedGDPBound(j, year)
			if err != nil {
				t.Fatal(err)
			}
			if y/a.ReferenceBudget*math.Exp(-a.ReferenceLogGrowth*tt) > normalized*(1+1e-12) {
				t.Fatal("normalized envelope violated")
			}
		}
		if year == 500 {
			break
		}
		step, err := AdvanceEconomy(e, year, acts, &m)
		if err != nil {
			t.Fatalf("year %d: %v", year, err)
		}
		e = step.Next
	}
	t.Logf("500 deterministic macro transitions passed; maximum actual GDP/envelope ratio %.6g (loose bound, not a fit)", maxRatio)
}

func TestTailDiscountedMajorantAndRootLimit(t *testing.T) {
	e, m, a, _ := tailFixture()
	c, err := CertifyEconomyTail(e, &m, a)
	if err != nil {
		t.Fatal(err)
	}
	for _, discount := range []float64{.9, .97, .995} {
		for _, start := range []int{0, 60, 500} {
			bound, err := c.DiscountedTailBound(start, discount, 1)
			if err != nil {
				t.Fatal(err)
			}
			if !bound.ProvenFinite || bound.UpperBound == nil || math.Abs(bound.EffectiveRootLimit-discount) > 2e-15 {
				t.Fatal("wrong common-numeraire root limit")
			}
			partial := 0.
			for year := start; year < start+10000; year++ {
				partial += math.Pow(discount, float64(year)) * math.Pow(1+float64(year), c.PolynomialExponent)
			}
			if partial > *bound.UpperBound {
				t.Fatalf("finite partial sum %g exceeds infinite-tail majorant %g", partial, *bound.UpperBound)
			}
			atLargeYear := discount * math.Pow((1000002.)/(1000001.), c.PolynomialExponent)
			if math.Abs(atLargeYear-bound.EffectiveRootLimit) > 3e-6 {
				t.Fatal("discounted polynomial term ratio did not approach declared root limit")
			}
		}
	}
	if _, err = c.DiscountedTailBound(60, 1, 1); err == nil {
		t.Fatal("unit discount accepted for a positive polynomial envelope")
	}
	zero, err := c.DiscountedTailBound(60, .995, 0)
	if err != nil || zero.UpperBound == nil || *zero.UpperBound != 0 {
		t.Fatal("zero envelope must have zero tail")
	}
	zero, err = c.DiscountedTailBound(1, 0, 1)
	if err != nil || zero.UpperBound == nil || *zero.UpperBound != 0 {
		t.Fatal("zero discount must have no later tail")
	}
}

func TestTailRejectsOutsideCertifiedContracts(t *testing.T) {
	for _, which := range []string{"supply", "growth", "reference", "budget", "competence", "zero_growth", "jump"} {
		e, m, a, _ := tailFixture()
		switch which {
		case "supply":
			m.Supply[300] *= 1.01
		case "growth":
			m.Growth[300] *= 1.01
		case "reference":
			a.ReferenceLogGrowth = 0
		case "budget":
			a.ReferenceBudget = 0
		case "competence":
			a.MaxCompetence = math.NaN()
		case "zero_growth":
			a.ExogenousLogGrowth = 0
		case "jump":
			m.Constants[EconJump0] = -.1
		}
		if _, err := CertifyEconomyTail(e, &m, a); err == nil {
			t.Fatalf("accepted uncertified %s", which)
		}
	}
	e, m, a, acts := tailFixture()
	c, err := CertifyEconomyTail(e, &m, a)
	if err != nil {
		t.Fatal(err)
	}
	acts[0].Competence = 1.50001
	if c.ValidateActions(acts) == nil {
		t.Fatal("runtime action exceeded certified competence")
	}
	acts[0].Competence = 1
	acts[0].Quality = 1.01
	if c.ValidateActions(acts) == nil {
		t.Fatal("runtime action exceeded conversion bound")
	}
}

func TestTailCommonCurrencyUnitRescaling(t *testing.T) {
	e, m, a, _ := tailFixture()
	withoutArrears, err := CertifyEconomyTail(e, &m, a)
	if err != nil {
		t.Fatal(err)
	}
	e.DomesticArrears = [3]float64{100, 50, 5}
	original, err := CertifyEconomyTail(e, &m, a)
	if err != nil {
		t.Fatal(err)
	}
	if original.InputSHA256 == withoutArrears.InputSHA256 {
		t.Fatal("certificate provenance omitted the initial arrears state")
	}
	const scale = 1000.
	for j := 0; j < m.N; j++ {
		e.Stocks[j][EconK] *= scale
		e.Stocks[j][EconLD] *= scale
		e.Stocks[j][EconLE] *= scale
		e.DomesticArrears[j] *= scale
		m.Country[j][EconGDP] *= scale
		m.Country[j][EconK0] *= scale
		m.Country[j][EconEC] *= scale
	}
	m.Constants[EconResearchCost] *= scale
	m.Constants[EconFloor] *= scale
	a.ReferenceBudget *= scale
	rescaled, err := CertifyEconomyTail(e, &m, a)
	if err != nil {
		t.Fatal(err)
	}
	for j := 0; j < m.N; j++ {
		x, err := original.NormalizedGDPBound(j, 60)
		if err != nil {
			t.Fatal(err)
		}
		y, err := rescaled.NormalizedGDPBound(j, 60)
		if err != nil {
			t.Fatal(err)
		}
		if math.Abs(x-y) > 1e-12*x {
			t.Fatal("changing the common monetary unit changed the normalized bound")
		}
	}
}

func TestTailUtilityNeedsExplicitBoundedWeights(t *testing.T) {
	e, m, a, _ := tailFixture()
	c, err := CertifyEconomyTail(e, &m, a)
	if err != nil {
		t.Fatal(err)
	}
	x, err := c.UtilityCoefficient(TailUtilityAssumptions{AbsoluteCashWeight: 1, AttachmentPerHistoricalInvestment: .2, OtherBoundedUtility: 3})
	if err != nil || !econFinite(x) || x <= 3 {
		t.Fatalf("missing conservative utility envelope %g %v", x, err)
	}
	bound, err := c.DiscountedTailBound(60, .995, x)
	if err != nil || !bound.ProvenFinite {
		t.Fatal("bounded private utility did not inherit convergence")
	}
	if _, err = c.UtilityCoefficient(TailUtilityAssumptions{AbsoluteCashWeight: -1}); err == nil {
		t.Fatal("negative absolute utility bound accepted")
	}
}

func TestTailDomesticFundingContract(t *testing.T) {
	for _, which := range []string{"external_debt", "unfundable_owner_base"} {
		t.Run(which, func(t *testing.T) {
			e, m, a, _ := tailFixture()
			if which == "external_debt" {
				e.Stocks[1][EconLE] = math.SmallestNonzeroFloat64
			} else {
				m.Country[1][EconOrdinary] = .97
			}
			if _, err := CertifyEconomyTail(e, &m, a); err == nil {
				t.Fatalf("certified an unresolved domestic-funding boundary: %s", which)
			}
		})
	}
	e, m, a, actions := tailFixture()
	c, err := CertifyEconomyTail(e, &m, a)
	if err != nil {
		t.Fatal(err)
	}
	for _, share := range []float64{math.SmallestNonzeroFloat64, .5, 1} {
		actions[1].ExternalCreditShare = share
		if err = c.ValidateActions(actions); err == nil {
			t.Fatal("domestic certificate admitted an external-credit action")
		}
	}
	actions[1].ExternalCreditShare = 0
	if err = c.ValidateActions(actions); err != nil {
		t.Fatal("maximum legal domestic request was excluded", err)
	}
	// This is an exact cash-capacity boundary, not a strict-positive-margin
	// requirement: old service may use the whole existing owner cash base.
	m.Country[1][EconOrdinary] = 1 - 2*m.Constants[EconFund]
	if _, err = CertifyEconomyTail(e, &m, a); err != nil {
		t.Fatal("nonnegative boundary owner cash was rejected", err)
	}
}

func TestTailCashEnvelopeSurvivesGrowingDomesticArrears(t *testing.T) {
	e, m, a, actions := tailFixture()
	for j := 0; j < m.N; j++ {
		y := EconomicOutput(e, j, 0, &m)
		e.Stocks[j][EconLD] = 2 * y
		e.DomesticArrears[j] = 100 * y
	}
	c, err := CertifyEconomyTail(e, &m, a)
	if err != nil {
		t.Fatal(err)
	}
	if c.FundingContract != DomesticFundingContract {
		t.Fatal("certificate does not identify its fiscal transition")
	}
	// This finite, deliberately severe liability state is an accounting and
	// envelope fixture. It is not a claim that a frozen study path reaches it.
	for year := 0; year < 2; year++ {
		if err = c.ValidateActions(actions); err != nil {
			t.Fatal(err)
		}
		step, err := AdvanceEconomy(e, year, actions, &m)
		if err != nil {
			t.Fatal(err)
		}
		for j := 0; j < m.N; j++ {
			if step.J[j] != 0 || step.O[j] != 0 || step.T[j] != 0 {
				t.Fatal("arrears created a spendable project resource")
			}
			want := step.Y[j] * (1 - m.Country[j][EconOrdinary])
			if step.C[j] < 0 || math.Abs(step.C[j]-want) > 1e-12*math.Max(1, want) {
				t.Fatalf("unpaid claims leaked into actual cash: country %d year %d C=%g want=%g", j, year, step.C[j], want)
			}
			if step.Next.DomesticArrears[j] <= e.DomesticArrears[j] {
				t.Fatal("stress fixture lost the growing book-arrears case")
			}
			if step.Next.Stocks[j][EconLD]+step.Next.DomesticArrears[j] <= m.Constants[EconDebtCap]*step.Y[j] {
				t.Fatal("involuntary liabilities were silently clipped to the new-credit ceiling")
			}
			bound, err := c.NormalizedGDPBound(j, year)
			if err != nil {
				t.Fatal(err)
			}
			normalizedCash := step.C[j] / a.ReferenceBudget * math.Exp(-a.ReferenceLogGrowth*float64(year))
			if normalizedCash > bound*(1+1e-12) {
				t.Fatal("paid-cash envelope failed while arrears grew")
			}
		}
		e = step.Next
	}
	// The stock-growth diagnostic is deliberately above one. The finite
	// utility result must use paid cash, never an assumed bound on that stock.
	debtRoot := m.Discount * (1 + m.Constants[EconRD]) * math.Exp(-a.ReferenceLogGrowth)
	if debtRoot <= 1 {
		t.Fatal("fixture no longer exercises the debt-stock/utility distinction")
	}
	coefficient, err := c.UtilityCoefficient(TailUtilityAssumptions{AbsoluteCashWeight: 1, AttachmentPerHistoricalInvestment: .2, OtherBoundedUtility: 3})
	if err != nil {
		t.Fatal(err)
	}
	bound, err := c.DiscountedTailBound(60, m.Discount, coefficient)
	if err != nil || !bound.ProvenFinite {
		t.Fatal("actual-cash utility did not retain its finite majorant", err)
	}
}
