package main

import (
	"math"
	"reflect"
	"testing"
)

func TestWorldCompensationSettlementAndCountryLiquidity(t *testing.T) {
	step := Step{GDP: []float64{100, 20, 10}, B0: []float64{30, 6, 3}, C: []float64{50, 8, 2}, PreTransfer: []float64{3, .6, .3}}
	before := physicalSum(step.C)
	net, total, err := settleWorldTransfer(&step, NodeChoice{Passed: true, Mode: 1, Target: 2})
	if err != nil {
		t.Fatal(err)
	}
	if math.Abs(net) > 1e-12 || math.Abs(total-3.9) > 1e-12 || math.Abs(physicalSum(step.C)-before) > 1e-12 {
		t.Fatalf("nonconserving settlement: net=%g total=%g", net, total)
	}
	want := []float64{47, 7.4, 5.6}
	for j := range want {
		if math.Abs(step.C[j]-want[j]) > 1e-12 {
			t.Fatalf("recipient cash%d=%g want%g", j, step.C[j], want[j])
		}
	}
	y, f, available, shares := worldCostAvailability(step)
	if y != 130 || f != 39 || math.Abs(available-.37) > 1e-12 {
		t.Fatalf("country liquidity guard %g %g %g", y, f, available)
	}
	if math.Abs(physicalSum(shares)-1) > 1e-12 {
		t.Fatal("wrong world cost denominator")
	}
	invalid := Step{C: []float64{2}, PreTransfer: []float64{1}}
	if _, _, err := settleWorldTransfer(&invalid, NodeChoice{Mode: 3, Target: -1}); err == nil {
		t.Fatal("unapproved parent cannot pay compensation")
	}
}

func integrationJob(world string) RunJob {
	return RunJob{Case: ExperimentCase{ID: "integration", GDP: "nominal", Focal: "USA", Depth: 1, Width: 3, Grouping: "interest", World: world, WorldLeader: "USA", CountryLeader: "weighted", Coverage: .8, Correlation: .2, MissingPlayers: 32, PivotalSamples: 64, ActionCandidates: 8, CoupGrid: 9, BlockSize: 64, ExactLimit: 6, SmallActors: 4, CourseRate: .25, TraceState: true}, Profiles: []Profile{{ID: "H75", RuleIDs: []int{75}}}, Paths: 2, Years: 3, Seed: 12349001, Split: "unit-integration", Data: "../inputs/empirical.json", Physical: "../inputs/physical_reference.json"}
}

func TestIntegratedWorldLedgerAndReplay(t *testing.T) {
	for _, mode := range []string{"independent", "hegemon"} {
		t.Run(mode, func(t *testing.T) {
			ctx, err := prepareRun(integrationJob(mode))
			if err != nil {
				t.Fatal(err)
			}
			a, err := ctx.simulate(ctx.job.Profiles[0], 0)
			if err != nil {
				t.Fatal(err)
			}
			b, err := ctx.simulate(ctx.job.Profiles[0], 0)
			if err != nil {
				t.Fatal(err)
			}
			a.ElapsedMS = 0
			b.ElapsedMS = 0
			if len(a.StateDigest) != 64 {
				t.Fatal("full path state digest absent")
			}
			if !reflect.DeepEqual(a, b) {
				t.Fatal("same frozen context and CRN failed exact replay")
			}
			if len(a.GDPAll) != ctx.model.N || len(a.HitAll) != ctx.model.N || math.Abs(physicalSum(a.GDPAll)-a.WorldGDP) > 1e-8 {
				t.Fatal("world actors or world GDP lost")
			}
			if a.MaxLedgerError > 1e-8 || a.MaxMassError > 1e-10 || a.MaxChipExcess > 1e-7 || math.Abs(a.WorldTransferNet) > 1e-8 {
				t.Fatalf("integrated invariants failed: %+v", a)
			}
			if a.ParentRefundDeviation > 1e-8 {
				t.Fatalf("parent grant priority changed a promised refund by%g", a.ParentRefundDeviation)
			}
			if len(a.AnnualGDP) != a.Years || len(a.AnnualR) != a.Years || len(a.CourseMetrics) != 6 {
				t.Fatal("required course observations are missing")
			}
			numerator, denominator := 0., 0.
			for k := range a.AnnualPlan {
				numerator += math.Min(a.AnnualActual[k], a.AnnualPlan[k])
				denominator += a.AnnualPlan[k]
			}
			if denominator > 0 && math.Abs(numerator/denominator-a.Will[0]) > 1e-12 {
				t.Fatal("annual actual/current-plan flows do not reconstruct W")
			}
			if a.PathFactorAverage < 0 || a.PathFactorAverage > 1+1e-10 || a.NaiveProduct < 0 || a.NaiveProduct > 1+1e-10 {
				t.Fatal("political path diagnostic out of bounds")
			}
			if mode == "independent" && math.Abs(a.PathFactorAverage-a.NaiveProduct) > 1e-10 {
				t.Fatal("single political level should have no between-level covariance gap")
			}
		})
	}
}

