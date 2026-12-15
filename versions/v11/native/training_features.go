package main

import (
	"fmt"
	"math"
	"strconv"
	"strings"
)

const PermittedFeatureSchema = "ai-race-v11/permitted-value-features/1"

var permittedModelParameters = []string{
	"H", "asset_specificity", "attachment_cost", "beneficiary_creation", "beneficiary_decay",
	"compensation_cap_fraction", "contest_m", "course_rate", "course_shift_alpha", "course_shift_beta",
	"discount", "entrenchment_delta", "fear_bias_ratio", "fear_decay", "imitation_eta", "influence",
	"leader_choice_temperature", "learning_scale", "learning_tenure_scale", "loyalty_trust_correlation",
	"office_value", "own_plan_quality", "purge_competence_loss", "purge_cost", "rent_fraction", "revision_nu",
	"sabotage_beta", "selection_rate", "signal_noise_ratio", "tenure_noise_rate", "transparency_bias_ratio",
	"trust_concentration", "trust_mean", "veto_arrival", "veto_loss_slope",
}

type permittedFeatureBuilder struct {
	values    []float64
	names     []string
	skipNames bool
}

func (b *permittedFeatureBuilder) add(name string, v float64) {
	if !b.skipNames {
		b.names = append(b.names, name)
	}
	b.values = append(b.values, v)
}
func (b *permittedFeatureBuilder) flag(name string, v bool)   { b.add(name, simulationFeatureFlag(v)) }
func signedFeatureLog(v float64) float64                      { return math.Copysign(math.Log1p(math.Abs(v)), v) }
func (b *permittedFeatureBuilder) log(name string, v float64) { b.add(name, signedFeatureLog(v)) }
func (b *permittedFeatureBuilder) addParts(v float64, parts ...string) {
	if !b.skipNames {
		b.names = append(b.names, strings.Join(parts, ""))
	}
	b.values = append(b.values, v)
}
func (b *permittedFeatureBuilder) flagParts(v bool, parts ...string) {
	b.addParts(simulationFeatureFlag(v), parts...)
}
func (b *permittedFeatureBuilder) logParts(v float64, parts ...string) {
	b.addParts(signedFeatureLog(v), parts...)
}
func (b *permittedFeatureBuilder) rule(prefix string, r Institution) {
	b.addParts(r.Power.S, prefix, "support")
	b.addParts(r.Power.R, prefix, "recall")
	b.addParts(float64(r.Power.Te), prefix, "term")
	b.flagParts(r.Power.Selector == "all_holders", prefix, "all_selectors")
	b.flagParts(r.Power.Purge, prefix, "purge")
	b.addParts(r.Power.Se, prefix, "emergency_support")
	b.addParts(float64(r.Power.Tau), prefix, "emergency_term")
	b.addParts(r.Rights.AMin, prefix, "autonomy_min")
	b.addParts(r.Rights.OMin, prefix, "transparency_min")
	b.addParts(float64(r.Rights.Ts), prefix, "sunset")
	b.addParts(r.Rights.QA, prefix, "amendment_quorum")
	b.flagParts(r.Rights.Blocker == "opposition_quorum", prefix, "independent_blocker")
}

// The full current permitted view, public rule coordinates, frozen world
// parameters and explicit past-information features enter this approximation.
// No full SimulationState, actual path address, world ID or latent other type
// is accepted. The finite history map is NOT asserted to be a sufficient
// Bayesian statistic: conditional holdout tests must assess its remaining error.
func PermittedValueFeatures(view PlannerObservation, m *SimulationModel) ([]float64, []string, error) {
	return permittedValueFeatures(view, m, true)
}

func permittedValueFeatures(view PlannerObservation, m *SimulationModel, lagged bool) ([]float64, []string, error) {
	return permittedValueFeaturesMode(view, m, lagged, false)
}

