package main

import (
	"fmt"
	"strconv"
	"time"
)

const OpeningAuditSchema = "ai-race-v11/opening-conditional-audit/1"

type OpeningAuditRequest struct {
	Schema, Scope, CaseID, WorldID, RootPathID, Seed, DrawStart string
	Draws, Country, MaxValueCalls                               int
	Widths                                                      [3]int
	Policies                                                    [3]Institution
	Economic                                                    FrozenEconomicInput
	Parameters                                                  map[string]float64
	PredictionPolicy, FuturePolicy                              NumericalPolicySource
	ContinuationFit0, ContinuationFit1                          FrozenModelFile
}
type OpeningAuditAction struct {
	Name, ID string
	Action   InvestmentAction
}
type OpeningAuditActionResult struct {
	Name, ID                                          string
	PredictedValue                                    float64
	HFit0, HFit1, DoubleHFit0                         float64
	HTerminalFit0, HTerminalFit1, DoubleHTerminalFit0 float64
	UnresolvedPolicySteps, ValueCalls                 int
}
type OpeningAuditDraw struct {
	DrawID  string
	Actions []OpeningAuditActionResult
}
type OpeningAuditResult struct {
	Schema, Scope, CaseID, WorldID, RootPathID, Status, Failure       string
	InformationKey, RootPosterior, PredictionPolicyID, FuturePolicyID string
	Country, Actor, PolicyHorizon, CompletedDraws                     int
	RequestedDraws                                                    int
	DrawStart, Seed                                                   string
	Scientific, FullHistoryPosteriorCalibrated, FullSolverBenchmark   bool
	Seconds                                                           float64
	Actions                                                           []OpeningAuditAction
	Draws                                                             []OpeningAuditDraw
}
type OpeningAuditOptions struct {
	Seed, DrawStart      uint64
	Draws, MaxValueCalls int
}

// Construct the same sanitized public rights actions without receiving any
// actual hidden holder. This is a fixed diagnostic set, not a deviation search.
func openingAuditActions(view PlannerObservation) ([]OpeningAuditAction, error) {
	data, err := simulationObservationData(view)
	if err != nil {
		return nil, err
	}
	public := data.Countries[data.Country]
	if view.GlobalYear != 0 || data.Stage != "rights" || data.Actor != public.Leader {
		return nil, fmt.Errorf("opening audit is only the incumbent's first rights information set")
	}
	if err = openingKnownHistory(data); err != nil {
		return nil, err
	}
	p := PoliticalCountry{Holders: make([]Holder, len(public.Holders)), Leader: public.Leader,
		Oracle: public.Oracle, Transparency: public.Transparency, Rule: public.Rule,
		AutonomyDisabled: public.AutonomyDisabled}
	for i, h := range public.Holders {
		p.Holders[i] = Holder{ID: h.ID, Person: h.Person, Control: h.Control, Allocation: h.Allocation,
			Autonomy: h.Autonomy, Political: h.Political}
	}
	baseline := DefaultInvestmentAction(p)
	candidates := []OpeningAuditAction{{Name: "retain", Action: baseline}}
	lower := p.Rule.Rights.AMin
	upper := 1.
	if p.AutonomyDisabled {
		lower, upper = 0, 0
	}
	for _, a := range []float64{lower, upper} {
		for _, o := range []float64{p.Rule.Rights.OMin, 1} {
			action := investmentDecisionClone(baseline)
			for i := range action.Autonomy {
				action.Autonomy[i] = a
			}
			action.Transparency = o
			candidates = append(candidates, OpeningAuditAction{
				Name: fmt.Sprintf("common_autonomy_%g_transparency_%g", a, o), Action: action})
		}
	}
	seen := map[string]bool{}
	result := []OpeningAuditAction{}
	for _, candidate := range candidates {
		candidate.Action = investmentDecisionVisible(candidate.Action, p, data.Actor, "rights")
		candidate.ID, err = investmentDecisionID(candidate.Action, p)
		if err != nil {
			return nil, err
		}
		if !seen[candidate.ID] {
			result = append(result, candidate)
			seen[candidate.ID] = true
		}
	}
	return result, nil
}

