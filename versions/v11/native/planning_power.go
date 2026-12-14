package main

import (
	"fmt"
	"strings"
)

func powerAgendaIndex(stage string) (int, error) {
	switch stage {
	case "":
		return -1, nil
	case "emergency_expiry":
		return 0, nil
	case "election":
		return 1, nil
	case "amendment":
		return 2, nil
	case "ordinary":
		return 3, nil
	default:
		return 0, fmt.Errorf("unknown power agenda stage %q", stage)
	}
}

// RunPlanningPowerRemainder evaluates a currently disclosed candidate conditional
// on adoption, then executes all later public agenda stages. Its input is a
// subjective or independent training sample, never an actual hidden state
// handed to an actor. It retains funding, random contest outcomes and future
// amendments; the consent decision currently being valued is not recursive.
func RunPlanningPowerRemainder(s SimulationState, action PowerMove, stage string, m *SimulationModel, o PowerPhaseOptions) (SimulationState, PowerReceipt, error) {
	if !strings.HasPrefix(o.DrawNamespace, "ai-race-v11/planning/") || stage == "" {
		return s, PowerReceipt{}, fmt.Errorf("conditional power remainder requires its current agenda stage and independent planning events")
	}
	if _, err := powerAgendaIndex(stage); err != nil {
		return s, PowerReceipt{}, err
	}
	allowed := false
	switch stage {
	case "emergency_expiry":
		allowed = action.Kind == "emergency_return" || action.Kind == "emergency_capture"
	case "election":
		allowed = action.Kind == "election"
	case "amendment":
		allowed = action.Kind == "amend" || action.Kind == "retain"
	case "ordinary":
		allowed = action.Kind == "retain" || action.Kind == "purge" || action.Kind == "recall" || action.Kind == "coup" || action.Kind == "emergency_grant" || action.Kind == "emergency_return"
	}
	if !allowed {
		return s, PowerReceipt{}, fmt.Errorf("conditional power action does not belong to this agenda stage")
	}
	o.Phase = stage
	action.Members = simulationCopySlice(action.Members)
	action.Baseline, action.Proposed = nil, nil
	next, first, err := PreviewPowerMove(s, action, m, o)
	if err != nil {
		return s, first, err
	}
	if !first.Accepted {
		return s, first, fmt.Errorf("conditional power action is infeasible: %s", first.Reason)
	}
	if o.commit != nil {
		disclosed := first
		if action.Kind == "retain" {
			disclosed = PowerReceipt{}
		}
		if err = o.commit("power_"+stage, disclosed); err != nil {
			return s, first, err
		}
	}
	result := powerReceipt(s.Countries[o.Country], o)
	result.Accepted, result.Success, result.Conditional = true, true, true
	result.Reason = "conditional_power_remainder_completed"
	powerMergeReceipt(&result, first)
	o.AvailableCash = gameCopy(first.CashAfter)
	last, remainder, err := runPowerPhaseAfter(next, m, o, stage)
	powerMergeReceipt(&result, remainder)
	if err != nil {
		return s, result, err
	}
	return last, result, nil
}

type planningPowerCondition struct {
	Action PowerMove
	Stage  string
}
