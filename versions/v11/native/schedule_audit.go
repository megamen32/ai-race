package main

import "fmt"

type ScheduledTailDiscount struct {
	Discount                    float64               `json:"discount"`
	Certificate                 TailCertificate       `json:"certificate"`
	UtilityCoefficient          float64               `json:"utility_coefficient"`
	Stopping                    []TailStoppingReceipt `json:"stopping"`
	ScheduleRepresentableAtStop []bool                `json:"schedule_representable_at_stop"`
}

type ScheduledTailAudit struct {
	Schema                 string                  `json:"schema"`
	Schedule               EconomicScheduleReceipt `json:"schedule"`
	Discounts              []ScheduledTailDiscount `json:"discounts"`
	GFinitePassed          bool                    `json:"g_finite_passed"`
	ScientificRunAvailable bool                    `json:"scientific_run_available"`
	Remaining              []string                `json:"remaining"`
}

func AuditScheduledTail(input FrozenEconomicInput) (ScheduledTailAudit, error) {
	out := ScheduledTailAudit{Schema: "ai-race-v11-scheduled-tail-audit/1", Remaining: []string{
		"complete political transition-domain certification",
		"conditional information and two independently validated continuation fits",
		"full solver numerical audit and qualifying benchmark before the scientific study",
	}}
	model, receipt, err := BindInheritedEconomicSchedules(input.Model)
	if err != nil {
		return out, err
	}
	out.Schedule = receipt
	for _, beta := range []float64{.9, .97, .995} {
		model.Discount = beta
		certificate, err := CertifyEconomyTail(input.Initial, &model, TailAssumptions{.06, .01, 615.394, 1. / 35, 1.5})
		if err != nil {
			return out, err
		}
		coefficient, err := certificate.UtilityCoefficient(TailUtilityAssumptions{1, .2, 3})
		if err != nil {
			return out, err
		}
		row := ScheduledTailDiscount{Discount: beta, Certificate: certificate, UtilityCoefficient: coefficient}
		for _, now := range []int{0, 60, 120} {
			stop, err := certificate.TailStoppingYear(now, beta, coefficient, .005)
			if err != nil {
				return out, fmt.Errorf("discount%g year%d: %w", beta, now, err)
			}
			row.Stopping = append(row.Stopping, stop)
			_, err = EconomicScheduleAt(&model, stop.GlobalStart)
			row.ScheduleRepresentableAtStop = append(row.ScheduleRepresentableAtStop, err == nil)
		}
		out.Discounts = append(out.Discounts, row)
	}
	return out, nil
}
