package main

import "math"

// ControlUsageRounding records a representational discrepancy. It does not
// alter ownership, allocation, assets, preferences, or a scientific accuracy threshold.
type ControlUsageRounding struct {
	Owner                  uint64
	Stage                  string
	Control, Row, Residual float64
}

// controlUsageMatches preserves the historical relative test everywhere it
// succeeds. In the subnormal range a three-component allocation and its
// separately stored control may differ by two minimum binary64 quanta: half
// a quantum per stored component and half a quantum for their control.
// Subnormal sums themselves are exact multiples of the minimum quantum.
// This local representation check is not a transition-domain or value-error
// certificate. Non-overlapping rounding intervals still fail, as does any
// positive usage for exactly zero control.
func controlUsageMatches(control, row float64) (bool, float64) {
	if !mechFinite(control) || !mechFinite(row) || control < 0 || row < 0 {
		return false, 0
	}
	if control == 0 {
		return row == 0, 0
	}
	relative := row / control
	if mechFinite(relative) && math.Abs(relative-1) <= 1e-12 {
		return true, 0
	}
	minimumNormal := math.Float64frombits(0x0010000000000000)
	residual := row - control
	if control < minimumNormal && row < minimumNormal &&
		math.Abs(residual) <= 2*math.SmallestNonzeroFloat64 {
		return true, residual
	}
	return false, 0
}
