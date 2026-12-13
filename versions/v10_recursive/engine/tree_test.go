package main

import (
	"encoding/json"
	"math"
	"os"
	"reflect"
	"sort"
	"testing"
)

func TestFullForbesDeepExpectedAndRealizedDeliveryRemainBounded(t *testing.T) {
	data, err := os.ReadFile("../inputs/empirical.json")
	if err != nil {
		t.Fatal(err)
	}
	var input struct {
		Forbes map[string]struct {
			Q []float64 `json:"q"`
		} `json:"forbes"`
	}
	if err = json.Unmarshal(data, &input); err != nil {
		t.Fatal(err)
	}
	for _, iso := range []string{"USA", "CHN", "DEU", "JPN", "IND", "RUS"} {
		q := input.Forbes[iso].Q
		if len(q) == 0 {
			t.Fatal("missing full Forbes input", iso)
		}
		leaves := make([]Leaf, len(q))
		for i, share := range q {
			id := nodeMix(stableHash(iso) ^ uint64(i+1))
			leaves[i] = Leaf{ID: id, Weight: share, Interest: int(nodeMix(id) % 8)}
		}
		for _, depth := range []int{3, 4} {
			n, err := BuildCouncil(leaves, depth, 5, "mixed", treeTestRules(depth), 7, 0, false, "weighted")
			if err != nil {
				t.Fatal(err)
			}
			weights := make(map[uint64][]float64)
			var initialize func(*Council)
			initialize = func(c *Council) {
				c.State.Alignment = 1
				c.State.Skill = 1
				weights[c.ID] = append([]float64(nil), c.State.Resource...)
				for _, child := range c.Children {
					initialize(child)
				}
			}
			initialize(n)
			env := treeTestEnv(depth, 0)
			calls := 0
			env.DeliveredNodeValues = func(node *Council, grant bool, delivery float64) PhysicalValues {
				calls++
				if math.IsNaN(delivery) || delivery < 0 || delivery > 1 {
					t.Fatalf("%s d%d node%d nonlinear oracle received delivery %.17g", iso, depth, node.ID, delivery)
				}
				v := env.Values[0]
				// A strictly profitable nonlinear oracle keeps every internal stage
				// at complete execution, exposing all-one weighted-mean roundoff.
				v.BranchPV[0] = [2]float64{-1, -1 + 100*delivery*delivery}
				return v
			}
			treeEnableRootDraw(n, &env)
			r := PrepareCouncilResponse(n, env)
			var inspect func(*Council, *CouncilResponse)
			inspect = func(c *Council, response *CouncilResponse) {
				if !response.Choice.Passed || response.ExpectedChild != 1 || response.Expected < 0 || response.Expected > 1 {
					t.Fatalf("%s d%d incomplete all-one response at level%d: child=%.17g expected=%.17g", iso, depth, c.Level, response.ExpectedChild, response.Expected)
				}
				for i, child := range c.Children {
					inspect(child, response.Children[i])
				}
			}
			inspect(n, r)
			z := NewTreeRealization(depth)
			delivery := realizeCouncil(n, r, env, true, &z)
			if delivery != 1 || !z.RootExecuted || calls == 0 {
				t.Fatalf("%s d%d all-one realization=%.17g", iso, depth, delivery)
			}
			var verify func(*Council)
			verify = func(c *Council) {
				if !reflect.DeepEqual(c.State.Resource, weights[c.ID]) {
					t.Fatal("weighted mean changed immutable resource weights")
				}
				for _, child := range c.Children {
					verify(child)
				}
			}
			verify(n)
		}
	}
}

