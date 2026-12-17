package main

import (
	"fmt"
	"math"
)

type extendedInvestmentWork struct {
	autonomous, central, rows, funded [][3]Extended
	executed, autoMass                []Extended
	fundedDirection                   [3]Extended
	total                             Extended
}

func extendedInvestmentRows(h Holder, a InvestmentAction, i int, centralMove float64) ([3]Extended, [3]Extended, [3]Extended) {
	x := holderOwnership(h)
	var own, central, row [3]Extended
	for d := 0; d < 3; d++ {
		own[d] = x.Allocation[d].Scale(1 - a.OwnMove[i]).Add(x.Control.Scale(a.OwnMove[i] * a.OwnTargets[i][d])).Scale(a.Autonomy[i])
		central[d] = x.Allocation[d].Scale(1 - centralMove).Add(x.Control.Scale(centralMove * a.CentralTarget[d])).Scale(1 - a.Autonomy[i])
		row[d] = own[d].Add(central[d])
	}
	return own, central, row
}
func extendedFundingRow(funding [3]float64, old, next [3]Extended) [3]float64 {
	out := funding
	for d := 0; d < 3; d++ {
		if old[d].Positive() {
			out[d] = math.Min(1, next[d].Scale(funding[d]).Div(old[d]).Float64())
		} else if next[d].Positive() {
			out[d] = 1
		}
	}
	return out
}
func extendedCuts(old, next [3]Extended) [3]float64 {
	var cut [3]float64
	for d := 0; d < 3; d++ {
		if old[d].Positive() {
			cut[d] = extendedPositiveDifference(old[d], next[d]).Div(old[d]).Float64()
		}
	}
	return cut
}
func extendedAssetValue(v [3]Extended, country [10]float64, constants []float64) Extended {
	return v[EconK].Scale(1 / country[EconPPP]).Add(v[EconH].Scale(constants[EconFloor])).Add(v[EconE].Scale(country[EconEC]))
}
func extendedLoss(h Holder, row [3]Extended, specificity float64, country [10]float64, constants []float64) Extended {
	x := holderOwnership(h)
	cuts := extendedCuts(x.Allocation, row)
	var retired [3]Extended
	for d := 0; d < 3; d++ {
		for k := 0; k < 3; k++ {
			retired[k] = retired[k].Add(x.Assets[d][k].Scale(cuts[d] * specificity))
		}
	}
	return extendedAssetValue(retired, country, constants)
}
func extendedGrant(h Holder, row [3]Extended, p PoliticalCountry, year int, enabled bool) Extended {
	if !enabled {
		return Extended{}
	}
	x := holderOwnership(h)
	funding := extendedFundingRow(h.ProgramFunding, x.Allocation, row)
	var total Extended
	for d := 0; d < 3; d++ {
		if p.Rule.Rights.Ts == 0 || h.Expiry[d] > year {
			total = total.Add(x.Exposure[d].Scale(funding[d]))
		}
	}
	return total
}
func newExtendedInvestmentWork(p PoliticalCountry, a InvestmentAction, execution, move float64) *extendedInvestmentWork {
	n := len(p.Holders)
	w := &extendedInvestmentWork{autonomous: make([][3]Extended, n), central: make([][3]Extended, n), rows: make([][3]Extended, n), funded: make([][3]Extended, n), executed: make([]Extended, n), autoMass: make([]Extended, n)}
	for i, h := range p.Holders {
		w.autonomous[i], w.central[i], w.rows[i] = extendedInvestmentRows(h, a, i, execution*move)
		for d := 0; d < 3; d++ {
			w.funded[i][d] = w.autonomous[i][d].Add(w.central[i][d].Scale(execution))
			w.fundedDirection[d] = w.fundedDirection[d].Add(w.funded[i][d])
			w.executed[i] = w.executed[i].Add(w.funded[i][d])
			w.autoMass[i] = w.autoMass[i].Add(w.autonomous[i][d])
		}
		w.total = w.total.Add(w.executed[i])
	}
	return w
}
func holderControlProduct(h Holder, value float64) float64 {
	if h.Extended == nil {
		return h.Control * value
	}
	return holderControl(h).Scale(math.Abs(value)).Float64() * math.Copysign(1, value)
}

