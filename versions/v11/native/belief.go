package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
)

const SimulationObservationSchema = "ai-race-v11-permitted-simulation-view/1"

type PublicSimulationCountry struct {
	Holders                       []PublicHolderView
	AutonomousExperimentAvailable []bool
	// Historical performers/categories belong to the completed experiment,
	// not necessarily to the current head of the same ownership row.
	AutonomousExperimentPersons   []uint64
	AutonomousExperimentFollowers []bool
	Leader, Tenure                int
	Oracle                        [3]float64
	Fear, Transparency, LastGDP   float64
	Rule                          Institution
	EmergencyRemaining            int
	EmergencyCaptured             bool
	ProgramAuthors                [3]uint64
	AutonomyDisabled              bool
}

// Every field below is a current permitted observation, not an actual random
// address or a hidden state handle. Reports are ONLY the focal observer's
// prepared noisy reports. The observer knows its own realized return and
// experimental outcome; another person's true return is never copied.
//
// Prior allegiance is public only for a funded autonomous experiment. In
// particular, the incumbent's zero-autonomy private allegiance must not become
// a public signal merely because it is retained for its own future flattery.
// Current Follows and private OwnTarget are exposed for the observer alone at
// every stage, including rights and autonomy. A later publicly proposed action
// belongs in the decision layer's explicitly disclosed action, not here.
type SimulationDecisionData struct {
	ExtendedOwnAutonomousInvested              *Extended `json:",omitempty"`
	Schema, Stage                              string
	Country, Actor                             int
	Economy                                    Economy
	Countries                                  [3]PublicSimulationCountry
	CourseChanged                              [3]bool
	Own                                        PrivateHolderView
	OwnPreviousFollowed, OwnCurrentFollows     bool
	Reports                                    []float64
	OwnSignal                                  float64
	ComparisonAvailable                        bool
	OwnAutonomousReturn, OwnAutonomousInvested float64
	HistoryPrefix                              SimulationHistoryPrefix
	history                                    simulationHistoryView
}

type SimulationPosteriorReceipt struct {
	Method              string   `json:"method"`
	PosteriorCalibrated bool     `json:"posterior_calibrated"`
	RequiredEvidence    []string `json:"required_evidence"`
}

var ErrSimulationPosteriorUncalibrated = errors.New("production posterior/history filter is not calibrated; prior-reset samples cannot close the scientific information gate")
var ErrStaleSimulationPrivatePacket = errors.New("stale-private-packet: current observer Person differs from prepared packet owner; prepare fresh observer information before projecting")

func simulationObservationKey(data SimulationDecisionData, year int) (string, error) {
	if data.Schema != SimulationObservationSchema || year < 0 || data.Stage == "" || len(data.Stage) > 64 || strings.TrimSpace(data.Stage) != data.Stage || data.Country < 0 || data.Country > 2 || data.Actor < 0 || data.Actor >= len(data.Countries[data.Country].Holders) {
		return "", fmt.Errorf("invalid typed simulation observation")
	}
	if data.HistoryPrefix != data.history.prefix() {
		return "", fmt.Errorf("simulation observation history digest differs from its prefix")
	}
	raw, err := json.Marshal(struct {
		GlobalYear int
		Data       SimulationDecisionData
	}{year, data})
	if err != nil {
		return "", err
	}
	sum := sha256.Sum256(append([]byte(SimulationObservationSchema+"\x00"), raw...))
	return hex.EncodeToString(sum[:]), nil
}

func simulationObservationData(view PlannerObservation) (SimulationDecisionData, error) {
	data, ok := view.Data.(SimulationDecisionData)
	if !ok {
		return SimulationDecisionData{}, fmt.Errorf("simulation planner requires the exact permitted observation type")
	}
	key, err := simulationObservationKey(data, view.GlobalYear)
	if err != nil {
		return SimulationDecisionData{}, err
	}
	if key != view.InformationKey {
		return SimulationDecisionData{}, fmt.Errorf("simulation observation key does not bind its known facts and global year")
	}
	return data, nil
}

