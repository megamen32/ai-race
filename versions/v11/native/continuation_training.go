package main

import (
	"fmt"
	"math"
	"sort"
	"strconv"
	"time"
)

const ContinuationTrainingSchema = "ai-race-v11/continuation-training/1"

type ContinuationTrainingRequest struct {
	Schema, CaseID, WorldID, PathID, Split string
	Width                                  int
	Rule                                   Institution
	Widths                                 *[3]int
	Institutions                           *[3]Institution
	Economic                               FrozenEconomicInput
	Parameters                             map[string]float64
	ObservationYears                       []int
	Provider                               string
	Iteration                              int
	PolicySource                           *NumericalPolicySource
}
type ContinuationTrainingRow struct {
	Year, Country, Actor                            int
	Owner, Person                                   uint64
	InformationKey                                  string
	Features                                        []float64
	Value, CurrentUtility, Potential, ResidualScale float64
}
type ContinuationUsageRounding struct {
	Year, Country int
	Rounding      ControlUsageRounding
}
type ContinuationTrainingResult struct {
	Schema, Scope, CaseID, WorldID, PathID, Split, Namespace, Provider, Status, Failure, FeatureSchema, Termination string
	Scientific, FullSolverBenchmark, PosteriorCalibrated                                                            bool
	Width, CompletedYears, FailureYear, BehavioralHorizon                                                           int
	EffectiveWidths                                                                                                 [3]int
	Seconds, Discount, SurvivalProbability, UtilityCoefficient                                                      float64
	Tail                                                                                                            TailStoppingReceipt
	FeatureNames                                                                                                    []string
	Rows                                                                                                            []ContinuationTrainingRow
	YearSeconds                                                                                                     []float64
	ValueCalls                                                                                                      int64
	MaximumFiscalResidual                                                                                           float64
	UsageRounding                                                                                                   []ContinuationUsageRounding `json:",omitempty"`
}
type continuationTrainingYear struct {
	utility                [3][]float64
	persons                [3][]uint64
	baseline, nextBaseline [3][]float64
	survival               float64
}

// Geometric randomized termination integrates discounted infinite utility
// without treating the report boundary or the policy lookahead as death.
// E[1{survive to k}/q^k]=1. With q=(1+beta)/2>beta^2 and the certified
// polynomial normalized-flow envelope, the estimator has finite second moment.
// An independently certified distant cutoff bounds its remaining mean bias.
func ContinuationSurvivalProbability(beta float64) (float64, error) {
	if err := gameDiscount(beta); err != nil {
		return 0, err
	}
	if beta <= 0 {
		return 0, fmt.Errorf("randomized continuation needs positive discount")
	}
	return (1 + beta) / 2, nil
}

func continuationTrainingReturns(years []continuationTrainingYear, beta float64) ([][3][]float64, error) {
	if err := gameDiscount(beta); err != nil {
		return nil, err
	}
	result := make([][3][]float64, len(years))
	for y := len(years) - 1; y >= 0; y-- {
		row := years[y]
		if !gameFinite(row.survival) || row.survival <= 0 || row.survival > 1 {
			return nil, fmt.Errorf("invalid independent continuation survival probability")
		}
		for c := 0; c < 3; c++ {
			if len(row.utility[c]) != len(row.persons[c]) {
				return nil, fmt.Errorf("continuation utilities lost their person identity")
			}
			result[y][c] = make([]float64, len(row.utility[c]))
			if (row.baseline[c] != nil && len(row.baseline[c]) != len(row.utility[c])) ||
				(row.nextBaseline[c] != nil && len(row.nextBaseline[c]) != len(row.utility[c])) {
				return nil, fmt.Errorf("continuation control-variate dimensions differ")
			}
			for i, flow := range row.utility[c] {
				if !gameFinite(flow) || row.persons[c][i] == 0 {
					return nil, fmt.Errorf("nonfinite or anonymous continuation flow")
				}
				nextBase := 0.
				if row.nextBaseline[c] != nil {
					nextBase = row.nextBaseline[c][i]
				}
				value := flow + beta*nextBase
				if y+1 < len(years) {
					if len(years[y+1].persons[c]) != len(row.persons[c]) {
						return nil, fmt.Errorf("ownership rows changed during continuation")
					}
					if row.persons[c][i] == years[y+1].persons[c][i] {
						value += beta / row.survival * (result[y+1][c][i] - nextBase)
					} else if nextBase != 0 {
						return nil, fmt.Errorf("predecessor's control variate contains a successor's income")
					}
				}
				if !gameFinite(value) {
					return nil, fmt.Errorf("nonfinite randomized continuation return")
				}
				result[y][c][i] = value
			}
		}
	}
	return result, nil
}

