package main

// Finite decision primitives for the v11 implementation. These routines do not
// contain an economic model, infer a terminal value, or certify an equilibrium
// of the full imperfect-information game. Callbacks must be deterministic and
// use only their declared information view and pre-addressed planning draws.

import (
	"errors"
	"fmt"
	"math"
	"math/big"
	"sort"
	"strings"
)

const (
	GameUtilityTieTolerance = 1e-10
	GameVoteTolerance       = 1e-12
	GamePolicyIterationCap  = 20
)

func gameFinite(x float64) bool      { return !math.IsNaN(x) && !math.IsInf(x, 0) }
func gameCopy(x []float64) []float64 { return append([]float64(nil), x...) }
func gameUtilityVector(x []float64, n int) error {
	if len(x) != n {
		return fmt.Errorf("utility vector has %d players, want %d", len(x), n)
	}
	for _, u := range x {
		if !gameFinite(u) {
			return errors.New("nonfinite utility")
		}
	}
	return nil
}
func gameTieTolerance(x float64) (float64, error) {
	if !gameFinite(x) || x < 0 {
		return 0, errors.New("invalid utility tolerance")
	}
	if x == 0 {
		return GameUtilityTieTolerance, nil
	}
	return x, nil
}
func gameDiscount(x float64) error {
	if !gameFinite(x) || x < 0 || x > 1 {
		return errors.New("discount must lie in [0,1]")
	}
	return nil
}

// DecisionAction.ID is a stable semantic ID, not its position in a candidate
// array. Data is opaque to this solver and must not contain forbidden knowledge
// in an information-constrained evaluator.
type DecisionAction struct {
	ID   string
	Data any
}

// Evaluate returns TOTAL discounted, privately valued utilities including all
// funded transfers and the continuation. The same InformationKey is supplied
// to every candidate. A callback closing over a hidden state is not sandboxed
// by Go: constructing an honest permitted-information view is the caller's job.
type DecisionProblem struct {
	Players, Player           int
	InformationKey, CurrentID string
	Candidates                []DecisionAction
	Evaluate                  func(string, DecisionAction) ([]float64, error)
	Feasible                  func(DecisionAction, []float64) (bool, error)
	TieTolerance              float64
	Exhaustive                bool // exhaustive only within the caller's declared finite action set
}

type DecisionResult struct {
	Action                        DecisionAction
	Values, CurrentValues         []float64
	BestFoundGain                 float64
	Evaluated, FeasibleCount      int
	Status                        string
	Exhaustive, GlobalEquilibrium bool
}

func gameActions(actions []DecisionAction) ([]DecisionAction, error) {
	if len(actions) == 0 {
		return nil, errors.New("empty candidate action set")
	}
	out := append([]DecisionAction(nil), actions...)
	sort.Slice(out, func(i, j int) bool { return out[i].ID < out[j].ID })
	for i, a := range out {
		if a.ID == "" {
			return nil, errors.New("empty action ID")
		}
		if i > 0 && out[i-1].ID == a.ID {
			return nil, fmt.Errorf("duplicate action ID %q", a.ID)
		}
	}
	return out, nil
}

type gameDecisionEvaluation struct {
	action   DecisionAction
	values   []float64
	feasible bool
}

// Rank by the fitted policy before evaluating any rollout candidates. Keep the
// status quo as comparator; no unselected action can subsequently win. Reuse
// Solve's current-action tie preference and stable semantic ID ordering.
func rolloutShortlist(p DecisionProblem, topN int) ([]DecisionAction, error) {
	if topN <= 0 || topN >= len(p.Candidates) {
		return p.Candidates, nil
	}
	actions, err := gameActions(p.Candidates)
	if err != nil {
		return nil, err
	}
	tol, err := gameTieTolerance(p.TieTolerance)
	if err != nil {
		return nil, err
	}
	rows := make([]gameDecisionEvaluation, 0, len(actions))
	var current DecisionAction
	for _, a := range actions {
		u, err := p.Evaluate(p.InformationKey, a)
		if err != nil {
			return nil, err
		}
		if err = gameUtilityVector(u, p.Players); err != nil {
			return nil, err
		}
		ok := true
		if p.Feasible != nil {
			ok, err = p.Feasible(a, gameCopy(u))
			if err != nil {
				return nil, err
			}
		}
		if a.ID == p.CurrentID {
			current = a
			if !ok {
				return nil, errors.New("current candidate is not feasible")
			}
		}
		if ok {
			rows = append(rows, gameDecisionEvaluation{a, gameCopy(u), true})
		}
	}
	if current.ID == "" {
		return nil, errors.New("current candidate is missing")
	}
	out := make([]DecisionAction, 0, topN+1)
	for len(out) < topN && len(rows) > 0 {
		maximum := math.Inf(-1)
		for _, row := range rows {
			maximum = math.Max(maximum, row.values[p.Player])
		}
		chosen := -1
		for i, row := range rows {
			if maximum-row.values[p.Player] <= tol {
				if chosen < 0 {
					chosen = i
				}
				if row.action.ID == current.ID {
					chosen = i
					break
				}
			}
		}
		out = append(out, rows[chosen].action)
		rows = append(rows[:chosen], rows[chosen+1:]...)
	}
	for _, a := range out {
		if a.ID == current.ID {
			return out, nil
		}
	}
	return append(out, current), nil
}

