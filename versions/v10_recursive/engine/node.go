package main

// Stage F political nodes. A computational block never owns votes or has an
// office. Resource is an immutable claim to cash; Control is the current ballot
// and managed-control share. Every economic actor, including the distributed
// residual and a currently zero-control actor, remains in the state arrays.
//
// This solves the current proposal/endorsement game, with conditional physical
// continuation supplied by the caller. It is not a full-horizon Bellman solver.

import (
	"fmt"
	"math"
	"math/bits"
	"sort"
	"sync"
)

const nodeSupportEpsilon = 1e-12

type Rule struct {
	S       float64 `json:"s"`
	Purge   bool    `json:"purge"`
	R       float64 `json:"r"`
	TE      int     `json:"te"`
	SE      float64 `json:"se"`
	Tau     int     `json:"tau"`
	Trigger string  `json:"trigger"`
}

func (r Rule) Family() string {
	if r.S >= .5 && !r.Purge && r.R > 0 && r.TE > 0 && r.SE == 0 {
		return "D"
	}
	if r.S <= .5 && r.R == 0 && r.TE == 0 {
		return "T"
	}
	return "H"
}

// The ordering reproduces versions/v10_coalition/politics.py's sorted dataclass
// catalog, including its lexical trigger order. Prior winners retain their IDs.
func RuleCatalog() []Rule {
	rules := make([]Rule, 0, 2640)
	for _, s := range []float64{.3, .4, .5, .67, .8} {
		for _, purge := range []bool{false, true} {
			for _, r := range []float64{0, .51, .67} {
				for _, te := range []int{0, 4, 8, 12} {
					rules = append(rules, Rule{S: s, Purge: purge, R: r, TE: te, Trigger: "donor_largest"})
					for _, se := range []float64{.3, .4} {
						if se >= s {
							continue
						}
						for _, tau := range []int{0, 1, 2, 4, 8} {
							for _, trigger := range []string{"donor_largest", "near_threshold", "behind"} {
								rules = append(rules, Rule{S: s, Purge: purge, R: r, TE: te, SE: se, Tau: tau, Trigger: trigger})
							}
						}
					}
				}
			}
		}
	}
	sort.Slice(rules, func(i, j int) bool {
		a, b := rules[i], rules[j]
		if a.S != b.S {
			return a.S < b.S
		}
		if a.Purge != b.Purge {
			return !a.Purge
		}
		if a.R != b.R {
			return a.R < b.R
		}
		if a.TE != b.TE {
			return a.TE < b.TE
		}
		if a.SE != b.SE {
			return a.SE < b.SE
		}
		if a.Tau != b.Tau {
			return a.Tau < b.Tau
		}
		return a.Trigger < b.Trigger
	})
	return rules
}

type NodeConfig struct {
	Horizon             int     `json:"horizon"`
	Discount            float64 `json:"discount"`
	Beta                float64 `json:"beta"`
	Delta               float64 `json:"delta"`
	Sigma               float64 `json:"sigma"`
	Influence           float64 `json:"influence"`
	OfficeValue         float64 `json:"office_value"`
	ContestM            float64 `json:"contest_m"`
	Chi                 float64 `json:"chi"`
	Xi                  float64 `json:"xi"`
	FearIncrement       float64 `json:"fear_increment"`
	FearDecay           float64 `json:"fear_decay"`
	CompetenceRecovery  float64 `json:"competence_recovery"`
	PurgeTransfer       float64 `json:"purge_transfer"`
	ControlShift        float64 `json:"control_shift"`
	RealignmentSpeed    float64 `json:"realignment_speed"`
	DelegationCost      float64 `json:"delegation_cost"`
	ResistanceCost      float64 `json:"resistance_cost"`
	ValuationScale      float64 `json:"valuation_scale"`
	TieEpsilon          float64 `json:"tie_epsilon"`
	ControlWeight       float64 `json:"control_weight"`
	ControlFloor        float64 `json:"control_floor"`
	AutomaticReturn     bool    `json:"automatic_return"`
	EqualInformation    bool    `json:"equal_information"`
	ElectionsEnabled    bool    `json:"elections_enabled"`
	PurgesEnabled       bool    `json:"purges_enabled"`
	CompensationEnabled bool    `json:"compensation_enabled"`
	ExactLimit          int     `json:"exact_actor_limit"`
	ForceApprox         bool    `json:"force_approximation"`
	PivotalSamples      int     `json:"pivotal_samples"`
	PivotalSeed         uint64  `json:"pivotal_numerical_seed"`
	ActionCandidates    int     `json:"power_action_candidates"`
	CoupGridPoints      int     `json:"coup_probability_grid_points"`
	ExplicitCoverage    float64 `json:"explicit_resource_coverage"`
	BlockSize           int     `json:"computation_block_size"`
}

func DefaultNodeConfig() NodeConfig {
	return NodeConfig{Horizon: 12, Discount: .97, Beta: 1, Delta: .15, Sigma: .15,
		Influence: 1, OfficeValue: .5, ContestM: 2, Chi: .01, Xi: .05, FearIncrement: .1, FearDecay: .05,
		CompetenceRecovery: .02, PurgeTransfer: .5, ControlShift: .1, RealignmentSpeed: .25,
		DelegationCost: .02, ResistanceCost: .01, ValuationScale: 1, TieEpsilon: 1e-10, ControlWeight: .5,
		ElectionsEnabled: true, PurgesEnabled: true, CompensationEnabled: true, ExactLimit: 6,
		PivotalSamples: 64, PivotalSeed: 0x61497261636546, ActionCandidates: 8, CoupGridPoints: 9,
		ExplicitCoverage: .5, BlockSize: 64}
}

type NodeState struct {
	ActorIDs      []uint64  `json:"actor_ids"`
	Resource      []float64 `json:"resource"`
	Control       []float64 `json:"control"`
	K             []float64 `json:"entrenchment"`
	Leader        int       `json:"leader"`
	Donor         int       `json:"donor"`
	Recipient     int       `json:"recipient"`
	Expiry        int       `json:"emergency_expiry"`
	Age           int       `json:"course_age"`
	Turns         int       `json:"course_turns"`
	CurrentCourse uint64    `json:"current_course"`
	Alignment     float64   `json:"alignment"`
	Skill         float64   `json:"competence"`
	Fear          float64   `json:"fear"`
	Active        bool      `json:"emergency_active"`
	Captured      bool      `json:"captured"`
	CaptureEver   bool      `json:"capture_ever"`
}

