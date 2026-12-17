package main

import (
	"fmt"
	"math"
	"strconv"
	"strings"
)

// FiscalYearRecord is recorded from the executed, pre-power payment state.
// It contains no guessed counterfactual or solver/planning trajectory.
type FiscalYearRecord struct {
	Year             int     `json:"year"`
	Country          int     `json:"country"`
	CurrentFamily    string  `json:"current_family"`
	GDP              float64 `json:"gdp"`
	ProjectShortfall float64 `json:"project_shortfall"`
	Levy             float64 `json:"levy"`
	ServiceDue       float64 `json:"service_due"`
	ServicePaid      float64 `json:"service_paid"`
	ArrearsBefore    float64 `json:"arrears_before"`
	ArrearsAfter     float64 `json:"arrears_after"`
	NewArrears       float64 `json:"new_arrears"`
	ProjectSpending  float64 `json:"project_spending"`
	Overhead         float64 `json:"overhead"`
}

type FiscalPathTelemetry struct {
	Schema          string             `json:"schema"`
	CaseID          string             `json:"case_id"`
	WorldID         string             `json:"world_id"`
	Namespace       string             `json:"namespace"`
	PathID          string             `json:"path_id"`
	InitialFamilies [3]string          `json:"initial_families"`
	Status          string             `json:"status"`
	Failure         string             `json:"failure,omitempty"`
	Records         []FiscalYearRecord `json:"records"`
}

type FiscalTelemetry struct {
	path FiscalPathTelemetry
	next [3]int
}

type FiscalFrequencyRow struct {
	Classification      string   `json:"classification"`
	Country             int      `json:"country"`
	Family              string   `json:"family"`
	CountryYears        int      `json:"country_years"`
	CountryPaths        int      `json:"country_paths"`
	TriggeredYears      int      `json:"triggered_years"`
	TriggeredPaths      int      `json:"triggered_paths"`
	LevyYears           int      `json:"levy_years"`
	UnpaidYears         int      `json:"unpaid_years"`
	ArrearsStateYears   int      `json:"arrears_state_years"`
	NewArrearsYears     int      `json:"new_arrears_years"`
	LevyOnlyYears       int      `json:"levy_only_years"`
	CarriedArrearsYears int      `json:"carried_arrears_years"`
	ArrearsClearedYears int      `json:"arrears_cleared_years"`
	TriggerFrequency    *float64 `json:"trigger_frequency"`
	TotalLevy           float64  `json:"total_levy"`
	TotalNewArrears     float64  `json:"total_new_arrears"`
	MaximumArrears      float64  `json:"maximum_arrears"`
}

type FiscalFrequencyReport struct {
	Schema           string               `json:"schema"`
	Scope            string               `json:"scope"`
	Paths            int                  `json:"paths"`
	CompletedPaths   int                  `json:"completed_paths"`
	FailedPaths      int                  `json:"failed_paths"`
	OpenPaths        int                  `json:"open_paths"`
	AllPathsComplete bool                 `json:"all_paths_complete"`
	Rows             []FiscalFrequencyRow `json:"rows"`
}

func NewFiscalTelemetry(caseID, worldID, namespace, pathID string, initial [3]string) (*FiscalTelemetry, error) {
	for _, v := range []string{caseID, worldID, namespace} {
		if strings.TrimSpace(v) == "" || len(v) > 256 {
			return nil, fmt.Errorf("explicit fiscal case, world and namespace required")
		}
		for _, r := range v {
			if r < 32 {
				return nil, fmt.Errorf("control character in fiscal identity")
			}
		}
	}
	id, e := strconv.ParseUint(pathID, 10, 64)
	if e != nil || strconv.FormatUint(id, 10) != pathID {
		return nil, fmt.Errorf("fiscal path must be a canonical uint64 string")
	}
	for _, f := range initial {
		if !fiscalFamily(f) {
			return nil, fmt.Errorf("initial fiscal families must be D/T/H")
		}
	}
	return &FiscalTelemetry{path: FiscalPathTelemetry{Schema: "ai-race-v11-fiscal-path/1", CaseID: caseID, WorldID: worldID, Namespace: namespace, PathID: pathID, InitialFamilies: initial, Status: "open"}}, nil
}
func fiscalFamily(f string) bool { return f == "D" || f == "T" || f == "H" }

