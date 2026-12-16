package main

import (
	"math"
	"math/big"
	"reflect"
	"testing"
)

func TestDynamicsNoObservedExperimentMeansNoLearningSignal(t *testing.T) {
	r := []float64{1, 2, 3}
	w := []float64{0, 0, 0}
	f := []bool{true, false, false}
	_, _, ok, e := ObservedReturnReports(r, w, f, 0, .1, .1, RandomAddress{Namespace: "test"})
	if e != nil || ok {
		t.Fatalf("no experiment cannot identify a return advantage: %v %v", ok, e)
	}
}

func TestDynamicsTrueOwnReturnAndNoiselessContrast(t *testing.T) {
	r := []float64{1, .5, .5}
	w := []float64{2, 1, 1}
	f := []bool{true, false, false}
	reports, adv, ok, e := ObservedReturnReports(r, w, f, 0, 0, 0, RandomAddress{})
	if e != nil || !ok || adv != .5 || !reflect.DeepEqual(reports, r) {
		t.Fatalf("bad observed contrast: %v %g %v", reports, adv, e)
	}
	reports, adv, ok, e = ObservedReturnReports(r, w, f, 0, .1, 0, RandomAddress{})
	if e != nil || !ok || math.Abs(adv-.6) > 1e-12 || reports[0] != r[0] {
		t.Fatal("bias must move observed comparison without falsifying one's own known return")
	}
}

func TestDynamicsSignalNoiseScaleDoesNotDependOnNumberOfRecords(t *testing.T) {
	a := RandomAddress{Namespace: "signal"}
	n := 2000
	sum, sum2 := 0., 0.
	for k := 0; k < n; k++ {
		a.Path = uint64(k)
		_, adv, ok, e := ObservedReturnReports([]float64{1, 0, 0}, []float64{1, .5, .5}, []bool{true, false, false}, 0, 0, .1, a)
		if e != nil || !ok {
			t.Fatal(e)
		}
		x := adv - 1
		sum += x
		sum2 += x * x
	}
	variance := sum2/float64(n) - math.Pow(sum/float64(n), 2)
	if math.Abs(variance-.01) > .0015 {
		t.Fatalf("declared contrast noise scale changed: %g", variance)
	}
}

func TestDynamicsControlTransfersKeepDirectionStocksAndIdentities(t *testing.T) {
	p, e := InitializePoliticalCountry(2, .25, 0, map[string]float64{"trust_mean": .5, "trust_concentration": 2, "loyalty_trust_correlation": 0}, RandomAddress{Namespace: "test/dynamics", World: "test-world"}, [3]float64{100, 10, 5})
	if e != nil {
		t.Fatal(e)
	}
	before := p.Clone()
	records := []ControlRecord{{Owner: p.Holders[0].ID, Control: .25, Return: 1}, {Owner: p.Holders[1].ID, Control: .75, Return: 0}, {Owner: p.Holders[2].ID, Control: 0, Return: 0}}
	_, receipt, e := SelectControl(records, .3)
	if e != nil {
		t.Fatal(e)
	}
	after, e := ApplyControlReceipt(p, receipt)
	if e != nil {
		t.Fatal(e)
	}
	for d := 0; d < 3; d++ {
		for k := 0; k < 3; k++ {
			x, y := 0., 0.
			for i := range p.Holders {
				x += before.Holders[i].Assets[d][k]
				y += after.Holders[i].Assets[d][k]
			}
			if math.Abs(x-y) > 1e-12 {
				t.Fatal("ownership transfer destroyed physical assets")
			}
		}
	}
	for i, h := range after.Holders {
		if h.ID != before.Holders[i].ID || h.Person != before.Holders[i].Person {
			t.Fatal("control selection creates voters or replaces people")
		}
		if math.Abs(sumDirection(h.Allocation)-h.Control) > 1e-12 {
			t.Fatal("usage row does not match new ownership")
		}
	}
}

func TestDynamicsFlatteryNeverBecomesTruthIndependentTrustBonus(t *testing.T) {
	a := FlatteryBias(.5, 0, .2, 1, 1, true)
	b := FlatteryBias(.5, 0, .2, 1, 1, false)
	if a <= 0 || b != -a {
		t.Fatal("flattery must favor the incumbent's believed course, not always the oracle")
	}
	if FlatteryBias(0, 1, .2, 1, 1, false) != 0 {
		t.Fatal("transparency should remove flattery rather than create reverse flattery")
	}
}

