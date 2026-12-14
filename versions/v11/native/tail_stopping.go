package main

import (
	"fmt"
	"math"
)

type TailStoppingReceipt struct {
	DecisionGlobalYear, GlobalStart                                     int
	Discount, AllowedAbsoluteError, BoundAtDecision, LogBoundAtDecision float64
	Scope                                                               string
}

// This only bounds the error of OMITTING the tail after GlobalStart. It is not
// a fitted terminal value, a replacement for policy foresight H, or permission
// to end utility at the report boundary. Bounds use the decision's global clock.
func (c TailCertificate) TailStoppingYear(now int, beta, coefficient, tolerance float64) (TailStoppingReceipt, error) {
	r := TailStoppingReceipt{DecisionGlobalYear: now, Discount: beta, AllowedAbsoluteError: tolerance, Scope: "conditional absolute truncation-error bound; not a continuation fit or numerical equilibrium gate"}
	if now < 0 || !econFinite(beta) || beta <= 0 || beta >= 1 || !econFinite(coefficient) || coefficient <= 0 || !econFinite(tolerance) || tolerance <= 0 {
		return r, fmt.Errorf("invalid certified tail stopping arguments")
	}
	logBeta := math.Log(beta)
	logBound := func(start int) (float64, error) {
		v, err := c.DiscountedTailBound(start, beta, coefficient)
		if err != nil {
			return 0, err
		}
		if !v.ProvenFinite || v.LogUpperBound == nil {
			return 0, fmt.Errorf("missing positive finite-tail certificate")
		}
		return *v.LogUpperBound - float64(now)*logBeta, nil
	}
	threshold := math.Log(tolerance)
	lo, hi := now, now+1
	if hi < 60 {
		hi = 60
	}
	for {
		v, err := logBound(hi)
		if err != nil {
			return r, err
		}
		if v <= threshold {
			break
		}
		lo = hi
		if hi > (int(^uint(0)>>1)-1)/2 {
			return r, fmt.Errorf("tail stopping year exceeds integer range")
		}
		hi = hi*2 + 1
	}
	for hi-lo > 1 {
		mid := lo + (hi-lo)/2
		v, err := logBound(mid)
		if err != nil {
			return r, err
		}
		if v <= threshold {
			hi = mid
		} else {
			lo = mid
		}
	}
	value, err := logBound(hi)
	if err != nil {
		return r, err
	}
	r.GlobalStart, r.LogBoundAtDecision, r.BoundAtDecision = hi, value, math.Exp(value)
	return r, nil
}
