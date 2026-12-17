package main

import "fmt"

// AnnualPrivateUtility combines one existing owner cash ledger with the common
// private power motives. CashAfter already includes all funded transfers and
// power-stage costs. Influence means actual resource control, with office value
// separate; a rule label or an emergency threshold is not an influence bonus.
// The return is undiscounted: rollout code applies beta once, independently of
// the single common GLOBAL-year money deflator.
func AnnualPrivateUtility(after SimulationState, inv InvestmentResult, cashAfter [3][]float64, globalYear int, m *SimulationModel) ([3][]float64, [3][]float64, error) {
	var raw, normalized [3][]float64
	if m == nil || globalYear < 0 || m.Normalization != FrozenUtilityNormalization() {
		return raw, normalized, fmt.Errorf("annual utility needs the approved common numeraire and global year")
	}
	influence, hasInfluence := m.Parameters["influence"]
	office, hasOffice := m.Parameters["office_value"]
	if !hasInfluence || !hasOffice {
		return raw, normalized, fmt.Errorf("private utility requires explicit influence and office_value weights")
	}
	if !mechFinite(influence) || !mechFinite(office) || influence < 0 || office < 0 {
		return raw, normalized, fmt.Errorf("invalid private utility weights")
	}
	for c := 0; c < 3; c++ {
		p := after.Countries[c]
		current := inv.Next.Countries[c]
		n := len(p.Holders)
		if n < 2 || p.Leader < 0 || p.Leader >= n-1 || len(current.Holders) != n || current.Leader < 0 || current.Leader >= n-1 || len(cashAfter[c]) != n || len(inv.Countries[c].AttachmentCost) != n || len(inv.Countries[c].Ledger.OwnerIDs) != n {
			return raw, normalized, fmt.Errorf("annual utility requires a complete named-owner cash and attachment ledger")
		}
		raw[c] = make([]float64, n)
		normalized[c] = make([]float64, n)
		for i, h := range p.Holders {
			if inv.Countries[c].Ledger.OwnerIDs[i] != h.ID || current.Holders[i].ID != h.ID {
				return raw, normalized, fmt.Errorf("annual utility ledger owner does not match the persistent holder")
			}
			cash, cost := cashAfter[c][i], inv.Countries[c].AttachmentCost[i]
			if !mechFinite(cash) || cash < 0 || !mechFinite(cost) || cost < 0 || !mechFraction(h.Control) {
				return raw, normalized, fmt.Errorf("unfunded or nonfinite private flow")
			}
			// Stage7 chooses authority for the NEXT year. This year's office
			// and control benefits belong to the actually executed-year state;
			// only continuation values use the new office/control allocation.
			power := influence * current.Holders[i].Control
			if i == current.Leader {
				power += office
			}
			raw[c][i] = cash + m.Normalization.InitialScale*power - cost
			var err error
			normalized[c][i], err = MoneyFlowUtility(raw[c][i], globalYear, m.Normalization)
			if err != nil {
				return raw, normalized, err
			}
		}
	}
	return raw, normalized, nil
}