// ProjectSimulation is the sole boundary that may inspect actual state before
// planning. All slices in the returned typed view are detached from that state.
// It neither samples a posterior nor declares the current snapshot sufficient
// for Bayesian inference about hidden histories.
func ProjectSimulation(s SimulationState, country, actor int, stage string) (PlannerObservation, error) {
	var view PlannerObservation
	if s.Year < 0 || country < 0 || country > 2 || actor < 0 || actor >= len(s.Countries[country].Holders) || stage == "" || len(stage) > 64 || strings.TrimSpace(stage) != stage {
		return view, fmt.Errorf("invalid simulation observer, year or stage")
	}
	data := SimulationDecisionData{Schema: SimulationObservationSchema, Stage: stage, Country: country, Actor: actor, Economy: s.Economy, CourseChanged: s.CourseChanged, ComparisonAvailable: s.ComparisonAvailable[country]}
	for c, p := range s.Countries {
		for _, value := range s.Economy.Stocks[c] {
			if !stateFinite(value) || value < 0 {
				return view, fmt.Errorf("invalid public economic stock")
			}
		}
		if s.Economy.Stocks[c][EconK] <= 0 || s.Economy.Stocks[c][EconF] <= 0 || s.Economy.Previous[c] < 0 || s.Economy.Previous[c] > 2 {
			return view, fmt.Errorf("invalid public economic state")
		}
		if err := p.ValidateAgainstPhysical([3]float64{s.Economy.Stocks[c][EconK], s.Economy.Stocks[c][EconH], s.Economy.Stocks[c][EconE]}); err != nil {
			return view, err
		}
		n := len(p.Holders)
		if len(s.LastAutonomousInvested[c]) != n || len(s.LastAutonomousPersons[c]) != n || len(s.LastAutonomousFollowers[c]) != n {
			return view, fmt.Errorf("missing remembered public experiment availability, performer or category")
		}
		public := PublicSimulationCountry{Holders: make([]PublicHolderView, n), AutonomousExperimentAvailable: make([]bool, n), AutonomousExperimentPersons: make([]uint64, n), AutonomousExperimentFollowers: make([]bool, n), Leader: p.Leader, Tenure: p.Tenure, Oracle: p.Oracle, Fear: p.Fear, Transparency: p.Transparency, LastGDP: p.LastGDP, Rule: p.Rule, EmergencyRemaining: p.EmergencyRemaining, EmergencyCaptured: p.EmergencyCaptured, ProgramAuthors: p.ProgramAuthors, AutonomyDisabled: p.AutonomyDisabled}
		for i, h := range p.Holders {
			invested := s.LastAutonomousInvested[c][i]
			experiment := rememberedExperiment(s, c, i)
			if !stateFinite(invested) || invested < 0 {
				return view, fmt.Errorf("invalid remembered experiment availability")
			}
			public.AutonomousExperimentAvailable[i] = experiment.Positive()
			if experiment.Positive() {
				if s.LastAutonomousPersons[c][i] == 0 {
					return view, fmt.Errorf("completed public experiment has no performer identity")
				}
				public.AutonomousExperimentPersons[i] = s.LastAutonomousPersons[c][i]
				public.AutonomousExperimentFollowers[i] = s.LastAutonomousFollowers[c][i]
			}
			samePerson := s.LastAutonomousPersons[c][i] == h.Person
			public.Holders[i] = PublicHolderView{Extended: extendedPublic(h), ID: h.ID, Person: h.Person, Control: h.Control, Allocation: h.Allocation, Autonomy: h.Autonomy, Entrenchment: h.Entrenchment, Expiry: h.Expiry, Vetos: h.Vetos, LastFollowed: experiment.Positive() && samePerson && s.LastAutonomousFollowers[c][i], Political: h.Political}
		}
		data.Countries[c] = public
	}
	p := s.Countries[country]
	n := len(p.Holders)
	if len(s.Reports[country]) != n || len(s.Reports[country][actor]) != n || len(s.ObservedAdvantage[country]) != n || len(s.PreparedObserverPersons[country]) != n || len(s.Follows[country]) != n || len(s.LastAutonomousReturns[country]) != n {
		return view, fmt.Errorf("missing prepared private observer reports, owner, signal or experiment")
	}
	// A replacement may retain the ownership row and public past experiment,
	// but it must receive a newly prepared private reports/advice packet.
	if s.PreparedObserverPersons[country][actor] != p.Holders[actor].Person {
		return view, ErrStaleSimulationPrivatePacket
	}
	data.Reports = append([]float64(nil), s.Reports[country][actor]...)
	for _, report := range data.Reports {
		if !stateFinite(report) {
			return view, fmt.Errorf("nonfinite prepared observer report")
		}
	}
	data.OwnSignal = s.ObservedAdvantage[country][actor]
	if s.LastAutonomousPersons[country][actor] == p.Holders[actor].Person && rememberedExperiment(s, country, actor).Positive() {
		data.OwnAutonomousReturn = s.LastAutonomousReturns[country][actor]
		data.OwnAutonomousInvested = s.LastAutonomousInvested[country][actor]
		if s.ExtendedAutonomousInvested[country] != nil {
			x := rememberedExperiment(s, country, actor)
			data.ExtendedOwnAutonomousInvested = &x
		}
	}
	if !stateFinite(data.OwnSignal) || !stateFinite(data.OwnAutonomousReturn) {
		return view, fmt.Errorf("nonfinite private observer signal")
	}
	h := p.Holders[actor]
	data.Own = PrivateHolderView{Extended: extendedPrivate(h), ID: h.ID, Person: h.Person, Trust: h.Trust, Competence: h.Competence, BaseCompetence: h.BaseCompetence, Loyalty: h.Loyalty, OwnTarget: h.OwnTarget, Assets: h.Assets, Exposure: h.Exposure, OwnInvestment: h.OwnInvestment, ProgramFunding: h.ProgramFunding, LastReturn: h.LastReturn, LastInvested: h.LastInvested}
	data.history = s.history[country].forObserver(h.ID, h.Person)
	data.HistoryPrefix = data.history.prefix()
	data.OwnPreviousFollowed, data.OwnCurrentFollows = h.LastFollowed, s.Follows[country][actor]
	key, err := simulationObservationKey(data, s.Year)
	if err != nil {
		return view, err
	}
	return PlannerObservation{InformationKey: key, GlobalYear: s.Year, Data: data}, nil
}

