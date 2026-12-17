package main

import (
	"encoding/json"
	"fmt"
	"math"
	"reflect"
	"strings"
	"testing"
)

type plannerTestState struct {
	Year                       int
	Key                        string
	Rate                       float64
	ActualHidden, ActualFuture float64
}
type plannerTestView struct{ Rate float64 }

func plannerTestNear(t *testing.T, got, want, tol float64) {
	t.Helper()
	if math.IsNaN(got) || math.Abs(got-want) > tol {
		t.Fatalf("got %.17g want %.17g tolerance%g", got, want, tol)
	}
}

func plannerTestModel() RolloutModel {
	observe := func(state any, player int) (PlannerObservation, error) {
		s := state.(plannerTestState)
		return PlannerObservation{InformationKey: s.Key, GlobalYear: s.Year, Data: plannerTestView{Rate: s.Rate}}, nil
	}
	return RolloutModel{Players: 2, Discount: .97, Project: observe, Observe: observe,
		SampleBelief: func(view PlannerObservation, draws PlanningDraws) (any, error) {
			return plannerTestState{Year: view.GlobalYear, Key: view.InformationKey, Rate: view.Data.(plannerTestView).Rate}, nil
		},
		Features: func(view PlannerObservation) ([]float64, error) { return []float64{1}, nil },
		Step: func(state any, first *DecisionAction, ctx PlannerPolicyContext, draws PlanningDraws) (PlannerTransition, error) {
			s := state.(plannerTestState)
			if !ctx.FutureAmendments {
				return PlannerTransition{}, fmt.Errorf("future amendments were disabled")
			}
			if draws.GlobalYear() != s.Year {
				return PlannerTransition{}, fmt.Errorf("draw address has wrong global year")
			}
			n := FrozenUtilityNormalization()
			scale := n.InitialScale * math.Exp(n.LogGrowth*float64(s.Year))
			next := s
			next.Year++
			return PlannerTransition{NextState: next, CashEquivalentUtility: []float64{s.Rate * scale, 2 * s.Rate * scale}, PolicyID: "fixed_policy"}, nil
		}}
}

func plannerTestTail(value0, value1 float64) ContinuationPredictor {
	return ContinuationFunc(func(view PlannerObservation) ([]float64, error) { return []float64{value0, value1}, nil })
}

func plannerTestOptions(year int) RolloutOptions {
	return RolloutOptions{Horizon: 6, Paths: 4, Seed: 20261213, StartGlobalYear: year, DecisionKey: "world:c000/path:7/country:0/holder:3/year", CriticalValue: 3}
}

func plannerTestData() ([]PlannerObservation, []PlannerObservation) {
	train := []PlannerObservation{}
	hold := []PlannerObservation{}
	for i := 0; i < 4; i++ {
		train = append(train, PlannerObservation{InformationKey: fmt.Sprintf("train%d", i), GlobalYear: i * 3, Data: plannerTestView{Rate: 1}})
	}
	for i := 0; i < 2; i++ {
		hold = append(hold, PlannerObservation{InformationKey: fmt.Sprintf("hold%d", i), GlobalYear: 15 + i*3, Data: plannerTestView{Rate: 1}})
	}
	return train, hold
}

func plannerTestFitOptions() ContinuationFitOptions {
	return ContinuationFitOptions{Player: 0, Horizon: 6, Seed: 99, PathsPerState: 4, HoldoutPathsPerState: 4, Ridge: 1e-10, CriticalValue: 3}
}

