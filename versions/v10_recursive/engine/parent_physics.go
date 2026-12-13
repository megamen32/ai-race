package main

import (
	"fmt"
	"math"
)

// ParentFiscalTerms are current, senior terms of a passed parent proposal.
// Rates are fractions of each country's original B0, never new credit.
type ParentFiscalTerms struct {
	Mode         int     `json:"mode"`
	Grant        bool    `json:"grant"`
	Layers       int     `json:"layers"`
	Overhead     float64 `json:"overhead_rate"`
	Compensation float64 `json:"compensation_rate"`
	GrantFee     float64 `json:"grant_fee_rate"`
}

func parentFiscalTerms(m *PhysicalModel, mode int, grant bool, layers int) (ParentFiscalTerms, error) {
	t := ParentFiscalTerms{Mode: mode, Grant: grant, Layers: layers}
	if layers < 1 || mode < -1 || mode > 2 {
		return t, fmt.Errorf("invalid parent fiscal terms")
	}
	if mode < 0 {
		return t, nil
	}
	t.Overhead = m.Constants[16+mode] / float64(layers)
	if mode == 1 {
		t.Compensation = m.Constants[1] / float64(layers)
	}
	if grant {
		t.GrantFee = m.GrantCost / float64(layers)
	}
	return t, nil
}

// A world transfer is an unconditional current cash claim in a country's
// local approval game. If senior fee/debt caps make its amount vary across a
// local counterfactual, that dependence needs an additional recipient context.
// The planner records this explicit approximation diagnostic; strict public
// helpers reject it instead of silently treating the refund as constant.
type ParentValuationAudit struct {
	BaselineParentRefund float64 `json:"baseline_parent_refund"`
	MaxRefundDeviation   float64 `json:"max_refund_deviation"`
	Fund                 float64 `json:"fund"`
}

func (a ParentValuationAudit) RefundConstant() bool {
	return a.MaxRefundDeviation <= 1e-10*math.Max(1, a.Fund)
}

// ValuesUnderParent uses the same deterministic H-year technical continuation
// as Values. Parent terms are present in BOTH the locally paused baseline and
// every accepted branch. parentMode=-1 is the zero-parent-charge control.
func (m *PhysicalModel) ValuesUnderParent(w World, year, focal int, alignment, competence []float64, ownGrant bool, parentMode int, parentGrant bool, parentLayers int) (PhysicalValues, error) {
	return m.ValuesDeliveryUnderParent(w, year, focal, alignment, competence, ownGrant, parentMode, parentGrant, parentLayers, 1)
}

func (m *PhysicalModel) ValuesDeliveryUnderParent(w World, year, focal int, alignment, competence []float64, ownGrant bool, parentMode int, parentGrant bool, parentLayers int, delivery float64) (PhysicalValues, error) {
	v, audit, err := m.valuesUnderParentAudited(w, year, focal, alignment, competence, ownGrant, parentMode, parentGrant, parentLayers, delivery)
	if err == nil && !audit.RefundConstant() {
		err = fmt.Errorf("parent refund varies by %.9g across local counterfactuals; recipient-specific context required", audit.MaxRefundDeviation)
	}
	return v, err
}

// This Go reference helper deliberately uses the same public physical Step and
// Continuation operations as realization. A funding probe supplies productive
// flags, then a second step applies normal postdecision alignment. Probes and
// counterfactuals are independent copies of one frozen world, not transitions.
func (m *PhysicalModel) valuesUnderParentAudited(w World, year, focal int, alignment, competence []float64, ownGrant bool, parentMode int, parentGrant bool, parentLayers int, delivery float64) (PhysicalValues, ParentValuationAudit, error) {
	return m.valuesUnderParentContext(w, year, focal, alignment, competence, ownGrant, parentMode, parentGrant, parentLayers, delivery, 1)
}

// parentAlignment scales EVERY country's current delivery in this conditional
// world, while delivery additionally scales the focal child's implementation.
// Future course memory remains the explicitly declared technical continuation.
func (m *PhysicalModel) valuesUnderParentContext(w World, year, focal int, alignment, competence []float64, ownGrant bool, parentMode int, parentGrant bool, parentLayers int, delivery, parentAlignment float64) (PhysicalValues, ParentValuationAudit, error) {
	return m.valuesUnderParentContextCached(w, year, focal, alignment, competence, ownGrant, parentMode, parentGrant, parentLayers, delivery, parentAlignment, true, nil)
}

type parentContinuationStats struct{ Calls, Hits int }

type parentContinuationEntry struct {
	world     World
	alignment []float64
	cash      []float64
}

// Technical continuation always uses mode1. Its only dependence on a previous
// mode is the first year's (previous != 1) switching charge; after that first
// step all previous modes are1. Thus0 and2 are exactly equivalent here. Every
// stock and alignment coordinate must nevertheless be bitwise identical.
func parentContinuationEqual(a World, alignmentA []float64, b World, alignmentB []float64) bool {
	if len(a.Stocks) != len(b.Stocks) || len(a.Previous) != len(b.Previous) || len(alignmentA) != len(alignmentB) {
		return false
	}
	for j := range a.Stocks {
		for k := range a.Stocks[j] {
			if math.Float64bits(a.Stocks[j][k]) != math.Float64bits(b.Stocks[j][k]) {
				return false
			}
		}
	}
	for j, previous := range a.Previous {
		if (previous == 1) != (b.Previous[j] == 1) {
			return false
		}
	}
	for j, value := range alignmentA {
		if math.Float64bits(value) != math.Float64bits(alignmentB[j]) {
			return false
		}
	}
	return true
}