// Any future posterior/history filter must pass this exact projection check on
// every sample. It does not certify likelihoods, infer missing histories, or
// promote a constrained-prior draw into a calibrated posterior.
func CheckSimulationBeliefKnownFacts(view PlannerObservation, s SimulationState) error {
	data, err := simulationObservationData(view)
	if err != nil {
		return err
	}
	again, err := ProjectSimulation(s, data.Country, data.Actor, data.Stage)
	if err != nil {
		return err
	}
	equal, err := samePlannerObservationData(again.Data, view.Data, view.GlobalYear)
	if err != nil {
		return err
	}
	if again.GlobalYear != view.GlobalYear || again.InformationKey != view.InformationKey || !equal {
		return fmt.Errorf("belief sample changed a known public or own-private fact")
	}
	return nil
}

// These are missing scientific requirements, not flags a prior-reset sampler
// can self-certify. A current snapshot alone does not determine the conditional
// distribution of learned trust, purge damage, beneficiaries, funding cuts,
// specific asset partitions and the incumbent's accumulated own projects.
func SimulationPosteriorStatus() SimulationPosteriorReceipt {
	return SimulationPosteriorReceipt{Method: "history_filter_not_implemented", PosteriorCalibrated: false, RequiredEvidence: []string{
		"observer-specific causal observed history or justified sufficient posterior particles; never other persons' true private state",
		"likelihood and update treatment for noisy reports, observed actions, identity turnover and endogenous selection",
		"conditional hidden persistent types, capability damage, program exposure/funding, specific assets and own-investment histories",
		"independent posterior/predictive calibration plus exact known-fact round trips under frozen source and input provenance",
	}}
}

// Deliberate scientific gate: no production sample is fabricated. In
// particular, assigning unseen memories zero or resampling all current types
// from their initial priors would erase the mechanisms under investigation.
// An explicitly uncertified development-only sampler, if added later, must be
// a different API and must retain posterior_calibrated=false.
func SampleSimulationBelief(view PlannerObservation, draws PlanningDraws, m *SimulationModel) (SimulationState, error) {
	if _, err := simulationObservationData(view); err != nil {
		return SimulationState{}, err
	}
	if m == nil || draws.GlobalYear() != view.GlobalYear || !strings.HasPrefix(draws.Namespace(), "ai-race-v11/planning/") {
		return SimulationState{}, fmt.Errorf("belief sampling requires frozen model inputs and independent planning draws for the same global year")
	}
	return SimulationState{}, ErrSimulationPosteriorUncalibrated
}
