package main

// Physical councils are explicit nodes. All original asset holders remain at
// the leaves. Computation blocks never enter this structure.
import (
	"fmt"
	"math"
	"sort"
)

type Leaf struct {
	ID       uint64
	Weight   float64
	Interest int
}
type Council struct {
	ID       uint64
	Level    int
	Mass     float64
	Leaves   []Leaf
	Children []*Council
	State    NodeState
	// Exact resource exposure over the eight circular synthetic interest types.
	// Averaging category labels would destroy the circular geometry (0 and 7
	// are neighbors, rather than a constituency with the arithmetic mean 3.5).
	Interest [][8]float64
	Rule     Rule
	Cache    map[uint64]*CouncilResponse
}
type CouncilResponse struct {
	Choice         NodeChoice
	Children       []*CouncilResponse
	Expected       float64
	ExpectedChild  float64
	Incoming       float64
	Overhead       float64
	Transfer       float64
	GrantFee       float64
	TransferAmount [2]float64
	Trades         []TreeTrade
}
type CouncilTransfer struct {
	ParentID       uint64  `json:"parent_id"`
	RecipientID    uint64  `json:"recipient_id"`
	Target         int     `json:"target"`
	ParentExecuted bool    `json:"parent_executed"`
	ChildActivated bool    `json:"child_activated"`
	ForecastAmount float64 `json:"forecast_amount"`
	SettledAmount  float64 `json:"settled_amount"`
	Settled        bool    `json:"settled"`
}
type TreeTrade struct {
	ParentID                uint64  `json:"parent_id"`
	Payer                   int     `json:"payer"`
	Recipient               int     `json:"recipient"`
	PayerID                 uint64  `json:"payer_id"`
	RecipientID             uint64  `json:"recipient_id"`
	Amount                  float64 `json:"amount"`
	PayerGain               float64 `json:"payer_gain"`
	RecipientGain           float64 `json:"recipient_gain"`
	ParentGain              float64 `json:"parent_gain"`
	SharedCashGain          float64 `json:"shared_cash_gain"`
	PayerIncomingBefore     float64 `json:"payer_incoming_before"`
	RecipientIncomingBefore float64 `json:"recipient_incoming_before"`
	PayerIncomingAfter      float64 `json:"payer_incoming_after"`
	RecipientIncomingAfter  float64 `json:"recipient_incoming_after"`
}
type CouncilProjectCommit struct {
	Node                                          *Council `json:"-"`
	Donor, Recipient                              int
	DonorBefore, RecipientBefore, AlignmentBefore float64
}

type TreeEnvironment struct {
	Year        int
	Seed        uint64
	Path        int
	CountryID   uint64
	Depth       int
	CostLayers  int
	Fund        float64
	Output      float64
	Near        bool
	Behind      bool
	Climate     int
	Correlation float64
	Values      [2]PhysicalValues
	// Optional nonlinear current physical branch oracle. Its delivery argument
	// multiplies the caller's ordinary postdecision physical alignment. It is
	// evaluated for each node's conditional child delivery, not globally cached.
	DeliveredValues func(grant bool, delivery float64) PhysicalValues
	// More explicit small-tree audit interface: the caller may install the
	// node's own alignment/competence in its frozen physical snapshot.
	DeliveredNodeValues func(node *Council, grant bool, delivery float64) PhysicalValues
	Config              NodeConfig
	CostPerStage        bool
	// Optional one-deal control at the country root only. PrivateBudget is an
	// explicitly reserved current-consumption proxy, not a new fund or loan.
	PrivateBudget float64
	DealFraction  float64
	MaxDeals      int
}
type TreeRealization struct {
	Delivery         float64
	Expected         float64
	OverheadRate     float64
	CompensationRate float64
	GrantRate        float64
	RootPassed       bool
	RootExecuted     bool
	Mode             int
	LevelNumerator   []float64
	LevelMass        []float64
	// Local counterfactual diagnostics exclude ancestor denial. They never
	// mutate a denied node and are not the definition of actual delivery.
	IsolatedLevelNumerator    []float64
	IsolatedLevelMass         []float64
	IsolatedGateNumerator     []float64
	ParentEnabledMass         []float64
	ConditionalLevelNumerator []float64
	PowerCost                 float64
	Capture                   int
	Emergency                 int
	Turnover                  int
	MaxMassError              float64
	TransferLedger            []CouncilTransfer
	TransferForecastTotal     float64
	TransferSettledTotal      float64
	TransferForecastError     float64
	TransfersReconciled       bool
	TradeLedger               []TreeTrade
	TradeCount                int
	TradeDebit                float64
	TradeCredit               float64
	TradeNet                  float64
	ProjectCommits            []CouncilProjectCommit `json:"-"`
	ProjectFundingReconciled  bool
	UnfundedProjectCommits    int
}