// Solve selects the decision maker's best feasible candidate, not the action
// with greatest aggregate utility. Near ties retain the current action; other
// ties use stable lexical IDs. No result from this function is a global bound.
func Solve(p DecisionProblem) (DecisionResult, error) {
	var result DecisionResult
	if p.Players <= 0 || p.Player < 0 || p.Player >= p.Players || p.InformationKey == "" || p.CurrentID == "" || p.Evaluate == nil {
		return result, errors.New("invalid decision dimensions, information key, incumbent, or evaluator")
	}
	tol, err := gameTieTolerance(p.TieTolerance)
	if err != nil {
		return result, err
	}
	actions, err := gameActions(p.Candidates)
	if err != nil {
		return result, err
	}
	rows := make([]gameDecisionEvaluation, 0, len(actions))
	current := -1
	maximum := math.Inf(-1)
	for _, a := range actions {
		u, e := p.Evaluate(p.InformationKey, a)
		if e != nil {
			return result, fmt.Errorf("evaluate %q: %w", a.ID, e)
		}
		if e = gameUtilityVector(u, p.Players); e != nil {
			return result, fmt.Errorf("action %q: %w", a.ID, e)
		}
		u = gameCopy(u)
		ok := true
		if p.Feasible != nil {
			ok, e = p.Feasible(a, gameCopy(u))
			if e != nil {
				return result, fmt.Errorf("feasibility %q: %w", a.ID, e)
			}
		}
		rows = append(rows, gameDecisionEvaluation{a, u, ok})
		if a.ID == p.CurrentID {
			current = len(rows) - 1
		}
		if ok {
			result.FeasibleCount++
			if u[p.Player] > maximum {
				maximum = u[p.Player]
			}
		}
	}
	result.Evaluated = len(rows)
	if current < 0 {
		return result, errors.New("current candidate is missing")
	}
	if !rows[current].feasible {
		return result, errors.New("current candidate is not feasible; supply a feasible status quo")
	}
	chosen := current
	if maximum-rows[current].values[p.Player] > tol {
		for i, r := range rows {
			if r.feasible && maximum-r.values[p.Player] <= tol {
				chosen = i
				break
			}
		}
	}
	result.Action = rows[chosen].action
	result.Values = gameCopy(rows[chosen].values)
	result.CurrentValues = gameCopy(rows[current].values)
	result.BestFoundGain = math.Max(0, maximum-rows[current].values[p.Player])
	if !gameFinite(result.BestFoundGain) {
		return DecisionResult{}, errors.New("nonfinite decision improvement")
	}
	result.Exhaustive = p.Exhaustive
	result.Status = "best_found_finite_candidate_response"
	return result, nil
}

func BestResponse(p DecisionProblem) (DecisionResult, error) { return Solve(p) }

type DecisionRefinement struct {
	Coarse, Refined                                                          DecisionResult
	ImprovementOverCoarseChoice, SelectedValueChange, MaxCommonUtilityChange float64
	AdditionalCandidates                                                     int
	OmittedActionBoundAvailable                                              bool
}

// RefineDecision separates new-action improvement from changes in the values
// of existing actions (for example a second continuation fit). It requires a
// nested candidate set and reports diagnostics, never an omitted-action bound.
func RefineDecision(coarse, refined DecisionProblem) (DecisionRefinement, error) {
	var r DecisionRefinement
	if coarse.Players != refined.Players || coarse.Player != refined.Player || coarse.InformationKey != refined.InformationKey || coarse.CurrentID != refined.CurrentID {
		return r, errors.New("refinement must preserve players, information and current action")
	}
	oldValues, newValues := map[string][]float64{}, map[string][]float64{}
	oldEval, newEval := coarse.Evaluate, refined.Evaluate
	if oldEval == nil || newEval == nil {
		return r, errors.New("missing refinement evaluator")
	}
	coarse.Evaluate = func(k string, a DecisionAction) ([]float64, error) {
		u, e := oldEval(k, a)
		if e == nil {
			oldValues[a.ID] = gameCopy(u)
		}
		return u, e
	}
	refined.Evaluate = func(k string, a DecisionAction) ([]float64, error) {
		u, e := newEval(k, a)
		if e == nil {
			newValues[a.ID] = gameCopy(u)
		}
		return u, e
	}
	var err error
	r.Coarse, err = Solve(coarse)
	if err != nil {
		return r, err
	}
	r.Refined, err = Solve(refined)
	if err != nil {
		return r, err
	}
	for id, u := range oldValues {
		v, ok := newValues[id]
		if !ok {
			return r, fmt.Errorf("refinement omits coarse action %q", id)
		}
		for i := range u {
			r.MaxCommonUtilityChange = math.Max(r.MaxCommonUtilityChange, math.Abs(u[i]-v[i]))
		}
	}
	r.AdditionalCandidates = len(newValues) - len(oldValues)
	r.SelectedValueChange = r.Refined.Values[refined.Player] - r.Coarse.Values[coarse.Player]
	r.ImprovementOverCoarseChoice = r.Refined.Values[refined.Player] - newValues[r.Coarse.Action.ID][refined.Player]
	return r, nil
}

// CoalitionRequest contains the CURRENT rule's authority, not the proposed
// rule's threshold and not a regime label. Only consenting members must benefit.
// ProtectedDissent explicitly identifies holders exercising the protected veto.
type CoalitionRequest struct {
	ExtendedWeights    []Extended
	Weights            []float64
	Members            []bool
	Proposer           int
	CurrentQuorum      float64
	Baseline, Proposed []float64
	ProtectedRepeal    bool
	ProtectedDissent   []bool
	ExplicitVeto       bool
	DelegatedAuthority bool // already delegated ordinary action; never protected repeal
	UtilityTolerance   float64
}

type CoalitionResult struct {
	Passed                          bool
	Reason                          string
	Support, ProtectedDissentWeight float64
	HasStrictGain                   bool
}

