package main

import (
	"crypto/sha256"
	"encoding/binary"
	"fmt"
	"math"
	"math/big"
	"sort"
	"strconv"
	"strings"
)

// The inherited constants are explicit money/identity mechanisms, not regime
// coefficients: v10/engine.py Config and v10/kernel.cpp end_authority/after_purge.
const (
	PowerPurgeTransfer        = .5
	PowerCompetenceRecovery   = .02
	PowerRefusalCostGDP       = .01
	PowerDelegationCostBudget = .02
)

type PowerValueContext struct {
	Actor, Country, GlobalYear      int
	FutureAmendments                bool
	Stage, CandidateID              string
	OwnCashCost                     float64
	AgendaStage                     string
	OwnAvailableCash, ProjectBudget float64
}

type PowerPhaseOptions struct {
	Country                      int
	Rules                        []Institution
	PublicSupport, AvailableCash []float64
	ProjectBudget                float64
	Project                      func(SimulationState, int, int) (PlannerObservation, error)
	// Returns this actor's TOTAL expected private utility, including the quoted
	// funded cost. Other actors' utility vectors are never passed to this callback.
	Value           func(PlannerObservation, PowerMove, PowerValueContext) (float64, error)
	Draw            func(event string, immutablePerson uint64, index uint64) float64
	DrawNamespace   string
	Audit           bool
	Phase           string // ordinary/amendment; RunPowerPhase supplies the public sequence
	commit          func(stage string, receipt PowerReceipt) error
	trainingCapture func(SimulationState, []float64, PlannerObservation, PowerMove, PowerValueContext) error
	// Development rollout-decision mode only: replaces Value for actual
	// political decisions with paired rollouts from the generative root.
	rolloutValue   func(SimulationState, []float64, PlannerObservation, PowerMove, PowerValueContext, *rolloutDecisionCache) (float64, error)
	proposerScreen bool
	rolloutTopN    int
	rolloutOwnOnly bool
}

type PowerHeadReplacement struct {
	Index                          int
	HolderID, OldPerson, NewPerson uint64
}
type PowerReceipt struct {
	Accepted, Conditional, Success, LeaderChanged        bool
	Reason                                               string
	Moves                                                []PowerMove
	Children                                             []PowerReceipt
	CashCosts, CashAfter                                 []float64
	CostOwners                                           []uint64
	TotalCashCost, ConsumptionBurn                       float64
	OldLeader, NewLeader                                 int
	OldLeaderPerson, NewLeaderPerson                     uint64
	ReplacedHeads                                        []PowerHeadReplacement
	RuleBefore, RuleAfter                                Institution
	Coalition                                            CoalitionResult
	Selectors                                            []int
	SelectorScores, SelectorProbabilities                []float64
	CandidateCount, ValueCalls, MaxCandidatesPerDecision int
	CandidateLimitHit                                    bool
	// Successful events only. Stage8 applies FearShock after decaying the
	// surviving incumbent's pre-phase fear; attempts and failed purges add zero.
	PurgeCount                                  int
	FearShock                                   float64
	ControlResidual, AssetResidual              float64
	ControlRoundoffCorrection                   float64 `json:",omitempty"`
	EffectiveFamilyBefore, EffectiveFamilyAfter string
}

// E changes a project-approval threshold, not ownership or the protected
// constitutional amendment threshold. A captured state is reported separately
// from its initial assignment/nominal rule in all study comparisons.
func EffectiveProjectSupport(p PoliticalCountry) float64 {
	if p.EmergencyRemaining > 0 || p.EmergencyCaptured {
		return p.Rule.Power.Se
	}
	return p.Rule.Power.S
}
func EffectivePowerFamily(p PoliticalCountry) string {
	if p.EmergencyCaptured {
		return "T"
	}
	return p.Rule.Family()
}
func PowerElectionDue(p PoliticalCountry) bool {
	return !p.EmergencyCaptured && p.Rule.Power.Te > 0 && (p.Tenure+1)%p.Rule.Power.Te == 0
}

func powerActive(p PoliticalCountry, i int) bool {
	return i >= 0 && i < len(p.Holders) && p.Holders[i].Political && holderHasControl(p.Holders[i])
}
func powerRulesEqual(a, b Institution) bool { return a == b }
func powerRuleID(r Institution) string {
	p, q := r.Power, r.Rights
	return fmt.Sprintf("%g/%g/%d/%s/%t/%g/%d|%g/%g/%d/%g/%s", p.S, p.R, p.Te, p.Selector, p.Purge, p.Se, p.Tau, q.AMin, q.OMin, q.Ts, q.QA, q.Blocker)
}
func PowerMoveID(a PowerMove) string {
	var b strings.Builder
	fmt.Fprintf(&b, "%s/%d/%d/%s/", a.Kind, a.Proposer, a.Target, powerRuleID(a.NewRule))
	for _, member := range a.Members {
		if member {
			b.WriteByte('1')
		} else {
			b.WriteByte('0')
		}
	}
	return b.String()
}

func powerValidate(s SimulationState, m *SimulationModel, o PowerPhaseOptions) error {
	if m == nil || o.Country < 0 || o.Country >= 3 || s.Year < 0 {
		return fmt.Errorf("invalid power-phase model/country/year")
	}
	p := s.Countries[o.Country]
	if err := p.Validate(); err != nil {
		return err
	}
	if len(o.AvailableCash) != len(p.Holders) || !gameFinite(o.ProjectBudget) || o.ProjectBudget < 0 {
		return fmt.Errorf("power actions need actual current owner balances and a known nonnegative project budget")
	}
	for _, v := range o.AvailableCash {
		if !gameFinite(v) || v < 0 {
			return fmt.Errorf("invalid available private balance")
		}
	}
	if o.Draw == nil || o.DrawNamespace == "" {
		return fmt.Errorf("explicit addressed power randomness is required")
	}
	if len(o.PublicSupport) != 0 && len(o.PublicSupport) != len(p.Holders) {
		return fmt.Errorf("public support vector has wrong dimension")
	}
	for _, v := range o.PublicSupport {
		if !gameFinite(v) || v < 0 || v > 1 {
			return fmt.Errorf("public prior support must be a probability")
		}
	}
	return nil
}

func powerReceipt(p PoliticalCountry, o PowerPhaseOptions) PowerReceipt {
	r := PowerReceipt{CashCosts: make([]float64, len(p.Holders)), CashAfter: gameCopy(o.AvailableCash), CostOwners: make([]uint64, len(p.Holders)), OldLeader: p.Leader, NewLeader: p.Leader, OldLeaderPerson: p.Holders[p.Leader].Person, NewLeaderPerson: p.Holders[p.Leader].Person, RuleBefore: p.Rule, RuleAfter: p.Rule, EffectiveFamilyBefore: EffectivePowerFamily(p), EffectiveFamilyAfter: EffectivePowerFamily(p)}
	for i, h := range p.Holders {
		r.CostOwners[i] = h.Person
	}
	return r
}

func powerParam(m *SimulationModel, key string) (float64, error) {
	v, ok := m.Parameters[key]
	if !ok || !gameFinite(v) {
		return 0, fmt.Errorf("missing/nonfinite power parameter %s", key)
	}
	return v, nil
}
func powerDraw(o PowerPhaseOptions, event string, person uint64, index uint64) (float64, error) {
	u := o.Draw(event, person, index)
	if !gameFinite(u) || u < 0 || u >= 1 {
		return 0, fmt.Errorf("power draw is outside [0,1)")
	}
	return u, nil
}

