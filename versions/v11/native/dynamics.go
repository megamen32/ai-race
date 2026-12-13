package main

import (
	"fmt"
	"math"
)

func sumDirection(x [3]float64) float64 { return x[0] + x[1] + x[2] }

// Flattery has a direction: it supports the incumbent's believed program.
// Transparency removes its magnitude at zero, rather than inventing systematic
// anti-flattery once gamma_o*transparency exceeds gamma_f*fear.
func FlatteryBias(fear, transparency, scale, gammaFear, gammaTransparency float64, leaderBelievesOracle bool) float64 {
	magnitude := scale * math.Max(0, gammaFear*fear-gammaTransparency*transparency)
	if !leaderBelievesOracle {
		return -magnitude
	}
	return magnitude
}

// Reports expose true own experimental returns and noisy others' observed
// returns. The innovation is scaled so the weighted follower/nonfollower
// contrast has the declared sigma for every width; record count alone cannot
// silently improve information precision. No oracle counterfactual is used.
// observer=-1 denotes a new person who performed none of these old experiments;
// every supplied prior outcome then goes through the noisy report channel.
func ObservedReturnReports(returns, invested []float64, followed []bool, observer int, bias, sigma float64, address RandomAddress) ([]float64, float64, bool, error) {
	n := len(returns)
	if len(invested) != n || len(followed) != n || observer < -1 || observer >= n || !mechFinite(bias) || !mechFinite(sigma) || sigma < 0 {
		return nil, 0, false, fmt.Errorf("invalid observation inputs")
	}
	reports := make([]float64, n)
	totals := [2]float64{}
	for i, r := range returns {
		if !mechFinite(r) || !mechFinite(invested[i]) || invested[i] < 0 {
			return nil, 0, false, fmt.Errorf("invalid realized experiment")
		}
		if invested[i] > 0 {
			reports[i] = r
			k := 0
			if followed[i] {
				k = 1
			}
			totals[k] += invested[i]
		}
	}
	if totals[0] == 0 || totals[1] == 0 {
		for i := range reports {
			if i != observer {
				reports[i] = 0
			}
		}
		return reports, 0, false, nil
	}
	weights := make([]float64, n)
	varianceWeight := 0.
	for i, w := range invested {
		if w == 0 {
			continue
		}
		if followed[i] {
			weights[i] = w / totals[1]
		} else {
			weights[i] = -w / totals[0]
		}
		if i != observer {
			varianceWeight += weights[i] * weights[i]
		}
	}
	if varianceWeight <= 0 {
		return nil, 0, false, fmt.Errorf("comparison has no independent observed counterpart")
	}
	for i := range reports {
		if i == observer || invested[i] == 0 {
			continue
		}
		a := address
		a.Index = uint64(i)
		reports[i] += bias*weights[i]/varianceWeight + sigma*AddressedNormal(a)/math.Sqrt(varianceWeight)
	}
	advantage := 0.
	for i, w := range weights {
		advantage += w * reports[i]
	}
	if !mechFinite(advantage) {
		return nil, 0, false, fmt.Errorf("nonfinite observed advantage")
	}
	return reports, advantage, true, nil
}

func PrepareSimulationYear(s SimulationState, m *SimulationModel, address RandomAddress) (SimulationState, error) {
	out := s.Clone()
	address.World = m.WorldID
	address.Year = s.Year
	for c := 0; c < 3; c++ {
		p := &out.Countries[c]
		a := address
		a.Country = c
		a.Actor = 0
		a.Event = "course-arrival"
		count, err := AddressedPoisson(a, m.Param("course_rate"))
		if err != nil {
			return out, err
		}
		out.CourseChanged[c] = count > 0
		for event := 0; event < count; event++ {
			a.Event = "course-donor"
			a.Index = uint64(event)
			u := AddressedUniform(a)
			donor := 0
			for donor < 2 && u > p.Oracle[donor] {
				u -= p.Oracle[donor]
				donor++
			}
			a.Event = "course-recipient"
			recipient := (donor + 1 + int(2*AddressedUniform(a))) % 3
			a.Event = "course-size"
			fraction, err := BetaQuantile(AddressedUniform(a), m.Param("course_shift_alpha"), m.Param("course_shift_beta"))
			if err != nil {
				return out, err
			}
			moved := fraction * p.Oracle[donor]
			p.Oracle[donor] -= moved
			p.Oracle[recipient] += moved
		}
		out.PerceivedOptimal[c] = p.Oracle
		n := len(p.Holders)
		out.Reports[c] = make([][]float64, n)
		out.ObservedAdvantage[c] = make([]float64, n)
		out.Follows[c] = make([]bool, n)
		out.PreparedObserverPersons[c] = make([]uint64, n)
		if len(out.LastAutonomousPersons[c]) != n || len(out.LastAutonomousFollowers[c]) != n {
			return out, fmt.Errorf("remembered experimental performer/category identities are incomplete")
		}
		oldFollows := out.LastAutonomousFollowers[c]
		for i, h := range p.Holders {
			a.Actor = h.Person
			a.Event = "decision-report"
			a.Index = 0
			sigma := m.Param("signal_noise_ratio") * m.Param("learning_scale")
			bias := 0.
			if i == p.Leader && m.MechanismMask&8 != 0 {
				sigma *= math.Exp(m.Param("tenure_noise_rate") * float64(p.Tenure))
				bias = FlatteryBias(p.Fear, p.Transparency, m.Param("learning_scale"), m.Param("fear_bias_ratio"), m.Param("transparency_bias_ratio"), p.Holders[p.Leader].LastFollowed)
			}
			observer := i
			if out.LastAutonomousPersons[c][i] != h.Person {
				observer = -1
			}
			reports, adv, available, err := ObservedReturnReports(out.LastAutonomousReturns[c], out.LastAutonomousInvested[c], oldFollows, observer, bias, sigma, a)
			if err != nil {
				return out, err
			}
			out.Reports[c][i] = reports
			out.ObservedAdvantage[c][i] = adv
			out.ComparisonAvailable[c] = available
			a.Event = "accept-oracle"
			trust := EffectiveOfficeTrust(h.Trust, i == p.Leader, m.LeaderPerfect && (m.LeaderPerfectCountry < 0 || m.LeaderPerfectCountry == c))
			out.Follows[c][i] = AddressedUniform(a) < trust
			out.PreparedObserverPersons[c][i] = h.Person
		}
		if s.BeliefObserverCountry == c && s.BeliefObserverActor >= 0 {
			observer := s.BeliefObserverActor
			if !out.Follows[c][observer] {
				out.PerceivedOptimal[c] = p.Holders[observer].OwnTarget
			}
		}
	}
	return out, nil
}