func stableHash(s string) uint64 {
	h := uint64(1469598103934665603)
	for i := 0; i < len(s); i++ {
		h ^= uint64(s[i])
		h *= 1099511628211
	}
	return h
}

// Addressed random numbers are independent of thread and proposal order.
func eventUniform(seed uint64, path, year int, id uint64, event uint64) float64 {
	x := nodeMix(seed ^ nodeMix(uint64(path)+0x1234) ^ nodeMix(uint64(year)+0x5678) ^ nodeMix(id) ^ nodeMix(event+0x9abc))
	return float64(x>>11) * (1.0 / 9007199254740992.0)
}
func eventNormal(seed uint64, path, year int, id, event uint64) float64 {
	a := eventUniform(seed, path, year, id, event*2)
	b := eventUniform(seed, path, year, id, event*2+1)
	return math.Sqrt(-2*math.Log(math.Max(a, 1e-16))) * math.Cos(2*math.Pi*b)
}
func weightedIndex(weights []float64, u float64) int {
	s := 0.
	for i, x := range weights {
		s += x
		if u < s {
			return i
		}
	}
	return len(weights) - 1
}
func normalizeWeights(x []float64) []float64 {
	out := append([]float64(nil), x...)
	s := 0.
	for _, v := range out {
		s += v
	}
	for i := range out {
		out[i] /= s
	}
	return out
}

// Grouping changes real political councils; immutable leaf identities and
// resources never change. Persistent interests are synthetic, not Forbes data.
func BuildCouncil(leaves []Leaf, depth, width int, grouping string, rules []Rule, seed uint64, path int, equalVotes bool, leaderMode string) (*Council, error) {
	if depth < 1 || depth > 4 || width < 2 || len(leaves) == 0 || len(rules) != depth {
		return nil, fmt.Errorf("invalid physical tree specification")
	}
	if grouping != "interest" && grouping != "random" && grouping != "mixed" {
		return nil, fmt.Errorf("unknown physical grouping %q", grouping)
	}
	seen := make(map[uint64]bool, len(leaves))
	for _, leaf := range leaves {
		if leaf.Weight <= 0 || math.IsNaN(leaf.Weight) || math.IsInf(leaf.Weight, 0) || leaf.Interest < 0 || leaf.Interest >= 8 || seen[leaf.ID] {
			return nil, fmt.Errorf("invalid or duplicate terminal actor")
		}
		seen[leaf.ID] = true
	}
	return buildCouncil(leaves, depth, width, grouping, rules, 0, seed, path, equalVotes, leaderMode)
}

func councilRandomLess(a, b Leaf) bool {
	ha, hb := nodeMix(a.ID^0x52737472756374), nodeMix(b.ID^0x52737472756374)
	if ha != hb {
		return ha < hb
	}
	return a.ID < b.ID
}
func councilInterestLess(a, b Leaf) bool {
	if a.Interest != b.Interest {
		return a.Interest < b.Interest
	}
	return councilRandomLess(a, b)
}

// Every grouping has the same number of real councils and terminal assets.
// "mixed" explicitly splits the identities in half: the first half of a fixed
// random ordering is clustered by interest; the other half is assigned at
// random. For an odd number the clustered half has one additional actor.
func councilGroups(leaves []Leaf, width int, grouping string) [][]Leaf {
	k := width
	if k > len(leaves) {
		k = len(leaves)
	}
	groups := make([][]Leaf, k)
	ordered := append([]Leaf(nil), leaves...)
	if grouping == "mixed" {
		sort.Slice(ordered, func(i, j int) bool { return councilRandomLess(ordered[i], ordered[j]) })
		split := (len(ordered) + 1) / 2
		clustered := append([]Leaf(nil), ordered[:split]...)
		random := ordered[split:]
		sort.Slice(clustered, func(i, j int) bool { return councilInterestLess(clustered[i], clustered[j]) })
		for i, leaf := range clustered {
			g := i * k / len(clustered)
			groups[g] = append(groups[g], leaf)
		}
		for i, leaf := range random {
			g := i % k
			groups[g] = append(groups[g], leaf)
		}
		// When there are fewer actors than twice the width, the two halves could
		// otherwise leave a group empty. Move a single actor from the fullest group.
		for g := range groups {
			if len(groups[g]) != 0 {
				continue
			}
			donor := 0
			for j := range groups {
				if len(groups[j]) > len(groups[donor]) {
					donor = j
				}
			}
			last := len(groups[donor]) - 1
			groups[g] = append(groups[g], groups[donor][last])
			groups[donor] = groups[donor][:last]
		}
		return groups
	}
	sort.Slice(ordered, func(i, j int) bool {
		if grouping == "interest" {
			return councilInterestLess(ordered[i], ordered[j])
		}
		return councilRandomLess(ordered[i], ordered[j])
	})
	for g := 0; g < k; g++ {
		lo, hi := g*len(ordered)/k, (g+1)*len(ordered)/k
		groups[g] = append(groups[g], ordered[lo:hi]...)
	}
	return groups
}