func powerCosts(p PoliticalCountry, a PowerMove, m *SimulationModel, o PowerPhaseOptions) ([]float64, float64, error) {
	total := 0.0
	switch a.Kind {
	case "purge":
		cost, err := powerParam(m, "purge_cost")
		if err != nil {
			return nil, 0, err
		}
		if cost < 0 || cost > 1 {
			return nil, 0, fmt.Errorf("invalid purge cost")
		}
		total = cost * p.LastGDP
	case "emergency_capture":
		total = PowerRefusalCostGDP * p.LastGDP
	case "emergency_grant":
		total = PowerDelegationCostBudget * o.ProjectBudget
	}
	// No extra ordinary-coup or amendment fee is invented. Their consequences
	// enter the common private continuation; specified force costs are above.
	costs := make([]float64, len(p.Holders))
	posted := 0.0
	for i, h := range p.Holders {
		costs[i] = total * h.Control
		if !gameFinite(costs[i]) {
			return nil, 0, fmt.Errorf("nonfinite power cost")
		}
		posted += costs[i]
	}
	return costs, posted, nil
}

func powerFund(costs []float64, o PowerPhaseOptions) bool {
	for i, cost := range costs {
		if cost > o.AvailableCash[i]+1e-12*math.Max(1, o.AvailableCash[i]) {
			return false
		}
	}
	return true
}

func powerStructural(p PoliticalCountry, a PowerMove, m *SimulationModel) string {
	if a.Kind == "" || a.Kind == "retain" {
		return ""
	}
	if !powerActive(p, a.Proposer) {
		return "ineligible_proposer"
	}
	if a.Kind != "amend" && a.NewRule != (Institution{}) {
		return "non_amendment_cannot_rewrite_rights"
	}
	switch a.Kind {
	case "amend":
		if a.NewRule.Validate() != nil {
			return "invalid_proposed_rule"
		}
		if powerRulesEqual(a.NewRule, p.Rule) && !p.EmergencyCaptured {
			return "no_rule_change"
		}
	case "election":
		if !PowerElectionDue(p) {
			return "no_scheduled_election"
		}
		if !powerActive(p, a.Target) {
			return "ineligible_candidate"
		}
	case "recall":
		if p.EmergencyCaptured || p.Rule.Power.R == 0 {
			return "recall_not_authorized"
		}
		if a.Proposer == p.Leader || !powerActive(p, a.Target) || a.Target == p.Leader {
			return "invalid_recall"
		}
	case "coup":
		if a.Proposer == p.Leader || !powerActive(p, a.Target) || a.Target == p.Leader {
			return "invalid_coup"
		}
		if len(a.Members) != len(p.Holders) || !a.Members[a.Proposer] || !a.Members[a.Target] || a.Members[p.Leader] {
			return "invalid_coup_coalition"
		}
	case "purge":
		if !p.Rule.Power.Purge || m.MechanismMask&(1<<5) == 0 {
			return "purge_not_authorized"
		}
		if a.Proposer != p.Leader || !powerActive(p, a.Target) || a.Target == p.Leader {
			return "invalid_purge_target"
		}
	case "emergency_grant":
		if m.MechanismMask&(1<<5) == 0 || p.Rule.Power.Se <= 0 || p.Rule.Power.Tau <= 0 || p.EmergencyRemaining > 0 || p.EmergencyCaptured || a.Proposer != p.Leader {
			return "emergency_grant_not_authorized"
		}
	case "emergency_return":
		if a.Proposer != p.Leader || (!p.EmergencyCaptured && p.EmergencyRemaining <= 0) {
			return "no_emergency_to_return"
		}
	case "emergency_capture":
		if m.MechanismMask&(1<<5) == 0 || a.Proposer != p.Leader || p.EmergencyCaptured || p.EmergencyRemaining != 1 || p.Rule.Power.Se <= 0 {
			return "no_expiring_delegation_to_refuse"
		}
	default:
		return "unknown_power_move"
	}
	return ""
}

func powerProtectedRepeal(old, new RightsRuleSpec) bool {
	if old.Blocker != "opposition_quorum" {
		return false
	}
	return new.Blocker != old.Blocker || new.AMin < old.AMin || new.OMin < old.OMin || new.QA < old.QA || new.Ts != old.Ts
}

func powerParticipation(p PoliticalCountry, a PowerMove, quorum float64, protected bool) (CoalitionResult, error) {
	n := len(p.Holders)
	if len(a.Members) != n || len(a.Baseline) != n || len(a.Proposed) != n {
		return CoalitionResult{Reason: "missing_utility_receipt"}, nil
	}
	weights := make([]float64, n)
	dissent := make([]bool, n)
	for i, h := range p.Holders {
		weights[i] = h.Control
		if a.Members[i] && !powerActive(p, i) {
			return CoalitionResult{Reason: "ineligible_coalition_member"}, nil
		}
		dissent[i] = h.Political && holderHasControl(h) && !a.Members[i] && a.Proposed[i] <= a.Baseline[i]+GameUtilityTieTolerance
	}
	return CheckCoalition(CoalitionRequest{Weights: weights, ExtendedWeights: extendedDecisionWeights(p), Members: a.Members, Proposer: a.Proposer, CurrentQuorum: quorum, Baseline: a.Baseline, Proposed: a.Proposed, ProtectedRepeal: protected, ProtectedDissent: dissent})
}

func powerCoupParticipation(p PoliticalCountry, a PowerMove) (CoalitionResult, error) {
	n := len(p.Holders)
	r := CoalitionResult{}
	if len(a.Baseline) != n || len(a.Proposed) != n || len(a.Members) != n {
		return CoalitionResult{Reason: "missing_utility_receipt"}, nil
	}
	if err := gameUtilityVector(a.Baseline, n); err != nil {
		return r, err
	}
	if err := gameUtilityVector(a.Proposed, n); err != nil {
		return r, err
	}
	for i, member := range a.Members {
		if !member {
			continue
		}
		if !powerActive(p, i) {
			r.Reason = "ineligible_coalition_member"
			return r, nil
		}
		r.Support += p.Holders[i].Control
		gain := a.Proposed[i] - a.Baseline[i]
		if gain < -GameUtilityTieTolerance {
			r.Reason = "individual_participation"
			return r, nil
		}
		if gain > GameUtilityTieTolerance {
			r.HasStrictGain = true
		}
	}
	if !r.HasStrictGain {
		r.Reason = "no_strict_gain"
		return r, nil
	}
	r.Passed = true
	r.Reason = "voluntary_force_coalition"
	return r, nil
}

func powerApproval(p PoliticalCountry, a PowerMove) (CoalitionResult, error) {
	switch a.Kind {
	case "amend":
		return powerParticipation(p, a, p.Rule.Rights.QA, powerProtectedRepeal(p.Rule.Rights, a.NewRule.Rights))
	case "recall":
		if len(a.Members) == len(p.Holders) && a.Members[p.Leader] {
			return CoalitionResult{Reason: "incumbent_cannot_vote_own_recall"}, nil
		}
		return powerParticipation(p, a, p.Rule.Power.R, false)
	case "emergency_grant":
		return powerParticipation(p, a, p.Rule.Power.S, false)
	case "coup":
		return powerCoupParticipation(p, a)
	}
	return CoalitionResult{Passed: true, Reason: "explicit_current_authority"}, nil
}

func powerTotals(p PoliticalCountry) (float64, [3]float64) {
	control := 0.0
	assets := [3]float64{}
	for _, h := range p.Holders {
		control += h.Control
		for _, row := range h.Assets {
			for k, v := range row {
				assets[k] += v
			}
		}
	}
	return control, assets
}

