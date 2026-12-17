package main

import "reflect"

// Parsed-feature caches are implementation state, not facts known by a player.
// Validate both immutable history chains before comparing their bound digests
// and every exposed field. Generic finite-game observations retain deep equality.
func samePlannerObservationData(left, right any, year int) (bool, error) {
	a, isSimulation := left.(SimulationDecisionData)
	if !isSimulation {
		return reflect.DeepEqual(left, right), nil
	}
	b, ok := right.(SimulationDecisionData)
	if !ok {
		return false, nil
	}
	for _, data := range []SimulationDecisionData{a, b} {
		if data.HistoryPrefix != data.history.prefix() {
			return false, nil
		}
		for _, node := range []*historyNode{data.history.public, data.history.private} {
			if _, err := checkedHistoryNodes(node, year); err != nil {
				return false, err
			}
		}
	}
	a.history, b.history = simulationHistoryView{}, simulationHistoryView{}
	return reflect.DeepEqual(a, b), nil
}
