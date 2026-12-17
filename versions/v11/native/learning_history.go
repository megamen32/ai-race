package main

import "fmt"

// This is information already received by the actor for the stage-eight
// trust update. Keeping it prevents a later value estimator from forgetting
// an observed report. It contains no other actor's private type or balance.
type LearningHistoryPacket struct {
	ExtendedOwnInvested                             *Extended `json:",omitempty"`
	PublicDigest                                    string
	Country, Actor                                  int
	Owner, Person                                   uint64
	Reports                                         []float64
	Advantage                                       float64
	Available                                       bool
	OwnReturn, OwnInvested, TrustBefore, TrustAfter float64
}
type ObservedLearningPacket struct {
	Year   int
	Digest string
	Packet LearningHistoryPacket
}

func (h countryHistory) withLearning(year int, packets []LearningHistoryPacket) (countryHistory, error) {
	// Bare low-level transition fixtures have no observation stream. Both
	// actual and planning annual adapters initialize it before any decisions.
	if h.public == nil || len(packets) == 0 {
		return h, nil
	}
	copied := make(map[observerIdentity]*historyNode, len(h.private))
	for identity, node := range h.private {
		copied[identity] = node
	}
	for _, packet := range packets {
		packet.PublicDigest = historyDigest(h.public)
		packet.Reports = simulationCopySlice(packet.Reports)
		identity := observerIdentity{Owner: packet.Owner, Person: packet.Person}
		node, err := appendHistory(copied[identity], year, "learning", packet)
		if err != nil {
			return h, err
		}
		copied[identity] = node
	}
	h.private = copied
	return h, nil
}

func decodeLearningHistory(node *historyNode, data SimulationDecisionData, public map[string]*historyNode) (LearningHistoryPacket, error) {
	var packet LearningHistoryPacket
	if err := decodeHistoryPayload(node.event.Payload, &packet); err != nil {
		return packet, err
	}
	prefix := public[packet.PublicDigest]
	if prefix == nil || prefix.event.Year != node.event.Year || packet.Country != data.Country || packet.Actor != data.Actor ||
		packet.Owner != data.Own.ID || packet.Person != data.Own.Person || len(packet.Reports) != len(data.Countries[data.Country].Holders) ||
		!stateFraction(packet.TrustBefore) || !stateFraction(packet.TrustAfter) || packet.OwnInvested < 0 {
		return packet, fmt.Errorf("learning report has a different causal prefix, person or dimensions")
	}
	if packet.ExtendedOwnInvested != nil && (!packet.ExtendedOwnInvested.Valid() || packet.ExtendedOwnInvested.Float64() != packet.OwnInvested) {
		return packet, fmt.Errorf("extended learning investment projection differs")
	}
	for _, v := range append(simulationCopySlice(packet.Reports), packet.Advantage, packet.OwnReturn, packet.OwnInvested) {
		if !gameFinite(v) {
			return packet, fmt.Errorf("nonfinite retained learning report")
		}
	}
	return packet, nil
}

func ObservedLearningHistory(view PlannerObservation) ([]ObservedLearningPacket, error) {
	data, err := simulationObservationData(view)
	if err != nil {
		return nil, err
	}
	publicNodes, err := checkedHistoryNodes(data.history.public, view.GlobalYear)
	if err != nil {
		return nil, err
	}
	privateNodes, err := checkedHistoryNodes(data.history.private, view.GlobalYear)
	if err != nil {
		return nil, err
	}
	public := map[string]*historyNode{}
	for _, node := range publicNodes {
		public[node.digest] = node
	}
	var result []ObservedLearningPacket
	for _, node := range privateNodes {
		if node.event.Stage != "learning" {
			continue
		}
		packet, err := decodeLearningHistory(node, data, public)
		if err != nil {
			return nil, err
		}
		result = append(result, ObservedLearningPacket{Year: node.event.Year, Digest: node.digest, Packet: packet})
	}
	return result, nil
}
