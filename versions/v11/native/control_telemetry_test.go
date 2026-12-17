package main

import (
	"math"
	"reflect"
	"testing"
)

func controlTelemetryFixture(t *testing.T, shares []float64) SimulationState {
	t.Helper()
	s := SimulationState{BeliefObserverCountry: -1, BeliefObserverActor: -1}
	for c := range s.Countries {
		p, err := InitializePoliticalCountry(len(shares)-1, shares[0], shares[len(shares)-1], map[string]float64{"trust_mean": .5, "trust_concentration": 4, "loyalty_trust_correlation": 0}, RandomAddress{Namespace: "control-telemetry-fixture", World: "world", Country: c}, [3]float64{1, 1, 1})
		if err != nil {
			t.Fatal(err)
		}
		if c == 1 {
			p.Rule.Power.R, p.Rule.Power.Te = 0, 0
		}
		if c == 2 {
			p.Rule.Power.R, p.Rule.Power.Te = .51, 0
		}
		controlTelemetrySetShares(&p, shares)
		s.Countries[c] = p
	}
	return s
}

func controlTelemetrySetShares(p *PoliticalCountry, shares []float64) {
	for i, v := range shares {
		p.Holders[i].Control = v
		p.Holders[i].Allocation = [3]float64{v / 3, v / 3, v / 3}
		for d := 0; d < 3; d++ {
			p.Holders[i].Assets[d] = [3]float64{v / 3, v / 3, v / 3}
		}
	}
}

func TestControlSnapshotUniformAndResidualPopulation(t *testing.T) {
	s := controlTelemetryFixture(t, []float64{.25, .25, .25, .25, 0})
	before := s.Clone()
	r, err := ControlSnapshotFromState(s)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(s, before) {
		t.Fatal("passive telemetry mutated the actual state")
	}
	if r[0].NominalWidth != 4 || r[0].Political.EffectiveWidth != 4 || r[0].Political.HHI != .25 || r[0].AllRecords.EffectiveWidth != 4 || r[0].AllRecords.HolderCount != 5 || r[0].AllRecords.PositiveHolders != 4 || r[0].Political.BelowTwo {
		t.Fatalf("uniform concentration incorrect: %+v", r[0])
	}
	if r[0].Owners[4].OwnerID != "18446744073709551615" || r[0].Owners[4].Political {
		t.Fatal("residual identity lost or promoted to voter")
	}
	s = controlTelemetryFixture(t, []float64{.25, .25, .5})
	r, err = ControlSnapshotFromState(s)
	if err != nil {
		t.Fatal(err)
	}
	if r[0].Political.TotalControl != .5 || r[0].Political.EffectiveWidth != 2 || r[0].Political.BelowTwo || r[0].AllRecords.EffectiveWidth != 8.0/3 {
		t.Fatalf("political normalization conflated with grouped residual: %+v", r[0])
	}
}

func TestControlSnapshotStrictThresholdSurvivesRoundedEquality(t *testing.T) {
	delta := math.Ldexp(1, -52)
	s := controlTelemetryFixture(t, []float64{.5 + delta, .5 - delta, 0})
	r, err := ControlSnapshotFromState(s)
	if err != nil {
		t.Fatal(err)
	}
	if r[0].Political.EffectiveWidth != 2 || !r[0].Political.BelowTwo {
		t.Fatalf("exact threshold was inferred from rounded width: %+v", r[0].Political)
	}
	s = controlTelemetryFixture(t, []float64{1e-96, 1 - 1e-16, 0})
	r, err = ControlSnapshotFromState(s)
	if err != nil {
		t.Fatal(err)
	}
	if r[0].Owners[0].Control != 1e-96 || r[0].LeaderControl != 1e-96 || !r[0].Political.BelowTwo {
		t.Fatal("telemetry introduced a floor or hid concentration")
	}
}

func TestControlTelemetryRecordsInitialAndActualFamilyAndDetaches(t *testing.T) {
	s := controlTelemetryFixture(t, []float64{.25, .25, .25, .25, 0})
	tel, err := NewControlTelemetry("case", "world", "actual-control", "18446744073709551615", s)
	if err != nil {
		t.Fatal(err)
	}
	s.Year = 1
	s.Countries[0].Rule = s.Countries[1].Rule
	if err = tel.RecordState(s); err != nil {
		t.Fatal(err)
	}
	p := tel.Snapshot()
	if p.InitialFamilies != [3]string{"D", "T", "H"} || p.InitialNominalWidths != [3]int{4, 4, 4} || len(p.Records) != 6 || p.Records[3].CurrentFamily != "T" || p.Records[3].Year != 1 {
		t.Fatalf("initial assignment/current family conflated: %+v", p)
	}
	p.Records[0].Owners[0].Control = .99
	if tel.Snapshot().Records[0].Owners[0].Control != .25 {
		t.Fatal("export aliases retained evidence")
	}
	s.Countries[0].Holders[0].Control = .99
	if tel.Snapshot().Records[3].Owners[0].Control != .25 {
		t.Fatal("evidence aliases actual state")
	}
}

