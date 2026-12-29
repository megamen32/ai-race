package main

import (
	"fmt"
	"math"
)

// Labels integrate independent future events from an independently generated
// latent root. A single such label is not a posterior-conditioned decision
// value. A conditional estimator needs many roots, independent calibration and
// separate continuation evidence before it can enter a scientific provider.
type TrainingRolloutOptions struct {
	Horizon, PolicyHorizon, Paths, MaxValueCalls int
	Seed, PathStart                              uint64
	AllowDoubledHorizon                          bool
	Year                                         PlanningYearOptions
	Continuation                                 ContinuationPredictor
	Checkpoints                                  []TrainingCheckpointSpec
	// Optional planning-stream phase; empty keeps the training-label stream.
	// The development rollout-decision mode uses its own phase, so decision
	// rollouts never reuse the future events of fitted training labels.
	DrawPhase string
}
type TrainingCheckpointSpec struct {
	Name         string
	Horizon      int
	Continuation ContinuationPredictor
}
type TrainingCheckpointResult struct {
	Name                       string
	Horizon                    int
	PathValues, TerminalValues []float64
}
type TrainingRolloutResult struct {
	Scope, InformationKey, Namespace                           string
	FirstGlobalYear, Horizon, PolicyHorizon, Paths, ValueCalls int
	FutureAmendments, Scientific, PosteriorSample              bool
	Mean, StdError                                             float64
	PathValues, FirstYearUtility, TerminalValues               []float64
	DepartedPaths                                              int
	UnresolvedPolicySteps                                      int
	Checkpoints                                                []TrainingCheckpointResult `json:",omitempty"`
}

func trainingRolloutDraws(o TrainingRolloutOptions, key TrainingSampleKey, path uint64, year int) PlanningDraws {
	// CandidateID and the numerical horizon are deliberately absent: paired
	// alternatives and H/2H audits share the complete future-event prefix.
	phase := "generative-training-label"
	if o.DrawPhase != "" {
		phase = o.DrawPhase
	}
	return plannerDraws(o.Seed, phase+"/"+key.Stage, -1, key.InformationKey, o.PathStart+path, year)
}

func trainingRolloutOptions(m *SimulationModel, key TrainingSampleKey, o TrainingRolloutOptions) error {
	if m == nil || m.Normalization != FrozenUtilityNormalization() || key.Country < 0 || key.Country >= 3 || key.Actor < 0 ||
		key.GlobalYear < 0 || key.InformationKey == "" || key.CandidateID == "" || o.Paths < 1 || o.Paths > 1000000 ||
		o.MaxValueCalls < 1 || o.Year.MaxValueCalls < 1 || o.Continuation == nil ||
		o.Year.Provider.ID == "" || o.Year.Provider.Investment == nil || o.Year.Provider.Power == nil ||
		!plannerHorizon(o.PolicyHorizon, false) || !plannerHorizon(o.Horizon, o.AllowDoubledHorizon) ||
		(o.Horizon != o.PolicyHorizon && (!o.AllowDoubledHorizon || o.Horizon != 2*o.PolicyHorizon)) ||
		o.PathStart > ^uint64(0)-uint64(o.Paths-1) {
		return fmt.Errorf("training labels require a permitted root, independent draws, H/2H, fixed behavioral H and explicit total work/continuation bounds")
	}
	names := map[string]bool{}
	for _, checkpoint := range o.Checkpoints {
		if checkpoint.Name == "" || names[checkpoint.Name] || checkpoint.Continuation == nil ||
			(checkpoint.Horizon != o.PolicyHorizon && checkpoint.Horizon != 2*o.PolicyHorizon) || checkpoint.Horizon > o.Horizon {
			return fmt.Errorf("checkpoint requires a unique label, explicit continuation and registered H/2H")
		}
		names[checkpoint.Name] = true
	}
	return gameDiscount(m.Param("discount"))
}

