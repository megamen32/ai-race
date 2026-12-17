package main

import (
	"fmt"
	"math"
)

// ConditionPreparedSimulationSignal is a single update for a proposed latent
// state at stage 2. A proposal must already explain the observed physical and
// political state, its permitted past histories and its exact own memories.
// Only the two stochastic observations in the focal packet are conditioned
// here. Calling this again for the reused packet at stage 7 would count its
// likelihood twice. This update supplies neither transition proposals nor an
// action-selection likelihood.
func ConditionPreparedSimulationSignal(view PlannerObservation, candidate SimulationState, m *SimulationModel) (SimulationState, float64, error) {
	var zero SimulationState
	data, err := simulationObservationData(view)
	if err != nil {
		return zero, 0, err
	}
	if data.Stage != "signals" || m == nil || candidate.Year != view.GlobalYear {
		return zero, 0, fmt.Errorf("signal conditioning requires the original prepared stage and matching year")
	}
	c, i := data.Country, data.Actor
	_, err = ProjectSimulation(candidate, c, i, "signals")
	if err != nil {
		return zero, 0, err
	}
	p := candidate.Countries[c]
	probability := adviceAcceptanceProbability(p, c, i, m)
	if !stateFraction(probability) {
		return zero, 0, fmt.Errorf("invalid prepared advice acceptance probability")
	}
	acceptanceWeight := math.Log1p(-probability)
	if data.OwnCurrentFollows {
		acceptanceWeight = math.Log(probability)
	}
	bias, sigma := decisionReportNoise(p, i, m)
	reportWeight, err := ObservedExtendedReturnLogLikelihood(candidate.LastAutonomousReturns[c], candidate.LastAutonomousInvested[c], candidate.ExtendedAutonomousInvested[c], candidate.LastAutonomousFollowers[c],
		experimentObserver(candidate, c, i), bias, sigma, data.Reports, data.OwnSignal, data.ComparisonAvailable)
	if err != nil {
		return zero, 0, err
	}
	weight := reportWeight + acceptanceWeight
	if math.IsInf(weight, -1) {
		return zero, weight, nil
	}
	conditioned := candidate.Clone()
	conditioned.Reports[c][i] = simulationCopySlice(data.Reports)
	conditioned.ObservedAdvantage[c][i] = data.OwnSignal
	conditioned.Follows[c][i] = data.OwnCurrentFollows
	if conditioned.BeliefObserverCountry == c && conditioned.BeliefObserverActor == i {
		conditioned.PerceivedOptimal[c] = p.Oracle
		if !data.OwnCurrentFollows {
			conditioned.PerceivedOptimal[c] = p.Holders[i].OwnTarget
		}
	}
	if err = CheckSimulationBeliefKnownFacts(view, conditioned); err != nil {
		return zero, math.Inf(-1), nil
	}
	return conditioned, weight, nil
}
