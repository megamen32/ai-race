package main

import (
	"fmt"
	"strings"
)

const NumericTrainingNamespace = "ai-race-v11/numeric-training/"

// Only an independent generative controller can receive latent training
// snapshots. Actual actor callbacks retain their permitted-view-only API.
// Selection sees public identifiers, never a latent value or a future outcome.
type TrainingSampleKey struct {
	Stage                       string
	Country, Actor, GlobalYear  int
	InformationKey, CandidateID string
}
type TrainingInvestmentSample struct {
	Key      TrainingSampleKey
	View     PlannerObservation
	Prepared SimulationState
	Action   InvestmentAction
	Context  AnnualInvestmentValueContext
}
type TrainingPowerSample struct {
	Key     TrainingSampleKey
	View    PlannerObservation
	Start   PlanningPowerStart
	Action  PowerMove
	Context PowerValueContext
}
type AnnualTrainingCapture struct {
	Select     func(TrainingSampleKey) bool
	Investment func(TrainingInvestmentSample) error
	Power      func(TrainingPowerSample) error
}

func validateTrainingCapture(o AnnualOptions) error {
	if o.TrainingCapture == nil {
		return nil
	}
	if o.Mode != AnnualComponentMode || !strings.HasPrefix(o.Address.Namespace, NumericTrainingNamespace) ||
		len(o.Address.Namespace) <= len(NumericTrainingNamespace) || o.TrainingCapture.Select == nil ||
		o.TrainingCapture.Investment == nil || o.TrainingCapture.Power == nil {
		return fmt.Errorf("training capture requires an independent numeric-training component stream and all three explicit sinks")
	}
	return nil
}

// This is a generative training intervention, not a posterior draw conditional
// on an actual player's view. Its known facts remain exactly those of its own
// independently generated observation. Immutable history prefixes are shared.
func trainingSubjectiveState(s SimulationState, view PlannerObservation) (SimulationState, error) {
	data, err := simulationObservationData(view)
	if err != nil {
		return SimulationState{}, err
	}
	sample := s.Clone()
	sample.BeliefObserverCountry, sample.BeliefObserverActor = data.Country, data.Actor
	sample.PerceivedOptimal[data.Country] = sample.Countries[data.Country].Oracle
	if !sample.Follows[data.Country][data.Actor] {
		sample.PerceivedOptimal[data.Country] = sample.Countries[data.Country].Holders[data.Actor].OwnTarget
	}
	if err = CheckSimulationBeliefKnownFacts(view, sample); err != nil {
		return SimulationState{}, err
	}
	return sample, nil
}

func captureTrainingInvestment(s SimulationState, view PlannerObservation, action InvestmentAction, context AnnualInvestmentValueContext, capture *AnnualTrainingCapture) error {
	if capture == nil {
		return nil
	}
	key := trainingInvestmentKey(view, context)
	if !capture.Select(key) {
		return nil
	}
	sample, err := trainingInvestmentSample(s, view, action, context)
	if err != nil {
		return err
	}
	return capture.Investment(sample)
}

func trainingInvestmentKey(view PlannerObservation, context AnnualInvestmentValueContext) TrainingSampleKey {
	return TrainingSampleKey{Stage: context.Stage, Country: context.Country, Actor: context.Actor, GlobalYear: context.GlobalYear, InformationKey: view.InformationKey, CandidateID: context.CandidateID}
}

// The generative root of a captured investment decision. Training capture and
// the development rollout-decision mode build exactly the same detached root.
func trainingInvestmentSample(s SimulationState, view PlannerObservation, action InvestmentAction, context AnnualInvestmentValueContext) (TrainingInvestmentSample, error) {
	sample, err := trainingSubjectiveState(s, view)
	if err != nil {
		return TrainingInvestmentSample{}, err
	}
	detached, err := annualDetachedObservation(view)
	if err != nil {
		return TrainingInvestmentSample{}, err
	}
	return TrainingInvestmentSample{Key: trainingInvestmentKey(view, context), View: detached, Prepared: sample, Action: investmentDecisionClone(action), Context: context}, nil
}

func captureTrainingPower(prepared SimulationState, current SimulationState, inv InvestmentResult, cash []float64, view PlannerObservation, action PowerMove, context PowerValueContext, capture *AnnualTrainingCapture) error {
	if capture == nil {
		return nil
	}
	key := trainingPowerKey(view, context)
	if !capture.Select(key) {
		return nil
	}
	sample, err := trainingPowerSample(prepared, current, inv, cash, view, action, context)
	if err != nil {
		return err
	}
	return capture.Power(sample)
}