func EvaluateTrainingInvestment(sample TrainingInvestmentSample, m *SimulationModel, o TrainingRolloutOptions) (TrainingRolloutResult, error) {
	if sample.Key.Stage != sample.Context.Stage || sample.Key.InformationKey != sample.View.InformationKey ||
		sample.Key.GlobalYear != sample.View.GlobalYear || sample.Key.Country != sample.Context.Country ||
		sample.Key.Actor != sample.Context.Actor || sample.Key.CandidateID != sample.Context.CandidateID {
		return TrainingRolloutResult{}, fmt.Errorf("training investment root metadata differs from its captured information")
	}
	return evaluateTrainingRoot(sample.Key, sample.View, sample.Prepared, m, o, func(draws PlanningDraws, year PlanningYearOptions) (PlanningYearStep, error) {
		year.Condition = &PlanningInvestmentCondition{Stage: sample.Context.Stage, Actor: sample.Context.Actor, Action: investmentDecisionClone(sample.Action)}
		year.Rights = nil
		return AdvancePlanningYear(sample.Prepared, sample.View, m, draws, year)
	})
}

func EvaluateTrainingPower(sample TrainingPowerSample, m *SimulationModel, o TrainingRolloutOptions) (TrainingRolloutResult, error) {
	if sample.Key.Stage != "power:"+sample.Context.AgendaStage || sample.Key.InformationKey != sample.View.InformationKey ||
		sample.Key.GlobalYear != sample.View.GlobalYear || sample.Key.Country != sample.Context.Country ||
		sample.Key.Actor != sample.Context.Actor || sample.Key.CandidateID != sample.Context.CandidateID {
		return TrainingRolloutResult{}, fmt.Errorf("training power root metadata differs from its captured information")
	}
	return evaluateTrainingRoot(sample.Key, sample.View, sample.Start.Current, m, o, func(draws PlanningDraws, year PlanningYearOptions) (PlanningYearStep, error) {
		year.Condition, year.Rights = nil, nil
		return AdvancePlanningPowerYear(sample.Start, sample.View, sample.Action, sample.Context, m, draws, year)
	})
}

