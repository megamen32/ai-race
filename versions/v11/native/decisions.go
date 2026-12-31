package main

// Bounded, information-constrained decisions for annual stages 3--5.
// Value returns one observer's TOTAL private continuation value. It must use
// that observer's permitted view and fixed addressed planning draws. In rights
// it forecasts later choices rather than reading actual Follows/OwnTargets;
// in autonomy it resamples other simultaneous choices. Proposal evaluations
// concern publicly disclosed offers and committed autonomous investments.
// Go cannot sandbox a callback which deliberately closes over hidden state.

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
	"sort"
	"sync"
)

type InvestmentDecisionOptions struct {
	Country int
	Value   func(observer int, stage string, candidate InvestmentAction) (float64, error)
	Audit   bool
	// Supplied by InvestmentStage1Funding before current investment executes.
	AvailableConsumption float64
	FundingProvided      bool
	// Called once after each real stage selection by the annual adapter.
	commit       func(stage string, action InvestmentAction) error
	forcedRights *InvestmentAction
	condition    *PlanningInvestmentCondition
	// Native annual adapter consumes the already sanitized move and its
	// original identity. Public callbacks retain the defensive clone boundary.
	knownValue      func(int, string, InvestmentAction, string) (float64, error)
	modelKnownValue func(int, string, InvestmentAction, string) (float64, error)
	rolloutTopN     int
	rolloutOwnOnly  bool
}

type InvestmentStageDecisionReceipt struct {
	Stage, ActorID, SelectedActionID, Status                   string
	Iterations, EvaluatedActions, GeneratedActions, ValueCalls int
	CandidateCapHit, IterationCapHit, CycleDetected            bool
	LastFoundDeviation, LargestFoundDeviation                  float64
}

type InvestmentDecisionReceipt struct {
	Country, CandidateCap, MoneyUnits, MaxResponseIterations                  int
	Audit                                                                     bool
	Status, SelectedActionID, InformationContract, NegotiationContract        string
	CompensationPool, AvailableConsumption, EffectiveSupport, SelectedSupport float64
	ConsentingIDs                                                             []uint64
	Stages                                                                    []InvestmentStageDecisionReceipt
	IndifferenceCandidates, ValueCalls                                        int
	CandidateCapHit, IterationCapHit, CycleDetected                           bool
	EarlierStagePrivacySanitized, RevisitedEarlierStage                       bool
	GlobalEquilibrium, OmittedActionBoundAvailable                            bool
	PaymentLatticeTotal                                                       string
	IndifferenceScope                                                         string
}

type investmentDecisionContext struct {
	p          PoliticalCountry
	m          *SimulationModel
	s          SimulationState
	opts       InvestmentDecisionOptions
	receipt    *InvestmentDecisionReceipt
	cache      map[string]float64
	stageCalls map[string]int
}

func investmentDecisionClone(a InvestmentAction) InvestmentAction {
	a.Autonomy = append([]float64(nil), a.Autonomy...)
	a.OwnMove = append([]float64(nil), a.OwnMove...)
	a.OwnTargets = append([][3]float64(nil), a.OwnTargets...)
	a.OwnFollows = append([]bool(nil), a.OwnFollows...)
	a.Compensations = append([]float64(nil), a.Compensations...)
	return a
}

func investmentDecisionPublicTarget(p PoliticalCountry, i int) [3]float64 {
	h := p.Holders[i]
	if !holderHasControl(h) {
		return p.Oracle
	}
	if h.Extended != nil {
		var target [3]float64
		for d := 0; d < 3; d++ {
			target[d] = h.Extended.Allocation[d].Div(h.Extended.Control).Float64()
		}
		return target
	}
	target := [3]float64{}
	for d := 0; d < 3; d++ {
		target[d] = h.Allocation[d] / h.Control
	}
	// This is a public no-move placeholder, not a transfer of control.
	// Quantized subnormal allocation/control can have incompatible relative
	// rounding even though their absolute intervals overlap. Form a normalized
	// direction from the disclosed allocation itself only in that case.
	if !stateSimplex(target, 1) {
		row := sumDirection(h.Allocation)
		if ok, residual := controlUsageMatches(h.Control, row); ok && residual != 0 {
			if row == 0 {
				return p.Oracle
			}
			for d := 0; d < 3; d++ {
				target[d] = h.Allocation[d] / row
			}
		}
	}
	return target
}

// Placeholder future moves are NOT instructions to force other actors to
// inaction. The rights/autonomy callback must forecast those choices from its
// own information view. In particular, even tie-breaking action IDs use this
// sanitized projection, so hidden simultaneous targets cannot break a tie.
func investmentDecisionVisible(a InvestmentAction, p PoliticalCountry, observer int, stage string) InvestmentAction {
	out := investmentDecisionClone(a)
	for i, h := range p.Holders {
		hide := stage == "rights" || (stage == "autonomy" && i != observer)
		if stage == "proposal" && (out.OwnMove[i] == 0 || out.Autonomy[i] == 0 || !holderHasControl(h)) {
			hide = true
		}
		if hide {
			out.OwnMove[i] = 0
			out.OwnTargets[i] = investmentDecisionPublicTarget(p, i)
			out.OwnFollows[i] = false
		}
	}
	if stage != "proposal" {
		out.CentralMove = 0
		out.CentralTarget = p.Oracle
		out.CentralApproved = true
		out.RenewPrograms = false
		for i := range out.Compensations {
			out.Compensations[i] = 0
		}
	}
	return out
}

