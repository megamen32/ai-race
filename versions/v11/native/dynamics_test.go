package main

import (
	"math"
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