// ApplyControlReceipt transfers existing ownership and usage in the same
// proportions. It does not create physical stock, destroy GDP or mint voters.
func ApplyControlReceipt(p PoliticalCountry, r ControlSelectionReceipt) (PoliticalCountry, error) {
	out := p.Clone()
	var pool [3]float64
	var assets [3][3]float64
	gainTotal := 0.
	for i, h := range p.Holders {
		old, ok := r.Old[h.ID]
		next, ok2 := r.New[h.ID]
		if !ok || !ok2 || math.Abs(old-h.Control) > 1e-12 || !mechFraction(next) {
			return out, fmt.Errorf("control receipt does not match owner ledger")
		}
		delta := next - old
		if delta < 0 {
			fraction := -delta / old
			for d := 0; d < 3; d++ {
				moved := h.Allocation[d] * fraction
				pool[d] += moved
				out.Holders[i].Allocation[d] -= moved
				for k := 0; k < 3; k++ {
					moved := h.Assets[d][k] * fraction
					assets[d][k] += moved
					out.Holders[i].Assets[d][k] -= moved
				}
			}
		} else {
			gainTotal += delta
		}
		out.Holders[i].Control = next
	}
	if gainTotal > 0 {
		for i, h := range p.Holders {
			delta := r.New[h.ID] - h.Control
			if delta <= 0 {
				continue
			}
			fraction := delta / gainTotal
			for d := 0; d < 3; d++ {
				out.Holders[i].Allocation[d] += fraction * pool[d]
				for k := 0; k < 3; k++ {
					out.Holders[i].Assets[d][k] += fraction * assets[d][k]
				}
			}
		}
	}
	if err := out.Validate(); err != nil {
		return out, err
	}
	return out, nil
}

