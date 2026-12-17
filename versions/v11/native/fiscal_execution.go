package main

import (
	"fmt"
	"math"
)

// The mapping is an actual-execution boundary, not a planning rollout.
func RecordInvestmentFiscalYear(t *FiscalTelemetry, before SimulationState, inv InvestmentResult) error {
	if t == nil || before.BeliefObserverCountry != -1 || before.BeliefObserverActor != -1 || inv.Next.Year != before.Year+1 {
		return fmt.Errorf("fiscal evidence requires an actual executed year")
	}
	// Validate all three countries before committing; a rejected last country
	// must not leave the first two in the denominator or duplicate a retry.
	candidate := *t
	candidate.path = t.Snapshot()
	for c, p := range before.Countries {
		f := inv.Physical.Funding[c]
		if f.Contract != DomesticFundingContract || !f.DomesticOnly || f.GDP != inv.Physical.Y[c] || f.PrincipalBefore != before.Economy.Stocks[c][EconLD] || f.ArrearsBefore != before.Economy.DomesticArrears[c] || f.PrincipalAfter != inv.Next.Economy.Stocks[c][EconLD] || f.ArrearsAfter != inv.Next.Economy.DomesticArrears[c] {
			return fmt.Errorf("country %d funding receipt does not match the executed domestic state", c)
		}
		if before.Year == 0 && t.path.InitialFamilies[c] != EffectivePowerFamily(p) {
			return fmt.Errorf("initial fiscal assignment differs from the actual initial rule")
		}
		ledger := inv.Countries[c].Ledger
		if len(ledger.OwnerIDs) != len(p.Holders) {
			return fmt.Errorf("missing fiscal owner identities")
		}
		for i, h := range p.Holders {
			if ledger.OwnerIDs[i] != h.ID {
				return fmt.Errorf("fiscal owner order changed before payment")
			}
		}
		r := FiscalYearRecord{Year: before.Year, Country: c, CurrentFamily: EffectivePowerFamily(p), GDP: inv.Physical.Y[c], ProjectShortfall: math.Max(-f.ProjectBudgetBeforeLevy, 0), Levy: f.Levy, ServiceDue: f.ServiceDue, ServicePaid: f.ServicePaid, ArrearsBefore: f.ArrearsBefore, ArrearsAfter: f.ArrearsAfter, NewArrears: f.NewArrears, ProjectSpending: inv.Physical.J[c], Overhead: inv.Physical.O[c]}
		if e := candidate.Record(r); e != nil {
			return e
		}
	}
	*t = candidate
	return nil
}