func CheckCoalition(q CoalitionRequest) (CoalitionResult, error) {
	var r CoalitionResult
	n := len(q.Weights)
	if n == 0 || len(q.Members) != n || q.Proposer < 0 || q.Proposer >= n {
		return r, errors.New("invalid coalition dimensions or proposer")
	}
	if !gameFinite(q.CurrentQuorum) || q.CurrentQuorum <= 0 || q.CurrentQuorum > 1 {
		return r, errors.New("invalid current quorum")
	}
	if err := gameUtilityVector(q.Baseline, n); err != nil {
		return r, err
	}
	if err := gameUtilityVector(q.Proposed, n); err != nil {
		return r, err
	}
	tol, err := gameTieTolerance(q.UtilityTolerance)
	if err != nil {
		return r, err
	}
	if q.ProtectedRepeal && len(q.ProtectedDissent) != n {
		return r, errors.New("protected repeal needs an explicit dissent vector")
	}
	if len(q.ProtectedDissent) != 0 && len(q.ProtectedDissent) != n {
		return r, errors.New("invalid protected dissent dimension")
	}
	if q.ExtendedWeights != nil {
		if len(q.ExtendedWeights) != n {
			return r, errors.New("extended coalition dimensions differ")
		}
		for i, w := range q.ExtendedWeights {
			if !w.Valid() || w.Float64() != q.Weights[i] {
				return r, errors.New("extended coalition projection differs")
			}
		}
	}
	total := 0.0
	dissentHasControl := false
	for i, w := range q.Weights {
		if !gameFinite(w) || w < 0 {
			return r, errors.New("invalid control weight")
		}
		total += w
		if q.Members[i] {
			r.Support += w
		}
		if len(q.ProtectedDissent) != 0 && q.ProtectedDissent[i] {
			if q.Members[i] {
				return r, errors.New("a consenting holder cannot also exercise a dissent veto")
			}
			r.ProtectedDissentWeight += w
			dissentHasControl = dissentHasControl || w > 0 || (q.ExtendedWeights != nil && q.ExtendedWeights[i].Positive())
		}
	}
	if math.Abs(total-1) > GameVoteTolerance {
		return r, fmt.Errorf("control weights sum to %.17g, not one", total)
	}
	if !q.Members[q.Proposer] || (q.ExtendedWeights == nil && q.Weights[q.Proposer] <= 0) || (q.ExtendedWeights != nil && !q.ExtendedWeights[q.Proposer].Positive()) {
		r.Reason = "proposer_not_member"
		return r, nil
	}
	if q.ExplicitVeto {
		r.Reason = "explicit_veto"
		return r, nil
	}
	// An actual positive-control dissent coalition is needed; an empty coalition
	// does not acquire a veto when a general-purpose caller supplies q=1.
	if q.ProtectedRepeal && dissentHasControl && r.ProtectedDissentWeight+GameVoteTolerance >= 1-q.CurrentQuorum {
		r.Reason = "protected_veto"
		return r, nil
	}
	if !(q.DelegatedAuthority && !q.ProtectedRepeal) && r.Support+GameVoteTolerance < q.CurrentQuorum {
		r.Reason = "quorum"
		return r, nil
	}
	for i, member := range q.Members {
		if !member {
			continue
		}
		gain := q.Proposed[i] - q.Baseline[i]
		if !gameFinite(gain) {
			return r, errors.New("nonfinite individual participation gain")
		}
		if gain < -tol {
			r.Reason = "individual_participation"
			return r, nil
		}
		if gain > tol {
			r.HasStrictGain = true
		}
	}
	if !r.HasStrictGain {
		r.Reason = "no_strict_gain"
		return r, nil
	}
	r.Passed = true
	r.Reason = "approved"
	return r, nil
}

type MarkovTransition struct {
	Next        string
	Probability float64
}
type MarkovOutcome struct {
	Immediate   []float64
	Transitions []MarkovTransition
}
type Continuation func(string) ([]float64, error)

func gameOutcome(outcome MarkovOutcome, n int) error {
	if err := gameUtilityVector(outcome.Immediate, n); err != nil {
		return err
	}
	if len(outcome.Transitions) == 0 {
		return errors.New("nonterminal action requires an explicit next state (including an explicit terminal state)")
	}
	s := 0.0
	for _, tr := range outcome.Transitions {
		if tr.Next == "" || !gameFinite(tr.Probability) || tr.Probability < 0 || tr.Probability > 1 {
			return errors.New("invalid transition state or probability")
		}
		s += tr.Probability
	}
	if math.Abs(s-1) > GameVoteTolerance {
		return fmt.Errorf("transition probabilities sum to %.17g", s)
	}
	return nil
}

// DiscountedOutcome evaluates the same continuation operator for every branch.
// A terminal state's value is supplied by the caller, never silently zeroed at
// the reporting horizon. Its economic existence/calibration is not certified.
func DiscountedOutcome(outcome MarkovOutcome, discount float64, continuation Continuation) ([]float64, error) {
	if err := gameDiscount(discount); err != nil {
		return nil, err
	}
	n := len(outcome.Immediate)
	if n == 0 || continuation == nil {
		return nil, errors.New("missing utilities or continuation")
	}
	if err := gameOutcome(outcome, n); err != nil {
		return nil, err
	}
	u := gameCopy(outcome.Immediate)
	for _, tr := range outcome.Transitions {
		if tr.Probability == 0 {
			continue
		}
		v, err := continuation(tr.Next)
		if err != nil {
			return nil, err
		}
		if err = gameUtilityVector(v, n); err != nil {
			return nil, err
		}
		for i := range u {
			u[i] += discount * tr.Probability * v[i]
		}
	}
	if err := gameUtilityVector(u, n); err != nil {
		return nil, err
	}
	return u, nil
}

type AmendmentRequest struct {
	Coalition           CoalitionRequest
	Discount            float64
	StatusQuo, Proposal MarkovOutcome
}
type AmendmentResult struct {
	Approval           CoalitionResult
	Baseline, Proposed []float64
}

// No branch-freezing flag exists: both statuses have future amendments active
// through the SAME continuation. The caller supplies correctly funded immediate
// payoffs and the legal CURRENT coalition authority.
func EvaluateAmendment(q AmendmentRequest, continuation Continuation) (AmendmentResult, error) {
	var r AmendmentResult
	var err error
	r.Baseline, err = DiscountedOutcome(q.StatusQuo, q.Discount, continuation)
	if err != nil {
		return r, err
	}
	r.Proposed, err = DiscountedOutcome(q.Proposal, q.Discount, continuation)
	if err != nil {
		return r, err
	}
	q.Coalition.Baseline = r.Baseline
	q.Coalition.Proposed = r.Proposed
	r.Approval, err = CheckCoalition(q.Coalition)
	return r, err
}

// CompensationSet records how much of the legal integer simplex was actually
// searched. Its count is a decimal string so wide grids cannot overflow JSON.
type CompensationSet struct {
	Vectors    [][]int
	TotalCount string
	Exhaustive bool
	Generator  string
}

func gameCompensationDimensions(n, m, cap int) error {
	// Explicit resource guards on this utility, not changes to the scientific grid.
	if n < 1 || n > 1024 || m < 0 || m > 4096 || cap < 1 || cap > 1048576 {
		return errors.New("compensation utility needs 1..1024 players, 0..4096 units and a 1..1048576 candidate cap")
	}
	return nil
}

func CompensationCount(players, units int) (*big.Int, error) {
	if players < 1 || players > 1024 || units < 0 || units > 4096 {
		return nil, errors.New("invalid compensation dimensions")
	}
	return new(big.Int).Binomial(int64(players+units), int64(units)), nil
}

