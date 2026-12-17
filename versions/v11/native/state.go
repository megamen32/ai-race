package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
)

type PowerRuleSpec struct {
	S        float64 `json:"s"`
	R        float64 `json:"r"`
	Te       int     `json:"te"`
	Selector string  `json:"selector"`
	Purge    bool    `json:"purge"`
	Se       float64 `json:"se"`
	Tau      int     `json:"tau"`
}
type RightsRuleSpec struct {
	AMin    float64 `json:"a_min"`
	OMin    float64 `json:"o_min"`
	Ts      int     `json:"ts"`
	QA      float64 `json:"q_a"`
	Blocker string  `json:"blocker"`
}
type Institution struct {
	Power  PowerRuleSpec  `json:"power"`
	Rights RightsRuleSpec `json:"rights"`
}
type Holder struct {
	Extended                                           *ExtendedOwnership `json:",omitempty"`
	ID, Person                                         uint64
	Control                                            float64
	Allocation                                         [3]float64
	Autonomy, Trust, Competence, Loyalty, Entrenchment float64
	// Original individual capability is retained through damage and recovery.
	BaseCompetence          float64
	OwnTarget               [3]float64
	Assets                  [3][3]float64
	Exposure, OwnInvestment [3]float64
	// Exposure remembers beneficiaries. Funding may be cut or restored without
	// deleting that memory; expiry suspends payments rather than deleting people.
	ProgramFunding           [3]float64
	Expiry                   [3]int
	Vetos                    int
	LastReturn, LastInvested float64
	LastFollowed             bool
	Political                bool
}
type PoliticalCountry struct {
	Holders                     []Holder
	Leader, Tenure              int
	Oracle                      [3]float64
	Fear, Transparency, LastGDP float64
	Rule                        Institution
	EmergencyRemaining          int
	EmergencyCaptured           bool
	ProgramAuthors              [3]uint64
	// An explicit mechanism-off intervention; it does not rewrite theta.
	AutonomyDisabled bool
}
type PublicHolderView struct {
	Extended                *ExtendedPublicOwnership `json:",omitempty"`
	ID, Person              uint64
	Control                 float64
	Allocation              [3]float64
	Autonomy, Entrenchment  float64
	Expiry                  [3]int
	Vetos                   int
	LastFollowed, Political bool
}
type PrivateHolderView struct {
	Extended                   *ExtendedPrivateOwnership `json:",omitempty"`
	ID, Person                 uint64
	Trust, Competence, Loyalty float64
	BaseCompetence             float64
	OwnTarget                  [3]float64
	Assets                     [3][3]float64
	Exposure, OwnInvestment    [3]float64
	ProgramFunding             [3]float64
	LastReturn, LastInvested   float64
}
type DecisionView struct {
	Holders                     []PublicHolderView
	Own                         PrivateHolderView
	Actor, Leader, Tenure       int
	Oracle                      [3]float64
	Fear, Transparency, LastGDP float64
	Rule                        Institution
	EmergencyRemaining          int
	EmergencyCaptured           bool
	ProgramAuthors              [3]uint64
	AutonomyDisabled            bool
	PublicReports               []float64
	OwnSignal                   float64
	InformationKey              string
}

func stateFinite(v float64) bool   { return !math.IsNaN(v) && !math.IsInf(v, 0) }
func stateFraction(v float64) bool { return stateFinite(v) && v >= 0 && v <= 1 }
func stateGrid(v float64, grid ...float64) bool {
	for _, x := range grid {
		if v == x {
			return true
		}
	}
	return false
}
func stateIntegerGrid(v int, grid ...int) bool {
	for _, x := range grid {
		if v == x {
			return true
		}
	}
	return false
}

