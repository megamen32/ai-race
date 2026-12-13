package main

import (
	"fmt"
	"math"
)

// ContinuationAudit is an admissibility check, not an equilibrium certificate.
// A lower bound can prove divergence; it cannot prove the whole game's tail
// finite. In particular a finite-state solver cannot certify unbounded money.
type ContinuationAudit struct {
	Discount                       float64 `json:"discount"`
	BaseLogGrowth                  float64 `json:"base_log_growth"`
	CapitalElasticity              float64 `json:"capital_elasticity"`
	NumeraireLogGrowth             float64 `json:"numeraire_log_growth"`
	ElementaryRatio                float64 `json:"elementary_ratio"`
	BalancedGrowthRatio            float64 `json:"balanced_growth_ratio"`
	BalancedGrowthDiscountBoundary float64 `json:"balanced_growth_discount_boundary"`
	CertifiedFinite                bool    `json:"certified_finite"`
	Status                         string  `json:"status"`
	Reason                         string  `json:"reason"`
}

// AuditMoneyContinuation checks the inherited no-project, constant-frontier
// admissible path. Ordinary investment .20Y, depreciation .04K and K0=5Y0
// imply K never falls below K0 when base growth is nonnegative. Hence cash
// contains a positive multiple of exp(g*t). With positive ordinary investment
// the asymptotic constant-frontier output growth is g/(1-capitalElasticity).
// The exact economic inputs and proof are recorded in the accompanying audit.
// NumeraireLogGrowth changes preferences over time; the caller must explicitly
// supply it. Zero preserves the approved initial-budget monetary normalization.
func AuditMoneyContinuation(discount, baseLogGrowth, capitalElasticity, numeraireLogGrowth float64) (ContinuationAudit, error) {
	values := []float64{discount, baseLogGrowth, capitalElasticity, numeraireLogGrowth}
	for _, v := range values {
		if math.IsNaN(v) || math.IsInf(v, 0) {
			return ContinuationAudit{}, fmt.Errorf("finite continuation parameters required")
		}
	}
	if discount <= 0 || discount >= 1 || baseLogGrowth < 0 || capitalElasticity < 0 || capitalElasticity >= 1 || numeraireLogGrowth < 0 {
		return ContinuationAudit{}, fmt.Errorf("invalid discount, growth, elasticity or explicit numeraire")
	}
	balanced := baseLogGrowth / (1 - capitalElasticity)
	a := ContinuationAudit{
		Discount: discount, BaseLogGrowth: baseLogGrowth, CapitalElasticity: capitalElasticity,
		NumeraireLogGrowth:             numeraireLogGrowth,
		ElementaryRatio:                discount * math.Exp(baseLogGrowth-numeraireLogGrowth),
		BalancedGrowthRatio:            discount * math.Exp(balanced-numeraireLogGrowth),
		BalancedGrowthDiscountBoundary: math.Exp(numeraireLogGrowth - balanced),
		Status:                         "tail_certificate_required",
		Reason:                         "Necessary constant-frontier bounds pass; the full stochastic monetary tail still needs a certificate or an explicit finite-value formulation.",
	}
	if a.ElementaryRatio >= 1 {
		a.Status = "divergent_admissible_path"
		a.Reason = "The discounted monetary terms do not approach zero even on the inherited no-project path; a finite terminal value cannot represent this objective."
	} else if a.BalancedGrowthRatio >= 1 {
		a.Status = "divergent_admissible_path"
		a.Reason = "Ordinary capital accumulation on the constant-frontier path makes discounted monetary terms nonsummable."
	}
	return a, nil
}

// GeometricMoneyTail is an exact reference only for a supplied deterministic
// geometric cash stream. It starts at the next period and does not infer a
// geometric bound for the full model. No truncation or denominator clamping.
func GeometricMoneyTail(currentCash, discount, logGrowth float64) (float64, error) {
	if math.IsNaN(currentCash) || math.IsInf(currentCash, 0) || math.IsNaN(discount) || math.IsNaN(logGrowth) ||
		math.IsInf(discount, 0) || math.IsInf(logGrowth, 0) || discount < 0 || discount >= 1 {
		return 0, fmt.Errorf("invalid geometric continuation")
	}
	q := discount * math.Exp(logGrowth)
	if q >= 1 {
		return 0, fmt.Errorf("divergent geometric monetary tail: ratio %.17g", q)
	}
	result := currentCash * q / (1 - q)
	if math.IsNaN(result) || math.IsInf(result, 0) {
		return 0, fmt.Errorf("nonfinite geometric tail")
	}
	return result, nil
}
