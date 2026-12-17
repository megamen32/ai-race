package main

import (
	"fmt"
	"math/big"
)

func controlPointer(h Holder) *Extended {
	if h.Extended == nil {
		return nil
	}
	x := holderControl(h)
	return &x
}
func controlOwnerValue(owner ControlOwnerShare) (Extended, error) {
	value := extended(owner.Control)
	if owner.ExtendedControl != nil {
		value = *owner.ExtendedControl
	}
	if !value.Valid() || !stateFraction(owner.Control) || value.Float64() != owner.Control {
		return Extended{}, fmt.Errorf("extended control telemetry projection differs")
	}
	return value, nil
}
func extendedControlConcentration(owners []ControlOwnerShare, political bool) (ControlConcentration, error) {
	r := ControlConcentration{Population: "all_owner_records"}
	if political {
		r.Population = "political_holders"
	}
	mass, squares := new(big.Rat), new(big.Rat)
	var minimum, maximum *big.Rat
	for _, owner := range owners {
		if political && !owner.Political {
			continue
		}
		value, err := controlOwnerValue(owner)
		if err != nil {
			return r, err
		}
		v, err := value.Rat()
		if err != nil {
			return r, err
		}
		r.HolderCount++
		if value.Positive() {
			r.PositiveHolders++
		}
		if minimum == nil || v.Cmp(minimum) < 0 {
			minimum = new(big.Rat).Set(v)
		}
		if maximum == nil || v.Cmp(maximum) > 0 {
			maximum = new(big.Rat).Set(v)
		}
		mass.Add(mass, v)
		squares.Add(squares, new(big.Rat).Mul(v, v))
	}
	if r.HolderCount == 0 || mass.Sign() <= 0 || squares.Sign() <= 0 {
		return r, fmt.Errorf("extended concentration requires positive population mass")
	}
	massSquared := new(big.Rat).Mul(mass, mass)
	r.TotalControl = controlFloat(mass)
	r.HHI = controlFloat(new(big.Rat).Quo(squares, massSquared))
	r.EffectiveWidth = controlFloat(new(big.Rat).Quo(massSquared, squares))
	r.BelowTwo = new(big.Rat).Mul(big.NewRat(2, 1), squares).Cmp(massSquared) > 0
	r.MinimumShare = controlFloat(new(big.Rat).Quo(minimum, mass))
	r.MaximumShare = controlFloat(new(big.Rat).Quo(maximum, mass))
	return r, nil
}