func (p PowerRuleSpec) Validate() error {
	if !stateGrid(p.S, .3, .4, .5, .67, .8) || !stateGrid(p.R, 0, .51, .67) || !stateIntegerGrid(p.Te, 0, 4, 8, 12) {
		return fmt.Errorf("power rule is outside the declared s/r/term grid")
	}
	if p.Selector != "all_holders" && p.Selector != "inner_circle" {
		return fmt.Errorf("invalid selector")
	}
	if !stateGrid(p.Se, 0, .3, .4) || !stateIntegerGrid(p.Tau, 0, 1, 2, 4, 8) {
		return fmt.Errorf("invalid emergency grid")
	}
	if (p.Se == 0 && p.Tau != 0) || (p.Se > 0 && (p.Se >= p.S || p.Tau == 0)) {
		return fmt.Errorf("emergency requires se<s and a positive term, or se=tau=0")
	}
	return nil
}
func (p PowerRuleSpec) Family() string {
	if p.Validate() != nil {
		return ""
	}
	if p.R > 0 && p.Te > 0 && !p.Purge {
		return "D"
	}
	if p.R == 0 && p.Te == 0 {
		return "T"
	}
	return "H"
}
func (r RightsRuleSpec) Validate() error {
	if !stateGrid(r.AMin, 0, .25, .5) || !stateGrid(r.OMin, 0, .5, 1) || !stateIntegerGrid(r.Ts, 0, 4, 8) || !stateGrid(r.QA, .51, .67, .8) {
		return fmt.Errorf("rights rule is outside its declared grid")
	}
	if r.Blocker != "none" && r.Blocker != "opposition_quorum" {
		return fmt.Errorf("invalid rights blocker")
	}
	if r.Blocker == "none" && (r.AMin != 0 || r.OMin != 0) {
		return fmt.Errorf("unprotected floors must be canonicalized to zero")
	}
	return nil
}

// Match design.py: nominal promises without an independent blocker do not
// become effective protected floors. Other coordinates remain explicit.
func (r RightsRuleSpec) Canonical() RightsRuleSpec {
	if r.Blocker == "none" {
		r.AMin, r.OMin = 0, 0
	}
	return r
}
func (s Institution) Validate() error {
	if err := s.Power.Validate(); err != nil {
		return err
	}
	return s.Rights.Validate()
}
func (s Institution) Family() string {
	if s.Validate() != nil {
		return ""
	}
	return s.Power.Family()
}
func (s Institution) Canonical() Institution { s.Rights = s.Rights.Canonical(); return s }
func (p PoliticalCountry) Clone() PoliticalCountry {
	p.Holders = append([]Holder(nil), p.Holders...)
	for i, h := range p.Holders {
		if h.Extended != nil {
			x := *h.Extended
			p.Holders[i].Extended = &x
		}
	}
	return p
}
func ClonePoliticalCountry(p PoliticalCountry) PoliticalCountry { return p.Clone() }

func stateSimplex(row [3]float64, total float64) bool {
	sum := 0.
	for _, v := range row {
		if !stateFinite(v) || v < 0 {
			return false
		}
		sum += v
	}
	return stateFinite(total) && total >= 0 && math.Abs(sum-total) <= 1e-12*math.Max(1, total)
}

