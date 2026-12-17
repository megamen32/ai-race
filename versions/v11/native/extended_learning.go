package main

import (
	"fmt"
	"math"
)

func extendedExperiment(invested []float64, wide []Extended, i int) Extended {
	if wide != nil {
		return wide[i]
	}
	return extended(invested[i])
}
func rememberedExperiment(s SimulationState, c, i int) Extended {
	return extendedExperiment(s.LastAutonomousInvested[c], s.ExtendedAutonomousInvested[c], i)
}
func designExtendedReturnReports(returns, invested []float64, wide []Extended, followed []bool, observer int, bias, sigma float64) (returnReportDesign, error) {
	if wide == nil {
		return designReturnReports(returns, invested, followed, observer, bias, sigma)
	}
	var out returnReportDesign
	n := len(returns)
	if len(invested) != n || len(wide) != n || len(followed) != n || observer < -1 || observer >= n || !stateFinite(bias) || !stateFinite(sigma) || sigma < 0 {
		return out, fmt.Errorf("invalid extended return report inputs")
	}
	out.baseline = make([]float64, n)
	totals := [2]Extended{}
	for i, r := range returns {
		if !stateFinite(r) || !wide[i].Valid() || wide[i].Float64() != invested[i] {
			return out, fmt.Errorf("invalid extended realized experiment projection")
		}
		if wide[i].Positive() {
			out.baseline[i] = r
			k := 0
			if followed[i] {
				k = 1
			}
			totals[k] = totals[k].Add(wide[i])
		}
	}
	if !totals[0].Positive() || !totals[1].Positive() {
		for i := range out.baseline {
			if i != observer {
				out.baseline[i] = 0
			}
		}
		return out, nil
	}
	out.available = true
	out.weights = make([]float64, n)
	for i, w := range wide {
		if !w.Positive() {
			continue
		}
		k, sign := 0, -1.
		if followed[i] {
			k, sign = 1, 1
		}
		out.weights[i] = sign * w.Div(totals[k]).Float64()
		if i != observer {
			out.varianceWeight += out.weights[i] * out.weights[i]
		}
	}
	if out.varianceWeight <= 0 {
		return returnReportDesign{}, fmt.Errorf("extended comparison has no independent observed counterpart")
	}
	return out, nil
}
func ObservedExtendedReturnReports(returns, invested []float64, wide []Extended, followed []bool, observer int, bias, sigma float64, address RandomAddress) ([]float64, float64, bool, error) {
	if wide == nil {
		return ObservedReturnReports(returns, invested, followed, observer, bias, sigma, address)
	}
	channel, err := designExtendedReturnReports(returns, invested, wide, followed, observer, bias, sigma)
	if err != nil {
		return nil, 0, false, err
	}
	if !channel.available {
		return channel.baseline, 0, false, nil
	}
	for i := range channel.baseline {
		if i == observer || !wide[i].Positive() {
			continue
		}
		a := address
		a.Index = uint64(i)
		channel.baseline[i] += bias*channel.weights[i]/channel.varianceWeight + sigma*AddressedNormal(a)/math.Sqrt(channel.varianceWeight)
	}
	advantage := returnReportAdvantage(channel.weights, channel.baseline)
	if !stateFinite(advantage) {
		return nil, 0, false, fmt.Errorf("nonfinite extended observed advantage")
	}
	return channel.baseline, advantage, true, nil
}
func ObservedExtendedReturnLogLikelihood(returns, invested []float64, wide []Extended, followed []bool, observer int, bias, sigma float64, reports []float64, advantage float64, available bool) (float64, error) {
	if wide == nil {
		return ObservedReturnLogLikelihood(returns, invested, followed, observer, bias, sigma, reports, advantage, available)
	}
	channel, err := designExtendedReturnReports(returns, invested, wide, followed, observer, bias, sigma)
	if err != nil {
		return 0, err
	}
	if len(reports) != len(returns) || !stateFinite(advantage) {
		return 0, fmt.Errorf("invalid extended report packet")
	}
	if available != channel.available || advantage != returnReportAdvantage(channel.weights, reports) {
		return math.Inf(-1), nil
	}
	likelihood := 0.
	for i, value := range reports {
		if !stateFinite(value) {
			return 0, fmt.Errorf("nonfinite extended report")
		}
		mean := channel.baseline[i]
		noisy := available && i != observer && wide[i].Positive()
		if noisy {
			mean += bias * channel.weights[i] / channel.varianceWeight
		}
		if !stateFinite(mean) {
			return 0, fmt.Errorf("nonfinite extended report mean")
		}
		if !noisy || sigma == 0 {
			if value != mean {
				return math.Inf(-1), nil
			}
			continue
		}
		scale := math.Sqrt(channel.varianceWeight)
		z := ((value - mean) / sigma) * scale
		likelihood += -.5*z*z - math.Log(sigma) + math.Log(scale) - .5*math.Log(2*math.Pi)
	}
	return likelihood, nil
}
func updateExtendedHolderMemory(h Holder, old Holder, result InvestmentCountryResult, i int, m *SimulationModel) Holder {
	if h.Extended == nil {
		return h
	}
	x := *h.Extended
	if h.Person != old.Person {
		x.LastInvested = Extended{}
		x.OwnInvestment = [3]Extended{}
	}
	for d := 0; d < 3; d++ {
		if m.MechanismMask&4 != 0 {
			invested := extended(result.InvestedByDirection[i][d])
			if result.ExtendedInvestedByDirection != nil {
				invested = result.ExtendedInvestedByDirection[i][d]
			}
			x.Exposure[d] = x.Exposure[d].Scale(1 - m.Param("beneficiary_decay")).Add(invested.Scale(m.Param("beneficiary_creation")))
		} else {
			x.Exposure[d] = Extended{}
		}
	}
	return withOwnership(h, x)
}
