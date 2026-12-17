package main

import (
	"bytes"
	"encoding/json"
	"strings"
	"testing"
)

func TestCommandAuditFrozenSourceInputAtAllThreeDiscounts(t *testing.T) {
	initial, model, _ := economyFixture()
	input, _ := json.Marshal(struct {
		Initial Economy      `json:"initial"`
		Model   EconomyModel `json:"model"`
	}{initial, model})
	var out, errors bytes.Buffer
	code := RunNativeCommand([]string{"audit-economy"}, bytes.NewReader(input), &out, &errors)
	if code != 0 {
		t.Fatalf("audit failed: %s", errors.String())
	}
	var report struct {
		Schema        string `json:"schema"`
		GFinitePassed bool   `json:"g_finite_passed"`
		Discounts     []struct {
			Discount float64         `json:"discount"`
			Tail     TailSeriesBound `json:"tail"`
		} `json:"discounts"`
	}
	if err := json.Unmarshal(out.Bytes(), &report); err != nil {
		t.Fatal(err)
	}
	if report.Schema != "ai-race-v11-growth-envelope-audit/1" || len(report.Discounts) != 3 || report.GFinitePassed {
		t.Fatal("conditional growth envelope was promoted to a complete game-solvability certificate")
	}
	for i, b := range []float64{.9, .97, .995} {
		if report.Discounts[i].Discount != b || !report.Discounts[i].Tail.ProvenFinite {
			t.Fatal("approved discount cell missing a summable envelope")
		}
	}
}

func TestCommandRejectsScientificRunAndMalformedEconomicInput(t *testing.T) {
	for _, args := range [][]string{{"run-batch"}, {"audit-economy"}, {"unknown"}} {
		var out, errors bytes.Buffer
		if RunNativeCommand(args, strings.NewReader("{}"), &out, &errors) == 0 {
			t.Fatalf("unsupported or malformed run accepted: %v", args)
		}
		if errors.Len() == 0 {
			t.Fatal("failure lacked an explicit reason")
		}
	}
}
