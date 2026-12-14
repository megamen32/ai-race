package main

import (
	"encoding/hex"
	"encoding/json"
	"fmt"
	"strconv"
)

// Country streams contain locally disclosed choices. Each private stream
// contains only the observations and commitments of its owner/person pair.
// Entries are immutable, so state clones can share a prefix and later diverge.
type observerIdentity struct {
	Owner, Person uint64
}

type HistoryEvent struct {
	Year    int
	Stage   string
	Payload string // JSON, detached from the state and any callback slices
}

type historyNode struct {
	previous *historyNode
	event    HistoryEvent
	digest   string
	count    int
	verified *historyValidationRecord
	decoded  *historyDecodedCache
}

type historyValidationRecord struct {
	previous               *historyNode
	event                  HistoryEvent
	digest, previousDigest string
	count                  int
}

type countryHistory struct {
	public  *historyNode
	private map[observerIdentity]*historyNode
}

type SimulationHistoryPrefix struct {
	Public, Private string
}

type simulationHistoryView struct {
	public, private *historyNode
}

// Every holder observes this same detached physical and institutional state.
// Store it once in the country stream, so successors retain the public past.
type PublicSimulationObservation struct {
	Economy       Economy
	Countries     [3]PublicSimulationCountry
	CourseChanged [3]bool
}

// A private packet refers to its public snapshot by digest. It neither copies
// another observer's packet nor duplicates the complete public country arrays.
type PrivateSimulationObservation struct {
	PublicDigest                               string
	Country, Actor                             int
	Own                                        PrivateHolderView
	OwnPreviousFollowed, OwnCurrentFollows     bool
	Reports                                    []float64
	OwnSignal                                  float64
	ComparisonAvailable                        bool
	OwnAutonomousReturn, OwnAutonomousInvested float64
}

func publicSimulationObservation(data SimulationDecisionData) PublicSimulationObservation {
	return PublicSimulationObservation{data.Economy, data.Countries, data.CourseChanged}
}

func privateSimulationObservation(data SimulationDecisionData, publicDigest string) PrivateSimulationObservation {
	return PrivateSimulationObservation{
		PublicDigest: publicDigest, Country: data.Country, Actor: data.Actor, Own: data.Own,
		OwnPreviousFollowed: data.OwnPreviousFollowed, OwnCurrentFollows: data.OwnCurrentFollows,
		Reports: data.Reports, OwnSignal: data.OwnSignal, ComparisonAvailable: data.ComparisonAvailable,
		OwnAutonomousReturn: data.OwnAutonomousReturn, OwnAutonomousInvested: data.OwnAutonomousInvested,
	}
}

func historyDigest(node *historyNode) string {
	if node == nil {
		return ""
	}
	return node.digest
}

func (h simulationHistoryView) prefix() SimulationHistoryPrefix {
	return SimulationHistoryPrefix{Public: historyDigest(h.public), Private: historyDigest(h.private)}
}

func historyEvents(node *historyNode) []HistoryEvent {
	if node == nil {
		return nil
	}
	events := make([]HistoryEvent, node.count)
	for i := len(events) - 1; i >= 0; i-- {
		events[i] = node.event
		node = node.previous
	}
	return events
}

func (d SimulationDecisionData) PublicHistory() []HistoryEvent {
	return historyEvents(d.history.public)
}

func (d SimulationDecisionData) PrivateHistory() []HistoryEvent {
	return historyEvents(d.history.private)
}

func appendHistory(previous *historyNode, year int, stage string, payload any) (*historyNode, error) {
	raw, err := json.Marshal(payload)
	if err != nil {
		return nil, fmt.Errorf("encode observed %s event: %w", stage, err)
	}
	digest := plannerDigest("ai-race-v11/observer-history/2", historyDigest(previous), strconv.Itoa(year), stage, string(raw))
	node := &historyNode{
		previous: previous,
		event:    HistoryEvent{Year: year, Stage: stage, Payload: string(raw)},
		digest:   hex.EncodeToString(digest[:]),
		count:    1,
		decoded:  &historyDecodedCache{},
	}
	if previous != nil {
		node.count += previous.count
	}
	// This binds immutable strings and pointers, not a trust flag. Validation
	// still traverses every ancestor and detects any changed field or edge.
	node.verified = &historyValidationRecord{previous, node.event, node.digest, historyDigest(previous), node.count}
	return node, nil
}

