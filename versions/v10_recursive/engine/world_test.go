package main

import (
	"math"
	"reflect"
	"testing"
)

func TestParentValuesZeroChargeMatchExistingPhysicalBranches(t *testing.T) {
	m, w, err := NewReferencePhysicalModel(physicsReferencePath(t), 60)
	if err != nil {
		t.Fatal(err)
	}
	align, skill := []float64{.3, .6, .1}, []float64{.9, .8, 1}
	for _, grant := range []bool{false, true} {
		for _, delivery := range []float64{1, .4} {
			want, err := m.ValuesDelivery(w, 0, 0, align, skill, grant, delivery)
			if err != nil {
				t.Fatal(err)
			}
			got, err := m.ValuesDeliveryUnderParent(w, 0, 0, align, skill, grant, -1, false, 3, delivery)
			if err != nil {
				t.Fatal(err)
			}
			if !physicsNear(got.Baseline, want.Baseline) || !physicsNear(got.Fund, want.Fund) {
				t.Fatal("zero parent terms changed baseline or fund")
			}
			for mode := 0; mode < 3; mode++ {
				for branch := 0; branch < 2; branch++ {
					if !physicsNear(got.BranchPV[mode][branch], want.BranchPV[mode][branch]) || !physicsNear(got.Transfer[mode][branch], want.Transfer[mode][branch]) || got.Productive[mode][branch] != want.Productive[mode][branch] {
						t.Fatalf("zero-charge parent branch differs: mode%d branch%d got%g want%g", mode, branch, got.BranchPV[mode][branch], want.BranchPV[mode][branch])
					}
				}
			}
		}
	}
}

func TestParentChargesReduceLocalBudgetAndNeverBecomeLocalCompensation(t *testing.T) {
	m, w, err := NewPhysicalModel(physicsReferencePath(t), []float64{1}, 60)
	if err != nil {
		t.Fatal(err)
	}
	plain, err := m.ValuesUnderParent(w, 0, 0, []float64{1}, []float64{1}, false, -1, false, 2)
	if err != nil {
		t.Fatal(err)
	}
	charged, audit, err := m.valuesUnderParentAudited(w, 0, 0, []float64{1}, []float64{1}, false, 1, true, 2, 1)
	if err != nil {
		t.Fatal(err)
	}
	if charged.Transfer[0][1] != 0 || audit.BaselineParentRefund <= 0 || !audit.RefundConstant() {
		t.Fatal("world payment was reused as a local mode0 compensation or depends on local vote")
	}
	if physicsNear(charged.BranchPV[0][1], plain.BranchPV[0][1]) {
		t.Fatal("country valued its project before parent reduced the investable budget")
	}
	terms, _ := parentFiscalTerms(m, 1, true, 2)
	a := PhysicalActions{Modes: []int{0}, Accepted: []bool{true}, Executed: []bool{true}, Align: []float64{1}, Skill: []float64{1}, PreFeeRate: []float64{terms.GrantFee}, PreOverheadRate: []float64{terms.Overhead}, PreCompRate: []float64{terms.Compensation}}
	step, err := m.Step(w, 0, a)
	if err != nil {
		t.Fatal(err)
	}
	base, err := m.Step(w, 0, PhysicalActions{Modes: []int{0}, Align: []float64{1}, Skill: []float64{1}})
	if err != nil {
		t.Fatal(err)
	}
	if step.J[0] >= base.J[0] || step.PreTransfer[0] <= 0 || step.PreFee[0] <= 0 {
		t.Fatal("passed parent contract did not debit the real project budget")
	}
}

func TestParentRefundIndependentOfLocalGrantAtTightDebtBudget(t *testing.T) {
	m, w, err := NewPhysicalModel(physicsReferencePath(t), []float64{1}, 60)
	if err != nil {
		t.Fatal(err)
	}
	// Debt service consumes 90% of the current fund. After amortization the
	// remaining external debt is below the frozen cap. Parent terms leave
	// .0175*B0 for a .02*B0 local grant, so the local grant must be capped.
	fund := m.Country[0][0] * m.Constants[0]
	w.Stocks[0][StockLE] = .90 * fund / (m.Constants[6] + m.Constants[5])
	if (1-m.Constants[6])*w.Stocks[0][StockLE]/m.Country[0][0] >= m.Constants[8] {
		t.Fatal("stress fixture remains above the post-amortization debt cap")
	}
	without, a, err := m.valuesUnderParentAudited(w, 0, 0, []float64{1}, []float64{1}, false, 1, true, 2, 1)
	if err != nil {
		t.Fatal(err)
	}
	with, b, err := m.valuesUnderParentAudited(w, 0, 0, []float64{1}, []float64{1}, true, 1, true, 2, 1)
	if err != nil {
		t.Fatal(err)
	}
	if a.BaselineParentRefund <= 0 || !a.RefundConstant() || !b.RefundConstant() || a.BaselineParentRefund != b.BaselineParentRefund {
		t.Fatalf("national grant preempted the senior world contract: %+v %+v", a, b)
	}
	if with.Fund != without.Fund {
		t.Fatal("national fee created a second project fund")
	}
}