func TestPlannerGlobalYearDeflationAndDiscountExactlyOnce(t *testing.T) {
	m := plannerTestModel()
	base := m.Step
	m.Step = func(s any, a *DecisionAction, c PlannerPolicyContext, d PlanningDraws) (PlannerTransition, error) {
		x, e := base(s, a, c, d)
		x.CashEquivalentUtility = []float64{100, 200}
		x.NonMonetaryUtility = []float64{1, 0}
		return x, e
	}
	state := plannerTestState{Year: 10, Key: "public", Rate: 1}
	opts := plannerTestOptions(10)
	r, err := EvaluateRollouts(m, state, 0, nil, plannerTestTail(7, 11), opts)
	if err != nil {
		t.Fatal(err)
	}
	want := 0.0
	w := 1.0
	for j := 0; j < 6; j++ {
		u, e := MoneyFlowUtility(100, 10+j, FrozenUtilityNormalization())
		if e != nil {
			t.Fatal(e)
		}
		want += w * (u + 1)
		w *= .97
	}
	want += w * 7
	plannerTestNear(t, r.Mean[0], want, 1e-12)
	if r.Horizon != 6 || r.StepEvaluations != 24 {
		t.Fatalf("incorrect bounded work receipt: %+v", r)
	}
}

func TestPlannerProjectsOnceAndNeverReceivesActualHiddenFuture(t *testing.T) {
	m := plannerTestModel()
	calls := 0
	project := m.Project
	m.Project = func(s any, p int) (PlannerObservation, error) { calls++; return project(s, p) }
	m.SampleBelief = func(v PlannerObservation, d PlanningDraws) (any, error) {
		return plannerTestState{Year: v.GlobalYear, Key: v.InformationKey, Rate: v.Data.(plannerTestView).Rate, ActualHidden: d.Uniform("belief", "other_holder", 0)}, nil
	}
	base := m.Step
	m.Step = func(s any, a *DecisionAction, c PlannerPolicyContext, d PlanningDraws) (PlannerTransition, error) {
		x, e := base(s, a, c, d)
		v := s.(plannerTestState)
		n := FrozenUtilityNormalization()
		x.CashEquivalentUtility[0] += v.ActualHidden * n.InitialScale * math.Exp(n.LogGrowth*float64(v.Year))
		return x, e
	}
	// The observation key remains the permitted view even though its sampled
	// latent population realization changes the private forecast.
	m.Observe = func(s any, p int) (PlannerObservation, error) {
		x := s.(plannerTestState)
		return PlannerObservation{InformationKey: x.Key, GlobalYear: x.Year, Data: plannerTestView{Rate: x.Rate}}, nil
	}
	a := plannerTestState{Year: 0, Key: "same_permitted_view", Rate: 1, ActualHidden: -999, ActualFuture: -999}
	b := a
	b.ActualHidden = 999
	b.ActualFuture = 999
	opts := plannerTestOptions(0)
	x, err := EvaluateRollouts(m, a, 0, nil, plannerTestTail(0, 0), opts)
	if err != nil {
		t.Fatal(err)
	}
	y, err := EvaluateRollouts(m, b, 0, nil, plannerTestTail(0, 0), opts)
	if err != nil {
		t.Fatal(err)
	}
	if calls != 2 || !reflect.DeepEqual(x.PathValues, y.PathValues) {
		t.Fatalf("hidden actual state affected the planner or projection repeated: calls%d", calls)
	}
	if !strings.Contains(x.Namespace, "planning") || x.UsesRealizedFuture {
		t.Fatalf("wrong stochastic namespace: %+v", x)
	}
}

func TestPlannerCandidateBranchesUseSameAddressedDraws(t *testing.T) {
	m := plannerTestModel()
	base := m.Step
	m.Step = func(s any, a *DecisionAction, c PlannerPolicyContext, d PlanningDraws) (PlannerTransition, error) {
		x, e := base(s, a, c, d)
		state := s.(plannerTestState)
		n := FrozenUtilityNormalization()
		scale := n.InitialScale * math.Exp(n.LogGrowth*float64(state.Year))
		x.CashEquivalentUtility[0] += scale * d.Normal("return_noise", "holder0", 0)
		if a != nil && a.ID == "gain" {
			x.CashEquivalentUtility[0] += scale
		}
		return x, e
	}
	state := plannerTestState{Year: 0, Key: "view", Rate: 1}
	opts := plannerTestOptions(0)
	opts.Paths = 16
	a, err := EvaluateRollouts(m, state, 0, &DecisionAction{ID: "retain"}, plannerTestTail(0, 0), opts)
	if err != nil {
		t.Fatal(err)
	}
	b, err := EvaluateRollouts(m, state, 0, &DecisionAction{ID: "gain"}, plannerTestTail(0, 0), opts)
	if err != nil {
		t.Fatal(err)
	}
	for i := range a.PathValues {
		plannerTestNear(t, b.PathValues[i][0]-a.PathValues[i][0], 1, 2e-14)
	}
}

