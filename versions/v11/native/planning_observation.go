package main

import "fmt"

// PreparePlanningObservation exposes the same beginning-of-year information
// boundary used by actual annual decisions and continuation training. The
// current signal packet must be recorded before a terminal predictor sees the
// view: lag0 and history counts are part of its declared input features.
// This records already permitted information, without drawing a second signal.
func PreparePlanningObservation(s SimulationState, m *SimulationModel, address RandomAddress) (SimulationState, error) {
	prepared, err := PrepareSimulationYear(s, m, address)
	if err != nil {
		return prepared, err
	}
	for c := range prepared.Countries {
		prepared.history[c], err = prepared.history[c].withObservations(prepared, c, "signals")
		if err != nil {
			return prepared, fmt.Errorf("planning signal history country%d: %w", c, err)
		}
	}
	return prepared, nil
}
