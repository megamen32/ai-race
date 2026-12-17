package main

import (
	"fmt"
	"math/big"
)

func extendedFromRat(v *big.Rat) Extended {
	if v.Sign() == 0 {
		return Extended{}
	}
	if v.Sign() < 0 {
		return Extended{Mantissa: -1}
	}
	value := new(big.Float).SetPrec(53).SetMode(big.ToNearestEven).SetRat(v)
	mantissa := new(big.Float).SetPrec(53)
	exponent := value.MantExp(mantissa)
	m, _ := mantissa.Float64()
	return Extended{m, int64(exponent)}
}

// Balance rounded transfer flows on the largest target, never on a tiny
// recipient. Exact rational accumulation prevents a macroscopic ulp residual
// from being mistaken for resources belonging to an arbitrarily small owner.
func extendedBalancedFlows(p PoliticalCountry, r ControlSelectionReceipt) (int, []Extended, []bool, float64, float64, error) {
	anchor := 0
	for i, h := range p.Holders {
		a := p.Holders[anchor]
		cmp := r.ExtendedNew[h.ID].Compare(r.ExtendedNew[a.ID])
		if cmp > 0 || (cmp == 0 && h.ID < a.ID) {
			anchor = i
		}
	}
	flows := make([]Extended, len(p.Holders))
	donors := make([]bool, len(p.Holders))
	sum, oldMass, newMass := new(big.Rat), new(big.Rat), new(big.Rat)
	var anchorStored *big.Rat
	for i, h := range p.Holders {
		before, err := r.ExtendedOld[h.ID].Rat()
		if err != nil {
			return 0, nil, nil, 0, 0, err
		}
		after, err := r.ExtendedNew[h.ID].Rat()
		if err != nil {
			return 0, nil, nil, 0, 0, err
		}
		oldMass.Add(oldMass, before)
		newMass.Add(newMass, after)
		delta := new(big.Rat).Sub(after, before)
		if i == anchor {
			anchorStored = delta
			continue
		}
		donors[i] = delta.Sign() < 0
		flows[i] = extendedFromRat(new(big.Rat).Abs(delta))
		rounded, err := flows[i].Rat()
		if err != nil {
			return 0, nil, nil, 0, 0, err
		}
		if donors[i] {
			rounded.Neg(rounded)
		}
		sum.Add(sum, rounded)
	}
	anchorFlow := new(big.Rat).Neg(sum)
	donors[anchor] = anchorFlow.Sign() < 0
	flows[anchor] = extendedFromRat(new(big.Rat).Abs(anchorFlow))
	if donors[anchor] && flows[anchor].Compare(holderControl(p.Holders[anchor])) > 0 {
		return 0, nil, nil, 0, 0, fmt.Errorf("extended balancing owner overdrawn")
	}
	massResidual, _ := new(big.Rat).Sub(newMass, oldMass).Float64()
	anchorResidual, _ := new(big.Rat).Sub(anchorStored, anchorFlow).Float64()
	return anchor, flows, donors, massResidual, anchorResidual, nil
}
