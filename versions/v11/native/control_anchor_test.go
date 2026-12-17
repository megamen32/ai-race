package main

import (
	"math"
	"reflect"
	"testing"
)

func donorAnchorFailureFixture(t *testing.T) (PoliticalCountry, ControlSelectionReceipt) {
	old := []float64{5.035383307304809e-16, 5.8044358589863935e-12, 0.011401954584967004, 0.98859804540922758, 0}
	next := []float64{1.321911089305383e-19, 1.0133786308564655e-22, 0.9999999999999996, 7.0904588232955683e-45, 0}
	p := dynamicsOwnershipFixture(t, old)
	r := ControlSelectionReceipt{Old: map[uint64]float64{}, New: map[uint64]float64{}}
	for i, h := range p.Holders {
		r.Old[h.ID] = h.Control
		r.New[h.ID] = next[i]
	}
	return p, r
}

func TestReanchorPreservesEveryTargetAndAvoidsDonorOverdraw(t *testing.T) {
	p, r := donorAnchorFailureFixture(t)
	before := p.Clone()
	anchor, flows := reanchorControlTransfer(p, r)
	if anchor != 2 {
		t.Fatalf("unexpected balancing owner %d", anchor)
	}
	for i, f := range flows {
		if f < -p.Holders[i].Control {
			t.Fatalf("owner %d overdrawn", i)
		}
	}
	if !reflect.DeepEqual(p, before) {
		t.Fatal("flow calculation mutated the source")
	}
	after, audit, err := ApplyControlReceiptAudited(p, r)
	if err != nil {
		t.Fatal(err)
	}
	if audit.ReassignedFromOwner != p.Holders[3].ID || audit.AnchorOwner != p.Holders[2].ID {
		t.Fatalf("missing changed balancing-row receipt: %+v", audit)
	}
	for _, h := range after.Holders {
		if math.Float64bits(h.Control) != math.Float64bits(r.New[h.ID]) {
			t.Fatal("target ownership was clipped or changed")
		}
	}
	dynamicsAssertOwnedScale(t, after)
}

func TestOrdinaryControlTransferRetainsItsOriginalAnchor(t *testing.T) {
	p := dynamicsOwnershipFixture(t, []float64{.5, .25, .125, .125, 0})
	r := ControlSelectionReceipt{Old: map[uint64]float64{}, New: map[uint64]float64{}}
	next := []float64{.25, .25, .375, .125, 0}
	for i, h := range p.Holders {
		r.Old[h.ID] = h.Control
		r.New[h.ID] = next[i]
	}
	_, audit, err := ApplyControlReceiptAudited(p, r)
	if err != nil {
		t.Fatal(err)
	}
	if audit.ReassignedFromOwner != 0 || audit.AnchorOwner != p.Holders[0].ID {
		t.Fatal("ordinary balancing changed")
	}
}

func TestReanchorDoesNotAuthorizeSubstantiveMassCreation(t *testing.T) {
	p, r := donorAnchorFailureFixture(t)
	r.New[p.Holders[2].ID] = .99
	if _, _, err := ApplyControlReceiptAudited(p, r); err == nil {
		t.Fatal("a substantive total-control discrepancy was hidden")
	}
}