// This public-state potential is a variance control, not a claimed terminal
// value or a behavioral assumption. Its Bellman difference is estimated too:
// V0 + sum beta^k (u_k + beta V0_next - V0_current) equals true policy value.
func bootstrapContinuationPotential(s SimulationState, m *SimulationModel, c, actor int) (float64, error) {
	p := s.Countries[c]
	beta := m.Param("discount")
	income := p.Holders[actor].Control * math.Max(0, 1-m.Economy.Country[c][EconOrdinary]-2*m.Economy.Constants[EconFund]) * EconomicOutput(s.Economy, c, s.Year, &m.Economy)
	cash, err := MoneyFlowUtility(income, s.Year, m.Normalization)
	if err != nil {
		return 0, err
	}
	power := m.Param("influence") * p.Holders[actor].Control
	if p.Leader == actor {
		power += m.Param("office_value")
	}
	office, err := MoneyFlowUtility(m.Normalization.InitialScale*power, s.Year, m.Normalization)
	if err != nil {
		return 0, err
	}
	value := cash/(1-beta) + office/(1-beta*math.Exp(-m.Normalization.LogGrowth))
	if !gameFinite(value) {
		return 0, fmt.Errorf("nonfinite public-state variance-control potential")
	}
	return value, nil
}

func bootstrapTrainingProvider() AnnualValueProvider {
	return AnnualValueProvider{ID: "bootstrap-indifference-v1-not-private-value-estimates", immutableViews: true, proposerScreen: true,
		Investment: func(PlannerObservation, InvestmentAction, AnnualInvestmentValueContext) (float64, error) {
			return 0, nil
		},
		Power: func(PlannerObservation, PowerMove, PowerValueContext) (float64, error) { return 0, nil }}
}

// An admissible information-respecting starting strategy for policy iteration.
// These ordinal scores are NOT private utilities. Its evaluation targets are
// still actual approved monetary utilities from the complete transition.
// Public/private observation keys are allowed; actual future RNG addresses,
// hidden state and regime labels never enter this exploratory strategy.
func bootstrapExplorationProvider() AnnualValueProvider {
	score := func(view PlannerObservation, candidate string) (float64, error) {
		if len(view.InformationKey) != 64 || candidate == "" {
			return 0, fmt.Errorf("exploratory policy needs an observed information key and disclosed action")
		}
		return 2*AddressedUniform(RandomAddress{Namespace: "ai-race-v11/development-policy-exploration/1", World: view.InformationKey, Event: candidate}) - 1, nil
	}
	return AnnualValueProvider{ID: "bootstrap-observation-exploration-v1-not-private-value-estimates", immutableViews: true, proposerScreen: true,
		Investment: func(view PlannerObservation, _ InvestmentAction, c AnnualInvestmentValueContext) (float64, error) {
			return score(view, c.CandidateID)
		},
		Power: func(view PlannerObservation, _ PowerMove, c PowerValueContext) (float64, error) {
			return score(view, c.CandidateID)
		}}
}

