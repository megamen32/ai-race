package main

import (
	"fmt"
	"math"
)

type UtilityNormalization struct {
	InitialScale float64 `json:"initial_scale"`
	LogGrowth    float64 `json:"log_growth"`
}

// FrozenUtilityNormalization implements the user's explicit Step1 amendment.
// The curve is common to all countries/worlds/institutions and never follows
// a country's endogenous GDP. 615.394 is one fixed inherited US project budget.
func FrozenUtilityNormalization() UtilityNormalization {
	return UtilityNormalization{InitialScale: 615.394, LogGrowth: .01 / (1 - .65)}
}

// MoneyFlowUtility handles ALL cash-equivalent private utility once. Fiscal
// transfers/compensations/rents must already have named payers and recipients.
// Office, influence and attachment cash equivalents enter the same numerator.
// beta is deliberately absent: the continuation solver discounts exactly once.
// globalYear is never reset on an intervention branch or a doubled-H audit.
func MoneyFlowUtility(totalMoney float64, globalYear int, n UtilityNormalization) (float64, error) {
	if !mechFinite(totalMoney) || !mechFinite(n.InitialScale) || n.InitialScale <= 0 || !mechFinite(n.LogGrowth) || n.LogGrowth < 0 || globalYear < 0 {
		return 0, fmt.Errorf("invalid monetary utility or common numeraire")
	}
	result := (totalMoney / n.InitialScale) * math.Exp(-n.LogGrowth*float64(globalYear))
	if !mechFinite(result) {
		return 0, fmt.Errorf("nonfinite deflated utility")
	}
	return result, nil
}