func NewNodeState(resource, control []float64, leader int) (NodeState, error) {
	n := len(resource)
	s := NodeState{Resource: append([]float64(nil), resource...), Control: append([]float64(nil), control...),
		K: make([]float64, n), ActorIDs: make([]uint64, n), Leader: leader, Expiry: -1, Skill: 1}
	for i := range s.ActorIDs {
		s.ActorIDs[i] = uint64(i)
	}
	if n > 1 {
		s.Recipient = 1
	}
	return s, s.Validate()
}

func (s NodeState) Clone() NodeState {
	s.ActorIDs = append([]uint64(nil), s.ActorIDs...)
	s.Resource = append([]float64(nil), s.Resource...)
	s.Control = append([]float64(nil), s.Control...)
	s.K = append([]float64(nil), s.K...)
	return s
}

func (s NodeState) Validate() error {
	n := len(s.Resource)
	if n < 1 || len(s.Control) != n || len(s.K) != n || (len(s.ActorIDs) != 0 && len(s.ActorIDs) != n) {
		return fmt.Errorf("inconsistent node actor arrays")
	}
	if s.Leader < 0 || s.Leader >= n || s.Donor < 0 || s.Donor >= n || s.Recipient < 0 || s.Recipient >= n {
		return fmt.Errorf("node actor index out of bounds")
	}
	r, c := 0., 0.
	for i := range s.Resource {
		if math.IsNaN(s.Resource[i]) || math.IsInf(s.Resource[i], 0) || s.Resource[i] < 0 || math.IsNaN(s.Control[i]) || math.IsInf(s.Control[i], 0) || s.Control[i] < -1e-14 || math.IsNaN(s.K[i]) || s.K[i] < 0 || s.K[i] > 1+1e-12 {
			return fmt.Errorf("invalid node share at %d", i)
		}
		r += s.Resource[i]
		c += s.Control[i]
	}
	if math.Abs(r-1) > 1e-10 || math.Abs(c-1) > 1e-10 {
		return fmt.Errorf("resource/control totals=%g/%g, require 1/1", r, c)
	}
	if math.IsNaN(s.Alignment) || s.Alignment < 0 || s.Alignment > 1+1e-12 || math.IsNaN(s.Skill) || s.Skill < 0 || s.Skill > 1+1e-12 || math.IsNaN(s.Fear) || math.IsInf(s.Fear, 0) || s.Fear < 0 {
		return fmt.Errorf("invalid dynamic node state")
	}
	return nil
}

type NodeValuation struct {
	// Second index: 0 implementation fails, 1 implementation succeeds.
	// BranchPV is discounted consumption minus the same paused-current baseline;
	// it ALREADY includes the grant and the fiscal opportunity cost of transfers.
	BranchPV   [3][2]float64 `json:"branch_pv"`
	Transfer   [3][2]float64 `json:"branch_transfer"`
	Productive [3][2]bool    `json:"branch_productive"`
}

type NodeInput struct {
	Year          int
	Fund          float64
	Climate       int
	Rotation      int
	NearThreshold bool
	Behind        bool
	E0            [3]float64
	Values        [2]NodeValuation // ordinary and grant-requested physical branches
	Noise         []float64        // externally indexed CRN, one observation per actor
	// Optional nonproportional private cash, indexed by grant, mode, branch,
	// then actor; amounts are money PV relative to the common paused baseline.
	ActorCash [2][3][2][]float64
	// Existing physical compensation credited to each actor is removed before
	// the same aggregate transfer is assigned to the political proposal target.
	ActorTransferRefund [2][3][2][]float64
}

type NodeVote struct {
	Passed   bool    `json:"passed"`
	Invited  []int   `json:"invited"`
	Accepted []int   `json:"accepted"`
	Support  float64 `json:"support"`
}

type NodeChoice struct {
	Passed               bool      `json:"passed"`
	Mode                 int       `json:"mode"`
	Target               int       `json:"compensation_target"`
	Grant                bool      `json:"grant"`
	Compensated          bool      `json:"compensated_donor"`
	Execution            float64   `json:"execution_probability"`
	Support              float64   `json:"support"`
	LeaderUtility        float64   `json:"leader_utility"`
	DelegationFee        float64   `json:"delegation_fee_fund_fraction"`
	Coalition            []int     `json:"coalition"`
	Accepted             []int     `json:"accepted"`
	Utilities            []float64 `json:"utilities"`
	ApproximateInfluence bool      `json:"approximate_influence"`
}

func nodeAnnuity(discount float64, horizon int) float64 {
	if horizon <= 0 {
		return 0
	}
	if discount == 1 {
		return float64(horizon)
	}
	return -math.Expm1(float64(horizon)*math.Log(discount)) / (1 - discount)
}
func nodeMin(a, b float64) float64 {
	if a < b {
		return a
	}
	return b
}
func nodeMax(a, b float64) float64 {
	if a > b {
		return a
	}
	return b
}
func nodeClamp(x, a, b float64) float64 { return nodeMin(nodeMax(x, a), b) }
func nodeRotation(rotation, n int) int {
	if n <= 0 {
		return 0
	}
	rotation %= n
	if rotation < 0 {
		rotation += n
	}
	return rotation
}
func nodeSmall(n int, cfg NodeConfig) bool { return !cfg.ForceApprox && n <= cfg.ExactLimit && n <= 16 }

// Exact backward induction for proposal utilities independent of membership.
// A strictly willing actor endorses only if its vote changes eventual passage.
// Indifferent actors decline. This O(n) algorithm equals the exponential tree.
func SequentialEndorsement(control []float64, proposer int, threshold float64, order []int, utilities []float64, epsilon float64) NodeVote {
	remaining := 0.
	for _, i := range order {
		if utilities[i] > epsilon {
			remaining += control[i]
		}
	}
	v := NodeVote{Support: control[proposer]}
	if v.Support+remaining+nodeSupportEpsilon < threshold {
		return v
	}
	for _, i := range order {
		if utilities[i] <= epsilon {
			continue
		}
		remaining -= control[i]
		if v.Support+remaining+nodeSupportEpsilon < threshold && v.Support+control[i]+remaining+nodeSupportEpsilon >= threshold {
			v.Accepted = append(v.Accepted, i)
			v.Support += control[i]
		}
	}
	v.Passed = v.Support+nodeSupportEpsilon >= threshold
	return v
}