// A Holder is one political owner, not one administrative asset record. The
// last holder is a persistent nonvoting residual; it cannot become incumbent.
// Asset records may be split outside this list without creating more voters.
func (p PoliticalCountry) Validate() error {
	if err := p.Rule.Validate(); err != nil {
		return err
	}
	if len(p.Holders) < 2 || len(p.Holders) > 21 || p.Leader < 0 || p.Leader >= len(p.Holders)-1 || p.Tenure < 0 || p.EmergencyRemaining < 0 || p.EmergencyRemaining > p.Rule.Power.Tau {
		return fmt.Errorf("invalid political dimensions, tenure or emergency memory")
	}
	if p.EmergencyCaptured && (p.Rule.Power.Se <= 0 || p.Rule.Power.Tau <= 0) {
		return fmt.Errorf("captured emergency requires an underlying finite E rule")
	}
	if !stateSimplex(p.Oracle, 1) || !stateFinite(p.Fear) || p.Fear < 0 || !stateFraction(p.Transparency) || p.Transparency+1e-12 < p.Rule.Rights.OMin || !stateFinite(p.LastGDP) || p.LastGDP < 0 {
		return fmt.Errorf("invalid public political state")
	}
	ids, persons := map[uint64]bool{}, map[uint64]bool{}
	mass := 0.
	for i, h := range p.Holders {
		if err := extendedValidateHolder(h); err != nil {
			return err
		}
		if h.ID == 0 || h.Person == 0 || ids[h.ID] || persons[h.Person] {
			return fmt.Errorf("holder/person identities must be nonzero and unique")
		}
		ids[h.ID], persons[h.Person] = true, true
		if h.Political != (i < len(p.Holders)-1) {
			return fmt.Errorf("exactly the last holder must be the nonvoting residual")
		}
		autonomyValid := stateFraction(h.Autonomy)
		if p.AutonomyDisabled {
			autonomyValid = autonomyValid && h.Autonomy == 0
		} else {
			autonomyValid = autonomyValid && h.Autonomy+1e-12 >= p.Rule.Rights.AMin
		}
		if !stateFraction(h.Control) || !stateSimplex(h.Allocation, h.Control) || !autonomyValid || !stateFraction(h.Trust) || !stateFraction(h.Loyalty) || !stateFraction(h.Entrenchment) || !stateFinite(h.BaseCompetence) || h.BaseCompetence < .5 || h.BaseCompetence > 1.5 || !stateFinite(h.Competence) || h.Competence < 0 || h.Competence > h.BaseCompetence+1e-12 || !stateSimplex(h.OwnTarget, 1) {
			return fmt.Errorf("invalid holder %d ownership, action or latent type: control=%.17g allocation=%v autonomy=%.17g min_autonomy=%.17g disabled=%t trust=%.17g loyalty=%.17g entrenchment=%.17g base_competence=%.17g competence=%.17g own_target=%v", i, h.Control, h.Allocation, h.Autonomy, p.Rule.Rights.AMin, p.AutonomyDisabled, h.Trust, h.Loyalty, h.Entrenchment, h.BaseCompetence, h.Competence, h.OwnTarget)
		}
		if h.Vetos < 0 || !stateFinite(h.LastReturn) || !stateFinite(h.LastInvested) || h.LastInvested < 0 {
			return fmt.Errorf("invalid holder %d realized memory", i)
		}
		for d := 0; d < 3; d++ {
			if h.Expiry[d] < 0 || !stateFinite(h.Exposure[d]) || h.Exposure[d] < 0 || !stateFinite(h.OwnInvestment[d]) || h.OwnInvestment[d] < 0 || !stateFraction(h.ProgramFunding[d]) {
				return fmt.Errorf("invalid holder %d program memory", i)
			}
			for _, v := range h.Assets[d] {
				if !stateFinite(v) || v < 0 {
					return fmt.Errorf("invalid holder %d existing asset partition", i)
				}
			}
		}
		mass += h.Control
	}
	if math.Abs(mass-1) > 1e-12 || !holderHasControl(p.Holders[p.Leader]) {
		return fmt.Errorf("control mass must equal one and incumbent control must be positive")
	}
	return nil
}

// Specific assets may be a subset of the stocks (for example after ordinary
// unspecific investment). They may never add a second copy of K, H or E.
func (p PoliticalCountry) ValidateAgainstPhysical(physical [3]float64) error {
	if err := p.Validate(); err != nil {
		return err
	}
	var totals [3]float64
	for _, h := range p.Holders {
		for _, row := range h.Assets {
			for s, v := range row {
				totals[s] += v
			}
		}
	}
	for s, v := range physical {
		if !stateFinite(v) || v < 0 || !stateFinite(totals[s]) || totals[s] > v+1e-12*math.Max(1, v) {
			return fmt.Errorf("specific asset partition exceeds existing physical stock %d", s)
		}
	}
	return nil
}

