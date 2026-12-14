package main

import (
	"math"
	"reflect"
	"testing"
)

func fiscalExecutionFixture(t *testing.T, exhausted bool) (SimulationState, InvestmentResult) {
	t.Helper()
	s, m, actions, address := executionFixture(t)
	y := EconomicOutput(s.Economy, 0, 0, &m.Economy)
	if exhausted {
		s.Economy.DomesticArrears[0] = 2 * y
	} else {
		s.Economy.Stocks[0][EconLD] = .2 * y
	}
	inv, e := ExecuteInvestments(s, actions, &m, address)
	if e != nil {
		t.Fatal(e)
	}
	return s, inv
}

func TestFiscalExecutionOwnersPayOnlyFundedControlShareLevy(t *testing.T) {
	for _, exhausted := range []bool{false, true} {
		s, inv := fiscalExecutionFixture(t, exhausted)
		f := inv.Physical.Funding[0]
		r := inv.Countries[0].Ledger
		if f.Levy <= 0 || (f.ArrearsAfter > 0) != exhausted {
			t.Fatalf("fixture did not exercise intended cash case: %+v", f)
		}
		for i, h := range s.Countries[0].Holders {
			if len(r.DebtLevy) != len(s.Countries[0].Holders) || len(r.DebtReceived) != len(r.DebtLevy) || len(r.DebtLevyBaseCash) != len(r.DebtLevy) || len(r.ProjectCashReturned) != len(r.DebtLevy) {
				t.Fatal("owner debt cash receipt missing")
			}
			if r.OwnerIDs[i] != h.ID || r.DebtLevy[i] != h.Control*f.Levy || r.DebtReceived[i] != h.Control*f.ServicePaid || r.DebtLevyBaseCash[i] != h.Control*f.PreDebtCash {
				t.Fatal("debt incidence is not keyed to payment-time owner/control")
			}
			if r.DebtLevy[i] > r.DebtLevyBaseCash[i]+1e-8 {
				t.Fatal("levy spends unreceived creditor cash")
			}
			got := r.DebtLevyBaseCash[i] - r.DebtLevy[i] + r.DebtReceived[i] + r.ProjectCashReturned[i]
			if math.Abs(got-r.BaseCash[i]) > 1e-10*math.Max(1, r.BaseCash[i]) {
				t.Fatal("cash ledger debited debt twice or credited an unpaid claim")
			}
			if exhausted && h.Control > 0 && r.DebtReceived[i] >= h.Control*f.ServiceDue {
				t.Fatal("unpaid arrears counted as current income")
			}
		}
	}
}

func TestFiscalExecutionMapsBeforePaymentFamilyAndRejectsDuplicateAtomically(t *testing.T) {
	s, inv := fiscalExecutionFixture(t, false)
	families := [3]string{}
	for c, p := range s.Countries {
		families[c] = EffectivePowerFamily(p)
	}
	tel, e := NewFiscalTelemetry("case", "world", "actual-fiscal-component", "1", families)
	if e != nil {
		t.Fatal(e)
	}
	// This later power event must not relabel an already executed payment.
	inv.Next.Countries[0].EmergencyCaptured = true
	if e = RecordInvestmentFiscalYear(tel, s, inv); e != nil {
		t.Fatal(e)
	}
	before := tel.Snapshot()
	if len(before.Records) != 3 || before.Records[0].CurrentFamily != families[0] || before.Records[0].Levy != inv.Physical.Funding[0].Levy {
		t.Fatal("execution receipt mapped incorrectly")
	}
	if e = RecordInvestmentFiscalYear(tel, s, inv); e == nil {
		t.Fatal("replay duplicated an executed year")
	}
	if !reflect.DeepEqual(before, tel.Snapshot()) {
		t.Fatal("rejected year changed prior fiscal evidence")
	}
}

func TestFiscalExecutionRejectsInconsistentAndSubjectiveReceipts(t *testing.T) {
	s, inv := fiscalExecutionFixture(t, false)
	families := [3]string{}
	for c, p := range s.Countries {
		families[c] = EffectivePowerFamily(p)
	}
	for _, mutate := range []func(*SimulationState, *InvestmentResult){
		func(s *SimulationState, r *InvestmentResult) { s.BeliefObserverCountry = 0; s.BeliefObserverActor = 0 },
		func(s *SimulationState, r *InvestmentResult) { r.Next.Year++ },
		func(s *SimulationState, r *InvestmentResult) { r.Physical.Funding[2].Contract = "old-rule" },
		func(s *SimulationState, r *InvestmentResult) { r.Physical.Funding[2].ArrearsAfter++ },
		func(s *SimulationState, r *InvestmentResult) { r.Physical.Funding[2].PrincipalBefore++ },
	} {
		ss, rr := s.Clone(), inv
		mutate(&ss, &rr)
		tel, e := NewFiscalTelemetry("case", "world", "actual-fiscal-component", "1", families)
		if e != nil {
			t.Fatal(e)
		}
		if e = RecordInvestmentFiscalYear(tel, ss, rr); e == nil {
			t.Fatal("inconsistent or subjective fiscal receipt accepted")
		}
		if len(tel.Snapshot().Records) != 0 {
			t.Fatal("bad final country left partial year")
		}
	}
}