func TestControlTelemetryRejectsInvalidEndpointsAtomically(t *testing.T) {
	initial := controlTelemetryFixture(t, []float64{.25, .25, .25, .25, 0})
	tel, err := NewControlTelemetry("case", "world", "actual-control", "1", initial)
	if err != nil {
		t.Fatal(err)
	}
	for _, mutate := range []func(*SimulationState){
		func(s *SimulationState) { s.Year = 0 },
		func(s *SimulationState) { s.Year = 2 },
		func(s *SimulationState) { s.BeliefObserverCountry, s.BeliefObserverActor = 0, 0 },
		func(s *SimulationState) { s.Countries[2].Holders[0].ID = 99 },
		func(s *SimulationState) {
			s.Countries[2].Holders[0], s.Countries[2].Holders[1] = s.Countries[2].Holders[1], s.Countries[2].Holders[0]
		},
		func(s *SimulationState) { s.Countries[2].Holders[0].Control = math.NaN() },
		func(s *SimulationState) { s.Countries[2].Holders[0].Control = -.1 },
		func(s *SimulationState) { s.Countries[2].Holders[0].Control += .1 },
	} {
		s := initial.Clone()
		s.Year = 1
		mutate(&s)
		before := tel.Snapshot()
		if err := tel.RecordState(s); err == nil {
			t.Fatal("invalid endpoint accepted")
		}
		if !reflect.DeepEqual(before, tel.Snapshot()) {
			t.Fatal("rejected endpoint partially committed")
		}
	}
	if err = tel.Finish(""); err == nil {
		t.Fatal("initial state promoted to completed60-year path")
	}
	if err = tel.Finish("later power phase failed"); err != nil {
		t.Fatal(err)
	}
	s := initial.Clone()
	s.Year = 1
	if err = tel.RecordState(s); err == nil {
		t.Fatal("closed evidence accepted another year")
	}
}

func TestControlTelemetryFirstPassageAndFailedCensoring(t *testing.T) {
	s := controlTelemetryFixture(t, []float64{.25, .25, .25, .25, 0})
	tel, err := NewControlTelemetry("case", "world", "actual-control", "1", s)
	if err != nil {
		t.Fatal(err)
	}
	s.Year = 1
	controlTelemetrySetShares(&s.Countries[0], []float64{.8, .1, .05, .05, 0})
	if err = tel.RecordState(s); err != nil {
		t.Fatal(err)
	}
	if err = tel.Finish("stage8 failed in next year"); err != nil {
		t.Fatal(err)
	}
	r, err := AggregateControlTelemetry([]ControlPathTelemetry{tel.Snapshot()})
	if err != nil {
		t.Fatal(err)
	}
	if r.FailedPaths != 1 || r.AllPathsComplete || len(r.FirstPassage) != 6 {
		t.Fatalf("failed path dropped: %+v", r)
	}
	for _, p := range r.FirstPassage {
		if p.Status != "failed" || p.LastObservedYear != 1 {
			t.Fatal("censor horizon/status missing")
		}
		if p.Country == 0 {
			if p.FirstBelowTwoYear == nil || *p.FirstBelowTwoYear != 1 || p.InitiallyBelowTwo || p.RightCensored {
				t.Fatal("first collapse endpoint lost")
			}
		} else if p.FirstBelowTwoYear != nil || !p.RightCensored || p.CensorReason != "failed" {
			t.Fatal("failure treated as no eventual collapse")
		}
	}
	s = controlTelemetryFixture(t, []float64{.8, .1, .05, .05, 0})
	tel, err = NewControlTelemetry("case", "world", "actual-control", "2", s)
	if err != nil {
		t.Fatal(err)
	}
	r, err = AggregateControlTelemetry([]ControlPathTelemetry{tel.Snapshot()})
	if err != nil {
		t.Fatal(err)
	}
	for _, p := range r.FirstPassage {
		if p.FirstBelowTwoYear == nil || *p.FirstBelowTwoYear != 0 || !p.InitiallyBelowTwo {
			t.Fatal("initial concentration hidden as later collapse")
		}
	}
}

