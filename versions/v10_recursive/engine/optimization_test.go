package main

import (
	"errors"
	"math"
	"reflect"
	"testing"
)

func TestDeliveryMemoUsesAllFloatBitsAndGrant(t *testing.T) {
	memo := newPhysicalDeliveryMemo(true, func(a, s float64, g bool, d float64) (PhysicalValues, ParentValuationAudit, error) {
		v := PhysicalValues{Baseline: a, Fund: s}
		v.BranchPV[0][0] = d
		v.Productive[0][0] = g
		return v, ParentValuationAudit{Fund: d}, nil
	})
	keys := []struct {
		a, s, d float64
		g       bool
	}{
		{0, .8, .4, false}, {math.Copysign(0, -1), .8, .4, false},
		{math.Nextafter(0, 1), .8, .4, false},
		{0, math.Nextafter(.8, 1), .4, false},
		{0, .8, math.Nextafter(.4, 1), false}, {0, .8, .4, true},
	}
	for _, k := range keys {
		first, a, err := memo.Value(k.a, k.s, k.g, k.d)
		if err != nil {
			t.Fatal(err)
		}
		second, b, err := memo.Value(k.a, k.s, k.g, k.d)
		if err != nil {
			t.Fatal(err)
		}
		parentAssertBitwiseValues(t, first, second, a, b)
	}
	if memo.Calls != len(keys) || memo.Hits != len(keys) {
		t.Fatalf("distinct IEEE coordinates were merged: calls=%d hits=%d", memo.Calls, memo.Hits)
	}
}

func TestDeliveryMemoNeverCachesErrors(t *testing.T) {
	want := errors.New("physical evaluation failed")
	memo := newPhysicalDeliveryMemo(true, func(a, s float64, g bool, d float64) (PhysicalValues, ParentValuationAudit, error) {
		return PhysicalValues{}, ParentValuationAudit{}, want
	})
	for i := 0; i < 2; i++ {
		if _, _, err := memo.Value(.2, .8, false, 1); err != want {
			t.Fatal("error was replaced")
		}
	}
	if memo.Calls != 2 || memo.Hits != 0 || len(memo.entries) != 0 {
		t.Fatal("failed counterfactual was cached")
	}
}

func deliveryMemoFixture(t testing.TB, n int) (*PhysicalModel, World, []float64, []float64) {
	t.Helper()
	q := make([]float64, n)
	for j := range q {
		q[j] = float64(j + 1)
	}
	m, w, err := NewPhysicalModel(physicsReferencePath(t), normalizeWeights(q), 60)
	if err != nil {
		t.Fatal(err)
	}
	a, s := make([]float64, n), make([]float64, n)
	for j := range q {
		a[j] = float64(j%5) / 4
		s[j] = .7 + .15*float64(j%3)
		w.Previous[j] = j % 3
		w.Stocks[j][StockLE] = .9 * m.Country[j][0] * m.Constants[0] / (m.Constants[6] + m.Constants[5])
	}
	return m, w, a, s
}

func TestDeliveryMemoBitwisePhysicalBranchesAndScopedContexts(t *testing.T) {
	for _, n := range []int{3, 232} {
		m, w, a, s := deliveryMemoFixture(t, n)
		focal := n / 3
		before := w.Clone()
		for _, parent := range []bool{false, true} {
			var cached, original *physicalDeliveryMemo
			if parent {
				cached = parentDeliveryMemo(m, w, 0, focal, a, s, 1, true, 2, .7, true)
				original = parentDeliveryMemo(m, w, 0, focal, a, s, 1, true, 2, .7, false)
			} else {
				cached = independentDeliveryMemo(m, w, 0, focal, a, s, true)
				original = independentDeliveryMemo(m, w, 0, focal, a, s, false)
			}
			for _, grant := range []bool{false, true} {
				for _, delivery := range []float64{0, .35, 1} {
					for repeat := 0; repeat < 2; repeat++ {
						got, ga, err := cached.Value(.4, .85, grant, delivery)
						if err != nil {
							t.Fatal(err)
						}
						want, wa, err := original.Value(.4, .85, grant, delivery)
						if err != nil {
							t.Fatal(err)
						}
						parentAssertBitwiseValues(t, got, want, ga, wa)
					}
				}
			}
			if cached.Calls != 6 || cached.Hits != 6 || original.Calls != 12 || original.Hits != 0 {
				t.Fatal("unexpected physical call reuse")
			}
		}
		if !reflect.DeepEqual(before, w) {
			t.Fatal("memo changed physical input stocks")
		}
	}
}

func TestDeliveryMemoFreezesContextAndDoesNotLeakAcrossCalls(t *testing.T) {
	m, w, a, s := deliveryMemoFixture(t, 3)
	originalWorld, originalA, originalS := w.Clone(), append([]float64(nil), a...), append([]float64(nil), s...)
	memo := independentDeliveryMemo(m, w, 0, 0, a, s, true)
	w.Stocks[1][StockK] *= 1.1
	a[1], s[1] = .1, .2
	got, ga, err := memo.Value(originalA[0], originalS[0], true, .5)
	if err != nil {
		t.Fatal(err)
	}
	want, err := m.ValuesDelivery(originalWorld, 0, 0, originalA, originalS, true, .5)
	if err != nil {
		t.Fatal(err)
	}
	parentAssertBitwiseValues(t, got, want, ga, ParentValuationAudit{})
	changed := independentDeliveryMemo(m, w, 0, 0, a, s, true)
	x, _, err := changed.Value(originalA[0], originalS[0], true, .5)
	if err != nil {
		t.Fatal(err)
	}
	if reflect.DeepEqual(x, got) {
		t.Fatal("fixture did not distinguish changed rival stocks/memory")
	}
}