func TestCouncilDeliveryToleranceDoesNotHideInvalidValues(t *testing.T) {
	n, err := BuildCouncil(treeTestLeaves(2), 1, 2, "interest", treeTestRules(1), 7, 0, false, "largest")
	if err != nil {
		t.Fatal(err)
	}
	env := treeTestEnv(1, 0)
	seen := 0.
	env.DeliveredNodeValues = func(_ *Council, _ bool, delivery float64) PhysicalValues { seen = delivery; return env.Values[0] }
	for _, x := range []float64{-0.001, 1.001} {
		nodeTreeInput(n, env, x, 0)
		if seen != x {
			t.Fatal("true invalid delivery hidden", x, seen)
		}
	}
	nodeTreeInput(n, env, 1+5e-13, 0)
	if seen != 1 {
		t.Fatal("roundoff above one reached strict physical oracle", seen)
	}
	nodeTreeInput(n, env, -5e-13, 0)
	if seen != 0 {
		t.Fatal("roundoff below zero reached strict physical oracle", seen)
	}
}

func TestPhysicalStructuresKeepAllLeaves(t *testing.T) {
	leaves := make([]Leaf, 149)
	total := 0.
	for i := range leaves {
		leaves[i] = Leaf{ID: uint64(i + 1), Weight: 1 / float64(i+1), Interest: i % 8}
		total += leaves[i].Weight
	}
	for i := range leaves {
		leaves[i].Weight /= total
	}
	rules := RuleCatalog()
	for depth := 1; depth <= 4; depth++ {
		rr := make([]Rule, depth)
		for i := range rr {
			rr[i] = rules[563]
		}
		for _, g := range []string{"interest", "random", "mixed"} {
			for _, w := range []int{3, 5, 8} {
				n, e := BuildCouncil(leaves, depth, w, g, rr, 19, 0, false, "weighted")
				if e != nil {
					t.Fatal(e)
				}
				if math.Abs(councilLeafMass(n)-1) > 1e-12 {
					t.Fatal("lost resource")
				}
				seen := map[uint64]bool{}
				var walk func(*Council)
				walk = func(q *Council) {
					if len(q.Children) == 0 {
						for _, l := range q.Leaves {
							if seen[l.ID] {
								t.Fatal("duplicate asset")
							}
							seen[l.ID] = true
						}
					}
					for _, c := range q.Children {
						walk(c)
					}
				}
				walk(n)
				if len(seen) != 149 {
					t.Fatal("lost actor")
				}
			}
		}
	}
}
func TestIndexedDrawsIgnoreBranchAndThreadOrder(t *testing.T) {
	for i := 0; i < 100; i++ {
		a := eventUniform(99, 7, 3, uint64(i), 10)
		if a != eventUniform(99, 7, 3, uint64(i), 10) || a < 0 || a >= 1 {
			t.Fatal("invalid indexed RNG")
		}
	}
}

func treeTestLeaves(n int) []Leaf {
	leaves := make([]Leaf, n)
	for i := range leaves {
		leaves[i] = Leaf{ID: uint64(i + 1), Weight: 1 / float64(n), Interest: i % 8}
	}
	return leaves
}
func treeTestRules(depth int) []Rule {
	rules := make([]Rule, depth)
	for i := range rules {
		rules[i] = Rule{S: .3, Trigger: "donor_largest"}
	}
	return rules
}
func treeTestEnv(depth int, mode int) TreeEnvironment {
	cfg := DefaultNodeConfig()
	cfg.Influence = 0
	cfg.OfficeValue = 0
	cfg.Sigma = 0
	cfg.Beta = 0
	cfg.RealignmentSpeed = 1
	env := TreeEnvironment{Depth: depth, Fund: 100, Output: 1000, Seed: 7, CountryID: 901, Config: cfg}
	for g := 0; g < 2; g++ {
		for m := 0; m < 3; m++ {
			env.Values[g].BranchPV[m] = [2]float64{-1000, -1000}
			env.Values[g].Productive[m] = [2]bool{false, true}
			if m == mode {
				env.Values[g].BranchPV[m] = [2]float64{0, 100}
			}
			if m == 1 {
				env.Values[g].Transfer[m] = [2]float64{12, 12}
			}
		}
	}
	return env
}
func treeEnableRootDraw(n *Council, env *TreeEnvironment) {
	for eventUniform(env.Seed, env.Path, env.Year, n.ID, 603) > .5 {
		env.Seed++
	}
}
func treeStates(n *Council) map[uint64]NodeState {
	out := map[uint64]NodeState{}
	var walk func(*Council)
	walk = func(q *Council) {
		out[q.ID] = q.State.Clone()
		for _, c := range q.Children {
			walk(c)
		}
	}
	walk(n)
	return out
}

