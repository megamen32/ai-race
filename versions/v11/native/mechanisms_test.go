package main

import (
	"math"
	"reflect"
	"testing"
)

func mechClose(t *testing.T, a, b float64) {
	t.Helper()
	if math.Abs(a-b) > 1e-12 {
		t.Fatalf("%.17g != %.17g", a, b)
	}
}

func TestMechanismCompensationIsConfigurableAndAffordable(t *testing.T) {
	for _, cap := range []float64{0, .05, .1, .2} {
		got, e := CompensationPool(100, 12, cap)
		if e != nil {
			t.Fatal(e)
		}
		mechClose(t, got, math.Min(100*cap, 12))
	}
	if _, e := CompensationPool(100, -1, .1); e == nil {
		t.Fatal("negative funding accepted")
	}
}

func TestMechanismTransferLedgerHasPayersAndIsAtomic(t *testing.T) {
	source := map[uint64]float64{7: 10, 9: 5}
	got, e := ApplyMoneyTransfers(source, []MoneyTransfer{{7, 9, 4}})
	if e != nil {
		t.Fatal(e)
	}
	mechClose(t, got[7], 6)
	mechClose(t, got[9], 9)
	mechClose(t, source[7], 10)
	if _, e = ApplyMoneyTransfers(source, []MoneyTransfer{{7, 9, 11}}); e == nil {
		t.Fatal("unfunded compensation accepted")
	}
	mechClose(t, source[7], 10)
	if _, e = ApplyMoneyTransfers(source, []MoneyTransfer{{7, 99, 1}}); e == nil {
		t.Fatal("unregistered recipient creates an owner")
	}
}

func TestMechanismAutonomousAndCommonSlicesNeverOverlap(t *testing.T) {
	row := [3]float64{.1, .1, .1}
	own := [3]float64{0, 1, 0}
	common := [3]float64{1, 0, 0}
	got, e := AllocateDisjointSlices(row, .5, 1, 1, own, common)
	if e != nil {
		t.Fatal(e)
	}
	mechClose(t, got[0], .15)
	mechClose(t, got[1], .15)
	mechClose(t, got[2], 0)
	// At full autonomy the central action cannot overwrite the owned slice.
	got, e = AllocateDisjointSlices(row, 1, 1, 1, own, common)
	if e != nil {
		t.Fatal(e)
	}
	mechClose(t, got[1], .3)
	mechClose(t, got[0], 0)
	if row != [3]float64{.1, .1, .1} {
		t.Fatal("input ownership row mutated")
	}
}

func TestMechanismResistanceSplittingPreservesOwnerLoss(t *testing.T) {
	a := []ResistanceRecord{{Owner: 1, Control: .6, Entrenchment: .2, Direct: 4, Assets: 3, Programs: 2, Compensation: 1},
		{Owner: 2, Control: .4, Entrenchment: .1}}
	b := []ResistanceRecord{{Owner: 1, Control: .2, Entrenchment: .2, Direct: 4.0 / 3, Assets: 1, Programs: 2.0 / 3, Compensation: 1.0 / 3},
		{Owner: 1, Control: .4, Entrenchment: .2, Direct: 8.0 / 3, Assets: 2, Programs: 4.0 / 3, Compensation: 2.0 / 3}, a[1]}
	x, e := SabotageExecution(a, 100, 1, 2)
	if e != nil {
		t.Fatal(e)
	}
	y, e := SabotageExecution(b, 100, 1, 2)
	if e != nil {
		t.Fatal(e)
	}
	mechClose(t, x, y)
	mechClose(t, x, math.Exp(-2*1.2*8/100))
}

func TestMechanismLossNettingIsByOwnerNotAdministrativeRow(t *testing.T) {
	records := []ResistanceRecord{{Owner: 7, Control: .5, Direct: 10}, {Owner: 7, Control: .5, Compensation: 10}}
	x, e := SabotageExecution(records, 100, 1, 1)
	if e != nil {
		t.Fatal(e)
	}
	mechClose(t, x, 1)
	if _, e = SabotageExecution([]ResistanceRecord{{Owner: 9, Control: 0, Direct: 1}}, 100, 1, 1); e == nil {
		t.Fatal("positive loss without resource ownership accepted")
	}
}

func TestMechanismAssetRetirementIsOnePhysicalWriteDown(t *testing.T) {
	records := []SpecificAssetRecord{
		{Owner: 1, ByDirection: [3][3]float64{{6, 3, 1}, {2, 2, 2}, {2, 1, 2}}},
		{Owner: 2, ByDirection: [3][3]float64{{4, 1, 1}, {1, 1, 1}, {3, 2, 3}}},
	}
	stocks := [3]float64{18, 10, 10}
	next, kept, lost, e := RetireSpecificAssets(stocks, records, [3]float64{.5, 0, 0}, .5)
	if e != nil {
		t.Fatal(e)
	}
	for s := 0; s < 3; s++ {
		mechClose(t, next[s]+lost[s], stocks[s])
	}
	mechClose(t, lost[0], 2.5)
	mechClose(t, lost[1], 1)
	mechClose(t, lost[2], .5)
	mechClose(t, kept[0].ByDirection[0][0], 4.5)
	mechClose(t, records[0].ByDirection[0][0], 6)
}

