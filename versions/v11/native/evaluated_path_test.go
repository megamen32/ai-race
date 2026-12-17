package main

import (
	"encoding/json"
	"testing"
)

func evaluatedPathFixture(t *testing.T) EvaluatedPathRequest {
	t.Helper()
	s, m, _ := annualFixture(t)
	initial, economic, _, _ := tailFixture()
	parameters := map[string]float64{}
	for k, v := range m.Parameters {
		parameters[k] = v
	}
	parameters["H"] = 6
	parameters["discount"] = .97
	parameters["compensation_cap_fraction"] = .1
	policies := [3]Institution{s.Countries[0].Rule, s.Countries[0].Rule, s.Countries[0].Rule}
	policies[0].Power.R = .51
	policies[0].Power.Te = 4
	policies[1].Power.R = 0
	policies[1].Power.Te = 0
	policies[2].Power.R = 0
	policies[2].Power.Te = 4
	return EvaluatedPathRequest{Schema: EvaluatedPathSchema, Scope: "development", CaseID: "evaluated-fixture", WorldID: "fixture", PathID: "3", Seed: "18446744073709551615", Namespace: "ai-race-v11/development/fixture", Years: 60, Widths: [3]int{2, 4, 3}, Policies: policies, Economic: FrozenEconomicInput{initial, economic}, Parameters: parameters, Policy: NumericalPolicySource{Kind: "bootstrap_indifference_v1"}, MechanismMask: 63, LeaderPerfectCountry: -1}
}

func TestEvaluatedPathRetainsAllThreeAssignedRegimesAndEveryEndpoint(t *testing.T) {
	request := evaluatedPathFixture(t)
	result, err := RunEvaluatedPath(request)
	if err != nil {
		t.Fatal(err)
	}
	if result.Status != "complete" || result.CompletedYears != 60 || len(result.Years) != 61 || len(result.Control.Records) != 183 || len(result.Fiscal.Records) != 180 || result.Scientific || result.FullSolverBenchmark {
		t.Fatal("complete numerical path lost a horizon, observation or scope boundary")
	}
	if result.Control.InitialFamilies != [3]string{"D", "T", "H"} || result.Control.InitialNominalWidths != request.Widths || result.Seed != request.Seed || result.EventNamespace != request.Namespace+"/seed/"+request.Seed {
		t.Fatal("assigned regime, width or full64-bit seed changed")
	}
	if result.Metrics["final_outcome_available"] != 1 || result.Metrics["c0_final_gdp"] != result.Years[60].GDP[0] || result.Metrics["fiscal_complete_path"] != 1 {
		t.Fatal("final output and telemetry completion disagree")
	}
	raw, err := json.Marshal(result.Years[0])
	if err != nil {
		t.Fatal(err)
	}
	var row map[string]any
	if err = json.Unmarshal(raw, &row); err != nil {
		t.Fatal(err)
	}
	if row["gdp"] == nil || row["intelligence"] == nil {
		t.Fatal("serialized endpoint lost GDP or intelligence")
	}
}

func TestEvaluatedPathRetainsFailureWithoutInventingFinalOutput(t *testing.T) {
	request := evaluatedPathFixture(t)
	request.Parameters["course_rate"] = -1
	result, err := RunEvaluatedPath(request)
	if err == nil || result.Status != "failed" || result.CompletedYears != 0 || result.Failure == "" || len(result.Control.Records) != 3 || result.Control.Status != "failed" || result.Fiscal.Status != "failed" || result.Metrics["final_outcome_available"] != 0 || result.Metrics["c0_last_observed_gdp"] <= 0 {
		t.Fatal("failed path was dropped or its missing future was treated as an observation")
	}
	request = evaluatedPathFixture(t)
	request.Years = 59
	if _, err = RunEvaluatedPath(request); err == nil {
		t.Fatal("numerical evaluation silently shortened the reporting horizon")
	}
	request = evaluatedPathFixture(t)
	request.Scope = "scientific"
	if _, err = RunEvaluatedPath(request); err == nil {
		t.Fatal("a fitted or bootstrap provider self-certified scientific results")
	}
}
