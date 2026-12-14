package main

import (
	"fmt"
	"sort"
	"sync"
)

type historyOwnCommitment struct {
	Owner, Person uint64
	Move          float64
	Target        [3]float64
	Follows       bool
}
type historyDecoded struct {
	raw, stage string
	public     PublicSimulationObservation
	private    PrivateSimulationObservation
	learning   LearningHistoryPacket
	commitment historyOwnCommitment
	err        error
}
type historyDecodedCache struct {
	once  sync.Once
	value historyDecoded
}

func decodeFeatureHistoryNode(node *historyNode) historyDecoded {
	out := historyDecoded{raw: node.event.Payload, stage: node.event.Stage}
	switch out.stage {
	case "signals_public", "execution_public":
		out.err = decodeHistoryPayload(out.raw, &out.public)
	case "signals", "execution":
		out.err = decodeHistoryPayload(out.raw, &out.private)
	case "learning":
		out.err = decodeHistoryPayload(out.raw, &out.learning)
	case "own_autonomous_commitment":
		out.err = decodeHistoryPayload(out.raw, &out.commitment)
	default:
		out.err = fmt.Errorf("unknown feature-history packet")
	}
	return out
}

// Cached decoded slices never leave this private feature-only reader. Public
// history APIs continue to return detached decoded observations. A modified
// payload cannot reuse this cache, even if a caller rebuilds its digest.
func featureHistoryNode(node *historyNode) (historyDecoded, error) {
	if node.decoded == nil {
		value := decodeFeatureHistoryNode(node)
		return value, value.err
	}
	node.decoded.once.Do(func() { node.decoded.value = decodeFeatureHistoryNode(node) })
	value := node.decoded.value
	if value.raw != node.event.Payload || value.stage != node.event.Stage {
		value = decodeFeatureHistoryNode(node)
	}
	return value, value.err
}

type featureHistorySnapshot struct {
	year int
	data SimulationDecisionData
}

var permittedHistoryLags = []int{0, 1, 2, 4, 8, 16, 32, 64, 128}

