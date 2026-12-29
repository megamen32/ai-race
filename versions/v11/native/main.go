package main

import (
	"encoding/json"
	"fmt"
	"io"
	"os"
)

type FrozenEconomicInput struct {
	Initial Economy      `json:"initial"`
	Model   EconomyModel `json:"model"`
}
type DiscountEnvelopeAudit struct {
	Discount           float64         `json:"discount"`
	Certificate        TailCertificate `json:"certificate"`
	UtilityCoefficient float64         `json:"utility_coefficient"`
	Tail               TailSeriesBound `json:"tail"`
}
type GrowthEnvelopeAudit struct {
	Schema                 string                  `json:"schema"`
	Scope                  string                  `json:"scope"`
	GFinitePassed          bool                    `json:"g_finite_passed"`
	ContinuationPassed     bool                    `json:"continuation_passed"`
	RefinementPassed       bool                    `json:"refinement_passed"`
	TransitionDomainStatus string                  `json:"transition_domain_status"`
	FiscalRule             string                  `json:"fiscal_rule"`
	Discounts              []DiscountEnvelopeAudit `json:"discounts"`
}

func AuditFrozenEconomicInput(input FrozenEconomicInput) (GrowthEnvelopeAudit, error) {
	out := GrowthEnvelopeAudit{Schema: "ai-race-v11-growth-envelope-audit/1", Scope: "conditional summable utility-growth envelope including cash-funded domestic debt and arrears; neither a complete political transition-domain certificate nor a fitted-continuation accuracy claim", TransitionDomainStatus: "approved domestic cash/arrears rule implemented; full political transition closure and calibrated decision integration remain required", FiscalRule: DomesticFundingContract}
	for _, beta := range []float64{.9, .97, .995} {
		model := input.Model
		model.Discount = beta
		certificate, err := CertifyEconomyTail(input.Initial, &model, TailAssumptions{SupplyLogGrowth: .06, ExogenousLogGrowth: .01, ReferenceBudget: 615.394, ReferenceLogGrowth: 1. / 35, MaxCompetence: 1.5})
		if err != nil {
			return out, err
		}
		// Grid maxima: all cash is in one prefunded ledger, attachment<=.2,
		// influence<=2 and office<=1 in common initial-budget units.
		coefficient, err := certificate.UtilityCoefficient(TailUtilityAssumptions{AbsoluteCashWeight: 1, AttachmentPerHistoricalInvestment: .2, OtherBoundedUtility: 3})
		if err != nil {
			return out, err
		}
		tail, err := certificate.DiscountedTailBound(60, beta, coefficient)
		if err != nil {
			return out, err
		}
		out.Discounts = append(out.Discounts, DiscountEnvelopeAudit{beta, certificate, coefficient, tail})
	}
	return out, nil
}