func powerTransfer(p *PoliticalCountry, from, to int, fraction float64) (float64, error) {
	if extendedCountry(*p) {
		return powerTransferExtended(p, from, to, fraction)
	}
	a, b := &p.Holders[from], &p.Holders[to]
	moved := a.Control * fraction
	a.Control -= moved
	b.Control += moved
	for d := 0; d < 3; d++ {
		x := a.Allocation[d] * fraction
		a.Allocation[d] -= x
		b.Allocation[d] += x
		for k := 0; k < 3; k++ {
			x = a.Assets[d][k] * fraction
			a.Assets[d][k] -= x
			b.Assets[d][k] += x
		}
	}
	// Execution history, private returns and latent beliefs are NOT allocations
	// or assets and must not be transferred with a resource ownership row.
	a.Entrenchment = 0
	// Preserve every representable minority share. The validated input simplex
	// can carry a few ulps of rounding mass; adding a purge transfer to its
	// dominant holder can then round just above one. Only that invalid boundary
	// is reconciled, using the exact complement of all unchanged smaller rows.
	// Ordinary transfers retain their historical binary64 arithmetic bitwise.
	correction := 0.
	if b.Control > 1 {
		rest := new(big.Rat)
		for i, h := range p.Holders {
			if i != to {
				rest.Add(rest, new(big.Rat).SetFloat64(h.Control))
			}
		}
		target, _ := new(big.Rat).Sub(big.NewRat(1, 1), rest).Float64()
		bound := (8*float64(len(p.Holders)) + 8) * math.Ldexp(1, -52)
		correction = target - b.Control
		if !stateFraction(target) || math.Abs(correction) > bound {
			return 0, fmt.Errorf("political control transfer exceeds binary64 roundoff bound")
		}
		b.Control = target
	}
	return correction, nil
}

func powerReplaceLeader(p *PoliticalCountry, target int) {
	old := p.Leader
	if p.Holders[old].Person == p.Holders[target].Person {
		return
	}
	p.Holders[old].Entrenchment = 0
	p.Holders[target].Entrenchment = 0
	p.Holders[old].OwnInvestment = [3]float64{}
	if p.Holders[old].Extended != nil {
		x := *p.Holders[old].Extended
		x.OwnInvestment = [3]Extended{}
		p.Holders[old] = withOwnership(p.Holders[old], x)
	}
	p.Holders[target].OwnInvestment = [3]float64{}
	if p.Holders[target].Extended != nil {
		x := *p.Holders[target].Extended
		x.OwnInvestment = [3]Extended{}
		p.Holders[target] = withOwnership(p.Holders[target], x)
	}
	p.Leader = target
	p.Tenure = 0
	p.Fear = 0
	p.EmergencyRemaining = 0
	// Captured institutional authority survives an ordinary coup. Temporary E
	// was person-bound; only a return or binding constitutional change ends capture.
}

func powerNewPerson(p PoliticalCountry, s SimulationState, m *SimulationModel, country, target int) uint64 {
	key := fmt.Sprintf("v11-head/1|%s|%d|%d|%d|%d", m.WorldID, s.Year, country, p.Holders[target].ID, p.Holders[target].Person)
	hash := sha256.Sum256([]byte(key))
	id := binary.LittleEndian.Uint64(hash[:8]) | (uint64(1) << 63)
	for {
		used := id == 0 || id == ^uint64(0)
		for _, h := range p.Holders {
			used = used || h.Person == id
		}
		if !used {
			return id
		}
		id++
	}
}

func powerNewHead(p *PoliticalCountry, s SimulationState, m *SimulationModel, o PowerPhaseOptions, target int) (PowerHeadReplacement, error) {
	h := &p.Holders[target]
	change := PowerHeadReplacement{Index: target, HolderID: h.ID, OldPerson: h.Person, NewPerson: powerNewPerson(*p, s, m, o.Country, target)}
	mu, err := powerParam(m, "trust_mean")
	if err != nil {
		return change, err
	}
	conc, err := powerParam(m, "trust_concentration")
	if err != nil {
		return change, err
	}
	rho, err := powerParam(m, "loyalty_trust_correlation")
	if err != nil {
		return change, err
	}
	if mu < 0 || mu > 1 || conc <= 0 || rho < -1 || rho > 1 {
		return change, fmt.Errorf("invalid persistent replacement-type distribution")
	}
	normal := func(event string) (float64, error) {
		u, e := powerDraw(o, event, change.NewPerson, 0)
		if e != nil {
			return 0, e
		}
		v, e := powerDraw(o, event, change.NewPerson, 1)
		if e != nil {
			return 0, e
		}
		u = math.Max(u, 1.0/9007199254740992.0)
		return math.Sqrt(-2*math.Log(u)) * math.Cos(2*math.Pi*v), nil
	}
	z, err := normal("power/new_head/trust")
	if err != nil {
		return change, err
	}
	ind, err := normal("power/new_head/loyalty")
	if err != nil {
		return change, err
	}
	h.Person = change.NewPerson
	h.Trust = mu
	if mu > 0 && mu < 1 {
		h.Trust, err = BetaQuantile(stateNormalCDF(z), mu*conc, (1-mu)*conc)
		if err != nil {
			return change, err
		}
	}
	h.Loyalty = stateNormalCDF(rho*z + math.Sqrt(math.Max(0, 1-rho*rho))*ind)
	u, err := powerDraw(o, "power/new_head/competence", h.Person, 0)
	if err != nil {
		return change, err
	}
	q, err := BetaQuantile(u, 2, 2)
	if err != nil {
		return change, err
	}
	h.BaseCompetence = .5 + q
	h.Competence = h.BaseCompetence
	total := 0.0
	for d := 0; d < 3; d++ {
		u, err = powerDraw(o, "power/new_head/own_target", h.Person, uint64(d))
		if err != nil {
			return change, err
		}
		h.OwnTarget[d] = -math.Log(math.Max(u, 1.0/9007199254740992.0))
		total += h.OwnTarget[d]
	}
	for d := range h.OwnTarget {
		h.OwnTarget[d] /= total
	}
	if m.MechanismMask&(1<<1) == 0 {
		h.Trust = m.OffTrust
		h.Loyalty = .5
		h.BaseCompetence = 1
		h.Competence = 1
	}
	h.Entrenchment = 0
	h.OwnInvestment = [3]float64{}
	h.LastReturn = 0
	h.LastInvested = 0
	h.LastFollowed = false
	h.Vetos = 0
	if h.Extended != nil {
		x := *h.Extended
		x.OwnInvestment = [3]Extended{}
		x.LastInvested = Extended{}
		*h = withOwnership(*h, x)
	}
	return change, nil
}

func powerContest(a, b, exponent float64) (float64, error) {
	if !gameFinite(a) || !gameFinite(b) || a < 0 || b < 0 || !gameFinite(exponent) || exponent <= 0 || (a == 0 && b == 0) {
		return 0, fmt.Errorf("invalid force contest")
	}
	if a == 0 {
		return 0, nil
	}
	if b == 0 {
		return 1, nil
	}
	x, y := math.Pow(a, exponent), math.Pow(b, exponent)
	const smallestNormal = 0x1p-1022
	if x >= smallestNormal && y >= smallestNormal && gameFinite(x+y) {
		return x / (x + y), nil
	}
	// The law is homogeneous in force. Scale before exponentiation when the
	// direct powers have lost their precision or their sum cannot be stored.
	if a <= b {
		r := powerRelativeForce(a, b, exponent)
		return r / (1 + r), nil
	}
	r := powerRelativeForce(b, a, exponent)
	return 1 / (1 + r), nil
}