// Feasibility and minimum number of invitees are exact for any actor count.
// With no membership bonuses a minimum cover contains only pivotal, strictly
// willing actors. Sorting is solely numerical; no new political node is made.
func BestCoalition(control []float64, proposer int, threshold float64, utilities []float64, rotation int, epsilon float64) NodeVote {
	if control[proposer]+nodeSupportEpsilon >= threshold {
		return NodeVote{Passed: true, Support: control[proposer]}
	}
	eligible := make([]int, 0, len(control))
	for i := range control {
		if i != proposer && utilities[i] > epsilon && control[i] > 0 {
			eligible = append(eligible, i)
		}
	}
	sort.Slice(eligible, func(i, j int) bool {
		a, b := eligible[i], eligible[j]
		if control[a] != control[b] {
			return control[a] > control[b]
		}
		return a < b
	})
	support, count := control[proposer], 0
	for count < len(eligible) && support+nodeSupportEpsilon < threshold {
		support += control[eligible[count]]
		count++
	}
	if support+nodeSupportEpsilon < threshold {
		return NodeVote{Support: control[proposer]}
	}
	selected := make([]bool, len(control))
	for _, i := range eligible[:count] {
		selected[i] = true
	}
	order := make([]int, 0, count)
	rotation = nodeRotation(rotation, len(control))
	for z := 0; z < len(control); z++ {
		i := (rotation + z) % len(control)
		if selected[i] {
			order = append(order, i)
		}
	}
	v := SequentialEndorsement(control, proposer, threshold, order, utilities, epsilon)
	v.Invited = append([]int(nil), order...)
	return v
}

type nodePermutationKey struct {
	N, Samples int
	Seed       uint64
}

var nodePermutationCache sync.Map

func nodeMix(x uint64) uint64 {
	x += 0x9e3779b97f4a7c15
	x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9
	x = (x ^ (x >> 27)) * 0x94d049bb133111eb
	return x ^ (x >> 31)
}

func nodePermutations(n, samples int, seed uint64) [][]int {
	key := nodePermutationKey{n, samples, seed}
	if z, ok := nodePermutationCache.Load(key); ok {
		return z.([][]int)
	}
	perms := make([][]int, samples)
	for sample := 0; sample < samples; sample++ {
		p := make([]int, n)
		for i := range p {
			p[i] = i
		}
		x := nodeMix(seed ^ uint64(sample)*0xd6e8feb86659fd93)
		for i := n - 1; i > 0; i-- {
			x = nodeMix(x)
			j := int(x % uint64(i+1))
			p[i], p[j] = p[j], p[i]
		}
		perms[sample] = p
	}
	actual, _ := nodePermutationCache.LoadOrStore(key, perms)
	return actual.([][]int)
}

// Exact Shapley-Shubik influence at small nodes; otherwise unbiased common
// permutation estimates. Each permutation has exactly one pivotal actor, so
// the estimate is nonnegative and sums to one. Numerical samples are fixed,
// nested as the budget grows, and independent of all trajectory random draws.
func PivotalWeights(control []float64, leader int, threshold float64, cfg NodeConfig) []float64 {
	n := len(control)
	result := make([]float64, n)
	if n == 1 {
		result[0] = 1
		return result
	}
	if nodeSmall(n, cfg) {
		all := 1 << n
		sum := make([]float64, all)
		value := make([]float64, all)
		for mask := 1; mask < all; mask++ {
			b := bits.TrailingZeros(uint(mask))
			sum[mask] = sum[mask&(mask-1)] + control[b]
			if mask&(1<<leader) != 0 && sum[mask]+nodeSupportEpsilon >= threshold {
				value[mask] = 1
			}
		}
		fac := make([]float64, n+1)
		fac[0] = 1
		for i := 1; i <= n; i++ {
			fac[i] = fac[i-1] * float64(i)
		}
		for i := range control {
			for mask := 0; mask < all; mask++ {
				if mask&(1<<i) != 0 {
					continue
				}
				size := bits.OnesCount(uint(mask))
				result[i] += fac[size] * fac[n-size-1] / fac[n] * (value[mask|(1<<i)] - value[mask])
			}
		}
		return result
	}
	samples := cfg.PivotalSamples
	if samples < 1 {
		samples = 1
	}
	for _, p := range nodePermutations(n, samples, cfg.PivotalSeed) {
		support := 0.
		hasLeader := false
		for _, i := range p {
			support += control[i]
			hasLeader = hasLeader || i == leader
			if hasLeader && support+nodeSupportEpsilon >= threshold {
				result[i]++
				break
			}
		}
	}
	for i := range result {
		result[i] /= float64(samples)
	}
	return result
}

func NodeThreshold(s NodeState, r Rule) float64 {
	if s.Active && r.SE > 0 {
		return r.SE
	}
	return r.S
}

func NodeCanGrant(s NodeState, r Rule, in NodeInput) bool {
	if r.SE <= 0 || s.Active {
		return false
	}
	switch r.Trigger {
	case "near_threshold":
		return in.NearThreshold
	case "behind":
		return in.Behind
	default:
		for _, c := range s.Control {
			if c > s.Control[s.Donor]+nodeSupportEpsilon {
				return false
			}
		}
		return true
	}
}

func NodeControlMove(s NodeState, cfg NodeConfig) float64 {
	if s.Donor == s.Recipient {
		return 0
	}
	return nodeMax(0, nodeMin(cfg.ControlShift*nodeMin(cfg.RealignmentSpeed, 1-s.Alignment), s.Control[s.Donor]-cfg.ControlFloor))
}

func nodeProgressed(s NodeState, cfg NodeConfig) NodeState {
	next := s.Clone()
	move := NodeControlMove(s, cfg)
	next.Control[s.Donor] -= move
	next.Control[s.Recipient] += move
	next.Alignment = nodeMin(1, s.Alignment+cfg.RealignmentSpeed)
	return next
}

func NodeEntrenchment(s NodeState) float64 {
	z := 0.
	for i, c := range s.Control {
		z += c * s.K[i]
	}
	return z
}

func nodeContest(a, b, m float64) float64 {
	if a <= 0 {
		if b <= 0 {
			return .5
		}
		return 0
	}
	if b <= 0 {
		return 1
	}
	// This form avoids overflow for large m and retains tiny actor weights.
	x := m * (math.Log(b) - math.Log(a))
	if x > 700 {
		return 0
	}
	if x < -700 {
		return 1
	}
	return 1 / (1 + math.Exp(x))
}