func TestCouncilExactDepthIncludesUnaryBranches(t *testing.T) {
	for _, count := range []int{1, 2, 7, 44, 149} {
		for depth := 1; depth <= 4; depth++ {
			for _, grouping := range []string{"interest", "random", "mixed"} {
				n, err := BuildCouncil(treeTestLeaves(count), depth, 8, grouping, treeTestRules(depth), 7, 0, false, "largest")
				if err != nil {
					t.Fatal(err)
				}
				masses := make([]float64, depth)
				seen := map[uint64]bool{}
				var walk func(*Council)
				walk = func(q *Council) {
					if q.Level >= depth {
						t.Fatal("extra physical level")
					}
					masses[q.Level] += q.Mass
					if q.State.Turns != 0 {
						t.Fatal("initialization counted an oracle turn")
					}
					if len(q.Children) == 0 {
						if q.Level != depth-1 {
							t.Fatalf("actors=%d depth=%d truncated terminal level=%d", count, depth, q.Level)
						}
						for _, l := range q.Leaves {
							if seen[l.ID] {
								t.Fatal("duplicated final asset")
							}
							seen[l.ID] = true
						}
					}
					for _, c := range q.Children {
						walk(c)
					}
				}
				walk(n)
				for level, mass := range masses {
					if math.Abs(mass-1) > 1e-12 {
						t.Fatalf("level%d resource total=%g", level, mass)
					}
				}
				if len(seen) != count || math.Abs(councilLeafMass(n)-1) > 1e-12 {
					t.Fatal("lost terminal asset")
				}
				setCouncilCourse(n, 3)
				for _, s := range treeStates(n) {
					if s.Turns != 1 || s.CurrentCourse != 3 {
						t.Fatal("one oracle change did not update each council once")
					}
				}
			}
		}
	}
}

func TestCouncilCircularInterestsKeepExposure(t *testing.T) {
	state, _ := NewNodeState([]float64{.5, .5}, []float64{.5, .5}, 0)
	n := &Council{State: state, Interest: [][8]float64{{.5, 0, 0, 0, 0, 0, 0, .5}, {0, 0, 0, 1, 0, 0, 0, 0}}}
	setCouncilLocalCourse(n, 0, false)
	if n.State.Recipient != 0 || n.State.Donor != 1 {
		t.Fatal("circular labels were averaged before taking project exposure")
	}
	tree, err := BuildCouncil(treeTestLeaves(17), 3, 3, "mixed", treeTestRules(3), 1, 0, false, "largest")
	if err != nil {
		t.Fatal(err)
	}
	var walk func(*Council)
	walk = func(q *Council) {
		for i, c := range q.Children {
			var want [8]float64
			for _, leaf := range c.Leaves {
				want[leaf.Interest] += leaf.Weight / c.Mass
			}
			for k := range want {
				if math.Abs(q.Interest[i][k]-want[k]) > 1e-12 {
					t.Fatal("child exposure lost category mass")
				}
			}
			walk(c)
		}
	}
	walk(tree)
}

func TestCouncilCourseTiesUseIdentityRatherThanWealthOrder(t *testing.T) {
	state, _ := NewNodeState([]float64{.7, .2, .1}, []float64{.7, .2, .1}, 0)
	state.ActorIDs = []uint64{81, 400, 17}
	var exposure [8]float64
	exposure[2] = 1
	a := &Council{State: state, Interest: [][8]float64{exposure, exposure, exposure}}
	reordered, _ := NewNodeState([]float64{.1, .7, .2}, []float64{.1, .7, .2}, 1)
	reordered.ActorIDs = []uint64{17, 81, 400}
	b := &Council{State: reordered, Interest: [][8]float64{exposure, exposure, exposure}}
	for course := uint64(0); course < 16; course++ {
		setCouncilLocalCourse(a, course, false)
		setCouncilLocalCourse(b, course, false)
		if a.State.ActorIDs[a.State.Donor] != b.State.ActorIDs[b.State.Donor] || a.State.ActorIDs[a.State.Recipient] != b.State.ActorIDs[b.State.Recipient] || a.State.Donor == a.State.Recipient {
			t.Fatal("tied project exposure depends on storage/wealth ordering")
		}
	}
}