func evaluateTrainingRoot(key TrainingSampleKey, view PlannerObservation, root SimulationState, m *SimulationModel, o TrainingRolloutOptions, first func(PlanningDraws, PlanningYearOptions) (PlanningYearStep, error)) (TrainingRolloutResult, error) {
	r := TrainingRolloutResult{Scope: "independent-generative conditional-response labels; not a calibrated posterior or scientific path", InformationKey: key.InformationKey,
		FirstGlobalYear: key.GlobalYear, Horizon: o.Horizon, PolicyHorizon: o.PolicyHorizon, Paths: o.Paths, FutureAmendments: true}
	if err := trainingRolloutOptions(m, key, o); err != nil {
		return r, err
	}
	data, err := simulationObservationData(view)
	if err != nil {
		return r, err
	}
	if data.Country != key.Country || data.Actor != key.Actor || key.Actor >= len(root.Countries[key.Country].Holders) {
		return r, fmt.Errorf("training label has a different focal observer")
	}
	if err = CheckSimulationBeliefKnownFacts(view, root); err != nil {
		return r, err
	}
	identity := observerIdentity{Owner: data.Own.ID, Person: data.Own.Person}
	r.Namespace = trainingRolloutDraws(o, key, 0, key.GlobalYear).Namespace()
	r.PathValues = make([]float64, o.Paths)
	r.FirstYearUtility = make([]float64, o.Paths)
	r.TerminalValues = make([]float64, o.Paths)
	for _, checkpoint := range o.Checkpoints {
		r.Checkpoints = append(r.Checkpoints, TrainingCheckpointResult{Name: checkpoint.Name, Horizon: checkpoint.Horizon,
			PathValues: make([]float64, o.Paths), TerminalValues: make([]float64, o.Paths)})
	}
	beta := m.Param("discount")
	for path := 0; path < o.Paths; path++ {
		current := root.Clone()
		currentView := view
		weight := 1.
		departed := false
		for depth := 0; depth < o.Horizon; depth++ {
			year := o.Year
			year.Rights, year.Condition = nil, nil
			remaining := o.MaxValueCalls - r.ValueCalls
			if remaining <= 0 {
				return r, fmt.Errorf("training rollout total value-call limit exhausted")
			}
			if year.MaxValueCalls > remaining {
				year.MaxValueCalls = remaining
			}
			draws := trainingRolloutDraws(o, key, uint64(path), key.GlobalYear+depth)
			var step PlanningYearStep
			if depth == 0 {
				step, err = first(draws, year)
			} else {
				step, err = AdvancePlanningYear(current, currentView, m, draws, year)
			}
			r.ValueCalls += step.ValueCalls
			if err != nil {
				return r, fmt.Errorf("training label path%d year%d: %w", path, key.GlobalYear+depth, err)
			}
			diagnostics, e := simulationPolicyDiagnostics(step, key.Country, key.Actor)
			if e != nil {
				return r, e
			}
			if diagnostics.UnresolvedPolicy {
				r.UnresolvedPolicySteps++
			}
			flow, e := MoneyFlowUtility(step.RawUtility[key.Country][key.Actor], key.GlobalYear+depth, m.Normalization)
			if e != nil {
				return r, e
			}
			if depth == 0 {
				r.FirstYearUtility[path] = flow
			}
			r.PathValues[path] += weight * flow
			weight *= beta
			next := step.Next.Countries[key.Country].Holders[key.Actor]
			if next.ID != identity.Owner {
				return r, fmt.Errorf("training continuation changed immutable ownership identity")
			}
			if next.Person != identity.Person {
				departed = true
				r.DepartedPaths++
				for j, checkpoint := range o.Checkpoints {
					if checkpoint.Horizon >= depth+1 {
						r.Checkpoints[j].PathValues[path] = r.PathValues[path]
					}
				}
				break
			}
			if step.Next.Year != key.GlobalYear+depth+1 {
				return r, fmt.Errorf("training continuation reset or duplicated the global year")
			}
			address, e := planningSimulationAddress(draws, m, "training-next-year-signals", key.GlobalYear+depth)
			if e != nil {
				return r, e
			}
			current, e = PreparePlanningObservation(step.Next, m, address)
			if e != nil {
				return r, e
			}
			currentView, e = ProjectSimulation(current, key.Country, key.Actor, "rights")
			if e != nil {
				return r, e
			}
			for j, checkpoint := range o.Checkpoints {
				if checkpoint.Horizon != depth+1 {
					continue
				}
				terminal, e := checkpoint.Continuation.Predict(currentView)
				if e != nil {
					return r, e
				}
				if len(terminal) != 1 || !gameFinite(terminal[0]) {
					return r, fmt.Errorf("invalid checkpoint continuation value")
				}
				r.Checkpoints[j].TerminalValues[path] = weight * terminal[0]
				r.Checkpoints[j].PathValues[path] = r.PathValues[path] + r.Checkpoints[j].TerminalValues[path]
				if !gameFinite(r.Checkpoints[j].PathValues[path]) {
					return r, fmt.Errorf("nonfinite checkpoint private utility")
				}
			}
		}
		if !departed {
			terminal, e := o.Continuation.Predict(currentView)
			if e != nil {
				return r, e
			}
			if len(terminal) != 1 || !gameFinite(terminal[0]) {
				return r, fmt.Errorf("training continuation must return one finite focal-person value")
			}
			r.TerminalValues[path] = weight * terminal[0]
			r.PathValues[path] += r.TerminalValues[path]
		}
		if !gameFinite(r.PathValues[path]) {
			return r, fmt.Errorf("nonfinite conditional-response label")
		}
		r.Mean += r.PathValues[path] / float64(o.Paths)
	}
	if o.Paths > 1 {
		for _, v := range r.PathValues {
			r.StdError += (v - r.Mean) * (v - r.Mean)
		}
		r.StdError = math.Sqrt(r.StdError / float64(o.Paths*(o.Paths-1)))
	}
	return r, nil
}
