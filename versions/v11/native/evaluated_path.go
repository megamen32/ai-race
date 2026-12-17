package main

import (
	"fmt"
	"math"
	"strconv"
	"strings"
	"time"
)

const EvaluatedPathSchema = "ai-race-v11/evaluated-path/1"

type EvaluatedPathRequest struct {
	Schema, Scope, CaseID, WorldID, PathID, Seed, Namespace string
	Years                                                   int
	Widths                                                  [3]int
	Policies                                                [3]Institution
	Economic                                                FrozenEconomicInput
	Parameters                                              map[string]float64
	Policy                                                  NumericalPolicySource
	MechanismMask                                           uint8
	OffTrust                                                float64
	LeaderPerfect                                           bool
	LeaderPerfectCountry                                    int
	Audit                                                   bool
	AmendmentFinalists                                      []Institution
}
type EvaluatedPathYear struct {
	Year                                                                               int        `json:"year"`
	GDP                                                                                [3]float64 `json:"gdp"`
	Intelligence                                                                       [3]float64 `json:"intelligence"`
	WeightedAutonomy, Transparency, MeanTrust, Tenure                                  [3]float64
	Seconds                                                                            float64 `json:"seconds"`
	InvestmentValueCalls, PowerValueCalls                                              int
	InvestmentCandidateCap, InvestmentIterationCap, InvestmentCycle, PowerCandidateCap [3]bool
	LargestFoundInvestmentDeviation                                                    [3]float64
	Families                                                                           [3]string
}
type EvaluatedPathResult struct {
	Schema              string               `json:"schema"`
	Scope               string               `json:"scope"`
	CaseID              string               `json:"case_id"`
	WorldID             string               `json:"world_id"`
	PathID              string               `json:"path_id"`
	Namespace           string               `json:"namespace"`
	EventNamespace      string               `json:"event_namespace"`
	Seed                string               `json:"seed"`
	ProviderID          string               `json:"provider_id"`
	Status              string               `json:"status"`
	Failure             string               `json:"failure,omitempty"`
	FailureStage        string               `json:"failure_stage,omitempty"`
	CompletedYears      int                  `json:"completed_years"`
	FailureYear         int                  `json:"failure_year"`
	Scientific          bool                 `json:"scientific"`
	FullSolverBenchmark bool                 `json:"full_solver_benchmark"`
	Seconds             float64              `json:"seconds"`
	Years               []EvaluatedPathYear  `json:"years"`
	Metrics             map[string]float64   `json:"metrics"`
	Control             ControlPathTelemetry `json:"control_path"`
	Fiscal              FiscalPathTelemetry  `json:"fiscal_path"`
}

func evaluatedEndpoint(s SimulationState, m *SimulationModel) (EvaluatedPathYear, error) {
	row := EvaluatedPathYear{Year: s.Year}
	for c, p := range s.Countries {
		row.GDP[c] = EconomicOutput(s.Economy, c, s.Year, &m.Economy)
		row.Intelligence[c] = math.Log1p(s.Economy.Stocks[c][EconD] / m.Economy.Constants[EconResearchScale])
		row.Transparency[c], row.Tenure[c] = p.Transparency, float64(p.Tenure)
		row.Families[c] = EffectivePowerFamily(p)
		mass := 0.
		for _, h := range p.Holders {
			if h.Political {
				mass += h.Control
				row.WeightedAutonomy[c] += h.Control * h.Autonomy
				row.MeanTrust[c] += h.Control * h.Trust
			}
		}
		if mass <= 0 || !gameFinite(row.GDP[c]) || !gameFinite(row.Intelligence[c]) {
			return row, fmt.Errorf("invalid evaluated economic endpoint")
		}
		row.WeightedAutonomy[c] /= mass
		row.MeanTrust[c] /= mass
	}
	return row, nil
}