func RunNativeCommand(args []string, in io.Reader, out, errors io.Writer) int {
	if len(args) != 1 {
		fmt.Fprintln(errors, "usage: v11-native audit-economy < economic-input.json; or v11-native capabilities")
		return 2
	}
	switch args[0] {
	case "run-evaluated-path":
		var request EvaluatedPathRequest
		decoder := json.NewDecoder(io.LimitReader(in, 64<<20))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&request); err != nil {
			fmt.Fprintln(errors, err)
			return 2
		}
		var extra any
		if err := decoder.Decode(&extra); err != io.EOF {
			fmt.Fprintln(errors, "exactly one evaluated-path request required")
			return 2
		}
		report, cause := RunEvaluatedPath(request)
		if err := json.NewEncoder(out).Encode(report); err != nil {
			fmt.Fprintln(errors, err)
			return 1
		}
		if cause != nil {
			fmt.Fprintln(errors, cause)
			return 1
		}
		return 0
	case "inspect-numerical-policy":
		var request struct {
			Policy            NumericalPolicySource
			BehavioralHorizon int
		}
		decoder := json.NewDecoder(io.LimitReader(in, 1<<20))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&request); err != nil {
			fmt.Fprintln(errors, err)
			return 2
		}
		var extra any
		if err := decoder.Decode(&extra); err != io.EOF {
			fmt.Fprintln(errors, "exactly one source-bound policy request required")
			return 2
		}
		model := SimulationModel{Normalization: FrozenUtilityNormalization(), Parameters: map[string]float64{"H": float64(request.BehavioralHorizon)}}
		provider, err := LoadNumericalPolicy(&model, request.Policy)
		if err != nil {
			fmt.Fprintln(errors, err)
			return 2
		}
		if err = json.NewEncoder(out).Encode(struct {
			ProviderID string
			Scientific bool
		}{provider.ID, false}); err != nil {
			fmt.Fprintln(errors, err)
			return 1
		}
		return 0
	case "audit-opening-conditional":
		var request OpeningAuditRequest
		decoder := json.NewDecoder(io.LimitReader(in, 64<<20))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&request); err != nil {
			fmt.Fprintln(errors, err)
			return 2
		}
		var extra any
		if err := decoder.Decode(&extra); err != io.EOF {
			fmt.Fprintln(errors, "exactly one opening component audit request required")
			return 2
		}
		report, cause := RunOpeningConditionalAudit(request)
		if err := json.NewEncoder(out).Encode(report); err != nil {
			fmt.Fprintln(errors, err)
			return 1
		}
		if cause != nil {
			fmt.Fprintln(errors, cause)
			return 1
		}
		return 0
	case "train-conditional-path":
		var request ConditionalTrainingRequest
		decoder := json.NewDecoder(io.LimitReader(in, 64<<20))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&request); err != nil {
			fmt.Fprintln(errors, err)
			return 2
		}
		var extra any
		if err := decoder.Decode(&extra); err != io.EOF {
			fmt.Fprintln(errors, "exactly one conditional training request required")
			return 2
		}
		report, cause := GenerateConditionalTrainingPath(request)
		if err := json.NewEncoder(out).Encode(report); err != nil {
			fmt.Fprintln(errors, err)
			return 1
		}
		if cause != nil {
			fmt.Fprintln(errors, cause)
			return 1
		}
		return 0
	case "predict-value-forest":
		var request struct {
			Artifact ValueForestArtifact
			Features [][]float64
		}
		decoder := json.NewDecoder(io.LimitReader(in, 64<<20))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&request); err != nil {
			fmt.Fprintln(errors, err)
			return 2
		}
		var extra any
		if err := decoder.Decode(&extra); err != io.EOF {
			fmt.Fprintln(errors, "exactly one development predictor request required")
			return 2
		}
		forest, err := FreezeValueForest(request.Artifact)
		if err != nil {
			fmt.Fprintln(errors, err)
			return 2
		}
		values := make([]float64, len(request.Features))
		for i, features := range request.Features {
			values[i], err = forest.predictFeatures(features)
			if err != nil {
				fmt.Fprintln(errors, err)
				return 2
			}
		}
		if err := json.NewEncoder(out).Encode(struct {
			Scientific bool
			Values     []float64
		}{false, values}); err != nil {
			fmt.Fprintln(errors, err)
			return 1
		}
		return 0
	case "train-value-path":
		var request ContinuationTrainingRequest
		decoder := json.NewDecoder(io.LimitReader(in, 64<<20))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&request); err != nil {
			fmt.Fprintln(errors, err)
			return 2
		}
		var extra any
		if err := decoder.Decode(&extra); err != io.EOF {
			fmt.Fprintln(errors, "exactly one independent training request required")
			return 2
		}
		report, cause := GenerateContinuationTrainingPath(request)
		// Preserve an explicit failed-prefix receipt; never drop a numerical
		// failure or use its incomplete rows as zero-valued training targets.
		if err := json.NewEncoder(out).Encode(report); err != nil {
			fmt.Fprintln(errors, err)
			return 1
		}
		if cause != nil {
			fmt.Fprintln(errors, cause)
			return 1
		}
		return 0
	case "capabilities":
		value := map[string]any{"schema": "ai-race-v11-native-capabilities/1", "scope": "component_audit", "commands": []string{"audit-economy", "audit-scheduled-tail", "audit-domain-path", "train-value-path", "train-conditional-path", "audit-opening-conditional", "predict-value-forest", "inspect-numerical-policy", "run-evaluated-path", "capabilities"}, "scientific_run_available": false, "complete_solver_benchmark_available": false, "fiscal_rule": DomesticFundingContract, "fiscal_metric_columns": 255, "annual_component_adapter_available": true, "conditional_private_value_provider_available": true, "rollout_decision_development_mode_available": true, "control_width_contract": ControlWidthContract, "control_width_endpoints_per_country": 61, "control_floor": 0., "production_posterior_calibrated": SimulationPosteriorStatus().PosteriorCalibrated}
		if err := json.NewEncoder(out).Encode(value); err != nil {
			fmt.Fprintln(errors, err)
			return 1
		}
		return 0
	case "audit-domain-path":
		var request DomainProbeRequest
		decoder := json.NewDecoder(io.LimitReader(in, 64<<20))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&request); err != nil {
			fmt.Fprintln(errors, err)
			return 2
		}
		var trailing any
		if err := decoder.Decode(&trailing); err != io.EOF {
			fmt.Fprintln(errors, "exactly one component request required")
			return 2
		}
		report, err := AuditDomainPath(request)
		if err != nil {
			fmt.Fprintln(errors, err)
			return 2
		}
		if err := json.NewEncoder(out).Encode(report); err != nil {
			fmt.Fprintln(errors, err)
			return 1
		}
		return 0
	case "run-batch":
		fmt.Fprintln(errors, "scientific or full-solver batch refused: calibrated production posterior/history filtering, full political transition-domain closure and numerical continuation/refinement gates are not complete; the annual component adapter and fiscal tests are not a substitute")
		return 2
	case "audit-economy", "audit-scheduled-tail":
		var input FrozenEconomicInput
		decoder := json.NewDecoder(io.LimitReader(in, 64<<20))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&input); err != nil {
			fmt.Fprintln(errors, err)
			return 2
		}
		var trailing any
		if err := decoder.Decode(&trailing); err != io.EOF {
			fmt.Fprintln(errors, "exactly one frozen economic input object is required")
			return 2
		}
		var report any
		var err error
		if args[0] == "audit-scheduled-tail" {
			report, err = AuditScheduledTail(input)
		} else {
			report, err = AuditFrozenEconomicInput(input)
		}
		if err != nil {
			fmt.Fprintln(errors, err)
			return 2
		}
		encoder := json.NewEncoder(out)
		encoder.SetIndent("", "  ")
		if err = encoder.Encode(report); err != nil {
			fmt.Fprintln(errors, err)
			return 1
		}
		return 0
	default:
		fmt.Fprintf(errors, "unsupported native command: %s\n", args[0])
		return 2
	}
}

func main() { os.Exit(RunNativeCommand(os.Args[1:], os.Stdin, os.Stdout, os.Stderr)) }