func (h countryHistory) forObserver(owner, person uint64) simulationHistoryView {
	return simulationHistoryView{public: h.public, private: h.private[observerIdentity{Owner: owner, Person: person}]}
}

func (h countryHistory) withPrivateEvents(political PoliticalCountry, year int, stage string, payload func(int) (any, error)) (countryHistory, error) {
	private := make(map[observerIdentity]*historyNode, len(h.private)+len(political.Holders))
	for identity, prefix := range h.private {
		private[identity] = prefix
	}
	for i, holder := range political.Holders {
		identity := observerIdentity{Owner: holder.ID, Person: holder.Person}
		value, err := payload(i)
		if err != nil {
			return h, err
		}
		prefix, err := appendHistory(private[identity], year, stage, value)
		if err != nil {
			return h, err
		}
		private[identity] = prefix
	}
	h.private = private
	return h, nil
}

func (h countryHistory) withObservations(s SimulationState, country int, stage string) (countryHistory, error) {
	s.history[country] = h
	first, err := ProjectSimulation(s, country, 0, stage)
	if err != nil {
		return h, err
	}
	data := first.Data.(SimulationDecisionData)
	public, err := appendHistory(h.public, s.Year, stage+"_public", publicSimulationObservation(data))
	if err != nil {
		return h, err
	}
	h.public = public
	s.history[country] = h
	return h.withPrivateEvents(s.Countries[country], s.Year, stage, func(actor int) (any, error) {
		view, err := ProjectSimulation(s, country, actor, stage)
		if err != nil {
			return nil, err
		}
		return privateSimulationObservation(view.Data.(SimulationDecisionData), public.digest), nil
	})
}

func (h countryHistory) withInvestment(s SimulationState, country int, stage string, action InvestmentAction) (countryHistory, error) {
	p := s.Countries[country]
	if stage == "autonomous_commitments" {
		type ownCommitment struct {
			Owner, Person uint64
			Move          float64
			Target        [3]float64
			Follows       bool
		}
		updated, err := h.withPrivateEvents(p, s.Year, "own_autonomous_commitment", func(i int) (any, error) {
			holder := p.Holders[i]
			return ownCommitment{holder.ID, holder.Person, action.OwnMove[i], action.OwnTargets[i], action.OwnFollows[i]}, nil
		})
		if err != nil {
			return h, err
		}
		h = updated
	}
	projectionStage := stage
	if stage == "autonomous_commitments" {
		// Expose the committed choices visible to proposers, with the
		// upcoming central decision still absent.
		projectionStage = "proposal"
	}
	visible := investmentDecisionVisible(action, p, -1, projectionStage)
	public, err := appendHistory(h.public, s.Year, stage, visible)
	if err != nil {
		return h, err
	}
	h.public = public
	return h, nil
}

func (h countryHistory) withPower(year int, stage string, receipt PowerReceipt) (countryHistory, error) {
	type powerDisclosure struct {
		Moves         []PowerMove
		Success       bool
		ReplacedHeads []PowerHeadReplacement
	}
	disclosure := powerDisclosure{Success: receipt.Accepted && receipt.Success, ReplacedHeads: receipt.ReplacedHeads}
	for _, move := range receipt.Moves {
		move.Baseline = nil
		move.Proposed = nil
		disclosure.Moves = append(disclosure.Moves, move)
	}
	public, err := appendHistory(h.public, year, stage, disclosure)
	if err != nil {
		return h, err
	}
	h.public = public
	return h, nil
}
