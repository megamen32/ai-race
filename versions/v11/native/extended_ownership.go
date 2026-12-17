package main

import (
	"fmt"
	"math"
)

type ExtendedOwnership struct {
	Control                 Extended
	Allocation              [3]Extended
	Assets                  [3][3]Extended
	Exposure, OwnInvestment [3]Extended
	LastInvested            Extended
}
type ExtendedPublicOwnership struct {
	Control    Extended
	Allocation [3]Extended
}
type ExtendedPrivateOwnership struct {
	Assets                  [3][3]Extended
	Exposure, OwnInvestment [3]Extended
	LastInvested            Extended
}

func holderOwnership(h Holder) ExtendedOwnership {
	if h.Extended != nil {
		return *h.Extended
	}
	x := ExtendedOwnership{Control: extended(h.Control), LastInvested: extended(h.LastInvested)}
	for d := 0; d < 3; d++ {
		x.Allocation[d] = extended(h.Allocation[d])
		x.Exposure[d] = extended(h.Exposure[d])
		x.OwnInvestment[d] = extended(h.OwnInvestment[d])
		for k := 0; k < 3; k++ {
			x.Assets[d][k] = extended(h.Assets[d][k])
		}
	}
	return x
}
func withOwnership(h Holder, x ExtendedOwnership) Holder {
	h.Extended = &x
	h.Control = x.Control.Float64()
	h.LastInvested = x.LastInvested.Float64()
	for d := 0; d < 3; d++ {
		h.Allocation[d] = x.Allocation[d].Float64()
		h.Exposure[d] = x.Exposure[d].Float64()
		h.OwnInvestment[d] = x.OwnInvestment[d].Float64()
		for k := 0; k < 3; k++ {
			h.Assets[d][k] = x.Assets[d][k].Float64()
		}
	}
	return h
}
func holderControl(h Holder) Extended {
	if h.Extended != nil {
		return h.Extended.Control
	}
	return extended(h.Control)
}
func holderHasControl(h Holder) bool { return holderControl(h).Positive() }
func publicControl(h PublicHolderView) Extended {
	if h.Extended != nil {
		return h.Extended.Control
	}
	return extended(h.Control)
}
func publicHasControl(h PublicHolderView) bool { return publicControl(h).Positive() }
func extendedPublic(h Holder) *ExtendedPublicOwnership {
	if h.Extended == nil {
		return nil
	}
	return &ExtendedPublicOwnership{Control: h.Extended.Control, Allocation: h.Extended.Allocation}
}
func extendedPrivate(h Holder) *ExtendedPrivateOwnership {
	if h.Extended == nil {
		return nil
	}
	return &ExtendedPrivateOwnership{Assets: h.Extended.Assets, Exposure: h.Extended.Exposure, OwnInvestment: h.Extended.OwnInvestment, LastInvested: h.Extended.LastInvested}
}
func extendedCountry(p PoliticalCountry) bool {
	for _, h := range p.Holders {
		if h.Extended != nil {
			return true
		}
	}
	return false
}
func extendedValidateHolder(h Holder) error {
	if h.Extended == nil {
		return nil
	}
	x := *h.Extended
	check := func(v Extended, projection float64) bool { return v.Valid() && v.Float64() == projection }
	if !check(x.Control, h.Control) || !check(x.LastInvested, h.LastInvested) {
		return fmt.Errorf("extended ownership projection differs from control or investment")
	}
	var row Extended
	for d := 0; d < 3; d++ {
		row = row.Add(x.Allocation[d])
		if !check(x.Allocation[d], h.Allocation[d]) || !check(x.Exposure[d], h.Exposure[d]) || !check(x.OwnInvestment[d], h.OwnInvestment[d]) {
			return fmt.Errorf("extended owner row or memory projection differs")
		}
		for k := 0; k < 3; k++ {
			if !check(x.Assets[d][k], h.Assets[d][k]) {
				return fmt.Errorf("extended owner asset projection differs")
			}
		}
	}
	if x.Control.Positive() {
		ratio := row.Div(x.Control).Float64()
		if !stateFinite(ratio) || math.Abs(ratio-1) > 1e-12 {
			return fmt.Errorf("extended allocation does not sum to its positive control: owner=%d control=%+v row=%+v ratio=%.17g allocations=%+v", h.ID, x.Control, row, ratio, x.Allocation)
		}
	} else if row.Positive() {
		return fmt.Errorf("structurally zero control has positive extended allocation")
	}
	return nil
}