func TestControlTelemetryCompleteAndRegimeYearDenominators(t *testing.T) {
	s := controlTelemetryFixture(t, []float64{.25, .25, .25, .25, 0})
	tel, err := NewControlTelemetry("case", "world", "actual-control", "1", s)
	if err != nil {
		t.Fatal(err)
	}
	for year := 1; year <= 60; year++ {
		s.Year = year
		if err = tel.RecordState(s); err != nil {
			t.Fatal(err)
		}
	}
	if err = tel.Finish(""); err != nil {
		t.Fatal(err)
	}
	r, err := AggregateControlTelemetry([]ControlPathTelemetry{tel.Snapshot()})
	if err != nil {
		t.Fatal(err)
	}
	if !r.AllPathsComplete || r.CompletedPaths != 1 || len(tel.Snapshot().Records) != 183 {
		t.Fatal("full endpoint history not recognized")
	}
	found := false
	for _, row := range r.Rows {
		if row.Country == 0 && row.Year == 60 && row.Classification == "initial" && row.Family == "D" && row.Population == "political_holders" {
			found = true
			if row.ObservedPaths != 1 || row.BelowTwoPaths != 0 || row.MeanEffectiveWidth == nil || *row.MeanEffectiveWidth != 4 || row.InitialNominalWidth != 4 {
				t.Fatalf("bad endpoint denominator: %+v", row)
			}
		}
	}
	if !found {
		t.Fatal("assigned D trajectory missing from final annual row")
	}
	if _, err = AggregateControlTelemetry([]ControlPathTelemetry{tel.Snapshot(), tel.Snapshot()}); err == nil {
		t.Fatal("duplicate path counted twice")
	}
	p := tel.Snapshot()
	p.Records[0].Political.EffectiveWidth = 9
	if _, err = AggregateControlTelemetry([]ControlPathTelemetry{p}); err == nil {
		t.Fatal("forged concentration accepted without checking raw shares")
	}
	p = tel.Snapshot()
	p.Records = p.Records[:len(p.Records)-3]
	if _, err = AggregateControlTelemetry([]ControlPathTelemetry{p}); err == nil {
		t.Fatal("truncated path accepted as completed")
	}
}

func TestControlTelemetryRejectsPlanningIdentityAndInvalidInitialState(t *testing.T) {
	s := controlTelemetryFixture(t, []float64{.25, .25, .25, .25, 0})
	for _, namespace := range []string{"", "v11/planning/scenario", "control\nactual"} {
		if _, err := NewControlTelemetry("case", "world", namespace, "1", s); err == nil {
			t.Fatal("invalid/planning path identity accepted")
		}
	}
	if _, err := NewControlTelemetry("case", "world", "actual-control", "01", s); err == nil {
		t.Fatal("noncanonical path address accepted")
	}
	s.Year = 1
	if _, err := NewControlTelemetry("case", "world", "actual-control", "1", s); err == nil {
		t.Fatal("first snapshot did not start at t0")
	}
}

func TestControlSnapshotRejectsInvalidCapturedRulesAndEmergencyMemory(t *testing.T) {
	initial := controlTelemetryFixture(t, []float64{.25, .25, .25, .25, 0})
	for _, mutate := range []func(*PoliticalCountry){
		func(p *PoliticalCountry) { p.EmergencyCaptured = true; p.Rule.Power.R = .2 },
		func(p *PoliticalCountry) { p.EmergencyCaptured = true },
		func(p *PoliticalCountry) { p.EmergencyRemaining = -1 },
		func(p *PoliticalCountry) { p.EmergencyRemaining = 1 },
		func(p *PoliticalCountry) { p.Tenure = -1 },
	} {
		s := initial.Clone()
		mutate(&s.Countries[2])
		if _, err := ControlSnapshotFromState(s); err == nil {
			t.Fatal("invalid institution or emergency memory exported as an actual family")
		}
	}
	s := initial.Clone()
	s.Countries[0].Rule.Power.Se, s.Countries[0].Rule.Power.Tau = .3, 2
	s.Countries[0].EmergencyCaptured, s.Countries[0].EmergencyRemaining = true, 1
	r, err := ControlSnapshotFromState(s)
	if err != nil {
		t.Fatal(err)
	}
	if r[0].CurrentFamily != "T" {
		t.Fatal("valid captured emergency did not receive its effective family")
	}
}

func TestControlSnapshotInitialWidthMeansNominalOwnersNotEqualShares(t *testing.T) {
	for _, n := range []int{2, 20} {
		shares := make([]float64, n+1)
		shares[0] = .25
		for i := 1; i < n; i++ {
			shares[i] = .75 / float64(n-1)
		}
		s := controlTelemetryFixture(t, shares)
		r, err := ControlSnapshotFromState(s)
		if err != nil {
			t.Fatal(err)
		}
		want := 1.6
		if n == 20 {
			want = 76.0 / 7
		}
		for c := range r {
			if r[c].NominalWidth != n || math.Abs(r[c].Political.EffectiveWidth-want) > 2e-14 || r[c].Political.BelowTwo != (n == 2) {
				t.Fatalf("initial n%d concentration incorrectly treated as uniform: %+v", n, r[c])
			}
			if r[c].Political != r[0].Political || r[c].AllRecords != r[0].AllRecords {
				t.Fatal("identical starting shares were measured differently by D/T/H")
			}
		}
		tel, err := NewControlTelemetry("initial-width", "world", "actual-control", "1", s)
		if err != nil {
			t.Fatal(err)
		}
		report, err := AggregateControlTelemetry([]ControlPathTelemetry{tel.Snapshot()})
		if err != nil {
			t.Fatal(err)
		}
		for _, first := range report.FirstPassage {
			if n == 2 && (first.FirstBelowTwoYear == nil || *first.FirstBelowTwoYear != 0 || !first.InitiallyBelowTwo) {
				t.Fatal("two-owner initial concentration was mislabeled as endogenous later collapse")
			}
			if n == 20 && (first.FirstBelowTwoYear != nil || first.InitiallyBelowTwo) {
				t.Fatal("wide initial state was mislabeled as already concentrated")
			}
		}
	}
}
