package main

import (
	"math"
	"reflect"
	"testing"
)

func capturedTrainingRoots(t *testing.T) (TrainingInvestmentSample, TrainingPowerSample, *SimulationModel, AnnualOptions) {
	t.Helper()
	s, m, o := annualFixture(t)
	m.Parameters["discount"] = .97
	for len(m.Economy.Growth) < 32 {
		m.Economy.Growth = append(m.Economy.Growth, m.Economy.Growth[len(m.Economy.Growth)-1])
	}
	for len(m.Economy.Supply) < 31 {
		m.Economy.Supply = append(m.Economy.Supply, m.Economy.Supply[len(m.Economy.Supply)-1])
		m.Economy.GridCap = append(m.Economy.GridCap, m.Economy.GridCap[len(m.Economy.GridCap)-1])
	}
	var investment TrainingInvestmentSample
	var power TrainingPowerSample
	o.Address.Namespace = NumericTrainingNamespace + "rollout-fixture"
	o.TrainingCapture = &AnnualTrainingCapture{
		Select: func(k TrainingSampleKey) bool {
			return k.Actor == 0 && k.Country == 0 && ((k.Stage == "rights" && investment.Key.Stage == "") || (k.Stage == "power:ordinary" && power.Key.Stage == ""))
		},
		Investment: func(sample TrainingInvestmentSample) error { investment = sample; return nil },
		Power:      func(sample TrainingPowerSample) error { power = sample; return nil },
	}
	if _, err := AdvanceSimulationYear(s, m, o); err != nil {
		t.Fatal(err)
	}
	o.TrainingCapture = nil
	if investment.Key.Stage == "" || power.Key.Stage == "" {
		t.Fatal("training root omitted")
	}
	return investment, power, m, o
}

func TestTrainingRolloutReplaysPairedFutureAndKeepsTrueGlobalYears(t *testing.T) {
	investment, _, m, annual := capturedTrainingRoots(t)
	before := investment.Prepared.Clone()
	observedYears := map[int]bool{}
	terminal := ContinuationFunc(func(v PlannerObservation) ([]float64, error) {
		observedYears[v.GlobalYear] = true
		return []float64{7}, nil
	})
	options := TrainingRolloutOptions{Horizon: 6, PolicyHorizon: 6, Paths: 2, Seed: 817, MaxValueCalls: 1000000,
		Year: PlanningYearOptions{Provider: annual.Provider, MaxValueCalls: 50000}, Continuation: terminal}
	got, err := EvaluateTrainingInvestment(investment, m, options)
	if err != nil {
		t.Fatal(err)
	}
	again, err := EvaluateTrainingInvestment(investment, m, options)
	if err != nil || !reflect.DeepEqual(got, again) {
		t.Fatalf("paired training branch is not reproducible: %v", err)
	}
	if got.Horizon != 6 || got.PolicyHorizon != 6 || got.Paths != 2 || !observedYears[6] ||
		!got.FutureAmendments || got.Scientific || got.PosteriorSample || got.FirstGlobalYear != 0 ||
		got.ValueCalls == 0 || len(got.PathValues) != 2 {
		t.Fatalf("incorrect training-only rollout contract: %+v", got)
	}
	if !reflect.DeepEqual(investment.Prepared, before) {
		t.Fatal("rollout mutated its generative training root")
	}
	options.Horizon = 12
	options.AllowDoubledHorizon = true
	doubled, err := EvaluateTrainingInvestment(investment, m, options)
	if err != nil || doubled.PolicyHorizon != 6 || !observedYears[12] {
		t.Fatalf("2H audit changed behavioral horizon or reset global time: %v", err)
	}
	options.MaxValueCalls = 1
	if _, err = EvaluateTrainingInvestment(investment, m, options); err == nil {
		t.Fatal("rollout ignored the explicit total work limit")
	}
}

func TestTrainingPowerRolloutDoesNotPayExecutedIncomeTwice(t *testing.T) {
	_, power, m, annual := capturedTrainingRoots(t)
	o := TrainingRolloutOptions{Horizon: 6, PolicyHorizon: 6, Paths: 1, Seed: 818, MaxValueCalls: 1000000,
		Year: PlanningYearOptions{Provider: annual.Provider, MaxValueCalls: 50000}, Continuation: ContinuationFunc(func(PlannerObservation) ([]float64, error) { return []float64{0}, nil })}
	got, err := EvaluateTrainingPower(power, m, o)
	if err != nil {
		t.Fatal(err)
	}
	draws := trainingRolloutDraws(o, power.Key, 0, power.Key.GlobalYear)
	first, err := AdvancePlanningPowerYear(power.Start, power.View, power.Action, power.Context, m, draws, o.Year)
	if err != nil {
		t.Fatal(err)
	}
	want, err := MoneyFlowUtility(first.RawUtility[0][0], power.Key.GlobalYear, m.Normalization)
	if err != nil {
		t.Fatal(err)
	}
	if len(got.FirstYearUtility) != 1 || math.Abs(got.FirstYearUtility[0]-want) > 1e-12 {
		t.Fatal("current power-year income duplicated, discounted twice or lost")
	}
}