func buildCouncil(leaves []Leaf, remaining, width int, grouping string, rules []Rule, level int, seed uint64, path int, equalVotes bool, leaderMode string) (*Council, error) {
	ls := append([]Leaf(nil), leaves...)
	mass := 0.
	ids := make([]uint64, len(ls))
	for i, l := range ls {
		mass += l.Weight
		ids[i] = l.ID
	}
	sort.Slice(ids, func(i, j int) bool { return ids[i] < ids[j] })
	id := uint64(0x436f756e63696c)
	for _, v := range ids {
		id = nodeMix(id ^ v)
	}
	id = nodeMix(id ^ uint64(level))
	n := &Council{ID: id, Level: level, Mass: mass, Leaves: ls, Rule: rules[level], Cache: map[uint64]*CouncilResponse{}}
	resources := []float64{}
	actorIDs := []uint64{}
	interests := [][8]float64{}
	if remaining > 1 {
		// A unary council remains a real, declared physical approval stage. The
		// requested depth is never shortened because a branch contains one asset.
		for _, group := range councilGroups(ls, width, grouping) {
			child, err := buildCouncil(group, remaining-1, width, grouping, rules, level+1, seed, path, equalVotes, leaderMode)
			if err != nil {
				return nil, err
			}
			n.Children = append(n.Children, child)
			resources = append(resources, child.Mass/mass)
			actorIDs = append(actorIDs, child.ID)
			var exposure [8]float64
			for _, l := range child.Leaves {
				exposure[l.Interest] += l.Weight / child.Mass
			}
			interests = append(interests, exposure)
		}
	} else {
		for _, l := range ls {
			resources = append(resources, l.Weight/mass)
			actorIDs = append(actorIDs, l.ID)
			var exposure [8]float64
			exposure[l.Interest] = 1
			interests = append(interests, exposure)
		}
	}
	resources = normalizeWeights(resources)
	control := append([]float64(nil), resources...)
	if equalVotes {
		for i := range control {
			control[i] = 1 / float64(len(control))
		}
	}
	leader := weightedIndex(control, eventUniform(seed, path, 0, id, 701))
	if leaderMode == "largest" {
		leader = 0
		for i := range resources {
			if resources[i] > resources[leader] {
				leader = i
			}
		}
	}
	state, err := NewNodeState(resources, control, leader)
	if err != nil {
		return nil, err
	}
	state.ActorIDs = actorIDs
	n.State = state
	n.Interest = interests
	setCouncilLocalCourse(n, 0, false)
	return n, nil
}
func setCouncilLocalCourse(n *Council, course uint64, turn bool) {
	donor, recipient := 0, 0
	low, high := math.Inf(1), math.Inf(-1)
	gains := make([]float64, len(n.Interest))
	tie := func(i int, role uint64) uint64 {
		id := uint64(i)
		if i < len(n.State.ActorIDs) {
			id = n.State.ActorIDs[i]
		}
		return nodeMix(id ^ nodeMix(course+0x436f75727365) ^ role)
	}
	// This finite project still has one donor and one recipient. Equal exposure
	// is resolved by stable identity and course, never wealth rank/array order.
	// The public rule is shared by every political regime in a paired scenario.
	for i, exposure := range n.Interest {
		gain := 0.
		for category, weight := range exposure {
			gain += weight * math.Cos((float64(category)-float64(course%8))*math.Pi/4)
		}
		gains[i] = gain
		if gain < low-nodeSupportEpsilon || (math.Abs(gain-low) <= nodeSupportEpsilon && tie(i, 0x446f6e6f72) < tie(donor, 0x446f6e6f72)) {
			low = gain
			donor = i
		}
	}
	for i, gain := range gains {
		if i == donor && len(gains) > 1 {
			continue
		}
		if gain > high+nodeSupportEpsilon || (math.Abs(gain-high) <= nodeSupportEpsilon && tie(i, 0x5265636970) < tie(recipient, 0x5265636970)) {
			high = gain
			recipient = i
		}
	}
	if turn {
		ChangeNodeCourse(&n.State, donor, recipient, course)
	} else {
		n.State.Donor = donor
		n.State.Recipient = recipient
		n.State.CurrentCourse = course
		n.State.Alignment = 0
		n.State.Age = 0
	}
}
func setCouncilCourse(n *Council, course uint64) {
	setCouncilLocalCourse(n, course, true)
	for _, c := range n.Children {
		setCouncilCourse(c, course)
	}
}
func resetCouncilCache(n *Council) {
	n.Cache = map[uint64]*CouncilResponse{}
	for _, c := range n.Children {
		resetCouncilCache(c)
	}
}
func councilLeafMass(n *Council) float64 {
	if len(n.Children) == 0 {
		s := 0.
		for _, l := range n.Leaves {
			s += l.Weight
		}
		return s
	}
	s := 0.
	for _, c := range n.Children {
		s += councilLeafMass(c)
	}
	return s
}
func costDivisor(env TreeEnvironment) float64 {
	if env.CostPerStage {
		return 1
	}
	if env.CostLayers > 0 {
		return float64(env.CostLayers)
	}
	if env.Depth > 0 {
		return float64(env.Depth)
	}
	return 1
}

