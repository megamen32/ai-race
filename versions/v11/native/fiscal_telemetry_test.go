package main

import (
	"encoding/json"
	"math"
	"reflect"
	"testing"
)

func fiscalTestPath(t *testing.T, path string) *FiscalTelemetry {
	t.Helper()
	x, e := NewFiscalTelemetry("case", "world", "fiscal-component-check", path, [3]string{"H", "D", "T"})
	if e != nil {
		t.Fatal(e)
	}
	return x
}
func fiscalTestRecord(y, c int, family string, trigger bool) FiscalYearRecord {
	r := FiscalYearRecord{Year: y, Country: c, CurrentFamily: family, GDP: 100, ServiceDue: 2, ServicePaid: 2, ProjectSpending: 1}
	if trigger {
		r.ProjectShortfall = 3
		r.Levy = 3
		r.ServiceDue = 5
		r.ServicePaid = 5
		r.ProjectSpending = 0
	}
	return r
}
func fiscalFindRow(t *testing.T, r FiscalFrequencyReport, classification string, c int, f string) FiscalFrequencyRow {
	t.Helper()
	for _, x := range r.Rows {
		if x.Classification == classification && x.Country == c && x.Family == f {
			return x
		}
	}
	t.Fatalf("missing fiscal row %s/%d/%s", classification, c, f)
	return FiscalFrequencyRow{}
}

func TestFiscalTelemetryKeepsInitialAssignmentWhenHybridBecomesT(t *testing.T) {
	x := fiscalTestPath(t, "9")
	if e := x.Record(fiscalTestRecord(0, 0, "H", false)); e != nil {
		t.Fatal(e)
	}
	if e := x.Record(fiscalTestRecord(1, 0, "T", true)); e != nil {
		t.Fatal(e)
	}
	r, e := AggregateFiscalTelemetry([]FiscalPathTelemetry{x.Snapshot()})
	if e != nil {
		t.Fatal(e)
	}
	i := fiscalFindRow(t, r, "initial", 0, "H")
	a := fiscalFindRow(t, r, "current", 0, "T")
	if i.CountryYears != 2 || i.TriggeredYears != 1 || i.CountryPaths != 1 || i.TriggeredPaths != 1 || i.TriggerFrequency == nil || *i.TriggerFrequency != .5 {
		t.Fatalf("initial H history changed: %+v", i)
	}
	if a.CountryYears != 1 || a.TriggeredYears != 1 || a.TriggerFrequency == nil || *a.TriggerFrequency != 1 {
		t.Fatalf("current payment regime incorrect: %+v", a)
	}
	if r.AllPathsComplete || r.OpenPaths != 1 {
		t.Fatal("partial observation labelled complete")
	}
}

func TestFiscalTelemetryZeroAndAbsentDenominatorsAreDifferent(t *testing.T) {
	x := fiscalTestPath(t, "9")
	if e := x.Record(fiscalTestRecord(0, 1, "D", false)); e != nil {
		t.Fatal(e)
	}
	r, e := AggregateFiscalTelemetry([]FiscalPathTelemetry{x.Snapshot()})
	if e != nil {
		t.Fatal(e)
	}
	p := fiscalFindRow(t, r, "current", 1, "D")
	none := fiscalFindRow(t, r, "current", 1, "T")
	if p.CountryYears != 1 || p.TriggerFrequency == nil || *p.TriggerFrequency != 0 {
		t.Fatal("observed zero not recorded")
	}
	if none.CountryYears != 0 || none.TriggerFrequency != nil {
		t.Fatal("absent denominator became zero rate")
	}
	if _, e = json.Marshal(r); e != nil {
		t.Fatal("frequency report contains nonfinite values", e)
	}
}

func TestFiscalTelemetryDuplicateYearCannotDoubleCount(t *testing.T) {
	x := fiscalTestPath(t, "9")
	row := fiscalTestRecord(0, 0, "H", true)
	if e := x.Record(row); e != nil {
		t.Fatal(e)
	}
	before := x.Snapshot()
	if e := x.Record(row); e == nil {
		t.Fatal("duplicate record counted twice")
	}
	if !reflect.DeepEqual(before, x.Snapshot()) {
		t.Fatal("rejected record changed telemetry")
	}
	if _, e := AggregateFiscalTelemetry([]FiscalPathTelemetry{before, before}); e == nil {
		t.Fatal("resumed duplicate path counted twice")
	}
}