func NodePurgeProbability(leaderControl, targetControl, targetK, m float64) float64 {
	return nodeContest(leaderControl, targetControl*(1+targetK), m)
}

func nodeOfficeProbabilities(s NodeState, cfg NodeConfig) []float64 {
	n := len(s.Control)
	p := make([]float64, n)
	if n == 1 {
		p[0] = 1
		return p
	}
	other, den := 0., 0.
	for i, c := range s.Control {
		if i == s.Leader {
			continue
		}
		power := c * (1 + s.K[i])
		other += power
		p[i] = math.Pow(power, cfg.ContestM)
		den += p[i]
	}
	incumbent := nodeContest(s.Control[s.Leader]*(1+s.K[s.Leader]), other, cfg.ContestM)
	if den > 0 {
		for i := range p {
			p[i] *= (1 - incumbent) / den
		}
	}
	p[s.Leader] = incumbent
	return p
}

type nodeFeatures struct{ influence, office []float64 }

func nodePoliticalFeatures(s NodeState, r Rule, year int, cfg NodeConfig) nodeFeatures {
	ordinary := PivotalWeights(s.Control, s.Leader, r.S, cfg)
	total := nodeAnnuity(cfg.Discount, cfg.Horizon)
	emergency := 0.
	var current []float64
	if s.Active && r.SE > 0 {
		current = PivotalWeights(s.Control, s.Leader, r.SE, cfg)
		duration := cfg.Horizon
		if s.Expiry >= 0 {
			duration = s.Expiry - year
			if duration < 0 {
				duration = 0
			}
			if duration > cfg.Horizon {
				duration = cfg.Horizon
			}
		}
		emergency = nodeAnnuity(cfg.Discount, duration)
	}
	for i := range ordinary {
		formal := ordinary[i] * total
		if current != nil {
			formal += (current[i] - ordinary[i]) * emergency
		}
		ordinary[i] = cfg.ControlWeight*s.Control[i]*total + (1-cfg.ControlWeight)*formal
	}
	return nodeFeatures{ordinary, nodeOfficeProbabilities(s, cfg)}
}

func nodePoliticalDelta(from, to NodeState, r Rule, year int, cfg NodeConfig) []float64 {
	a, b := nodePoliticalFeatures(from, r, year, cfg), nodePoliticalFeatures(to, r, year, cfg)
	u := make([]float64, len(from.Control))
	for i := range u {
		u[i] = cfg.Influence*(b.influence[i]-a.influence[i]) + cfg.OfficeValue*(b.office[i]-a.office[i])
	}
	return u
}

type nodeProposalFeatures struct {
	before, failed, success nodeFeatures
	move                    float64
	grantIndex              int
}

func nodeProposalStateFeatures(s NodeState, r Rule, in NodeInput, cfg NodeConfig, grant bool) nodeProposalFeatures {
	failed, next := s.Clone(), nodeProgressed(s, cfg)
	if grant {
		failed.Active = true
		next.Active = true
		expiry := -1
		if r.Tau > 0 {
			expiry = in.Year + r.Tau
		}
		failed.Expiry = expiry
		next.Expiry = expiry
	}
	grantIndex := 0
	if grant {
		grantIndex = 1
	}
	return nodeProposalFeatures{nodePoliticalFeatures(s, r, in.Year, cfg), nodePoliticalFeatures(failed, r, in.Year, cfg), nodePoliticalFeatures(next, r, in.Year, cfg), NodeControlMove(s, cfg), grantIndex}
}

func nodeProposalUtilities(s NodeState, in NodeInput, cfg NodeConfig, v NodeValuation, f nodeProposalFeatures, mode, target int, execution float64) []float64 {
	u := make([]float64, len(s.Control))
	success := execution
	if !v.Productive[mode][1] {
		success = 0
	}
	// Physical failed branches may still contain an explicitly reported
	// productive contribution; do not silently discard the caller's flag.
	if v.Productive[mode][0] {
		success += 1 - execution
	}
	cash := cfg.ValuationScale * ((1-execution)*v.BranchPV[mode][0] + execution*v.BranchPV[mode][1]) / in.Fund
	transfer := ((1-execution)*v.Transfer[mode][0] + execution*v.Transfer[mode][1]) / in.Fund
	actorCash := in.ActorCash[f.grantIndex][mode]
	actorRefund := in.ActorTransferRefund[f.grantIndex][mode]
	hasActorCash := actorCash[0] != nil || actorCash[1] != nil
	hasActorRefund := actorRefund[0] != nil || actorRefund[1] != nil
	if hasActorCash && (len(actorCash[0]) != len(u) || len(actorCash[1]) != len(u)) {
		panic("node actor cash dimensions differ")
	}
	if hasActorRefund && (len(actorRefund[0]) != len(u) || len(actorRefund[1]) != len(u)) {
		panic("node actor transfer-refund dimensions differ")
	}
	sigma := cfg.Sigma
	if !cfg.EqualInformation {
		sigma += s.Fear
	}
	block := cfg.BlockSize
	if block < 1 {
		block = len(u)
	}
	for start := 0; start < len(u); start += block {
		end := start + block
		if end > len(u) {
			end = len(u)
		}
		for i := start; i < end; i++ {
			power := (1-success)*f.failed.influence[i] + success*f.success.influence[i] - f.before.influence[i]
			career := (1-success)*f.failed.office[i] + success*f.success.office[i] - f.before.office[i]
			if i == s.Donor && f.move > nodeSupportEpsilon {
				if power < 0 {
					power *= 1 + s.K[i]
				}
				if career < 0 {
					career *= 1 + s.K[i]
				}
			}
			noise := 0.
			if i < len(in.Noise) {
				noise = in.Noise[i]
			}
			privateCash := s.Resource[i] * cash
			if hasActorCash {
				privateCash = cfg.ValuationScale * ((1-execution)*actorCash[0][i] + execution*actorCash[1][i]) / in.Fund
			}
			refund := s.Resource[i] * transfer
			if hasActorRefund {
				refund = ((1-execution)*actorRefund[0][i] + execution*actorRefund[1][i]) / in.Fund
			}
			u[i] = privateCash + s.Resource[i]*sigma*noise - refund + cfg.Influence*power + cfg.OfficeValue*career
			if i == target {
				u[i] += transfer
			}
		}
	}
	return u
}