// The uncached switch is retained only as a deterministic test reference. The
// cache lives inside one valuation: year, horizon, skill and model are fixed.
// Current physical steps and payment audits are always executed in full.
func (m *PhysicalModel) valuesUnderParentContextCached(w World, year, focal int, alignment, competence []float64, ownGrant bool, parentMode int, parentGrant bool, parentLayers int, delivery, parentAlignment float64, useCache bool, stats *parentContinuationStats) (PhysicalValues, ParentValuationAudit, error) {
	var values PhysicalValues
	var audit ParentValuationAudit
	if err := m.check(w, year, m.Horizon); err != nil {
		return values, audit, err
	}
	if focal < 0 || focal >= m.N || m.Horizon < 1 || !physicalFinite(delivery) || delivery < 0 || delivery > 1 || !physicalFinite(parentAlignment) || parentAlignment < 0 || parentAlignment > 1 {
		return values, audit, fmt.Errorf("invalid focal parent valuation")
	}
	terms, err := parentFiscalTerms(m, parentMode, parentGrant, parentLayers)
	if err != nil {
		return values, audit, err
	}
	align, err := physicalVector(alignment, m.N, 1)
	if err != nil {
		return values, audit, err
	}
	skill, err := physicalVector(competence, m.N, 1)
	if err != nil {
		return values, audit, err
	}
	for j := 0; j < m.N; j++ {
		if align[j] < 0 || align[j] > 1 || skill[j] < 0 || skill[j] > 1 {
			return values, audit, fmt.Errorf("invalid parent valuation memory")
		}
	}
	cache := make([]parentContinuationEntry, 0, 2)
	continuation := func(next World, memory []float64, pausedOrFailed bool) ([]float64, error) {
		if useCache && pausedOrFailed {
			for _, entry := range cache {
				if parentContinuationEqual(next, memory, entry.world, entry.alignment) {
					if stats != nil {
						stats.Hits++
					}
					return entry.cash, nil
				}
			}
		}
		if stats != nil {
			stats.Calls++
		}
		cash, err := m.Continuation(next, year+1, m.Horizon-1, memory, skill)
		if err == nil && useCache && pausedOrFailed {
			cache = append(cache, parentContinuationEntry{next.Clone(), append([]float64(nil), memory...), cash})
		}
		return cash, err
	}
	base := PhysicalActions{Modes: make([]int, m.N), Accepted: make([]bool, m.N), Executed: make([]bool, m.N), Fees: make([]float64, m.N), Align: append([]float64(nil), align...), Skill: append([]float64(nil), skill...), PreFeeRate: make([]float64, m.N), PreOverheadRate: make([]float64, m.N), PreCompRate: make([]float64, m.N)}
	for j := 0; j < m.N; j++ {
		base.Modes[j] = 1
		base.Accepted[j] = true
		base.Executed[j] = true
		base.PreFeeRate[j] = terms.GrantFee
		base.PreOverheadRate[j] = terms.Overhead
		base.PreCompRate[j] = terms.Compensation
	}
	base.Modes[focal] = 3
	base.Accepted[focal] = false
	base.Executed[focal] = false
	stepWithMemory := func(a PhysicalActions, focalDelivery float64) (Step, []float64, error) {
		probe, e := m.Step(w, year, a)
		if e != nil {
			return Step{}, nil, e
		}
		normal := append([]float64(nil), align...)
		for j := range normal {
			if probe.Productive[j] {
				normal[j] = math.Min(1, normal[j]+m.RealignmentSpeed)
			}
		}
		a.Align = append([]float64(nil), normal...)
		for j := range a.Align {
			a.Align[j] *= parentAlignment
		}
		a.Align[focal] *= focalDelivery
		step, e := m.Step(w, year, a)
		return step, normal, e
	}
	pause, pauseMemory, err := stepWithMemory(base, 1)
	if err != nil {
		return values, audit, fmt.Errorf("parent-conditioned pause: %w", err)
	}
	future, err := continuation(pause.Next, pauseMemory, true)
	if err != nil {
		return values, audit, err
	}
	// Remove the country's original parent credit because the world coalition
	// reroutes that same money once. Any fixed recipient award cancels between
	// this country's local approve/reject counterfactuals and is not a subsidy.
	values.Baseline = pause.C[focal] - pause.PreTransfer[focal] + m.Discount*future[focal]
	values.Fund = pause.B0[focal]
	audit.Fund = values.Fund
	audit.BaselineParentRefund = pause.PreTransfer[focal]
	for mode := 0; mode < 3; mode++ {
		for branch := 0; branch < 2; branch++ {
			a := physicalActionsClone(base)
			a.Modes[focal] = mode
			a.Accepted[focal] = true
			a.Executed[focal] = branch == 1
			if ownGrant {
				a.Fees[focal] += m.GrantCost
			}
			d := 1.
			if branch == 1 {
				d = delivery
			}
			step, memory, e := stepWithMemory(a, d)
			if e != nil {
				return values, audit, fmt.Errorf("parent-conditioned mode%d branch%d: %w", mode, branch, e)
			}
			future, e = continuation(step.Next, memory, branch == 0)
			if e != nil {
				return values, audit, e
			}
			values.BranchPV[mode][branch] = step.C[focal] - step.PreTransfer[focal] + m.Discount*future[focal] - values.Baseline
			values.Transfer[mode][branch] = step.T[focal] - step.PreTransfer[focal]
			values.Productive[mode][branch] = step.Productive[focal]
			for j := 0; j < m.N; j++ {
				audit.MaxRefundDeviation = math.Max(audit.MaxRefundDeviation, math.Abs(step.PreTransfer[j]-pause.PreTransfer[j]))
			}
		}
	}
	return values, audit, nil
}