type investmentDecisionIDRow struct {
	ID                      uint64
	Autonomy, Move, Payment float64
	Target                  [3]float64
	Follows                 bool
}

var investmentIDMemo = struct {
	sync.Mutex
	values map[string]string
}{values: map[string]string{}}

// Memoize the original JSON/SHA identity, including its exact tie-breaking
// order. A compact binary key is only an internal lookup; it NEVER replaces
// the registered action ID, changes float formatting or chooses a move.
func investmentDecisionID(a InvestmentAction, p PoliticalCountry) (string, error) {
	rows := make([]int, len(p.Holders))
	for i := range rows {
		rows[i] = i
	}
	sort.Slice(rows, func(i, j int) bool { return p.Holders[rows[i]].ID < p.Holders[rows[j]].ID })
	buf := make([]byte, 0, 64+58*len(rows))
	add := func(v uint64) {
		var raw [8]byte
		binary.LittleEndian.PutUint64(raw[:], v)
		buf = append(buf, raw[:]...)
	}
	flag := func(v bool) {
		if v {
			buf = append(buf, 1)
		} else {
			buf = append(buf, 0)
		}
	}
	add(uint64(len(rows)))
	for _, i := range rows {
		add(p.Holders[i].ID)
		add(math.Float64bits(a.Autonomy[i]))
		add(math.Float64bits(a.OwnMove[i]))
		add(math.Float64bits(a.Compensations[i]))
		for _, v := range a.OwnTargets[i] {
			add(math.Float64bits(v))
		}
		flag(a.OwnFollows[i])
	}
	add(math.Float64bits(a.Transparency))
	add(math.Float64bits(a.CentralMove))
	for _, v := range a.CentralTarget {
		add(math.Float64bits(v))
	}
	flag(a.CentralApproved)
	flag(a.RenewPrograms)
	key := string(buf)
	investmentIDMemo.Lock()
	id, ok := investmentIDMemo.values[key]
	investmentIDMemo.Unlock()
	if ok {
		return id, nil
	}
	id, err := investmentDecisionIDUncached(a, p)
	if err != nil {
		return "", err
	}
	investmentIDMemo.Lock()
	if len(investmentIDMemo.values) >= 32768 {
		investmentIDMemo.values = map[string]string{}
	}
	investmentIDMemo.values[key] = id
	investmentIDMemo.Unlock()
	return id, nil
}

func investmentDecisionIDUncached(a InvestmentAction, p PoliticalCountry) (string, error) {
	rows := make([]investmentDecisionIDRow, len(p.Holders))
	for i, h := range p.Holders {
		rows[i] = investmentDecisionIDRow{h.ID, a.Autonomy[i], a.OwnMove[i], a.Compensations[i], a.OwnTargets[i], a.OwnFollows[i]}
	}
	sort.Slice(rows, func(i, j int) bool { return rows[i].ID < rows[j].ID })
	body := struct {
		Rows                      []investmentDecisionIDRow
		Transparency, CentralMove float64
		Target                    [3]float64
		Approved, Renew           bool
	}{rows, a.Transparency, a.CentralMove, a.CentralTarget, a.CentralApproved, a.RenewPrograms}
	raw, err := json.Marshal(body)
	if err != nil {
		return "", err
	}
	digest := sha256.Sum256(raw)
	return hex.EncodeToString(digest[:]), nil
}

func investmentDecisionOrder(p PoliticalCountry, politicalOnly bool) []int {
	out := []int{}
	for i, h := range p.Holders {
		if holderHasControl(h) && (!politicalOnly || h.Political) {
			out = append(out, i)
		}
	}
	sort.Slice(out, func(i, j int) bool { return p.Holders[out[i]].ID < p.Holders[out[j]].ID })
	return out
}

func (c *investmentDecisionContext) value(actor int, stage string, a InvestmentAction) (float64, error) {
	return c.valueMode(actor, stage, a, c.opts.rolloutOwnOnly && stage == "proposal" && actor != c.p.Leader)
}

func (c *investmentDecisionContext) valueMode(actor int, stage string, a InvestmentAction, model bool) (float64, error) {
	visible := investmentDecisionVisible(a, c.p, actor, stage)
	id, err := investmentDecisionID(visible, c.p)
	if err != nil {
		return 0, err
	}
	key := fmt.Sprintf("%s/%d/%s", stage, c.p.Holders[actor].ID, id)
	if model && c.opts.modelKnownValue != nil {
		key = "model/" + key
	}
	if cached, ok := c.cache[key]; ok {
		return cached, nil
	}
	var v float64
	if model && c.opts.modelKnownValue != nil {
		v, err = c.opts.modelKnownValue(actor, stage, visible, id)
	} else if c.opts.knownValue != nil {
		v, err = c.opts.knownValue(actor, stage, visible, id)
	} else {
		v, err = c.opts.Value(actor, stage, investmentDecisionClone(visible))
	}
	if err != nil {
		return 0, fmt.Errorf("%s observer%d: %w", stage, c.p.Holders[actor].ID, err)
	}
	if !gameFinite(v) {
		return 0, fmt.Errorf("%s observer%d returned nonfinite private value", stage, c.p.Holders[actor].ID)
	}
	c.cache[key] = v
	c.receipt.ValueCalls++
	c.stageCalls[stage]++
	return v, nil
}

