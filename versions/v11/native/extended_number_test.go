package main

import (
	"encoding/json"
	"math"
	"math/big"
	"os"
	"testing"
)

func TestExtendedExponentAgainstIndependentDecimal(t *testing.T) {
	data, err := os.ReadFile("testdata/extended-exp-reference.json")
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		Cases []struct {
			Argument float64
			Expected string
		}
	}
	if err = json.Unmarshal(data, &fixture); err != nil {
		t.Fatal(err)
	}
	for _, row := range fixture.Cases {
		got, err := extendedExp(row.Argument)
		if err != nil {
			t.Fatal(err)
		}
		exact, err := got.Rat()
		if err != nil {
			t.Fatal(err)
		}
		reference, _, err := big.ParseFloat(row.Expected, 10, 384, big.ToNearestEven)
		if err != nil {
			t.Fatal(err)
		}
		ratio := new(big.Float).SetPrec(384).Quo(new(big.Float).SetPrec(384).SetRat(exact), reference)
		value, _ := ratio.Float64()
		if math.Abs(value-1) > 2e-12 {
			t.Fatalf("exp(%g): relative error %.17g", row.Argument, value-1)
		}
	}
}
func TestExtendedArithmeticPreservesSmallValuesAndStructuralZero(t *testing.T) {
	x := Extended{.75, -2700}
	y := Extended{.5, -2700}
	if !x.Valid() || x.Float64() != 0 || !x.Positive() {
		t.Fatal("positive exponent representation lost")
	}
	if x.Add(y).Sub(y) != x || x.Mul(y).Div(y) != x {
		t.Fatal("extended arithmetic lost a representable significand")
	}
	if extended(0).Positive() || extended(0).Compare(x) >= 0 || x.Compare(y) <= 0 {
		t.Fatal("zero or ordering differs")
	}
	if x.Sub(x) != (Extended{}) || x.Scale(0) != (Extended{}) {
		t.Fatal("exact zero was not structural")
	}
	if x.Sub(x.Add(y)).Valid() {
		t.Fatal("negative nonnegative-ledger value accepted")
	}
}
