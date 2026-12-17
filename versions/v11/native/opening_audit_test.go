package main

import (
	"math"
	"reflect"
	"testing"
)

func TestOpeningAuditUsesPermittedRootAndPairedResumableDraws(t *testing.T) {
	sample, _, m, o := capturedTrainingRoots(t)
	m.Parameters["H"] = 6
	tails := [2]ContinuationPredictor{
		ContinuationFunc(func(v PlannerObservation) ([]float64, error) {
			assertCurrentSignalBoundary(t, v)
			return []float64{2}, nil
		}),
		ContinuationFunc(func(v PlannerObservation) ([]float64, error) {
			assertCurrentSignalBoundary(t, v)
			return []float64{3}, nil
		}),
	}
	opts := OpeningAuditOptions{Seed: 771032, Draws: 2, MaxValueCalls: 1000000}
	result, err := EvaluateOpeningConditionalAudit(sample.View, m, o.Provider, o.Provider, tails, opts)
	if err != nil {
		t.Fatal(err)
	}
	if result.Scientific || result.FullHistoryPosteriorCalibrated || result.FullSolverBenchmark ||
		result.CompletedDraws != 2 || result.Status != "complete" || len(result.Actions) < 2 {
		t.Fatalf("invalid opening-only evidence %+v", result)
	}
	for draw := 0; draw < 2; draw++ {
		one := opts
		one.DrawStart = uint64(draw)
		one.Draws = 1
		separate, e := EvaluateOpeningConditionalAudit(sample.View, m, o.Provider, o.Provider, tails, one)
		if e != nil {
			t.Fatal(e)
		}
		if !reflect.DeepEqual(separate.Draws[0], result.Draws[draw]) {
			t.Fatal("chunking changed a paired draw")
		}
		for _, action := range result.Draws[draw].Actions {
			want := math.Pow(m.Param("discount"), 6)
			if math.Abs(action.HFit1-action.HFit0-want) > 1e-10 {
				t.Fatal("fit checkpoints do not share the exact trajectory")
			}
		}
	}
}
func TestOpeningAuditRejectsLaterHistoryAndInvalidBudgets(t *testing.T) {
	sample, _, m, o := capturedTrainingRoots(t)
	m.Parameters["H"] = 6
	tail := ContinuationFunc(func(PlannerObservation) ([]float64, error) { return []float64{0}, nil })
	for _, options := range []OpeningAuditOptions{{Draws: 0, MaxValueCalls: 100}, {Draws: 4097, MaxValueCalls: 100},
		{Draws: 2, DrawStart: ^uint64(0), MaxValueCalls: 100}, {Draws: 1, MaxValueCalls: 0}} {
		if _, err := EvaluateOpeningConditionalAudit(sample.View, m, o.Provider, o.Provider, [2]ContinuationPredictor{tail, tail}, options); err == nil {
			t.Fatal("unbounded opening audit accepted")
		}
	}
	bad := sample.View
	bad.GlobalYear = 1
	if _, err := openingAuditActions(bad); err == nil {
		t.Fatal("later year accepted as opening")
	}
	data := sample.View.Data.(SimulationDecisionData)
	data.history.public, _ = appendHistory(data.history.public, 0, "rights", sample.Action)
	data.HistoryPrefix = data.history.prefix()
	bad = sample.View
	bad.Data = data
	bad.InformationKey, _ = simulationObservationKey(data, 0)
	if _, err := openingAuditActions(bad); err == nil {
		t.Fatal("disclosed endogenous action accepted as opening posterior")
	}
}
func TestOpeningAuditActionSetRespectsRightsAndPrivateInformation(t *testing.T) {
	sample, _, _, _ := capturedTrainingRoots(t)
	actions, err := openingAuditActions(sample.View)
	if err != nil {
		t.Fatal(err)
	}
	data := sample.View.Data.(SimulationDecisionData)
	p := data.Countries[data.Country]
	ids := map[string]bool{}
	for _, a := range actions {
		if ids[a.ID] || a.Action.Transparency < p.Rule.Rights.OMin {
			t.Fatal("duplicate or illegal public audit action")
		}
		ids[a.ID] = true
		for i, x := range a.Action.Autonomy {
			if x < p.Rule.Rights.AMin || a.Action.OwnMove[i] != 0 || a.Action.OwnFollows[i] {
				t.Fatal("audit disclosed a future private action")
			}
		}
	}
	data.Own.Trust = 1 - data.Own.Trust
	data.Own.Loyalty = 1 - data.Own.Loyalty
	// Drop only the fixture history to compare the same public action catalog
	// under another valid opening own type. Action generation reads no private type.
	data.history = simulationHistoryView{}
	data.HistoryPrefix = data.history.prefix()
	other := PlannerObservation{GlobalYear: 0, Data: data}
	other.InformationKey, _ = simulationObservationKey(data, 0)
	changed, err := openingAuditActions(other)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(actions, changed) {
		t.Fatal("fixed public audit actions depend on private type")
	}
}