// CompensationLattice visits the lexicographic prefix, with a mandatory cap.
// Set cap >= C(n+M,M) only for a genuinely small exhaustive game.
func CompensationLattice(players, units, cap int) (CompensationSet, error) {
	var r CompensationSet
	if err := gameCompensationDimensions(players, units, cap); err != nil {
		return r, err
	}
	total, _ := CompensationCount(players, units)
	r.TotalCount = total.String()
	r.Generator = "lexicographic_integer_simplex"
	vector := make([]int, players)
	var visit func(int, int)
	visit = func(i, remaining int) {
		if len(r.Vectors) >= cap {
			return
		}
		if i == players {
			r.Vectors = append(r.Vectors, append([]int(nil), vector...))
			return
		}
		for x := 0; x <= remaining && len(r.Vectors) < cap; x++ {
			vector[i] = x
			visit(i+1, remaining-x)
		}
	}
	visit(0, units)
	r.Exhaustive = total.Cmp(big.NewInt(int64(len(r.Vectors)))) == 0
	return r, nil
}

func gameCompensationVector(v []int, n, m int) error {
	if len(v) != n {
		return errors.New("compensation seed has wrong dimension")
	}
	s := 0
	for _, x := range v {
		if x < 0 || x > m {
			return errors.New("invalid compensation unit")
		}
		s += x
		if s > m {
			return errors.New("compensation exceeds its single shared pool")
		}
	}
	return nil
}

// Unranking skips entire lexicographic blocks; a wide capped search never walks
// billions of unselected payment vectors.
func gameCompensationUnrank(n, m int, rank *big.Int) []int {
	r := new(big.Int).Set(rank)
	out := make([]int, n)
	remaining := m
	for i := 0; i < n; i++ {
		for k := 0; k <= remaining; k++ {
			block := new(big.Int).Binomial(int64(n-i-1+remaining-k), int64(remaining-k))
			if r.Cmp(block) < 0 {
				out[i] = k
				remaining -= k
				break
			}
			r.Sub(r, block)
		}
	}
	return out
}

// CompensationCandidates preserves explicit feasible seeds, then includes zero,
// one-recipient extremes, balanced spending and deterministic rank coverage.
// It is not a continuous-transfer optimizer. Affordable exact indifference
// breakpoints can be added by a caller's ordinary action generator separately.
func CompensationCandidates(players, units, cap int, seeds [][]int) (CompensationSet, error) {
	var r CompensationSet
	if err := gameCompensationDimensions(players, units, cap); err != nil {
		return r, err
	}
	total, _ := CompensationCount(players, units)
	for _, v := range seeds {
		if err := gameCompensationVector(v, players, units); err != nil {
			return r, err
		}
	}
	if total.Cmp(big.NewInt(int64(cap))) <= 0 {
		return CompensationLattice(players, units, cap)
	}
	r.TotalCount = total.String()
	r.Generator = "seed_extreme_balanced_stratified_ranks"
	seen := map[string]bool{}
	add := func(v []int) bool {
		key := fmt.Sprint(v)
		if seen[key] {
			return true
		}
		if len(r.Vectors) >= cap {
			return false
		}
		seen[key] = true
		r.Vectors = append(r.Vectors, append([]int(nil), v...))
		return true
	}
	add(make([]int, players))
	for _, v := range seeds {
		if !add(v) {
			return CompensationSet{}, errors.New("candidate cap is too small to preserve the zero vector and explicit seeds")
		}
	}
	for i := 0; i < players && len(r.Vectors) < cap; i++ {
		v := make([]int, players)
		v[i] = units
		add(v)
	}
	for budget := 1; budget <= units && len(r.Vectors) < cap; budget++ {
		v := make([]int, players)
		for k := 0; k < budget; k++ {
			v[k%players]++
		}
		add(v)
	}
	for k := 0; k < cap && len(r.Vectors) < cap; k++ {
		rank := new(big.Int).Mul(total, big.NewInt(int64(k)))
		rank.Quo(rank, big.NewInt(int64(cap)))
		add(gameCompensationUnrank(players, units, rank))
	}
	// At most cap already-seen ranks can be skipped before finding cap distinct
	// vectors, so this completion is bounded even when the full grid is enormous.
	for rank := int64(0); len(r.Vectors) < cap; rank++ {
		add(gameCompensationUnrank(players, units, big.NewInt(rank)))
	}
	r.Exhaustive = false
	return r, nil
}

func CompensationPoolCandidates(pool float64, players, units, cap int, seeds [][]int) (CompensationSet, error) {
	if !gameFinite(pool) || pool < 0 {
		return CompensationSet{}, errors.New("invalid compensation pool")
	}
	if err := gameCompensationDimensions(players, units, cap); err != nil {
		return CompensationSet{}, err
	}
	if pool == 0 {
		return CompensationSet{Vectors: [][]int{make([]int, players)}, TotalCount: "1", Exhaustive: true, Generator: "zero_effective_pool"}, nil
	}
	return CompensationCandidates(players, units, cap, seeds)
}

// TerminalValues != nil identifies an explicit terminal continuation boundary.
// InformationKey is an observation key for the controlling player. If states
// share a key, their action IDs and their chosen actions must also be identical.
type FiniteGameState struct {
	ID, InformationKey string
	Player             int
	TerminalValues     []float64
}
type GameInformation struct {
	Key     string
	Player  int
	States  []string
	Weights []float64
}
type FiniteMarkovGame struct {
	Players  int
	Discount float64
	States   []FiniteGameState
	Actions  func(string) ([]DecisionAction, error)
	Outcome  func(string, DecisionAction) (MarkovOutcome, error)
	Feasible func(GameInformation, DecisionAction, []float64, Continuation) (bool, error)
	// Fixed conditional beliefs, required explicitly for every state in a
	// nonsingleton information set. This is NOT a Bayes-consistency solver.
	InformationWeights map[string]float64
	MaxDenseStates     int // zero means 512; dense evaluation otherwise fails explicitly
	CandidateLimitHit  bool
}

type preparedGame struct {
	game     FiniteMarkovGame
	states   []FiniteGameState
	index    map[string]int
	actions  map[string][]DecisionAction
	outcomes map[string]map[string]MarkovOutcome
	groups   []GameInformation
}