func (c *investmentDecisionContext) values(stage string, a InvestmentAction) ([]float64, error) {
	return c.valuesMode(stage, a, false)
}

func (c *investmentDecisionContext) valuesMode(stage string, a InvestmentAction, model bool) ([]float64, error) {
	out := make([]float64, len(c.p.Holders))
	for i := range out {
		v, err := c.valueMode(i, stage, a, model || (c.opts.rolloutOwnOnly && stage == "proposal" && i != c.p.Leader))
		if err != nil {
			return nil, err
		}
		out[i] = v
	}
	return out, nil
}

type investmentDecisionCandidates struct {
	p         PoliticalCountry
	observer  int
	stage     string
	limit     int
	rows      []DecisionAction
	seen      map[string]bool
	generated int
	capped    bool
}

func investmentDecisionCandidateSet(p PoliticalCountry, observer int, stage string, limit int) *investmentDecisionCandidates {
	return &investmentDecisionCandidates{p: p, observer: observer, stage: stage, limit: limit, seen: map[string]bool{}}
}

func (g *investmentDecisionCandidates) add(a InvestmentAction) error {
	id, err := investmentDecisionID(investmentDecisionVisible(a, g.p, g.observer, g.stage), g.p)
	if err != nil {
		return err
	}
	if g.seen[id] {
		return nil
	}
	g.seen[id] = true
	g.generated++
	if len(g.rows) >= g.limit {
		g.capped = true
		return nil
	}
	g.rows = append(g.rows, DecisionAction{ID: id, Data: investmentDecisionClone(a)})
	return nil
}

func (c *investmentDecisionContext) single(stage string, actor int, current InvestmentAction, g *investmentDecisionCandidates) (DecisionResult, error) {
	id, err := investmentDecisionID(investmentDecisionVisible(current, c.p, actor, stage), c.p)
	if err != nil {
		return DecisionResult{}, err
	}
	problem := DecisionProblem{Players: 1, Player: 0, InformationKey: fmt.Sprintf("investment/%s/%d", stage, c.p.Holders[actor].ID), CurrentID: id, Candidates: g.rows,
		Evaluate: func(_ string, a DecisionAction) ([]float64, error) {
			v, e := c.value(actor, stage, a.Data.(InvestmentAction))
			return []float64{v}, e
		},
		TieTolerance: GameUtilityTieTolerance, Exhaustive: false}
	if c.opts.rolloutTopN > 0 {
		rank := problem
		rank.Evaluate = func(_ string, a DecisionAction) ([]float64, error) {
			v, e := c.valueMode(actor, stage, a.Data.(InvestmentAction), true)
			return []float64{v}, e
		}
		problem.Candidates, err = rolloutShortlist(rank, c.opts.rolloutTopN)
		if err != nil {
			return DecisionResult{}, err
		}
	}
	return Solve(problem)
}

func (c *investmentDecisionContext) record(r InvestmentStageDecisionReceipt) {
	c.receipt.Stages = append(c.receipt.Stages, r)
	if r.Iterations > c.receipt.MaxResponseIterations {
		c.receipt.MaxResponseIterations = r.Iterations
	}
	c.receipt.CandidateCapHit = c.receipt.CandidateCapHit || r.CandidateCapHit
	c.receipt.IterationCapHit = c.receipt.IterationCapHit || r.IterationCapHit
	c.receipt.CycleDetected = c.receipt.CycleDetected || r.CycleDetected
}