// Weighted physical fractions are mathematical unit-interval quantities.
// Correct only tiny endpoint roundoff; a genuine invalid value must still
// reach the strict physical oracle/validation instead of being silently capped.
func treeUnitDelivery(x float64) float64 {
	if x < 0 && x >= -1e-12 {
		return 0
	}
	if x > 1 && x <= 1+1e-12 {
		return 1
	}
	return x
}

func councilExpectedDelivery(n *Council, children []*CouncilResponse) float64 {
	if len(children) == 0 {
		return 1
	}
	delivery, mass := 0., 0.
	for i, child := range children {
		delivery += n.State.Resource[i] * child.Expected
		mass += n.State.Resource[i]
	}
	// Divide by the sum of the stored weights, without changing any actor's
	// actual resource. This keeps all-one descendants exactly one at any depth.
	return treeUnitDelivery(delivery / mass)
}

func nodeTreeInput(n *Council, env TreeEnvironment, childDelivery, bonus float64) NodeInput {
	childDelivery = treeUnitDelivery(childDelivery)
	in := NodeInput{Year: env.Year, Fund: env.Fund * n.Mass, Climate: env.Climate, Rotation: env.Year % len(n.State.Control), NearThreshold: env.Near, Behind: env.Behind, E0: [3]float64{1, 1, 1}}
	// Physical technical risk is charged once, at the country root.
	if n.Level == 0 {
		in.E0 = [3]float64{.94, .94, .92}
		if env.Climate == 1 {
			in.E0[2] = .89
		}
	}
	divisor := costDivisor(env)
	for g := 0; g < 2; g++ {
		v := env.Values[g]
		nonlinear := false
		if env.DeliveredNodeValues != nil {
			v = env.DeliveredNodeValues(n, g == 1, childDelivery)
			nonlinear = true
		} else if env.DeliveredValues != nil {
			v = env.DeliveredValues(g == 1, childDelivery)
			nonlinear = true
		}
		for m := 0; m < 3; m++ {
			fail := v.BranchPV[m][0] * n.Mass / divisor
			in.Values[g].BranchPV[m][0] = fail + bonus
			deliveryFactor := childDelivery
			if nonlinear {
				deliveryFactor = 1
			}
			in.Values[g].BranchPV[m][1] = fail + (v.BranchPV[m][1]-v.BranchPV[m][0])*n.Mass*deliveryFactor + bonus
			for b := 0; b < 2; b++ {
				in.Values[g].Transfer[m][b] = v.Transfer[m][b] * n.Mass / divisor
				in.Values[g].Productive[m][b] = v.Productive[m][b] && childDelivery > 0
			}
		}
	}
	in.Noise = make([]float64, len(n.State.Resource))
	common := eventNormal(env.Seed, env.Path, env.Year, env.CountryID, 601)
	rho := nodeClamp(env.Correlation, 0, 1)
	for i, id := range n.State.ActorIDs {
		in.Noise[i] = math.Sqrt(rho)*common + math.Sqrt(1-rho)*eventNormal(env.Seed, env.Path, env.Year, id, 602)
	}
	return in
}

