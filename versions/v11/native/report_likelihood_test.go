package main

import (
	"math"
	"testing"
)

func TestObservedReportLikelihoodUsesJointReportPacketOnce(t *testing.T) {
	returns := []float64{2, 4, -1, 200}
	invested := []float64{1, 3, 2, 0}
	followed := []bool{false, true, true, false}
	a := RandomAddress{Namespace: "report-holdout", World: "observed", Path: 14}
	const bias, sigma = .3, .5
	reports, advantage, available, err := ObservedReturnReports(returns, invested, followed, 0, bias, sigma, a)
	if err != nil || !available {
		t.Fatal("fixture did not generate a comparison", err)
	}
	got, err := ObservedReturnLogLikelihood(returns, invested, followed, 0, bias, sigma, reports, advantage, available)
	if err != nil {
		t.Fatal(err)
	}
	// The focal observer's own negative weight is excluded from innovation
	// variance. The other weights are 3/5 and 2/5, and their standardized
	// innovations are addressed individually. The scalar advantage reuses them.
	want := -2 * math.Log(sigma/math.Sqrt(.52)*math.Sqrt(2*math.Pi))
	for i := 1; i < 3; i++ {
		a.Index = uint64(i)
		z := AddressedNormal(a)
		want -= z * z / 2
	}
	if math.Abs(got-want) > 1e-12 {
		t.Fatalf("report log likelihood %.17g, want %.17g", got, want)
	}
	reports[0]++
	if value, err := ObservedReturnLogLikelihood(returns, invested, followed, 0, bias, sigma, reports, advantage, available); err != nil || !math.IsInf(value, -1) {
		t.Fatal("incorrect exact own return remained in support", value, err)
	}
}

func TestObservedReportLikelihoodHasDeterministicSupportWithoutComparison(t *testing.T) {
	returns := []float64{2, 4, -1}
	invested := []float64{1, 3, 2}
	followed := []bool{true, true, true}
	reports := []float64{2, 0, 0}
	for _, observer := range []int{0, -1} {
		if observer < 0 {
			reports[0] = 0 // successor has no exact private past experiment
		}
		got, err := ObservedReturnLogLikelihood(returns, invested, followed, observer, .3, .5, reports, 0, false)
		if err != nil || got != 0 {
			t.Fatal("deterministic report packet lost support", got, err)
		}
		got, err = ObservedReturnLogLikelihood(returns, invested, followed, observer, .3, .5, reports, 0, true)
		if err != nil || !math.IsInf(got, -1) {
			t.Fatal("invented comparison retained support", got, err)
		}
	}
}

func TestObservedReportLikelihoodKeepsZeroNoiseConstraintAndHistoricalPerformer(t *testing.T) {
	returns, invested := []float64{2, 4}, []float64{1, 3}
	followed := []bool{true, false}
	a := RandomAddress{Namespace: "report-holdout", World: "observed", Path: 27}
	reports, advantage, available, err := ObservedReturnReports(returns, invested, followed, -1, .3, 0, a)
	if err != nil || !available {
		t.Fatal("fixture did not generate observable historical experiments", err)
	}
	got, err := ObservedReturnLogLikelihood(returns, invested, followed, -1, .3, 0, reports, advantage, available)
	if err != nil || got != 0 {
		t.Fatal("exact noisy-channel limit or successor changed support", got, err)
	}
	got, err = ObservedReturnLogLikelihood(returns, invested, followed, 0, .3, 0, reports, advantage, available)
	if err != nil || !math.IsInf(got, -1) {
		t.Fatal("successor packet also passed as predecessor's own experimental packet", got, err)
	}
}