func (c *investmentDecisionContext) rights(a InvestmentAction) (InvestmentAction, error) {
	actor := c.p.Leader
	rec := InvestmentStageDecisionReceipt{Stage: "rights", ActorID: fmt.Sprint(c.p.Holders[actor].ID)}
	calls := c.stageCalls["rights"]
	grid := []float64{0, .25, .5, .75, 1}
	transparency := []float64{0, .5, 1}
	if c.opts.Audit {
		grid = []float64{0, .125, .25, .375, .5, .625, .75, .875, 1}
		transparency = []float64{0, .25, .5, .75, 1}
	}
	if c.p.AutonomyDisabled {
		grid = []float64{0}
	}
	order := investmentDecisionOrder(c.p, false)
	initialID, err := investmentDecisionID(investmentDecisionVisible(a, c.p, actor, "rights"), c.p)
	if err != nil {
		return a, err
	}
	visited := map[string]bool{initialID: true}
	for iteration := 0; iteration < GamePolicyIterationCap; iteration++ {
		g := investmentDecisionCandidateSet(c.p, actor, "rights", c.receipt.CandidateCap)
		if err = g.add(a); err != nil {
			return a, err
		}
		// Common levels are sampled before coordinate refinements; a full
		// 5^n autonomy Cartesian product is never enumerated.
		for _, o := range transparency {
			if o < c.p.Rule.Rights.OMin {
				continue
			}
			same := investmentDecisionClone(a)
			same.Transparency = o
			if err = g.add(same); err != nil {
				return a, err
			}
			for _, level := range grid {
				if !c.p.AutonomyDisabled && level < c.p.Rule.Rights.AMin {
					continue
				}
				candidate := investmentDecisionClone(same)
				for _, i := range order {
					candidate.Autonomy[i] = level
				}
				if err = g.add(candidate); err != nil {
					return a, err
				}
			}
		}
		// Rotate a stable-ID order between bounded local responses, without
		// using private types or outcomes to decide which holder gets coverage.
		for offset := 0; offset < len(order); offset++ {
			i := order[(offset+iteration)%len(order)]
			for _, level := range grid {
				if !c.p.AutonomyDisabled && level < c.p.Rule.Rights.AMin {
					continue
				}
				for _, o := range transparency {
					if o < c.p.Rule.Rights.OMin {
						continue
					}
					candidate := investmentDecisionClone(a)
					candidate.Autonomy[i] = level
					candidate.Transparency = o
					if err = g.add(candidate); err != nil {
						return a, err
					}
				}
			}
		}
		result, e := c.single("rights", actor, a, g)
		if e != nil {
			return a, e
		}
		rec.Iterations++
		rec.EvaluatedActions += result.Evaluated
		rec.GeneratedActions += g.generated
		rec.CandidateCapHit = rec.CandidateCapHit || g.capped
		rec.LastFoundDeviation = result.BestFoundGain
		rec.LargestFoundDeviation = math.Max(rec.LargestFoundDeviation, result.BestFoundGain)
		rec.SelectedActionID = result.Action.ID
		if result.BestFoundGain <= GameUtilityTieTolerance {
			rec.Status = "no_profitable_deviation_found_in_bounded_candidates"
			break
		}
		a = investmentDecisionClone(result.Action.Data.(InvestmentAction))
		if visited[result.Action.ID] {
			rec.CycleDetected = true
			rec.Status = "response_cycle_detected"
			break
		}
		visited[result.Action.ID] = true
		if iteration == GamePolicyIterationCap-1 {
			rec.IterationCapHit = true
			rec.Status = "response_iteration_cap"
		}
	}
	rec.ValueCalls = c.stageCalls["rights"] - calls
	c.record(rec)
	return a, nil
}

// A planning branch fixes only the current rights chosen by the incumbent.
// Autonomous and central choices still go through their own decision stages.
func (c *investmentDecisionContext) conditionRights(action InvestmentAction) (InvestmentAction, error) {
	forced := c.opts.forcedRights
	if c.opts.condition != nil {
		forced = &c.opts.condition.Action
	}
	action.Autonomy = simulationCopySlice(forced.Autonomy)
	action.Transparency = forced.Transparency
	if err := investmentValidateAction(c.p, action, c.m.MechanismMask&1 != 0); err != nil {
		return InvestmentAction{}, err
	}
	id, err := investmentDecisionID(action, c.p)
	if err != nil {
		return InvestmentAction{}, err
	}
	c.record(InvestmentStageDecisionReceipt{Stage: "rights", ActorID: fmt.Sprint(c.p.Holders[c.p.Leader].ID), SelectedActionID: id, Status: "conditioned_rights"})
	return action, nil
}

func (c *investmentDecisionContext) autonomous(a InvestmentAction) (InvestmentAction, error) {
	for _, actor := range investmentDecisionOrder(c.p, false) {
		h := c.p.Holders[actor]
		// The actor knows its own accepted advice and private alternative.
		a.OwnTargets[actor] = h.OwnTarget
		a.OwnFollows[actor] = c.s.Follows[c.opts.Country][actor]
		if a.OwnFollows[actor] {
			a.OwnTargets[actor] = c.p.Oracle
		}
		a.OwnMove[actor] = 0
		if c.opts.condition != nil && c.opts.condition.Stage == "autonomy" && c.opts.condition.Actor == actor {
			forced := c.opts.condition.Action
			if forced.OwnTargets[actor] != a.OwnTargets[actor] || forced.OwnFollows[actor] != a.OwnFollows[actor] {
				return a, fmt.Errorf("conditional autonomous action changed the focal actor's private accepted plan")
			}
			a.OwnMove[actor] = forced.OwnMove[actor]
			if a.Autonomy[actor] == 0 && a.OwnMove[actor] != 0 {
				return a, fmt.Errorf("conditional autonomous action moves an unavailable tranche")
			}
			id, err := investmentDecisionID(investmentDecisionVisible(a, c.p, actor, "autonomy"), c.p)
			if err != nil {
				return a, err
			}
			c.record(InvestmentStageDecisionReceipt{Stage: "autonomy", ActorID: fmt.Sprint(h.ID), SelectedActionID: id, Status: "conditioned_focal_autonomous_action"})
			continue
		}
		if a.Autonomy[actor] == 0 {
			continue
		}
		g := investmentDecisionCandidateSet(c.p, actor, "autonomy", c.receipt.CandidateCap)
		moves := []float64{0, .25, .5, .75, 1}
		if c.opts.Audit {
			moves = []float64{0, .125, .25, .375, .5, .625, .75, .875, 1}
		}
		for _, move := range moves {
			candidate := investmentDecisionClone(a)
			candidate.OwnMove[actor] = move
			if err := g.add(candidate); err != nil {
				return a, err
			}
		}
		calls := c.stageCalls["autonomy"]
		result, err := c.single("autonomy", actor, a, g)
		if err != nil {
			return a, err
		}
		a = investmentDecisionClone(result.Action.Data.(InvestmentAction))
		c.record(InvestmentStageDecisionReceipt{Stage: "autonomy", ActorID: fmt.Sprint(h.ID), Iterations: 1, EvaluatedActions: result.Evaluated, GeneratedActions: g.generated, ValueCalls: c.stageCalls["autonomy"] - calls,
			CandidateCapHit: g.capped, LastFoundDeviation: result.BestFoundGain, LargestFoundDeviation: result.BestFoundGain, SelectedActionID: result.Action.ID, Status: "best_found_simultaneous_private_response"})
	}
	return a, nil
}