func NodeUtilities(s NodeState, r Rule, in NodeInput, cfg NodeConfig, mode, target int, grant bool, execution float64) []float64 {
	idx := 0
	if grant {
		idx = 1
	}
	return nodeProposalUtilities(s, in, cfg, in.Values[idx], nodeProposalStateFeatures(s, r, in, cfg, grant), mode, target, execution)
}

func NodeCompensationRequired(controlLoss, k float64, cfg NodeConfig) float64 {
	return (1 + k) * cfg.Influence * cfg.ControlWeight * controlLoss * nodeAnnuity(cfg.Discount, cfg.Horizon)
}

func nodeCompensated(s NodeState, v NodeValuation, mode, target int, fund float64, cfg NodeConfig) bool {
	move := NodeControlMove(s, cfg)
	if move <= nodeSupportEpsilon || mode != 1 || target != s.Donor || v.Transfer[mode][1] <= 0 {
		return false
	}
	return v.Transfer[mode][1]/fund+nodeSupportEpsilon >= NodeCompensationRequired(move, s.K[s.Donor], cfg)
}

func nodeExecution(s NodeState, in NodeInput, cfg NodeConfig, mode int, compensated bool) float64 {
	resistance := 0.
	if NodeControlMove(s, cfg) > nodeSupportEpsilon && !compensated {
		resistance = s.Control[s.Donor] * (1 + s.K[s.Donor])
	}
	return nodeClamp(in.E0[mode]*math.Exp(-cfg.Beta*resistance), 0, 1)
}

// Exact proposal/mode/recipient search conditional on the supplied influence
// values. All compensation recipients and all residual voters are considered.
func ChooseNode(s NodeState, r Rule, in NodeInput, cfg NodeConfig) NodeChoice {
	n := len(s.Control)
	best := NodeChoice{Mode: 3, Target: -1, Utilities: make([]float64, n), ApproximateInfluence: !nodeSmall(n, cfg) && n > 1}
	if in.Fund <= 0 {
		return best
	}
	grants := 1
	if NodeCanGrant(s, r, in) {
		grants = 2
	}
	threshold := NodeThreshold(s, r)
	for grant := 0; grant < grants; grant++ {
		features := nodeProposalStateFeatures(s, r, in, cfg, grant == 1)
		v := in.Values[grant]
		for mode := 0; mode < 3; mode++ {
			if mode == 1 && !cfg.CompensationEnabled {
				continue
			}
			execution := nodeExecution(s, in, cfg, mode, false)
			base := nodeProposalUtilities(s, in, cfg, v, features, mode, -1, execution)
			transfer := ((1-execution)*v.Transfer[mode][0] + execution*v.Transfer[mode][1]) / in.Fund
			possible := s.Control[s.Leader]
			for i, u := range base {
				if i != s.Leader && u > cfg.TieEpsilon {
					possible += s.Control[i]
				}
			}
			last := 1
			if mode == 1 {
				last = n
			}
			for q := 0; q < last; q++ {
				target := -1
				if mode == 1 {
					target = q
				}
				compensated := nodeCompensated(s, v, mode, target, in.Fund, cfg)
				current, currentExecution, currentTransfer, currentPossible := base, execution, transfer, possible
				if compensated {
					currentExecution = nodeExecution(s, in, cfg, mode, true)
					current = nodeProposalUtilities(s, in, cfg, v, features, mode, -1, currentExecution)
					currentTransfer = ((1-currentExecution)*v.Transfer[mode][0] + currentExecution*v.Transfer[mode][1]) / in.Fund
					currentPossible = s.Control[s.Leader]
					for i, u := range current {
						if i != s.Leader && u > cfg.TieEpsilon {
							currentPossible += s.Control[i]
						}
					}
				}
				leaderUtility := current[s.Leader]
				if target == s.Leader {
					leaderUtility += currentTransfer
				}
				if leaderUtility <= best.LeaderUtility+cfg.TieEpsilon {
					continue
				}
				if target >= 0 && target != s.Leader && current[target] <= cfg.TieEpsilon && current[target]+currentTransfer > cfg.TieEpsilon {
					currentPossible += s.Control[target]
				}
				if currentPossible+nodeSupportEpsilon < threshold {
					continue
				}
				u := append([]float64(nil), current...)
				if target >= 0 {
					u[target] += currentTransfer
				}
				vote := BestCoalition(s.Control, s.Leader, threshold, u, in.Rotation, cfg.TieEpsilon)
				if !vote.Passed {
					continue
				}
				best = NodeChoice{Passed: true, Mode: mode, Target: target, Grant: grant == 1, Compensated: compensated,
					Execution: currentExecution, Support: vote.Support, LeaderUtility: leaderUtility, Coalition: vote.Invited, Accepted: vote.Accepted, Utilities: u,
					ApproximateInfluence: !nodeSmall(n, cfg) && n > 1}
				if grant == 1 {
					best.DelegationFee = cfg.DelegationCost
				}
			}
		}
	}
	return best
}

func ApplyNodeProject(s *NodeState, r Rule, choice NodeChoice, productive bool, year int, cfg NodeConfig) {
	if !choice.Passed {
		return
	}
	if choice.Grant {
		s.Active = true
		s.Expiry = -1
		if r.Tau > 0 {
			s.Expiry = year + r.Tau
		}
	}
	if productive {
		move := NodeControlMove(*s, cfg)
		s.Control[s.Donor] -= move
		s.Control[s.Recipient] += move
		s.Alignment = nodeMin(1, s.Alignment+cfg.RealignmentSpeed)
	}
}

func ChangeNodeCourse(s *NodeState, donor, recipient int, courseID uint64) {
	s.Donor = donor
	s.Recipient = recipient
	s.CurrentCourse = courseID
	s.Alignment = 0
	s.Age = 0
	s.Turns++
}

func FinishNodeYear(s *NodeState, cfg NodeConfig) {
	s.Age++
	for i := range s.K {
		s.K[i] = (1-cfg.Delta)*s.K[i] + cfg.Delta*s.Control[i]
	}
	s.Skill += (1 - s.Skill) * cfg.CompetenceRecovery
	s.Fear *= 1 - cfg.FearDecay
}