func powerRelativeForce(smaller, larger, exponent float64) float64 {
	ratio := smaller / larger
	if ratio >= 0x1p-1022 {
		return math.Pow(ratio, exponent)
	}
	smallFraction, smallExp := math.Frexp(smaller)
	largeFraction, largeExp := math.Frexp(larger)
	logRatio := math.Log(smallFraction/largeFraction) + float64(smallExp-largeExp)*math.Ln2
	return math.Exp(exponent * logRatio)
}

func powerExecute(s SimulationState, a PowerMove, m *SimulationModel, o PowerPhaseOptions, conditional bool) (SimulationState, PowerReceipt, error) {
	if err := powerValidate(s, m, o); err != nil {
		return s, PowerReceipt{}, err
	}
	p := s.Countries[o.Country]
	r := powerReceipt(p, o)
	r.Conditional = conditional
	if a.Kind == "" {
		a.Kind = "retain"
	}
	if reason := powerStructural(p, a, m); reason != "" {
		r.Reason = reason
		return s.Clone(), r, nil
	}
	if !conditional {
		approval, err := powerApproval(p, a)
		if err != nil {
			return s, r, err
		}
		r.Coalition = approval
		if !approval.Passed {
			r.Reason = approval.Reason
			return s.Clone(), r, nil
		}
	}
	costs, total, err := powerCosts(p, a, m, o)
	if err != nil {
		return s, r, err
	}
	if !powerFund(costs, o) {
		r.Reason = "unfunded_cost"
		return s.Clone(), r, nil
	}
	r.CashCosts = costs
	r.TotalCashCost = total
	r.ConsumptionBurn = total
	for i, cost := range costs {
		r.CashAfter[i] = math.Max(0, r.CashAfter[i]-cost)
	}
	next := s.Clone()
	pc := &next.Countries[o.Country]
	oldControl, oldAssets := powerTotals(*pc)
	r.Accepted = true
	r.Success = true
	r.Reason = "executed"
	r.Moves = []PowerMove{a}
	switch a.Kind {
	case "retain":
		r.Reason = "retained"
	case "amend":
		pc.Rule = a.NewRule
		pc.EmergencyCaptured = false
		pc.EmergencyRemaining = 0
		pc.Transparency = math.Max(pc.Transparency, pc.Rule.Rights.OMin)
		for i := range pc.Holders {
			if !pc.AutonomyDisabled {
				pc.Holders[i].Autonomy = math.Max(pc.Holders[i].Autonomy, pc.Rule.Rights.AMin)
			}
			pc.Holders[i].Vetos = 0
		}
	case "election", "recall":
		powerReplaceLeader(pc, a.Target)
	case "emergency_grant":
		pc.EmergencyRemaining = pc.Rule.Power.Tau
	case "emergency_return":
		pc.EmergencyRemaining = 0
		pc.EmergencyCaptured = false
	case "purge":
		exponent, e := powerParam(m, "contest_m")
		if e != nil {
			return s, r, e
		}
		prob, e := powerContestHolders(pc.Holders[pc.Leader], pc.Holders[a.Target], exponent)
		if e != nil {
			return s, r, e
		}
		draw, e := powerDraw(o, "power/purge/contest", pc.Holders[a.Target].Person, 0)
		if e != nil {
			return s, r, e
		}
		r.Success = draw < prob
		if r.Success {
			r.ControlRoundoffCorrection, err = powerTransfer(pc, a.Target, pc.Leader, PowerPurgeTransfer)
			if err != nil {
				return s, r, err
			}
			change, e := powerNewHead(pc, s, m, o, a.Target)
			if e != nil {
				return s, r, e
			}
			r.ReplacedHeads = append(r.ReplacedHeads, change)
			loss, e := powerParam(m, "purge_competence_loss")
			if e != nil {
				return s, r, e
			}
			if loss < 0 || loss > 1 {
				return s, r, fmt.Errorf("invalid purge competence loss")
			}
			for i := range pc.Holders {
				pc.Holders[i].Competence *= 1 - loss
			}
			r.PurgeCount = 1
			r.FearShock = 1
			pc.Fear += 1 // approved O5: fear_next=(1-decay)*fear+purge indicator
		} else {
			old := pc.Leader
			r.ControlRoundoffCorrection, err = powerTransfer(pc, old, a.Target, PowerPurgeTransfer)
			if err != nil {
				return s, r, err
			}
			powerReplaceLeader(pc, a.Target)
		}
	case "coup", "emergency_capture":
		exponent, e := powerParam(m, "contest_m")
		if e != nil {
			return s, r, e
		}
		attack, defense := 0.0, 0.0
		for i, h := range pc.Holders {
			if !h.Political {
				continue
			}
			weight := h.Control * (1 + h.Entrenchment)
			member := i == pc.Leader
			if a.Kind == "coup" {
				member = a.Members[i]
			}
			if member {
				attack += weight
			} else {
				defense += weight
			}
		}
		prob, e := powerContest(attack, defense, exponent)
		if extendedCountry(*pc) {
			prob, e = powerContestExtendedCoalition(*pc, a, exponent)
		}
		if e != nil {
			return s, r, e
		}
		draw, e := powerDraw(o, "power/"+a.Kind+"/contest", pc.Holders[a.Proposer].Person, 0)
		if e != nil {
			return s, r, e
		}
		r.Success = draw < prob
		if a.Kind == "coup" {
			if r.Success {
				powerReplaceLeader(pc, a.Target)
			}
		} else if r.Success {
			pc.EmergencyCaptured = true
			pc.EmergencyRemaining = 0
			for i := range pc.Holders {
				pc.Holders[i].Vetos = 0
			}
		} else {
			old := pc.Leader
			target := powerLargestOpponent(*pc, o.PublicSupport)
			if target < 0 {
				return s, r, fmt.Errorf("refused return has no opposing holder")
			}
			r.ControlRoundoffCorrection, err = powerTransfer(pc, old, target, PowerPurgeTransfer)
			if err != nil {
				return s, r, err
			}
			powerReplaceLeader(pc, target)
			pc.EmergencyCaptured = false
			pc.EmergencyRemaining = 0
		}
	}
	if err = pc.Validate(); err != nil {
		return s, r, err
	}
	newControl, newAssets := powerTotals(*pc)
	r.ControlResidual = math.Abs(newControl - oldControl)
	for k := range oldAssets {
		r.AssetResidual = math.Max(r.AssetResidual, math.Abs(newAssets[k]-oldAssets[k])/math.Max(1, math.Abs(oldAssets[k])))
	}
	r.NewLeader = pc.Leader
	r.NewLeaderPerson = pc.Holders[pc.Leader].Person
	r.LeaderChanged = r.OldLeaderPerson != r.NewLeaderPerson
	r.RuleAfter = pc.Rule
	r.EffectiveFamilyAfter = EffectivePowerFamily(*pc)
	return next, r, nil
}

// Preview is a CONDITIONAL approved-action branch for private valuation. It is
// not an executable consent receipt. Using a real future-event namespace here
// would give the planner knowledge of the realized political contest.
func PreviewPowerMove(s SimulationState, a PowerMove, m *SimulationModel, o PowerPhaseOptions) (SimulationState, PowerReceipt, error) {
	if !strings.Contains(o.DrawNamespace, "planning") {
		return s, PowerReceipt{}, fmt.Errorf("conditional power preview requires an independent planning namespace")
	}
	return powerExecute(s, a, m, o, true)
}
func ApplyPowerMove(s SimulationState, a PowerMove, m *SimulationModel, o PowerPhaseOptions) (SimulationState, PowerReceipt, error) {
	return powerExecute(s, a, m, o, false)
}

