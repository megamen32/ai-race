package main

import "math/big"

// reanchorControlTransfer balances the exact sum of rounded non-anchor
// differences. Choosing the largest target gives this row room to absorb the
// roundoff discrepancy when the previous dominant owner loses almost all of
// its control. No Old or New share is modified.
func reanchorControlTransfer(p PoliticalCountry, r ControlSelectionReceipt) (int, []float64) {
	anchor := 0
	for i, h := range p.Holders {
		a := p.Holders[anchor]
		if r.New[h.ID] > r.New[a.ID] || (r.New[h.ID] == r.New[a.ID] && h.ID < a.ID) {
			anchor = i
		}
	}
	flows := make([]float64, len(p.Holders))
	sum := new(big.Rat)
	for i, h := range p.Holders {
		if i == anchor {
			continue
		}
		flows[i] = r.New[h.ID] - h.Control
		sum.Add(sum, new(big.Rat).SetFloat64(flows[i]))
	}
	flows[anchor], _ = new(big.Rat).Neg(sum).Float64()
	return anchor, flows
}
