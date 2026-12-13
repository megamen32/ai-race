package main

import (
	"math"
	"testing"
)

func TestAnnualUtilitySingleNumeraireAndNoDoubleTransfers(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	m.Parameters["influence"] = 2
	m.Parameters["office_value"] = .5
	actions[0].Compensations[1] = 10
	inv, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	var cash [3][]float64
	for c := 0; c < 3; c++ {
		cash[c] = append([]float64(nil), inv.Countries[c].Cash...)
	}
	cash[0][0] -= 3 // already funded power cost; subtract only here
	raw, u, err := AnnualPrivateUtility(inv.Next, inv, cash, s.Year, &m)
	if err != nil {
		t.Fatal(err)
	}
	for i, h := range inv.Next.Countries[0].Holders {
		office := 0.
		if i == inv.Next.Countries[0].Leader {
			office = .5
		}
		expected := cash[0][i] + m.Normalization.InitialScale*(2*h.Control+office) - inv.Countries[0].AttachmentCost[i]
		economyClose(t, "complete cash equivalent", raw[0][i], expected, 1e-14)
		economyClose(t, "single common deflator", u[0][i], expected/m.Normalization.InitialScale, 1e-14)
	}
	_, future, err := AnnualPrivateUtility(inv.Next, inv, cash, 60, &m)
	if err != nil {
		t.Fatal(err)
	}
	for c := 0; c < 3; c++ {
		for i := range u[c] {
			economyClose(t, "global year deflates office and cash together", future[c][i], u[c][i]*math.Exp(-60*m.Normalization.LogGrowth), 1e-14)
		}
	}
}

func TestAnnualUtilityDoesNotRewardClassOrEmergencyLabel(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	m.Parameters["influence"] = 1
	m.Parameters["office_value"] = 1
	inv, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	var cash [3][]float64
	for c := 0; c < 3; c++ {
		cash[c] = inv.Countries[c].Cash
	}
	_, a, err := AnnualPrivateUtility(inv.Next, inv, cash, 0, &m)
	if err != nil {
		t.Fatal(err)
	}
	other := inv.Next.Clone()
	other.Countries[0].Rule.Power.R = 0
	other.Countries[0].Rule.Power.Te = 0
	other.Countries[0].Rule.Power.Se = .3
	other.Countries[0].Rule.Power.Tau = 4
	other.Countries[0].EmergencyCaptured = true
	_, b, err := AnnualPrivateUtility(other, inv, cash, 0, &m)
	if err != nil {
		t.Fatal(err)
	}
	for i := range a[0] {
		if a[0][i] != b[0][i] {
			t.Fatal("class/E label invented a private power bonus")
		}
	}
}

func TestAnnualUtilityRejectsUnfundedOrMissingCash(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	m.Parameters["influence"] = 0
	m.Parameters["office_value"] = 0
	inv, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	var cash [3][]float64
	if _, _, err = AnnualPrivateUtility(inv.Next, inv, cash, 0, &m); err == nil {
		t.Fatal("missing owner ledger accepted")
	}
	for c := 0; c < 3; c++ {
		cash[c] = append([]float64(nil), inv.Countries[c].Cash...)
	}
	cash[0][0] = -1
	if _, _, err = AnnualPrivateUtility(inv.Next, inv, cash, 0, &m); err == nil {
		t.Fatal("unfunded private cost accepted")
	}
}

func TestAnnualUtilityPowerForNextYearDoesNotPayEarly(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	m.Parameters["influence"] = 2
	m.Parameters["office_value"] = 1
	inv, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	var cash [3][]float64
	for c := 0; c < 3; c++ {
		cash[c] = inv.Countries[c].Cash
	}
	before, _, err := AnnualPrivateUtility(inv.Next, inv, cash, 0, &m)
	if err != nil {
		t.Fatal(err)
	}
	next := inv.Next.Clone()
	next.Countries[0].Leader = 1
	next.Countries[0].Holders[0].Control -= .1
	next.Countries[0].Holders[1].Control += .1
	after, _, err := AnnualPrivateUtility(next, inv, cash, 0, &m)
	if err != nil {
		t.Fatal(err)
	}
	for i := range before[0] {
		if before[0][i] != after[0][i] {
			t.Fatal("stage7 next-year authority paid an office/influence benefit in the already executed year")
		}
	}
}

func TestAnnualUtilityRejectsMissingWeightsAndMismatchedOwnerLedger(t *testing.T) {
	s, m, actions, address := executionFixture(t)
	m.Parameters["influence"] = 1
	m.Parameters["office_value"] = 1
	inv, err := ExecuteInvestments(s, actions, &m, address)
	if err != nil {
		t.Fatal(err)
	}
	var cash [3][]float64
	for c := 0; c < 3; c++ {
		cash[c] = inv.Countries[c].Cash
	}
	delete(m.Parameters, "office_value")
	if _, _, err = AnnualPrivateUtility(inv.Next, inv, cash, 0, &m); err == nil {
		t.Fatal("missing utility weight silently became zero")
	}
	m.Parameters["office_value"] = 1
	inv.Countries[0].Ledger.OwnerIDs[0]++
	if _, _, err = AnnualPrivateUtility(inv.Next, inv, cash, 0, &m); err == nil {
		t.Fatal("positional cash was accepted for a different named owner")
	}
}