func trainingPowerKey(view PlannerObservation, context PowerValueContext) TrainingSampleKey {
	return TrainingSampleKey{Stage: "power:" + context.AgendaStage, Country: context.Country, Actor: context.Actor, GlobalYear: context.GlobalYear, InformationKey: view.InformationKey, CandidateID: context.CandidateID}
}

// The generative within-year root of a captured political decision, shared by
// training capture and the development rollout-decision mode.
func trainingPowerSample(prepared SimulationState, current SimulationState, inv InvestmentResult, cash []float64, view PlannerObservation, action PowerMove, context PowerValueContext) (TrainingPowerSample, error) {
	sample, err := trainingSubjectiveState(current, view)
	if err != nil {
		return TrainingPowerSample{}, err
	}
	detached, err := annualDetachedObservation(view)
	if err != nil {
		return TrainingPowerSample{}, err
	}
	start := PlanningPowerStart{Prepared: prepared.Clone(), Current: sample, Investment: cloneTrainingInvestmentResult(inv)}
	for c := range start.Cash {
		start.Cash[c] = simulationCopySlice(inv.Countries[c].Cash)
	}
	start.Cash[context.Country] = simulationCopySlice(cash)
	action.Members = simulationCopySlice(action.Members)
	action.Baseline, action.Proposed = nil, nil
	return TrainingPowerSample{Key: trainingPowerKey(view, context), View: detached, Start: start, Action: action, Context: context}, nil
}

func cloneTrainingInvestmentResult(inv InvestmentResult) InvestmentResult {
	inv.Next = inv.Next.Clone()
	for c := range inv.Countries {
		p := &inv.Countries[c]
		p.Cash = simulationCopySlice(p.Cash)
		p.AttachmentCost = simulationCopySlice(p.AttachmentCost)
		p.Returns = simulationCopySlice(p.Returns)
		p.Invested = simulationCopySlice(p.Invested)
		p.InvestedByDirection = simulationCopySlice(p.InvestedByDirection)
		p.Followers = simulationCopySlice(p.Followers)
		p.AutonomousInvested = simulationCopySlice(p.AutonomousInvested)
		p.AutonomousReturns = simulationCopySlice(p.AutonomousReturns)
		l := &p.Ledger
		l.OwnerIDs = simulationCopySlice(l.OwnerIDs)
		l.BaseCash = simulationCopySlice(l.BaseCash)
		l.CompensationLevy = simulationCopySlice(l.CompensationLevy)
		l.CompensationReceived = simulationCopySlice(l.CompensationReceived)
		l.DebtLevyBaseCash = simulationCopySlice(l.DebtLevyBaseCash)
		l.DebtLevy = simulationCopySlice(l.DebtLevy)
		l.DebtReceived = simulationCopySlice(l.DebtReceived)
		l.ProjectCashReturned = simulationCopySlice(l.ProjectCashReturned)
		l.ProgramLevy = simulationCopySlice(l.ProgramLevy)
		l.ProgramReceived = simulationCopySlice(l.ProgramReceived)
		l.ProgramRequested = simulationCopySlice(l.ProgramRequested)
		l.ProgramShortfall = simulationCopySlice(l.ProgramShortfall)
		l.RentLevy = simulationCopySlice(l.RentLevy)
		l.RentReceived = simulationCopySlice(l.RentReceived)
		l.RentRequested = simulationCopySlice(l.RentRequested)
		l.RentShortfall = simulationCopySlice(l.RentShortfall)
		l.RetiredAssets = simulationCopySlice(l.RetiredAssets)
		l.AssetWriteoffValue = simulationCopySlice(l.AssetWriteoffValue)
		l.AutonomousAssetWriteoffValue = simulationCopySlice(l.AutonomousAssetWriteoffValue)
		l.NewProductive = simulationCopySlice(l.NewProductive)
		l.AutonomousProductive = simulationCopySlice(l.AutonomousProductive)
		l.RealizedAllocation = simulationCopySlice(l.RealizedAllocation)
		l.ProgramFunding = simulationCopySlice(l.ProgramFunding)
		l.ExecutedResource = simulationCopySlice(l.ExecutedResource)
		l.AutonomousResource = simulationCopySlice(l.AutonomousResource)
		l.VetoEvents = simulationCopySlice(l.VetoEvents)
	}
	return inv
}