// Extended loss is divided before projection, so tiny owners keep their veto
// incentives. An overflowed reporting projection is carried explicitly.
func extendedVetoLoss(h Holder, a InvestmentAction, i int, move, compTotal, compensation, budget, specificity float64, p PoliticalCountry, year int, m *SimulationModel, c int, lower bool) (Extended, error) {
	_, _, base := extendedInvestmentRows(h, a, i, 0)
	_, _, proposed := extendedInvestmentRows(h, a, i, move)
	assets := extendedPositiveDifference(extendedLoss(h, proposed, specificity, m.Economy.Country[c], m.Economy.Constants), extendedLoss(h, base, specificity, m.Economy.Country[c], m.Economy.Constants))
	programs := extendedPositiveDifference(extendedGrant(h, base, p, year, lower), extendedGrant(h, proposed, p, year, lower))
	net := extendedPositiveDifference(holderControl(h).Scale(compTotal).Add(assets).Add(programs), extended(compensation))
	denominator := holderControl(h).Scale(budget)
	if !denominator.Positive() {
		if net.Positive() {
			return Extended{}, fmt.Errorf("structurally zero control has positive veto loss")
		}
		return Extended{}, nil
	}
	loss := net.Div(denominator)
	if !loss.Valid() {
		return Extended{}, fmt.Errorf("invalid extended owned veto loss")
	}
	return loss, nil
}
func extendedInvestmentOutcomes(p PoliticalCountry, a InvestmentAction, w *investmentWork, physical EconomicStep, next *PoliticalCountry, r *InvestmentCountryResult, m *SimulationModel, c, year int, specificity, attachment float64) error {
	e := w.extended
	if e == nil {
		return nil
	}
	n := len(p.Holders)
	r.ExtendedInvested = make([]Extended, n)
	r.ExtendedAutonomousInvested = make([]Extended, n)
	r.ExtendedInvestedByDirection = make([][3]Extended, n)
	r.ExtendedCentralInvestedByDirection = &[3]Extended{}
	denominator := extended(w.totalExecution)
	qualityTotal := extended(w.totalQuality)
	competenceTotal := extended(w.totalCompetence)
	retention := [3]float64{.96, .88, .95}
	var followerMass, otherMass Extended
	for i, h := range p.Holders {
		x := holderOwnership(h)
		oldRow := x.Allocation
		cuts := extendedCuts(oldRow, e.rows[i])
		var gains [3]Extended
		var totalGain Extended
		var retired [3]Extended
		var retiredByDirection [3][3]Extended
		var movable [3]Extended
		attachmentCost := Extended{}
		for d := 0; d < 3; d++ {
			gains[d] = extendedPositiveDifference(e.rows[i][d], oldRow[d])
			totalGain = totalGain.Add(gains[d])
			attachmentCost = attachmentCost.Add(x.OwnInvestment[d].Scale(attachment * cuts[d]))
			for k := 0; k < 3; k++ {
				displaced := x.Assets[d][k].Scale(cuts[d])
				loss := displaced.Scale(specificity)
				retiredByDirection[d][k] = loss
				retired[k] = retired[k].Add(loss)
				movable[k] = movable[k].Add(displaced.Sub(loss))
				x.Assets[d][k] = x.Assets[d][k].Sub(displaced)
			}
		}
		var qualityMass, autoQualityMass Extended
		var qualityRows [3]Extended
		for d := 0; d < 3; d++ {
			qualityRows[d] = e.funded[i][d].Scale(r.Ledger.DirectionConversion[d])
			qualityMass = qualityMass.Add(qualityRows[d])
			autoQualityMass = autoQualityMass.Add(e.autonomous[i][d].Scale(r.Ledger.DirectionConversion[d]))
			for k := 0; k < 3; k++ {
				if totalGain.Positive() {
					x.Assets[d][k] = x.Assets[d][k].Add(movable[k].Mul(gains[d]).Div(totalGain))
				}
				x.Assets[d][k] = x.Assets[d][k].Scale(retention[k])
				if k == EconK {
					x.Assets[d][k] = x.Assets[d][k].Add(e.rows[i][d].Scale(m.Economy.Country[c][EconOrdinary] * physical.Y[c] * m.Economy.Country[c][EconPPP]))
				}
				if qualityTotal.Positive() {
					x.Assets[d][k] = x.Assets[d][k].Add(qualityRows[d].Scale(physical.NewProductive[c][k]).Div(qualityTotal))
				}
			}
		}
		writeoff := extendedAssetValue(retired, m.Economy.Country[c], m.Economy.Constants)
		var ownWriteoff Extended
		for d := 0; d < 3; d++ {
			ownCut := extendedPositiveDifference(oldRow[d].Scale(a.Autonomy[i]), e.autonomous[i][d])
			commonCut := extendedPositiveDifference(oldRow[d].Scale(1-a.Autonomy[i]), e.central[i][d])
			sum := ownCut.Add(commonCut)
			if sum.Positive() {
				ownWriteoff = ownWriteoff.Add(extendedAssetValue(retiredByDirection[d], m.Economy.Country[c], m.Economy.Constants).Mul(ownCut).Div(sum))
			}
		}
		var productive, ownProductive [5]Extended
		for k := 0; k < 5; k++ {
			weight, ownWeight, total := qualityMass, autoQualityMass, qualityTotal
			if k == EconD || k == EconF {
				weight = weight.Scale(h.Competence)
				ownWeight = ownWeight.Scale(h.Competence)
				total = competenceTotal
			}
			if total.Positive() {
				productive[k] = weight.Scale(physical.NewProductive[c][k]).Div(total)
				ownProductive[k] = ownWeight.Scale(physical.NewProductive[c][k]).Div(total)
			}
			r.Ledger.NewProductive[i][k] = productive[k].Float64()
			r.Ledger.AutonomousProductive[i][k] = ownProductive[k].Float64()
		}
		if denominator.Positive() {
			r.ExtendedInvested[i] = e.executed[i].Scale(physical.J[c]).Div(denominator)
			r.ExtendedAutonomousInvested[i] = e.autoMass[i].Scale(physical.J[c]).Div(denominator)
			for d := 0; d < 3; d++ {
				r.ExtendedInvestedByDirection[i][d] = e.funded[i][d].Scale(physical.J[c]).Div(denominator)
				spent := e.central[i][d].Scale(physical.J[c] * r.Ledger.CentralExecution).Div(denominator)
				r.ExtendedCentralInvestedByDirection[d] = r.ExtendedCentralInvestedByDirection[d].Add(spent)
				commonRenewal := a.CentralApproved && !r.VetoBlocked && (a.RenewPrograms || a.CentralMove > 0) && spent.Positive()
				autoRenewal := a.OwnMove[i] > 0 && e.autonomous[i][d].Scale(physical.J[c]).Div(denominator).Positive()
				if commonRenewal {
					next.ProgramAuthors[d] = p.Holders[p.Leader].Person
				}
				if p.Rule.Rights.Ts > 0 && (commonRenewal || autoRenewal) {
					next.Holders[i].Expiry[d] = year + p.Rule.Rights.Ts
				}
				r.InvestedByDirection[i][d] = r.ExtendedInvestedByDirection[i][d].Float64()
			}
		}
		productiveValue := func(v [5]Extended) Extended {
			return v[EconK].Scale(1 / m.Economy.Country[c][EconPPP]).Add(v[EconH].Scale(m.Economy.Constants[EconFloor])).Add(v[EconE].Scale(m.Economy.Country[c][EconEC])).Add(v[EconD].Scale(m.Economy.Constants[EconResearchCost] / m.Economy.Country[c][EconPPP])).Add(v[EconF].Scale(r.GDP / physical.Next.Stocks[c][EconF]))
		}
		r.Returns[i] = extendedSignedRatio(productiveValue(productive), writeoff, r.ExtendedInvested[i])
		r.AutonomousReturns[i] = extendedSignedRatio(productiveValue(ownProductive), ownWriteoff, r.ExtendedAutonomousInvested[i])
		if !stateFinite(r.Returns[i]) || !stateFinite(r.AutonomousReturns[i]) {
			return fmt.Errorf("extended attributed return exceeds finite value domain")
		}
		r.Invested[i] = r.ExtendedInvested[i].Float64()
		r.AutonomousInvested[i] = r.ExtendedAutonomousInvested[i].Float64()
		r.AttachmentCost[i] = attachmentCost.Float64()
		r.Ledger.AssetWriteoffValue[i] = writeoff.Float64()
		r.Ledger.AutonomousAssetWriteoffValue[i] = ownWriteoff.Float64()
		for k := 0; k < 3; k++ {
			r.Ledger.RetiredAssets[i][k] = retired[k].Float64()
		}
		r.Followers[i] = r.ExtendedAutonomousInvested[i].Positive() && a.OwnFollows[i]
		if r.ExtendedAutonomousInvested[i].Positive() {
			if a.OwnFollows[i] {
				followerMass = followerMass.Add(r.ExtendedAutonomousInvested[i])
			} else {
				otherMass = otherMass.Add(r.ExtendedAutonomousInvested[i])
			}
		}
		funding := extendedFundingRow(h.ProgramFunding, oldRow, e.rows[i])
		x.Allocation = e.rows[i]
		x.LastInvested = r.ExtendedInvested[i]
		next.Holders[i].ProgramFunding = funding
		r.Ledger.ProgramFunding[i] = funding
		next.Holders[i].LastReturn = r.Returns[i]
		next.Holders[i] = withOwnership(next.Holders[i], x)
		r.Ledger.RealizedAllocation[i] = next.Holders[i].Allocation
	}
	for d := 0; d < 3; d++ {
		r.CentralInvestedByDirection[d] = r.ExtendedCentralInvestedByDirection[d].Float64()
	}
	return nil
}