func TestResidualProjectionDoesNotMutateMemory(t *testing.T) {
	ctx, err := prepareRun(integrationJob("hegemon"))
	if err != nil {
		t.Fatal(err)
	}
	n := ctx.model.N
	align, k := make([]float64, n), make([]float64, n)
	for j := range align {
		align[j] = .25
		k[j] = .1
	}
	aa, kk := append([]float64(nil), align...), append([]float64(nil), k...)
	values := make([][2]PhysicalValues, 6)
	for j := range values {
		values[j][0].Fund = 1
		values[j][0].BranchPV[0][1] = .4
	}
	cfg := DefaultNodeConfig()
	decisions := ctx.residualDecisions(0, 0, 0, values, k, cfg)
	_ = ctx.projectedResidualActions(ctx.initial, decisions, align, cfg)
	if !reflect.DeepEqual(aa, align) || !reflect.DeepEqual(kk, k) {
		t.Fatal("planning mutated residual actor state")
	}
}

func TestPowerForecastRetainsAlignmentAfterDeniedCurrentGate(t *testing.T) {
	root, err := BuildCouncil([]Leaf{{ID: 1, Weight: 1, Interest: 0}}, 1, 2, "interest", []Rule{RuleCatalog()[563]}, 19, 0, false, "largest")
	if err != nil {
		t.Fatal(err)
	}
	root.State.Alignment = .75
	root.State.Skill = .8
	global, err := NewNodeState([]float64{.6, .4}, []float64{.6, .4}, 0)
	if err != nil {
		t.Fatal(err)
	}
	global.Alignment = .5
	global.Skill = .9
	// A denied current proposal delivers zero work. It does not erase the
	// .75 alignment already stored in the continuing political state.
	a, s := persistentPoliticalMemory([]*Council{root}, []float64{0, .4}, global, false)
	if a[0] != .75 || a[1] != .4 || s[0] != .8 || s[1] != 1 {
		t.Fatal("national forecast lost persistent course memory")
	}
	a, s = persistentPoliticalMemory([]*Council{root}, []float64{0, .4}, global, true)
	if a[0] != .375 || a[1] != .2 || math.Abs(s[0]-.72) > 1e-14 || s[1] != .9 {
		t.Fatal("world continuation omitted or doubled persistent parent memory")
	}
}

func TestFullActorDeepTreesStayInsidePhysicalUnitBounds(t *testing.T) {
	for _, depth := range []int{3, 4} {
		job := integrationJob("independent")
		job.Case.Depth = depth
		job.Case.Width = 5
		job.Case.Grouping = "mixed"
		job.Case.SmallActors = 0
		job.Years = 1
		job.Profiles = []Profile{{ID: "D", RuleIDs: make([]int, depth)}}
		for i := range job.Profiles[0].RuleIDs {
			job.Profiles[0].RuleIDs[i] = 563
		}
		ctx, err := prepareRun(job)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = ctx.simulate(job.Profiles[0], 0); err != nil {
			t.Fatalf("depth%d: %v", depth, err)
		}
	}
	if unitMemory(1.001) != 1.001 || unitMemory(-.001) != -.001 {
		t.Fatal("true invalid physical inputs must not be hidden")
	}
}