// Conditional boxes retain the selected joint transition and full child
// outcomes. Cache lifetime is ONE frozen yearly world/state snapshot.
func councilResponse(n *Council, env TreeEnvironment, bonus float64) *CouncilResponse {
	key := math.Float64bits(bonus)
	if r, ok := n.Cache[key]; ok {
		return r
	}
	children := make([]*CouncilResponse, len(n.Children))
	for i, c := range n.Children {
		children[i] = councilResponse(c, env, 0)
	}
	childW := councilExpectedDelivery(n, children)
	in := nodeTreeInput(n, env, childW, bonus)
	best := NodeChoice{Mode: 3, Target: -1, Utilities: make([]float64, len(n.State.Control))}
	chosen := children
	chosenChildW := childW
	chosenInput := in
	if len(children) == 0 {
		best = ChooseNode(n.State, n.Rule, in, env.Config)
	} else {
		// Enumerate the complete declared internal action set. In particular every
		// mode-1 candidate uses its paid recipient response; an unpaid mode-1
		// baseline is never eligible to survive a utility tie.
		ng := 1
		if NodeCanGrant(n.State, n.Rule, in) {
			ng = 2
		}
		for g := 0; g < ng; g++ {
			for mode := 0; mode < 3; mode++ {
				if mode == 1 && !env.Config.CompensationEnabled {
					continue
				}
				last := 1
				if mode == 1 {
					last = len(children)
				}
				for q := 0; q < last; q++ {
					target := -1
					cw := childW
					selected := children
					if mode == 1 {
						target = q
						offer := in.Values[g].Transfer[mode][1]
						paid := councilResponse(n.Children[target], env, offer)
						if !paid.Choice.Passed {
							continue
						}
						selected = append([]*CouncilResponse(nil), children...)
						selected[target] = paid
						cw = councilExpectedDelivery(n, selected)
					}
					trial := nodeTreeInput(n, env, cw, bonus)
					compensated := nodeCompensated(n.State, trial.Values[g], mode, target, trial.Fund, env.Config)
					ex := nodeExecution(n.State, trial, env.Config, mode, compensated)
					u := NodeUtilities(n.State, n.Rule, trial, env.Config, mode, target, g == 1, ex)
					if u[n.State.Leader] <= best.LeaderUtility+env.Config.TieEpsilon {
						continue
					}
					vote := BestCoalition(n.State.Control, n.State.Leader, NodeThreshold(n.State, n.Rule), u, trial.Rotation, env.Config.TieEpsilon)
					if !vote.Passed {
						continue
					}
					best = NodeChoice{Passed: true, Mode: mode, Target: target, Grant: g == 1, Compensated: compensated, Execution: ex, Support: vote.Support, LeaderUtility: u[n.State.Leader], Coalition: vote.Invited, Accepted: vote.Accepted, Utilities: u, ApproximateInfluence: !nodeSmall(len(n.State.Control), env.Config) && len(n.State.Control) > 1}
					if best.Grant {
						best.DelegationFee = env.Config.DelegationCost
					}
					chosen = selected
					chosenChildW = cw
					chosenInput = trial
				}
			}
		}
	}
	r := &CouncilResponse{Choice: best, Children: chosen, ExpectedChild: chosenChildW, Incoming: bonus}
	if best.Passed {
		r.Expected = treeUnitDelivery(best.Execution * math.Min(1, n.State.Alignment+env.Config.RealignmentSpeed) * chosenChildW)
		rates := [3]float64{.005, .025, .22}
		r.Overhead = rates[best.Mode] * n.Mass / costDivisor(env)
		// Switching overhead is settled once by the country ledger, not per council.
		if best.Mode == 1 {
			r.Transfer = .12 * n.Mass / costDivisor(env)
		}
		r.GrantFee = best.DelegationFee * n.Mass / costDivisor(env)
		grant := 0
		if best.Grant {
			grant = 1
		}
		if best.Mode == 1 {
			r.TransferAmount = chosenInput.Values[grant].Transfer[best.Mode]
		}
	}
	if n.Level == 0 && env.MaxDeals > 0 && env.PrivateBudget > 0 && env.DealFraction > 0 {
		r = councilRootDeal(n, r, env)
	}
	n.Cache[key] = r
	return r
}

func councilExpectedCash(in NodeInput, choice NodeChoice) float64 {
	if !choice.Passed || choice.Mode < 0 || choice.Mode >= 3 {
		return 0
	}
	grant := 0
	if choice.Grant {
		grant = 1
	}
	v := in.Values[grant].BranchPV[choice.Mode]
	return (1-choice.Execution)*v[0] + choice.Execution*v[1]
}

// For bilateral consent, both parties share the SAME parent's physical cash
// outcome. Remove the child's isolated-project physical cash term from its
// selected private utility and replace it by its claim on the joint outcome.
// Keep its incoming debit/credit, own transfers, noise and political utility.
// This avoids counting the receiver's own execution gain a second time.
func councilPartyValue(child *Council, response *CouncilResponse, parentCash, parentFund float64, env TreeEnvironment) float64 {
	leader := child.State.Leader
	private := 0.
	if response.Choice.Passed {
		in := nodeTreeInput(child, env, response.ExpectedChild, response.Incoming)
		isolatedCash := councilExpectedCash(in, response.Choice) - response.Incoming
		private = response.Choice.LeaderUtility - child.State.Resource[leader]*env.Config.ValuationScale*isolatedCash/in.Fund
	}
	return private + child.State.Resource[leader]*env.Config.ValuationScale*parentCash/parentFund
}