func powerRank(p PoliticalCountry, support []float64, exclude int) []int {
	ids := []int{}
	for i := range p.Holders {
		if powerActive(p, i) && i != exclude {
			ids = append(ids, i)
		}
	}
	sort.Slice(ids, func(a, b int) bool {
		i, j := ids[a], ids[b]
		si, sj := 0.0, 0.0
		if len(support) > 0 {
			si, sj = support[i], support[j]
		}
		if si != sj {
			return si > sj
		}
		if cmp := holderControl(p.Holders[i]).Compare(holderControl(p.Holders[j])); cmp != 0 {
			return cmp > 0
		}
		return p.Holders[i].ID < p.Holders[j].ID
	})
	return ids
}
func powerLargestOpponent(p PoliticalCountry, support []float64) int {
	ids := powerRank(p, support, p.Leader)
	if len(ids) == 0 {
		return -1
	}
	return ids[0]
}

// A common public selector rule: the incumbent plus highest publicly observed
// prior support, control and immutable ID, until the ORDINARY S is reached.
// Temporary project delegation does not secretly change the selector body.
func PowerSelectors(p PoliticalCountry, support []float64) ([]int, error) {
	if err := p.Validate(); err != nil {
		return nil, err
	}
	if len(support) != 0 && len(support) != len(p.Holders) {
		return nil, fmt.Errorf("selector public support dimensions")
	}
	for _, x := range support {
		if !gameFinite(x) || x < 0 || x > 1 {
			return nil, fmt.Errorf("invalid public support")
		}
	}
	if p.Rule.Power.Selector == "all_holders" {
		out := []int{}
		for i := range p.Holders {
			if powerActive(p, i) {
				out = append(out, i)
			}
		}
		return out, nil
	}
	out := []int{p.Leader}
	mass := p.Holders[p.Leader].Control
	for _, i := range powerRank(p, support, p.Leader) {
		if mass+GameVoteTolerance >= p.Rule.Power.S {
			break
		}
		out = append(out, i)
		mass += p.Holders[i].Control
	}
	if mass+GameVoteTolerance < p.Rule.Power.S {
		return nil, fmt.Errorf("positive-control holders cannot form the declared inner circle")
	}
	return out, nil
}

func powerAgenda(p PoliticalCountry, year int) []int {
	out := []int{p.Leader}
	others := []int{}
	for i := range p.Holders {
		if powerActive(p, i) && i != p.Leader {
			others = append(others, i)
		}
	}
	if len(others) > 0 {
		start := year % len(others)
		for k := range others {
			out = append(out, others[(start+k)%len(others)])
		}
	}
	return out
}

type powerEvaluator struct {
	s      SimulationState
	m      *SimulationModel
	o      PowerPhaseOptions
	views  map[int]PlannerObservation
	values map[string]float64
	calls  int
	// Baseline rollouts are shared only within this evaluator, whose state is fixed.
	rollout *rolloutDecisionCache
}

func (e *powerEvaluator) value(actor int, a PowerMove) (float64, error) {
	return e.valueMode(actor, a, false)
}

// Fitted screening/votes and paired rollout values are different estimators.
// Never reuse one as the other, even for the same actor and stage baseline.
func (e *powerEvaluator) fitted(actor int, a PowerMove) (float64, error) {
	return e.valueMode(actor, a, true)
}

func (e *powerEvaluator) vote(actor int, a PowerMove) (float64, error) {
	return e.valueMode(actor, a, e.o.rolloutOwnOnly)
}

func (e *powerEvaluator) valueMode(actor int, a PowerMove, fitted bool) (float64, error) {
	if e.o.Project == nil || e.o.Value == nil {
		return 0, fmt.Errorf("power choice requires actor-specific projection and continuation callbacks")
	}
	view, ok := e.views[actor]
	if !ok {
		var err error
		view, err = e.o.Project(e.s, e.o.Country, actor)
		if err != nil {
			return 0, err
		}
		if err = plannerObservationValid(view); err != nil {
			return 0, err
		}
		if view.GlobalYear != e.s.Year {
			return 0, fmt.Errorf("power view leaked a different global year")
		}
		e.views[actor] = view
	}
	clean := a
	clean.Baseline = nil
	clean.Proposed = nil
	clean.Members = append([]bool(nil), a.Members...)
	keyMove := clean
	// These conditional outcomes and common costs do not depend on who merely
	// tables the proposal. Reuse them across the agenda without omitting any
	// actor's own information or weakening proposer-participation checks.
	if clean.Kind == "retain" || clean.Kind == "amend" || clean.Kind == "recall" {
		keyMove.Proposer = -1
	}
	key := strconv.Itoa(actor) + "|" + PowerMoveID(keyMove)
	if fitted && e.o.rolloutValue != nil {
		key = "fitted|" + key
	}
	if u, ok := e.values[key]; ok {
		return u, nil
	}
	costs, _, err := powerCosts(e.s.Countries[e.o.Country], a, e.m, e.o)
	if err != nil {
		return 0, err
	}
	context := PowerValueContext{Actor: actor, Country: e.o.Country, GlobalYear: e.s.Year, FutureAmendments: true, Stage: "power", CandidateID: PowerMoveID(clean), OwnCashCost: costs[actor], AgendaStage: e.o.Phase, OwnAvailableCash: e.o.AvailableCash[actor], ProjectBudget: e.o.ProjectBudget}
	if e.o.trainingCapture != nil {
		if err = e.o.trainingCapture(e.s, e.o.AvailableCash, view, clean, context); err != nil {
			return 0, err
		}
	}
	var u float64
	if e.o.rolloutValue != nil && !fitted {
		if e.rollout == nil {
			e.rollout = newRolloutDecisionCache()
		}
		u, err = e.o.rolloutValue(e.s, e.o.AvailableCash, view, clean, context, e.rollout)
	} else {
		u, err = e.o.Value(view, clean, context)
	}
	if err != nil {
		return 0, err
	}
	if !gameFinite(u) {
		return 0, fmt.Errorf("nonfinite private power continuation")
	}
	e.calls++
	e.values[key] = u
	return u, nil
}

func (e *powerEvaluator) utilities(a PowerMove, baseline PowerMove) (PowerMove, error) {
	return e.utilitiesMode(a, baseline, e.o.rolloutOwnOnly)
}

func (e *powerEvaluator) utilitiesMode(a PowerMove, baseline PowerMove, fittedVote bool) (PowerMove, error) {
	p := e.s.Countries[e.o.Country]
	n := len(p.Holders)
	a.Baseline = make([]float64, n)
	a.Proposed = make([]float64, n)
	for i := range p.Holders {
		if !powerActive(p, i) {
			continue
		}
		var err error
		a.Baseline[i], err = e.valueMode(i, baseline, fittedVote)
		if err != nil {
			return a, err
		}
		a.Proposed[i], err = e.valueMode(i, a, fittedVote)
		if err != nil {
			return a, err
		}
	}
	if a.Kind != "coup" {
		a.Members = make([]bool, n)
		for i := range p.Holders {
			a.Members[i] = powerActive(p, i) && a.Proposed[i] >= a.Baseline[i]-GameUtilityTieTolerance
		}
		if a.Kind == "recall" {
			a.Members[p.Leader] = false
		}
	}
	return a, nil
}

func powerNewEvaluator(s SimulationState, m *SimulationModel, o PowerPhaseOptions) *powerEvaluator {
	return &powerEvaluator{s: s, m: m, o: o, views: map[int]PlannerObservation{}, values: map[string]float64{}}
}