func TestDynamicsNoComparatorDoesNotRevealOtherPrivateReturns(t *testing.T) {
	reports, _, ok, err := ObservedReturnReports([]float64{1, 12345}, []float64{1, 1}, []bool{true, true}, 0, 0, .1, RandomAddress{Namespace: "test/no-comparator"})
	if err != nil || ok || reports[0] != 1 || reports[1] != 0 {
		t.Fatalf("unidentified contrast leaked an exact private return: %v %v %v", reports, ok, err)
	}
}

func TestDynamicsReplacementDoesNotLearnPredecessorsPrivateExperience(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	m.Parameters["imitation_eta"] = .3
	m.Parameters["revision_nu"] = 0
	m.Parameters["learning_scale"] = .05
	m.Parameters["learning_tenure_scale"] = 8
	m.Parameters["signal_noise_ratio"] = 0
	inv, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	for c := 0; c < 3; c++ {
		for i := range inv.Countries[c].AutonomousInvested {
			if !s.Countries[c].Holders[i].Political {
				continue
			}
			inv.Countries[c].AutonomousInvested[i] = 1
			inv.Countries[c].Followers[i] = i%2 == 0
			if inv.Countries[c].Followers[i] {
				inv.Countries[c].AutonomousReturns[i] = 1
			}
		}
	}
	after := inv.Next.Clone()
	after.Countries[0].Holders[1].Person += 1000000
	after.Countries[0].Holders[1].Trust = .2
	result, err := FinalizeSimulationMemories(s, after, inv, &m, address, [3]int{1, 0, 0})
	if err != nil {
		t.Fatal(err)
	}
	if result.Countries[0].Holders[1].Trust != .2 {
		t.Fatal("new head inherited a learning update from predecessor's current-year experiment")
	}
	if _, err = ProjectSimulation(result, 0, 1, "boundary"); err == nil {
		t.Fatal("new head received the predecessor's prepared private packet")
	}
	prepared, err := PrepareSimulationYear(result, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = ProjectSimulation(prepared, 0, 1, "rights"); err != nil {
		t.Fatalf("freshly prepared successor observation was not identity-bound: %v", err)
	}
}

func TestDynamicsReplacementObservesPredecessorThroughNoisyChannel(t *testing.T) {
	a := RandomAddress{Namespace: "test/new-observer", World: "test", Path: 3, Year: 1}
	reports, _, ok, err := ObservedReturnReports([]float64{1, 0}, []float64{1, 1}, []bool{true, false}, -1, 0, .1, a)
	if err != nil || !ok {
		t.Fatalf("observer with no personal old experiment rejected: %v", err)
	}
	if reports[0] == 1 || reports[1] == 0 {
		t.Fatal("replacement received an exact predecessor return instead of a noisy observation")
	}
}

func dynamicsOwnershipFixture(t *testing.T, controls []float64) PoliticalCountry {
	t.Helper()
	p, err := InitializePoliticalCountry(len(controls)-1, .25, 0, map[string]float64{"trust_mean": .5, "trust_concentration": 2, "loyalty_trust_correlation": 0}, RandomAddress{Namespace: "test/control-rounding", World: "test-world"}, [3]float64{90, 12, 6})
	if err != nil {
		t.Fatal(err)
	}
	for i, c := range controls {
		p.Holders[i].Control = c
		for d := 0; d < 3; d++ {
			p.Holders[i].Allocation[d] = c / 3
			for k, stock := range [3]float64{90, 12, 6} {
				p.Holders[i].Assets[d][k] = stock * c / 3
			}
		}
	}
	return p
}

func dynamicsAssertOwnedScale(t *testing.T, p PoliticalCountry) {
	t.Helper()
	for _, h := range p.Holders {
		row := sumDirection(h.Allocation)
		if h.Control > 0 && math.Abs(row/h.Control-1) > 1e-12 {
			t.Fatalf("owner%d row %.17g does not track control %.17g", h.ID, row, h.Control)
		}
		for k, stock := range [3]float64{90, 12, 6} {
			owned := 0.
			for d := 0; d < 3; d++ {
				owned += h.Assets[d][k]
			}
			if h.Control > 0 && math.Abs(owned/h.Control/stock-1) > 1e-12 {
				t.Fatalf("owner%d stock%d was created/lost relative to its actual control: %.17g", h.ID, k, owned)
			}
		}
	}
}

func TestDynamicsNearlyTotalDonorLossRetainsTinyPositiveOwnership(t *testing.T) {
	p := dynamicsOwnershipFixture(t, []float64{.25, .75, 0})
	r := ControlSelectionReceipt{Old: map[uint64]float64{}, New: map[uint64]float64{}}
	for i, h := range p.Holders {
		r.Old[h.ID] = h.Control
		r.New[h.ID] = []float64{1e-100, 1, 0}[i]
	}
	out, _, err := ApplyControlReceiptAudited(p, r)
	if err != nil {
		t.Fatal(err)
	}
	if out.Holders[0].Control != 1e-100 {
		t.Fatal("tiny control target was floored or changed")
	}
	dynamicsAssertOwnedScale(t, out)
}

func TestDynamicsWitnessRoundingPoolCannotAmplifyTinyRecipient(t *testing.T) {
	// Actual c022/path2/year55 inputs, before the one-ulp donor pool was
	// amplified by ~1e61 and turned into a fictitious next-year capital loss.
	p := dynamicsOwnershipFixture(t, []float64{4.9966237646277365e-78, 2.2307317644135014e-133, .9999999999999999, 2.573851152610397e-192, 0})
	returns := []float64{1.0923526969592372, 1.0190987057189655, -10.278389212501693, 1.0362680647192828, 0}
	records := make([]ControlRecord, len(p.Holders))
	for i, h := range p.Holders {
		records[i] = ControlRecord{h.ID, h.Control, returns[i]}
	}
	_, r, err := SelectControl(records, .1)
	if err != nil {
		t.Fatal(err)
	}
	out, audit, err := ApplyControlReceiptAudited(p, r)
	if err != nil {
		t.Fatal(err)
	}
	for i, h := range p.Holders {
		if out.Holders[i].Control != r.New[h.ID] {
			t.Fatal("stored selection target changed")
		}
	}
	dynamicsAssertOwnedScale(t, out)
	if audit.AnchorOwner != p.Holders[2].ID || audit.DonorMass <= 0 || audit.DonorMass > 2e-77 || audit.RecipientMass > 2e-77 {
		t.Fatalf("not the actual balanced microscopic flow: %+v", audit)
	}
	if audit.TargetMassResidual == 0 || math.Abs(audit.AnchorRoundingResidual) > audit.RoundoffBound {
		t.Fatalf("rounding residual was hidden or unbounded: %+v", audit)
	}
}

func TestDynamicsTinyGainHasFundedDonorWhenAnchorDifferenceRoundsToZero(t *testing.T) {
	p := dynamicsOwnershipFixture(t, []float64{1, 1e-200, 0})
	r := ControlSelectionReceipt{Old: map[uint64]float64{}, New: map[uint64]float64{}}
	for i, h := range p.Holders {
		r.Old[h.ID] = h.Control
		r.New[h.ID] = []float64{1, 2e-200, 0}[i]
	}
	out, audit, err := ApplyControlReceiptAudited(p, r)
	if err != nil {
		t.Fatal(err)
	}
	dynamicsAssertOwnedScale(t, out)
	if audit.DonorMass != 1e-200 || audit.RecipientMass != 1e-200 {
		t.Fatalf("rounded zero donor delta erased a real positive transfer: %+v", audit)
	}
}

func TestDynamicsSubstantiveControlMassMismatchIsRejected(t *testing.T) {
	p := dynamicsOwnershipFixture(t, []float64{.25, .75, 0})
	r := ControlSelectionReceipt{Old: map[uint64]float64{}, New: map[uint64]float64{}}
	for i, h := range p.Holders {
		r.Old[h.ID] = h.Control
		r.New[h.ID] = []float64{.3, .8, 0}[i]
	}
	if _, _, err := ApplyControlReceiptAudited(p, r); err == nil {
		t.Fatal("a substantive mass change was explained away as rounding")
	}
}

func TestDynamicsMicroscopicDonorDoesNotFundRoundedAnchorGain(t *testing.T) {
	p := dynamicsOwnershipFixture(t, []float64{math.Nextafter(1, 0), 1e-200, 0})
	r := ControlSelectionReceipt{Old: map[uint64]float64{}, New: map[uint64]float64{}}
	for i, h := range p.Holders {
		r.Old[h.ID] = h.Control
		r.New[h.ID] = []float64{1, 5e-201, 0}[i]
	}
	out, audit, err := ApplyControlReceiptAudited(p, r)
	if err != nil {
		t.Fatal(err)
	}
	dynamicsAssertOwnedScale(t, out)
	if audit.DonorMass != 5e-201 || audit.RecipientMass != 5e-201 || audit.AnchorRoundingResidual == 0 {
		t.Fatalf("rounded large recipient absorbed an invented transfer: %+v", audit)
	}
}

func TestDynamicsDisabledSelectionClearsPreviousTransferAudit(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	m.Parameters["selection_rate"] = 0
	m.Parameters["learning_scale"] = .05
	m.Parameters["learning_tenure_scale"] = 8
	s.LastControlTransfers[0] = ControlTransferAudit{AnchorOwner: 1, DonorMass: .1, RecipientMass: .1}
	inv, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	out, err := FinalizeSimulationMemories(s, inv.Next, inv, &m, address, [3]int{})
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(out.LastControlTransfers, [3]ControlTransferAudit{}) {
		t.Fatal("disabled selection reported a stale previous-year transfer")
	}
	if s.LastControlTransfers[0].DonorMass != .1 {
		t.Fatal("finalization mutated the source diagnostic")
	}
}

func TestDynamicsBalancedHeterogeneousOwnershipMatchesExactRationalPool(t *testing.T) {
	p := dynamicsOwnershipFixture(t, []float64{.5, .25, .125, .125, 0})
	p.Holders[0].Allocation = [3]float64{.5, 0, 0}
	p.Holders[1].Allocation = [3]float64{0, .25, 0}
	p.Holders[2].Allocation = [3]float64{0, 0, .125}
	p.Holders[3].Allocation = [3]float64{.125, 0, 0}
	for i := range p.Holders {
		p.Holders[i].Assets = [3][3]float64{}
	}
	p.Holders[0].Assets[0][0] = 40
	p.Holders[0].Assets[1][1] = 2
	p.Holders[1].Assets[2][0] = 30
	p.Holders[1].Assets[0][2] = 3
	p.Holders[2].Assets[1][0] = 10
	p.Holders[2].Assets[2][1] = 4
	p.Holders[3].Assets[0][0] = 10
	p.Holders[3].Assets[2][2] = 3
	targets := []float64{.25, .125, .375, .25, 0}
	r := ControlSelectionReceipt{Old: map[uint64]float64{}, New: map[uint64]float64{}}
	for i, h := range p.Holders {
		r.Old[h.ID] = h.Control
		r.New[h.ID] = targets[i]
	}
	out, _, err := ApplyControlReceiptAudited(p, r)
	if err != nil {
		t.Fatal(err)
	}
	rat := func(v float64) *big.Rat { return new(big.Rat).SetFloat64(v) }
	reference := func(values []float64, i int) float64 {
		pool, gains := new(big.Rat), new(big.Rat)
		for j, h := range p.Holders {
			delta := new(big.Rat).Sub(rat(targets[j]), rat(h.Control))
			if delta.Sign() < 0 {
				pool.Add(pool, new(big.Rat).Mul(rat(values[j]), new(big.Rat).Quo(new(big.Rat).Neg(delta), rat(h.Control))))
			} else {
				gains.Add(gains, delta)
			}
		}
		old, next := p.Holders[i].Control, targets[i]
		expected := rat(values[i])
		if next < old {
			expected.Mul(expected, new(big.Rat).Quo(rat(next), rat(old)))
		} else if next > old {
			expected.Add(expected, new(big.Rat).Mul(pool, new(big.Rat).Quo(new(big.Rat).Sub(rat(next), rat(old)), gains)))
		}
		result, _ := expected.Float64()
		return result
	}
	check := func(got, want float64) {
		t.Helper()
		ulp := math.Nextafter(want, math.Inf(1)) - want
		if math.Abs(got-want) > 4*ulp {
			t.Fatalf("heterogeneous donor-pool changed: got%.17g exact-rounded%.17g", got, want)
		}
	}
	for d := 0; d < 3; d++ {
		values := make([]float64, len(p.Holders))
		for i, h := range p.Holders {
			values[i] = h.Allocation[d]
		}
		for i := range p.Holders {
			check(out.Holders[i].Allocation[d], reference(values, i))
		}
		for k := 0; k < 3; k++ {
			for i, h := range p.Holders {
				values[i] = h.Assets[d][k]
			}
			oldTotal, nextTotal := 0., 0.
			for i, h := range p.Holders {
				check(out.Holders[i].Assets[d][k], reference(values, i))
				oldTotal += h.Assets[d][k]
				nextTotal += out.Holders[i].Assets[d][k]
			}
			check(nextTotal, oldTotal)
		}
	}
}