func TestCouncilMixedGroupingHasClusteredAndRandomHalves(t *testing.T) {
	leaves := treeTestLeaves(64)
	ordered := append([]Leaf(nil), leaves...)
	sort.Slice(ordered, func(i, j int) bool { return councilRandomLess(ordered[i], ordered[j]) })
	clustered := map[uint64]bool{}
	for _, l := range ordered[:32] {
		clustered[l.ID] = true
	}
	groups := councilGroups(leaves, 4, "mixed")
	previousMax := -1
	for _, group := range groups {
		lo, hi, randomCount := 8, -1, 0
		for _, leaf := range group {
			if clustered[leaf.ID] {
				if leaf.Interest < lo {
					lo = leaf.Interest
				}
				if leaf.Interest > hi {
					hi = leaf.Interest
				}
			} else {
				randomCount++
			}
		}
		if lo < previousMax || randomCount != 8 {
			t.Fatalf("mixed assignment is not explicit half clustering/half random: min=%d prior=%d random=%d", lo, previousMax, randomCount)
		}
		previousMax = hi
	}
	if reflect.DeepEqual(groups, councilGroups(leaves, 4, "random")) {
		t.Fatal("mixed grouping is only another random hash")
	}
}

func TestCouncilModeOneAlwaysUsesPaidChildContractOnce(t *testing.T) {
	n, err := BuildCouncil(treeTestLeaves(4), 2, 2, "interest", treeTestRules(2), 7, 0, false, "largest")
	if err != nil {
		t.Fatal(err)
	}
	env := treeTestEnv(2, 1)
	treeEnableRootDraw(n, &env)
	before := treeStates(n)
	r := PrepareCouncilResponse(n, env)
	if !reflect.DeepEqual(before, treeStates(n)) {
		t.Fatal("offer evaluation committed a speculative political transition")
	}
	if !r.Choice.Passed || r.Choice.Mode != 1 {
		t.Fatalf("hand-valued compensated project not selected: %+v", r.Choice)
	}
	target := r.Choice.Target
	if r.Children[target].Incoming != 6 || r.TransferAmount[1] != 6 {
		t.Fatalf("parent and child do not use the same one-off transfer: offered=%g recipient=%g", r.TransferAmount[1], r.Children[target].Incoming)
	}
	for i, c := range r.Children {
		if i != target && c.Incoming != 0 {
			t.Fatal("unselected child received speculative compensation")
		}
	}
	_, actual := EvaluateCouncil(n, env, true)
	if !actual.RootExecuted || !nodeClose(actual.Delivery, 1) || !nodeClose(actual.CompensationRate, .12) || !nodeClose(actual.OverheadRate, .025) {
		t.Fatalf("physical funding charged a contract twice or omitted it: %+v", actual)
	}
	for _, s := range treeStates(n) {
		if err := s.Validate(); err != nil {
			t.Fatal(err)
		}
	}
}