func TestDeliveryMemoWorldPlansAndAuditReplayMatchUncached(t *testing.T) {
	old := optimizationDeliveryMemo
	defer func() { optimizationDeliveryMemo = old }()
	m, w, state, rule, env := worldTestEnvironment(t)
	env.ExactLocalValues = true
	env.BaseActions = PhysicalActions{Modes: []int{3, 3, 1}, Accepted: []bool{false, false, true}, Executed: []bool{false, false, true}, Align: []float64{0, 0, .4}, Skill: []float64{.9, .8, .7}}
	optimizationDeliveryMemo = "off"
	want, err := PrepareWorldPlan(m, w, state, rule, env)
	if err != nil {
		t.Fatal(err)
	}
	optimizationDeliveryMemo = "on"
	got, err := PrepareWorldPlan(m, w, state, rule, env)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(got.Choice, want.Choice) || !reflect.DeepEqual(got.Input, want.Input) || got.MaxRefundDeviation != want.MaxRefundDeviation {
		t.Fatal("world decision changed")
	}
	for g := 0; g < 2; g++ {
		for mode := 0; mode < 3; mode++ {
			a, b := got.Plans[g][mode], want.Plans[g][mode]
			if a == nil || b == nil {
				if a != b {
					t.Fatal("plan existence changed")
				}
				continue
			}
			if !reflect.DeepEqual(a.Responses, b.Responses) || !reflect.DeepEqual(a.Values, b.Values) || !reflect.DeepEqual(a.ProjectedActions, b.ProjectedActions) || !reflect.DeepEqual(a.RefundAudits, b.RefundAudits) {
				t.Fatal("conditional response/cash/audit changed")
			}
			// Alternate keys then revisit the first: hits must replay audit side
			// effects instead of leaving the most recent different-key baseline.
			node := *env.Roots[0]
			for _, alignment := range []float64{.2, .7, .2} {
				node.State = node.State.Clone()
				node.State.Alignment = alignment
				x := a.Envs[0].DeliveredNodeValues(&node, true, .4)
				y := b.Envs[0].DeliveredNodeValues(&node, true, .4)
				parentAssertBitwiseValues(t, x, y, a.RefundAudits[0], b.RefundAudits[0])
			}
		}
	}
}

func TestDeliveryMemoLeavesCustomWorldCallbackUncached(t *testing.T) {
	old := optimizationDeliveryMemo
	defer func() { optimizationDeliveryMemo = old }()
	optimizationDeliveryMemo = "on"
	m, w, state, rule, env := worldTestEnvironment(t)
	env.BaseActions = PhysicalActions{Modes: []int{3, 3, 1}, Accepted: []bool{false, false, true}, Executed: []bool{false, false, true}, Align: []float64{0, 0, .4}, Skill: []float64{.9, .8, .7}}
	calls := 0
	env.NodeValues = func(terms ParentFiscalTerms, country int, node *Council, grant bool, delivery, parentAlignment float64) (PhysicalValues, error) {
		calls++
		return PhysicalValues{Fund: 1, Baseline: float64(calls)}, nil
	}
	prepared, err := PrepareWorldPlan(m, w, state, rule, env)
	if err != nil {
		t.Fatal(err)
	}
	fn := prepared.Plans[0][0].Envs[0].DeliveredNodeValues
	first := fn(env.Roots[0], false, .5)
	second := fn(env.Roots[0], false, .5)
	if second.Baseline != first.Baseline+1 {
		t.Fatal("arbitrary node-dependent callback was memoized")
	}
}

func TestDeliveryMemoIntegratedScientificRecordBitwise(t *testing.T) {
	old := optimizationDeliveryMemo
	defer func() { optimizationDeliveryMemo = old }()
	for _, world := range []string{"independent", "hegemon"} {
		job := integrationJob(world)
		job.Case.ExactValues = true
		job.Case.Depth, job.Case.Width = 2, 2
		job.Years = 2
		job.Profiles = []Profile{{ID: "H75/H75", RuleIDs: []int{75, 75}}}
		ctx, err := prepareRun(job)
		if err != nil {
			t.Fatal(err)
		}
		optimizationDeliveryMemo = "off"
		want, err := ctx.simulate(job.Profiles[0], 0)
		if err != nil {
			t.Fatal(err)
		}
		optimizationDeliveryMemo = "on"
		got, err := ctx.simulate(job.Profiles[0], 0)
		if err != nil {
			t.Fatal(err)
		}
		got.ElapsedMS, want.ElapsedMS = 0, 0
		if !reflect.DeepEqual(got, want) {
			t.Fatalf("%s scientific record/state digest changed", world)
		}
	}
}

func BenchmarkDeliveryMemoRepeatedPhysicalValues(b *testing.B) {
	m, w, a, s := deliveryMemoFixture(b, 232)
	for _, enabled := range []bool{false, true} {
		name := "uncached"
		if enabled {
			name = "cached"
		}
		b.Run(name, func(b *testing.B) {
			b.ReportAllocs()
			for i := 0; i < b.N; i++ {
				memo := independentDeliveryMemo(m, w, 0, 0, a, s, enabled)
				for k := 0; k < 18; k++ {
					if _, _, err := memo.Value(.4, .85, k%2 == 0, .5); err != nil {
						b.Fatal(err)
					}
				}
				if enabled && (memo.Calls != 2 || memo.Hits != 16) {
					b.Fatal("benchmark did not exercise duplicate physical forecasts")
				}
			}
		})
	}
}
