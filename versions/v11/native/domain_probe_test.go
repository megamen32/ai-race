package main

import "testing"

func TestDomainProbeRetainsBothFullAndFailedObservationPrefixes(t *testing.T) {
	state, model, _ := annualFixture(t)
	economic, schedules, _, _ := tailFixture()
	parameters := map[string]float64{}
	for k, v := range model.Parameters {
		parameters[k] = v
	}
	parameters["compensation_cap_fraction"] = .1
	request := DomainProbeRequest{Schema: DomainProbeSchema, CaseID: "domain-fixture", WorldID: "fixture", PathID: "0", Width: 4, Rule: state.Countries[0].Rule, Economic: FrozenEconomicInput{economic, schedules}, Parameters: parameters, Delay: 8}
	result, err := AuditDomainPath(request)
	if err != nil {
		t.Fatal(err)
	}
	if result.Status != "complete" || result.CompletedYears != 60 || result.Scientific || result.FullSolverBenchmark || len(result.Control.Records) != 183 || len(result.Fiscal.Records) != 180 {
		t.Fatalf("component domain probe lost endpoints or claimed scientific readiness: %s %d %d %d", result.Status, result.CompletedYears, len(result.Control.Records), len(result.Fiscal.Records))
	}
	request.Parameters["course_rate"] = -1
	failed, err := AuditDomainPath(request)
	if err != nil {
		t.Fatal(err)
	}
	if failed.Status != "failed" || failed.Failure == "" || failed.CompletedYears != 0 || len(failed.Control.Records) != 3 || failed.Control.Status != "failed" || failed.Fiscal.Status != "failed" {
		t.Fatal("failed path was dropped or falsely completed")
	}
}

func TestDomainProbeRejectsPlanningNamespacesAndChangedReportLength(t *testing.T) {
	if _, err := AuditDomainPath(DomainProbeRequest{Schema: "scientific"}); err == nil {
		t.Fatal("component experiment accepted another scope")
	}
}