func TestCouncilDeniedParentCommitsNoChildActionOrExpense(t *testing.T) {
	rules := []Rule{{S: .5, SE: .3, Tau: 2, Trigger: "near_threshold"}, {S: .5, SE: .3, Tau: 2, Trigger: "near_threshold"}, {S: .5, SE: .3, Tau: 2, Trigger: "near_threshold"}}
	n, err := BuildCouncil(treeTestLeaves(5), 3, 3, "mixed", rules, 7, 0, false, "largest")
	if err != nil {
		t.Fatal(err)
	}
	env := treeTestEnv(3, 1)
	env.Near = true
	for mode := 0; mode < 3; mode++ {
		env.Values[1].BranchPV[mode] = [2]float64{20, 200}
	}
	treeEnableRootDraw(n, &env)
	before := treeStates(n)
	r, actual := EvaluateCouncil(n, env, false)
	if !r.Choice.Passed || !r.Choice.Grant {
		t.Fatal("test failed to create a live conditional grant")
	}
	if !reflect.DeepEqual(before, treeStates(n)) {
		t.Fatal("denied parent committed child control, alignment or grant")
	}
	if actual.RootPassed || actual.RootExecuted || actual.Mode != 3 || actual.Delivery != 0 || actual.Expected != 0 || actual.CompensationRate != 0 || actual.GrantRate != 0 || actual.OverheadRate != 0 {
		t.Fatalf("denied parent spent or delivered: %+v", actual)
	}
	isolated := 0.
	for level, v := range actual.LevelNumerator {
		if v != 0 || actual.ParentEnabledMass[level] != 0 {
			t.Fatal("ancestor denial leaked a realized gate")
		}
		isolated += actual.IsolatedLevelNumerator[level]
		if !nodeClose(actual.LevelMass[level], 1) {
			t.Fatal("denial deleted political mass")
		}
	}
	if isolated <= 0 {
		t.Fatal("local diagnostic merely copied ancestor-gated zeros")
	}
}

func TestCouncilDepthSplitsCostsWithoutRescalingCashPowerUtility(t *testing.T) {
	state, _ := NewNodeState([]float64{.6, .4}, []float64{.6, .4}, 0)
	n := &Council{Mass: .25, Level: 1, State: state}
	env := treeTestEnv(1, 0)
	env.Values[0].BranchPV[0] = [2]float64{-10, 90}
	one := nodeTreeInput(n, env, .4, 0)
	env.Depth = 4
	four := nodeTreeInput(n, env, .4, 0)
	if one.Fund != 25 || four.Fund != 25 {
		t.Fatal("depth changed money-vs-power normalization")
	}
	gain1 := (one.Values[0].BranchPV[0][1] - one.Values[0].BranchPV[0][0]) / one.Fund
	gain4 := (four.Values[0].BranchPV[0][1] - four.Values[0].BranchPV[0][0]) / four.Fund
	if !nodeClose(gain1, .4) || gain1 != gain4 || !nodeClose(four.Values[0].BranchPV[0][0], one.Values[0].BranchPV[0][0]/4) {
		t.Fatal("cost split also changed common physical benefit")
	}
	for depth := 1; depth <= 4; depth++ {
		tree, err := BuildCouncil(treeTestLeaves(5), depth, 3, "mixed", treeTestRules(depth), 7, 0, false, "largest")
		if err != nil {
			t.Fatal(err)
		}
		e := treeTestEnv(depth, 0)
		e.Config.CompensationEnabled = false
		treeEnableRootDraw(tree, &e)
		_, z := EvaluateCouncil(tree, e, true)
		if !nodeClose(z.OverheadRate, .005) || !nodeClose(z.Delivery, 1) {
			t.Fatalf("depth%d created administrative budget or lost resource: %+v", depth, z)
		}
	}
}

func TestCouncilNonlinearDeliveryUsesOracleWithoutSecondInterpolation(t *testing.T) {
	state, _ := NewNodeState([]float64{1}, []float64{1}, 0)
	state.Alignment = .25
	n := &Council{ID: 99, Mass: .4, Level: 1, State: state}
	env := treeTestEnv(2, 0)
	env.Config.RealignmentSpeed = .25
	calls := 0
	env.DeliveredValues = func(grant bool, delivery float64) PhysicalValues {
		calls++
		v := env.Values[0]
		v.BranchPV[0] = [2]float64{-10, -10 + 100*delivery*delivery}
		return v
	}
	in := nodeTreeInput(n, env, .5, 0)
	if calls != 2 || !nodeClose(in.Values[0].BranchPV[0][0], -2) || !nodeClose(in.Values[0].BranchPV[0][1], 8) {
		t.Fatalf("nonlinear oracle was skipped or linearly scaled twice: %v", in.Values[0].BranchPV[0])
	}
	env.DeliveredNodeValues = func(node *Council, grant bool, delivery float64) PhysicalValues {
		if node.ID != 99 {
			t.Fatal("node context lost")
		}
		v := env.Values[0]
		a := math.Min(1, node.State.Alignment+env.Config.RealignmentSpeed) * delivery
		v.BranchPV[0] = [2]float64{-10, -10 + 100*a*a}
		return v
	}
	local := nodeTreeInput(n, env, .5, 0)
	if !nodeClose(local.Values[0].BranchPV[0][1], .5) {
		t.Fatal("node-specific physical state ignored")
	}
	n.State.Alignment = .75
	later := nodeTreeInput(n, env, .5, 0)
	if !nodeClose(later.Values[0].BranchPV[0][1], 8) {
		t.Fatal("nonlinear conditional model was not refreshed after state change")
	}
}

