package main

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"math"
	"sort"
	"strconv"
	"time"
)

const ConditionalTrainingSchema = "ai-race-v11/conditional-training/1"

type ConditionalTrainingRequest struct {
	Schema, CaseID, WorldID, PathID, Split, SamplingID                 string
	Width, Iteration, CandidatesPerStage, PathsPerLabel, MaxValueCalls int
	Rule                                                               Institution
	Widths                                                             *[3]int
	Institutions                                                       *[3]Institution
	Economic                                                           FrozenEconomicInput
	Parameters                                                         map[string]float64
	ObservationYears                                                   []int
	FuturePolicy                                                       NumericalPolicySource
	Continuation                                                       FrozenModelFile
	DoubleHorizon                                                      bool
	AuditCheckpoints                                                   bool
	AlternativeContinuation                                            FrozenModelFile
}
type ConditionalTrainingRow struct {
	Key                                                                      TrainingSampleKey
	BaseFeatures, ActionFeatures, BaselineActionFeatures                     []float64
	Potential, Scale, BaselineValue, CandidateValue, Gain, GainStandardError float64
	PairedGains                                                              []float64
	Baseline, Action                                                         TrainingRolloutResult
}
type ConditionalTrainingResult struct {
	Schema, Scope, CaseID, WorldID, PathID, Split, Namespace, Provider, Status, Failure  string
	Width, Iteration, BehavioralHorizon, CompletedYears, FailureYear, CandidateRootsSeen int
	EffectiveWidths                                                                      [3]int
	Scientific, PosteriorCalibrated, FullSolverBenchmark                                 bool
	Seconds                                                                              float64
	BaseFeatureNames, InvestmentFeatureNames, PowerFeatureNames                          []string
	Rows                                                                                 []ConditionalTrainingRow
	CapturedByStage                                                                      map[string]int
}

func conditionalPairedResult(base, action TrainingRolloutResult) ([]float64, float64, float64, error) {
	if base.InformationKey != action.InformationKey || base.Namespace != action.Namespace || base.FirstGlobalYear != action.FirstGlobalYear || base.Horizon != action.Horizon || base.PolicyHorizon != action.PolicyHorizon || len(base.PathValues) == 0 || len(base.PathValues) != len(action.PathValues) {
		return nil, 0, 0, fmt.Errorf("conditional alternatives lost their paired future prefix")
	}
	values := make([]float64, len(base.PathValues))
	mean := 0.
	for i := range values {
		values[i] = action.PathValues[i] - base.PathValues[i]
		mean += values[i] / float64(len(values))
	}
	se := 0.
	if len(values) > 1 {
		for _, v := range values {
			se += (v - mean) * (v - mean)
		}
		se = math.Sqrt(se / float64(len(values)*(len(values)-1)))
	}
	return values, mean, se, nil
}

func EvaluateConditionalInvestmentPair(sample TrainingInvestmentSample, m *SimulationModel, o TrainingRolloutOptions) (ConditionalTrainingRow, []string, []string, error) {
	row := ConditionalTrainingRow{Key: sample.Key}
	baseline := sample
	var err error
	baseline.Action, err = ConditionalInvestmentBaseline(sample.View, sample.Action)
	if err != nil {
		return row, nil, nil, err
	}
	baseline.Context.CandidateID, err = investmentDecisionID(baseline.Action, sample.Prepared.Countries[sample.Context.Country])
	if err != nil {
		return row, nil, nil, err
	}
	baseline.Key.CandidateID = baseline.Context.CandidateID
	var names, an []string
	row.BaseFeatures, names, err = ConditionalBaseFeatures(sample.View, m, PowerValueContext{})
	if err != nil {
		return row, nil, nil, err
	}
	row.ActionFeatures, an, err = ConditionalInvestmentFeatures(sample.View, m, sample.Action)
	if err != nil {
		return row, nil, nil, err
	}
	row.BaselineActionFeatures, _, err = ConditionalInvestmentFeatures(sample.View, m, baseline.Action)
	if err != nil {
		return row, nil, nil, err
	}
	row.Potential, err = PermittedContinuationPotential(sample.View, m)
	if err != nil {
		return row, nil, nil, err
	}
	row.Scale = math.Max(1, math.Abs(row.Potential))
	row.Baseline, err = EvaluateTrainingInvestment(baseline, m, o)
	if err != nil {
		return row, nil, nil, err
	}
	if baseline.Key.CandidateID == sample.Key.CandidateID {
		row.Action = row.Baseline
	} else {
		row.Action, err = EvaluateTrainingInvestment(sample, m, o)
	}
	if err != nil {
		return row, nil, nil, err
	}
	row.PairedGains, row.Gain, row.GainStandardError, err = conditionalPairedResult(row.Baseline, row.Action)
	row.BaselineValue, row.CandidateValue = row.Baseline.Mean, row.Action.Mean
	return row, names, an, err
}

