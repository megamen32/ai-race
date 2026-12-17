package main

import (
	"math"
	"reflect"
	"testing"
)

// The original failing Q5 draw: no economic floor, unchanged owner/person IDs.
func TestControlUnderflowRetainsTheIncumbent(t *testing.T) {
	shares := []float64{.9965010523017789, .000649444380458725, .0003030052221259433, .002546498095635961, 0}
	returns := []float64{-6368.606107778124, -12411.287350614039, 1.0766889062600038, -3152.7179187116185, 0}
	p := dynamicsOwnershipFixture(t, shares)
	records := make([]ControlRecord, len(shares))
	for i, h := range p.Holders {
		records[i] = ControlRecord{h.ID, h.Control, returns[i]}
	}
	_, receipt, err := SelectControl(records, .3)
	if err != nil {
		t.Fatal(err)
	}
	after, _, err := ApplyControlReceiptAudited(p, receipt)
	if err != nil {
		t.Fatalf("positive mathematical share became an absent incumbent: %v", err)
	}
	if after.Leader != p.Leader || after.Holders[0].Person != p.Holders[0].Person {
		t.Fatal("numerical repair changed the leader")
	}
	if math.Float64bits(after.Holders[0].Control) != 0 {
		t.Fatal("a representable control floor was injected")
	}
}

func TestExtendedSelectionCanRegainControlWithoutAFloor(t *testing.T) {
	before := dynamicsOwnershipFixture(t, []float64{.25, .25, .25, .25, 0})
	returns := []float64{-6000, 0, 0, 0, 0}
	receipt, err := selectHolderControl(before, returns, .3)
	if err != nil {
		t.Fatal(err)
	}
	after, _, err := ApplyControlReceiptAudited(before, receipt)
	if err != nil {
		t.Fatal(err)
	}
	if after.Holders[0].Control != 0 || !holderHasControl(after.Holders[0]) {
		t.Fatal("tiny positive ownership replaced by zero or a floor")
	}
	returns[0] = 6000
	receipt, err = selectHolderControl(after, returns, .3)
	if err != nil {
		t.Fatal(err)
	}
	recovered, _, err := ApplyControlReceiptAudited(after, receipt)
	if err != nil {
		t.Fatal(err)
	}
	for i, h := range recovered.Holders {
		if math.Abs(h.Control-before.Holders[i].Control) > 2e-12 {
			t.Fatalf("owner %d failed reciprocal recovery: %.17g", i, h.Control)
		}
	}
	clone := after.Clone()
	clone.Holders[0].Extended.Control = Extended{}
	if !holderHasControl(after.Holders[0]) {
		t.Fatal("clone aliases an extended owner")
	}
	if err = clone.Validate(); err == nil {
		t.Fatal("structurally zero incumbent was accepted")
	}
}
func TestExtendedInvestmentsRetainReturnsAndPhysicalAccounting(t *testing.T) {
	state, model, actions, address := executionFixture(t)
	returns := make([]float64, len(state.Countries[0].Holders))
	returns[0] = -6000
	receipt, err := selectHolderControl(state.Countries[0], returns, .3)
	if err != nil {
		t.Fatal(err)
	}
	p, _, err := ApplyControlReceiptAudited(state.Countries[0], receipt)
	if err != nil {
		t.Fatal(err)
	}
	state.Countries[0] = p
	actions[0] = DefaultInvestmentAction(p)
	before := state.Clone()
	result, err := ExecuteInvestments(state, actions, &model, address)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(before, state) {
		t.Fatal("extended execution mutated the source")
	}
	own := result.Countries[0]
	if !own.ExtendedInvested[0].Positive() || own.Invested[0] != 0 || own.Returns[0] == 0 {
		t.Fatal("tiny financed experiment or its return disappeared")
	}
	if math.Abs(own.Returns[0]-own.Returns[1]) > 2e-10*math.Max(1, math.Abs(own.Returns[1])) {
		t.Fatalf("identical per-resource projects have different returns: %v", own.Returns)
	}
	if err = result.Next.Countries[0].ValidateAgainstPhysical([3]float64{result.Next.Economy.Stocks[0][EconK], result.Next.Economy.Stocks[0][EconH], result.Next.Economy.Stocks[0][EconE]}); err != nil {
		t.Fatal(err)
	}
}
func TestExtendedForceAndLearningDoNotLoseTinyParticipants(t *testing.T) {
	a, b := Extended{.75, -2700}, Extended{.5, -2700}
	probability, err := powerContestExtended(a, b, 2)
	if err != nil || math.Abs(probability-9./13) > 1e-14 {
		t.Fatalf("tiny force ratio: %g %v", probability, err)
	}
	address := RandomAddress{Namespace: "extended-test", World: "synthetic", Event: "learning"}
	returns, invested, wide, follow := []float64{2, 1}, []float64{0, 0}, []Extended{a, b}, []bool{true, false}
	reports, adv, available, err := ObservedExtendedReturnReports(returns, invested, wide, follow, 0, 0, .2, address)
	if err != nil || !available || reports[0] != 2 {
		t.Fatalf("tiny public experiment lost: %v %v", available, err)
	}
	likelihood, err := ObservedExtendedReturnLogLikelihood(returns, invested, wide, follow, 0, 0, .2, reports, adv, available)
	if err != nil || !stateFinite(likelihood) {
		t.Fatalf("generated report not in likelihood support: %v", err)
	}
}
func TestExtendedConcentrationPreservesStrictWidthBoundary(t *testing.T) {
	a, b := Extended{.5, -2700}, Extended{math.Nextafter(.5, 1), -2700}
	owners := []ControlOwnerShare{{OwnerID: "1", PersonID: "1", Political: true, ExtendedControl: &a}, {OwnerID: "2", PersonID: "2", Political: true, ExtendedControl: &b}}
	result, err := controlConcentration(owners, true)
	if err != nil {
		t.Fatal(err)
	}
	if result.PositiveHolders != 2 || result.EffectiveWidth != 2 || !result.BelowTwo {
		t.Fatalf("strict extended boundary rounded away: %+v", result)
	}
}