func TestPlannerRejectsMissingTailInformationAndFutureYear(t *testing.T) {
	m := plannerTestModel()
	state := plannerTestState{Year: 0, Key: "view", Rate: 1}
	opts := plannerTestOptions(0)
	if _, e := EvaluateRollouts(m, state, 0, nil, nil, opts); e == nil {
		t.Fatal("implicit zero terminal value accepted")
	}
	state.Key = ""
	if _, e := EvaluateRollouts(m, state, 0, nil, plannerTestTail(0, 0), opts); e == nil {
		t.Fatal("empty permitted information key accepted")
	}
	state.Key = "view"
	state.Year = 1
	if _, e := EvaluateRollouts(m, state, 0, nil, plannerTestTail(0, 0), opts); e == nil {
		t.Fatal("projection leaked a future global year")
	}
	state.Year = 0
	base := m.Step
	m.Step = func(s any, a *DecisionAction, c PlannerPolicyContext, d PlanningDraws) (PlannerTransition, error) {
		x, e := base(s, a, c, d)
		next := x.NextState.(plannerTestState)
		next.Year++
		x.NextState = next
		return x, e
	}
	if _, e := EvaluateRollouts(m, state, 0, nil, plannerTestTail(0, 0), opts); e == nil {
		t.Fatal("a rollout skipped a global year")
	}
}

func TestPlannerBudgetReceiptsAndAmendmentsInEveryBranch(t *testing.T) {
	m := plannerTestModel()
	base := m.Step
	forced := 0
	steps := 0
	m.Step = func(s any, a *DecisionAction, c PlannerPolicyContext, d PlanningDraws) (PlannerTransition, error) {
		steps++
		if a != nil {
			forced++
		}
		if !c.FutureAmendments || c.PolicyIterationCap != 20 {
			t.Fatal("bad future policy context")
		}
		x, e := base(s, a, c, d)
		x.MaxAnnualCandidates = 129
		return x, e
	}
	opts := plannerTestOptions(0)
	state := plannerTestState{Year: 0, Key: "view", Rate: 1}
	if _, e := EvaluateRollouts(m, state, 0, &DecisionAction{ID: "reform"}, plannerTestTail(0, 0), opts); e == nil {
		t.Fatal("ordinary128-candidate cap ignored")
	}
	opts.RefineCandidates = true
	forced = 0
	steps = 0
	if _, e := EvaluateRollouts(m, state, 0, &DecisionAction{ID: "reform"}, plannerTestTail(0, 0), opts); e != nil {
		t.Fatal(e)
	}
	if forced != opts.Paths || steps != opts.Paths*opts.Horizon {
		t.Fatalf("first action repeated or future branch omitted: forced%d steps%d", forced, steps)
	}
}

func TestPlannerIndependentBellmanFitsRecoverStationaryValue(t *testing.T) {
	m := plannerTestModel()
	train, hold := plannerTestData()
	pair, err := FitContinuationPair(m, train, hold, plannerTestFitOptions())
	if err != nil {
		t.Fatal(err)
	}
	if !pair.GatePassed {
		t.Fatalf("constant normalized flow should pass independent continuation checks: %+v", pair)
	}
	if _, e := json.Marshal(pair); e != nil {
		t.Fatalf("continuation coefficients/audit receipt cannot be persisted: %v", e)
	}
	for _, fit := range pair.Fits {
		if fit.Status != "fit_converged" || fit.Iterations < 2 || fit.Iterations > 20 {
			t.Fatalf("unjustified convergence receipt: %+v", fit)
		}
		v, e := fit.Model.Predict(hold[0])
		if e != nil {
			t.Fatal(e)
		}
		plannerTestNear(t, v[0], 1/(1-.97), 2e-6)
		plannerTestNear(t, v[1], 2/(1-.97), 4e-6)
		if fit.MaxHoldoutRelativeResidual > .005 {
			t.Fatal("held-out Bellman residual failed")
		}
	}
}