func EvaluateConditionalPowerPair(sample TrainingPowerSample, m *SimulationModel, o TrainingRolloutOptions) (ConditionalTrainingRow, []string, []string, error) {
	row := ConditionalTrainingRow{Key: sample.Key}
	baseline := sample
	var err error
	baseline.Action, baseline.Context, err = ConditionalPowerBaseline(sample.View, sample.Action, sample.Context)
	if err != nil {
		return row, nil, nil, err
	}
	baseline.Key.CandidateID = baseline.Context.CandidateID
	var names, an []string
	row.BaseFeatures, names, err = ConditionalBaseFeatures(sample.View, m, sample.Context)
	if err != nil {
		return row, nil, nil, err
	}
	row.ActionFeatures, an, err = ConditionalPowerFeatures(sample.View, m, sample.Action, sample.Context)
	if err != nil {
		return row, nil, nil, err
	}
	row.BaselineActionFeatures, _, err = ConditionalPowerFeatures(sample.View, m, baseline.Action, baseline.Context)
	if err != nil {
		return row, nil, nil, err
	}
	row.Potential, err = PermittedContinuationPotential(sample.View, m)
	if err != nil {
		return row, nil, nil, err
	}
	row.Scale = math.Max(1, math.Abs(row.Potential))
	row.Baseline, err = EvaluateTrainingPower(baseline, m, o)
	if err != nil {
		return row, nil, nil, err
	}
	if baseline.Key.CandidateID == sample.Key.CandidateID {
		row.Action = row.Baseline
	} else {
		row.Action, err = EvaluateTrainingPower(sample, m, o)
	}
	if err != nil {
		return row, nil, nil, err
	}
	row.PairedGains, row.Gain, row.GainStandardError, err = conditionalPairedResult(row.Baseline, row.Action)
	row.BaselineValue, row.CandidateValue = row.Baseline.Mean, row.Action.Mean
	return row, names, an, err
}

type conditionalCapturedRoot struct {
	key        TrainingSampleKey
	rank       string
	investment *TrainingInvestmentSample
	power      *TrainingPowerSample
}
type conditionalTrainingReservoir struct {
	limit   int
	salt    string
	seen    int
	buckets map[string][]conditionalCapturedRoot
}

func (r *conditionalTrainingReservoir) identity(key TrainingSampleKey) (string, string) {
	bucket := fmt.Sprintf("%d/%d/%s", key.GlobalYear, key.Country, key.Stage)
	digest := sha256.Sum256([]byte(r.salt + "/" + bucket + "/" + key.InformationKey + "/" + key.CandidateID))
	return bucket, hex.EncodeToString(digest[:])
}
func (r *conditionalTrainingReservoir) selectRoot(key TrainingSampleKey) bool {
	r.seen++
	bucket, rank := r.identity(key)
	rows := r.buckets[bucket]
	if len(rows) < r.limit {
		return true
	}
	worst := rows[0].rank
	for _, row := range rows {
		if row.rank == rank {
			return false
		}
		if row.rank > worst {
			worst = row.rank
		}
	}
	return rank < worst
}
func (r *conditionalTrainingReservoir) add(root conditionalCapturedRoot) {
	bucket, rank := r.identity(root.key)
	root.rank = rank
	rows := append(r.buckets[bucket], root)
	sort.Slice(rows, func(i, j int) bool { return rows[i].rank < rows[j].rank })
	if len(rows) > r.limit {
		rows = rows[:r.limit]
	}
	r.buckets[bucket] = rows
}
func (r *conditionalTrainingReservoir) ordered() []conditionalCapturedRoot {
	var out []conditionalCapturedRoot
	for _, rows := range r.buckets {
		out = append(out, rows...)
	}
	sort.Slice(out, func(i, j int) bool {
		a, b := out[i], out[j]
		if a.key.Stage != b.key.Stage {
			return a.key.Stage < b.key.Stage
		}
		return a.rank < b.rank
	})
	return out
}

