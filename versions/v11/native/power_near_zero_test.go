package main

import "testing"

func TestPowerPurgeRetainsScaleInvariantProbabilityAtNearZeroControl(t *testing.T) {
	s, m, o := powerTestFixture(t, 4, .25)
	p := &s.Countries[0]
	for i, share := range []float64{1e-200, 2e-200, .5, .5} {
		h := &p.Holders[i]
		h.Control = share
		h.Allocation = [3]float64{share / 3, share / 3, share / 3}
	}
	a := PowerMove{Kind: "purge", Proposer: 0, Target: 1}
	for _, test := range []struct {
		draw    float64
		success bool
	}{{.19, true}, {.21, false}} {
		o.Draw = func(event string, actor uint64, index uint64) float64 { return test.draw }
		next, receipt, err := ApplyPowerMove(s, a, m, o)
		if err != nil || !receipt.Accepted || receipt.Success != test.success {
			t.Fatalf("near-zero purge draw %g: want success %t, got %t with error %v", test.draw, test.success, receipt.Success, err)
		}
		if test.success && (len(receipt.ReplacedHeads) != 1 || next.Countries[0].Holders[1].Control != 1e-200) {
			t.Fatal("successful near-zero contest did not transfer control and replace the target")
		}
	}
}