// FinalizeSimulationMemories is stage8. Power/execution has already occurred;
// all observational learning uses actually funded autonomous experiments.
func FinalizeSimulationMemories(before, after SimulationState, inv InvestmentResult, m *SimulationModel, address RandomAddress, purges [3]int) (SimulationState, error) {
	out := after.Clone()
	address.World = m.WorldID
	address.Year = before.Year
	for c := 0; c < 3; c++ {
		p := &out.Countries[c]
		old := before.Countries[c]
		result := inv.Countries[c]
		n := len(p.Holders)
		changed := p.Holders[p.Leader].Person != old.Holders[old.Leader].Person
		if changed {
			p.Tenure = 0
			p.Fear = 0
			for i := range p.Holders {
				p.Holders[i].OwnInvestment = [3]float64{}
			}
		} else {
			p.Tenure = old.Tenure + 1
			p.Fear = (1-m.Param("fear_decay"))*old.Fear + float64(purges[c])
		}
		out.LastAutonomousReturns[c] = append([]float64(nil), result.AutonomousReturns...)
		out.LastAutonomousInvested[c] = append([]float64(nil), result.AutonomousInvested...)
		out.LastAutonomousPersons[c] = make([]uint64, n)
		out.LastAutonomousFollowers[c] = simulationCopySlice(result.Followers)
		for i := range p.Holders {
			out.LastAutonomousPersons[c][i] = old.Holders[i].Person
		}
		for i := 0; i < n; i++ {
			h := &p.Holders[i]
			if h.Person != old.Holders[i].Person {
				h.LastReturn = 0
				h.LastInvested = 0
				h.LastFollowed = false
				h.OwnInvestment = [3]float64{}
				// Keep the old observer tag stale until fresh preparation;
				// also clear the old packet for callers outside projection.
				out.Follows[c][i] = false
				out.Reports[c][i] = make([]float64, n)
				out.ObservedAdvantage[c][i] = 0
			}
			if h.Person != old.Holders[i].Person || (changed && i == p.Leader) {
				h.Entrenchment = 0
			} else if m.MechanismMask&4 != 0 {
				delta := m.Param("entrenchment_delta")
				h.Entrenchment = (1-delta)*h.Entrenchment + delta*h.Control
			} else {
				h.Entrenchment = 0
			}
			h.Competence += .02 * (h.BaseCompetence - h.Competence)
			for d := 0; d < 3; d++ {
				if m.MechanismMask&4 != 0 {
					h.Exposure[d] = (1-m.Param("beneficiary_decay"))*h.Exposure[d] + m.Param("beneficiary_creation")*result.InvestedByDirection[i][d]
				} else {
					h.Exposure[d] = 0
					h.Vetos = 0
				}
			}
			// A replacement head did not choose or observe its predecessor's
			// private current-year experiment as its own. Preserve the new
			// person's initialized belief; public outcomes remain available
			// to continuing observers through their ordinary report channel.
			if m.MechanismMask&2 != 0 && h.Person == old.Holders[i].Person {
				a := address
				a.Country = c
				a.Actor = h.Person
				a.Event = "observed-learning"
				sigma := m.Param("signal_noise_ratio") * m.Param("learning_scale")
				bias := 0.
				tenure := 0.
				if i == p.Leader && m.MechanismMask&8 != 0 {
					tenure = float64(p.Tenure)
					sigma *= math.Exp(m.Param("tenure_noise_rate") * tenure)
					bias = FlatteryBias(p.Fear, p.Transparency, m.Param("learning_scale"), m.Param("fear_bias_ratio"), m.Param("transparency_bias_ratio"), p.Holders[p.Leader].LastFollowed)
				}
				_, adv, available, err := ObservedReturnReports(result.AutonomousReturns, result.AutonomousInvested, result.Followers, i, bias, sigma, a)
				if err != nil {
					return out, err
				}
				trust, err := UpdateObservedTrust(h.Trust, adv, available, TrustUpdate{Eta: m.Param("imitation_eta"), Revision: m.Param("revision_nu"), Mean: m.Param("trust_mean"), Scale: m.Param("learning_scale"), Leader: i == p.Leader, Tenure: tenure, TenureScale: m.Param("learning_tenure_scale")})
				if err != nil {
					return out, err
				}
				h.Trust = trust
			}
		}
		if m.MechanismMask&2 != 0 && m.Param("selection_rate") > 0 {
			records := make([]ControlRecord, n)
			for i, h := range p.Holders {
				records[i] = ControlRecord{h.ID, h.Control, result.Returns[i]}
			}
			_, receipt, err := SelectControl(records, m.Param("selection_rate"))
			if err != nil {
				return out, err
			}
			selected, err := ApplyControlReceipt(*p, receipt)
			if err != nil {
				return out, err
			}
			*p = selected
		}
		if m.MechanismMask&8 != 0 && !changed {
			leader := &p.Holders[p.Leader]
			for d := 0; d < 3; d++ {
				if p.ProgramAuthors[d] == leader.Person {
					leader.OwnInvestment[d] += result.CentralInvestedByDirection[d]
				}
			}
		}
		if m.MechanismMask&4 != 0 {
			a := address
			a.Country = c
			a.Actor = 0
			a.Event = "veto-arrival"
			crisis := p.LastGDP < .8*old.LastGDP
			best := 0.
			for j := 0; j < 3; j++ {
				best = math.Max(best, math.Log1p(out.Economy.Stocks[j][EconD]/m.Economy.Constants[EconResearchScale]))
			}
			own := math.Log1p(out.Economy.Stocks[c][EconD] / m.Economy.Constants[EconResearchScale])
			crisis = crisis || (best > 0 && own < .8*best)
			if crisis {
				for i := range p.Holders {
					p.Holders[i].Vetos = 0
				}
			} else if !before.CourseChanged[c] {
				count, err := AddressedPoisson(a, m.Param("veto_arrival"))
				if err != nil {
					return out, err
				}
				for k := 0; k < count; k++ {
					a.Event = "veto-owner"
					a.Index = uint64(k)
					u := AddressedUniform(a)
					owner := 0
					for owner < n-1 && u > p.Holders[owner].Control {
						u -= p.Holders[owner].Control
						owner++
					}
					p.Holders[owner].Vetos++
				}
			}
		}
		if err := p.ValidateAgainstPhysical([3]float64{out.Economy.Stocks[c][EconK], out.Economy.Stocks[c][EconH], out.Economy.Stocks[c][EconE]}); err != nil {
			return out, err
		}
	}
	return out, nil
}
