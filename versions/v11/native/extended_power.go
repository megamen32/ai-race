package main

import (
	"fmt"
	"math"
	"math/big"
)

func extendedDecisionWeights(p PoliticalCountry) []Extended {
	if !extendedCountry(p) {
		return nil
	}
	weights := make([]Extended, len(p.Holders))
	for i, h := range p.Holders {
		weights[i] = holderControl(h)
	}
	return weights
}
func powerContestExtended(a, b Extended, exponent float64) (float64, error) {
	if !a.Valid() || !b.Valid() || !stateFinite(exponent) || exponent <= 0 || (!a.Positive() && !b.Positive()) {
		return 0, fmt.Errorf("invalid extended force contest")
	}
	if !a.Positive() {
		return 0, nil
	}
	if !b.Positive() {
		return 1, nil
	}
	difference := float64(a.Exponent-b.Exponent)*math.Ln2 + math.Log(a.Mantissa/b.Mantissa)
	z := exponent * difference
	if z >= 0 {
		return 1 / (1 + math.Exp(-z)), nil
	}
	e := math.Exp(z)
	return e / (1 + e), nil
}
func powerContestHolders(a, b Holder, exponent float64) (float64, error) {
	if a.Extended == nil && b.Extended == nil {
		return powerContest(a.Control, b.Control*(1+b.Entrenchment), exponent)
	}
	return powerContestExtended(holderControl(a), holderControl(b).Scale(1+b.Entrenchment), exponent)
}
func powerContestExtendedCoalition(p PoliticalCountry, a PowerMove, exponent float64) (float64, error) {
	var attack, defense Extended
	for i, h := range p.Holders {
		if !h.Political {
			continue
		}
		w := holderControl(h).Scale(1 + h.Entrenchment)
		member := i == p.Leader
		if a.Kind == "coup" {
			member = a.Members[i]
		}
		if member {
			attack = attack.Add(w)
		} else {
			defense = defense.Add(w)
		}
	}
	return powerContestExtended(attack, defense, exponent)
}
func powerTransferExtended(p *PoliticalCountry, from, to int, fraction float64) (float64, error) {
	if from < 0 || to < 0 || from >= len(p.Holders) || to >= len(p.Holders) || from == to || !stateFraction(fraction) {
		return 0, fmt.Errorf("invalid extended political transfer")
	}
	a, b := holderOwnership(p.Holders[from]), holderOwnership(p.Holders[to])
	moved := a.Control.Scale(fraction)
	a.Control = a.Control.Sub(moved)
	b.Control = b.Control.Add(moved)
	for d := 0; d < 3; d++ {
		moved := a.Allocation[d].Scale(fraction)
		a.Allocation[d] = a.Allocation[d].Sub(moved)
		b.Allocation[d] = b.Allocation[d].Add(moved)
		for k := 0; k < 3; k++ {
			moved := a.Assets[d][k].Scale(fraction)
			a.Assets[d][k] = a.Assets[d][k].Sub(moved)
			b.Assets[d][k] = b.Assets[d][k].Add(moved)
		}
	}
	correction := 0.
	if b.Control.Compare(extended(1)) > 0 {
		rest := new(big.Rat)
		for i, h := range p.Holders {
			if i == to {
				continue
			}
			control := holderControl(h)
			if i == from {
				control = a.Control
			}
			value, err := control.Rat()
			if err != nil {
				return 0, err
			}
			rest.Add(rest, value)
		}
		target := extendedFromRat(new(big.Rat).Sub(big.NewRat(1, 1), rest))
		correction = target.Float64() - b.Control.Float64()
		bound := (8*float64(len(p.Holders)) + 8) * math.Ldexp(1, -52)
		if !target.Valid() || target.Compare(extended(1)) > 0 || math.Abs(correction) > bound {
			return 0, fmt.Errorf("extended political transfer exceeds binary64 roundoff bound")
		}
		b.Control = target
	}
	p.Holders[from] = withOwnership(p.Holders[from], a)
	p.Holders[to] = withOwnership(p.Holders[to], b)
	p.Holders[from].Entrenchment = 0
	return correction, nil
}
