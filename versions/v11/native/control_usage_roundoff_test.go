package main

import (
	"math"
	"reflect"
	"testing"
)

func TestControlUsageSubnormalReportedFailure(t *testing.T) {
	control := 1.6328243613879917e-316
	allocation := [3]float64{1.0056106e-316, 3.013608e-317, 3.2585294e-317}
	row := sumDirection(allocation)
	ok, residual := controlUsageMatches(control, row)
	if !ok || residual != -math.SmallestNonzeroFloat64 {
		t.Fatalf("valid one-quantum representation gap rejected: %g %g %t", row, residual, ok)
	}
}

func TestControlUsageRejectsSubstantiveAndZeroControlErrors(t *testing.T) {
	q := math.SmallestNonzeroFloat64
	cases := [][2]float64{
		{1e-100, 1e-100 * (1 - 3e-8)},
		{100 * q, 97 * q}, {100 * q, 103 * q},
		{0, q}, {q, -q}, {-q, 0},
		{math.Inf(1), 1}, {1, math.NaN()},
	}
	for _, c := range cases {
		if ok, _ := controlUsageMatches(c[0], c[1]); ok {
			t.Fatalf("invalid ownership row accepted: %v", c)
		}
	}
}

func TestControlUsagePreservesOrdinaryTolerance(t *testing.T) {
	cases := [][2]float64{{0, 0}, {.5, .5}, {1e-100, 1e-100 * (1 + 5e-13)},
		{1e-300, 1e-300 * (1 - 5e-13)}}
	for _, c := range cases {
		if ok, residual := controlUsageMatches(c[0], c[1]); !ok || residual != 0 {
			t.Fatalf("ordinary representation changed: %v %t %g", c, ok, residual)
		}
	}
}

func TestControlUsageSubnormalAuditDoesNotChangeStoredState(t *testing.T) {
	control := 1.6328243613879917e-316
	p := dynamicsOwnershipFixture(t, []float64{control, 1, 0, 0})
	p.Holders[0].Allocation = [3]float64{1.0056106e-316, 3.013608e-317, 3.2585294e-317}
	receipt := ControlSelectionReceipt{Old: map[uint64]float64{}, New: map[uint64]float64{}}
	for _, h := range p.Holders {
		receipt.Old[h.ID], receipt.New[h.ID] = h.Control, h.Control
	}
	after, audit, err := ApplyControlReceiptAudited(p, receipt)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(p, after) {
		t.Fatal("representation acceptance changed an economic state")
	}
	if len(audit.UsageSubnormalResiduals) != 2 {
		t.Fatalf("source and target representation receipts missing: %+v", audit)
	}
	for _, residual := range audit.UsageSubnormalResiduals {
		if residual.Owner != p.Holders[0].ID || residual.Residual != -math.SmallestNonzeroFloat64 {
			t.Fatalf("incorrect representation receipt: %+v", residual)
		}
	}
}

func TestControlUsageRoundingCloneIsIndependent(t *testing.T) {
	original := SimulationState{}
	original.LastControlTransfers[0].UsageSubnormalResiduals = []ControlUsageRounding{{Owner: 1, Stage: "source", Residual: math.SmallestNonzeroFloat64}}
	cloned := original.Clone()
	cloned.LastControlTransfers[0].UsageSubnormalResiduals[0].Owner = 2
	if original.LastControlTransfers[0].UsageSubnormalResiduals[0].Owner != 1 {
		t.Fatal("cloned numerical receipt aliases the source state")
	}
}

func TestSubnormalPublicNoMoveDirectionIsNormalized(t *testing.T) {
	control := 1.6328243613879917e-316
	p := dynamicsOwnershipFixture(t, []float64{control, 1, 0, 0})
	p.Holders[0].Allocation = [3]float64{1.0056106e-316, 3.013608e-317, 3.2585294e-317}
	before := p.Clone()
	target := investmentDecisionPublicTarget(p, 0)
	if !stateSimplex(target, 1) {
		t.Fatalf("invalid public direction: %v", target)
	}
	row := sumDirection(p.Holders[0].Allocation)
	for d := 0; d < 3; d++ {
		if target[d] != p.Holders[0].Allocation[d]/row {
			t.Fatal("direction does not describe the public allocation")
		}
	}
	action := DefaultInvestmentAction(p)
	if action.OwnTargets[0] != target || action.OwnMove[0] != 0 {
		t.Fatal("default no-move placeholder differs")
	}
	if !reflect.DeepEqual(p, before) {
		t.Fatal("direction construction altered economic state")
	}
}

func TestSubnormalPublicDirectionDoesNotRepairSubstantiveMismatch(t *testing.T) {
	q := math.SmallestNonzeroFloat64
	p := dynamicsOwnershipFixture(t, []float64{100 * q, 1, 0, 0})
	p.Holders[0].Allocation = [3]float64{97 * q, 0, 0}
	if stateSimplex(investmentDecisionPublicTarget(p, 0), 1) {
		t.Fatal("substantive mismatch was hidden by direction normalization")
	}
}

func TestSubnormalEmptyPublicNoMoveDirectionUsesPublicFallback(t *testing.T) {
	p := dynamicsOwnershipFixture(t, []float64{math.SmallestNonzeroFloat64, 1, 0, 0})
	p.Holders[0].Allocation = [3]float64{}
	if investmentDecisionPublicTarget(p, 0) != p.Oracle {
		t.Fatal("empty public direction did not use the existing zero-resource fallback")
	}
}