func TestFiscalTelemetryCannotCallAnIncompleteCountryPathComplete(t *testing.T) {
	x := fiscalTestPath(t, "9")
	for y := 0; y < 60; y++ {
		for c, f := range []string{"H", "D", "T"} {
			if y == 59 && c == 2 {
				continue
			}
			if e := x.Record(fiscalTestRecord(y, c, f, false)); e != nil {
				t.Fatal(e)
			}
		}
	}
	if e := x.Finish(""); e == nil {
		t.Fatal("missing last country-year was hidden")
	}
	if e := x.Record(fiscalTestRecord(59, 2, "T", false)); e != nil {
		t.Fatal(e)
	}
	if e := x.Finish(""); e != nil {
		t.Fatal(e)
	}
	if e := x.Record(fiscalTestRecord(60, 0, "H", false)); e == nil {
		t.Fatal("completed telemetry accepted another year")
	}
	r, e := AggregateFiscalTelemetry([]FiscalPathTelemetry{x.Snapshot()})
	if e != nil {
		t.Fatal(e)
	}
	if !r.AllPathsComplete || r.CompletedPaths != 1 || r.FailedPaths != 0 {
		t.Fatalf("wrong completion: %+v", r)
	}
}

func TestFiscalTelemetryFailedPathsRetainObservedIncidence(t *testing.T) {
	x := fiscalTestPath(t, "9")
	row := fiscalTestRecord(0, 2, "T", true)
	row.Levy = 1
	row.ServicePaid = 3
	row.ArrearsAfter = 2
	row.NewArrears = 2
	if e := x.Record(row); e != nil {
		t.Fatal(e)
	}
	if e := x.Finish("later solver failure"); e != nil {
		t.Fatal(e)
	}
	r, e := AggregateFiscalTelemetry([]FiscalPathTelemetry{x.Snapshot()})
	if e != nil {
		t.Fatal(e)
	}
	a := fiscalFindRow(t, r, "initial", 2, "T")
	if r.FailedPaths != 1 || r.AllPathsComplete || a.CountryYears != 1 || a.TriggeredYears != 1 || a.UnpaidYears != 1 || a.NewArrearsYears != 1 || a.TotalNewArrears != 2 {
		t.Fatalf("failed path dropped from accounting: %+v %+v", r, a)
	}
	bad := x.Snapshot()
	bad.Status = "complete"
	bad.Failure = ""
	if _, e := AggregateFiscalTelemetry([]FiscalPathTelemetry{bad}); e == nil {
		t.Fatal("tampered completion bypassed denominator checks")
	}
}

func TestFiscalTelemetryRejectsPhantomMoneyAndMissingPayments(t *testing.T) {
	base := fiscalTestRecord(0, 0, "H", true)
	mutators := []func(*FiscalYearRecord){
		func(r *FiscalYearRecord) { r.GDP = math.NaN() }, func(r *FiscalYearRecord) { r.Levy = -1 },
		func(r *FiscalYearRecord) { r.ServicePaid = r.ServiceDue + 1 }, func(r *FiscalYearRecord) { r.ProjectSpending = 1 },
		func(r *FiscalYearRecord) { r.Overhead = 1 }, func(r *FiscalYearRecord) { r.ArrearsAfter = 2 },
		func(r *FiscalYearRecord) { r.NewArrears = 1 }, func(r *FiscalYearRecord) { r.CurrentFamily = "unknown" },
		func(r *FiscalYearRecord) { r.Year = 1 }, func(r *FiscalYearRecord) { r.Country = 3 },
	}
	for i, mutate := range mutators {
		x := fiscalTestPath(t, "9")
		r := base
		mutate(&r)
		if e := x.Record(r); e == nil {
			t.Fatalf("invalid fiscal record %d accepted", i)
		}
		if len(x.Snapshot().Records) != 0 {
			t.Fatal("invalid fiscal row partially recorded")
		}
	}
}

func TestFiscalTelemetrySnapshotDoesNotShareMutableRecords(t *testing.T) {
	x := fiscalTestPath(t, "9")
	if e := x.Record(fiscalTestRecord(0, 0, "H", true)); e != nil {
		t.Fatal(e)
	}
	s := x.Snapshot()
	s.Records[0].Levy = 999
	s.InitialFamilies[0] = "D"
	actual := x.Snapshot()
	if actual.Records[0].Levy != 3 || actual.InitialFamilies[0] != "H" {
		t.Fatal("readback mutated fiscal history")
	}
}