// Modified Lentz continued fraction for the regularized incomplete beta.
// This is an initialization helper, not a simulator or posterior sampler.
func stateBetaFraction(a, b, x float64) (float64, error) {
	const tiny = 1e-300
	qab, qap, qam := a+b, a+1, a-1
	c, d := 1., 1-qab*x/qap
	if math.Abs(d) < tiny {
		d = tiny
	}
	d = 1 / d
	h := d
	for m := 1; m <= 400; m++ {
		mf, m2 := float64(m), float64(2*m)
		aa := mf * (b - mf) * x / ((qam + m2) * (a + m2))
		d = 1 + aa*d
		if math.Abs(d) < tiny {
			d = tiny
		}
		c = 1 + aa/c
		if math.Abs(c) < tiny {
			c = tiny
		}
		d = 1 / d
		h *= d * c
		aa = -(a + mf) * (qab + mf) * x / ((a + m2) * (qap + m2))
		d = 1 + aa*d
		if math.Abs(d) < tiny {
			d = tiny
		}
		c = 1 + aa/c
		if math.Abs(c) < tiny {
			c = tiny
		}
		d = 1 / d
		delta := d * c
		h *= delta
		if !stateFinite(h) {
			return 0, fmt.Errorf("nonfinite incomplete beta fraction")
		}
		if math.Abs(delta-1) <= 3e-15 {
			return h, nil
		}
	}
	return 0, fmt.Errorf("incomplete beta fraction reached numerical cap")
}

func stateBetaCDF(x, a, b, logBeta float64) (float64, error) {
	if x <= 0 {
		return 0, nil
	}
	if x >= 1 {
		return 1, nil
	}
	prefix := math.Exp(a*math.Log(x) + b*math.Log1p(-x) - logBeta)
	if x < (a+1)/(a+b+2) {
		f, err := stateBetaFraction(a, b, x)
		return prefix * f / a, err
	}
	f, err := stateBetaFraction(b, a, 1-x)
	return 1 - prefix*f/b, err
}

// BetaQuantile is an inverse regularized incomplete beta with bracketed
// Newton updates. Symmetry and a power-tail starting point keep the sub-unit
// shape tails resolved; fixed absolute-width bisection would lose them.
// The SciPy fixture validates the parameter range used by the frozen design.
func BetaQuantile(probability, alpha, beta float64) (float64, error) {
	if !stateFraction(probability) || !stateFinite(alpha) || !stateFinite(beta) || alpha <= 0 || beta <= 0 || !stateFinite(alpha+beta) {
		return 0, fmt.Errorf("invalid beta probability or shapes")
	}
	if probability == 0 || probability == 1 {
		return probability, nil
	}
	if probability > .5 {
		x, err := BetaQuantile(1-probability, beta, alpha)
		return 1 - x, err
	}
	if alpha == beta && probability == .5 {
		return .5, nil
	}
	if alpha == 1 {
		return -math.Expm1(math.Log1p(-probability) / beta), nil
	}
	if beta == 1 {
		return math.Exp(math.Log(probability) / alpha), nil
	}
	la, _ := math.Lgamma(alpha)
	lb, _ := math.Lgamma(beta)
	lab, _ := math.Lgamma(alpha + beta)
	logBeta := la + lb - lab
	if !stateFinite(logBeta) {
		return 0, fmt.Errorf("nonfinite beta normalization")
	}
	x := math.Exp((math.Log(probability) + math.Log(alpha) + logBeta) / alpha)
	if x == 0 {
		return 0, nil
	} // The lower-tail quantile is below representable range.
	x = math.Max(math.SmallestNonzeroFloat64, math.Min(math.Nextafter(1, 0), x))
	lo, hi := 0., 1.
	for iteration := 0; iteration < 256; iteration++ {
		cdf, err := stateBetaCDF(x, alpha, beta, logBeta)
		if err != nil {
			return 0, err
		}
		if !stateFraction(cdf) {
			return 0, fmt.Errorf("incomplete beta left probability range")
		}
		difference := cdf - probability
		if math.Abs(difference) <= 2e-14*probability {
			return x, nil
		}
		if difference < 0 {
			lo = x
		} else {
			hi = x
		}
		if math.Nextafter(lo, hi) >= hi {
			return (lo + hi) * .5, nil
		}
		pdf := math.Exp((alpha-1)*math.Log(x) + (beta-1)*math.Log1p(-x) - logBeta)
		next := x - difference/pdf
		if !stateFinite(next) || next <= lo || next >= hi {
			next = (lo + hi) * .5
		}
		if next == x {
			return x, nil
		}
		x = next
	}
	return 0, fmt.Errorf("beta quantile reached numerical cap")
}