func investmentDecisionWeights(p PoliticalCountry) []float64 {
	weights := make([]float64, len(p.Holders))
	for i, h := range p.Holders {
		weights[i] = h.Control
	}
	return weights
}

func (c *investmentDecisionContext) consent(baseline, proposed []float64) (CoalitionResult, []bool, error) {
	members := make([]bool, len(c.p.Holders))
	for i, h := range c.p.Holders {
		members[i] = h.Political && holderHasControl(h) && proposed[i]-baseline[i] >= -GameUtilityTieTolerance
	}
	result, err := CheckCoalition(CoalitionRequest{Weights: investmentDecisionWeights(c.p), ExtendedWeights: extendedDecisionWeights(c.p), Members: members, Proposer: c.p.Leader, CurrentQuorum: c.receipt.EffectiveSupport, Baseline: baseline, Proposed: proposed, UtilityTolerance: GameUtilityTieTolerance})
	return result, members, err
}

func investmentDecisionRetention(a InvestmentAction) bool {
	if a.CentralMove != 0 || a.RenewPrograms {
		return false
	}
	for _, payment := range a.Compensations {
		if payment != 0 {
			return false
		}
	}
	return true
}

// These are disclosed response/counteroffer coalitions, never a hidden-type
// optimizer. Responses are evaluated separately by each person's own Value.
func (c *investmentDecisionContext) counterofferCoalitions(baseline, zero []float64) [][]bool {
	n := len(c.p.Holders)
	eligible := investmentDecisionOrder(c.p, true)
	result := [][]bool{}
	seen := map[string]bool{}
	for method := 0; method < 3; method++ {
		order := append([]int(nil), eligible...)
		sort.SliceStable(order, func(i, j int) bool {
			a, b := order[i], order[j]
			ha, hb := c.p.Holders[a], c.p.Holders[b]
			if method == 0 {
				if ha.Extended != nil || hb.Extended != nil {
					ca := extended(math.Max(0, baseline[a]-zero[a])).Div(holderControl(ha))
					cb := extended(math.Max(0, baseline[b]-zero[b])).Div(holderControl(hb))
					if cmp := ca.Compare(cb); cmp != 0 {
						return cmp < 0
					}
				} else {
					ca := math.Max(0, baseline[a]-zero[a]) / ha.Control
					cb := math.Max(0, baseline[b]-zero[b]) / hb.Control
					if ca != cb {
						return ca < cb
					}
				}
			}
			if method == 1 {
				if cmp := holderControl(ha).Compare(holderControl(hb)); cmp != 0 {
					return cmp > 0
				}
			}
			return ha.ID < hb.ID
		})
		members := make([]bool, n)
		members[c.p.Leader] = true
		support := c.p.Holders[c.p.Leader].Control
		for _, i := range eligible {
			if i != c.p.Leader && zero[i]-baseline[i] >= -GameUtilityTieTolerance {
				members[i] = true
				support += c.p.Holders[i].Control
			}
		}
		for _, i := range order {
			if support+GameVoteTolerance >= c.receipt.EffectiveSupport {
				break
			}
			if !members[i] {
				members[i] = true
				support += c.p.Holders[i].Control
			}
		}
		if support+GameVoteTolerance < c.receipt.EffectiveSupport {
			continue
		}
		key := fmt.Sprint(members)
		if !seen[key] {
			seen[key] = true
			result = append(result, members)
		}
	}
	return result
}

// Solve the affine CURRENT-cash counteroffer with its proportional funding
// levy: P_i >= max(0, deficit_i + c_i*sum(P)). The common MoneyFlowUtility
// supplies the cash marginal at the GLOBAL year. Continuation need not be
// affine: every generated offer is re-evaluated in full before any acceptance.
func (c *investmentDecisionContext) indifference(baseline, zero []float64, members []bool) ([]float64, bool, error) {
	pool := c.receipt.CompensationPool
	if pool == 0 {
		return nil, false, nil
	}
	unit, err := MoneyFlowUtility(1, c.s.Year, c.m.Normalization)
	if err != nil {
		return nil, false, err
	}
	if unit <= 0 {
		return nil, false, nil
	}
	deficits := make([]float64, len(members))
	for i, member := range members {
		if member {
			gain := baseline[i] - zero[i]
			if i == c.p.Leader {
				gain += 2 * GameUtilityTieTolerance
			}
			deficits[i] = gain / unit
			if !gameFinite(deficits[i]) {
				return nil, false, nil
			}
		}
	}
	required := func(total float64) float64 {
		sum := 0.
		for i, member := range members {
			if member {
				sum += math.Max(0, deficits[i]+c.p.Holders[i].Control*total)
			}
		}
		return sum
	}
	if required(pool) > pool+1e-12*math.Max(1, pool) {
		return nil, false, nil
	}
	lo, hi := 0., pool
	for iteration := 0; iteration < 80; iteration++ {
		mid := (lo + hi) * .5
		if required(mid) > mid {
			lo = mid
		} else {
			hi = mid
		}
	}
	payments := make([]float64, len(members))
	total := 0.
	for i, member := range members {
		if member {
			payments[i] = math.Max(0, deficits[i]+c.p.Holders[i].Control*hi)
			total += payments[i]
		}
	}
	if total > pool {
		for i := range payments {
			payments[i] *= pool / total
		}
	}
	return payments, total > 0, nil
}