// The actual hidden root cannot be passed to this function. At year0 the
// existing exact joint opening sampler conditions on all known facts. Each
// posterior draw and its future events are independent of observation data
// generation, and are paired across actions and H/2H checkpoints.
func EvaluateOpeningConditionalAudit(view PlannerObservation, m *SimulationModel,
	prediction, future AnnualValueProvider, tails [2]ContinuationPredictor,
	o OpeningAuditOptions) (OpeningAuditResult, error) {
	result := OpeningAuditResult{Schema: OpeningAuditSchema, Scope: "opening conditional component audit; later selected histories and infinite continuation remain uncertified",
		Status: "open", InformationKey: view.InformationKey, RootPosterior: "exact_opening_independent_joint_type_law",
		PredictionPolicyID: prediction.ID, FuturePolicyID: future.ID, RequestedDraws: o.Draws,
		Seed: strconv.FormatUint(o.Seed, 10), DrawStart: strconv.FormatUint(o.DrawStart, 10)}
	fail := func(err error) (OpeningAuditResult, error) {
		result.Status = "failed"
		result.Failure = err.Error()
		return result, err
	}
	if m == nil || m.Normalization != FrozenUtilityNormalization() || prediction.Investment == nil ||
		future.ID == "" || future.Investment == nil || future.Power == nil || tails[0] == nil || tails[1] == nil ||
		o.Draws < 1 || o.Draws > 4096 || o.MaxValueCalls < 1 || o.DrawStart > ^uint64(0)-uint64(o.Draws-1) {
		return fail(fmt.Errorf("opening audit needs explicit bounded independent draws, two continuations and both policies"))
	}
	h := int(m.Param("H"))
	if !plannerHorizon(h, false) || float64(h) != m.Param("H") {
		return fail(fmt.Errorf("registered behavioral horizon required"))
	}
	data, err := simulationObservationData(view)
	if err != nil {
		return fail(err)
	}
	result.Country, result.Actor, result.PolicyHorizon = data.Country, data.Actor, h
	actions, err := openingAuditActions(view)
	if err != nil {
		return fail(err)
	}
	result.Actions = actions
	predictions := make([]float64, len(actions))
	for i, a := range actions {
		context := AnnualInvestmentValueContext{Actor: data.Actor, Country: data.Country, GlobalYear: 0,
			Stage: "rights", CandidateID: a.ID, FutureAmendments: true}
		detached, e := annualDetachedObservation(view)
		if e != nil {
			return fail(e)
		}
		predictions[i], err = prediction.Investment(detached, investmentDecisionClone(a.Action), context)
		if err != nil || !gameFinite(predictions[i]) {
			if err == nil {
				err = fmt.Errorf("nonfinite opening private value")
			}
			return fail(err)
		}
	}
	for j := 0; j < o.Draws; j++ {
		draw := o.DrawStart + uint64(j)
		state, e := SampleOpeningSimulationBelief(view, plannerDraws(o.Seed, "opening-conditional-audit/posterior", -1, view.InformationKey, draw, 0), m)
		if e != nil {
			return fail(e)
		}
		row := OpeningAuditDraw{DrawID: strconv.FormatUint(draw, 10)}
		for i, a := range actions {
			context := AnnualInvestmentValueContext{Actor: data.Actor, Country: data.Country, GlobalYear: 0,
				Stage: "rights", CandidateID: a.ID, FutureAmendments: true}
			sample := TrainingInvestmentSample{Key: TrainingSampleKey{Stage: "rights", Country: data.Country,
				Actor: data.Actor, GlobalYear: 0, InformationKey: view.InformationKey, CandidateID: a.ID},
				View: view, Prepared: state, Action: a.Action, Context: context}
			options := TrainingRolloutOptions{Horizon: 2 * h, PolicyHorizon: h, Paths: 1, PathStart: draw,
				Seed: o.Seed, AllowDoubledHorizon: true, MaxValueCalls: o.MaxValueCalls,
				Year:         PlanningYearOptions{Provider: future, DynamicAmendments: true, MaxValueCalls: o.MaxValueCalls},
				Continuation: tails[0],
				Checkpoints: []TrainingCheckpointSpec{{Name: "H_fit0", Horizon: h, Continuation: tails[0]},
					{Name: "H_fit1", Horizon: h, Continuation: tails[1]},
					{Name: "2H_fit0", Horizon: 2 * h, Continuation: tails[0]}}}
			evaluated, e := EvaluateTrainingInvestment(sample, m, options)
			if e != nil {
				return fail(fmt.Errorf("opening draw%s action%s: %w", row.DrawID, a.Name, e))
			}
			if len(evaluated.Checkpoints) != 3 {
				return fail(fmt.Errorf("opening audit lost an H/2H checkpoint"))
			}
			row.Actions = append(row.Actions, OpeningAuditActionResult{Name: a.Name, ID: a.ID, PredictedValue: predictions[i],
				HFit0: evaluated.Checkpoints[0].PathValues[0], HFit1: evaluated.Checkpoints[1].PathValues[0],
				DoubleHFit0:   evaluated.Checkpoints[2].PathValues[0],
				HTerminalFit0: evaluated.Checkpoints[0].TerminalValues[0], HTerminalFit1: evaluated.Checkpoints[1].TerminalValues[0],
				DoubleHTerminalFit0:   evaluated.Checkpoints[2].TerminalValues[0],
				UnresolvedPolicySteps: evaluated.UnresolvedPolicySteps, ValueCalls: evaluated.ValueCalls})
		}
		result.Draws = append(result.Draws, row)
		result.CompletedDraws++
	}
	result.Status = "complete"
	return result, nil
}

