package main

import (
	"encoding/json"
	"math"
	"os"
	"testing"
)

func TestDecimalSelectionAndResourceConservation(t *testing.T) {
	var fixture struct {
		Cases []struct {
			ID       int
			Controls []Extended
			Returns  []float64
			Rate     float64
		}
	}
	data, err := os.ReadFile(os.Getenv("AI_RACE_DECIMAL_FIXTURE"))
	if err != nil {
		t.Fatal(err)
	}
	if err = json.Unmarshal(data, &fixture); err != nil {
		t.Fatal(err)
	}
	type row struct {
		ID                         int
		Values                     []Extended
		Error                      string
		MaxRelativeAllocationError float64
		MaxStockResidual           float64
	}
	rows := []row{}
	failures := 0
	for _, c := range fixture.Cases {
		shares := make([]float64, len(c.Controls))
		for i := 0; i < len(shares)-1; i++ {
			shares[i] = 1. / float64(len(shares)-1)
		}
		p := dynamicsOwnershipFixture(t, shares)
		for i, h := range p.Holders {
			x := holderOwnership(h)
			x.Control = c.Controls[i]
			for d := 0; d < 3; d++ {
				x.Allocation[d] = x.Control.Scale(1. / 3)
				for k, stock := range [3]float64{90, 12, 6} {
					x.Assets[d][k] = x.Control.Scale(stock / 3)
				}
			}
			p.Holders[i] = withOwnership(h, x)
		}
		got := row{ID: c.ID}
		if err := p.Validate(); err != nil {
			got.Error = "input: " + err.Error()
		} else {
			receipt, err := selectHolderControl(p, c.Returns, c.Rate)
			if err != nil {
				got.Error = "selection: " + err.Error()
			} else {
				for _, h := range p.Holders {
					got.Values = append(got.Values, receipt.ExtendedNew[h.ID])
				}
				after, audit, err := ApplyControlReceiptAudited(p, receipt)
				if err != nil {
					got.Error = "transfer: " + err.Error()
				} else {
					for _, h := range after.Holders {
						x := holderOwnership(h)
						if x.Control.Positive() {
							s := extendedSum(x.Allocation[:]).Div(x.Control).Float64()
							got.MaxRelativeAllocationError = math.Max(got.MaxRelativeAllocationError, math.Abs(s-1))
						}
					}
					for _, line := range audit.AssetResidual {
						for _, r := range line {
							got.MaxStockResidual = math.Max(got.MaxStockResidual, math.Abs(r))
						}
					}
				}
			}
		}
		if got.Error != "" {
			failures++
		}
		rows = append(rows, got)
	}
	data, err = json.Marshal(rows)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(os.Getenv("AI_RACE_DECIMAL_OUTPUT"), data, 0600); err != nil {
		t.Fatal(err)
	}
	if failures > 0 {
		t.Fatalf("%d of %d numerical transfer cases failed; preserved all results", failures, len(rows))
	}
}
