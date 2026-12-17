package main

import (
	"fmt"
	"math"
	"sort"
)

// All owners enter the extended ledger together at the first exponent loss.
// Ordinary trajectories retain the old binary64 arithmetic and serialization.
func selectExtendedControl(records []ControlRecord, prior map[uint64]Extended, rate float64) ([]ControlRecord, ControlSelectionReceipt, error) {
	receipt := ControlSelectionReceipt{Old: map[uint64]float64{}, New: map[uint64]float64{}, ExtendedOld: map[uint64]Extended{}, ExtendedNew: map[uint64]Extended{}}
	if !mechFraction(rate) {
		return nil, receipt, fmt.Errorf("invalid extended selection rate")
	}
	positive, negative := map[uint64]Extended{}, map[uint64]Extended{}
	var total Extended
	for _, r := range records {
		c := extended(r.Control)
		if prior != nil {
			var ok bool
			c, ok = prior[r.Owner]
			if !ok || c.Float64() != r.Control {
				return nil, receipt, fmt.Errorf("extended selection source differs")
			}
		}
		if !c.Valid() || !stateFinite(r.Return) {
			return nil, receipt, fmt.Errorf("invalid extended selection record")
		}
		receipt.ExtendedOld[r.Owner] = receipt.ExtendedOld[r.Owner].Add(c)
		receipt.Old[r.Owner] += r.Control
		total = total.Add(c)
		if r.Return >= 0 {
			positive[r.Owner] = positive[r.Owner].Add(c.Scale(r.Return))
		} else {
			negative[r.Owner] = negative[r.Owner].Add(c.Scale(-r.Return))
		}
	}
	if !total.Positive() || !stateFinite(total.Float64()) || total.Float64() > 1+1e-12 {
		return nil, receipt, fmt.Errorf("invalid extended total control")
	}
	ids := make([]uint64, 0, len(receipt.Old))
	returns := map[uint64]float64{}
	maxScore := math.Inf(-1)
	for id, c := range receipt.ExtendedOld {
		ids = append(ids, id)
		if c.Positive() {
			returns[id] = extendedSignedRatio(positive[id], negative[id], c)
			score := rate * returns[id]
			if !stateFinite(score) {
				return nil, receipt, fmt.Errorf("nonfinite extended selection score")
			}
			maxScore = math.Max(maxScore, score)
		}
	}
	sort.Slice(ids, func(i, j int) bool { return ids[i] < ids[j] })
	var denominator Extended
	for _, id := range ids {
		c := receipt.ExtendedOld[id]
		if c.Positive() {
			multiplier, e := extendedExp(rate*returns[id] - maxScore)
			if e != nil {
				return nil, receipt, e
			}
			receipt.ExtendedNew[id] = c.Mul(multiplier)
			denominator = denominator.Add(receipt.ExtendedNew[id])
		} else {
			receipt.ExtendedNew[id] = Extended{}
		}
	}
	for _, id := range ids {
		next := total.Mul(receipt.ExtendedNew[id]).Div(denominator)
		if rate == 0 {
			next = receipt.ExtendedOld[id]
		}
		if !next.Valid() {
			return nil, receipt, fmt.Errorf("invalid extended selection target")
		}
		receipt.ExtendedNew[id] = next
		receipt.New[id] = next.Float64()
		receipt.MassTransferred += math.Abs(receipt.New[id]-receipt.Old[id]) / 2
	}
	if err := reconcileControlSelectionBoundary(&receipt, ids, total.Float64()); err != nil {
		return nil, receipt, err
	}
	if receipt.BoundaryCorrection != 0 {
		receipt.ExtendedNew[receipt.BoundaryOwner] = extended(receipt.New[receipt.BoundaryOwner])
	}
	out := append([]ControlRecord(nil), records...)
	for i, r := range out {
		c := extended(r.Control)
		if prior != nil {
			c = prior[r.Owner]
		}
		old := receipt.ExtendedOld[r.Owner]
		if old.Positive() {
			out[i].Control = receipt.ExtendedNew[r.Owner].Mul(c).Div(old).Float64()
		}
	}
	return out, receipt, nil
}
func selectHolderControl(p PoliticalCountry, returns []float64, rate float64) (ControlSelectionReceipt, error) {
	records := make([]ControlRecord, len(p.Holders))
	var prior map[uint64]Extended
	if extendedCountry(p) {
		prior = map[uint64]Extended{}
	}
	if len(returns) != len(records) {
		return ControlSelectionReceipt{}, fmt.Errorf("control return dimensions differ")
	}
	for i, h := range p.Holders {
		records[i] = ControlRecord{h.ID, h.Control, returns[i]}
		if prior != nil {
			prior[h.ID] = holderControl(h)
		}
	}
	var r ControlSelectionReceipt
	var err error
	if prior != nil {
		_, r, err = selectExtendedControl(records, prior, rate)
	} else {
		_, r, err = SelectControl(records, rate)
	}
	return r, err
}
func applyExtendedControl(p PoliticalCountry, r ControlSelectionReceipt) (PoliticalCountry, ControlTransferAudit, error) {
	out := p.Clone()
	audit := ControlTransferAudit{SelectionBoundaryOwner: r.BoundaryOwner, SelectionBoundaryCorrection: r.BoundaryCorrection}
	if len(r.ExtendedOld) != len(p.Holders) || len(r.ExtendedNew) != len(p.Holders) {
		return out, audit, fmt.Errorf("extended control owner set differs")
	}
	var oldMass Extended
	for _, h := range p.Holders {
		old, ok := r.ExtendedOld[h.ID]
		next, ok2 := r.ExtendedNew[h.ID]
		if !ok || !ok2 || old != holderControl(h) || !next.Valid() || r.Old[h.ID] != old.Float64() || r.New[h.ID] != next.Float64() {
			return out, audit, fmt.Errorf("extended selection receipt differs from owner ledger")
		}
		oldMass = oldMass.Add(old)
	}
	anchor, flows, donor, residual, anchorResidual, err := extendedBalancedFlows(p, r)
	if err != nil {
		return out, audit, err
	}
	audit.AnchorOwner = p.Holders[anchor].ID
	audit.RoundoffBound = (8*float64(len(p.Holders)) + 8) * math.Ldexp(1, -52) * oldMass.Float64()
	audit.TargetMassResidual = residual
	audit.AnchorRoundingResidual = anchorResidual
	if math.Abs(residual) > audit.RoundoffBound || math.Abs(anchorResidual) > audit.RoundoffBound {
		return out, audit, fmt.Errorf("extended control changes substantive mass")
	}
	var donorMass, recipientMass Extended
	for i, f := range flows {
		if donor[i] {
			donorMass = donorMass.Add(f)
		} else {
			recipientMass = recipientMass.Add(f)
		}
	}
	audit.DonorMass = donorMass.Float64()
	audit.RecipientMass = recipientMass.Float64()
	maximum, minimum := donorMass, recipientMass
	if maximum.Compare(minimum) < 0 {
		maximum, minimum = minimum, maximum
	}
	if maximum.Positive() && maximum.Sub(minimum).Div(maximum).Float64() > (float64(len(p.Holders))+4)*math.Ldexp(1, -52) {
		return out, audit, fmt.Errorf("extended ownership flow fails its relative roundoff bound")
	}
	var allocation [3]Extended
	var assets [3][3]Extended
	for i, h := range p.Holders {
		x := holderOwnership(h)
		next := r.ExtendedNew[h.ID]
		if donor[i] {
			lost := flows[i].Div(x.Control)
			retained := next.Div(x.Control)
			for d := 0; d < 3; d++ {
				allocation[d] = allocation[d].Add(x.Allocation[d].Mul(lost))
				x.Allocation[d] = x.Allocation[d].Mul(retained)
				for k := 0; k < 3; k++ {
					assets[d][k] = assets[d][k].Add(x.Assets[d][k].Mul(lost))
					x.Assets[d][k] = x.Assets[d][k].Mul(retained)
				}
			}
		}
		x.Control = next
		out.Holders[i] = withOwnership(h, x)
	}
	if recipientMass.Positive() {
		for i, h := range out.Holders {
			if donor[i] || !flows[i].Positive() {
				continue
			}
			x := holderOwnership(h)
			fraction := flows[i].Div(recipientMass)
			for d := 0; d < 3; d++ {
				x.Allocation[d] = x.Allocation[d].Add(allocation[d].Mul(fraction))
				for k := 0; k < 3; k++ {
					x.Assets[d][k] = x.Assets[d][k].Add(assets[d][k].Mul(fraction))
				}
			}
			out.Holders[i] = withOwnership(h, x)
		}
	}
	for i, h := range p.Holders {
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