func TestParentAlignmentAppliesToAllRivalCurrentBranches(t *testing.T) {
	m, w, err := NewReferencePhysicalModel(physicsReferencePath(t), 60)
	if err != nil {
		t.Fatal(err)
	}
	align, skill := []float64{.3, .6, .1}, []float64{.9, .8, 1}
	got, _, err := m.valuesUnderParentContext(w, 0, 0, align, skill, false, 0, false, 2, 1, .4)
	if err != nil {
		t.Fatal(err)
	}
	terms, _ := parentFiscalTerms(m, 0, false, 2)
	a := PhysicalActions{Modes: []int{3, 1, 1}, Accepted: []bool{false, true, true}, Executed: []bool{false, true, true}, Align: []float64{.3 * .4, .85 * .4, .35 * .4}, Skill: skill, PreFeeRate: []float64{0, 0, 0}, PreOverheadRate: []float64{terms.Overhead, terms.Overhead, terms.Overhead}, PreCompRate: []float64{0, 0, 0}}
	pause, err := m.Step(w, 0, a)
	if err != nil {
		t.Fatal(err)
	}
	future, err := m.Continuation(pause.Next, 1, m.Horizon-1, []float64{.3, .85, .35}, skill)
	if err != nil {
		t.Fatal(err)
	}
	want := pause.C[0] - pause.PreTransfer[0] + m.Discount*future[0]
	if !physicsNear(got.Baseline, want) {
		t.Fatal("national best response used full rival alignment while actual parent scales every country")
	}
}

func worldTestEnvironment(t *testing.T) (*PhysicalModel, World, NodeState, Rule, WorldPlanningEnvironment) {
	t.Helper()
	m, w, err := NewPhysicalModel(physicsReferencePath(t), []float64{.6, .3, .1}, 60)
	if err != nil {
		t.Fatal(err)
	}
	state, err := NewNodeState([]float64{.6, .3, .1}, []float64{.6, .3, .1}, 0)
	if err != nil {
		t.Fatal(err)
	}
	state.Alignment = .6
	state.Skill = .9
	cfg := DefaultNodeConfig()
	cfg.Influence = 0
	cfg.OfficeValue = 0
	cfg.Sigma = 0
	cfg.Beta = 0
	env := WorldPlanningEnvironment{Year: 0, ParentLayers: 2, Config: cfg, Input: NodeInput{E0: [3]float64{1, 1, 1}, Noise: []float64{0, 0, 0}, NearThreshold: true}, Alignment: []float64{1, 1, .3}, Competence: []float64{.9, .8, .7}}
	for j := 0; j < 2; j++ {
		root, err := BuildCouncil([]Leaf{{ID: uint64(100 + j), Weight: 1, Interest: j}}, 1, 2, "interest", treeTestRules(1), 7, 0, false, "largest")
		if err != nil {
			t.Fatal(err)
		}
		root.State.Alignment = 1
		env.Roots = append(env.Roots, root)
		env.Envs = append(env.Envs, TreeEnvironment{Year: 0, Seed: 7, CountryID: uint64(900 + j), Depth: 1, CostLayers: 2, Fund: m.Constants[0] * m.Country[j][0], Output: m.Country[j][0], Config: cfg})
	}
	rule := Rule{S: .5, SE: .3, Tau: 2, Trigger: "near_threshold"}
	return m, w, state, rule, env
}