func TestPlannerHoldoutAndCriticalValueAreRealGates(t *testing.T) {
	m := plannerTestModel()
	train, hold := plannerTestData()
	opts := plannerTestFitOptions()
	for i := range hold {
		hold[i].Data = plannerTestView{Rate: 10}
	}
	pair, e := FitContinuationPair(m, train, hold, opts)
	if e != nil {
		t.Fatal(e)
	}
	if pair.GatePassed || pair.Fits[0].MaxHoldoutRelativeResidual <= .005 {
		t.Fatal("inadequate features passed an independent holdout")
	}
	_, hold = plannerTestData()
	opts.CriticalValue = 0
	pair, e = FitContinuationPair(m, train, hold, opts)
	if e != nil {
		t.Fatal(e)
	}
	if pair.GatePassed {
		t.Fatal("successful linear solves cannot pass without a declared audit critical value")
	}
}

func TestPlannerFitNamespacesAndHoldoutPathsAreIndependent(t *testing.T) {
	m := plannerTestModel()
	base := m.Step
	names := map[string]bool{}
	firstDraw := map[string]float64{}
	m.Step = func(s any, a *DecisionAction, c PlannerPolicyContext, d PlanningDraws) (PlannerTransition, error) {
		x, e := base(s, a, c, d)
		names[d.Namespace()] = true
		if _, ok := firstDraw[d.Namespace()]; !ok {
			firstDraw[d.Namespace()] = d.Uniform("return", "holder0", 0)
		}
		n := FrozenUtilityNormalization()
		year := s.(plannerTestState).Year
		scale := n.InitialScale * math.Exp(n.LogGrowth*float64(year))
		x.CashEquivalentUtility[0] += scale * (d.Uniform("return", "holder0", 0) - .5)
		return x, e
	}
	train, hold := plannerTestData()
	_, e := FitContinuationPair(m, train, hold, plannerTestFitOptions())
	if e != nil {
		t.Fatal(e)
	}
	if len(names) != 4 {
		t.Fatalf("two training and two held-out namespaces required: %v", names)
	}
	seen := map[float64]bool{}
	for namespace, x := range firstDraw {
		if !strings.Contains(namespace, "planning") || seen[x] {
			t.Fatalf("planning streams aliased: %v", firstDraw)
		}
		seen[x] = true
	}
}

func TestPlannerTrainingAndHoldoutStatesCannotOverlap(t *testing.T) {
	m := plannerTestModel()
	train, _ := plannerTestData()
	if _, e := FitContinuationPair(m, train, train, plannerTestFitOptions()); e == nil {
		t.Fatal("training states reused as independent holdout states")
	}
}

func TestPlannerFitPolicyCycleIsUnresolved(t *testing.T) {
	m := plannerTestModel()
	base := m.Step
	m.Step = func(s any, a *DecisionAction, c PlannerPolicyContext, d PlanningDraws) (PlannerTransition, error) {
		x, e := base(s, a, c, d)
		v, ve := c.Continuation.Predict(c.Observation)
		if ve != nil {
			return x, ve
		}
		if v[0] > 0 {
			x.CashEquivalentUtility[0] *= -1
			x.PolicyID = "negative_policy"
		} else {
			x.PolicyID = "positive_policy"
		}
		return x, e
	}
	train, hold := plannerTestData()
	pair, e := FitContinuationPair(m, train, hold, plannerTestFitOptions())
	if e != nil {
		t.Fatal(e)
	}
	if pair.GatePassed || pair.Fits[0].Status != "policy_cycle_detected" {
		t.Fatalf("policy/value oscillation was hidden: %+v", pair)
	}
}