func stateTypeAddress(base RandomAddress, id uint64, event string, index uint64) RandomAddress {
	base.Actor = id
	base.Event = fmt.Sprintf("%s|state_initial/%s/%d", base.Event, event, base.Index)
	base.Index = index
	return base
}
func stateNormalCDF(z float64) float64 { return .5 * math.Erfc(-z/math.Sqrt2) }

// No policy family is an input. All classes receive these same persistent
// types and physical partitions before the caller installs a candidate rule.
// Initial voluntary autonomy/transparency are the common zero reference
// floors. The caller must enforce a candidate's effective floors before use.
// Own targets are independent Dirichlet(1,1,1) draws from addressed exponential
// weights, shared across class counterfactuals and distinct from the oracle.
func InitializePoliticalCountry(width int, leaderShare, residual float64, params map[string]float64, address RandomAddress, physical [3]float64) (PoliticalCountry, error) {
	var p PoliticalCountry
	if width < 1 || width > 20 || !stateFraction(leaderShare) || leaderShare <= 0 || !stateFraction(residual) || leaderShare+residual > 1 || (width == 1 && math.Abs(leaderShare+residual-1) > 1e-12) {
		return p, fmt.Errorf("invalid width, incumbent share or residual mass")
	}
	if address.Namespace == "" || address.World == "" || address.Country < 0 || address.Country > 2 || address.Year < 0 {
		return p, fmt.Errorf("initial types require an explicit valid random address")
	}
	mu, hasMean := params["trust_mean"]
	concentration, hasConcentration := params["trust_concentration"]
	rho, hasCorrelation := params["loyalty_trust_correlation"]
	if !hasMean || !hasConcentration || !hasCorrelation || !stateFraction(mu) || !stateFinite(concentration) || concentration <= 0 || !stateFinite(rho) || rho < -1 || rho > 1 {
		return p, fmt.Errorf("invalid persistent-type parameters")
	}
	for _, v := range physical {
		if !stateFinite(v) || v < 0 {
			return p, fmt.Errorf("invalid initial physical stock")
		}
	}
	p.Rule = Institution{Power: PowerRuleSpec{S: .67, R: .51, Te: 4, Selector: "all_holders"}, Rights: RightsRuleSpec{QA: .67, Blocker: "none"}}
	p.Oracle = [3]float64{1.0 / 3, 1.0 / 3, 1.0 / 3}
	p.Holders = make([]Holder, width+1)
	for i := range p.Holders {
		h := &p.Holders[i]
		h.ID = uint64(i + 1)
		h.Political = i < width
		if i == width {
			h.ID = ^uint64(0)
			h.Control = residual
		} else if i == 0 {
			h.Control = leaderShare
		} else {
			h.Control = (1 - leaderShare - residual) / float64(width-1)
		}
		h.Person = h.ID
		z := AddressedNormal(stateTypeAddress(address, h.ID, "trust_latent", 0))
		independent := AddressedNormal(stateTypeAddress(address, h.ID, "loyalty_residual", 0))
		h.Loyalty = stateNormalCDF(rho*z + math.Sqrt(math.Max(0, 1-rho*rho))*independent)
		h.Trust = mu
		if mu > 0 && mu < 1 {
			value, err := BetaQuantile(stateNormalCDF(z), mu*concentration, (1-mu)*concentration)
			if err != nil {
				return PoliticalCountry{}, err
			}
			h.Trust = value
		}
		competence, err := BetaQuantile(AddressedUniform(stateTypeAddress(address, h.ID, "competence", 0)), 2, 2)
		if err != nil {
			return PoliticalCountry{}, err
		}
		h.Competence = .5 + competence
		h.BaseCompetence = h.Competence
		targetSum := 0.
		for d := 0; d < 3; d++ {
			h.Allocation[d] = h.Control / 3
			h.ProgramFunding[d] = 1
			for s := 0; s < 3; s++ {
				h.Assets[d][s] = h.Control * physical[s] / 3
			}
			h.OwnTarget[d] = -math.Log(AddressedUniform(stateTypeAddress(address, h.ID, "own_target", uint64(d))))
			targetSum += h.OwnTarget[d]
		}
		for d := 0; d < 3; d++ {
			h.OwnTarget[d] /= targetSum
		}
	}
	if err := p.ValidateAgainstPhysical(physical); err != nil {
		return PoliticalCountry{}, err
	}
	return p, nil
}