func FiscalNumericMetrics(p FiscalPathTelemetry) (map[string]float64, error) {
	r, e := AggregateFiscalTelemetry([]FiscalPathTelemetry{p})
	if e != nil {
		return nil, e
	}
	m := map[string]float64{"fiscal_complete_path": float64(r.CompletedPaths), "fiscal_failed_path": float64(r.FailedPaths), "fiscal_open_path": float64(r.OpenPaths)}
	for _, row := range r.Rows {
		prefix := "fiscal_" + row.Classification + "_c" + strconv.Itoa(row.Country) + "_" + row.Family + "_"
		values := map[string]float64{
			"country_years": float64(row.CountryYears), "country_paths": float64(row.CountryPaths),
			"triggered_years": float64(row.TriggeredYears), "triggered_paths": float64(row.TriggeredPaths),
			"levy_years": float64(row.LevyYears), "unpaid_years": float64(row.UnpaidYears),
			"arrears_state_years": float64(row.ArrearsStateYears), "new_arrears_years": float64(row.NewArrearsYears),
			"levy_only_years": float64(row.LevyOnlyYears), "carried_arrears_years": float64(row.CarriedArrearsYears),
			"arrears_cleared_years": float64(row.ArrearsClearedYears),
			"total_levy":            row.TotalLevy, "total_new_arrears": row.TotalNewArrears, "maximum_arrears": row.MaximumArrears,
		}
		for key, value := range values {
			m[prefix+key] = value
		}
	}
	return m, nil
}

func fiscalRecordValid(r FiscalYearRecord) error {
	if r.Year < 0 || r.Year >= 60 || r.Country < 0 || r.Country >= 3 || !fiscalFamily(r.CurrentFamily) {
		return fmt.Errorf("invalid fiscal year, country or current payment regime")
	}
	values := []float64{r.GDP, r.ProjectShortfall, r.Levy, r.ServiceDue, r.ServicePaid, r.ArrearsBefore, r.ArrearsAfter, r.NewArrears, r.ProjectSpending, r.Overhead}
	for _, v := range values {
		if !econFinite(v) || v < 0 {
			return fmt.Errorf("fiscal money must be finite and nonnegative")
		}
	}
	if r.GDP <= 0 {
		return fmt.Errorf("fiscal GDP must be positive")
	}
	tol := 1e-10 * math.Max(1, math.Max(r.ServiceDue, r.GDP))
	if r.ServicePaid > r.ServiceDue+tol || math.Abs(r.ServiceDue-r.ServicePaid-r.ArrearsAfter) > tol {
		return fmt.Errorf("creditor receipts and unpaid service do not reconcile")
	}
	if r.NewArrears > r.ArrearsAfter+tol || r.ArrearsBefore > r.ServiceDue+tol {
		return fmt.Errorf("arrears stock or origin is inconsistent with due service")
	}
	if math.Abs(r.ProjectShortfall-r.Levy-r.ArrearsAfter) > tol {
		return fmt.Errorf("project shortfall must equal current-income levy plus unpaid service")
	}
	if r.ProjectShortfall == 0 && (r.Levy != 0 || r.ArrearsAfter != 0) {
		return fmt.Errorf("zero shortfall cannot have a levy or unpaid service")
	}
	if r.ProjectShortfall > 0 && (r.ProjectSpending != 0 || r.Overhead != 0) {
		return fmt.Errorf("new investment cannot precede unpaid senior debt")
	}
	return nil
}

func (t *FiscalTelemetry) Record(r FiscalYearRecord) error {
	if t == nil || t.path.Status != "open" {
		return fmt.Errorf("fiscal path is not open")
	}
	if e := fiscalRecordValid(r); e != nil {
		return e
	}
	if r.Year != t.next[r.Country] {
		return fmt.Errorf("fiscal records must include every country-year exactly once in order")
	}
	if t.next[r.Country] > 0 {
		for i := len(t.path.Records) - 1; i >= 0; i-- {
			previous := t.path.Records[i]
			if previous.Country == r.Country {
				if r.ArrearsBefore != previous.ArrearsAfter {
					return fmt.Errorf("carried arrears changed between observed country-years")
				}
				break
			}
		}
	}
	t.path.Records = append(t.path.Records, r)
	t.next[r.Country]++
	return nil
}

func (t *FiscalTelemetry) Finish(failure string) error {
	if t == nil || t.path.Status != "open" {
		return fmt.Errorf("fiscal path is not open")
	}
	if failure != "" {
		if strings.TrimSpace(failure) == "" {
			return fmt.Errorf("empty fiscal failure explanation")
		}
		t.path.Status = "failed"
		t.path.Failure = failure
		return nil
	}
	if t.next != [3]int{60, 60, 60} {
		return fmt.Errorf("a completed fiscal path requires all three countries and all60 years")
	}
	t.path.Status = "complete"
	return nil
}

func (t *FiscalTelemetry) Snapshot() FiscalPathTelemetry {
	if t == nil {
		return FiscalPathTelemetry{}
	}
	p := t.path
	p.Records = append([]FiscalYearRecord(nil), p.Records...)
	return p
}