// Validate the whole causal prefix, decode each immutable shared snapshot
// once, and materialize only the nine observations used by the unchanged
// finite feature map. No history or ownership check is discarded.
func permittedLaggedHistory(view PlannerObservation, data SimulationDecisionData) ([]featureHistorySnapshot, []ObservedLearningPacket, error) {
	publicNodes, err := checkedHistoryNodes(data.history.public, view.GlobalYear)
	if err != nil {
		return nil, nil, err
	}
	privateNodes, err := checkedHistoryNodes(data.history.private, view.GlobalYear)
	if err != nil {
		return nil, nil, err
	}
	public := map[string]*historyNode{}
	for _, node := range publicNodes {
		public[node.digest] = node
	}
	selected := make([]*historyNode, len(permittedHistoryLags))
	learned := make([]*historyNode, len(permittedHistoryLags))
	lastCount := 0
	for _, node := range privateNodes {
		packet, e := featureHistoryNode(node)
		if e != nil {
			return nil, nil, e
		}
		switch node.event.Stage {
		case "own_autonomous_commitment":
			own := packet.commitment
			if own.Owner != data.Own.ID || own.Person != data.Own.Person || !stateFraction(own.Move) || !stateSimplex(own.Target, 1) {
				return nil, nil, fmt.Errorf("feature history contains another person's commitment")
			}
		case "learning":
			own := packet.learning
			p := public[own.PublicDigest]
			if p == nil || p.event.Year != node.event.Year || p.count < lastCount || own.Country != data.Country || own.Actor != data.Actor || own.Owner != data.Own.ID || own.Person != data.Own.Person || len(own.Reports) != len(data.Countries[data.Country].Holders) || !stateFraction(own.TrustBefore) || !stateFraction(own.TrustAfter) || own.OwnInvested < 0 {
				return nil, nil, fmt.Errorf("invalid feature learning history identity or causality")
			}
			for _, v := range []float64{own.Advantage, own.OwnReturn, own.OwnInvested} {
				if !gameFinite(v) {
					return nil, nil, fmt.Errorf("nonfinite feature learning history")
				}
			}
			for _, v := range own.Reports {
				if !gameFinite(v) {
					return nil, nil, fmt.Errorf("nonfinite feature learning report")
				}
			}
			lastCount = p.count
			for k, lag := range permittedHistoryLags {
				if node.event.Year <= view.GlobalYear-lag {
					learned[k] = node
				}
			}
		case "signals", "execution":
			own := packet.private
			p := public[own.PublicDigest]
			if p == nil || p.event.Year != node.event.Year || p.event.Stage != node.event.Stage+"_public" || p.count < lastCount || own.Country != data.Country || own.Actor != data.Actor || own.Own.ID != data.Own.ID || own.Own.Person != data.Own.Person {
				return nil, nil, fmt.Errorf("invalid feature observation identity or causal public prefix")
			}
			shared, e := featureHistoryNode(p)
			if e != nil {
				return nil, nil, e
			}
			if own.Actor < 0 || own.Actor >= len(shared.public.Countries[own.Country].Holders) {
				return nil, nil, fmt.Errorf("past feature observer absent from public snapshot")
			}
			holder := shared.public.Countries[own.Country].Holders[own.Actor]
			if holder.ID != own.Own.ID || holder.Person != own.Own.Person {
				return nil, nil, fmt.Errorf("past feature packet belongs to another tenure")
			}
			lastCount = p.count
			for k, lag := range permittedHistoryLags {
				if node.event.Year <= view.GlobalYear-lag {
					selected[k] = node
				}
			}
		default:
			return nil, nil, fmt.Errorf("unrecognized private feature history stage")
		}
	}
	unique := func(nodes []*historyNode) []*historyNode {
		seen := map[*historyNode]bool{}
		var out []*historyNode
		for _, n := range nodes {
			if n != nil && !seen[n] {
				seen[n] = true
				out = append(out, n)
			}
		}
		sort.Slice(out, func(i, j int) bool { return out[i].count < out[j].count })
		return out
	}
	var observations []featureHistorySnapshot
	for _, node := range unique(selected) {
		packet, e := featureHistoryNode(node)
		if e != nil {
			return nil, nil, e
		}
		own := packet.private
		prefix := public[own.PublicDigest]
		shared, e := featureHistoryNode(prefix)
		if e != nil {
			return nil, nil, e
		}
		disclosed := shared.public
		if own.Actor < 0 || own.Actor >= len(disclosed.Countries[own.Country].Holders) {
			return nil, nil, fmt.Errorf("feature history observer absent from public snapshot")
		}
		holder := disclosed.Countries[own.Country].Holders[own.Actor]
		if holder.ID != own.Own.ID || holder.Person != own.Own.Person {
			return nil, nil, fmt.Errorf("feature snapshot belongs to another person")
		}
		observations = append(observations, featureHistorySnapshot{node.event.Year, SimulationDecisionData{Country: own.Country, Actor: own.Actor, Economy: disclosed.Economy, Countries: disclosed.Countries, CourseChanged: disclosed.CourseChanged, Own: own.Own, OwnPreviousFollowed: own.OwnPreviousFollowed, OwnCurrentFollows: own.OwnCurrentFollows, Reports: own.Reports, OwnSignal: own.OwnSignal, ComparisonAvailable: own.ComparisonAvailable, OwnAutonomousReturn: own.OwnAutonomousReturn, OwnAutonomousInvested: own.OwnAutonomousInvested}})
	}
	var learning []ObservedLearningPacket
	for _, node := range unique(learned) {
		p, e := featureHistoryNode(node)
		if e != nil {
			return nil, nil, e
		}
		learning = append(learning, ObservedLearningPacket{Year: node.event.Year, Digest: node.digest, Packet: p.learning})
	}
	return observations, learning, nil
}