type NodePowerInput struct {
	Year              int
	Rotation          int
	Fund              float64 // absolute annual project fund, same money unit as forecast
	FundFraction      float64 // fund / pre-power output
	AvailableFraction float64 // current consumption / pre-power output
	PurgeDraw         func(target int) float64
	ExpiryDraw        float64
	CoupDraw          float64
	// Discounted conditional future consumption, excluding this year's cost.
	// It may use the complete candidate political state; no hidden state cache.
	CashForecast func(state NodeState) float64
	// Optional nonproportional current GDP incidence and national future cash.
	// Nil retains the within-country proportional-resource closure.
	CostShares         []float64
	CashForecastActors func(state NodeState) []float64
}

func nodePowerCostShares(s NodeState, in NodePowerInput) []float64 {
	if in.CostShares == nil {
		return s.Resource
	}
	if len(in.CostShares) != len(s.Resource) {
		panic("node power cost-share dimensions differ")
	}
	return in.CostShares
}

type NodePowerLog struct {
	PurgeTarget         int     `json:"purge_target"`
	PurgeSuccess        bool    `json:"purge_success"`
	PurgeProbability    float64 `json:"purge_probability"`
	Coup                bool    `json:"coup"`
	CoupProbability     float64 `json:"coup_probability"`
	CoupCoalition       []int   `json:"coup_coalition"`
	Vote                bool    `json:"vote"`
	VoteSupport         float64 `json:"vote_support"`
	Resisted            bool    `json:"resisted"`
	Captured            bool    `json:"captured_this_step"`
	Replaced            bool    `json:"leader_replaced"`
	Cost                float64 `json:"power_output_fraction"`
	CandidatesEvaluated int     `json:"candidates_evaluated"`
	Approximate         bool    `json:"approximate_power_search"`
}

func nodeRestore(s *NodeState) { s.Active = false; s.Captured = false; s.Expiry = -1 }
func nodeReplace(s *NodeState, next int, cfg NodeConfig) {
	s.K[s.Leader] = 0
	s.K[next] = 0
	s.Leader = next
	nodeRestore(s)
	if !cfg.EqualInformation {
		s.Fear *= .5
	}
}
func nodeRedistribute(s *NodeState, from, to int, part float64, cfg NodeConfig) {
	if from == to {
		return
	}
	move := nodeMax(0, nodeMin(s.Control[from]-cfg.ControlFloor, part*s.Control[from]))
	s.Control[from] -= move
	s.Control[to] += move
	s.K[from] = 0
}
func nodePurgeBranch(s *NodeState, target int, success bool, cfg NodeConfig) {
	old := s.Leader
	if success {
		nodeRedistribute(s, target, old, cfg.PurgeTransfer, cfg)
		s.Skill *= 1 - cfg.Xi
		s.Fear += cfg.FearIncrement
	} else {
		nodeRedistribute(s, old, target, cfg.PurgeTransfer, cfg)
		nodeReplace(s, target, cfg)
	}
}

func nodeDeltaFromFeatures(base nodeFeatures, to NodeState, r Rule, year int, cfg NodeConfig) []float64 {
	b := nodePoliticalFeatures(to, r, year, cfg)
	u := make([]float64, len(to.Control))
	for i := range u {
		u[i] = cfg.Influence*(b.influence[i]-base.influence[i]) + cfg.OfficeValue*(b.office[i]-base.office[i])
	}
	return u
}

// For large nodes, office and purge candidates are a deterministic stratified
// search over the SAME node. The economic coverage cutoff only stratifies this
// search. Residual actors retain every vote, cash claim, utility and eligibility;
// a rotating sample visits tail identities instead of appointing a tail leader.
// The full action set is retained for small nodes or ActionCandidates <= 0.
func nodeActionCandidates(s NodeState, cfg NodeConfig, rotation int) []int {
	n := len(s.Control)
	if n <= 1 {
		return nil
	}
	rotation = nodeRotation(rotation, n)
	limit := cfg.ActionCandidates
	if nodeSmall(n, cfg) || limit <= 0 || limit >= n-1 {
		out := make([]int, 0, n-1)
		for z := 0; z < n; z++ {
			i := (rotation + z) % n
			if i != s.Leader {
				out = append(out, i)
			}
		}
		return out
	}
	selected := make([]bool, n)
	count := 0
	add := func(i int) {
		if i >= 0 && i < n && i != s.Leader && !selected[i] && count < limit {
			selected[i] = true
			count++
		}
	}
	// The public donor/recipient are direct targets of the current proposal.
	if limit >= 4 {
		add(s.Donor)
		add(s.Recipient)
	}
	strongest := -1
	power := -1.
	for i, c := range s.Control {
		if i != s.Leader && c*(1+s.K[i]) > power+nodeSupportEpsilon {
			strongest = i
			power = c * (1 + s.K[i])
		}
	}
	if limit >= 2 {
		add(strongest)
	}
	rank := make([]int, n)
	for i := range rank {
		rank[i] = i
	}
	sort.Slice(rank, func(i, j int) bool {
		a, b := rank[i], rank[j]
		if s.Resource[a] != s.Resource[b] {
			return s.Resource[a] > s.Resource[b]
		}
		return a < b
	})
	cut := 0
	mass := 0.
	coverage := nodeClamp(cfg.ExplicitCoverage, 0, 1)
	// The data archive reports the minimum prefix strictly above the stated
	// resource fraction, so an exact equality includes the next actor as well.
	for cut < n && mass <= coverage+nodeSupportEpsilon {
		mass += s.Resource[rank[cut]]
		cut++
	}
	if cut == 0 {
		cut = 1
	}
	head, tail := rank[:cut], rank[cut:]
	// Alternate strata, with deterministic rotations independent of mode or
	// political history. Every rank can enter the candidate set as rotation runs.
	for z := 0; count < limit && z < 2*n; z++ {
		pool := head
		if z%2 == 1 && len(tail) > 0 {
			pool = tail
		}
		add(pool[(rotation+z/2)%len(pool)])
	}
	for z := 0; count < limit && z < n; z++ {
		add((rotation + z) % n)
	}
	out := make([]int, 0, count)
	for z := 0; z < n; z++ {
		i := (rotation + z) % n
		if selected[i] {
			out = append(out, i)
		}
	}
	return out
}