func investmentDecisionAddPayments(profile InvestmentAction, owners []int, vector []int, pool float64, units int) InvestmentAction {
	out := investmentDecisionClone(profile)
	total := 0.
	for i := range out.Compensations {
		out.Compensations[i] = 0
	}
	for k, i := range owners {
		out.Compensations[i] = float64(vector[k]) * pool / float64(units)
		total += out.Compensations[i]
	}
	if total > pool {
		for i := range out.Compensations {
			out.Compensations[i] *= pool / total
		}
	}
	return out
}

func (c *investmentDecisionContext) proposals(a InvestmentAction) (InvestmentAction, error) {
	leader := c.p.Leader
	calls := c.stageCalls["proposal"]
	a.CentralMove = 0
	a.CentralTarget = c.p.Oracle
	a.CentralApproved = true
	a.RenewPrograms = false
	for i := range a.Compensations {
		a.Compensations[i] = 0
	}
	screenModel := c.opts.rolloutTopN > 0 || c.opts.rolloutOwnOnly
	baseline, err := c.valuesMode("proposal", a, screenModel)
	if err != nil {
		return a, err
	}
	g := investmentDecisionCandidateSet(c.p, -1, "proposal", c.receipt.CandidateCap)
	if err = g.add(a); err != nil {
		return a, err
	}
	profiles := []InvestmentAction{}
	profileSeen := map[string]bool{}
	// Keep the ordinary profile order/budget separately when adding half-step
	// moves. Each common profile can then retain its exact coarse money seeds.
	ordinaryProfiles := map[string]int{}
	ordinaryIDs := map[string]bool{g.rows[0].ID: true}
	addProfile := func(candidate InvestmentAction) error {
		id, e := investmentDecisionID(investmentDecisionVisible(candidate, c.p, -1, "proposal"), c.p)
		if e != nil {
			return e
		}
		if profileSeen[id] {
			return nil
		}
		profileSeen[id] = true
		profiles = append(profiles, investmentDecisionClone(candidate))
		if candidate.CentralMove*4 == math.Trunc(candidate.CentralMove*4) {
			ordinaryProfiles[id] = len(ordinaryProfiles)
			ordinaryIDs[id] = true
		}
		return g.add(candidate)
	}
	renewal := investmentDecisionClone(a)
	renewal.RenewPrograms = true
	if err = addProfile(renewal); err != nil {
		return a, err
	}
	moves := []float64{.25, .5, .75, 1}
	if c.opts.Audit {
		moves = []float64{.125, .25, .375, .5, .625, .75, .875, 1}
	}
	for _, target := range [][3]float64{c.p.Oracle, c.p.Holders[leader].OwnTarget} {
		for _, move := range moves {
			candidate := investmentDecisionClone(a)
			candidate.CentralTarget = target
			candidate.CentralMove = move
			candidate.RenewPrograms = true
			if err = addProfile(candidate); err != nil {
				return a, err
			}
		}
	}
	// Zero-payment replies precede voluntary counteroffers; no private
	// utilities are passed back into the completed rights/autonomy stages.
	for _, profile := range profiles {
		profileID, e := investmentDecisionID(investmentDecisionVisible(profile, c.p, -1, "proposal"), c.p)
		if e != nil {
			return a, e
		}
		_, ordinary := ordinaryProfiles[profileID]
		zero, e := c.valuesMode("proposal", profile, screenModel)
		if e != nil {
			return a, e
		}
		for _, members := range c.counterofferCoalitions(baseline, zero) {
			payments, ok, e := c.indifference(baseline, zero, members)
			if e != nil {
				return a, e
			}
			if !ok {
				continue
			}
			candidate := investmentDecisionClone(profile)
			candidate.Compensations = payments
			previous := g.generated
			if err = g.add(candidate); err != nil {
				return a, err
			}
			if g.generated > previous {
				c.receipt.IndifferenceCandidates++
			}
			if ordinary {
				id, e := investmentDecisionID(investmentDecisionVisible(candidate, c.p, -1, "proposal"), c.p)
				if e != nil {
					return a, e
				}
				ordinaryIDs[id] = true
			}
		}
	}
	owners := investmentDecisionOrder(c.p, false)
	count, e := CompensationCount(len(owners), c.receipt.MoneyUnits)
	if e != nil {
		return a, e
	}
	c.receipt.PaymentLatticeTotal = count.String()
	if c.receipt.CompensationPool == 0 {
		c.receipt.PaymentLatticeTotal = "1"
	}
	prePayment := len(g.rows)
	remaining := c.receipt.CandidateCap - prePayment
	for k, profile := range profiles {
		budget := remaining / len(profiles)
		if k < remaining%len(profiles) {
			budget++
		}
		if budget <= 0 {
			g.capped = true
			continue
		}
		seeds := [][]int(nil)
		if c.opts.Audit && c.receipt.CompensationPool > 0 {
			// Preserve the ordinary 16-unit sampled vectors in the 32-unit
			// audit grid, for the same public state/profile and candidate order.
			profileID, e := investmentDecisionID(investmentDecisionVisible(profile, c.p, -1, "proposal"), c.p)
			if e != nil {
				return a, e
			}
			ordinaryIndex, ordinary := ordinaryProfiles[profileID]
			ordinaryRemaining := 128 - len(ordinaryIDs)
			if ordinaryRemaining < 0 {
				ordinaryRemaining = 0
			}
			coarseCap := 0
			if ordinary {
				coarseCap = ordinaryRemaining / len(ordinaryProfiles)
				if ordinaryIndex < ordinaryRemaining%len(ordinaryProfiles) {
					coarseCap++
				}
			}
			if coarseCap > 0 {
				coarse, e := CompensationPoolCandidates(c.receipt.CompensationPool, len(owners), 16, coarseCap+1, nil)
				if e != nil {
					return a, e
				}
				for _, v := range coarse.Vectors {
					scaled := make([]int, len(v))
					for i, x := range v {
						scaled[i] = 2 * x
					}
					seeds = append(seeds, scaled)
				}
			}
		}
		lattice, e := CompensationPoolCandidates(c.receipt.CompensationPool, len(owners), c.receipt.MoneyUnits, budget+1, seeds)
		if e != nil {
			return a, e
		}
		if !lattice.Exhaustive {
			g.capped = true
		}
		for _, vector := range lattice.Vectors {
			candidate := investmentDecisionAddPayments(profile, owners, vector, c.receipt.CompensationPool, c.receipt.MoneyUnits)
			if err = g.add(candidate); err != nil {
				return a, err
			}
		}
	}
	currentID, err := investmentDecisionID(investmentDecisionVisible(a, c.p, -1, "proposal"), c.p)
	if err != nil {
		return a, err
	}
	problem := DecisionProblem{Players: len(c.p.Holders), Player: leader, InformationKey: fmt.Sprintf("investment/proposal/%d", c.p.Holders[leader].ID), CurrentID: currentID, Candidates: g.rows, TieTolerance: GameUtilityTieTolerance, Exhaustive: false,
		Evaluate: func(_ string, candidate DecisionAction) ([]float64, error) {
			return c.values("proposal", candidate.Data.(InvestmentAction))
		},
	}
	voteBase := baseline
	if screenModel && !c.opts.rolloutOwnOnly {
		voteBase, err = c.values("proposal", a)
		if err != nil {
			return a, err
		}
	}
	feasible := func(base []float64, modelVotes bool) func(DecisionAction, []float64) (bool, error) {
		return func(candidate DecisionAction, values []float64) (bool, error) {
			action := candidate.Data.(InvestmentAction)
			if investmentDecisionRetention(action) {
				return true, nil
			}
			total := 0.
			for _, payment := range action.Compensations {
				if !gameFinite(payment) || payment < 0 {
					return false, fmt.Errorf("invalid proposed compensation")
				}
				total += payment
			}
			if total > c.receipt.CompensationPool+1e-12*math.Max(1, c.receipt.CompensationPool) {
				return false, fmt.Errorf("proposed compensation exceeds stage1 funding")
			}
			if modelVotes {
				var e error
				values, e = c.valuesMode("proposal", action, true)
				if e != nil {
					return false, e
				}
			}
			response, _, e := c.consent(base, values)
			return response.Passed, e
		}
	}
	problem.Feasible = feasible(voteBase, c.opts.rolloutOwnOnly)
	if c.opts.rolloutTopN > 0 {
		rank := problem
		rank.Evaluate = func(_ string, candidate DecisionAction) ([]float64, error) {
			return c.valuesMode("proposal", candidate.Data.(InvestmentAction), true)
		}
		rank.Feasible = feasible(baseline, false)
		problem.Candidates, err = rolloutShortlist(rank, c.opts.rolloutTopN)
		if err != nil {
			return a, err
		}
	}
	result, err := Solve(problem)
	if err != nil {
		return a, err
	}
	a = investmentDecisionClone(result.Action.Data.(InvestmentAction))
	a.CentralApproved = true
	if !investmentDecisionRetention(a) {
		voteValues := result.Values
		if c.opts.rolloutOwnOnly {
			voteValues, err = c.valuesMode("proposal", a, true)
			if err != nil {
				return a, err
			}
		}
		response, members, e := c.consent(voteBase, voteValues)
		if e != nil {
			return a, e
		}
		if !response.Passed {
			return a, fmt.Errorf("selected proposal lost its recorded coalition")
		}
		c.receipt.SelectedSupport = response.Support
		for _, i := range investmentDecisionOrder(c.p, true) {
			if members[i] {
				c.receipt.ConsentingIDs = append(c.receipt.ConsentingIDs, c.p.Holders[i].ID)
			}
		}
	}
	c.receipt.SelectedActionID = result.Action.ID
	c.record(InvestmentStageDecisionReceipt{Stage: "proposal", ActorID: fmt.Sprint(c.p.Holders[leader].ID), Iterations: 1, EvaluatedActions: result.Evaluated, GeneratedActions: g.generated, ValueCalls: c.stageCalls["proposal"] - calls,
		CandidateCapHit: g.capped, LastFoundDeviation: result.BestFoundGain, LargestFoundDeviation: result.BestFoundGain, SelectedActionID: result.Action.ID, Status: "bounded_disclosed_offer_response_selection"})
	return a, nil
}