// Generate on-policy generative roots and then evaluate disclosed actions
// with paired independent future events. The fitted decision callback only
// receives permitted information; latent snapshots stay in this controller.
// A conditional regression still needs on-policy independent accuracy checks.
func GenerateConditionalTrainingPath(request ConditionalTrainingRequest) (ConditionalTrainingResult, error) {
	result := ConditionalTrainingResult{Schema: ConditionalTrainingSchema, Scope: "independent generative conditional expected-utility labels; no calibrated-posterior or equilibrium claim", CaseID: request.CaseID, WorldID: request.WorldID, PathID: request.PathID, Split: request.Split, Width: request.Width, Iteration: request.Iteration, Status: "open", FailureYear: -1, CapturedByStage: map[string]int{}}
	begin := time.Now()
	fail := func(year int, err error) (ConditionalTrainingResult, error) {
		result.Status, result.Failure, result.FailureYear = "failed", err.Error(), year
		result.Seconds = time.Since(begin).Seconds()
		return result, err
	}
	if request.Schema != ConditionalTrainingSchema || request.CaseID == "" || request.WorldID == "" || request.Width < 2 || request.Width > 20 || request.Iteration < 1 || request.Iteration > GamePolicyIterationCap ||
		(request.Split != "fit0" && request.Split != "fit1" && request.Split != "holdout" && request.Split != "audit") || request.CandidatesPerStage < 1 || request.CandidatesPerStage > 16 || request.PathsPerLabel < 1 || request.PathsPerLabel > 4096 || request.MaxValueCalls < 1 || len(request.ObservationYears) == 0 {
		return fail(-1, fmt.Errorf("conditional training requires explicit independent split, iteration and work bounds"))
	}
	if request.AuditCheckpoints != (request.Split == "audit") || (request.AuditCheckpoints && !request.DoubleHorizon) ||
		(!request.AuditCheckpoints && (request.AlternativeContinuation.Path != "" || request.AlternativeContinuation.SHA256 != "")) {
		return fail(-1, fmt.Errorf("paired checkpoint diagnostics require a separate audit split, both fits and doubled lookahead"))
	}
	path, err := strconv.ParseUint(request.PathID, 10, 64)
	if err != nil || strconv.FormatUint(path, 10) != request.PathID {
		return fail(-1, fmt.Errorf("canonical conditional training path required"))
	}
	years := simulationCopySlice(request.ObservationYears)
	sort.Ints(years)
	observed := map[int]bool{}
	for _, year := range years {
		if year < 0 || year > 120 || observed[year] {
			return fail(-1, fmt.Errorf("distinct conditional root years in0..120 required"))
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
	params := map[string]float64{}
	for k, v := range request.Parameters {
		params[k] = v
	}
	h := int(params["H"])
	if !plannerHorizon(h, false) || float64(h) != params["H"] {
		return fail(-1, fmt.Errorf("registered behavioral horizon required"))
	}
	result.BehavioralHorizon = h
	model := SimulationModel{Economy: economic, Parameters: params, Normalization: FrozenUtilityNormalization(), WorldID: request.WorldID, Years: 60, MechanismMask: 63, LeaderPerfectCountry: -1}
	provider, err := LoadNumericalPolicy(&model, request.FuturePolicy)
	if err != nil {
		return fail(-1, err)
	}
	continuation, artifact, err := LoadNumericalContinuation(&model, request.Continuation, provider.ID)
	if err != nil {
		return fail(-1, err)
	}
	wanted := request.Split
	if wanted == "holdout" || wanted == "audit" {
		wanted = "fit0"
	}
	if artifact.TrainingSplit != wanted {
		return fail(-1, fmt.Errorf("conditional label used the wrong independent continuation fit"))
	}
	var checkpoints []TrainingCheckpointSpec
	if request.AuditCheckpoints {
		alternative, other, e := LoadNumericalContinuation(&model, request.AlternativeContinuation, provider.ID)
		if e != nil {
			return fail(-1, e)
		}
		if other.TrainingSplit != "fit1" || other.TrainingManifestSHA256 != artifact.TrainingManifestSHA256 {
			return fail(-1, fmt.Errorf("checkpoint continuation fits must be independent fits of one declared training population"))
		}
		checkpoints = []TrainingCheckpointSpec{{Name: "H_fit0", Horizon: h, Continuation: continuation},
			{Name: "H_fit1", Horizon: h, Continuation: alternative}, {Name: "2H_fit0", Horizon: 2 * h, Continuation: continuation}}
	}
	result.Provider = provider.ID
	result.Namespace = NumericTrainingNamespace + "conditional/" + request.Split + "/iteration" + strconv.Itoa(request.Iteration)
	address := RandomAddress{Namespace: result.Namespace, World: request.WorldID, Path: path}
	widths, rules, err := trainingConfiguration(request.Width, request.Rule, request.Widths, request.Institutions)
	if err != nil {
		return fail(-1, err)
	}
	result.EffectiveWidths = widths
	state, err := InitializeSimulation(request.Economic.Initial, widths, rules, &model, address)
	if err != nil {
		return fail(-1, err)
	}
	horizon := h
	if request.DoubleHorizon {
		horizon *= 2
	}
	rollout := TrainingRolloutOptions{Horizon: horizon, PolicyHorizon: h, Paths: request.PathsPerLabel, MaxValueCalls: request.MaxValueCalls, Seed: uint64(37459281 + request.Iteration), AllowDoubledHorizon: request.DoubleHorizon,
		Year: PlanningYearOptions{Provider: provider, DynamicAmendments: true, MaxValueCalls: request.MaxValueCalls}, Continuation: continuation, Checkpoints: checkpoints}
	options := AnnualOptions{Mode: AnnualComponentMode, Address: address, Provider: provider, DynamicAmendments: true}
	for year := 0; year <= years[len(years)-1]; year++ {
		samplingID := request.SamplingID
		if samplingID == "" {
			samplingID = request.CaseID
		}
		reservoir := conditionalTrainingReservoir{limit: request.CandidatesPerStage, salt: samplingID, buckets: map[string][]conditionalCapturedRoot{}}
		options.TrainingCapture = nil
		if observed[year] {
			country := int((path + uint64(year)) % 3)
			options.TrainingCapture = &AnnualTrainingCapture{
				Select: func(key TrainingSampleKey) bool { return key.Country == country && reservoir.selectRoot(key) },
				Investment: func(s TrainingInvestmentSample) error {
					reservoir.add(conditionalCapturedRoot{key: s.Key, investment: &s})
					return nil
				},
				Power: func(s TrainingPowerSample) error {
					reservoir.add(conditionalCapturedRoot{key: s.Key, power: &s})
					return nil
				},
			}
		}
		step, e := AdvanceSimulationYear(state, &model, options)
		if e != nil {
			return fail(year, e)
		}
		if !step.NextReady || step.Scientific {
			return fail(year, fmt.Errorf("conditional training path was misclassified or incomplete"))
		}
		result.CompletedYears++
		result.CandidateRootsSeen += reservoir.seen
		for _, root := range reservoir.ordered() {
			var row ConditionalTrainingRow
			var names, an []string
			if root.investment != nil {
				row, names, an, err = EvaluateConditionalInvestmentPair(*root.investment, &model, rollout)
			} else {
				row, names, an, err = EvaluateConditionalPowerPair(*root.power, &model, rollout)
			}
			if err != nil {
				return fail(year, fmt.Errorf("conditional root %s actor%d: %w", root.key.Stage, root.key.Actor, err))
			}
			if result.BaseFeatureNames == nil {
				result.BaseFeatureNames = names
			} else if featureNamesDigest(result.BaseFeatureNames) != featureNamesDigest(names) {
				return fail(year, fmt.Errorf("conditional base feature schema changed"))
			}
			if root.investment != nil {
				if result.InvestmentFeatureNames == nil {
					result.InvestmentFeatureNames = an
				} else if featureNamesDigest(result.InvestmentFeatureNames) != featureNamesDigest(an) {
					return fail(year, fmt.Errorf("investment feature schema changed"))
				}
			} else {
				if result.PowerFeatureNames == nil {
					result.PowerFeatureNames = an
				} else if featureNamesDigest(result.PowerFeatureNames) != featureNamesDigest(an) {
					return fail(year, fmt.Errorf("political feature schema changed"))
				}
			}
			result.Rows = append(result.Rows, row)
			result.CapturedByStage[row.Key.Stage]++
		}
		state = step.Next
	}
	result.Status = "complete"
	result.Seconds = time.Since(begin).Seconds()
	return result, nil
}
