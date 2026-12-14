package main

import (
	"fmt"
	"math"
	"strconv"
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
	values []float64
	names  []string
}

func (b *permittedFeatureBuilder) add(name string, v float64) {
	b.names = append(b.names, name)
	b.values = append(b.values, v)
}
func (b *permittedFeatureBuilder) flag(name string, v bool)   { b.add(name, simulationFeatureFlag(v)) }
func signedFeatureLog(v float64) float64                      { return math.Copysign(math.Log1p(math.Abs(v)), v) }
func (b *permittedFeatureBuilder) log(name string, v float64) { b.add(name, signedFeatureLog(v)) }
func (b *permittedFeatureBuilder) rule(prefix string, r Institution) {
	b.add(prefix+"support", r.Power.S)
	b.add(prefix+"recall", r.Power.R)
	b.add(prefix+"term", float64(r.Power.Te))
	b.flag(prefix+"all_selectors", r.Power.Selector == "all_holders")
	b.flag(prefix+"purge", r.Power.Purge)
	b.add(prefix+"emergency_support", r.Power.Se)
	b.add(prefix+"emergency_term", float64(r.Power.Tau))
	b.add(prefix+"autonomy_min", r.Rights.AMin)
	b.add(prefix+"transparency_min", r.Rights.OMin)
	b.add(prefix+"sunset", float64(r.Rights.Ts))
	b.add(prefix+"amendment_quorum", r.Rights.QA)
	b.flag(prefix+"independent_blocker", r.Rights.Blocker == "opposition_quorum")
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
	data, err := simulationObservationData(view)
	if err != nil {
		return nil, nil, err
	}
	if m == nil || m.Normalization != FrozenUtilityNormalization() {
		return nil, nil, fmt.Errorf("permitted features need the frozen common numeraire")
	}
	b := permittedFeatureBuilder{}
	b.add("global_year", float64(view.GlobalYear))
	b.add("observer_country", float64(data.Country))
	b.add("observer_row", float64(data.Actor))
	for _, stage := range []string{"rights", "autonomy", "proposal", "power"} {
		b.flag("stage_"+stage, data.Stage == stage)
	}
	for _, key := range permittedModelParameters {
		value, known := m.Parameters[key]
		b.add("world_"+key, value)
		b.flag("world_known_"+key, known)
	}
	b.add("mechanism_mask", float64(m.MechanismMask))
	b.add("off_trust", m.OffTrust)
	b.flag("leader_perfect", m.LeaderPerfect)
	b.add("leader_perfect_country", float64(m.LeaderPerfectCountry))
	detrend := math.Exp(-m.Normalization.LogGrowth*float64(view.GlobalYear)) / m.Normalization.InitialScale
	for c, p := range data.Countries {
		prefix := "country" + strconv.Itoa(c) + "/"
		b.add(prefix+"owner_rows", float64(len(p.Holders)))
		b.add(prefix+"leader_row", float64(p.Leader))
		b.add(prefix+"tenure", float64(p.Tenure))
		b.log(prefix+"fear", p.Fear)
		b.add(prefix+"transparency", p.Transparency)
		b.log(prefix+"gdp_normalized", p.LastGDP*detrend)
		b.add(prefix+"emergency_remaining", float64(p.EmergencyRemaining))
		b.flag(prefix+"emergency_captured", p.EmergencyCaptured)
		b.flag(prefix+"autonomy_disabled", p.AutonomyDisabled)
		b.flag(prefix+"course_changed", data.CourseChanged[c])
		b.rule(prefix, p.Rule)
		for d, v := range p.Oracle {
			b.add(prefix+"oracle"+strconv.Itoa(d), v)
		}
		for k, v := range data.Economy.Stocks[c] {
			b.log(prefix+"stock"+strconv.Itoa(k), v)
		}
		b.add(prefix+"previous_mode", float64(data.Economy.Previous[c]))
		b.log(prefix+"arrears", data.Economy.DomesticArrears[c]*detrend)
		for k, v := range m.Economy.Country[c] {
			b.log(prefix+"fixed_economy"+strconv.Itoa(k), v)
		}
		for d, person := range p.ProgramAuthors {
			row := -1
			for i, h := range p.Holders {
				if h.Person == person && person != 0 {
					row = i
					break
				}
			}
			b.add(prefix+"program_author_row"+strconv.Itoa(d), float64(row))
		}
		for i := 0; i < 21; i++ {
			hp := prefix + "holder" + strconv.Itoa(i) + "/"
			exists := i < len(p.Holders)
			b.flag(hp+"exists", exists)
			h := PublicHolderView{}
			if exists {
				h = p.Holders[i]
			}
			b.add(hp+"control", h.Control)
			b.add(hp+"autonomy", h.Autonomy)
			b.add(hp+"entrenchment", h.Entrenchment)
			b.add(hp+"vetos", float64(h.Vetos))
			b.flag(hp+"political", h.Political)
			b.flag(hp+"leader", exists && p.Leader == i)
			b.flag(hp+"last_followed", h.LastFollowed)
			for d := 0; d < 3; d++ {
				b.add(hp+"allocation"+strconv.Itoa(d), h.Allocation[d])
				remaining := 0
				if exists {
					remaining = h.Expiry[d] - view.GlobalYear
				}
				b.add(hp+"expiry_remaining"+strconv.Itoa(d), float64(remaining))
			}
			available, performed, followed := false, false, false
			if exists {
				available = p.AutonomousExperimentAvailable[i]
				performed = available && p.AutonomousExperimentPersons[i] == h.Person
				followed = available && p.AutonomousExperimentFollowers[i]
			}
			b.flag(hp+"experiment_available", available)
			b.flag(hp+"experiment_own_person", performed)
			b.flag(hp+"experiment_followed", followed)
		}
	}
	own := data.Own
	b.add("own/trust", own.Trust)
	b.add("own/competence", own.Competence)
	b.add("own/base_competence", own.BaseCompetence)
	b.add("own/loyalty", own.Loyalty)
	b.log("own/last_return", own.LastReturn)
	b.log("own/last_invested", own.LastInvested*detrend)
	b.log("own/signal", data.OwnSignal)
	b.flag("own/comparison_available", data.ComparisonAvailable)
	b.log("own/experiment_return", data.OwnAutonomousReturn)
	b.log("own/experiment_invested", data.OwnAutonomousInvested*detrend)
	b.flag("own/previous_followed", data.OwnPreviousFollowed)
	b.flag("own/current_follows", data.OwnCurrentFollows)
	for d := 0; d < 3; d++ {
		suffix := strconv.Itoa(d)
		b.add("own/target"+suffix, own.OwnTarget[d])
		b.log("own/exposure"+suffix, own.Exposure[d]*detrend)
		b.log("own/projects"+suffix, own.OwnInvestment[d]*detrend)
		b.add("own/funding"+suffix, own.ProgramFunding[d])
		for k, v := range own.Assets[d] {
			b.log("own/asset"+suffix+"/"+strconv.Itoa(k), v)
		}
	}
	for i := 0; i < 21; i++ {
		v := 0.
		if i < len(data.Reports) {
			v = data.Reports[i]
		}
		b.log("own/report"+strconv.Itoa(i), v)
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
	b.add("history/public_count", float64(len(data.PublicHistory())))
	b.add("history/private_count", float64(len(data.PrivateHistory())))
	for _, lag := range permittedHistoryLags {
		prefix := "history/lag" + strconv.Itoa(lag) + "/"
		at := -1
		for i, packet := range packets {
			if packet.year <= view.GlobalYear-lag {
				at = i
			}
		}
		b.flag(prefix+"present", at >= 0)
		learned := -1
		for i, packet := range learning {
			if packet.Year <= view.GlobalYear-lag {
				learned = i
			}
		}
		b.flag(prefix+"learning_present", learned >= 0)
		lp := LearningHistoryPacket{}
		if learned >= 0 {
			lp = learning[learned].Packet
		}
		b.add(prefix+"trust_before_learning", lp.TrustBefore)
		b.add(prefix+"trust_after_learning", lp.TrustAfter)
		b.log(prefix+"learning_advantage", lp.Advantage)
		b.flag(prefix+"learning_comparison", lp.Available)
		b.log(prefix+"learning_own_return", lp.OwnReturn)
		b.log(prefix+"learning_own_invested", lp.OwnInvested*detrend)
		for i := 0; i < 21; i++ {
			v := 0.
			if i < len(lp.Reports) {
				v = lp.Reports[i]
			}
			b.log(prefix+"learning_report"+strconv.Itoa(i), v)
		}
		old := SimulationDecisionData{}
		age := 0.
		if at >= 0 {
			old = packets[at].data
			age = float64(view.GlobalYear - packets[at].year)
		}
		b.add(prefix+"age", age)
		b.add(prefix+"trust", old.Own.Trust)
		b.add(prefix+"competence", old.Own.Competence)
		b.log(prefix+"signal", old.OwnSignal)
		b.flag(prefix+"follows", old.OwnCurrentFollows)
		b.flag(prefix+"comparison", old.ComparisonAvailable)
		b.log(prefix+"return", old.Own.LastReturn)
		b.log(prefix+"investment", old.Own.LastInvested*detrend)
		for i := 0; i < 21; i++ {
			v := 0.
			if at >= 0 && i < len(old.Reports) {
				v = old.Reports[i]
			}
			b.log(prefix+"report"+strconv.Itoa(i), v)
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
			b.add(prefix+"hhi"+strconv.Itoa(c), hhi)
			b.add(prefix+"tenure"+strconv.Itoa(c), tenure)
			b.add(prefix+"own_control"+strconv.Itoa(c), ownControl)
		}
	}
	for _, v := range b.values {
		if !gameFinite(v) {
			return nil, nil, fmt.Errorf("nonfinite permitted training feature")
		}
	}
	return b.values, b.names, nil
}
