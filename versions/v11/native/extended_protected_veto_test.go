package main

import (
	"fmt"
	"testing"
)

func TestExtendedProtectedVetoUsesActualPositiveOwnership(t *testing.T) {
	for _, test := range []struct {
		name     string
		share    Extended
		quorum   float64
		wantVeto bool
	}{
		{"tiny-unanimity", Extended{.5, -2700}, 1, true},
		{"tiny-near-unanimity", Extended{.5, -2700}, 1 - GameVoteTolerance/2, true},
		{"zero-unanimity", Extended{}, 1, false},
		{"tiny-nine-tenths", Extended{.5, -2700}, .9, false},
		{"representable-unanimity", extended(1e-200), 1, true},
	} {
		t.Run(test.name, func(t *testing.T) {
			q := CoalitionRequest{
				Weights:         []float64{1, test.share.Float64()},
				ExtendedWeights: []Extended{extended(1), test.share},
				Members:         []bool{true, false}, Proposer: 0, CurrentQuorum: test.quorum,
				Baseline: []float64{0, 0}, Proposed: []float64{1, 0},
				ProtectedRepeal: true, ProtectedDissent: []bool{false, true},
			}
			got, err := CheckCoalition(q)
			if err != nil || (got.Reason == "protected_veto") != test.wantVeto || got.Passed == test.wantVeto {
				t.Fatalf("protected dissent must use actual ownership: got %+v err %v wantVeto %t", got, err, test.wantVeto)
			}
		})
	}
}

// Protected repeals in the frozen calculation can only use these three
// validated amendment quorums. At each, an entirely underflowed dissent sum
// plus the unchanged vote tolerance is strictly below 1-quorum. Thus the
// general-purpose unanimity correction cannot change any legal trajectory.
func TestExtendedProtectedVetoFrozenDomainEquivalence(t *testing.T) {
	for _, quorum := range []float64{.51, .67, .8} {
		rights := RightsRuleSpec{QA: quorum, Blocker: "opposition_quorum"}
		if err := rights.Validate(); err != nil {
			t.Fatal(err)
		}
		if !(GameVoteTolerance < 1-quorum) {
			t.Fatal("unprojected dissent can now change the frozen grid")
		}
		for _, width := range []int{4, 20} {
			t.Run(fmt.Sprintf("q=%g/n=%d", quorum, width), func(t *testing.T) {
				q := CoalitionRequest{
					Weights: make([]float64, width), ExtendedWeights: make([]Extended, width),
					Members: make([]bool, width), Proposer: 0, CurrentQuorum: quorum,
					Baseline: make([]float64, width), Proposed: make([]float64, width),
					ProtectedRepeal: true, ProtectedDissent: make([]bool, width),
				}
				q.Weights[0], q.ExtendedWeights[0], q.Members[0], q.Proposed[0] = 1, extended(1), true, 1
				for i := 1; i < width; i++ {
					q.ExtendedWeights[i] = Extended{.5, -2700 - int64(i)}
					q.ProtectedDissent[i] = true
				}
				got, err := CheckCoalition(q)
				if err != nil || !got.Passed || got.Reason != "approved" || got.ProtectedDissentWeight != 0 {
					t.Fatalf("registered-domain result changed: %+v %v", got, err)
				}
			})
		}
	}
	for _, quorum := range []float64{.9, 1 - GameVoteTolerance/2, 1} {
		if (RightsRuleSpec{QA: quorum, Blocker: "opposition_quorum"}).Validate() == nil {
			t.Fatalf("unregistered amendment quorum %g became legal", quorum)
		}
	}
}