func TestCouncilPrepareInvalidatesSameYearFrozenCache(t *testing.T) {
	n, err := BuildCouncil(treeTestLeaves(1), 2, 2, "random", treeTestRules(2), 7, 0, false, "largest")
	if err != nil {
		t.Fatal(err)
	}
	env := treeTestEnv(2, 0)
	env.Config.CompensationEnabled = false
	first := PrepareCouncilResponse(n, env)
	if !first.Choice.Passed {
		t.Fatal("positive hand value rejected")
	}
	for g := 0; g < 2; g++ {
		for m := 0; m < 3; m++ {
			env.Values[g].BranchPV[m] = [2]float64{-100, -100}
		}
	}
	next := PrepareCouncilResponse(n, env)
	if next.Choice.Passed || next.Expected != 0 {
		t.Fatal("same-year changed physical snapshot reused an old box")
	}
}

func TestCouncilPowerCannotSpendConsumptionAtEveryLayer(t *testing.T) {
	build := func() *Council {
		rules := treeTestRules(4)
		for i := range rules {
			rules[i].Purge = true
		}
		n, err := BuildCouncil(treeTestLeaves(16), 4, 2, "random", rules, 7, 0, false, "largest")
		if err != nil {
			t.Fatal(err)
		}
		var walk func(*Council)
		walk = func(q *Council) {
			if len(q.State.Control) == 2 {
				q.State.Control[q.State.Leader] = .9
				q.State.Control[1-q.State.Leader] = .1
			}
			for _, c := range q.Children {
				walk(c)
			}
		}
		walk(n)
		return n
	}
	env := treeTestEnv(4, 0)
	env.Config = DefaultNodeConfig()
	env.Config.Xi = 0
	low := build()
	zLow := NewTreeRealization(4)
	councilPower(low, env, .003, nil, &zLow)
	if zLow.PowerCost != 0 {
		t.Fatal("a council reused consumption already reserved for other physical layers")
	}
	high := build()
	zHigh := NewTreeRealization(4)
	councilPower(high, env, .03, nil, &zHigh)
	if zHigh.PowerCost <= 0 || zHigh.PowerCost > .03+1e-12 {
		t.Fatalf("power budget test had no live action or overdrew cash: %+v", zHigh)
	}
}