// Limited interbranch control: one directed sibling deal at the country root.
// Search two declared offer sizes (half/full cap) for every ordered pair. This
// is not general multilateral bargaining. Private money is debited and credited
// once, never added to investment funds, borrowing or physical output.
func councilRootDeal(n *Council, base *CouncilResponse, env TreeEnvironment) *CouncilResponse {
	if !base.Choice.Passed || len(n.Children) < 2 || env.Fund <= 0 {
		return base
	}
	originalInput := nodeTreeInput(n, env, base.ExpectedChild, base.Incoming)
	originalCash := councilExpectedCash(originalInput, base.Choice)
	originalGrant := 0
	if base.Choice.Grant {
		originalGrant = 1
	}
	originalSuccessCash := originalInput.Values[originalGrant].BranchPV[base.Choice.Mode][1]
	parentFund := env.Fund * n.Mass
	best := base
	for payer, payingChild := range n.Children {
		cap := nodeMin(env.DealFraction*env.Fund*payingChild.Mass, env.PrivateBudget*payingChild.Mass)
		if cap <= 0 {
			continue
		}
		for recipient, receivingChild := range n.Children {
			if payer == recipient {
				continue
			}
			for _, fraction := range []float64{.5, 1} {
				amount := fraction * cap
				oldPayer, oldRecipient := base.Children[payer], base.Children[recipient]
				nextPayer := councilResponse(payingChild, env, oldPayer.Incoming-amount)
				nextRecipient := councilResponse(receivingChild, env, oldRecipient.Incoming+amount)
				if !nextPayer.Choice.Passed || !nextRecipient.Choice.Passed {
					continue
				}
				nextChildren := append([]*CouncilResponse(nil), base.Children...)
				nextChildren[payer] = nextPayer
				nextChildren[recipient] = nextRecipient
				delivery := councilExpectedDelivery(n, nextChildren)
				if delivery <= base.ExpectedChild+nodeSupportEpsilon {
					continue
				}
				trial := nodeTreeInput(n, env, delivery, base.Incoming)
				choice := base.Choice
				grant := 0
				if choice.Grant {
					grant = 1
				}
				choice.Compensated = nodeCompensated(n.State, trial.Values[grant], choice.Mode, choice.Target, trial.Fund, env.Config)
				choice.Execution = nodeExecution(n.State, trial, env.Config, choice.Mode, choice.Compensated)
				choice.Utilities = NodeUtilities(n.State, n.Rule, trial, env.Config, choice.Mode, choice.Target, choice.Grant, choice.Execution)
				// At the parent, the two actors are the two national/subtree cash claims.
				// The trade must therefore also appear in the parent's coalition payoffs.
				// These private payments settle only after the parent succeeds;
				// the parent's expected payoffs therefore weight them by its gate.
				choice.Utilities[payer] -= choice.Execution * env.Config.ValuationScale * amount / trial.Fund
				choice.Utilities[recipient] += choice.Execution * env.Config.ValuationScale * amount / trial.Fund
				choice.LeaderUtility = choice.Utilities[n.State.Leader]
				if choice.LeaderUtility <= best.Choice.LeaderUtility+env.Config.TieEpsilon {
					continue
				}
				vote := BestCoalition(n.State.Control, n.State.Leader, NodeThreshold(n.State, n.Rule), choice.Utilities, trial.Rotation, env.Config.TieEpsilon)
				if !vote.Passed {
					continue
				}
				choice.Support = vote.Support
				choice.Coalition = vote.Invited
				choice.Accepted = vote.Accepted
				commonCash := councilExpectedCash(trial, choice)
				if commonCash <= originalCash+env.Config.TieEpsilon {
					continue
				}
				// Child responses and incoming money are conditional on that same
				// parent success, so bilateral consent uses success-branch cash.
				successCash := trial.Values[grant].BranchPV[choice.Mode][1]
				payerGain := councilPartyValue(payingChild, nextPayer, successCash, parentFund, env) - councilPartyValue(payingChild, oldPayer, originalSuccessCash, parentFund, env)
				recipientGain := councilPartyValue(receivingChild, nextRecipient, successCash, parentFund, env) - councilPartyValue(receivingChild, oldRecipient, originalSuccessCash, parentFund, env)
				if payerGain <= env.Config.TieEpsilon || recipientGain <= env.Config.TieEpsilon {
					continue
				}
				next := *base
				next.Choice = choice
				next.ExpectedChild = delivery
				next.Expected = treeUnitDelivery(choice.Execution * math.Min(1, n.State.Alignment+env.Config.RealignmentSpeed) * delivery)
				next.Children = nextChildren
				if choice.Mode == 1 {
					next.TransferAmount = trial.Values[grant].Transfer[choice.Mode]
				}
				next.Trades = []TreeTrade{{ParentID: n.ID, Payer: payer, Recipient: recipient, PayerID: payingChild.ID, RecipientID: receivingChild.ID, Amount: amount,
					PayerGain: payerGain, RecipientGain: recipientGain, ParentGain: choice.LeaderUtility - base.Choice.LeaderUtility, SharedCashGain: commonCash - originalCash,
					PayerIncomingBefore: oldPayer.Incoming, RecipientIncomingBefore: oldRecipient.Incoming, PayerIncomingAfter: nextPayer.Incoming, RecipientIncomingAfter: nextRecipient.Incoming}}
				best = &next
			}
		}
	}
	return best
}
func realizeCouncil(n *Council, r *CouncilResponse, env TreeEnvironment, parent bool, result *TreeRealization) float64 {
	accepted := parent && r.Choice.Passed
	draw := eventUniform(env.Seed, env.Path, env.Year, n.ID, 603)
	isolatedGate := r.Choice.Passed && draw < r.Choice.Execution
	gate := parent && isolatedGate
	isolated := 0.
	if isolatedGate {
		isolated = n.State.Alignment
		if r.ExpectedChild > 0 {
			isolated = math.Min(1, isolated+env.Config.RealignmentSpeed)
		}
	}
	if len(result.IsolatedLevelNumerator) > n.Level {
		result.IsolatedLevelNumerator[n.Level] += n.Mass * isolated
		result.IsolatedLevelMass[n.Level] += n.Mass
		if isolatedGate {
			result.IsolatedGateNumerator[n.Level] += n.Mass
		}
		if parent {
			result.ParentEnabledMass[n.Level] += n.Mass
		}
	}
	if n.Level == 0 {
		result.RootPassed = accepted
		result.RootExecuted = gate
		result.Mode = 3
		if accepted {
			result.Mode = r.Choice.Mode
		}
	}
	childActual := 1.
	if len(n.Children) > 0 {
		childActual = 0
		childMass := 0.
		for i, c := range n.Children {
			childActual += n.State.Resource[i] * realizeCouncil(c, r.Children[i], env, gate, result)
			childMass += n.State.Resource[i]
		}
		childActual = treeUnitDelivery(childActual / childMass)
	}
	choice := r.Choice
	if !accepted {
		choice = NodeChoice{Mode: 3, Target: -1}
	}
	if gate && childActual > 0 {
		result.ProjectCommits = append(result.ProjectCommits, CouncilProjectCommit{Node: n, Donor: n.State.Donor, Recipient: n.State.Recipient, DonorBefore: n.State.Control[n.State.Donor], RecipientBefore: n.State.Control[n.State.Recipient], AlignmentBefore: n.State.Alignment})
	}
	ApplyNodeProject(&n.State, n.Rule, choice, gate && childActual > 0, env.Year, env.Config)
	local := 0.
	if gate {
		local = n.State.Alignment
	}
	result.LevelNumerator[n.Level] += n.Mass * local
	result.LevelMass[n.Level] += n.Mass
	if parent && len(result.ConditionalLevelNumerator) > n.Level {
		result.ConditionalLevelNumerator[n.Level] += n.Mass * local
	}
	if accepted {
		result.OverheadRate += r.Overhead
		result.CompensationRate += r.Transfer
		result.GrantRate += r.GrantFee
		if r.Choice.Mode == 1 && r.Choice.Target >= 0 {
			branch := 0
			if gate {
				branch = 1
			}
			target := r.Choice.Target
			receipt := CouncilTransfer{ParentID: n.ID, RecipientID: n.State.ActorIDs[target], Target: target, ParentExecuted: gate, ForecastAmount: r.TransferAmount[branch]}
			if len(n.Children) > 0 {
				receipt.ChildActivated = gate && r.Children[target].Choice.Passed
			}
			result.TransferLedger = append(result.TransferLedger, receipt)
			result.TransferForecastTotal += receipt.ForecastAmount
		}
	}
	if gate {
		for _, trade := range r.Trades {
			if r.Children[trade.Payer].Choice.Passed && r.Children[trade.Recipient].Choice.Passed {
				result.TradeLedger = append(result.TradeLedger, trade)
				result.TradeCount++
				result.TradeDebit += trade.Amount
				result.TradeCredit += trade.Amount
				result.TradeNet += trade.Amount - trade.Amount
			}
		}
	}
	return treeUnitDelivery(local * childActual)
}
func EvaluateCouncil(n *Council, env TreeEnvironment, parent bool) (*CouncilResponse, TreeRealization) {
	r := PrepareCouncilResponse(n, env)
	z := NewTreeRealization(env.Depth)
	z.Expected = r.Expected
	if !parent {
		z.Expected = 0
	}
	z.Delivery = realizeCouncil(n, r, env, parent, &z)
	z.MaxMassError = math.Abs(councilLeafMass(n) - n.Mass)
	return r, z
}
func NewTreeRealization(depth int) TreeRealization {
	return TreeRealization{Mode: 3, LevelNumerator: make([]float64, depth), LevelMass: make([]float64, depth), IsolatedLevelNumerator: make([]float64, depth), IsolatedLevelMass: make([]float64, depth), IsolatedGateNumerator: make([]float64, depth), ParentEnabledMass: make([]float64, depth), ConditionalLevelNumerator: make([]float64, depth)}
}