// A complete60-year execution of a frozen numerical decision policy, with all
// three interacting economies and lossless fiscal/control observations.
// Development execution never self-certifies independent scientific gates.
func RunEvaluatedPath(request EvaluatedPathRequest) (EvaluatedPathResult, error) {
	result := EvaluatedPathResult{Schema: EvaluatedPathSchema, Scope: "complete reporting-horizon numerical policy evaluation; independent scientific eligibility is not asserted", CaseID: request.CaseID, WorldID: request.WorldID, PathID: request.PathID, Namespace: request.Namespace, Status: "open", FailureYear: -1}
	start := time.Now()
	failure := func(year int, cause error) (EvaluatedPathResult, error) {
		result.Status, result.Failure, result.FailureYear = "failed", cause.Error(), year
		result.Seconds = time.Since(start).Seconds()
		return result, cause
	}
	if request.Schema != EvaluatedPathSchema || request.Scope != "development" || request.Years != 60 || request.MechanismMask > 63 || !stateFraction(request.OffTrust) || request.LeaderPerfectCountry < -1 || request.LeaderPerfectCountry > 2 || !strings.HasPrefix(request.Namespace, "ai-race-v11/") || strings.Contains(request.Namespace, "/planning/") {
		return failure(-1, fmt.Errorf("explicit development scope,60-year reporting horizon and declared mechanisms required"))
	}
	path, err := strconv.ParseUint(request.PathID, 10, 64)
	if err != nil || strconv.FormatUint(path, 10) != request.PathID {
		return failure(-1, fmt.Errorf("canonical unsigned path ID required"))
	}
	seed, err := strconv.ParseUint(request.Seed, 10, 64)
	if err != nil || strconv.FormatUint(seed, 10) != request.Seed {
		return failure(-1, fmt.Errorf("canonical unsigned seed required"))
	}
	for c := 0; c < 3; c++ {
		if request.Widths[c] < 2 || request.Widths[c] > 20 {
			return failure(-1, fmt.Errorf("political width outside registered support"))
		}
		if err = request.Policies[c].Validate(); err != nil {
			return failure(-1, err)
		}
	}
	economic, _, err := BindInheritedEconomicSchedules(request.Economic.Model)
	if err != nil {
		return failure(-1, err)
	}
	params := map[string]float64{}
	for k, v := range request.Parameters {
		params[k] = v
	}
	h := int(params["H"])
	if !plannerHorizon(h, false) || float64(h) != params["H"] {
		return failure(-1, fmt.Errorf("registered behavioral horizon required"))
	}
	model := SimulationModel{Economy: economic, Parameters: params, Normalization: FrozenUtilityNormalization(), WorldID: request.WorldID, Years: 60, MechanismMask: request.MechanismMask, OffTrust: request.OffTrust, LeaderPerfect: request.LeaderPerfect, LeaderPerfectCountry: request.LeaderPerfectCountry}
	provider, err := LoadNumericalPolicy(&model, request.Policy)
	if err != nil {
		return failure(-1, err)
	}
	result.ProviderID = provider.ID
	// Seed is a canonical uint64 string on the wire, never a JSON float.
	// Encode it into the event stream while retaining the requested study
	// namespace in telemetry; publish both so replay is unambiguous.
	eventNamespace := request.Namespace + "/seed/" + strconv.FormatUint(seed, 10)
	result.EventNamespace, result.Seed = eventNamespace, request.Seed
	address := RandomAddress{Namespace: eventNamespace, World: request.WorldID, Path: path}
	state, err := InitializeSimulation(request.Economic.Initial, request.Widths, request.Policies, &model, address)
	if err != nil {
		return failure(-1, err)
	}
	control, err := NewControlTelemetry(request.CaseID, request.WorldID, request.Namespace, request.PathID, state)
	if err != nil {
		return failure(-1, err)
	}
	families := [3]string{}
	for c := range families {
		families[c] = request.Policies[c].Family()
	}
	fiscal, err := NewFiscalTelemetry(request.CaseID, request.WorldID, request.Namespace, request.PathID, families)
	if err != nil {
		return failure(-1, err)
	}
	row, err := evaluatedEndpoint(state, &model)
	if err != nil {
		return failure(-1, err)
	}
	result.Years = append(result.Years, row)
	options := AnnualOptions{Mode: AnnualComponentMode, Address: address, Provider: provider, Audit: request.Audit, DynamicAmendments: true, AmendmentFinalists: request.AmendmentFinalists}
	maximumFiscal, unresolvedYears := 0., 0
	for year := 0; year < 60; year++ {
		tick := time.Now()
		step, cause := AdvanceSimulationYear(state, &model, options)
		if step.InvestmentCompleted {
			if err = RecordInvestmentFiscalYear(fiscal, step.Prepared, step.Investment); err != nil {
				cause = err
			}
			maximumFiscal = math.Max(maximumFiscal, step.Investment.Physical.FiscalError)
		}
		if cause != nil {
			result.Status, result.Failure, result.FailureYear, result.FailureStage = "failed", cause.Error(), year, step.FailedStage
			break
		}
		if !step.NextReady || step.Scientific {
			return failure(year, fmt.Errorf("numerical path lost its explicit execution scope"))
		}
		state = step.Next
		if err = control.RecordState(state); err != nil {
			return failure(year, err)
		}
		row, err = evaluatedEndpoint(state, &model)
		if err != nil {
			return failure(year, err)
		}
		row.Seconds = time.Since(tick).Seconds()
		unresolved := false
		for c := 0; c < 3; c++ {
			d := step.InvestmentDecisions[c]
			p := step.Power[c]
			row.InvestmentValueCalls += d.ValueCalls
			row.PowerValueCalls += p.ValueCalls
			row.InvestmentCandidateCap[c], row.InvestmentIterationCap[c], row.InvestmentCycle[c], row.PowerCandidateCap[c] = d.CandidateCapHit, d.IterationCapHit, d.CycleDetected, p.CandidateLimitHit
			for _, stage := range d.Stages {
				row.LargestFoundInvestmentDeviation[c] = math.Max(row.LargestFoundInvestmentDeviation[c], stage.LastFoundDeviation)
			}
			unresolved = unresolved || d.IterationCapHit || d.CycleDetected
		}
		if unresolved {
			unresolvedYears++
		}
		result.Years = append(result.Years, row)
		result.CompletedYears++
	}
	if result.CompletedYears == 60 {
		result.Status = "complete"
	}
	if err = control.Finish(result.Failure); err != nil {
		return failure(result.CompletedYears, err)
	}
	if err = fiscal.Finish(result.Failure); err != nil {
		return failure(result.CompletedYears, err)
	}
	result.Control, result.Fiscal = control.Snapshot(), fiscal.Snapshot()
	result.Metrics, err = FiscalNumericMetrics(result.Fiscal)
	if err != nil {
		return failure(result.CompletedYears, err)
	}
	result.Metrics["completed_years"] = float64(result.CompletedYears)
	result.Metrics["unresolved_iteration_years"] = float64(unresolvedYears)
	result.Metrics["maximum_fiscal_residual"] = maximumFiscal
	result.Metrics["final_outcome_available"] = simulationFeatureFlag(result.Status == "complete")
	for c := 0; c < 3; c++ {
		prefix := "c" + strconv.Itoa(c) + "_"
		last := result.Years[len(result.Years)-1]
		result.Metrics[prefix+"last_observed_gdp"] = last.GDP[c]
		result.Metrics[prefix+"final_gdp"] = 0
		if result.Status == "complete" {
			result.Metrics[prefix+"final_gdp"] = last.GDP[c]
		}
		maximum := 0.
		for _, year := range result.Years {
			maximum = math.Max(maximum, year.Intelligence[c])
		}
		result.Metrics[prefix+"maximum_intelligence_observed"] = maximum
	}
	result.Seconds = time.Since(start).Seconds()
	if result.Status != "complete" {
		return result, fmt.Errorf("%s", result.Failure)
	}
	return result, nil
}