func powerSelectLeader(s SimulationState, m *SimulationModel, o PowerPhaseOptions, kind string, excludeIncumbent bool) (PowerMove, PowerReceipt, error) {
	if kind == "election" {
		o.Phase = "election"
	}
	p := s.Countries[o.Country]
	r := powerReceipt(p, o)
	selectors, err := PowerSelectors(p, o.PublicSupport)
	if err != nil {
		return PowerMove{}, r, err
	}
	r.Selectors = selectors
	e := powerNewEvaluator(s, m, o)
	candidates := []int{}
	scores := []float64{}
	moves := []PowerMove{}
	mass := 0.0
	for _, i := range selectors {
		mass += p.Holders[i].Control
	}
	selectorScore := func(a PowerMove, screen bool) (float64, error) {
		score := 0.0
		// Conditional election outcome: voters rank candidates by their own
		// continuation, not latent candidate loyalty or a class coefficient.
		for _, i := range selectors {
			var u float64
			var err error
			if screen {
				u, err = e.fitted(i, a)
			} else {
				u, err = e.vote(i, a)
			}
			if err != nil {
				return 0, err
			}
			if extendedCountry(p) {
				var denominator Extended
				for _, j := range selectors {
					denominator = denominator.Add(holderControl(p.Holders[j]))
				}
				weight := holderControl(p.Holders[i]).Div(denominator)
				score += weight.Scale(math.Abs(u)).Float64() * math.Copysign(1, u)
			} else {
				score += p.Holders[i].Control * u / mass
			}
		}
		if !gameFinite(score) {
			return 0, fmt.Errorf("nonfinite selector score")
		}
		return score, nil
	}
	for target := range p.Holders {
		if !powerActive(p, target) || (excludeIncumbent && target == p.Leader) {
			continue
		}
		a := PowerMove{Kind: kind, Proposer: p.Leader, Target: target}
		if kind == "recall" {
			a.Proposer = target
		}
		score, err := selectorScore(a, o.rolloutTopN > 0 && !o.rolloutOwnOnly)
		if err != nil {
			return PowerMove{}, r, err
		}
		candidates = append(candidates, target)
		scores = append(scores, score)
		moves = append(moves, a)
	}
	if len(candidates) == 0 {
		return PowerMove{}, r, fmt.Errorf("no eligible leader candidate")
	}
	// Own-only means all collective selector votes are fitted; leave their
	// original choice set intact. Otherwise screen the rollout alternatives
	// by fitted votes and keep the eligible incumbent as the election baseline.
	// The baseline occupies a shortlist slot if it ranks within TopN.
	if o.rolloutTopN > 0 && !o.rolloutOwnOnly {
		eligible := make([]int, len(candidates))
		for j := range candidates {
			eligible[j] = j
		}
		selected := powerTopIndices(eligible, scores, o.rolloutTopN, func(i, j int) bool {
			if candidates[i] == p.Leader {
				return true
			}
			if candidates[j] == p.Leader {
				return false
			}
			return p.Holders[candidates[i]].ID < p.Holders[candidates[j]].ID
		})
		keptCandidates, keptMoves, keptScores := []int{}, []PowerMove{}, []float64{}
		for j, target := range candidates {
			if !selected[j] && !(kind == "election" && target == p.Leader) {
				continue
			}
			score, err := selectorScore(moves[j], false)
			if err != nil {
				return PowerMove{}, r, err
			}
			keptCandidates = append(keptCandidates, target)
			keptMoves = append(keptMoves, moves[j])
			keptScores = append(keptScores, score)
		}
		candidates, moves, scores = keptCandidates, keptMoves, keptScores
	}
	temp, err := powerParam(m, "leader_choice_temperature")
	if err != nil {
		return PowerMove{}, r, err
	}
	if temp < 0 {
		return PowerMove{}, r, fmt.Errorf("negative selector temperature")
	}
	minimum, maximum := scores[0], scores[0]
	for _, x := range scores {
		minimum = math.Min(minimum, x)
		maximum = math.Max(maximum, x)
	}
	chosen := 0
	r.SelectorProbabilities = make([]float64, len(scores))
	if maximum-minimum <= GameUtilityTieTolerance || temp == 0 {
		best := -1
		for j, target := range candidates {
			if maximum-scores[j] > GameUtilityTieTolerance {
				continue
			}
			if best < 0 || target == p.Leader || (candidates[best] != p.Leader && p.Holders[target].ID < p.Holders[candidates[best]].ID) {
				best = j
			}
		}
		chosen = best
		r.SelectorProbabilities[chosen] = 1
	} else {
		total := 0.0
		for j, x := range scores {
			r.SelectorProbabilities[j] = math.Exp((x - maximum) / temp)
			total += r.SelectorProbabilities[j]
		}
		for j := range scores {
			r.SelectorProbabilities[j] /= total
		}
		u, err := powerDraw(o, "power/selector/"+kind, p.Holders[p.Leader].Person, 0)
		if err != nil {
			return PowerMove{}, r, err
		}
		cumulative := 0.0
		chosen = len(scores) - 1
		for j, prob := range r.SelectorProbabilities {
			cumulative += prob
			if u < cumulative {
				chosen = j
				break
			}
		}
	}
	r.SelectorScores = scores
	r.CandidateCount = len(candidates)
	r.MaxCandidatesPerDecision = len(candidates)
	r.ValueCalls = e.calls
	r.Accepted = true
	r.Reason = "selector_choice"
	return moves[chosen], r, nil
}

// Rank by fitted scores with the existing stable tie identity. Selecting the
// maximum anew avoids a non-transitive tolerance comparator in sort.
func powerTopIndices(indices []int, scores []float64, n int, tieLess func(int, int) bool) map[int]bool {
	selected := make(map[int]bool)
	for len(selected) < n && len(selected) < len(indices) {
		maximum := math.Inf(-1)
		for _, i := range indices {
			if !selected[i] {
				maximum = math.Max(maximum, scores[i])
			}
		}
		best := -1
		for _, i := range indices {
			if !selected[i] && maximum-scores[i] <= GameUtilityTieTolerance && (best < 0 || tieLess(i, best)) {
				best = i
			}
		}
		selected[best] = true
	}
	return selected
}

