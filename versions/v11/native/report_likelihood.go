package main

import (
	"fmt"
	"math"
)

// ObservedReturnLogLikelihood scores one prepared report packet against a
// candidate's latent history of experiments. Availability, exact own returns,
// zero-noise reports and the packet's derived contrast are support conditions.
// The contrast receives no second likelihood factor.
func ObservedReturnLogLikelihood(returns, invested []float64, followed []bool, observer int, bias, sigma float64, reports []float64, advantage float64, available bool) (float64, error) {
	channel, err := designReturnReports(returns, invested, followed, observer, bias, sigma)
	if err != nil {
		return 0, err
	}
	if len(reports) != len(returns) || !mechFinite(advantage) {
		return 0, fmt.Errorf("invalid observed report packet")
	}
	for _, value := range reports {
		if !mechFinite(value) {
			return 0, fmt.Errorf("nonfinite observed report")
		}
	}
	if available != channel.available || advantage != returnReportAdvantage(channel.weights, reports) {
		return math.Inf(-1), nil
	}
	logLikelihood := 0.
	for i, value := range reports {
		mean := channel.baseline[i]
		noisy := available && i != observer && invested[i] > 0
		if noisy {
			mean += bias * channel.weights[i] / channel.varianceWeight
		}
		if !mechFinite(mean) {
			return 0, fmt.Errorf("nonfinite report mean")
		}
		if !noisy || sigma == 0 {
			if value != mean {
				return math.Inf(-1), nil
			}
			continue
		}
		scale := math.Sqrt(channel.varianceWeight)
		z := ((value - mean) / sigma) * scale
		logLikelihood += -.5*z*z - math.Log(sigma) + math.Log(scale) - .5*math.Log(2*math.Pi)
	}
	return logLikelihood, nil
}