// Public reports must be prepared from the declared noisy information channel
// before this projection. LastReturn is true realized private return: only the
// actor's own value is exposed. No future seed/address, other latent type,
// private target, true private return or hidden loss ledger is copied.
func BuildDecisionView(state PoliticalCountry, actor int, publicReports []float64, ownSignal float64) (DecisionView, error) {
	var view DecisionView
	if err := state.Validate(); err != nil {
		return view, err
	}
	if actor < 0 || actor >= len(state.Holders) || len(publicReports) != len(state.Holders) || !stateFinite(ownSignal) {
		return view, fmt.Errorf("invalid actor or observation dimensions")
	}
	for _, v := range publicReports {
		if !stateFinite(v) {
			return view, fmt.Errorf("nonfinite public report")
		}
	}
	view = DecisionView{Actor: actor, Leader: state.Leader, Tenure: state.Tenure, Oracle: state.Oracle, Fear: state.Fear, Transparency: state.Transparency, LastGDP: state.LastGDP, Rule: state.Rule, EmergencyRemaining: state.EmergencyRemaining, EmergencyCaptured: state.EmergencyCaptured, ProgramAuthors: state.ProgramAuthors, AutonomyDisabled: state.AutonomyDisabled, PublicReports: append([]float64(nil), publicReports...), OwnSignal: ownSignal}
	view.Holders = make([]PublicHolderView, len(state.Holders))
	for i, h := range state.Holders {
		view.Holders[i] = PublicHolderView{Extended: extendedPublic(h), ID: h.ID, Person: h.Person, Control: h.Control, Allocation: h.Allocation, Autonomy: h.Autonomy, Entrenchment: h.Entrenchment, Expiry: h.Expiry, Vetos: h.Vetos, LastFollowed: h.LastFollowed, Political: h.Political}
	}
	h := state.Holders[actor]
	view.Own = PrivateHolderView{Extended: extendedPrivate(h), ID: h.ID, Person: h.Person, Trust: h.Trust, Competence: h.Competence, BaseCompetence: h.BaseCompetence, Loyalty: h.Loyalty, OwnTarget: h.OwnTarget, Assets: h.Assets, Exposure: h.Exposure, OwnInvestment: h.OwnInvestment, ProgramFunding: h.ProgramFunding, LastReturn: h.LastReturn, LastInvested: h.LastInvested}
	encoded, err := json.Marshal(view)
	if err != nil {
		return DecisionView{}, err
	}
	digest := sha256.Sum256(append([]byte("ai-race-v11-decision-view/1\x00"), encoded...))
	view.InformationKey = hex.EncodeToString(digest[:])
	return view, nil
}