// Frequencies retain all observed country-years, including failed/open paths.
// A caller cannot turn this descriptive report into a completed scientific
// result unless AllPathsComplete is true and the separate scientific gates pass.
// Rows are separate by country; no independence across countries is asserted.
func AggregateFiscalTelemetry(paths []FiscalPathTelemetry) (FiscalFrequencyReport, error) {
	out := FiscalFrequencyReport{Schema: "ai-race-v11-fiscal-frequency/1", Scope: "observed executed country-years; failed/open paths retained; descriptive frequencies without an independence or causal claim", Paths: len(paths)}
	index := map[string]int{}
	seenRows, triggeredRows := []map[string]bool{}, []map[string]bool{}
	key := func(classification string, country int, family string) string {
		return classification + "/" + strconv.Itoa(country) + "/" + family
	}
	for _, classification := range []string{"initial", "current"} {
		for country := 0; country < 3; country++ {
			for _, family := range []string{"D", "T", "H"} {
				index[key(classification, country, family)] = len(out.Rows)
				out.Rows = append(out.Rows, FiscalFrequencyRow{Classification: classification, Country: country, Family: family})
				seenRows = append(seenRows, map[string]bool{})
				triggeredRows = append(triggeredRows, map[string]bool{})
			}
		}
	}
	seenPaths := map[string]bool{}
	for _, p := range paths {
		if p.Schema != "ai-race-v11-fiscal-path/1" {
			return out, fmt.Errorf("unsupported fiscal path schema")
		}
		t, e := NewFiscalTelemetry(p.CaseID, p.WorldID, p.Namespace, p.PathID, p.InitialFamilies)
		if e != nil {
			return out, e
		}
		pathKey := strings.Join([]string{p.CaseID, p.WorldID, p.Namespace, p.PathID}, "\x00")
		if seenPaths[pathKey] {
			return out, fmt.Errorf("duplicate fiscal path; resume must reuse its receipt")
		}
		seenPaths[pathKey] = true
		for _, r := range p.Records {
			if e = t.Record(r); e != nil {
				return out, e
			}
		}
		switch p.Status {
		case "complete":
			if p.Failure != "" {
				return out, fmt.Errorf("complete fiscal path contains a failure")
			}
			if e = t.Finish(""); e != nil {
				return out, e
			}
			out.CompletedPaths++
		case "failed":
			if p.Failure == "" {
				return out, fmt.Errorf("failed fiscal path lacks explanation")
			}
			if e = t.Finish(p.Failure); e != nil {
				return out, e
			}
			out.FailedPaths++
		case "open":
			if p.Failure != "" {
				return out, fmt.Errorf("open fiscal path contains a hidden failure")
			}
			out.OpenPaths++
		default:
			return out, fmt.Errorf("unknown fiscal path status")
		}
		for _, r := range p.Records {
			for _, classification := range []string{"initial", "current"} {
				family := r.CurrentFamily
				if classification == "initial" {
					family = p.InitialFamilies[r.Country]
				}
				i := index[key(classification, r.Country, family)]
				row := &out.Rows[i]
				row.CountryYears++
				seenRows[i][pathKey] = true
				if r.ProjectShortfall > 0 {
					row.TriggeredYears++
					triggeredRows[i][pathKey] = true
				}
				if r.Levy > 0 {
					row.LevyYears++
				}
				if r.ArrearsAfter > 0 {
					row.UnpaidYears++
				}
				if r.ArrearsBefore > 0 || r.ArrearsAfter > 0 {
					row.ArrearsStateYears++
				}
				if r.NewArrears > 0 {
					row.NewArrearsYears++
				}
				if r.Levy > 0 && r.ArrearsAfter == 0 {
					row.LevyOnlyYears++
				}
				if r.ArrearsBefore > 0 && r.ArrearsAfter > 0 {
					row.CarriedArrearsYears++
				}
				if r.ArrearsBefore > 0 && r.ArrearsAfter == 0 {
					row.ArrearsClearedYears++
				}
				row.TotalLevy += r.Levy
				row.TotalNewArrears += r.NewArrears
				row.MaximumArrears = math.Max(row.MaximumArrears, math.Max(r.ArrearsBefore, r.ArrearsAfter))
				if !econFinite(row.TotalLevy) || !econFinite(row.TotalNewArrears) {
					return out, fmt.Errorf("nonfinite fiscal aggregate")
				}
			}
		}
	}
	for i := range out.Rows {
		row := &out.Rows[i]
		row.CountryPaths = len(seenRows[i])
		row.TriggeredPaths = len(triggeredRows[i])
		if row.CountryYears > 0 {
			v := float64(row.TriggeredYears) / float64(row.CountryYears)
			row.TriggerFrequency = &v
		}
	}
	out.AllPathsComplete = len(paths) > 0 && out.CompletedPaths == len(paths)
	return out, nil
}