func nodeChoosePurge(s NodeState, r Rule, in NodePowerInput, cfg NodeConfig, log *NodePowerLog) int {
	if !r.Purge || !cfg.PurgesEnabled || cfg.Chi > in.AvailableFraction+nodeSupportEpsilon || in.Fund <= 0 || in.FundFraction <= 0 {
		return -1
	}
	baseCash := 0.
	if in.CashForecast != nil {
		baseCash = in.CashForecast(s)
	}
	var baseActorCash []float64
	if in.CashForecastActors != nil {
		baseActorCash = in.CashForecastActors(s)
		if len(baseActorCash) != len(s.Resource) {
			panic("node power actor forecast dimensions differ")
		}
	}
	costShares := nodePowerCostShares(s, in)
	base := nodePoliticalFeatures(s, r, in.Year, cfg)
	best := cfg.TieEpsilon
	chosen := -1
	for _, target := range nodeActionCandidates(s, cfg, in.Rotation) {
		log.CandidatesEvaluated++
		yes, no := s.Clone(), s.Clone()
		nodePurgeBranch(&yes, target, true, cfg)
		nodePurgeBranch(&no, target, false, cfg)
		cy, cn := baseCash, baseCash
		if in.CashForecast != nil {
			cy = in.CashForecast(yes)
			cn = in.CashForecast(no)
		}
		uy := nodeDeltaFromFeatures(base, yes, r, in.Year, cfg)
		un := nodeDeltaFromFeatures(base, no, r, in.Year, cfg)
		p := NodePurgeProbability(s.Control[s.Leader], s.Control[target], s.K[target], cfg.ContestM)
		leader := s.Leader
		cashYes := s.Resource[leader] * cfg.ValuationScale * (cy - baseCash) / in.Fund
		cashNo := s.Resource[leader] * cfg.ValuationScale * (cn - baseCash) / in.Fund
		if in.CashForecastActors != nil {
			yv, nv := in.CashForecastActors(yes), in.CashForecastActors(no)
			if len(yv) != len(s.Resource) || len(nv) != len(s.Resource) {
				panic("node power actor forecast dimensions differ")
			}
			cashYes = cfg.ValuationScale * (yv[leader] - baseActorCash[leader]) / in.Fund
			cashNo = cfg.ValuationScale * (nv[leader] - baseActorCash[leader]) / in.Fund
		}
		expected := p*(uy[leader]+cashYes) +
			(1-p)*(un[leader]+cashNo) - costShares[leader]*cfg.Chi/in.FundFraction
		if expected > best {
			best = expected
			chosen = target
		}
	}
	return chosen
}

func nodeStrongestOther(s NodeState, rotation int) int {
	n := len(s.Control)
	rotation = nodeRotation(rotation, n)
	winner := -1
	best := -1.
	for z := 0; z < n; z++ {
		i := (rotation + z) % n
		if i == s.Leader {
			continue
		}
		power := s.Control[i] * (1 + s.K[i])
		if power > best+nodeSupportEpsilon {
			best = power
			winner = i
		}
	}
	return winner
}

func nodeExpire(s *NodeState, r Rule, in NodePowerInput, cfg NodeConfig, log *NodePowerLog) {
	if !s.Active || s.Captured || s.Expiry < 0 || in.Year+1 < s.Expiry {
		return
	}
	ordinary := s.Clone()
	nodeRestore(&ordinary)
	if cfg.AutomaticReturn {
		*s = ordinary
		return
	}
	challenger := nodeStrongestOther(*s, in.Rotation)
	if challenger < 0 {
		*s = ordinary
		return
	}
	yes, no := s.Clone(), ordinary.Clone()
	yes.Captured = true
	yes.CaptureEver = true
	yes.Expiry = -1
	old := s.Leader
	nodeRedistribute(&no, old, challenger, cfg.PurgeTransfer, cfg)
	nodeReplace(&no, challenger, cfg)
	base := nodePoliticalFeatures(ordinary, r, in.Year+1, cfg)
	uy, un := nodeDeltaFromFeatures(base, yes, r, in.Year+1, cfg), nodeDeltaFromFeatures(base, no, r, in.Year+1, cfg)
	opposition := 0.
	for i, c := range s.Control {
		if i != old {
			opposition += c * (1 + s.K[i])
		}
	}
	p := nodeContest(s.Control[old]*(1+s.K[old]), opposition, cfg.ContestM)
	gain := p*uy[old] + (1-p)*un[old] - nodePowerCostShares(*s, in)[old]*cfg.ResistanceCost/in.FundFraction
	if gain <= cfg.TieEpsilon || cfg.ResistanceCost > in.AvailableFraction-log.Cost+nodeSupportEpsilon {
		*s = ordinary
		return
	}
	log.Cost += cfg.ResistanceCost
	log.Resisted = true
	if in.ExpiryDraw < p {
		*s = yes
		log.Captured = true
	} else {
		*s = no
	}
}

func nodeLegalChallenge(s *NodeState, r Rule, in NodePowerInput, cfg NodeConfig, election bool, log *NodePowerLog) bool {
	required := r.R
	if election {
		required = .51
	}
	if required <= 0 {
		return false
	}
	base := nodePoliticalFeatures(*s, r, in.Year+1, cfg)
	for _, candidate := range nodeActionCandidates(*s, cfg, in.Rotation) {
		log.CandidatesEvaluated++
		next := s.Clone()
		nodeReplace(&next, candidate, cfg)
		u := nodeDeltaFromFeatures(base, next, r, in.Year+1, cfg)
		if u[candidate] <= cfg.TieEpsilon {
			continue
		}
		// Absolute opposition recall: the outgoing incumbent cannot lend its own
		// votes to the removal coalition. Denominator remains the full unit mass.
		u[s.Leader] = math.Inf(-1)
		vote := BestCoalition(s.Control, candidate, required, u, in.Rotation, cfg.TieEpsilon)
		if vote.Passed {
			log.Vote = true
			log.VoteSupport = vote.Support
			*s = next
			return true
		}
	}
	return false
}

type nodeCoupChoice struct {
	coalition            []int
	probability, utility float64
}

func nodeCoupUtility(uy, un []float64, resource []float64, p, cost float64, i int) float64 {
	return p*uy[i] + (1-p)*un[i] - resource[i]*cost
}