func TestCouncilTransferReceiptsConditionOnParentBranchAndReconcile(t *testing.T) {
	build := func() *Council {
		n, err := BuildCouncil(treeTestLeaves(4), 2, 2, "interest", treeTestRules(2), 7, 0, false, "largest")
		if err != nil {
			t.Fatal(err)
		}
		return n
	}
	env := treeTestEnv(2, 1)
	for g := 0; g < 2; g++ {
		env.Values[g].Transfer[1] = [2]float64{4, 12}
	}
	failed := build()
	for eventUniform(env.Seed, env.Path, env.Year, failed.ID, 603) < .97 {
		env.Seed++
	}
	before := treeStates(failed)
	response, actual := EvaluateCouncil(failed, env, true)
	if !actual.RootPassed || actual.RootExecuted || len(actual.TransferLedger) != 1 {
		t.Fatalf("hand-built parent failure not realized: %+v", actual)
	}
	receipt := actual.TransferLedger[0]
	if receipt.ForecastAmount != 2 || receipt.ParentExecuted || receipt.ChildActivated || receipt.Settled {
		t.Fatalf("success-sized child offer treated as a paid failed-parent contract: %+v", receipt)
	}
	if response.Children[response.Choice.Target].Incoming != 6 || !reflect.DeepEqual(before, treeStates(failed)) {
		t.Fatal("conditional paid child state leaked through parent failure")
	}
	if err := ReconcileTreeTransfers(&actual, 3); err != nil {
		t.Fatal(err)
	}
	if actual.TransferSettledTotal != 3 || actual.TransferForecastError != 1 || actual.TransferLedger[0].SettledAmount != 3 || !actual.TransfersReconciled {
		t.Fatal("forecast transfer was reported as settled rather than reconciled")
	}
	success := build()
	treeEnableRootDraw(success, &env)
	paid, real := EvaluateCouncil(success, env, true)
	found := false
	for _, r := range real.TransferLedger {
		if r.ParentID == success.ID {
			found = true
			if !r.ParentExecuted || !r.ChildActivated || r.ForecastAmount != paid.Children[paid.Choice.Target].Incoming {
				t.Fatal("activated child incoming differs from the successful parent's offer")
			}
		}
	}
	if !found {
		t.Fatal("missing parent transfer receipt")
	}
	if err := ReconcileTreeTransfers(&real, 9); err != nil {
		t.Fatal(err)
	}
	sum := 0.
	for _, r := range real.TransferLedger {
		sum += r.SettledAmount
	}
	if !nodeClose(sum, 9) || !nodeClose(real.TransferSettledTotal, 9) {
		t.Fatal("recipient claims do not sum to actual physical compensation")
	}
}

func TestCouncilPrivateDealNeedsBudgetJointGainAndParentGate(t *testing.T) {
	n, err := BuildCouncil(treeTestLeaves(2), 2, 2, "interest", treeTestRules(2), 7, 0, false, "largest")
	if err != nil {
		t.Fatal(err)
	}
	env := treeTestEnv(2, 0)
	env.Config.CompensationEnabled = false
	treeEnableRootDraw(n, &env)
	payerID, recipientID := n.Children[0].ID, n.Children[1].ID
	env.DeliveredNodeValues = func(node *Council, grant bool, delivery float64) PhysicalValues {
		v := env.Values[0]
		if node.ID == payerID {
			v.BranchPV[0] = [2]float64{0, 100}
		} else if node.ID == recipientID {
			v.BranchPV[0] = [2]float64{-.2, -.2}
		} else {
			v.BranchPV[0] = [2]float64{0, 100 * delivery}
		}
		return v
	}
	noDeal := PrepareCouncilResponse(n, env)
	if !noDeal.Children[0].Choice.Passed || noDeal.Children[1].Choice.Passed || !nodeClose(noDeal.ExpectedChild, .5) {
		t.Fatal("test lacks a willing payer and a reluctant recipient")
	}
	env.MaxDeals = 1
	env.DealFraction = .01
	env.PrivateBudget = .1
	unfunded := PrepareCouncilResponse(n, env)
	if len(unfunded.Trades) != 0 {
		t.Fatal("deal exceeded payer's private-consumption budget")
	}
	env.PrivateBudget = 500
	before := treeStates(n)
	proposal := PrepareCouncilResponse(n, env)
	if len(proposal.Trades) != 1 || !nodeClose(proposal.ExpectedChild, 1) || !reflect.DeepEqual(before, treeStates(n)) {
		t.Fatal("jointly profitable offer missing or committed speculatively")
	}
	offer := proposal.Trades[0]
	if offer.PayerGain <= 0 || offer.RecipientGain <= 0 || offer.ParentGain <= 0 || offer.SharedCashGain <= 0 || offer.Amount > .01*env.Fund*n.Children[offer.Payer].Mass {
		t.Fatalf("unfunded or nonconsensual trade: %+v", offer)
	}
	if !nodeClose(offer.PayerIncomingAfter-offer.PayerIncomingBefore, -offer.Amount) || !nodeClose(offer.RecipientIncomingAfter-offer.RecipientIncomingBefore, offer.Amount) {
		t.Fatal("trade is a free recipient bonus")
	}
	trial := nodeTreeInput(n, env, proposal.ExpectedChild, 0)
	withoutTrade := NodeUtilities(n.State, n.Rule, trial, env.Config, proposal.Choice.Mode, proposal.Choice.Target, proposal.Choice.Grant, proposal.Choice.Execution)
	if !nodeClose(proposal.Choice.Utilities[offer.Payer]-withoutTrade[offer.Payer], -proposal.Choice.Execution*offer.Amount/trial.Fund) {
		t.Fatal("parent paid conditional trade money in its failure branch")
	}
	if !nodeClose(offer.PayerGain, .5-offer.Amount/(env.Fund*n.Children[offer.Payer].Mass)) || !nodeClose(offer.RecipientGain, .5+offer.Amount/(env.Fund*n.Children[offer.Recipient].Mass)) {
		t.Fatal("child bilateral consent mixed conditional money with unconditional parent cash")
	}
	_, denied := EvaluateCouncil(n, env, false)
	if denied.TradeCount != 0 || denied.TradeDebit != 0 || denied.TradeCredit != 0 || denied.TradeNet != 0 || !reflect.DeepEqual(before, treeStates(n)) {
		t.Fatal("denied parent settled a conditional trade")
	}
	_, actual := EvaluateCouncil(n, env, true)
	if actual.TradeCount != 1 || actual.TradeDebit != actual.TradeCredit || actual.TradeNet != 0 || actual.TradeDebit <= 0 || !nodeClose(actual.Delivery, 1) || actual.CompensationRate != 0 {
		t.Fatalf("private redistribution created a fiscal transfer or lost ledger balance: %+v", actual)
	}
	// Both newly operating branches incur their real administrative costs.
	if !nodeClose(actual.OverheadRate, .005) {
		t.Fatal("trade-induced execution received free physical administration")
	}
}

