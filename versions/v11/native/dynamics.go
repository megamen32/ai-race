package main

import (
	"fmt"
	"math"
	"math/big"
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

type returnReportDesign struct {
	baseline       []float64
	weights        []float64
	varianceWeight float64
	available      bool
}

func designReturnReports(returns, invested []float64, followed []bool, observer int, bias, sigma float64) (returnReportDesign, error) {
	var out returnReportDesign
	n := len(returns)
	if len(invested) != n || len(followed) != n || observer < -1 || observer >= n || !mechFinite(bias) || !mechFinite(sigma) || sigma < 0 {
		return out, fmt.Errorf("invalid observation inputs")
	}
	out.baseline = make([]float64, n)
	totals := [2]float64{}
	for i, r := range returns {
		if !mechFinite(r) || !mechFinite(invested[i]) || invested[i] < 0 {
			return out, fmt.Errorf("invalid realized experiment")
		}
		if invested[i] > 0 {
			out.baseline[i] = r
			k := 0
			if followed[i] {
				k = 1
			}
			totals[k] += invested[i]
		}
	}
	if totals[0] == 0 || totals[1] == 0 {
		for i := range out.baseline {
			if i != observer {
				out.baseline[i] = 0
			}
		}
		return out, nil
	}
	out.available = true
	out.weights = make([]float64, n)
	for i, w := range invested {
		if w == 0 {
			continue
		}
		if followed[i] {
			out.weights[i] = w / totals[1]
		} else {
			out.weights[i] = -w / totals[0]
		}
		if i != observer {
			out.varianceWeight += out.weights[i] * out.weights[i]
		}
	}
	if out.varianceWeight <= 0 {
		return returnReportDesign{}, fmt.Errorf("comparison has no independent observed counterpart")
	}
	return out, nil
}

func returnReportAdvantage(weights, reports []float64) float64 {
	advantage := 0.
	for i, weight := range weights {
		advantage += weight * reports[i]
	}
	return advantage
}

// Reports expose true own experimental returns and noisy others' observed
// returns. The innovation is scaled so the weighted follower/nonfollower
// contrast has the declared sigma for every width; record count alone cannot
// silently improve information precision. No oracle counterfactual is used.
// observer=-1 denotes a new person who performed none of these old experiments;
// every supplied prior outcome then goes through the noisy report channel.
func ObservedReturnReports(returns, invested []float64, followed []bool, observer int, bias, sigma float64, address RandomAddress) ([]float64, float64, bool, error) {
	channel, err := designReturnReports(returns, invested, followed, observer, bias, sigma)
	if err != nil {
		return nil, 0, false, err
	}
	if !channel.available {
		return channel.baseline, 0, false, nil
	}
	for i := range channel.baseline {
		if i == observer || invested[i] == 0 {
			continue
		}
		a := address
		a.Index = uint64(i)
		channel.baseline[i] += bias*channel.weights[i]/channel.varianceWeight + sigma*AddressedNormal(a)/math.Sqrt(channel.varianceWeight)
	}
	advantage := returnReportAdvantage(channel.weights, channel.baseline)
	if !mechFinite(advantage) {
		return nil, 0, false, fmt.Errorf("nonfinite observed advantage")
	}
	return channel.baseline, advantage, true, nil
}

func adviceAcceptanceProbability(p PoliticalCountry, country, actor int, m *SimulationModel) float64 {
	return EffectiveOfficeTrust(p.Holders[actor].Trust, actor == p.Leader, m.LeaderPerfect && (m.LeaderPerfectCountry < 0 || m.LeaderPerfectCountry == country))
}

func sampleAdviceAcceptance(p PoliticalCountry, country, actor int, m *SimulationModel, address RandomAddress) bool {
	address.Country = country
	address.Actor = p.Holders[actor].Person
	address.Event = "accept-oracle"
	address.Index = 0
	return AddressedUniform(address) < adviceAcceptanceProbability(p, country, actor, m)
}

func decisionReportNoise(p PoliticalCountry, actor int, m *SimulationModel) (float64, float64) {
	sigma := m.Param("signal_noise_ratio") * m.Param("learning_scale")
	if actor != p.Leader || m.MechanismMask&8 == 0 {
		return 0, sigma
	}
	sigma *= math.Exp(m.Param("tenure_noise_rate") * float64(p.Tenure))
	bias := FlatteryBias(p.Fear, p.Transparency, m.Param("learning_scale"), m.Param("fear_bias_ratio"), m.Param("transparency_bias_ratio"), p.Holders[actor].LastFollowed)
	return bias, sigma
}

func experimentObserver(s SimulationState, country, actor int) int {
	if s.LastAutonomousPersons[country][actor] != s.Countries[country].Holders[actor].Person {
		return -1
	}
	return actor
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
			bias, sigma := decisionReportNoise(*p, i, m)
			observer := experimentObserver(out, c, i)
			reports, adv, available, err := ObservedExtendedReturnReports(out.LastAutonomousReturns[c], out.LastAutonomousInvested[c], out.ExtendedAutonomousInvested[c], oldFollows, observer, bias, sigma, a)
			if err != nil {
				return out, err
			}
			out.Reports[c][i] = reports
			out.ObservedAdvantage[c][i] = adv
			out.ComparisonAvailable[c] = available
			out.Follows[c][i] = sampleAdviceAcceptance(*p, c, i, m, a)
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

// ControlTransferAudit is numerical bookkeeping, not a new player signal.
// It contains no hidden type, target, payoff, or future random draw.
type ControlTransferAudit struct {
	AnchorOwner                                               uint64
	TargetMassResidual, AnchorRoundingResidual, RoundoffBound float64
	DonorMass, RecipientMass                                  float64
	AllocationResidual                                        [3]float64
	AssetResidual                                             [3][3]float64
	SelectionBoundaryOwner                                    uint64                 `json:",omitempty"`
	SelectionBoundaryCorrection                               float64                `json:",omitempty"`
	UsageSubnormalResiduals                                   []ControlUsageRounding `json:",omitempty"`
	ReassignedFromOwner                                       uint64                 `json:",omitempty"`
}

// The largest old owner absorbs only the rounding discrepancy of an otherwise
// mass-preserving target vector. Non-anchor targets are never floored, clipped,
// or rescaled. The anchor's transfer is represented separately from its rounded
// stored control; subtracting two nearly equal order-one controls would erase
// real microscopic transfers or invent a one-ulp transfer pool.
func ApplyControlReceiptAudited(p PoliticalCountry, r ControlSelectionReceipt) (PoliticalCountry, ControlTransferAudit, error) {
	if r.ExtendedNew != nil || extendedCountry(p) {
		return applyExtendedControl(p, r)
	}
	out := p.Clone()
	audit := ControlTransferAudit{SelectionBoundaryOwner: r.BoundaryOwner, SelectionBoundaryCorrection: r.BoundaryCorrection}
	if len(p.Holders) == 0 || len(r.Old) != len(p.Holders) || len(r.New) != len(p.Holders) {
		return out, audit, fmt.Errorf("control receipt owner set does not match ledger")
	}
	anchor := 0
	oldMass, newMass := new(big.Rat), new(big.Rat)
	for i, h := range p.Holders {
		old, ok := r.Old[h.ID]
		next, ok2 := r.New[h.ID]
		if !ok || !ok2 || old != h.Control || !mechFraction(next) {
			return out, audit, fmt.Errorf("control receipt does not match owner ledger: owner=%d old_present=%t new_present=%t receipt_old=%.17g ledger=%.17g target=%.17g", h.ID, ok, ok2, old, h.Control, next)
		}
		if !mechFinite(old) || old < 0 {
			return out, audit, fmt.Errorf("invalid source ownership")
		}
		if old > p.Holders[anchor].Control || (old == p.Holders[anchor].Control && h.ID < p.Holders[anchor].ID) {
			anchor = i
		}
		oldMass.Add(oldMass, new(big.Rat).SetFloat64(old))
		newMass.Add(newMass, new(big.Rat).SetFloat64(next))
		row := sumDirection(h.Allocation)
		if old == 0 {
			if row != 0 {
				return out, audit, fmt.Errorf("zero-control owner has a positive usage row")
			}
		} else if ok, residual := controlUsageMatches(old, row); !ok {
			return out, audit, fmt.Errorf("source usage row does not match its own control relatively: owner=%d control=%.17g allocation=%v row=%.17g relative=%.17g", h.ID, old, h.Allocation, row, row/old-1)
		} else if residual != 0 {
			audit.UsageSubnormalResiduals = append(audit.UsageSubnormalResiduals, ControlUsageRounding{Owner: h.ID, Stage: "source", Control: old, Row: row, Residual: residual})
		}
	}
	total, _ := oldMass.Float64()
	if !mechFinite(total) || total <= 0 {
		return out, audit, fmt.Errorf("invalid source control mass")
	}
	// This is a conservative operation-count bound in binary64 roundoff,
	// not an economic minimum share or permission to change substantive mass.
	audit.RoundoffBound = (8*float64(len(p.Holders)) + 8) * math.Ldexp(1, -52) * total
	audit.TargetMassResidual, _ = new(big.Rat).Sub(newMass, oldMass).Float64()
	if math.Abs(audit.TargetMassResidual) > audit.RoundoffBound {
		return out, audit, fmt.Errorf("control target changes substantive mass: residual %.17g exceeds roundoff %.17g", audit.TargetMassResidual, audit.RoundoffBound)
	}
	audit.AnchorOwner = p.Holders[anchor].ID
	flows := make([]float64, len(p.Holders))
	nonAnchorSum := new(big.Rat)
	for i, h := range p.Holders {
		if i == anchor {
			continue
		}
		flows[i] = r.New[h.ID] - h.Control
		nonAnchorSum.Add(nonAnchorSum, new(big.Rat).SetFloat64(flows[i]))
	}
	flows[anchor], _ = new(big.Rat).Neg(nonAnchorSum).Float64()
	anchorOld := p.Holders[anchor].Control
	if flows[anchor] < -anchorOld {
		// The old-largest owner can lose nearly everything. It then has no
		// representable room to absorb the balanced pool's rounding residual.
		// Keep every stored target unchanged and use the largest target owner
		// for the numerical balancing row instead. Ordinary valid transfers
		// retain their original arithmetic, including their original anchor.
		previous := anchor
		anchor, flows = reanchorControlTransfer(p, r)
		if anchor == previous {
			return out, audit, fmt.Errorf("ownership overdraw has no alternative numerical anchor")
		}
		audit.ReassignedFromOwner = p.Holders[previous].ID
		audit.AnchorOwner = p.Holders[anchor].ID
		anchorOld = p.Holders[anchor].Control
	}
	audit.AnchorRoundingResidual = (r.New[audit.AnchorOwner] - anchorOld) - flows[anchor]
	if !mechFinite(flows[anchor]) || math.Abs(audit.AnchorRoundingResidual) > audit.RoundoffBound || flows[anchor] < -anchorOld-audit.RoundoffBound {
		return out, audit, fmt.Errorf("anchor transfer cannot reconcile selection within machine roundoff")
	}
	donorMass, recipientMass := new(big.Rat), new(big.Rat)
	for _, flow := range flows {
		if flow < 0 {
			donorMass.Add(donorMass, new(big.Rat).SetFloat64(-flow))
		} else {
			recipientMass.Add(recipientMass, new(big.Rat).SetFloat64(flow))
		}
	}
	audit.DonorMass, _ = donorMass.Float64()
	audit.RecipientMass, _ = recipientMass.Float64()
	if (audit.DonorMass == 0) != (audit.RecipientMass == 0) {
		return out, audit, fmt.Errorf("unrepresentable balanced ownership flow")
	}
	flowResidual, _ := new(big.Rat).Sub(recipientMass, donorMass).Float64()
	if math.Abs(flowResidual) > (float64(len(p.Holders))+2)*math.Ldexp(1, -52)*math.Max(audit.DonorMass, audit.RecipientMass) {
		return out, audit, fmt.Errorf("unbalanced ownership transfer beyond machine roundoff")
	}
	var pool [3]float64
	var assets [3][3]float64
	for i, h := range p.Holders {
		next := r.New[h.ID]
		out.Holders[i].Control = next
		if flows[i] >= 0 {
			continue
		}
		lostFraction := -flows[i] / h.Control
		if lostFraction > 1 {
			// No silent clamp: an overdraw, even if a rounded control target
			// passed its mass check, needs a better numerical representation.
			return out, audit, fmt.Errorf("balanced ownership donor is overdrawn: owner=%d index=%d anchor=%d old=%.17g next=%.17g flow=%.17g fraction=%.17g mass_residual=%.17g bound=%.17g targets=%v source=%v", h.ID, i, anchor, h.Control, next, flows[i], lostFraction, audit.TargetMassResidual, audit.RoundoffBound, r.New, r.Old)
		}
		retainedFraction := next / h.Control
		for d := 0; d < 3; d++ {
			moved := h.Allocation[d] * lostFraction
			pool[d] += moved
			if i == anchor && lostFraction <= .5 {
				out.Holders[i].Allocation[d] = h.Allocation[d] - moved
			} else {
				out.Holders[i].Allocation[d] = h.Allocation[d] * retainedFraction
			}
			for k := 0; k < 3; k++ {
				movedAsset := h.Assets[d][k] * lostFraction
				assets[d][k] += movedAsset
				if i == anchor && lostFraction <= .5 {
					out.Holders[i].Assets[d][k] = h.Assets[d][k] - movedAsset
				} else {
					out.Holders[i].Assets[d][k] = h.Assets[d][k] * retainedFraction
				}
			}
		}
	}
	if audit.RecipientMass > 0 {
		for i := range p.Holders {
			if flows[i] <= 0 {
				continue
			}
			fraction := flows[i] / audit.RecipientMass
			for d := 0; d < 3; d++ {
				out.Holders[i].Allocation[d] += fraction * pool[d]
				for k := 0; k < 3; k++ {
					out.Holders[i].Assets[d][k] += fraction * assets[d][k]
				}
			}
		}
	}
	// Retain every residual in the receipt. In particular, never allocate
	// a large owner's one-ulp rounding remainder to a microscopic recipient.
	for i, h := range p.Holders {
		row := sumDirection(out.Holders[i].Allocation)
		next := out.Holders[i].Control
		if next == 0 {
			if row != 0 {
				return out, audit, fmt.Errorf("zero target control retained a usage row")
			}
		} else if ok, residual := controlUsageMatches(next, row); !ok {
			return out, audit, fmt.Errorf("resulting usage row does not match its own control relatively: owner=%d control=%.17g allocation=%v row=%.17g relative=%.17g", out.Holders[i].ID, next, out.Holders[i].Allocation, row, row/next-1)
		} else if residual != 0 {
			audit.UsageSubnormalResiduals = append(audit.UsageSubnormalResiduals, ControlUsageRounding{Owner: h.ID, Stage: "target", Control: next, Row: row, Residual: residual})
		}
		for d := 0; d < 3; d++ {
			audit.AllocationResidual[d] += out.Holders[i].Allocation[d] - h.Allocation[d]
			for k := 0; k < 3; k++ {
				audit.AssetResidual[d][k] += out.Holders[i].Assets[d][k] - h.Assets[d][k]
			}
		}
	}
	if err := out.Validate(); err != nil {
		return out, audit, err
	}
	return out, audit, nil
}

// ApplyControlReceipt preserves the original two-result call interface. Annual
// dynamics uses the audited form and persists its diagnostic receipt.
func ApplyControlReceipt(p PoliticalCountry, r ControlSelectionReceipt) (PoliticalCountry, error) {
	out, _, err := ApplyControlReceiptAudited(p, r)
	return out, err
}

// FinalizeSimulationMemories is stage8. Power/execution has already occurred;
// all observational learning uses actually funded autonomous experiments.
func FinalizeSimulationMemories(before, after SimulationState, inv InvestmentResult, m *SimulationModel, address RandomAddress, purges [3]int) (SimulationState, error) {
	out := after.Clone()
	// This receipt describes this finalization only. A disabled mechanism
	// must not inherit a previous year's numerical transfer diagnostics.
	out.LastControlTransfers = [3]ControlTransferAudit{}
	address.World = m.WorldID
	address.Year = before.Year
	for c := 0; c < 3; c++ {
		p := &out.Countries[c]
		old := before.Countries[c]
		result := inv.Countries[c]
		var learningPackets []LearningHistoryPacket
		n := len(p.Holders)
		changed := p.Holders[p.Leader].Person != old.Holders[old.Leader].Person
		if changed {
			p.Tenure = 0
			p.Fear = 0
			for i := range p.Holders {
				p.Holders[i].OwnInvestment = [3]float64{}
				if p.Holders[i].Extended != nil {
					x := *p.Holders[i].Extended
					x.OwnInvestment = [3]Extended{}
					p.Holders[i] = withOwnership(p.Holders[i], x)
				}
			}
		} else {
			p.Tenure = old.Tenure + 1
			p.Fear = (1-m.Param("fear_decay"))*old.Fear + float64(purges[c])
		}
		out.LastAutonomousReturns[c] = append([]float64(nil), result.AutonomousReturns...)
		out.LastAutonomousInvested[c] = append([]float64(nil), result.AutonomousInvested...)
		if result.ExtendedAutonomousInvested != nil {
			if out.ExtendedAutonomousInvested == nil {
				out.ExtendedAutonomousInvested = map[int][]Extended{}
			}
			out.ExtendedAutonomousInvested[c] = simulationCopySlice(result.ExtendedAutonomousInvested)
		}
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
			*h = updateExtendedHolderMemory(*h, old.Holders[i], result, i, m)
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
				reports, adv, available, err := ObservedExtendedReturnReports(result.AutonomousReturns, result.AutonomousInvested, result.ExtendedAutonomousInvested, result.Followers, i, bias, sigma, a)
				if err != nil {
					return out, err
				}
				trust, err := UpdateObservedTrust(h.Trust, adv, available, TrustUpdate{Eta: m.Param("imitation_eta"), Revision: m.Param("revision_nu"), Mean: m.Param("trust_mean"), Scale: m.Param("learning_scale"), Leader: i == p.Leader, Tenure: tenure, TenureScale: m.Param("learning_tenure_scale")})
				if err != nil {
					return out, err
				}
				learningPackets = append(learningPackets, LearningHistoryPacket{Country: c, Actor: i, Owner: h.ID, Person: h.Person,
					Reports: reports, Advantage: adv, Available: available, OwnReturn: result.AutonomousReturns[i],
					OwnInvested: result.AutonomousInvested[i], TrustBefore: h.Trust, TrustAfter: trust})
				if result.ExtendedAutonomousInvested != nil {
					x := result.ExtendedAutonomousInvested[i]
					learningPackets[len(learningPackets)-1].ExtendedOwnInvested = &x
				}
				h.Trust = trust
			}
		}
		if m.MechanismMask&2 != 0 && m.Param("selection_rate") > 0 {
			receipt, err := selectHolderControl(*p, result.Returns, m.Param("selection_rate"))
			if err != nil {
				return out, err
			}
			selected, transferAudit, err := ApplyControlReceiptAudited(*p, receipt)
			out.LastControlTransfers[c] = transferAudit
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
					if leader.Extended != nil {
						x := *leader.Extended
						amount := extended(result.CentralInvestedByDirection[d])
						if result.ExtendedCentralInvestedByDirection != nil {
							amount = result.ExtendedCentralInvestedByDirection[d]
						}
						x.OwnInvestment[d] = x.OwnInvestment[d].Add(amount)
						*leader = withOwnership(*leader, x)
					}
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
		history, err := out.history[c].withLearning(before.Year, learningPackets)
		if err != nil {
			return out, err
		}
		out.history[c] = history
	}
	return out, nil
}
