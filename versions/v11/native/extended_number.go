package main

import (
	"fmt"
	"math"
	"math/big"
)

// Extended keeps a binary64 significand and a separate binary exponent.
// A positive value never becomes structural zero because of the binary64
// exponent range. This is a numerical representation, not a minimum share.
type Extended struct {
	Mantissa float64
	Exponent int64
}

func extendedNormalize(m float64, e int64) Extended {
	if m == 0 {
		return Extended{}
	}
	f, shift := math.Frexp(m)
	if !stateFinite(m) || m < 0 || (shift > 0 && e > math.MaxInt64-int64(shift)) || (shift < 0 && e < math.MinInt64-int64(shift)) {
		return Extended{Mantissa: math.NaN()}
	}
	return Extended{f, e + int64(shift)}
}
func extended(v float64) Extended { return extendedNormalize(v, 0) }
func (x Extended) Valid() bool {
	return stateFinite(x.Mantissa) && ((x.Mantissa == 0 && x.Exponent == 0) || (x.Mantissa >= .5 && x.Mantissa < 1))
}
func (x Extended) Positive() bool { return x.Mantissa > 0 }
func (x Extended) Float64() float64 {
	if x.Mantissa == 0 {
		return 0
	}
	if x.Exponent > 1024 {
		return math.Inf(1)
	}
	if x.Exponent < -1074 {
		return 0
	}
	return math.Ldexp(x.Mantissa, int(x.Exponent))
}
func (x Extended) Compare(y Extended) int {
	if !x.Positive() {
		if y.Positive() {
			return -1
		}
		return 0
	}
	if !y.Positive() {
		return 1
	}
	if x.Exponent < y.Exponent {
		return -1
	}
	if x.Exponent > y.Exponent {
		return 1
	}
	if x.Mantissa < y.Mantissa {
		return -1
	}
	if x.Mantissa > y.Mantissa {
		return 1
	}
	return 0
}
func (x Extended) Add(y Extended) Extended {
	if !x.Positive() {
		return y
	}
	if !y.Positive() {
		return x
	}
	if x.Exponent < y.Exponent {
		return y.Add(x)
	}
	difference := x.Exponent - y.Exponent
	if difference > 1075 || difference < 0 {
		return x
	}
	return extendedNormalize(x.Mantissa+math.Ldexp(y.Mantissa, -int(difference)), x.Exponent)
}
func (x Extended) Sub(y Extended) Extended {
	if !y.Positive() {
		return x
	}
	if x.Compare(y) < 0 {
		return Extended{Mantissa: math.NaN()}
	}
	difference := x.Exponent - y.Exponent
	if difference > 1075 || difference < 0 {
		return x
	}
	return extendedNormalize(x.Mantissa-math.Ldexp(y.Mantissa, -int(difference)), x.Exponent)
}
func (x Extended) Mul(y Extended) Extended {
	if !x.Positive() || !y.Positive() {
		return Extended{}
	}
	e := x.Exponent + y.Exponent
	if (y.Exponent > 0 && e < x.Exponent) || (y.Exponent < 0 && e > x.Exponent) {
		return Extended{Mantissa: math.NaN()}
	}
	return extendedNormalize(x.Mantissa*y.Mantissa, e)
}
func (x Extended) Div(y Extended) Extended {
	if !y.Positive() {
		return Extended{Mantissa: math.NaN()}
	}
	if !x.Positive() {
		return Extended{}
	}
	e := x.Exponent - y.Exponent
	if (y.Exponent < 0 && e < x.Exponent) || (y.Exponent > 0 && e > x.Exponent) {
		return Extended{Mantissa: math.NaN()}
	}
	return extendedNormalize(x.Mantissa/y.Mantissa, e)
}
func (x Extended) Scale(v float64) Extended { return x.Mul(extended(v)) }
func (x Extended) Log() float64 {
	if !x.Positive() {
		return math.Inf(-1)
	}
	return math.Log(x.Mantissa) + float64(x.Exponent)*math.Ln2
}
func extendedExp(x float64) (Extended, error) {
	if !stateFinite(x) || math.Abs(x/math.Ln2) >= float64(math.MaxInt64-2048) {
		return Extended{}, fmt.Errorf("nonfinite or unrepresentable extended exponent")
	}
	e := int64(math.Floor(x / math.Ln2))
	// Split ln(2) keeps range reduction accurate at the observed large scores.
	const hi = 0x1.62e42fee00000p-1
	const lo = 0x1.a39ef35793c76p-33
	r := math.FMA(-float64(e), hi, x) - float64(e)*lo
	return extendedNormalize(math.Exp(r), e), nil
}
func extendedSum(values []Extended) Extended {
	var total Extended
	for _, v := range values {
		total = total.Add(v)
	}
	return total
}
func extendedPositiveDifference(x, y Extended) Extended {
	if x.Compare(y) <= 0 {
		return Extended{}
	}
	return x.Sub(y)
}
func extendedSignedRatio(positive, negative, denominator Extended) float64 {
	if !denominator.Positive() {
		return 0
	}
	if positive.Compare(negative) >= 0 {
		return positive.Sub(negative).Div(denominator).Float64()
	}
	return -negative.Sub(positive).Div(denominator).Float64()
}
func (x Extended) Rat() (*big.Rat, error) {
	if !x.Valid() || x.Exponent < -10000000 || x.Exponent > 10000000 {
		return nil, fmt.Errorf("extended exact comparison exceeds its explicit memory bound")
	}
	v := new(big.Rat).SetFloat64(x.Mantissa)
	shift := new(big.Int).Lsh(big.NewInt(1), uint(absExtendedExponent(x.Exponent)))
	if x.Exponent >= 0 {
		v.Mul(v, new(big.Rat).SetInt(shift))
	} else {
		v.Quo(v, new(big.Rat).SetInt(shift))
	}
	return v, nil
}
func absExtendedExponent(e int64) int64 {
	if e < 0 {
		return -e
	}
	return e
}
