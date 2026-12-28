package main

import "math"

// Isolated comparison switch: -ldflags '-X main.optimizationDeliveryMemo=off'.
// All eager power forecasts and their error checks remain exactly as frozen.
var optimizationDeliveryMemo = "on"

type physicalDeliveryKey struct {
	alignment, skill, delivery uint64
	grant                      bool
}

type physicalDeliveryResult struct {
	values PhysicalValues
	audit  ParentValuationAudit
}

type physicalDeliveryCompute func(alignment, skill float64, grant bool, delivery float64) (PhysicalValues, ParentValuationAudit, error)

// One memo belongs to ONE fixed world, year, model, focal country, other-country
// alignment/competence vector and (when applicable) parent fiscal plan. Each
// varied focal coordinate is keyed by its complete IEEE754 representation.
// Node identity/control/wealth/bonus are intentionally not cached: they do not
// enter this physical call, and nodeTreeInput/NodeUtilities still evaluate them.
// Cached country PhysicalValues have nil actor-PV slices and are read-only.
type physicalDeliveryMemo struct {
	enabled     bool
	compute     physicalDeliveryCompute
	entries     map[physicalDeliveryKey]physicalDeliveryResult
	Calls, Hits int
}

func newPhysicalDeliveryMemo(enabled bool, compute physicalDeliveryCompute) *physicalDeliveryMemo {
	return &physicalDeliveryMemo{enabled: enabled, compute: compute, entries: make(map[physicalDeliveryKey]physicalDeliveryResult)}
}

func deliveryKey(alignment, skill float64, grant bool, delivery float64) physicalDeliveryKey {
	return physicalDeliveryKey{math.Float64bits(alignment), math.Float64bits(skill), math.Float64bits(delivery), grant}
}

func (memo *physicalDeliveryMemo) Seed(alignment, skill float64, grant bool, delivery float64, v PhysicalValues, a ParentValuationAudit) {
	if memo.enabled {
		memo.entries[deliveryKey(alignment, skill, grant, delivery)] = physicalDeliveryResult{v, a}
	}
}

func (memo *physicalDeliveryMemo) Value(alignment, skill float64, grant bool, delivery float64) (PhysicalValues, ParentValuationAudit, error) {
	key := deliveryKey(alignment, skill, grant, delivery)
	if memo.enabled {
		if found, ok := memo.entries[key]; ok {
			memo.Hits++
			return found.values, found.audit, nil
		}
	}
	memo.Calls++
	v, a, err := memo.compute(alignment, skill, grant, delivery)
	// Errors retain their original timing and are never converted into values.
	if err == nil {
		memo.Seed(alignment, skill, grant, delivery, v, a)
	}
	return v, a, err
}

func independentDeliveryMemo(m *PhysicalModel, w World, year, focal int, alignment, competence []float64, enabled bool) *physicalDeliveryMemo {
	frozen := w.Clone()
	baseAlign := append([]float64(nil), alignment...)
	baseSkill := append([]float64(nil), competence...)
	return newPhysicalDeliveryMemo(enabled, func(a, s float64, grant bool, delivery float64) (PhysicalValues, ParentValuationAudit, error) {
		aa := append([]float64(nil), baseAlign...)
		ss := append([]float64(nil), baseSkill...)
		aa[focal], ss[focal] = a, s
		v, err := m.ValuesDelivery(frozen, year, focal, aa, ss, grant, delivery)
		return v, ParentValuationAudit{}, err
	})
}

func parentDeliveryMemo(m *PhysicalModel, w World, year, focal int, alignment, competence []float64, parentMode int, parentGrant bool, parentLayers int, parentAlignment float64, enabled bool) *physicalDeliveryMemo {
	frozen := w.Clone()
	baseAlign := append([]float64(nil), alignment...)
	baseSkill := append([]float64(nil), competence...)
	return newPhysicalDeliveryMemo(enabled, func(a, s float64, grant bool, delivery float64) (PhysicalValues, ParentValuationAudit, error) {
		aa := append([]float64(nil), baseAlign...)
		ss := append([]float64(nil), baseSkill...)
		aa[focal], ss[focal] = a, s
		return m.valuesUnderParentContext(frozen, year, focal, aa, ss, grant, parentMode, parentGrant, parentLayers, delivery, parentAlignment)
	})
}