func powerCandidateRules(p PoliticalCountry, rules []Institution, cap int) ([]Institution, bool, error) {
	byID := map[string]Institution{}
	for _, rule := range rules {
		if err := rule.Validate(); err != nil {
			return nil, false, err
		}
		if rule == p.Rule && !p.EmergencyCaptured {
			continue
		}
		byID[powerRuleID(rule)] = rule
	}
	keys := make([]string, 0, len(byID))
	for key := range byID {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	truncated := len(keys) > cap
	if truncated {
		// Evenly cover the fixed ordered supplied catalog; never select a regime
		// label or inspect a utility to decide which destinations get evaluated.
		selected := make([]string, cap)
		for i := 0; i < cap; i++ {
			selected[i] = keys[i*(len(keys)-1)/(cap-1)]
		}
		keys = selected
	}
	out := make([]Institution, len(keys))
	for i, key := range keys {
		out[i] = byID[key]
	}
	return out, truncated, nil
}

func powerOrdinaryCandidates(p PoliticalCountry, proposer int, m *SimulationModel, o PowerPhaseOptions) []PowerMove {
	out := []PowerMove{}
	if proposer == p.Leader {
		if p.Rule.Power.Purge && m.MechanismMask&(1<<5) != 0 {
			for target := range p.Holders {
				if powerActive(p, target) && target != p.Leader {
					out = append(out, PowerMove{Kind: "purge", Proposer: proposer, Target: target})
				}
			}
		}
		if p.EmergencyCaptured || p.EmergencyRemaining > 0 {
			out = append(out, PowerMove{Kind: "emergency_return", Proposer: proposer})
		} else if p.Rule.Power.Se > 0 && m.MechanismMask&(1<<5) != 0 {
			out = append(out, PowerMove{Kind: "emergency_grant", Proposer: proposer})
		}
	} else {
		if p.Rule.Power.R > 0 && !p.EmergencyCaptured {
			for target := range p.Holders {
				if powerActive(p, target) && target != p.Leader {
					out = append(out, PowerMove{Kind: "recall", Proposer: proposer, Target: target})
				}
			}
		}
		// Bounded coalition family: the proposer alone, then public ranked
		// additions, ending with all opposition. Missing subsets remain omitted
		// actions; this is not an exhaustive wide coalition certificate.
		members := make([]bool, len(p.Holders))
		members[proposer] = true
		out = append(out, PowerMove{Kind: "coup", Proposer: proposer, Target: proposer, Members: append([]bool(nil), members...)})
		for _, i := range powerRank(p, o.PublicSupport, p.Leader) {
			if i == proposer {
				continue
			}
			members[i] = true
			out = append(out, PowerMove{Kind: "coup", Proposer: proposer, Target: proposer, Members: append([]bool(nil), members...)})
		}
	}
	sort.Slice(out, func(i, j int) bool { return PowerMoveID(out[i]) < PowerMoveID(out[j]) })
	return out
}

// Each proposer receives the same declared per-decision action budget. The
// public agenda, not a population-wide utilitarian score, selects the first
// proposer with a feasible privately profitable move.
func ChoosePowerMove(s SimulationState, m *SimulationModel, o PowerPhaseOptions) (PowerMove, PowerReceipt, error) {
	if o.Phase == "" {
		o.Phase = "ordinary"
	}
	if err := powerValidate(s, m, o); err != nil {
		return PowerMove{}, PowerReceipt{}, err
	}
	p := s.Countries[o.Country]
	r := powerReceipt(p, o)
	e := powerNewEvaluator(s, m, o)
	recallTarget := -2
	selectorCalls := 0
	phase := o.Phase
	if phase == "" {
		phase = "ordinary"
	}
	if phase != "ordinary" && phase != "amendment" {
		return PowerMove{}, r, fmt.Errorf("unknown power agenda phase")
	}
	cap := 128
	if phase == "amendment" {
		cap = 80
	}
	if o.Audit {
		if phase == "amendment" {
			cap = 320
		} else {
			cap = 512
		}
	}
	rules := []Institution{}
	if phase == "amendment" {
		var err error
		rules, r.CandidateLimitHit, err = powerCandidateRules(p, o.Rules, cap)
		if err != nil {
			return PowerMove{}, r, err
		}
	}
	for _, proposer := range powerAgenda(p, s.Year) {
		candidates := []PowerMove{}
		if phase == "amendment" {
			for _, rule := range rules {
				candidates = append(candidates, PowerMove{Kind: "amend", Proposer: proposer, NewRule: rule})
			}
		} else {
			if proposer != p.Leader && p.Rule.Power.R > 0 && !p.EmergencyCaptured && recallTarget == -2 {
				selection, sr, err := powerSelectLeader(s, m, o, "recall", true)
				if err != nil {
					return PowerMove{}, r, err
				}
				recallTarget = selection.Target
				selectorCalls += sr.ValueCalls
				r.CandidateCount += sr.CandidateCount
				r.Selectors = sr.Selectors
				r.SelectorScores = sr.SelectorScores
				r.SelectorProbabilities = sr.SelectorProbabilities
				if sr.MaxCandidatesPerDecision > r.MaxCandidatesPerDecision {
					r.MaxCandidatesPerDecision = sr.MaxCandidatesPerDecision
				}
			}
			for _, a := range powerOrdinaryCandidates(p, proposer, m, o) {
				if a.Kind != "recall" || a.Target == recallTarget {
					candidates = append(candidates, a)
				}
			}
		}
		if len(candidates) > cap {
			candidates = candidates[:cap]
			r.CandidateLimitHit = true
		}
		if len(candidates) > r.MaxCandidatesPerDecision {
			r.MaxCandidatesPerDecision = len(candidates)
		}
		baseline := PowerMove{Kind: "retain", Proposer: proposer}
		bestGain := GameUtilityTieTolerance
		best := PowerMove{}
		bestApproval := CoalitionResult{}
		var selected map[int]bool
		if o.rolloutTopN > 0 {
			// Screen structural permission, current funding and fitted holder
			// consent. Retain occupies one shortlist slot when ranked within TopN;
			// it remains the rolled comparator for every selected proposal.
			baselineIndex := len(candidates)
			scores := make([]float64, len(candidates)+1)
			eligible := []int{baselineIndex}
			for j, a := range candidates {
				if powerStructural(p, a, m) != "" {
					continue
				}
				costs, _, err := powerCosts(p, a, m, o)
				if err != nil {
					return PowerMove{}, r, err
				}
				if !powerFund(costs, o) {
					continue
				}
				fitted, err := e.utilitiesMode(a, baseline, true)
				if err != nil {
					return PowerMove{}, r, err
				}
				approval, err := powerApproval(p, fitted)
				if err != nil {
					return PowerMove{}, r, err
				}
				if !approval.Passed {
					continue
				}
				gain := fitted.Proposed[proposer] - fitted.Baseline[proposer]
				if !gameFinite(gain) {
					return PowerMove{}, r, fmt.Errorf("nonfinite fitted power deviation")
				}
				scores[j] = gain
				eligible = append(eligible, j)
			}
			selected = powerTopIndices(eligible, scores, o.rolloutTopN, func(i, j int) bool {
				if i == baselineIndex {
					return true
				}
				if j == baselineIndex {
					return false
				}
				return PowerMoveID(candidates[i]) < PowerMoveID(candidates[j])
			})
		}
		for j, a := range candidates {
			r.CandidateCount++
			if selected != nil && !selected[j] {
				continue
			}
			if powerStructural(p, a, m) != "" {
				continue
			}
			costs, _, err := powerCosts(p, a, m, o)
			if err != nil {
				return PowerMove{}, r, err
			}
			if !powerFund(costs, o) {
				continue
			}
			if o.proposerScreen {
				// The registered agenda chooses a strictly profitable move for
				// its proposer. Other private replies cannot rescue a proposal
				// with gain <= tie tolerance, even through a later ID tie-break.
				base, err := e.value(proposer, baseline)
				if err != nil {
					return PowerMove{}, r, err
				}
				proposed, err := e.value(proposer, a)
				if err != nil {
					return PowerMove{}, r, err
				}
				if proposed-base <= GameUtilityTieTolerance {
					continue
				}
			}
			candidate := a
			a, err = e.utilities(a, baseline)
			if err != nil {
				return PowerMove{}, r, err
			}
			approval, err := powerApproval(p, a)
			if err != nil {
				return PowerMove{}, r, err
			}
			if !approval.Passed {
				continue
			}
			gain := a.Proposed[proposer] - a.Baseline[proposer]
			if o.rolloutOwnOnly {
				// All approval vectors (including the proposer) are fitted. The
				// proposer ranks their own eligible action using paired rollouts.
				base, err := e.value(proposer, baseline)
				if err != nil {
					return PowerMove{}, r, err
				}
				value, err := e.value(proposer, candidate)
				if err != nil {
					return PowerMove{}, r, err
				}
				gain = value - base
			}
			if !gameFinite(gain) {
				return PowerMove{}, r, fmt.Errorf("nonfinite power deviation")
			}
			if gain > bestGain+GameUtilityTieTolerance || (best.Kind != "" && math.Abs(gain-bestGain) <= GameUtilityTieTolerance && PowerMoveID(a) < PowerMoveID(best)) {
				bestGain = gain
				best = a
				bestApproval = approval
			}
		}
		if best.Kind != "" {
			r.Accepted = true
			r.Reason = "first_profitable_agenda_proposal"
			r.Coalition = bestApproval
			r.ValueCalls = e.calls + selectorCalls
			r.Moves = []PowerMove{best}
			return best, r, nil
		}
	}
	r.ValueCalls = e.calls + selectorCalls
	r.Reason = "no_profitable_feasible_candidate"
	return PowerMove{Kind: "retain", Proposer: p.Leader}, r, nil
}

func powerMergeReceipt(total *PowerReceipt, child PowerReceipt) {
	total.Children = append(total.Children, child)
	total.Moves = append(total.Moves, child.Moves...)
	for i, x := range child.CashCosts {
		total.CashCosts[i] += x
	}
	total.TotalCashCost += child.TotalCashCost
	total.ConsumptionBurn += child.ConsumptionBurn
	total.CashAfter = gameCopy(child.CashAfter)
	total.ReplacedHeads = append(total.ReplacedHeads, child.ReplacedHeads...)
	total.LeaderChanged = total.LeaderChanged || child.LeaderChanged
	total.PurgeCount += child.PurgeCount
	total.FearShock += child.FearShock
	total.NewLeader = child.NewLeader
	total.NewLeaderPerson = child.NewLeaderPerson
	total.RuleAfter = child.RuleAfter
	total.EffectiveFamilyAfter = child.EffectiveFamilyAfter
	total.ControlResidual = math.Max(total.ControlResidual, child.ControlResidual)
	total.ControlRoundoffCorrection += child.ControlRoundoffCorrection
	total.AssetResidual = math.Max(total.AssetResidual, child.AssetResidual)
	total.CandidateCount += child.CandidateCount
	total.ValueCalls += child.ValueCalls
	total.MaxCandidatesPerDecision = int(math.Max(float64(total.MaxCandidatesPerDecision), float64(child.MaxCandidatesPerDecision)))
	total.CandidateLimitHit = total.CandidateLimitHit || child.CandidateLimitHit
}

// Stage7 sequence: E expiry/return contest, scheduled selection, one amendment
// through the public ordered agenda, then one ordinary power action. Each
// executed costly move sees only the balances remaining after earlier moves.
// Tenure is NOT incremented here: stage8 increments once iff no person changed.
func RunPowerPhase(s SimulationState, m *SimulationModel, o PowerPhaseOptions) (SimulationState, PowerReceipt, error) {
	return runPowerPhaseAfter(s, m, o, "")
}

func runPowerPhaseAfter(s SimulationState, m *SimulationModel, o PowerPhaseOptions, completed string) (SimulationState, PowerReceipt, error) {
	start, err := powerAgendaIndex(completed)
	if err != nil {
		return s, PowerReceipt{}, err
	}
	if err := powerValidate(s, m, o); err != nil {
		return s, PowerReceipt{}, err
	}
	next := s.Clone()
	result := powerReceipt(s.Countries[o.Country], o)
	result.Accepted = true
	result.Success = true
	result.Reason = "power_phase_completed"
	apply := func(stage string, move PowerMove, choice PowerReceipt) error {
		updated, receipt, err := ApplyPowerMove(next, move, m, o)
		if err != nil {
			return err
		}
		receipt.CandidateCount += choice.CandidateCount
		receipt.ValueCalls += choice.ValueCalls
		receipt.MaxCandidatesPerDecision = int(math.Max(float64(receipt.MaxCandidatesPerDecision), float64(choice.MaxCandidatesPerDecision)))
		receipt.CandidateLimitHit = receipt.CandidateLimitHit || choice.CandidateLimitHit
		receipt.Selectors = choice.Selectors
		receipt.SelectorScores = choice.SelectorScores
		receipt.SelectorProbabilities = choice.SelectorProbabilities
		if !receipt.Accepted {
			return fmt.Errorf("selected power action became infeasible: %s", receipt.Reason)
		}
		next = updated
		powerMergeReceipt(&result, receipt)
		o.AvailableCash = gameCopy(receipt.CashAfter)
		if o.commit != nil {
			return o.commit(stage, receipt)
		}
		return nil
	}
	pc := &next.Countries[o.Country]
	if start < 0 && !pc.EmergencyCaptured && pc.EmergencyRemaining > 0 {
		if pc.EmergencyRemaining > 1 {
			pc.EmergencyRemaining--
		} else {
			o.Phase = "emergency_expiry"
			ret := PowerMove{Kind: "emergency_return", Proposer: pc.Leader}
			refuse := PowerMove{Kind: "emergency_capture", Proposer: pc.Leader}
			selected := ret
			choice := PowerReceipt{}
			if powerStructural(*pc, refuse, m) == "" {
				costs, _, err := powerCosts(*pc, refuse, m, o)
				if err != nil {
					return s, result, err
				}
				if powerFund(costs, o) {
					e := powerNewEvaluator(next, m, o)
					// The binary emergency decision also has a stage baseline.
					// When fitted return is top one, no rolled alternative remains.
					roll := true
					if o.rolloutTopN == 1 {
						base, err := e.fitted(pc.Leader, ret)
						if err != nil {
							return s, result, err
						}
						value, err := e.fitted(pc.Leader, refuse)
						if err != nil {
							return s, result, err
						}
						roll = value > base+GameUtilityTieTolerance
					}
					if roll {
						base, err := e.value(pc.Leader, ret)
						if err != nil {
							return s, result, err
						}
						value, err := e.value(pc.Leader, refuse)
						if err != nil {
							return s, result, err
						}
						if value > base+GameUtilityTieTolerance {
							selected = refuse
						}
					}
					choice.ValueCalls = e.calls
					choice.CandidateCount = 2
					choice.MaxCandidatesPerDecision = 2
				}
			}
			if err := apply("power_emergency_expiry", selected, choice); err != nil {
				return s, result, err
			}
		}
	}
	if start < 1 && PowerElectionDue(next.Countries[o.Country]) {
		o.Phase = "election"
		move, choice, err := powerSelectLeader(next, m, o, "election", false)
		if err != nil {
			return s, result, err
		}
		if err = apply("power_election", move, choice); err != nil {
			return s, result, err
		}
	}
	for _, phase := range []string{"amendment", "ordinary"} {
		index, _ := powerAgendaIndex(phase)
		if index <= start {
			continue
		}
		o.Phase = phase
		move, choice, err := ChoosePowerMove(next, m, o)
		if err != nil {
			return s, result, err
		}
		if choice.Accepted {
			if err = apply("power_"+phase, move, choice); err != nil {
				return s, result, err
			}
		} else {
			if o.commit != nil {
				if err = o.commit("power_"+phase, PowerReceipt{}); err != nil {
					return s, result, err
				}
			}
			result.CandidateCount += choice.CandidateCount
			result.ValueCalls += choice.ValueCalls
			result.MaxCandidatesPerDecision = int(math.Max(float64(result.MaxCandidatesPerDecision), float64(choice.MaxCandidatesPerDecision)))
			result.CandidateLimitHit = result.CandidateLimitHit || choice.CandidateLimitHit
		}
	}
	p := next.Countries[o.Country]
	result.NewLeader = p.Leader
	result.NewLeaderPerson = p.Holders[p.Leader].Person
	result.RuleAfter = p.Rule
	result.EffectiveFamilyAfter = EffectivePowerFamily(p)
	return next, result, nil
}

// Recovery is explicit and bounded by a person's persistent base competence.
// Root stage8 calls this once; replacement/purge does not receive a free reset
// of all other holders' skills or a second recovery update.
func RecoverPowerCompetence(p *PoliticalCountry) {
	for i := range p.Holders {
		h := &p.Holders[i]
		h.Competence += PowerCompetenceRecovery * (h.BaseCompetence - h.Competence)
	}
}