func TestCouncilUnfundedProjectRollbackRetainsFundedGrant(t *testing.T) {
	build := func() (*Council, TreeEnvironment) {
		rules := []Rule{{S: .5, SE: .3, Tau: 2, Trigger: "near_threshold"}, {S: .5, SE: .3, Tau: 2, Trigger: "near_threshold"}}
		n, err := BuildCouncil(treeTestLeaves(4), 2, 2, "interest", rules, 7, 0, false, "largest")
		if err != nil {
			t.Fatal(err)
		}
		env := treeTestEnv(2, 0)
		env.Near = true
		env.Config.CompensationEnabled = false
		for mode := 0; mode < 3; mode++ {
			env.Values[1].BranchPV[mode] = [2]float64{10, 200}
		}
		treeEnableRootDraw(n, &env)
		return n, env
	}
	n, env := build()
	before := treeStates(n)
	_, z := EvaluateCouncil(n, env, true)
	if len(z.ProjectCommits) == 0 || !n.State.Active || n.State.Alignment == 0 {
		t.Fatal("test lacks a granted, conditionally productive project")
	}
	ReconcileCouncilFunding(&z, false)
	if z.UnfundedProjectCommits != len(z.ProjectCommits) {
		t.Fatal("missing unfunded project receipts")
	}
	for id, s := range treeStates(n) {
		old := before[id]
		if !reflect.DeepEqual(s.Control, old.Control) || s.Alignment != old.Alignment {
			t.Fatal("unfunded physical project changed next-year political control/alignment")
		}
		if !s.Active || s.Expiry != env.Year+2 {
			t.Fatal("funding reconciliation rolled back an already funded grant")
		}
	}
	count := z.UnfundedProjectCommits
	ReconcileCouncilFunding(&z, false)
	if z.UnfundedProjectCommits != count {
		t.Fatal("funding rollback applied twice")
	}
	funded, env := build()
	_, ok := EvaluateCouncil(funded, env, true)
	committed := treeStates(funded)
	ReconcileCouncilFunding(&ok, true)
	if ok.UnfundedProjectCommits != 0 || !reflect.DeepEqual(committed, treeStates(funded)) {
		t.Fatal("funded project's actual political transition was rolled back")
	}
}