// This produces independent development labels under an explicitly identified
// bootstrap policy. It does not calibrate that policy, solve private incentives,
// pass the production gate, select a winning rule or estimate a regime effect.
func GenerateContinuationTrainingPath(request ContinuationTrainingRequest) (ContinuationTrainingResult, error) {
	r := ContinuationTrainingResult{Schema: ContinuationTrainingSchema, Scope: "independent development labels for conditional infinite-utility fitting; bootstrap actions are not a solution of private incentives",
		CaseID: request.CaseID, WorldID: request.WorldID, PathID: request.PathID, Split: request.Split, Width: request.Width, FeatureSchema: PermittedFeatureSchema, Status: "open", FailureYear: -1}
	started := time.Now()
	fail := func(year int, err error) (ContinuationTrainingResult, error) {
		r.Status, r.Failure, r.FailureYear = "failed", err.Error(), year
		r.Seconds = time.Since(started).Seconds()
		return r, err
	}
	if request.Schema != ContinuationTrainingSchema || request.CaseID == "" || request.WorldID == "" || request.Width < 2 || request.Width > 20 ||
		(request.Split != "fit0" && request.Split != "fit1" && request.Split != "holdout") ||
		(request.Provider != "bootstrap_indifference_v1" && request.Provider != "bootstrap_exploration_v1" && request.Provider != "conditional_private_value_v1") || len(request.ObservationYears) == 0 {
		return fail(-1, fmt.Errorf("training requires explicit independent fit/holdout provenance, widths2..20, observation years and named bootstrap scope"))
	}
	path, err := strconv.ParseUint(request.PathID, 10, 64)
	if err != nil || strconv.FormatUint(path, 10) != request.PathID {
		return fail(-1, fmt.Errorf("canonical unsigned training path ID required"))
	}
	years := simulationCopySlice(request.ObservationYears)
	sort.Ints(years)
	observed := map[int]bool{}
	for _, year := range years {
		if year < 0 || year > 120 || observed[year] {
			return fail(-1, fmt.Errorf("training observation years must be distinct and in0..120"))
		}
		observed[year] = true
	}
	if err = request.Rule.Validate(); err != nil {
		return fail(-1, err)
	}
	economic, _, err := BindInheritedEconomicSchedules(request.Economic.Model)
	if err != nil {
		return fail(-1, err)
	}
	parameters := map[string]float64{}
	for key, v := range request.Parameters {
		parameters[key] = v
	}
	beta := parameters["discount"]
	q, err := ContinuationSurvivalProbability(beta)
	if err != nil {
		return fail(-1, err)
	}
	if !plannerHorizon(int(parameters["H"]), false) || float64(int(parameters["H"])) != parameters["H"] {
		return fail(-1, fmt.Errorf("explicit behavioral horizon6/12/24 required"))
	}
	model := SimulationModel{Economy: economic, Parameters: parameters, Normalization: FrozenUtilityNormalization(), WorldID: request.WorldID, Years: 60, MechanismMask: 63, LeaderPerfectCountry: -1}
	r.BehavioralHorizon = int(parameters["H"])
	certificateModel := economic
	certificateModel.Discount = beta
	certificate, err := CertifyEconomyTail(request.Economic.Initial, &certificateModel, TailAssumptions{.06, .01, model.Normalization.InitialScale, model.Normalization.LogGrowth, 1.5})
	if err != nil {
		return fail(-1, err)
	}
	coefficient, err := certificate.UtilityCoefficient(TailUtilityAssumptions{1, parameters["attachment_cost"], parameters["influence"] + parameters["office_value"]})
	if err != nil {
		return fail(-1, err)
	}
	lastObservation := years[len(years)-1]
	stop, err := certificate.TailStoppingYear(lastObservation, beta, coefficient, 1e-6)
	if err != nil {
		return fail(-1, err)
	}
	r.Discount, r.SurvivalProbability, r.UtilityCoefficient, r.Tail = beta, q, coefficient, stop
	source := NumericalPolicySource{Kind: "bootstrap_indifference_v1"}
	suffix := "bootstrap-v1"
	if request.Provider == "bootstrap_exploration_v1" {
		source.Kind = request.Provider
		suffix = "exploration-v1"
	}
	if request.Provider == "conditional_private_value_v1" {
		if request.PolicySource == nil || request.PolicySource.Kind != request.Provider || request.Iteration < 1 || request.Iteration > GamePolicyIterationCap {
			return fail(-1, fmt.Errorf("fitted-policy continuation needs its frozen source and iteration"))
		}
		source = *request.PolicySource
		suffix = "conditional-iteration" + strconv.Itoa(request.Iteration)
	} else if request.PolicySource != nil || request.Iteration != 0 {
		return fail(-1, fmt.Errorf("bootstrap continuation source changed"))
	}
	r.Namespace = NumericTrainingNamespace + "continuation/" + request.Split + "/" + suffix
	address := RandomAddress{Namespace: r.Namespace, World: request.WorldID, Path: path}
	widths, rules, err := trainingConfiguration(request.Width, request.Rule, request.Widths, request.Institutions)
	if err != nil {
		return fail(-1, err)
	}
	r.EffectiveWidths = widths
	state, err := InitializeSimulation(request.Economic.Initial, widths, rules, &model, address)
	if err != nil {
		return fail(-1, err)
	}
	provider, err := LoadNumericalPolicy(&model, source)
	if err != nil {
		return fail(-1, err)
	}
	r.Provider = provider.ID
	options := AnnualOptions{Mode: AnnualComponentMode, Address: address, Provider: provider, DynamicAmendments: true}
	var ledger []continuationTrainingYear
	for year := 0; year < stop.GlobalStart; year++ {
		begin := time.Now()
		step, cause := AdvanceSimulationYear(state, &model, options)
		r.YearSeconds = append(r.YearSeconds, time.Since(begin).Seconds())
		for _, receipt := range step.InvestmentDecisions {
			r.ValueCalls += int64(receipt.ValueCalls)
		}
		for _, receipt := range step.Power {
			r.ValueCalls += int64(receipt.ValueCalls)
		}
		if step.InvestmentCompleted {
			r.MaximumFiscalResidual = math.Max(r.MaximumFiscalResidual, step.Investment.Physical.FiscalError)
		}
		if cause != nil {
			return fail(year, cause)
		}
		if !step.NextReady || step.Scientific {
			return fail(year, fmt.Errorf("training path was misclassified or did not complete"))
		}
		survival := q
		if year < lastObservation {
			survival = 1
		}
		entry := continuationTrainingYear{utility: step.Utility, persons: step.UtilityPersons, survival: survival}
		for c, p := range step.Prepared.Countries {
			entry.baseline[c], entry.nextBaseline[c] = make([]float64, len(p.Holders)), make([]float64, len(p.Holders))
			for actor, h := range p.Holders {
				base, e := bootstrapContinuationPotential(step.Prepared, &model, c, actor)
				if e != nil {
					return fail(year, e)
				}
				entry.baseline[c][actor] = base
				// At the distant deterministic cutoff the true utility tail
				// is omitted under its explicit certificate, not bootstrapped.
				if year+1 < stop.GlobalStart && step.Next.Countries[c].Holders[actor].Person == h.Person {
					next, e := bootstrapContinuationPotential(step.Next, &model, c, actor)
					if e != nil {
						return fail(year, e)
					}
					entry.nextBaseline[c][actor] = next
				}
			}
		}
		ledger = append(ledger, entry)
		if observed[year] {
			for c, p := range step.Prepared.Countries {
				draw := address
				draw.Year = year
				draw.Country = c
				draw.Event = "training-observer-selection"
				u := AddressedUniform(draw)
				actor := p.Leader
				if u >= .5 {
					actor = int((u - .5) * 2 * float64(len(p.Holders)-2))
					if actor >= p.Leader {
						actor++
					}
				}
				view, e := ProjectSimulation(step.Prepared, c, actor, "rights")
				if e != nil {
					return fail(year, e)
				}
				features, names, e := PermittedValueFeatures(view, &model)
				if e != nil {
					return fail(year, e)
				}
				if r.FeatureNames == nil {
					r.FeatureNames = names
				} else if len(names) != len(r.FeatureNames) {
					return fail(year, fmt.Errorf("training feature schema changed"))
				}
				h := p.Holders[actor]
				potential := entry.baseline[c][actor]
				r.Rows = append(r.Rows, ContinuationTrainingRow{Year: year, Country: c, Actor: actor, Owner: h.ID, Person: h.Person, InformationKey: view.InformationKey, Features: features, CurrentUtility: step.Utility[c][actor], Potential: potential, ResidualScale: math.Max(1, math.Abs(potential))})
			}
		}
		for c, transfer := range step.Next.LastControlTransfers {
			for _, rounding := range transfer.UsageSubnormalResiduals {
				r.UsageRounding = append(r.UsageRounding, ContinuationUsageRounding{Year: year, Country: c, Rounding: rounding})
			}
		}
		state = step.Next
		r.CompletedYears++
		draw := address
		draw.Year = year
		draw.Event = "independent-continuation-roulette"
		if survival < 1 && AddressedUniform(draw) >= survival {
			r.Termination = "independent_randomized_termination"
			break
		}
	}
	if r.Termination == "" {
		r.Termination = "certified_absolute_tail_error_cutoff"
	}
	returns, err := continuationTrainingReturns(ledger, beta)
	if err != nil {
		return fail(r.CompletedYears, err)
	}
	for i := range r.Rows {
		row := &r.Rows[i]
		row.Value = returns[row.Year][row.Country][row.Actor]
	}
	r.Status = "complete"
	r.Seconds = time.Since(started).Seconds()
	return r, nil
}