func TestPlannerFitIterationCapIsNotConvergence(t *testing.T) {
	m := plannerTestModel()
	train, hold := plannerTestData()
	opts := plannerTestFitOptions()
	opts.MaxIterations = 1
	pair, e := FitContinuationPair(m, train, hold, opts)
	if e != nil {
		t.Fatal(e)
	}
	if pair.GatePassed || pair.Fits[0].Status != "iteration_cap" {
		t.Fatalf("one fitted update cannot certify policy stability: %+v", pair)
	}
	opts.MaxIterations = 21
	if _, e = FitContinuationPair(m, train, hold, opts); e == nil {
		t.Fatal("fit policy-iteration cap exceeded20")
	}
}

func TestPlannerAuditPairsFitsAndDoubledHorizon(t *testing.T) {
	m := plannerTestModel()
	train, hold := plannerTestData()
	pair, e := FitContinuationPair(m, train, hold, plannerTestFitOptions())
	if e != nil {
		t.Fatal(e)
	}
	state := plannerTestState{Year: 20, Key: "audit_view", Rate: 1}
	opts := plannerTestOptions(20)
	audit, e := AuditPlannerValue(m, state, 0, nil, pair, opts)
	if e != nil {
		t.Fatal(e)
	}
	if !audit.GatePassed || audit.Primary.Horizon != 6 || audit.DoubledHorizon.Horizon != 12 {
		t.Fatalf("constant normalized continuation should pass the doubled-H test: %+v", audit)
	}
	plannerTestNear(t, audit.Primary.Mean[0], 1/(1-.97), 2e-6)
	if audit.MaxRelativeFitChange > .005 || audit.MaxRelativeHorizonChange > .005 {
		t.Fatal("unexpected continuation audit change")
	}
}

func TestPlannerAuditRejectsMeaningfulTailDisagreement(t *testing.T) {
	m := plannerTestModel()
	train, hold := plannerTestData()
	pair, e := FitContinuationPair(m, train, hold, plannerTestFitOptions())
	if e != nil {
		t.Fatal(e)
	}
	// The independent rollout audit must catch disagreement even if a stale
	// upstream receipt incorrectly says the pair was accepted.
	pair.Fits[1].Model.Coefficients[0][0] += 10
	audit, e := AuditPlannerValue(m, plannerTestState{Year: 0, Key: "audit_view", Rate: 1}, 0, nil, pair, plannerTestOptions(0))
	if e != nil {
		t.Fatal(e)
	}
	if audit.GatePassed || audit.MaxRelativeFitChange <= .005 {
		t.Fatal("material continuation-fit disagreement accepted")
	}
}

func TestPlannerHorizonCatalogAndFiniteFlowValidation(t *testing.T) {
	m := plannerTestModel()
	state := plannerTestState{Year: 0, Key: "view", Rate: 1}
	opts := plannerTestOptions(0)
	opts.Horizon = 2
	if _, e := EvaluateRollouts(m, state, 0, nil, plannerTestTail(0, 0), opts); e == nil {
		t.Fatal("undeclared main horizon accepted")
	}
	opts.Horizon = 48
	if _, e := EvaluateRollouts(m, state, 0, nil, plannerTestTail(0, 0), opts); e == nil {
		t.Fatal("doubled horizon accepted as a main horizon")
	}
	opts.AllowDoubledHorizon = true
	opts.PolicyHorizon = 24
	if _, e := EvaluateRollouts(m, state, 0, nil, plannerTestTail(0, 0), opts); e != nil {
		t.Fatal(e)
	}
	base := m.Step
	m.Step = func(s any, a *DecisionAction, c PlannerPolicyContext, d PlanningDraws) (PlannerTransition, error) {
		x, e := base(s, a, c, d)
		x.CashEquivalentUtility[0] = math.Inf(1)
		return x, e
	}
	if _, e := EvaluateRollouts(m, state, 0, nil, plannerTestTail(0, 0), opts); e == nil {
		t.Fatal("nonfinite annual flow accepted")
	}
}

