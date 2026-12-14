package main

import (
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"strconv"
	"strings"
)

// ObservedSimulationPacket presents a past observation with exactly the public
// prefix already disclosed then and the private prefix preceding this packet.
// The digest identifies the update, so filtering must not score it a second time
// when rights, autonomy, proposal and power decisions reuse the same signal.
type ObservedSimulationPacket struct {
	Observation                PlannerObservation
	PacketDigest, PublicDigest string
}

func checkedHistoryNodes(last *historyNode, globalYear int) ([]*historyNode, error) {
	var reverse []*historyNode
	for node := last; node != nil; node = node.previous {
		expectedCount := 1
		if node.previous != nil {
			expectedCount = node.previous.count + 1
			if node.event.Year < node.previous.event.Year {
				return nil, fmt.Errorf("history years are not causal")
			}
		}
		if node.count != expectedCount || node.count <= 0 || node.event.Year < 0 ||
			node.event.Year > globalYear || node.event.Stage == "" {
			return nil, fmt.Errorf("invalid history count, time, stage or payload")
		}
		v := node.verified
		unchanged := v != nil && v.previous == node.previous && v.event == node.event && v.digest == node.digest && v.count == node.count && v.previousDigest == historyDigest(node.previous)
		if !unchanged {
			if !json.Valid([]byte(node.event.Payload)) {
				return nil, fmt.Errorf("invalid history payload")
			}
			digest := plannerDigest("ai-race-v11/observer-history/2", historyDigest(node.previous),
				strconv.Itoa(node.event.Year), node.event.Stage, node.event.Payload)
			if node.digest != hex.EncodeToString(digest[:]) {
				return nil, fmt.Errorf("history content differs from its prefix digest")
			}
		}
		reverse = append(reverse, node)
	}
	for left, right := 0, len(reverse)-1; left < right; left, right = left+1, right-1 {
		reverse[left], reverse[right] = reverse[right], reverse[left]
	}
	return reverse, nil
}

func decodeHistoryPayload(payload string, target any) error {
	decoder := json.NewDecoder(strings.NewReader(payload))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(target); err != nil {
		return fmt.Errorf("decode observed history: %w", err)
	}
	var extra any
	if err := decoder.Decode(&extra); err != io.EOF {
		return fmt.Errorf("observed history has trailing payload")
	}
	return nil
}

// ObservedSimulationHistory decodes only information actually held by this
// owner/person. It never has access to a SimulationState, actual RNG address,
// another private stream or the current state's unobserved latent variables.
// Successful decoding is a causal-data check, not posterior calibration.
func ObservedSimulationHistory(view PlannerObservation) ([]ObservedSimulationPacket, error) {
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
	publicByDigest := make(map[string]*historyNode, len(publicNodes))
	for _, node := range publicNodes {
		publicByDigest[node.digest] = node
	}
	var packets []ObservedSimulationPacket
	lastPublicCount := 0
	for _, node := range privateNodes {
		if node.event.Stage == "learning" {
			packet, err := decodeLearningHistory(node, data, publicByDigest)
			if err != nil {
				return nil, err
			}
			public := publicByDigest[packet.PublicDigest]
			if public.count < lastPublicCount {
				return nil, fmt.Errorf("learning report points behind already observed public facts")
			}
			lastPublicCount = public.count
			continue
		}
		if node.event.Stage == "own_autonomous_commitment" {
			var commitment struct {
				Owner, Person uint64
				Move          float64
				Target        [3]float64
				Follows       bool
			}
			if err = decodeHistoryPayload(node.event.Payload, &commitment); err != nil {
				return nil, err
			}
			if commitment.Owner != data.Own.ID || commitment.Person != data.Own.Person ||
				!stateFraction(commitment.Move) || !stateSimplex(commitment.Target, 1) {
				return nil, fmt.Errorf("private commitment belongs to another person or is invalid")
			}
			continue
		}
		if node.event.Stage != "signals" && node.event.Stage != "execution" {
			return nil, fmt.Errorf("unrecognized private observation stage %q", node.event.Stage)
		}
		var own PrivateSimulationObservation
		if err = decodeHistoryPayload(node.event.Payload, &own); err != nil {
			return nil, err
		}
		public := publicByDigest[own.PublicDigest]
		if public == nil || public.event.Year != node.event.Year ||
			public.event.Stage != node.event.Stage+"_public" || public.count < lastPublicCount {
			return nil, fmt.Errorf("private packet has no matching causal public snapshot")
		}
		if own.Country != data.Country || own.Actor != data.Actor || own.Own.ID != data.Own.ID || own.Own.Person != data.Own.Person {
			return nil, fmt.Errorf("private observation belongs to another owner or person")
		}
		var disclosed PublicSimulationObservation
		if err = decodeHistoryPayload(public.event.Payload, &disclosed); err != nil {
			return nil, err
		}
		if own.Actor < 0 || own.Actor >= len(disclosed.Countries[own.Country].Holders) {
			return nil, fmt.Errorf("private observer is absent from the disclosed state")
		}
		holder := disclosed.Countries[own.Country].Holders[own.Actor]
		if holder.ID != own.Own.ID || holder.Person != own.Own.Person {
			return nil, fmt.Errorf("private packet predates or follows this observer's tenure in its ownership row")
		}
		history := simulationHistoryView{public: public, private: node.previous}
		observation := SimulationDecisionData{
			Schema: SimulationObservationSchema, Stage: node.event.Stage,
			Country: own.Country, Actor: own.Actor, Economy: disclosed.Economy,
			Countries: disclosed.Countries, CourseChanged: disclosed.CourseChanged,
			Own: own.Own, OwnPreviousFollowed: own.OwnPreviousFollowed, OwnCurrentFollows: own.OwnCurrentFollows,
			Reports: own.Reports, OwnSignal: own.OwnSignal, ComparisonAvailable: own.ComparisonAvailable,
			OwnAutonomousReturn: own.OwnAutonomousReturn, OwnAutonomousInvested: own.OwnAutonomousInvested,
			HistoryPrefix: history.prefix(), history: history,
		}
		key, err := simulationObservationKey(observation, node.event.Year)
		if err != nil {
			return nil, err
		}
		packets = append(packets, ObservedSimulationPacket{
			Observation:  PlannerObservation{InformationKey: key, GlobalYear: node.event.Year, Data: observation},
			PacketDigest: node.digest, PublicDigest: public.digest,
		})
		lastPublicCount = public.count
	}
	return packets, nil
}