// Only the permitted view crosses into the audit evaluator. Initial hidden
// types are used to generate that observation, never as conditional samples.
func RunOpeningConditionalAudit(request OpeningAuditRequest) (OpeningAuditResult, error) {
	started := time.Now()
	base := OpeningAuditResult{Schema: OpeningAuditSchema, CaseID: request.CaseID, WorldID: request.WorldID,
		RootPathID: request.RootPathID, Status: "failed"}
	fail := func(err error) (OpeningAuditResult, error) {
		base.Failure = err.Error()
		base.Seconds = time.Since(started).Seconds()
		return base, err
	}
	if request.Schema != OpeningAuditSchema || request.Scope != "component_audit" || request.CaseID == "" ||
		request.WorldID == "" || request.Country < 0 || request.Country > 2 ||
		request.FuturePolicy.Kind != "conditional_private_value_v1" || request.PredictionPolicy.Kind != "conditional_private_value_v1" {
		return fail(fmt.Errorf("source-bound fitted policies and explicit opening component scope required"))
	}
	values := []uint64{}
	for _, value := range []string{request.RootPathID, request.Seed, request.DrawStart} {
		n, err := strconv.ParseUint(value, 10, 64)
		if err != nil || strconv.FormatUint(n, 10) != value {
			return fail(fmt.Errorf("canonical unsigned root, seed and draw identifiers required"))
		}
		values = append(values, n)
	}
	economic, _, err := BindInheritedEconomicSchedules(request.Economic.Model)
	if err != nil {
		return fail(err)
	}
	params := map[string]float64{}
	for k, v := range request.Parameters {
		params[k] = v
	}
	model := SimulationModel{Economy: economic, Parameters: params, Normalization: FrozenUtilityNormalization(),
		WorldID: request.WorldID, Years: 60, MechanismMask: 63, LeaderPerfectCountry: -1}
	prediction, err := LoadNumericalPolicy(&model, request.PredictionPolicy)
	if err != nil {
		return fail(err)
	}
	future, err := LoadNumericalPolicy(&model, request.FuturePolicy)
	if err != nil {
		return fail(err)
	}
	tail0, a0, err := LoadNumericalContinuation(&model, request.ContinuationFit0, future.ID)
	if err != nil {
		return fail(err)
	}
	tail1, a1, err := LoadNumericalContinuation(&model, request.ContinuationFit1, future.ID)
	if err != nil {
		return fail(err)
	}
	if a0.TrainingSplit != "fit0" || a1.TrainingSplit != "fit1" || a0.TrainingManifestSHA256 != a1.TrainingManifestSHA256 {
		return fail(fmt.Errorf("opening audit requires independently trained fits from one frozen population"))
	}
	address := RandomAddress{Namespace: NumericTrainingNamespace + "opening-conditional-audit/observations", World: request.WorldID, Path: values[0]}
	initial, err := InitializeSimulation(request.Economic.Initial, request.Widths, request.Policies, &model, address)
	if err != nil {
		return fail(err)
	}
	prepared, err := PrepareSimulationYear(initial, &model, address)
	if err != nil {
		return fail(err)
	}
	for c := range prepared.Countries {
		prepared.history[c], err = prepared.history[c].withObservations(prepared, c, "signals")
		if err != nil {
			return fail(err)
		}
	}
	view, err := ProjectSimulation(prepared, request.Country, prepared.Countries[request.Country].Leader, "rights")
	if err != nil {
		return fail(err)
	}
	result, err := EvaluateOpeningConditionalAudit(view, &model, prediction, future, [2]ContinuationPredictor{tail0, tail1},
		OpeningAuditOptions{Seed: values[1], DrawStart: values[2], Draws: request.Draws, MaxValueCalls: request.MaxValueCalls})
	result.CaseID, result.WorldID, result.RootPathID = request.CaseID, request.WorldID, request.RootPathID
	result.Seconds = time.Since(started).Seconds()
	return result, err
}