func TestWorldPlanningRevaluesEachParentAndKeepsMatchingJointResponse(t *testing.T) {
	m, w, state, rule, env := worldTestEnvironment(t)
	env.ExactLocalValues = true
	stateBefore, worldBefore := state.Clone(), w.Clone()
	before := make([]map[uint64]NodeState, len(env.Roots))
	for j, r := range env.Roots {
		before[j] = treeStates(r)
	}
	calls := 0
	env.BaseActionsForPlan = func(mode int, grant bool, charged [][2]PhysicalValues) (PhysicalActions, error) {
		calls++
		if len(charged) != 2 {
			t.Fatal("conditional residual closure missing charged national values")
		}
		a := PhysicalActions{Modes: []int{3, 3, 0}, Accepted: []bool{false, false, mode != 2}, Executed: []bool{false, false, mode != 2}, Align: []float64{0, 0, .4}, Skill: []float64{.9, .8, .7}, Fees: []float64{0, 0, .001}, OverheadRate: []float64{0, 0, .005}, CompRate: []float64{0, 0, 0}}
		if mode == 2 {
			a.Modes[2] = 3
			a.Align[2] = 0
		}
		return a, nil
	}
	prepared, err := PrepareWorldPlan(m, w, state, rule, env)
	if err != nil {
		t.Fatal(err)
	}
	if calls != 6 {
		t.Fatalf("world candidate plans=%d, want all 3 modes x 2 grant choices", calls)
	}
	if !reflect.DeepEqual(state, stateBefore) || !reflect.DeepEqual(w, worldBefore) {
		t.Fatal("planning mutated incumbent or physical stocks")
	}
	for j, r := range env.Roots {
		if !reflect.DeepEqual(treeStates(r), before[j]) {
			t.Fatal("candidate parent planning committed a child transition")
		}
	}
	if physicsNear(prepared.Plans[0][0].CountryValues[0][0].BranchPV[0][1], prepared.Plans[0][2].CountryValues[0][0].BranchPV[0][1]) {
		t.Fatal("countries reused an uncharged cached response for every parent mode")
	}
	for g := 0; g < 2; g++ {
		for mode := 0; mode < 3; mode++ {
			p := prepared.Plans[g][mode]
			if p == nil || p.Mode != mode || p.Grant != (g == 1) {
				t.Fatal("missing candidate-specific response plan")
			}
			if !nodeClose(p.NextAlignment, .85) || !nodeClose(p.ProjectedActions.Skill[2], .63) {
				t.Fatal("world skill was omitted or applied twice to residual economy")
			}
			wantRest := .4 * .85
			if mode == 2 {
				wantRest = 0
			}
			if !nodeClose(p.ProjectedActions.Align[2], wantRest) {
				t.Fatal("residual delivery did not receive exactly one common parent factor")
			}
			for branch := 0; branch < 2; branch++ {
				cash, refund := 0., 0.
				for j := 0; j < m.N; j++ {
					cash += prepared.Input.ActorCash[g][mode][branch][j]
					refund += prepared.Input.ActorTransferRefund[g][mode][branch][j]
				}
				if !physicsNear(cash, prepared.Input.Values[g].BranchPV[mode][branch]) || !physicsNear(refund, prepared.Input.Values[g].Transfer[mode][branch]) {
					t.Fatal("world cash claims do not close to the simultaneous physical budget")
				}
			}
			if p.MaxRefundDeviation > 1e-10 {
				t.Fatal("senior parent compensation varied across national decisions")
			}
		}
	}
	if !prepared.Choice.Passed || prepared.Selected == nil {
		t.Fatalf("fixture needs a selected world proposal, got %+v", prepared.Choice)
	}
	selected := prepared.Selected
	if selected.Mode != prepared.Choice.Mode || selected.Grant != prepared.Choice.Grant {
		t.Fatal("world selected a different plan from the stored child responses")
	}
	for j, root := range env.Roots {
		replay := PrepareCouncilResponse(root, selected.Envs[j])
		if !reflect.DeepEqual(replay, selected.Responses[j]) {
			t.Fatal("selected country response came from another parent mode/grant cache")
		}
	}
}

func TestWorldProjectionIncludesAllConditionalTreeCosts(t *testing.T) {
	n, err := BuildCouncil(treeTestLeaves(2), 2, 2, "interest", treeTestRules(2), 7, 0, false, "largest")
	if err != nil {
		t.Fatal(err)
	}
	r := &CouncilResponse{Choice: NodeChoice{Passed: true, Execution: .5}, Overhead: .01, Transfer: .02, GrantFee: .003, Children: []*CouncilResponse{{Choice: NodeChoice{Passed: true, Execution: .2}, Overhead: .04, Transfer: .03, GrantFee: .005}, {Choice: NodeChoice{Passed: true, Execution: .9}, Overhead: .06, Transfer: .07, GrantFee: .009}}}
	o, c, f := projectedCouncilCosts(n, r, 1)
	if !nodeClose(o, .01+.5*(.04+.06)) || !nodeClose(c, .02+.5*(.03+.07)) || !nodeClose(f, .003+.5*(.005+.009)) {
		t.Fatal("parent planning ignored descendants' expenses or conditioned their cost on their own technical success")
	}
}

func TestWorldPlannerRequiresEveryResidualEconomicAction(t *testing.T) {
	m, w, s, r, env := worldTestEnvironment(t)
	if _, err := PrepareWorldPlan(m, w, s, r, env); err == nil {
		t.Fatal("world planner silently invented execution for unrepresented economies")
	}
}

func TestParentCurrentCostsDoNotCreateAssets(t *testing.T) {
	m, w, err := NewPhysicalModel(physicsReferencePath(t), []float64{.7, .3}, 60)
	if err != nil {
		t.Fatal(err)
	}
	before := w.Clone()
	v, _, err := m.valuesUnderParentContext(w, 0, 0, []float64{.2, .6}, []float64{1, .8}, true, 1, true, 3, .4, .7)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(w, before) || v.Fund != m.Constants[0]*m.Country[0][0] {
		t.Fatal("conditional parent game changed original stocks or created a second treasury")
	}
	for _, row := range v.BranchPV {
		for _, cash := range row {
			if math.IsNaN(cash) || math.IsInf(cash, 0) {
				t.Fatal("nonfinite parent-conditioned private cash")
			}
		}
	}
}