func TestFiscalTelemetryUsesExactUint64Addresses(t *testing.T) {
	if _, e := NewFiscalTelemetry("case", "world", "scope", "18446744073709551615", [3]string{"H", "D", "T"}); e != nil {
		t.Fatal(e)
	}
	for _, p := range []string{"01", "-1", "1.0", "18446744073709551616"} {
		if _, e := NewFiscalTelemetry("case", "world", "scope", p, [3]string{"H", "D", "T"}); e == nil {
			t.Fatal("noncanonical/lossy path address accepted", p)
		}
	}
}

func TestFiscalTelemetrySeparatesNewCarriedAndClearedArrears(t *testing.T) {
	x := fiscalTestPath(t, "9")
	r := fiscalTestRecord(0, 0, "H", true)
	r.Levy = 1
	r.ServicePaid = 3
	r.ArrearsAfter = 2
	r.NewArrears = 2
	if e := x.Record(r); e != nil {
		t.Fatal(e)
	}
	r.Year = 1
	r.ArrearsBefore = 2
	r.NewArrears = 0
	r.ServiceDue = 2
	r.ServicePaid = 0
	r.Levy = 0
	r.ProjectShortfall = 2
	if e := x.Record(r); e != nil {
		t.Fatal(e)
	}
	r = fiscalTestRecord(2, 0, "T", false)
	r.ArrearsBefore = 2
	if e := x.Record(r); e != nil {
		t.Fatal(e)
	}
	if e := x.Record(fiscalTestRecord(3, 0, "T", true)); e != nil {
		t.Fatal(e)
	}
	all, e := AggregateFiscalTelemetry([]FiscalPathTelemetry{x.Snapshot()})
	if e != nil {
		t.Fatal(e)
	}
	i := fiscalFindRow(t, all, "initial", 0, "H")
	if i.NewArrearsYears != 1 || i.CarriedArrearsYears != 1 || i.ArrearsClearedYears != 1 || i.LevyOnlyYears != 1 || i.TriggeredYears != 3 || i.ArrearsStateYears != 3 {
		t.Fatalf("fiscal event types conflated: %+v", i)
	}
}

func TestFiscalNumericExportFixedColumnsAndFailedPathCoverage(t *testing.T) {
	x := fiscalTestPath(t, "9")
	if e := x.Record(fiscalTestRecord(0, 0, "H", true)); e != nil {
		t.Fatal(e)
	}
	if e := x.Finish("later power-stage failure"); e != nil {
		t.Fatal(e)
	}
	m, e := FiscalNumericMetrics(x.Snapshot())
	if e != nil {
		t.Fatal(e)
	}
	if len(m) != 255 || m["fiscal_failed_path"] != 1 || m["fiscal_complete_path"] != 0 || m["fiscal_open_path"] != 0 {
		t.Fatal("wrong fixed metric schema or completion", len(m))
	}
	if m["fiscal_initial_c0_H_country_years"] != 1 || m["fiscal_current_c0_H_levy_only_years"] != 1 || m["fiscal_initial_c1_D_country_years"] != 0 {
		t.Fatal("observed/absent country-year coverage changed")
	}
	if _, ok := m["fiscal_current_c2_T_arrears_cleared_years"]; !ok {
		t.Fatal("absent regime field omitted")
	}
	bad := x.Snapshot()
	bad.Status = "complete"
	bad.Failure = ""
	if _, e = FiscalNumericMetrics(bad); e == nil {
		t.Fatal("numeric export hid incomplete path")
	}
}

func TestFiscalTelemetryRejectsDisappearingArrearsBetweenYears(t *testing.T) {
	x := fiscalTestPath(t, "9")
	r := fiscalTestRecord(0, 0, "H", true)
	r.Levy = 1
	r.ServicePaid = 3
	r.ArrearsAfter = 2
	r.NewArrears = 2
	if e := x.Record(r); e != nil {
		t.Fatal(e)
	}
	before := x.Snapshot()
	r = fiscalTestRecord(1, 0, "H", false)
	if e := x.Record(r); e == nil {
		t.Fatal("arrears disappeared between actual observed years")
	}
	if !reflect.DeepEqual(before, x.Snapshot()) {
		t.Fatal("rejected arrears break changed history")
	}
}