// ChooseInvestments never mutates its input and never revisits an earlier
// stage after observing later choices. Rights have at most20 local responses;
// simultaneous private moves and disclosed coalition negotiation follow once.
// All support is measured against original unit control, including passive
// ownership. A nonpolitical residual may invest but never supplies a vote.
func ChooseInvestments(s SimulationState, m *SimulationModel, opts InvestmentDecisionOptions) (InvestmentAction, InvestmentDecisionReceipt, error) {
	receipt := InvestmentDecisionReceipt{Country: opts.Country, Audit: opts.Audit, CandidateCap: 128, MoneyUnits: 16, EarlierStagePrivacySanitized: true,
		Status:              "bounded_stage_responses_no_global_equilibrium_claim",
		InformationContract: "rights: forecast later choices from observer-permitted views; autonomy: resample other simultaneous private choices; proposal: only public commitments and disclosed offers/responses",
		NegotiationContract: "bounded disclosed offers, individual accept/reject responses and voluntary affine-current-cash counteroffers; no hidden private-utility optimizer before disclosure",
		IndifferenceScope:   "common current-cash affine breakpoints are candidate proposals only; every total continuation and funded consent is re-evaluated"}
	if opts.Audit {
		receipt.CandidateCap = 512
		receipt.MoneyUnits = 32
	}
	if m == nil || opts.Country < 0 || opts.Country > 2 || (opts.Value == nil && opts.knownValue == nil) || !opts.FundingProvided || s.Year < 0 {
		return InvestmentAction{}, receipt, fmt.Errorf("explicit country, value callback and stage1 funding required")
	}
	if m.Normalization != FrozenUtilityNormalization() {
		return InvestmentAction{}, receipt, fmt.Errorf("approved common monetary numeraire required")
	}
	p := s.Countries[opts.Country]
	if err := p.Validate(); err != nil {
		return InvestmentAction{}, receipt, err
	}
	if !p.Holders[p.Leader].Political {
		return InvestmentAction{}, receipt, fmt.Errorf("a passive residual cannot be incumbent or proposer")
	}
	if len(s.Follows[opts.Country]) != len(p.Holders) {
		return InvestmentAction{}, receipt, fmt.Errorf("own-follow decisions have wrong dimension")
	}
	fraction, exists := m.Parameters["compensation_cap_fraction"]
	if !exists {
		return InvestmentAction{}, receipt, fmt.Errorf("explicit compensation fraction required")
	}
	pool, err := CompensationPool(p.LastGDP, opts.AvailableConsumption, fraction)
	if err != nil {
		return InvestmentAction{}, receipt, err
	}
	receipt.CompensationPool = pool
	receipt.AvailableConsumption = opts.AvailableConsumption
	receipt.EffectiveSupport = EffectiveProjectSupport(p)
	if !gameFinite(receipt.EffectiveSupport) || receipt.EffectiveSupport <= 0 || receipt.EffectiveSupport > 1 {
		return InvestmentAction{}, receipt, fmt.Errorf("invalid current effective project support")
	}
	context := investmentDecisionContext{p: p, m: m, s: s, opts: opts, receipt: &receipt, cache: map[string]float64{}, stageCalls: map[string]int{}}
	if opts.condition != nil {
		if opts.forcedRights != nil || opts.condition.Actor < 0 || opts.condition.Actor >= len(p.Holders) {
			return InvestmentAction{}, receipt, fmt.Errorf("invalid or ambiguous conditional investment branch")
		}
		if err := investmentValidateAction(p, opts.condition.Action, m.MechanismMask&1 != 0); err != nil {
			return InvestmentAction{}, receipt, err
		}
	}
	action := DefaultInvestmentAction(p)
	action.RenewPrograms = false
	for i := range action.OwnMove {
		action.OwnMove[i] = 0
		action.OwnTargets[i] = investmentDecisionPublicTarget(p, i)
		action.OwnFollows[i] = false
		action.Compensations[i] = 0
	}
	rights := context.rights
	if opts.forcedRights != nil || (opts.condition != nil && opts.condition.Stage == "rights") {
		rights = context.conditionRights
	}
	start := 0
	proposal := context.proposals
	if opts.condition != nil {
		switch opts.condition.Stage {
		case "rights":
			if opts.condition.Actor != p.Leader {
				return InvestmentAction{}, receipt, fmt.Errorf("only the incumbent can condition current rights")
			}
		case "autonomy":
			start = 1
			action.Autonomy = simulationCopySlice(opts.condition.Action.Autonomy)
			action.Transparency = opts.condition.Action.Transparency
		case "proposal":
			start = 2
			action = investmentDecisionClone(opts.condition.Action)
			proposal = context.conditionProposal
		default:
			return InvestmentAction{}, receipt, fmt.Errorf("unknown conditional investment stage")
		}
	}
	for index, step := range []struct {
		stage  string
		choose func(InvestmentAction) (InvestmentAction, error)
	}{
		{"rights", rights},
		{"autonomous_commitments", context.autonomous},
		{"proposal", proposal},
	} {
		if index < start {
			continue
		}
		action, err = step.choose(action)
		if err != nil {
			return InvestmentAction{}, receipt, err
		}
		if opts.commit != nil {
			if err = opts.commit(step.stage, action); err != nil {
				return InvestmentAction{}, receipt, err
			}
		}
	}
	return action, receipt, nil
}
