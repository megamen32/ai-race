package main

import (
	"encoding/hex"
	"encoding/json"
	"fmt"
	"strings"
)

// At the first rights decision, publicly observed course shocks are independent
// of persistent types. There are no earlier experiments or endogenous choices.
// Conditional on the observer's own type and current advice acceptance, every
// other person's joint type law is the original, independent initialization
// law. This component handles only that information set.
func SampleOpeningSimulationBelief(view PlannerObservation, draws PlanningDraws, m *SimulationModel) (SimulationState, error) {
	var zero SimulationState
	data, err := simulationObservationData(view)
	if err != nil {
		return zero, err
	}
	if m == nil || view.GlobalYear != 0 || data.Stage != "rights" ||
		draws.GlobalYear() != 0 || !strings.HasPrefix(draws.Namespace(), "ai-race-v11/planning/") {
		return zero, fmt.Errorf("opening posterior requires independent year-zero planning draws before any action disclosure")
	}
	if err = openingKnownHistory(data); err != nil {
		return zero, err
	}
	var widths [3]int
	var rules [3]Institution
	for c, p := range data.Countries {
		widths[c] = len(p.Holders) - 1
		rules[c] = p.Rule
	}
	address := RandomAddress{Namespace: draws.Namespace() + "/opening-posterior/" + hex.EncodeToString(draws.base[:]), World: m.WorldID}
	sample, err := InitializeSimulation(data.Economy, widths, rules, m, address)
	if err != nil {
		return zero, err
	}
	// The course is already disclosed. Keeping it fixed does not condition
	// the unseen types or advice draws on any latent feature of the actual path.
	sample.CourseChanged = data.CourseChanged
	for c, event := range data.CourseChanged {
		p := &sample.Countries[c]
		if event {
			if m.Param("course_rate") == 0 {
				return zero, fmt.Errorf("observed course change under zero course-arrival rate")
			}
			p.Oracle = data.Countries[c].Oracle
		}
		sample.PerceivedOptimal[c] = p.Oracle
	}
	c, i := data.Country, data.Actor
	p := &sample.Countries[c]
	h := &p.Holders[i]
	if data.Own.Competence != data.Own.BaseCompetence ||
		(m.MechanismMask&2 == 0 && (data.Own.Trust != m.OffTrust || data.Own.Loyalty != .5 || data.Own.Competence != 1)) ||
		((m.Param("trust_mean") == 0 || m.Param("trust_mean") == 1) && m.MechanismMask&2 != 0 && data.Own.Trust != m.Param("trust_mean")) {
		return zero, fmt.Errorf("observed private type is outside the opening model")
	}
	h.Trust = data.Own.Trust
	h.Loyalty = data.Own.Loyalty
	h.Competence = data.Own.Competence
	h.BaseCompetence = data.Own.BaseCompetence
	h.OwnTarget = data.Own.OwnTarget
	probability := adviceAcceptanceProbability(*p, c, i, m)
	if (probability == 0 && data.OwnCurrentFollows) || (probability == 1 && !data.OwnCurrentFollows) {
		return zero, fmt.Errorf("observed opening advice choice has zero probability")
	}
	for country, political := range sample.Countries {
		for actor := range political.Holders {
			sample.Follows[country][actor] = sampleAdviceAcceptance(political, country, actor, m, address)
		}
	}
	sample.Follows[c][i] = data.OwnCurrentFollows
	sample.BeliefObserverCountry, sample.BeliefObserverActor = c, i
	if !data.OwnCurrentFollows {
		sample.PerceivedOptimal[c] = h.OwnTarget
	}

	// Generate only the stage-two histories available to hypothetical players
	// in this opening sample. Restore the real observer's exact own prefix.
	if data.history.private != nil {
		for country := range sample.Countries {
			sample.history[country], err = sample.history[country].withObservations(sample, country, "signals")
			if err != nil {
				return zero, err
			}
		}
		sample.history[c].private[observerIdentity{Owner: h.ID, Person: h.Person}] = data.history.private
	}
	if err = CheckSimulationBeliefKnownFacts(view, sample); err != nil {
		return zero, err
	}
	return sample, nil
}

func openingKnownHistory(data SimulationDecisionData) error {
	node := data.history.private
	public := data.history.public
	if node == nil && public == nil {
		return nil
	}
	if node == nil || public == nil || node.previous != nil || node.event.Year != 0 || node.event.Stage != "signals" ||
		public.previous != nil || public.event.Year != 0 || public.event.Stage != "signals_public" {
		return fmt.Errorf("opening posterior received history beyond initial signals")
	}
	knownPublic, err := json.Marshal(publicSimulationObservation(data))
	if err != nil {
		return err
	}
	if public.event.Payload != string(knownPublic) {
		return fmt.Errorf("opening public history differs from current information")
	}
	raw, err := json.Marshal(privateSimulationObservation(data, public.digest))
	if err != nil {
		return err
	}
	if node.event.Payload != string(raw) {
		return fmt.Errorf("opening signal history differs from current information")
	}
	return nil
}