func TestPlannerPosteriorCannotRewriteKnownFacts(t *testing.T) {
	m := plannerTestModel()
	m.SampleBelief = func(v PlannerObservation, d PlanningDraws) (any, error) {
		return plannerTestState{Year: v.GlobalYear, Key: v.InformationKey, Rate: v.Data.(plannerTestView).Rate + 1}, nil
	}
	if _, e := EvaluateRollouts(m, plannerTestState{Year: 0, Key: "known", Rate: 1}, 0, nil, plannerTestTail(0, 0), plannerTestOptions(0)); e == nil {
		t.Fatal("posterior sampler rewrote observable facts while retaining an old information key")
	}
}

func TestPlannerStalledFitStopsWithoutRepeatingIdenticalWork(t *testing.T) {
	m := plannerTestModel()
	m.Features = func(v PlannerObservation) ([]float64, error) { return []float64{0}, nil }
	train, hold := plannerTestData()
	pair, e := FitContinuationPair(m, train, hold, plannerTestFitOptions())
	if e != nil {
		t.Fatal(e)
	}
	if pair.GatePassed || pair.Fits[0].Status != "fit_stalled" || pair.Fits[0].Iterations != 2 {
		t.Fatalf("unchanged inadequate fit should stop unresolved, not waste20 repeated iterations: %+v", pair)
	}
}

func TestPlannerDoubledAuditKeepsBehavioralForesight(t *testing.T) {
	m := plannerTestModel()
	base := m.Step
	m.Step = func(s any, a *DecisionAction, c PlannerPolicyContext, d PlanningDraws) (PlannerTransition, error) {
		if c.ForesightHorizon != 6 {
			return PlannerTransition{}, fmt.Errorf("doubled numerical rollout changed the actors' fixed behavioral foresight to%d", c.ForesightHorizon)
		}
		return base(s, a, c, d)
	}
	train, hold := plannerTestData()
	pair, e := FitContinuationPair(m, train, hold, plannerTestFitOptions())
	if e != nil {
		t.Fatal(e)
	}
	r, e := AuditPlannerValue(m, plannerTestState{Year: 0, Key: "same_policy", Rate: 1}, 0, nil, pair, plannerTestOptions(0))
	if e != nil {
		t.Fatal(e)
	}
	if !r.GatePassed || r.DoubledHorizon.Horizon != 12 {
		t.Fatalf("doubled-H audit failed to retain the same future policy: %+v", r)
	}
}

func TestPlannerPreservesUnresolvedFuturePolicyDiagnostics(t *testing.T) {
	m := plannerTestModel()
	base := m.Step
	m.Step = func(s any, a *DecisionAction, c PlannerPolicyContext, d PlanningDraws) (PlannerTransition, error) {
		x, e := base(s, a, c, d)
		x.UnresolvedPolicy = true
		x.MaxRelativeDeviation = .1
		return x, e
	}
	result, e := EvaluateRollouts(m, plannerTestState{Year: 0, Key: "unresolved", Rate: 1}, 0, nil, plannerTestTail(0, 0), plannerTestOptions(0))
	if e != nil {
		t.Fatal(e)
	}
	if result.UnresolvedPolicySteps != 24 || result.MaxRelativePolicyDeviation != .1 {
		t.Fatal("rollout discarded known future-policy nonconvergence")
	}
	train, hold := plannerTestData()
	pair, e := FitContinuationPair(m, train, hold, plannerTestFitOptions())
	if e != nil {
		t.Fatal(e)
	}
	if pair.GatePassed || pair.Fits[0].UnresolvedPolicySamples == 0 {
		t.Fatal("an accurate conditional value fit certified an unresolved policy")
	}
}
