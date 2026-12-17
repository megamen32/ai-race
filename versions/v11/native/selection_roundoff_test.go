package main

import (
	"math"
	"testing"
)

func TestSelectionBoundaryPreservesEveryMinorityShare(t *testing.T) {
	p := dynamicsOwnershipFixture(t, []float64{7.07139481431425e-23, 1, 2.2291897617659486e-20, 1.2476749262358758e-15, 0})
	r := ControlSelectionReceipt{Old: map[uint64]float64{}, New: map[uint64]float64{}}
	targets := []float64{6.862395102202078e-23, math.Nextafter(1, 2), 2.1748198989811154e-20, 1.2519258249101913e-15, 0}
	ids := make([]uint64, len(p.Holders))
	total := 0.
	for i, h := range p.Holders {
		ids[i] = h.ID
		r.Old[h.ID] = h.Control
		r.New[h.ID] = targets[i]
		total += h.Control
	}
	if err := reconcileControlSelectionBoundary(&r, ids, total); err != nil {
		t.Fatal(err)
	}
	if r.BoundaryOwner != p.Holders[1].ID || r.BoundaryCorrection >= 0 || !mechFraction(r.New[p.Holders[1].ID]) {
		t.Fatal("missing bounded dominant-owner reconciliation")
	}
	for i, h := range p.Holders {
		if i != 1 && math.Float64bits(r.New[h.ID]) != math.Float64bits(targets[i]) {
			t.Fatal("minority ownership was altered")
		}
	}
	after, audit, err := ApplyControlReceiptAudited(p, r)
	if err != nil {
		t.Fatal(err)
	}
	dynamicsAssertOwnedScale(t, after)
	if audit.SelectionBoundaryOwner != r.BoundaryOwner || audit.SelectionBoundaryCorrection != r.BoundaryCorrection {
		t.Fatal("selection boundary receipt was lost")
	}
}

func TestSelectionNearlyUnitMassSurvivesConcentratedReturn(t *testing.T) {
	p := dynamicsOwnershipFixture(t, []float64{math.Nextafter(1, 0), 2.5e-16, 1e-100, 0})
	records := make([]ControlRecord, len(p.Holders))
	for i, h := range p.Holders {
		records[i] = ControlRecord{Owner: h.ID, Control: h.Control}
		if i == 0 {
			records[i].Return = 1000
		}
	}
	_, r, err := SelectControl(records, .3)
	if err != nil {
		t.Fatal(err)
	}
	if r.BoundaryCorrection == 0 || r.New[p.Holders[1].ID] <= 0 || r.New[p.Holders[2].ID] <= 0 {
		t.Fatal("selection erased minority control or did not record its boundary correction")
	}
	after, _, err := ApplyControlReceiptAudited(p, r)
	if err != nil {
		t.Fatal(err)
	}
	dynamicsAssertOwnedScale(t, after)
}

func TestSelectionBoundaryRejectsSubstantiveExcess(t *testing.T) {
	r := ControlSelectionReceipt{Old: map[uint64]float64{1: 1, 2: 0}, New: map[uint64]float64{1: 1 + 5e-13, 2: 0}}
	if err := reconcileControlSelectionBoundary(&r, []uint64{1, 2}, 1); err == nil {
		t.Fatal("substantive control excess was treated as roundoff")
	}
}

func TestSelectionOffRetainsBoundaryInputExactly(t *testing.T) {
	records := []ControlRecord{{Owner: 1, Control: 1, Return: 1000}, {Owner: 2, Control: 2.5e-16, Return: 0}}
	out, r, err := SelectControl(records, 0)
	if err != nil {
		t.Fatal(err)
	}
	if r.BoundaryCorrection != 0 || r.MassTransferred != 0 {
		t.Fatal("disabled selection changed control")
	}
	for i := range records {
		if math.Float64bits(out[i].Control) != math.Float64bits(records[i].Control) {
			t.Fatal("disabled selection changed a stored share")
		}
	}
}