func TestExtendedBalancingNeverGivesRoundoffToTinyRecipient(t *testing.T) {
	p := dynamicsOwnershipFixture(t, []float64{.5, .25, .125, .125, 0})
	tiny := Extended{.75, -2700}
	targets := []Extended{extended(.5), extended(.5), tiny, Extended{}, Extended{}}
	for i, h := range p.Holders {
		x := holderOwnership(h)
		if x.Control.Positive() {
			factor := targets[i].Div(x.Control)
			for d := 0; d < 3; d++ {
				x.Allocation[d] = x.Allocation[d].Mul(factor)
				for k := 0; k < 3; k++ {
					x.Assets[d][k] = x.Assets[d][k].Mul(factor)
				}
			}
		}
		x.Control = targets[i]
		p.Holders[i] = withOwnership(h, x)
	}
	receipt := ControlSelectionReceipt{Old: map[uint64]float64{}, New: map[uint64]float64{}, ExtendedOld: map[uint64]Extended{}, ExtendedNew: map[uint64]Extended{}}
	for i, h := range p.Holders {
		next := holderControl(h)
		if i == 1 {
			next = extended(math.Nextafter(.5, 0))
		}
		if i == 2 {
			next = tiny.Scale(1.1)
		}
		receipt.Old[h.ID] = h.Control
		receipt.New[h.ID] = next.Float64()
		receipt.ExtendedOld[h.ID] = holderControl(h)
		receipt.ExtendedNew[h.ID] = next
	}
	after, _, err := ApplyControlReceiptAudited(p, receipt)
	if err != nil {
		t.Fatal(err)
	}
	for _, h := range after.Holders {
		if err := extendedValidateHolder(h); err != nil {
			t.Fatal(err)
		}
	}
	if after.Holders[2].Allocation != ([3]float64{}) {
		t.Fatal("large-owner rounding became tiny-owner resources")
	}
}

func TestExtendedPowerTransferPreservesMinoritiesAtTheSimplexBoundary(t *testing.T) {
	s, _, _ := powerTestFixture(t, 4, .25)
	p := s.Countries[0]
	for i, share := range []float64{1, 3 * math.Ldexp(1, -53), 1e-96, 1e-200, 0} {
		p.Holders[i].Control = share
		p.Holders[i].Allocation = [3]float64{share / 3, share / 3, share / 3}
		p.Holders[i] = withOwnership(p.Holders[i], holderOwnership(p.Holders[i]))
	}
	tiny := holderOwnership(p.Holders[3])
	tiny.Control = Extended{.5, -2700}
	for d := 0; d < 3; d++ {
		tiny.Allocation[d] = tiny.Control.Scale(1. / 3)
	}
	p.Holders[3] = withOwnership(p.Holders[3], tiny)
	if err := p.Validate(); err != nil {
		t.Fatal(err)
	}
	beforeTiny := holderControl(p.Holders[3])
	correction, err := powerTransfer(&p, 1, 0, .5)
	if err != nil || correction >= 0 || p.Holders[0].Control > 1 {
		t.Fatalf("extended boundary: correction=%g err=%v", correction, err)
	}
	if p.Holders[1].Control != 1.5*math.Ldexp(1, -53) ||
		p.Holders[2].Control != 1e-96 || holderControl(p.Holders[3]) != beforeTiny {
		t.Fatal("extended transfer changed a minority or injected a floor")
	}
	if err := p.Validate(); err != nil {
		t.Fatal(err)
	}
}
func TestExtendedPowerTransferRejectsSubstantiveExcessMass(t *testing.T) {
	s, _, _ := powerTestFixture(t, 4, .25)
	p := s.Countries[0]
	p.Holders[0].Control, p.Holders[1].Control = 1, .1
	for i, h := range p.Holders {
		p.Holders[i] = withOwnership(h, holderOwnership(h))
	}
	if _, err := powerTransfer(&p, 1, 0, .5); err == nil {
		t.Fatal("extended transfer hid excess control as roundoff")
	}
}