// Name construction is optional only for a provider that already checked the
// fixed padded feature schema. Every information, history and numeric check is
// shared with the public named-vector path.
func permittedValueFeaturesMode(view PlannerObservation, m *SimulationModel, lagged, skipNames bool) ([]float64, []string, error) {
	data, err := simulationObservationData(view)
	if err != nil {
		return nil, nil, err
	}
	if m == nil || m.Normalization != FrozenUtilityNormalization() {
		return nil, nil, fmt.Errorf("permitted features need the frozen common numeraire")
	}
	b := permittedFeatureBuilder{values: make([]float64, 0, 2048), skipNames: skipNames}
	b.addParts(float64(view.GlobalYear), "global_year")
	b.addParts(float64(data.Country), "observer_country")
	b.addParts(float64(data.Actor), "observer_row")
	for _, stage := range []string{"rights", "autonomy", "proposal", "power"} {
		b.flagParts(data.Stage == stage, "stage_", stage)
	}
	for _, key := range permittedModelParameters {
		value, known := m.Parameters[key]
		b.addParts(value, "world_", key)
		b.flagParts(known, "world_known_", key)
	}
	b.addParts(float64(m.MechanismMask), "mechanism_mask")
	b.addParts(m.OffTrust, "off_trust")
	b.flagParts(m.LeaderPerfect, "leader_perfect")
	b.addParts(float64(m.LeaderPerfectCountry), "leader_perfect_country")
	detrend := math.Exp(-m.Normalization.LogGrowth*float64(view.GlobalYear)) / m.Normalization.InitialScale
	for c, p := range data.Countries {
		prefix := ""
		if !skipNames {
			prefix = "country" + strconv.Itoa(c) + "/"
		}
		b.addParts(float64(len(p.Holders)), prefix, "owner_rows")
		b.addParts(float64(p.Leader), prefix, "leader_row")
		b.addParts(float64(p.Tenure), prefix, "tenure")
		b.logParts(p.Fear, prefix, "fear")
		b.addParts(p.Transparency, prefix, "transparency")
		b.logParts(p.LastGDP*detrend, prefix, "gdp_normalized")
		b.addParts(float64(p.EmergencyRemaining), prefix, "emergency_remaining")
		b.flagParts(p.EmergencyCaptured, prefix, "emergency_captured")
		b.flagParts(p.AutonomyDisabled, prefix, "autonomy_disabled")
		b.flagParts(data.CourseChanged[c], prefix, "course_changed")
		b.rule(prefix, p.Rule)
		for d, v := range p.Oracle {
			b.addParts(v, prefix, "oracle", strconv.Itoa(d))
		}
		for k, v := range data.Economy.Stocks[c] {
			b.logParts(v, prefix, "stock", strconv.Itoa(k))
		}
		b.addParts(float64(data.Economy.Previous[c]), prefix, "previous_mode")
		b.logParts(data.Economy.DomesticArrears[c]*detrend, prefix, "arrears")
		for k, v := range m.Economy.Country[c] {
			b.logParts(v, prefix, "fixed_economy", strconv.Itoa(k))
		}
		for d, person := range p.ProgramAuthors {
			row := -1
			for i, h := range p.Holders {
				if h.Person == person && person != 0 {
					row = i
					break
				}
			}
			b.addParts(float64(row), prefix, "program_author_row", strconv.Itoa(d))
		}
		for i := 0; i < 21; i++ {
			hp := ""
			if !skipNames {
				hp = prefix + "holder" + strconv.Itoa(i) + "/"
			}
			exists := i < len(p.Holders)
			b.flagParts(exists, hp, "exists")
			h := PublicHolderView{}
			if exists {
				h = p.Holders[i]
			}
			b.addParts(h.Control, hp, "control")
			b.addParts(h.Autonomy, hp, "autonomy")
			b.addParts(h.Entrenchment, hp, "entrenchment")
			b.addParts(float64(h.Vetos), hp, "vetos")
			b.flagParts(h.Political, hp, "political")
			b.flagParts(exists && p.Leader == i, hp, "leader")
			b.flagParts(h.LastFollowed, hp, "last_followed")
			for d := 0; d < 3; d++ {
				b.addParts(h.Allocation[d], hp, "allocation", strconv.Itoa(d))
				remaining := 0
				if exists {
					remaining = h.Expiry[d] - view.GlobalYear
				}
				b.addParts(float64(remaining), hp, "expiry_remaining", strconv.Itoa(d))
			}
			available, performed, followed := false, false, false
			if exists {
				available = p.AutonomousExperimentAvailable[i]
				performed = available && p.AutonomousExperimentPersons[i] == h.Person
				followed = available && p.AutonomousExperimentFollowers[i]
			}
			b.flagParts(available, hp, "experiment_available")
			b.flagParts(performed, hp, "experiment_own_person")
			b.flagParts(followed, hp, "experiment_followed")
		}
	}
	own := data.Own
	b.addParts(own.Trust, "own/trust")
	b.addParts(own.Competence, "own/competence")
	b.addParts(own.BaseCompetence, "own/base_competence")
	b.addParts(own.Loyalty, "own/loyalty")
	b.logParts(own.LastReturn, "own/last_return")
	b.logParts(own.LastInvested*detrend, "own/last_invested")
	b.logParts(data.OwnSignal, "own/signal")
	b.flagParts(data.ComparisonAvailable, "own/comparison_available")
	b.logParts(data.OwnAutonomousReturn, "own/experiment_return")
	b.logParts(data.OwnAutonomousInvested*detrend, "own/experiment_invested")
	b.flagParts(data.OwnPreviousFollowed, "own/previous_followed")
	b.flagParts(data.OwnCurrentFollows, "own/current_follows")
	for d := 0; d < 3; d++ {
		suffix := strconv.Itoa(d)
		b.addParts(own.OwnTarget[d], "own/target", suffix)
		b.logParts(own.Exposure[d]*detrend, "own/exposure", suffix)
		b.logParts(own.OwnInvestment[d]*detrend, "own/projects", suffix)
		b.addParts(own.ProgramFunding[d], "own/funding", suffix)
		for k, v := range own.Assets[d] {
			b.logParts(v, "own/asset", suffix, "/", strconv.Itoa(k))
		}
	}
	for i := 0; i < 21; i++ {
		v := 0.
		if i < len(data.Reports) {
			v = data.Reports[i]
		}
		b.logParts(v, "own/report", strconv.Itoa(i))
	}
	var packets []featureHistorySnapshot
	var learning []ObservedLearningPacket
	if lagged {
		packets, learning, err = permittedLaggedHistory(view, data)
	} else {
		var full []ObservedSimulationPacket
		full, err = ObservedSimulationHistory(view)
		if err == nil {
			for _, p := range full {
				packets = append(packets, featureHistorySnapshot{p.Observation.GlobalYear, p.Observation.Data.(SimulationDecisionData)})
			}
			learning, err = ObservedLearningHistory(view)
		}
	}
	if err != nil {
		return nil, nil, err
	}
	b.addParts(float64(len(data.PublicHistory())), "history/public_count")
	b.addParts(float64(len(data.PrivateHistory())), "history/private_count")
	for _, lag := range permittedHistoryLags {
		prefix := ""
		if !skipNames {
			prefix = "history/lag" + strconv.Itoa(lag) + "/"
		}
		at := -1
		for i, packet := range packets {
			if packet.year <= view.GlobalYear-lag {
				at = i
			}
		}
		b.flagParts(at >= 0, prefix, "present")
		learned := -1
		for i, packet := range learning {
			if packet.Year <= view.GlobalYear-lag {
				learned = i
			}
		}
		b.flagParts(learned >= 0, prefix, "learning_present")
		lp := LearningHistoryPacket{}
		if learned >= 0 {
			lp = learning[learned].Packet
		}
		b.addParts(lp.TrustBefore, prefix, "trust_before_learning")
		b.addParts(lp.TrustAfter, prefix, "trust_after_learning")
		b.logParts(lp.Advantage, prefix, "learning_advantage")
		b.flagParts(lp.Available, prefix, "learning_comparison")
		b.logParts(lp.OwnReturn, prefix, "learning_own_return")
		b.logParts(lp.OwnInvested*detrend, prefix, "learning_own_invested")
		for i := 0; i < 21; i++ {
			v := 0.
			if i < len(lp.Reports) {
				v = lp.Reports[i]
			}
			b.logParts(v, prefix, "learning_report", strconv.Itoa(i))
		}
		old := SimulationDecisionData{}
		age := 0.
		if at >= 0 {
			old = packets[at].data
			age = float64(view.GlobalYear - packets[at].year)
		}
		b.addParts(age, prefix, "age")
		b.addParts(old.Own.Trust, prefix, "trust")
		b.addParts(old.Own.Competence, prefix, "competence")
		b.logParts(old.OwnSignal, prefix, "signal")
		b.flagParts(old.OwnCurrentFollows, prefix, "follows")
		b.flagParts(old.ComparisonAvailable, prefix, "comparison")
		b.logParts(old.Own.LastReturn, prefix, "return")
		b.logParts(old.Own.LastInvested*detrend, prefix, "investment")
		for i := 0; i < 21; i++ {
			v := 0.
			if at >= 0 && i < len(old.Reports) {
				v = old.Reports[i]
			}
			b.logParts(v, prefix, "report", strconv.Itoa(i))
		}
		for c := 0; c < 3; c++ {
			hhi, tenure, ownControl := 0., 0., 0.
			if at >= 0 {
				p := old.Countries[c]
				tenure = float64(p.Tenure)
				for _, h := range p.Holders {
					if h.Political {
						hhi += h.Control * h.Control
					}
				}
				if c == old.Country {
					ownControl = p.Holders[old.Actor].Control
				}
			}
			b.addParts(hhi, prefix, "hhi", strconv.Itoa(c))
			b.addParts(tenure, prefix, "tenure", strconv.Itoa(c))
			b.addParts(ownControl, prefix, "own_control", strconv.Itoa(c))
		}
	}
	for _, v := range b.values {
		if !gameFinite(v) {
			return nil, nil, fmt.Errorf("nonfinite permitted training feature")
		}
	}
	return b.values, b.names, nil
}