func TestMechanismAssetSplitInvarianceAndPartitionError(t *testing.T) {
	a := []SpecificAssetRecord{{Owner: 4, ByDirection: [3][3]float64{{4, 2, 2}}}}
	b := []SpecificAssetRecord{{Owner: 4, ByDirection: [3][3]float64{{1, 0.5, 0.5}}}, {Owner: 4, ByDirection: [3][3]float64{{3, 1.5, 1.5}}}}
	x, _, lx, e := RetireSpecificAssets([3]float64{4, 2, 2}, a, [3]float64{.75, 0, 0}, .5)
	if e != nil {
		t.Fatal(e)
	}
	y, _, ly, e := RetireSpecificAssets([3]float64{4, 2, 2}, b, [3]float64{.75, 0, 0}, .5)
	if e != nil {
		t.Fatal(e)
	}
	if x != y || lx != ly {
		t.Fatal("record split changed physical losses")
	}
	if _, _, _, e = RetireSpecificAssets([3]float64{1, 2, 2}, a, [3]float64{.75, 0, 0}, .5); e == nil {
		t.Fatal("assets exceeding stock accepted")
	}
}

func TestMechanismTrustNeedsObservedComparison(t *testing.T) {
	x, e := UpdateObservedTrust(.4, .8, false, TrustUpdate{Eta: .3, Revision: .05, Mean: .5, Scale: .05})
	if e != nil {
		t.Fatal(e)
	}
	mechClose(t, x, .4)
	x, e = UpdateObservedTrust(.4, .1, true, TrustUpdate{Eta: .3, Mean: .5, Scale: .05})
	if e != nil {
		t.Fatal(e)
	}
	mechClose(t, x, .4+.3*.4*.6*math.Tanh(2))
	y, _ := UpdateObservedTrust(.4, .1, true, TrustUpdate{Eta: .3, Mean: .5, Scale: .05, Leader: true, Tenure: 8, TenureScale: 8})
	mechClose(t, y-.4, (x-.4)/2)
}

func TestMechanismPerfectOfficeDoesNotOverwritePerson(t *testing.T) {
	latent := .2
	mechClose(t, EffectiveOfficeTrust(latent, true, true), 1)
	mechClose(t, EffectiveOfficeTrust(latent, false, true), .2)
	mechClose(t, latent, .2)
	x, _ := UpdateObservedTrust(1, -10, true, TrustUpdate{Eta: .3, Mean: .5, Scale: .05})
	mechClose(t, x, 1)
}

func TestMechanismAddressedRNGHasStablePrefixAndNoBranchShift(t *testing.T) {
	a := RandomAddress{Namespace: "final", World: "c001", Path: 4, Country: 1, Actor: 7, Year: 10, Event: "veto", Index: 0}
	x := AddressedUniform(a)
	b := a
	b.Event = "purge"
	_ = AddressedUniform(b)
	mechClose(t, AddressedUniform(a), x)
	b = a
	b.Namespace = "planning"
	if AddressedUniform(b) == x {
		t.Fatal("planning and actual futures overlap")
	}
	b = a
	b.Actor = 9
	if AddressedUniform(b) == x {
		t.Fatal("immutable actor identity ignored")
	}
	if x <= 0 || x >= 1 {
		t.Fatal("uniform endpoints make log events invalid")
	}
}

func TestMechanismVetoIsAnEventAndUsesNetOwnerLoss(t *testing.T) {
	a := RandomAddress{Namespace: "test", World: "x", Event: "veto"}
	if BlockVeto(a, 0, 100) {
		t.Fatal("zero loss blocks")
	}
	if !BlockVeto(a, 100, 100) {
		t.Fatal("near-certain block vanished")
	}
	results := make(map[bool]int)
	for i := 0; i < 200; i++ {
		a.Path = uint64(i)
		results[BlockVeto(a, 1, 1)]++
	}
	if results[false] == 0 || results[true] == 0 {
		t.Fatal("event replaced by deterministic expected probability")
	}
}

func TestMechanismControlSelectionDoesNotCreateMoneyOrHolders(t *testing.T) {
	records := []ControlRecord{{Owner: 1, Control: .4, Return: .1}, {Owner: 2, Control: .6, Return: 0}}
	next, receipt, e := SelectControl(records, .3)
	if e != nil {
		t.Fatal(e)
	}
	mechClose(t, next[0].Control+next[1].Control, 1)
	if next[0].Control <= .4 || receipt.MassTransferred <= 0 {
		t.Fatal("observed-return selection absent")
	}
	same, _, e := SelectControl(records, 0)
	if e != nil || !reflect.DeepEqual(same, records) {
		t.Fatal("selection-off changes initial holders")
	}
	mechClose(t, records[0].Control, .4)
}
