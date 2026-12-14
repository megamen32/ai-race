package main

import (
	"fmt"
	"math"
	"strconv"
	"time"
)

const DomainProbeSchema = "ai-race-v11-prescribed-domain-probe/1"
const DomainProbeNamespace = "ai-race-v11/component-domain-prescribed-release/1"

type DomainProbeRequest struct {
	Schema, CaseID, WorldID, PathID string
	Width, Delay                    int
	Rule                            Institution
	Economic                        FrozenEconomicInput
	Parameters                      map[string]float64
}

type DomainProbeYear struct {
	Year                 int     `json:"year"`
	Seconds              float64 `json:"seconds"`
	InvestmentValueCalls int     `json:"investment_value_calls"`
	PowerValueCalls      int     `json:"power_value_calls"`
	Completed            bool    `json:"completed"`
}

type DomainProbeResult struct {
	Schema                string               `json:"schema"`
	Scope                 string               `json:"scope"`
	CaseID                string               `json:"case_id"`
	WorldID               string               `json:"world_id"`
	PathID                string               `json:"path_id"`
	Width                 int                  `json:"width"`
	Status                string               `json:"status"`
	CompletedYears        int                  `json:"completed_years"`
	Failure               string               `json:"failure,omitempty"`
	FailureYear           int                  `json:"failure_year"`
	FailureStage          string               `json:"failure_stage,omitempty"`
	Scientific            bool                 `json:"scientific"`
	FullSolverBenchmark   bool                 `json:"full_solver_benchmark"`
	ProviderID            string               `json:"provider_id"`
	Seconds               float64              `json:"seconds"`
	Years                 []DomainProbeYear    `json:"years"`
	MaximumFiscalResidual float64              `json:"maximum_fiscal_residual"`
	Control               ControlPathTelemetry `json:"control_path"`
	Fiscal                FiscalPathTelemetry  `json:"fiscal_path"`
	LastCompletedState    *SimulationState     `json:"last_completed_state_on_failure,omitempty"`
}

// This is an explicitly prescribed support policy for transition-domain
// diagnosis. Its scalar scores are NOT private monetary continuations. It
// cannot be used as an estimator, search candidate, power pilot, full-solver
// performance result or scientific regime comparison.
func domainProbeProvider(delay int) AnnualValueProvider {
	return AnnualValueProvider{
		ID: "component-prescribed-autonomy-release-no-continuation-estimate",
		Investment: func(view PlannerObservation, a InvestmentAction, c AnnualInvestmentValueContext) (float64, error) {
			data, ok := view.Data.(SimulationDecisionData)
			if !ok {
				return 0, fmt.Errorf("invalid component observer type")
			}
			switch c.Stage {
			case "rights":
				score := -a.Transparency
				for i, x := range a.Autonomy {
					weight := data.Countries[c.Country].Holders[i].Control
					if c.GlobalYear >= delay {
						score += weight * x
					} else {
						score -= weight * x
					}
				}
				return score, nil
			case "autonomy":
				if c.GlobalYear >= delay {
					return a.OwnMove[c.Actor], nil
				}
				return -a.OwnMove[c.Actor], nil
			case "proposal":
				score := -a.CentralMove
				for _, v := range a.Compensations {
					score -= v / math.Max(1, data.Countries[c.Country].LastGDP)
				}
				if a.RenewPrograms {
					score--
				}
				return score, nil
			default:
				return 0, fmt.Errorf("invalid component support stage")
			}
		},
		Power: func(PlannerObservation, PowerMove, PowerValueContext) (float64, error) { return 0, nil },
	}
}

func AuditDomainPath(r DomainProbeRequest) (DomainProbeResult, error) {
	result := DomainProbeResult{Schema: DomainProbeSchema, Scope: "component transition-domain support experiment with prescribed scores; no private-value solution or regime-effect claim", CaseID: r.CaseID, WorldID: r.WorldID, PathID: r.PathID, Width: r.Width, Status: "open", FailureYear: -1}
	if r.Schema != DomainProbeSchema || (r.Width != 4 && r.Width != 20) || r.Delay < 0 || r.Delay > 59 || len(r.Parameters) == 0 {
		return result, fmt.Errorf("explicit prescribed component scope, width4/20 and a fixed delay required")
	}
	path, err := strconv.ParseUint(r.PathID, 10, 64)
	if err != nil || strconv.FormatUint(path, 10) != r.PathID {
		return result, fmt.Errorf("canonical unsigned path ID required")
	}
	if err = r.Rule.Validate(); err != nil {
		return result, err
	}
	economic, _, err := BindInheritedEconomicSchedules(r.Economic.Model)
	if err != nil {
		return result, err
	}
	parameters := map[string]float64{}
	for k, v := range r.Parameters {
		parameters[k] = v
	}
	model := SimulationModel{Economy: economic, Parameters: parameters, Normalization: FrozenUtilityNormalization(), WorldID: r.WorldID, Years: 60, MechanismMask: 63, LeaderPerfectCountry: -1}
	address := RandomAddress{Namespace: DomainProbeNamespace, World: r.WorldID, Path: path}
	state, err := InitializeSimulation(r.Economic.Initial, [3]int{r.Width, r.Width, r.Width}, [3]Institution{r.Rule, r.Rule, r.Rule}, &model, address)
	if err != nil {
		return result, err
	}
	control, err := NewControlTelemetry(r.CaseID, r.WorldID, DomainProbeNamespace, r.PathID, state)
	if err != nil {
		return result, err
	}
	family := r.Rule.Family()
	fiscal, err := NewFiscalTelemetry(r.CaseID, r.WorldID, DomainProbeNamespace, r.PathID, [3]string{family, family, family})
	if err != nil {
		return result, err
	}
	options := AnnualOptions{Mode: AnnualComponentMode, Address: address, Provider: domainProbeProvider(r.Delay)}
	result.ProviderID = options.Provider.ID
	started := time.Now()
	for year := 0; year < 60; year++ {
		begin := time.Now()
		step, cause := AdvanceSimulationYear(state, &model, options)
		row := DomainProbeYear{Year: year, Seconds: time.Since(begin).Seconds(), Completed: step.NextReady}
		for _, d := range step.InvestmentDecisions {
			row.InvestmentValueCalls += d.ValueCalls
		}
		for _, d := range step.Power {
			row.PowerValueCalls += d.ValueCalls
		}
		result.Years = append(result.Years, row)
		if step.InvestmentCompleted {
			if err = RecordInvestmentFiscalYear(fiscal, step.Prepared, step.Investment); err != nil {
				return result, err
			}
			result.MaximumFiscalResidual = math.Max(result.MaximumFiscalResidual, step.Investment.Physical.FiscalError)
		}
		if cause != nil {
			result.Status, result.Failure, result.FailureYear, result.FailureStage = "failed", cause.Error(), year, step.FailedStage
			copy := state.Clone()
			result.LastCompletedState = &copy
			break
		}
		if !step.NextReady || step.Scientific {
			return result, fmt.Errorf("prescribed component path has an invalid completion/scope receipt")
		}
		state = step.Next
		if err = control.RecordState(state); err != nil {
			return result, err
		}
		result.CompletedYears++
	}
	if result.CompletedYears == 60 {
		result.Status = "complete"
	}
	if err = control.Finish(result.Failure); err != nil {
		return result, err
	}
	if err = fiscal.Finish(result.Failure); err != nil {
		return result, err
	}
	result.Control, result.Fiscal = control.Snapshot(), fiscal.Snapshot()
	result.Seconds = time.Since(started).Seconds()
	return result, nil
}