// A prepared response is valid only for this frozen environment, complete
// political snapshot and recursively specified incoming contracts. This entry
// point resets every bonus-keyed cache, including same-year oracle changes.
func PrepareCouncilResponse(n *Council, env TreeEnvironment) *CouncilResponse {
	resetCouncilCache(n)
	return councilResponse(n, env, 0)
}

// Approval/gates precede the common physical funding ledger. If that ledger
// finds no productive national funding, undo only the project control/alignment
// updates. A funded grant remains installed; costs, draws and later power
// decisions are neither replayed nor rolled back. Call once before power.
func ReconcileCouncilFunding(result *TreeRealization, funded bool) {
	if result.ProjectFundingReconciled {
		return
	}
	result.ProjectFundingReconciled = true
	if funded {
		return
	}
	for _, commit := range result.ProjectCommits {
		s := &commit.Node.State
		s.Control[commit.Donor] = commit.DonorBefore
		s.Control[commit.Recipient] = commit.RecipientBefore
		s.Alignment = commit.AlignmentBefore
		result.UnfundedProjectCommits++
	}
}

// Reconcile forecast receipts to the actual local-tree compensation returned
// by the shared physical ledger. The caller excludes any world-parent prefix
// transfer from this amount. Recipient proportions are preserved; the exact
// last residual closes the money ledger. The forecast error is retained rather
// than reporting promised money as already paid or changing prior decisions.
func ReconcileTreeTransfers(result *TreeRealization, actual float64) error {
	if actual < 0 || math.IsNaN(actual) || math.IsInf(actual, 0) {
		return fmt.Errorf("invalid realized tree compensation")
	}
	forecast := 0.
	for _, receipt := range result.TransferLedger {
		forecast += receipt.ForecastAmount
	}
	if forecast <= 0 && actual > nodeSupportEpsilon {
		return fmt.Errorf("realized tree compensation has no declared recipient")
	}
	result.TransferForecastTotal = forecast
	result.TransferForecastError = math.Abs(actual - forecast)
	result.TransferSettledTotal = 0
	last := -1
	for i, receipt := range result.TransferLedger {
		if receipt.ForecastAmount > 0 {
			last = i
		}
	}
	for i := range result.TransferLedger {
		settled := 0.
		if forecast > 0 {
			settled = actual * result.TransferLedger[i].ForecastAmount / forecast
		}
		if i == last {
			settled = actual - result.TransferSettledTotal
		}
		result.TransferLedger[i].SettledAmount = settled
		result.TransferLedger[i].Settled = true
		result.TransferSettledTotal += settled
	}
	result.TransfersReconciled = true
	return nil
}
func councilPower(n *Council, env TreeEnvironment, consumptionFraction float64, futureCash func(skill float64) float64, result *TreeRealization) {
	cfg := env.Config
	divisor := costDivisor(env)
	cfg.Chi /= divisor
	cfg.ResistanceCost /= divisor
	// Irrespective of whether administrative cost rates are held constant in
	// total or per stage, the same current consumption cannot fund each stage
	// independently. Reserve equal shares for all declared physical layers.
	budgetLayers := env.CostLayers
	if budgetLayers <= 0 {
		budgetLayers = env.Depth
	}
	if budgetLayers < 1 {
		budgetLayers = 1
	}
	baseSkill := n.State.Skill
	in := NodePowerInput{Year: env.Year, Rotation: env.Year % len(n.State.Control), Fund: env.Fund * n.Mass, FundFraction: env.Fund / env.Output, AvailableFraction: nodeMax(0, consumptionFraction) / float64(budgetLayers), ExpiryDraw: eventUniform(env.Seed, env.Path, env.Year, n.ID, 605), CoupDraw: eventUniform(env.Seed, env.Path, env.Year, n.ID, 606)}
	in.PurgeDraw = func(target int) float64 {
		return eventUniform(env.Seed, env.Path, env.Year, n.State.ActorIDs[target], 604)
	}
	// Conditional physical continuation changes only competence here. Money is
	// scaled by immutable subtree resources, never by an invented extra leader.
	if futureCash != nil {
		in.CashForecast = func(state NodeState) float64 {
			ratio := 1.
			if baseSkill > 0 {
				ratio = state.Skill / baseSkill
			}
			return n.Mass * futureCash(ratio)
		}
	}
	log := NodePowerStep(&n.State, n.Rule, in, cfg)
	result.PowerCost += n.Mass * log.Cost
	if n.State.CaptureEver {
		result.Capture++
	}
	if n.State.Active {
		result.Emergency++
	}
	if log.Replaced {
		result.Turnover++
	}
	if err := n.State.Validate(); err != nil {
		result.MaxMassError = math.Inf(1)
	}
	FinishNodeYear(&n.State, cfg)
	for _, c := range n.Children {
		councilPower(c, env, consumptionFraction, futureCash, result)
	}
}