func nodeExactCoup(s NodeState, candidate int, uy, un []float64, in NodePowerInput, cfg NodeConfig) nodeCoupChoice {
	n := len(s.Control)
	old := s.Leader
	best := nodeCoupChoice{utility: cfg.TieEpsilon}
	cost := cfg.ResistanceCost / in.FundFraction
	costShares := nodePowerCostShares(s, in)
	for mask := 0; mask < (1 << n); mask++ {
		if mask&(1<<candidate) == 0 || mask&(1<<old) != 0 {
			continue
		}
		support := 0.
		for i, c := range s.Control {
			if mask&(1<<i) != 0 {
				support += c * (1 + s.K[i])
			}
		}
		p := nodeContest(support, s.Control[old]*(1+s.K[old]), cfg.ContestM)
		uc := nodeCoupUtility(uy, un, costShares, p, cost, candidate)
		if uc <= best.utility {
			continue
		}
		willing := true
		for i := range s.Control {
			if mask&(1<<i) != 0 && nodeCoupUtility(uy, un, costShares, p, cost, i) <= cfg.TieEpsilon {
				willing = false
				break
			}
		}
		if willing {
			coalition := make([]int, 0, n-1)
			for i := range s.Control {
				if mask&(1<<i) != 0 {
					coalition = append(coalition, i)
				}
			}
			best = nodeCoupChoice{coalition, p, uc}
		}
	}
	return best
}

// All individual utilities are affine in the coup's success probability. Start
// from full participation and grid-selected willingness sets, then prune actors
// unwilling at the implied probability until a feasible coalition remains.
// If every actor's utility increases with probability, full-set pruning obtains
// the maximal feasible coalition. Mixed slopes make this an explicit heuristic;
// no objective is called globally optimal for such large-node power actions.
func nodeApproxCoup(s NodeState, candidate int, uy, un []float64, in NodePowerInput, cfg NodeConfig) nodeCoupChoice {
	n := len(s.Control)
	old := s.Leader
	best := nodeCoupChoice{utility: cfg.TieEpsilon}
	cost := cfg.ResistanceCost / in.FundFraction
	costShares := nodePowerCostShares(s, in)
	grid := cfg.CoupGridPoints
	if grid < 2 {
		grid = 2
	}
	for start := -1; start < grid; start++ {
		present := make([]bool, n)
		for i := range present {
			present[i] = i != old && (start < 0 || i == candidate || nodeCoupUtility(uy, un, costShares, float64(start)/float64(grid-1), cost, i) > cfg.TieEpsilon)
		}
		for iteration := 0; iteration <= n; iteration++ {
			support := 0.
			for i, c := range s.Control {
				if present[i] {
					support += c * (1 + s.K[i])
				}
			}
			p := nodeContest(support, s.Control[old]*(1+s.K[old]), cfg.ContestM)
			uc := nodeCoupUtility(uy, un, costShares, p, cost, candidate)
			if !present[candidate] || uc <= cfg.TieEpsilon {
				break
			}
			removed := false
			for i := range present {
				if present[i] && nodeCoupUtility(uy, un, costShares, p, cost, i) <= cfg.TieEpsilon {
					present[i] = false
					removed = true
				}
			}
			if removed {
				continue
			}
			if uc > best.utility {
				coalition := make([]int, 0, n-1)
				for i, yes := range present {
					if yes {
						coalition = append(coalition, i)
					}
				}
				best = nodeCoupChoice{coalition, p, uc}
			}
			break
		}
	}
	return best
}

func nodeCoupChallenge(s *NodeState, r Rule, in NodePowerInput, cfg NodeConfig, log *NodePowerLog) bool {
	if cfg.ResistanceCost > in.AvailableFraction-log.Cost+nodeSupportEpsilon {
		return false
	}
	base := nodePoliticalFeatures(*s, r, in.Year+1, cfg)
	for _, candidate := range nodeActionCandidates(*s, cfg, in.Rotation) {
		log.CandidatesEvaluated++
		yes, no := s.Clone(), s.Clone()
		old := s.Leader
		nodeRedistribute(&yes, old, candidate, cfg.PurgeTransfer, cfg)
		nodeReplace(&yes, candidate, cfg)
		nodeRedistribute(&no, candidate, old, cfg.PurgeTransfer, cfg)
		uy, un := nodeDeltaFromFeatures(base, yes, r, in.Year+1, cfg), nodeDeltaFromFeatures(base, no, r, in.Year+1, cfg)
		var choice nodeCoupChoice
		if nodeSmall(len(s.Control), cfg) {
			choice = nodeExactCoup(*s, candidate, uy, un, in, cfg)
		} else {
			choice = nodeApproxCoup(*s, candidate, uy, un, in, cfg)
		}
		if len(choice.coalition) > 0 {
			log.Coup = true
			log.CoupProbability = choice.probability
			log.CoupCoalition = choice.coalition
			log.Cost += cfg.ResistanceCost
			if in.CoupDraw < choice.probability {
				*s = yes
				return true
			}
			*s = no
			return false
		}
	}
	return false
}

// Power follows the realized physical step, so its destruction is charged once
// to this year's output/consumption by the caller. At most one replacement is
// realized: purge, expiry/retention, then a legal challenge or a costly coup.
// FinishNodeYear is separate and must be called once after this stage.
func NodePowerStep(s *NodeState, r Rule, in NodePowerInput, cfg NodeConfig) NodePowerLog {
	log := NodePowerLog{PurgeTarget: -1, Approximate: !nodeSmall(len(s.Control), cfg) && len(s.Control) > 1}
	if len(s.Control) <= 1 {
		// With one actor both thresholds already pass and emergency authority
		// conveys no extra influence. End a finite term without inventing an
		// opponent or charging a fictitious retention contest.
		if s.Active && !s.Captured && s.Expiry >= 0 && in.Year+1 >= s.Expiry {
			nodeRestore(s)
		}
		return log
	}
	if in.FundFraction <= 0 {
		return log
	}
	old := s.Leader
	target := nodeChoosePurge(*s, r, in, cfg, &log)
	if target >= 0 {
		p := NodePurgeProbability(s.Control[s.Leader], s.Control[target], s.K[target], cfg.ContestM)
		draw := .5
		if in.PurgeDraw != nil {
			draw = in.PurgeDraw(target)
		}
		success := draw < p
		nodePurgeBranch(s, target, success, cfg)
		log.PurgeTarget = target
		log.PurgeSuccess = success
		log.PurgeProbability = p
		log.Cost += cfg.Chi
	}
	if s.Leader == old {
		nodeExpire(s, r, in, cfg, &log)
	}
	if s.Leader == old {
		election := cfg.ElectionsEnabled && r.TE > 0 && (in.Year+1)%r.TE == 0
		if !nodeLegalChallenge(s, r, in, cfg, election, &log) {
			nodeCoupChallenge(s, r, in, cfg, &log)
		}
	}
	log.Replaced = s.Leader != old
	return log
}
