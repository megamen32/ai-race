package main

import (
	"math"
	"reflect"
	"testing"
)

func legacyPowerTransferForTest(p *PoliticalCountry, from, to int, fraction float64) {
	a, b := &p.Holders[from], &p.Holders[to]
	moved := a.Control * fraction
	a.Control -= moved
	b.Control += moved
	for d := 0; d < 3; d++ {
		x := a.Allocation[d] * fraction
		a.Allocation[d] -= x
		b.Allocation[d] += x
		for k := 0; k < 3; k++ {
			x = a.Assets[d][k] * fraction
			a.Assets[d][k] -= x
			b.Assets[d][k] += x
		}
	}
	a.Entrenchment = 0
}

func TestPowerTransferPreservesOrdinaryArithmeticBitwise(t *testing.T) {
	s, _, _ := powerTestFixture(t, 4, .25)
	for from := 0; from < 4; from++ {
		for to := 0; to < 4; to++ {
			if from == to {
				continue
			}
			actual, want := s.Countries[0].Clone(), s.Countries[0].Clone()
			legacyPowerTransferForTest(&want, from, to, .5)
			correction, err := powerTransfer(&actual, from, to, .5)
			if err != nil || correction != 0 || !reflect.DeepEqual(actual, want) {
				t.Fatalf("ordinary political transfer changed: %v", err)
			}
		}
	}
}

func TestPowerTransferReconcilesOnlyRoundoffWithoutMinorityFloor(t *testing.T) {
	s, _, _ := powerTestFixture(t, 4, .25)
	p := s.Countries[0]
	for i, share := range []float64{1, 3 * math.Ldexp(1, -53), 1e-96, 1e-200, 0} {
		p.Holders[i].Control = share
		p.Holders[i].Allocation = [3]float64{share / 3, share / 3, share / 3}
	}
	if err := p.Validate(); err != nil {
		t.Fatal(err)
	}
	correction, err := powerTransfer(&p, 1, 0, .5)
	if err != nil || correction >= 0 || p.Holders[0].Control > 1 {
		t.Fatalf("boundary transfer: correction=%g err=%v", correction, err)
	}
	if p.Holders[1].Control != 1.5*math.Ldexp(1, -53) || p.Holders[2].Control != 1e-96 || p.Holders[3].Control != 1e-200 {
		t.Fatal("roundoff reconciliation clipped or enlarged a minority share")
	}
	if err := p.Validate(); err != nil {
		t.Fatal(err)
	}
}

func TestPowerTransferCannotHideSubstantiveExcessMass(t *testing.T) {
	s, _, _ := powerTestFixture(t, 4, .25)
	p := s.Countries[0]
	p.Holders[0].Control = 1
	p.Holders[1].Control = .1
	if _, err := powerTransfer(&p, 1, 0, .5); err == nil {
		t.Fatal("substantive excess control accepted as roundoff")
	}
}