func gamePrepare(g FiniteMarkovGame) (*preparedGame, error) {
	if g.Players <= 0 || len(g.States) == 0 {
		return nil, errors.New("empty finite game")
	}
	if err := gameDiscount(g.Discount); err != nil {
		return nil, err
	}
	if g.MaxDenseStates < 0 {
		return nil, errors.New("negative dense-state limit")
	}
	p := &preparedGame{game: g, states: append([]FiniteGameState(nil), g.States...), index: map[string]int{}, actions: map[string][]DecisionAction{}, outcomes: map[string]map[string]MarkovOutcome{}}
	sort.Slice(p.states, func(i, j int) bool { return p.states[i].ID < p.states[j].ID })
	groups := map[string]*GameInformation{}
	for i, s := range p.states {
		if s.ID == "" {
			return nil, errors.New("empty state ID")
		}
		if _, ok := p.index[s.ID]; ok {
			return nil, fmt.Errorf("duplicate state %q", s.ID)
		}
		p.index[s.ID] = i
		if s.TerminalValues != nil {
			if err := gameUtilityVector(s.TerminalValues, g.Players); err != nil {
				return nil, err
			}
			p.states[i].TerminalValues = gameCopy(s.TerminalValues)
			continue
		}
		if s.Player < 0 || s.Player >= g.Players || s.InformationKey == "" || g.Actions == nil || g.Outcome == nil {
			return nil, errors.New("nonterminal state needs valid controller, information key and callbacks")
		}
		key := fmt.Sprintf("%d:%s", s.Player, s.InformationKey)
		if groups[key] == nil {
			groups[key] = &GameInformation{Key: s.InformationKey, Player: s.Player}
		}
		groups[key].States = append(groups[key].States, s.ID)
	}
	for _, s := range p.states {
		if s.TerminalValues != nil {
			continue
		}
		a, err := g.Actions(s.ID)
		if err != nil {
			return nil, err
		}
		a, err = gameActions(a)
		if err != nil {
			return nil, fmt.Errorf("state %q: %w", s.ID, err)
		}
		p.actions[s.ID] = a
		p.outcomes[s.ID] = map[string]MarkovOutcome{}
		for _, action := range a {
			o, err := g.Outcome(s.ID, action)
			if err != nil {
				return nil, err
			}
			if err = gameOutcome(o, g.Players); err != nil {
				return nil, fmt.Errorf("state %q action %q: %w", s.ID, action.ID, err)
			}
			for _, tr := range o.Transitions {
				if _, ok := p.index[tr.Next]; !ok {
					return nil, fmt.Errorf("unknown next state %q", tr.Next)
				}
			}
			o.Immediate = gameCopy(o.Immediate)
			o.Transitions = append([]MarkovTransition(nil), o.Transitions...)
			p.outcomes[s.ID][action.ID] = o
		}
	}
	keys := make([]string, 0, len(groups))
	for key := range groups {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	for _, key := range keys {
		info := groups[key]
		reference := p.actions[info.States[0]]
		sum := 0.0
		for _, state := range info.States {
			a := p.actions[state]
			if len(a) != len(reference) {
				return nil, errors.New("shared information states have different action IDs")
			}
			for i := range a {
				if a[i].ID != reference[i].ID {
					return nil, errors.New("shared information states have different action IDs")
				}
			}
			w := 1.0
			if len(info.States) > 1 {
				var ok bool
				w, ok = g.InformationWeights[state]
				if !ok {
					return nil, fmt.Errorf("explicit conditional belief required for information state %q", state)
				}
			}
			if !gameFinite(w) || w < 0 {
				return nil, errors.New("invalid information-set belief")
			}
			info.Weights = append(info.Weights, w)
			sum += w
		}
		if math.Abs(sum-1) > GameVoteTolerance {
			return nil, fmt.Errorf("conditional information weights sum to %.17g, not one", sum)
		}
		p.groups = append(p.groups, *info)
	}
	return p, nil
}

func gameContinuation(values map[string][]float64) Continuation {
	return func(state string) ([]float64, error) {
		v, ok := values[state]
		if !ok {
			return nil, fmt.Errorf("continuation for %q is unavailable", state)
		}
		return gameCopy(v), nil
	}
}

func gameCopyPolicy(policy map[string]string) map[string]string {
	out := make(map[string]string, len(policy))
	for s, a := range policy {
		out[s] = a
	}
	return out
}
func gamePolicyKey(p *preparedGame, policy map[string]string) string {
	var b strings.Builder
	for _, s := range p.states {
		if s.TerminalValues == nil {
			fmt.Fprintf(&b, "%d:%s%d:%s;", len(s.ID), s.ID, len(policy[s.ID]), policy[s.ID])
		}
	}
	return b.String()
}

func gameValidatePolicy(p *preparedGame, policy map[string]string) error {
	for state := range policy {
		idx, ok := p.index[state]
		if !ok || p.states[idx].TerminalValues != nil {
			return fmt.Errorf("policy has unknown or terminal state %q", state)
		}
	}
	for _, info := range p.groups {
		id := ""
		for _, state := range info.States {
			a, ok := policy[state]
			if !ok {
				return fmt.Errorf("policy omits state %q", state)
			}
			if _, ok = p.outcomes[state][a]; !ok {
				return fmt.Errorf("policy uses unknown action %q at %q", a, state)
			}
			if id != "" && a != id {
				return fmt.Errorf("different actions within information set %q", info.Key)
			}
			id = a
		}
	}
	return nil
}

type PolicyEvaluation struct {
	Values   map[string][]float64
	Residual float64
	Method   string
}

// A fixed finite policy is evaluated by (I-discount*P)V=r with partial pivoting,
// including explicit terminal rows. Finite bounded rewards do not establish
// existence of an infinite-horizon value in the caller's growing economy.
func EvaluatePolicy(g FiniteMarkovGame, policy map[string]string) (PolicyEvaluation, error) {
	p, err := gamePrepare(g)
	if err != nil {
		return PolicyEvaluation{}, err
	}
	return gameEvaluatePolicy(p, policy)
}

func gameEvaluatePolicy(p *preparedGame, policy map[string]string) (PolicyEvaluation, error) {
	var result PolicyEvaluation
	if err := gameValidatePolicy(p, policy); err != nil {
		return result, err
	}
	n, k := len(p.states), p.game.Players
	limit := p.game.MaxDenseStates
	if limit == 0 {
		limit = 512
	}
	if n > limit {
		return result, fmt.Errorf("dense policy evaluation has %d states, exceeds explicit limit %d; use a bounded continuation model", n, limit)
	}
	matrix := make([][]float64, n)
	for i, s := range p.states {
		matrix[i] = make([]float64, n+k)
		matrix[i][i] = 1
		if s.TerminalValues != nil {
			copy(matrix[i][n:], s.TerminalValues)
			continue
		}
		o := p.outcomes[s.ID][policy[s.ID]]
		copy(matrix[i][n:], o.Immediate)
		for _, tr := range o.Transitions {
			matrix[i][p.index[tr.Next]] -= p.game.Discount * tr.Probability
		}
	}
	for c := 0; c < n; c++ {
		pivot := c
		for r := c + 1; r < n; r++ {
			if math.Abs(matrix[r][c]) > math.Abs(matrix[pivot][c]) {
				pivot = r
			}
		}
		if math.Abs(matrix[pivot][c]) < 1e-14 {
			return result, errors.New("singular or numerically unresolved fixed-policy system")
		}
		matrix[c], matrix[pivot] = matrix[pivot], matrix[c]
		for r := c + 1; r < n; r++ {
			factor := matrix[r][c] / matrix[c][c]
			matrix[r][c] = 0
			for j := c + 1; j < n+k; j++ {
				matrix[r][j] -= factor * matrix[c][j]
			}
		}
	}
	x := make([][]float64, n)
	for r := n - 1; r >= 0; r-- {
		x[r] = make([]float64, k)
		for player := 0; player < k; player++ {
			v := matrix[r][n+player]
			for j := r + 1; j < n; j++ {
				v -= matrix[r][j] * x[j][player]
			}
			x[r][player] = v / matrix[r][r]
		}
		if err := gameUtilityVector(x[r], k); err != nil {
			return result, err
		}
	}
	result.Values = make(map[string][]float64, n)
	for i, s := range p.states {
		result.Values[s.ID] = x[i]
	}
	cont := gameContinuation(result.Values)
	for _, s := range p.states {
		v := s.TerminalValues
		if v == nil {
			var err error
			v, err = DiscountedOutcome(p.outcomes[s.ID][policy[s.ID]], p.game.Discount, cont)
			if err != nil {
				return result, err
			}
		}
		for i := range v {
			result.Residual = math.Max(result.Residual, math.Abs(v[i]-result.Values[s.ID][i]))
		}
	}
	result.Method = "dense_partial_pivot_fixed_policy_evaluation"
	return result, nil
}

type PolicyIterationOptions struct {
	InitialPolicy                   map[string]string
	MaxIterations                   int
	RelativeTolerance, TieTolerance float64
}

type DynamicSolution struct {
	Policy                                                                       map[string]string
	Values                                                                       map[string][]float64
	Status, Scope                                                                string
	Iterations, CycleLength, EvaluatedCandidates                                 int
	MaxDeviation, MaxRelativeDeviation, EvaluationResidual                       float64
	StoppedWithinTolerance, GlobalEquilibrium, ExactReference, CandidateLimitHit bool
	InfeasibleInformationSets                                                    []string
}

func gameInitialPolicy(p *preparedGame, given map[string]string) (map[string]string, error) {
	policy := map[string]string{}
	for state := range given {
		idx, ok := p.index[state]
		if !ok || p.states[idx].TerminalValues != nil {
			return nil, errors.New("initial policy includes unknown or terminal state")
		}
	}
	for _, info := range p.groups {
		id := ""
		for _, state := range info.States {
			if a, ok := given[state]; ok {
				if id != "" && a != id {
					return nil, errors.New("initial policy violates information-set consistency")
				}
				id = a
			}
		}
		if id == "" {
			id = p.actions[info.States[0]][0].ID
		}
		for _, state := range info.States {
			policy[state] = id
		}
	}
	return policy, gameValidatePolicy(p, policy)
}

func gameInformationValues(info GameInformation, values map[string][]float64, n int) []float64 {
	u := make([]float64, n)
	for j, state := range info.States {
		for i, v := range values[state] {
			u[i] += info.Weights[j] * v
		}
	}
	return u
}

type gameImprovement struct {
	Next                               map[string]string
	MaxDeviation, MaxRelativeDeviation float64
	Evaluated                          int
	Changed                            bool
	Infeasible, NoFeasible             []string
}

func gameImprove(p *preparedGame, policy map[string]string, values map[string][]float64, relative, tie float64) (gameImprovement, error) {
	r := gameImprovement{Next: gameCopyPolicy(policy)}
	cont := gameContinuation(values)
	for _, info := range p.groups {
		current := gameInformationValues(info, values, p.game.Players)
		currentID := policy[info.States[0]]
		if err := gameUtilityVector(current, p.game.Players); err != nil {
			return r, err
		}
		rows := []gameDecisionEvaluation{}
		maximum := math.Inf(-1)
		currentFeasible := false
		for _, action := range p.actions[info.States[0]] {
			u := make([]float64, p.game.Players)
			for j, state := range info.States {
				v, err := DiscountedOutcome(p.outcomes[state][action.ID], p.game.Discount, cont)
				if err != nil {
					return r, err
				}
				for i := range u {
					u[i] += info.Weights[j] * v[i]
				}
			}
			if err := gameUtilityVector(u, p.game.Players); err != nil {
				return r, err
			}
			ok := true
			if p.game.Feasible != nil {
				var err error
				ok, err = p.game.Feasible(info, action, gameCopy(u), cont)
				if err != nil {
					return r, err
				}
			}
			r.Evaluated++
			rows = append(rows, gameDecisionEvaluation{action, u, ok})
			if action.ID == currentID {
				currentFeasible = ok
			}
			if ok && u[info.Player] > maximum {
				maximum = u[info.Player]
			}
		}
		if !currentFeasible {
			r.Infeasible = append(r.Infeasible, info.Key)
		}
		if math.IsInf(maximum, -1) {
			r.NoFeasible = append(r.NoFeasible, info.Key)
			continue
		}
		gain := math.Max(0, maximum-current[info.Player])
		scale := math.Max(1, math.Abs(current[info.Player]))
		rel := gain / scale
		if !gameFinite(gain) || !gameFinite(rel) {
			return r, errors.New("nonfinite policy improvement")
		}
		r.MaxDeviation = math.Max(r.MaxDeviation, gain)
		r.MaxRelativeDeviation = math.Max(r.MaxRelativeDeviation, rel)
		if currentFeasible && (gain <= tie || rel <= relative) {
			continue
		}
		chosen := ""
		for _, row := range rows {
			if row.feasible && maximum-row.values[info.Player] <= tie {
				chosen = row.action.ID
				break
			}
		}
		if chosen != currentID {
			r.Changed = true
			for _, state := range info.States {
				r.Next[state] = chosen
			}
		}
	}
	return r, nil
}

// PolicyIteration uses simultaneous information-constrained policy improvement.
// This general-sum procedure can cycle. A residual, candidate count and stop
// reason are returned for every completed evaluation; a cap is not convergence.
func PolicyIteration(g FiniteMarkovGame, opts PolicyIterationOptions) (DynamicSolution, error) {
	var result DynamicSolution
	p, err := gamePrepare(g)
	if err != nil {
		return result, err
	}
	cap := opts.MaxIterations
	if cap == 0 {
		cap = GamePolicyIterationCap
	}
	if cap < 1 || cap > GamePolicyIterationCap {
		return result, errors.New("policy iteration cap must lie in 1..20")
	}
	rel := opts.RelativeTolerance
	if rel == 0 {
		rel = .005
	}
	if !gameFinite(rel) || rel < 0 {
		return result, errors.New("invalid relative deviation tolerance")
	}
	tie, err := gameTieTolerance(opts.TieTolerance)
	if err != nil {
		return result, err
	}
	policy, err := gameInitialPolicy(p, opts.InitialPolicy)
	if err != nil {
		return result, err
	}
	seen := map[string]int{gamePolicyKey(p, policy): 0}
	result.Scope = "bounded finite Markov candidate search; explicit fixed beliefs where information is shared"
	result.CandidateLimitHit = g.CandidateLimitHit
	for iteration := 1; iteration <= cap; iteration++ {
		evaluation, err := gameEvaluatePolicy(p, policy)
		if err != nil {
			return result, err
		}
		improvement, err := gameImprove(p, policy, evaluation.Values, rel, tie)
		if err != nil {
			return result, err
		}
		result.Policy = gameCopyPolicy(policy)
		result.Values = evaluation.Values
		result.Iterations = iteration
		result.EvaluationResidual = evaluation.Residual
		result.MaxDeviation = improvement.MaxDeviation
		result.MaxRelativeDeviation = improvement.MaxRelativeDeviation
		result.EvaluatedCandidates += improvement.Evaluated
		result.InfeasibleInformationSets = append([]string(nil), improvement.Infeasible...)
		if len(improvement.NoFeasible) > 0 {
			result.Status = "no_feasible_action"
			return result, nil
		}
		if !improvement.Changed && len(improvement.Infeasible) == 0 {
			result.Status = "no_profitable_deviation_found"
			result.StoppedWithinTolerance = true
			return result, nil
		}
		if iteration == cap {
			result.Status = "iteration_cap"
			return result, nil
		}
		key := gamePolicyKey(p, improvement.Next)
		if first, ok := seen[key]; ok {
			result.Status = "cycle_detected"
			result.CycleLength = iteration - first
			return result, nil
		}
		seen[key] = iteration
		policy = improvement.Next
	}
	return result, errors.New("unreachable policy iteration exit")
}

// BackwardInduction is an exact finite PUBLIC-information reference, up to
// floating-point arithmetic and the stated utility tie tolerance. It rejects
// cycles in ANY legal candidate transition and rejects hidden information sets.
// Exactness concerns the supplied finite game, not omitted actions or the model
// from which an estimated continuation was obtained.
func BackwardInduction(g FiniteMarkovGame) (DynamicSolution, error) {
	var result DynamicSolution
	p, err := gamePrepare(g)
	if err != nil {
		return result, err
	}
	for _, info := range p.groups {
		if len(info.States) != 1 {
			return result, errors.New("backward reference requires public singleton information sets")
		}
	}
	marks := map[string]int{}
	order := []string{}
	var visit func(string) error
	visit = func(state string) error {
		if marks[state] == 1 {
			return errors.New("cyclic candidate graph is not an acyclic reference")
		}
		if marks[state] == 2 {
			return nil
		}
		marks[state] = 1
		for _, action := range p.actions[state] {
			for _, tr := range p.outcomes[state][action.ID].Transitions {
				if tr.Probability > 0 {
					if err := visit(tr.Next); err != nil {
						return err
					}
				}
			}
		}
		marks[state] = 2
		order = append(order, state)
		return nil
	}
	for _, s := range p.states {
		if err = visit(s.ID); err != nil {
			return result, err
		}
	}
	result.Policy = map[string]string{}
	result.Values = map[string][]float64{}
	cont := gameContinuation(result.Values)
	for _, id := range order {
		s := p.states[p.index[id]]
		if s.TerminalValues != nil {
			result.Values[id] = gameCopy(s.TerminalValues)
			continue
		}
		info := GameInformation{Key: s.InformationKey, Player: s.Player, States: []string{id}, Weights: []float64{1}}
		maximum := math.Inf(-1)
		rows := []gameDecisionEvaluation{}
		for _, a := range p.actions[id] {
			u, err := DiscountedOutcome(p.outcomes[id][a.ID], g.Discount, cont)
			if err != nil {
				return result, err
			}
			ok := true
			if g.Feasible != nil {
				ok, err = g.Feasible(info, a, gameCopy(u), cont)
				if err != nil {
					return result, err
				}
			}
			result.EvaluatedCandidates++
			rows = append(rows, gameDecisionEvaluation{a, u, ok})
			if ok && u[s.Player] > maximum {
				maximum = u[s.Player]
			}
		}
		if math.IsInf(maximum, -1) {
			return result, fmt.Errorf("no feasible action in public reference state %q", id)
		}
		for _, row := range rows {
			if row.feasible && maximum-row.values[s.Player] <= GameUtilityTieTolerance {
				result.Policy[id] = row.action.ID
				result.Values[id] = gameCopy(row.values)
				break
			}
		}
	}
	result.Status = "exact_public_finite_backward_induction"
	result.Scope = "declared finite acyclic PUBLIC-information game with explicit terminal continuation"
	result.ExactReference = true
	result.CandidateLimitHit = g.CandidateLimitHit
	result.Iterations = 1
	result.StoppedWithinTolerance = true
	return result, nil
}

// PublicMicrogame is a separately implemented two-period reference. State is a
// PUBLIC Markov state. Future public signals are integrated, never revealed to
// the earlier decision. Terminal must be explicit, including a deliberate zero
// tail in a finite toy game. None of this estimates the macroeconomic tail.
type MicrogamePosition struct {
	Period       int
	State        string
	PublicSignal float64
	SignalIndex  int
}
type MicrogameAction struct {
	ID           string
	Autonomy     [2]float64
	Compensation [2]int
	Data         any
}
type MicrogameStep struct {
	Immediate [2]float64
	NextState string
}
type MicrogameContinuation func(string) ([2]float64, error)
type PublicMicrogame struct {
	Discount     float64
	InitialState string
	Controller   func(MicrogamePosition) (int, error)
	Actions      func(MicrogamePosition) ([]MicrogameAction, error) // nil means all 135 declared actions
	Step         func(MicrogamePosition, MicrogameAction) (MicrogameStep, error)
	Terminal     func(string) ([2]float64, error)
	Feasible     func(MicrogamePosition, MicrogameAction, [2]float64, MicrogameContinuation) (bool, error)
	TieTolerance float64
}
type MicrogameResult struct {
	Values             [2]float64
	Decisions          map[string]string
	Evaluated, Periods int
	Scope              string
}

func MicrogameActions() []MicrogameAction {
	lattice, _ := CompensationLattice(2, 4, 15)
	out := make([]MicrogameAction, 0, 135)
	for a := 0; a < 3; a++ {
		for b := 0; b < 3; b++ {
			for _, v := range lattice.Vectors {
				out = append(out, MicrogameAction{ID: fmt.Sprintf("a%d%d_c%d_%d", a, b, v[0], v[1]), Autonomy: [2]float64{float64(a) / 2, float64(b) / 2}, Compensation: [2]int{v[0], v[1]}})
			}
		}
	}
	return out
}

func MicrogameReference(model PublicMicrogame) (MicrogameResult, error) {
	r := MicrogameResult{Decisions: map[string]string{}, Periods: 2, Scope: "exact two-player two-period PUBLIC finite game: declared action catalog and three-node signals"}
	if err := gameDiscount(model.Discount); err != nil {
		return r, err
	}
	if model.InitialState == "" || model.Controller == nil || model.Step == nil || model.Terminal == nil {
		return r, errors.New("microgame needs public initial state, controller, transition and explicit terminal callbacks")
	}
	tol, err := gameTieTolerance(model.TieTolerance)
	if err != nil {
		return r, err
	}
	nodes := [3]float64{-math.Sqrt(3), 0, math.Sqrt(3)}
	prob := [3]float64{1.0 / 6, 2.0 / 3, 1.0 / 6}
	defaults := MicrogameActions()
	type memoKey struct {
		period int
		state  string
	}
	memo := map[memoKey][2]float64{}
	var expected func(int, string) ([2]float64, error)
	expected = func(period int, state string) ([2]float64, error) {
		key := memoKey{period, state}
		if v, ok := memo[key]; ok {
			return v, nil
		}
		var value [2]float64
		if period == 2 {
			v, err := model.Terminal(state)
			if err != nil {
				return value, err
			}
			if !gameFinite(v[0]) || !gameFinite(v[1]) {
				return value, errors.New("nonfinite microgame terminal value")
			}
			memo[key] = v
			return v, nil
		}
		continuation := func(next string) ([2]float64, error) {
			if next == "" {
				return [2]float64{}, errors.New("empty microgame next state")
			}
			return expected(period+1, next)
		}
		for signal := range nodes {
			position := MicrogamePosition{Period: period, State: state, PublicSignal: nodes[signal], SignalIndex: signal}
			player, err := model.Controller(position)
			if err != nil {
				return value, err
			}
			if player < 0 || player > 1 {
				return value, errors.New("microgame controller must be player 0 or 1")
			}
			actions := defaults
			if model.Actions != nil {
				actions, err = model.Actions(position)
				if err != nil {
					return value, err
				}
			}
			actions = append([]MicrogameAction(nil), actions...)
			sort.Slice(actions, func(i, j int) bool { return actions[i].ID < actions[j].ID })
			type row struct {
				action MicrogameAction
				value  [2]float64
				ok     bool
			}
			rows := []row{}
			maximum := math.Inf(-1)
			for j, a := range actions {
				if a.ID == "" || (j > 0 && actions[j-1].ID == a.ID) {
					return value, errors.New("empty or duplicate microgame action ID")
				}
				for _, x := range a.Autonomy {
					if x != 0 && x != .5 && x != 1 {
						return value, errors.New("microgame autonomy is outside {0,.5,1}")
					}
				}
				if a.Compensation[0] < 0 || a.Compensation[0] > 4 || a.Compensation[1] < 0 || a.Compensation[1] > 4 || a.Compensation[0]+a.Compensation[1] > 4 {
					return value, errors.New("microgame compensation exceeds four shared units")
				}
				step, err := model.Step(position, a)
				if err != nil {
					return value, err
				}
				if !gameFinite(step.Immediate[0]) || !gameFinite(step.Immediate[1]) {
					return value, errors.New("nonfinite microgame immediate utility")
				}
				tail, err := continuation(step.NextState)
				if err != nil {
					return value, err
				}
				u := [2]float64{step.Immediate[0] + model.Discount*tail[0], step.Immediate[1] + model.Discount*tail[1]}
				if !gameFinite(u[0]) || !gameFinite(u[1]) {
					return value, errors.New("nonfinite microgame continuation")
				}
				ok := true
				if model.Feasible != nil {
					ok, err = model.Feasible(position, a, u, continuation)
					if err != nil {
						return value, err
					}
				}
				r.Evaluated++
				rows = append(rows, row{a, u, ok})
				if ok && u[player] > maximum {
					maximum = u[player]
				}
			}
			if math.IsInf(maximum, -1) {
				return value, errors.New("microgame information node has no feasible action")
			}
			for _, row := range rows {
				if row.ok && maximum-row.value[player] <= tol {
					for i := range value {
						value[i] += prob[signal] * row.value[i]
					}
					r.Decisions[fmt.Sprintf("t%d|%d:%s|z%d", period, len(state), state, signal)] = row.action.ID
					break
				}
			}
		}
		memo[key] = value
		return value, nil
	}
	r.Values, err = expected(0, model.InitialState)
	return r, err
}
