package main

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
	"strconv"
	"strings"
	"time"
)

const (
	RolloutDecisionKind   = "rollout_decision_v1"
	RolloutDecisionSchema = "ai-race-v11/rollout-decision/1"
	// Planning-stream phase of decision rollouts; never the training-label phase.
	rolloutDecisionDrawPhase = "rollout-decision-v1"
	rolloutDecisionPathCap   = 4096
)

// Parameters of the development rollout-decision policy (amendment
// 2026-12-29). Every value is explicit in the request; there are no defaults.
type RolloutDecisionConfig struct {
	// Frozen policy for every decision inside the rollouts (one-step policy
	// improvement, never recursive) and its fitted continuation at horizon H.
	FuturePolicy NumericalPolicySource
	Continuation FrozenModelFile
	// Sequential stopping per comparison: start with InitialPaths paired paths,
	// stop when |mean gain| > Z standard errors or MaxPaths is reached.
	InitialPaths, MaxPaths int
	Z                      float64
	// Work bound of one rollout path (all planning-year value calls).
	MaxValueCalls int
	// Zero values preserve the unrestricted historical rollout policy.
	FocalOnly, OwnChoicesOnly bool
	TopN                      int
}

// Hooks for actual private decisions. They receive the same generative root
// as training capture: the actual latent snapshot seen through the observer's
// subjective belief fields. No calibrated posterior exists (see belief.go).
type AnnualDecisionRollout struct {
	FocalOnly, OwnChoicesOnly bool
	TopN                      int
	Model                     AnnualValueProvider
	Investment                func(TrainingInvestmentSample, *rolloutDecisionCache) (float64, error)
	Power                     func(TrainingPowerSample, *rolloutDecisionCache) (float64, error)
}

func validateDecisionRollout(o AnnualOptions) error {
	if o.DecisionRollout == nil {
		return nil
	}
	r := o.DecisionRollout
	if r.TopN < 0 || ((r.FocalOnly || r.OwnChoicesOnly || r.TopN > 0) && (r.Model.Investment == nil || r.Model.Power == nil)) {
		return fmt.Errorf("restricted rollout decisions require a nonnegative TopN and fitted policy callbacks")
	}
	if o.Mode != AnnualComponentMode || o.TrainingCapture != nil || o.DecisionRollout.Investment == nil || o.DecisionRollout.Power == nil ||
		strings.HasPrefix(o.Address.Namespace, NumericTrainingNamespace) {
		return fmt.Errorf("rollout decisions require a component-mode actual path, both explicit hooks and no training capture")
	}
	return nil
}

type rolloutPathSet struct {
	namespace string
	values    []float64
}

// Per-root memory. Investment resets it at every stage commit and every
// political evaluator owns its own instance, so a cached rollout never
// outlives the latent root it was computed from.
type rolloutDecisionCache struct {
	baselines map[string]*rolloutPathSet
	decisions map[string]float64
}

func newRolloutDecisionCache() *rolloutDecisionCache {
	return &rolloutDecisionCache{baselines: map[string]*rolloutPathSet{}, decisions: map[string]float64{}}
}

func (c *rolloutDecisionCache) reset() {
	if c == nil {
		return
	}
	c.baselines = map[string]*rolloutPathSet{}
	c.decisions = map[string]float64{}
}

type rolloutStopRule struct {
	Initial, Max int
	Z            float64
}

func (r rolloutStopRule) validate() error {
	if r.Initial < 2 || r.Max < r.Initial || r.Max > rolloutDecisionPathCap || !gameFinite(r.Z) || r.Z <= 0 || r.Z > 20 {
		return fmt.Errorf("rollout decision needs 2<=K0<=Kmax<=%d and a finite positive z", rolloutDecisionPathCap)
	}
	return nil
}

type rolloutComparison struct {
	Gains          []float64
	Mean, StdError float64
	// Exactly one reason: Significant (|mean|>z*SE), Exact (all observed
	// gains identical zero: no estimation noise) or HitMax (K reached Kmax).
	Significant, Exact, HitMax bool
}

func pairedMeanStdError(values []float64) (float64, float64) {
	mean := 0.
	for _, v := range values {
		mean += v / float64(len(values))
	}
	se := 0.
	if len(values) > 1 {
		for _, v := range values {
			se += (v - mean) * (v - mean)
		}
		se = math.Sqrt(se / float64(len(values)*(len(values)-1)))
	}
	return mean, se
}

// Sequential paired comparison. gains(start,count) must return the paired
// gains of paths start..start+count-1, each a deterministic function of its
// path index, so every prefix (and so every stopping point) reproduces.
// The rule is checked after the first K0 paths and then after every path.
func sequentialPairedGain(rule rolloutStopRule, gains func(start, count int) ([]float64, error)) (rolloutComparison, error) {
	var out rolloutComparison
	if err := rule.validate(); err != nil {
		return out, err
	}
	first, err := gains(0, rule.Initial)
	if err != nil {
		return out, err
	}
	if len(first) != rule.Initial {
		return out, fmt.Errorf("rollout comparison returned a different number of paths")
	}
	out.Gains = append(out.Gains, first...)
	for {
		for _, g := range out.Gains {
			if !gameFinite(g) {
				return out, fmt.Errorf("nonfinite paired rollout gain")
			}
		}
		out.Mean, out.StdError = pairedMeanStdError(out.Gains)
		switch {
		case math.Abs(out.Mean) > rule.Z*out.StdError:
			out.Significant = true
			return out, nil
		case out.StdError == 0:
			out.Exact = true
			return out, nil
		case len(out.Gains) >= rule.Max:
			out.HitMax = true
			return out, nil
		}
		next, err := gains(len(out.Gains), 1)
		if err != nil {
			return out, err
		}
		if len(next) != 1 {
			return out, fmt.Errorf("rollout comparison returned a different number of paths")
		}
		out.Gains = append(out.Gains, next[0])
	}
}

type RolloutStageCounts struct {
	Decisions     int `json:"decisions"`
	Paths         int `json:"candidate_paths"`
	KmaxDecisions int `json:"kmax_decisions"`
}

// Per-path receipt. A development probe: it never certifies a posterior, a
// converged policy or any scientific gate.
type RolloutDecisionReceipt struct {
	Schema             string  `json:"schema"`
	Scope              string  `json:"scope"`
	RootSource         string  `json:"root_source"`
	ProviderID         string  `json:"provider_id"`
	FuturePolicyKind   string  `json:"future_policy_kind"`
	FuturePolicyID     string  `json:"future_policy_id"`
	FuturePolicySHA256 string  `json:"future_policy_sha256"`
	ContinuationSHA256 string  `json:"continuation_sha256"`
	ContinuationSplit  string  `json:"continuation_split"`
	Horizon            int     `json:"horizon"`
	InitialPaths       int     `json:"initial_paths"`
	MaxPaths           int     `json:"max_paths"`
	Z                  float64 `json:"z"`
	MaxValueCalls      int     `json:"max_value_calls_per_rollout_path"`
	FocalOnly          bool    `json:"focal_only"`
	OwnChoicesOnly     bool    `json:"own_choices_only"`
	TopN               int     `json:"top_n"`
	// Candidate-vs-stage-baseline comparisons estimated by paired rollouts.
	Decisions int `json:"decisions"`
	// Candidate equal to the stage baseline: gain exactly zero, no rollouts.
	TrivialDecisions int `json:"trivial_decisions"`
	// Repeated evaluation of an already estimated candidate at the same root.
	MemoHits                int                           `json:"memo_hits"`
	CandidatePaths          int                           `json:"candidate_paths"`
	BaselinePaths           int                           `json:"baseline_paths"`
	TotalRolloutPaths       int                           `json:"total_rollout_paths"`
	NominalRolloutYears     int                           `json:"nominal_rollout_years"`
	KmaxDecisions           int                           `json:"kmax_decisions"`
	SignificantDecisions    int                           `json:"significant_decisions"`
	ExactDecisions          int                           `json:"exact_decisions"`
	MeanK                   float64                       `json:"mean_k"`
	MaxK                    int                           `json:"max_k"`
	RolloutValueCalls       int                           `json:"rollout_value_calls"`
	DepartedRolloutPaths    int                           `json:"departed_rollout_paths"`
	UnresolvedRolloutSteps  int                           `json:"unresolved_rollout_policy_steps"`
	ByStage                 map[string]RolloutStageCounts `json:"by_stage"`
	Seconds                 float64                       `json:"seconds"`
	SecondsPerDecision      float64                       `json:"seconds_per_decision"`
	SecondsPerRolloutPath   float64                       `json:"seconds_per_rollout_path"`
	SecondsPerNominalYear   float64                       `json:"seconds_per_nominal_rollout_year"`
	Scientific              bool                          `json:"scientific"`
	PosteriorCalibrated     bool                          `json:"posterior_calibrated"`
	FullSolverBenchmark     bool                          `json:"full_solver_benchmark"`
	ChoiceRule              string                        `json:"choice_rule"`
	CommonRandomNumbersNote string                        `json:"common_random_numbers"`
}

type rolloutDecisionEngine struct {
	model        *SimulationModel
	future       AnnualValueProvider
	continuation ContinuationPredictor
	config       RolloutDecisionConfig
	rule         rolloutStopRule
	horizon      int
	identity     string
	finalists    []Institution
	receipt      RolloutDecisionReceipt
	started      time.Duration
}

func rolloutDecisionProviderID(futureID string, c RolloutDecisionConfig) (string, error) {
	payload, err := json.Marshal(struct {
		Schema, FuturePolicyID, Continuation  string
		InitialPaths, MaxPaths, MaxValueCalls int
		Z                                     float64
		FocalOnly                             bool `json:",omitempty"`
		OwnChoicesOnly                        bool `json:",omitempty"`
		TopN                                  int  `json:",omitempty"`
	}{RolloutDecisionSchema, futureID, c.Continuation.SHA256, c.InitialPaths, c.MaxPaths, c.MaxValueCalls, c.Z, c.FocalOnly, c.OwnChoicesOnly, c.TopN})
	if err != nil {
		return "", err
	}
	digest := sha256.Sum256(payload)
	return "rollout-decision-v1/" + hex.EncodeToString(digest[:]), nil
}

// identity names the actual decision stream (namespace, canonical seed, world
// and path). Decision seeds add year, country, actor and stage; the observer's
// information key enters every draw address. Candidate IDs are deliberately
// absent: the baseline and every candidate of one decision share all future
// events (common random numbers), so one set of baseline rollouts serves all.
func newRolloutDecisionEngine(m *SimulationModel, source NumericalPolicySource, identity string, finalists []Institution) (*rolloutDecisionEngine, AnnualValueProvider, error) {
	if source.Kind != RolloutDecisionKind || source.Artifact.Path != "" || source.Artifact.SHA256 != "" || source.Rollout == nil {
		return nil, AnnualValueProvider{}, fmt.Errorf("rollout decision policy requires explicit rollout parameters and no own artifact")
	}
	c := *source.Rollout
	if c.TopN < 0 {
		return nil, AnnualValueProvider{}, fmt.Errorf("rollout decision TopN must be nonnegative")
	}
	if c.FuturePolicy.Kind == RolloutDecisionKind || c.FuturePolicy.Rollout != nil {
		return nil, AnnualValueProvider{}, fmt.Errorf("rollout decision future policy cannot itself decide by rollout")
	}
	if err := (rolloutStopRule{Initial: c.InitialPaths, Max: c.MaxPaths, Z: c.Z}).validate(); err != nil {
		return nil, AnnualValueProvider{}, err
	}
	if c.MaxValueCalls < 1 || c.MaxValueCalls > 1000000000 {
		return nil, AnnualValueProvider{}, fmt.Errorf("rollout decision requires an explicit per-path value-call bound")
	}
	future, err := LoadNumericalPolicy(m, c.FuturePolicy)
	if err != nil {
		return nil, AnnualValueProvider{}, err
	}
	continuation, artifact, err := LoadNumericalContinuation(m, c.Continuation, future.ID)
	if err != nil {
		return nil, AnnualValueProvider{}, err
	}
	e, provider, err := newRolloutDecisionEngineWith(m, future, continuation, c, identity, finalists)
	if err != nil {
		return nil, AnnualValueProvider{}, err
	}
	e.receipt.ContinuationSplit = artifact.TrainingSplit
	return e, provider, nil
}

// Shared constructor; tests supply in-memory future policies and continuations.
func newRolloutDecisionEngineWith(m *SimulationModel, future AnnualValueProvider, continuation ContinuationPredictor, c RolloutDecisionConfig, identity string, finalists []Institution) (*rolloutDecisionEngine, AnnualValueProvider, error) {
	if c.TopN < 0 {
		return nil, AnnualValueProvider{}, fmt.Errorf("rollout decision TopN must be nonnegative")
	}
	rule := rolloutStopRule{Initial: c.InitialPaths, Max: c.MaxPaths, Z: c.Z}
	if err := rule.validate(); err != nil {
		return nil, AnnualValueProvider{}, err
	}
	if c.MaxValueCalls < 1 || c.MaxValueCalls > 1000000000 || identity == "" || future.ID == "" || future.Investment == nil || future.Power == nil || continuation == nil || m == nil {
		return nil, AnnualValueProvider{}, fmt.Errorf("rollout decision requires an explicit per-path value-call bound, decision identity, future policy and continuation")
	}
	h := int(m.Param("H"))
	if !plannerHorizon(h, false) || float64(h) != m.Param("H") {
		return nil, AnnualValueProvider{}, fmt.Errorf("registered behavioral horizon required")
	}
	id, err := rolloutDecisionProviderID(future.ID, c)
	if err != nil {
		return nil, AnnualValueProvider{}, err
	}
	e := &rolloutDecisionEngine{model: m, future: future, continuation: continuation, config: c, rule: rule, horizon: h, identity: identity, finalists: simulationCopySlice(finalists)}
	e.receipt = RolloutDecisionReceipt{Schema: RolloutDecisionSchema,
		Scope:      "development probe: one-step policy improvement by paired rollouts under a frozen future policy; no posterior, convergence or scientific claim",
		RootSource: "actual_latent_snapshot_with_observer_belief_fields (generative training root; information-respecting posterior not implemented)",
		ProviderID: id, FuturePolicyKind: c.FuturePolicy.Kind, FuturePolicyID: future.ID, FuturePolicySHA256: c.FuturePolicy.Artifact.SHA256,
		ContinuationSHA256: c.Continuation.SHA256, Horizon: h,
		InitialPaths: c.InitialPaths, MaxPaths: c.MaxPaths, Z: c.Z, MaxValueCalls: c.MaxValueCalls, FocalOnly: c.FocalOnly, OwnChoicesOnly: c.OwnChoicesOnly, TopN: c.TopN, ByStage: map[string]RolloutStageCounts{},
		ChoiceRule:              "value = frozen future-policy value of the stage baseline + mean paired rollout gain; the existing planner chooses the highest value; a zero gain equals the baseline value",
		CommonRandomNumbersNote: "baseline and all candidates of one decision share the same future draws; seeds from (namespace, seed, world, path, year, country, actor, stage) and the observer information key"}
	refuse := func() error {
		return fmt.Errorf("rollout decision provider must be called through its latent-root hook")
	}
	// Actual decisions go through the hooks. Direct callbacks fail loudly so a
	// path cannot silently fall back to the fitted value model.
	provider := AnnualValueProvider{ID: id, immutableViews: future.immutableViews, proposerScreen: future.proposerScreen,
		Investment: func(PlannerObservation, InvestmentAction, AnnualInvestmentValueContext) (float64, error) {
			return 0, refuse()
		},
		Power: func(PlannerObservation, PowerMove, PowerValueContext) (float64, error) { return 0, refuse() }}
	return e, provider, nil
}

func (e *rolloutDecisionEngine) hooks() *AnnualDecisionRollout {
	return &AnnualDecisionRollout{Investment: e.investment, Power: e.power, Model: e.future, FocalOnly: e.config.FocalOnly, OwnChoicesOnly: e.config.OwnChoicesOnly, TopN: e.config.TopN}
}

func (e *rolloutDecisionEngine) seed(key TrainingSampleKey) uint64 {
	digest := sha256.Sum256([]byte(strings.Join([]string{RolloutDecisionSchema, e.identity, strconv.Itoa(key.GlobalYear),
		strconv.Itoa(key.Country), strconv.Itoa(key.Actor), key.Stage}, "\x00")))
	return binary.LittleEndian.Uint64(digest[:8])
}

func (e *rolloutDecisionEngine) options(key TrainingSampleKey, start, count int) TrainingRolloutOptions {
	return TrainingRolloutOptions{Horizon: e.horizon, PolicyHorizon: e.horizon, Paths: count, MaxValueCalls: e.config.MaxValueCalls * count,
		Seed: e.seed(key), PathStart: uint64(start), DrawPhase: rolloutDecisionDrawPhase, Continuation: e.continuation,
		Year: PlanningYearOptions{Provider: e.future, DynamicAmendments: true, AmendmentFinalists: simulationCopySlice(e.finalists), MaxValueCalls: e.config.MaxValueCalls}}
}

func (e *rolloutDecisionEngine) account(r TrainingRolloutResult) {
	e.receipt.RolloutValueCalls += r.ValueCalls
	e.receipt.DepartedRolloutPaths += r.DepartedPaths
	e.receipt.UnresolvedRolloutSteps += r.UnresolvedPolicySteps
}

// decide runs one sequential comparison of a candidate against the stage
// baseline. evaluate(isBaseline,start,count) runs paired rollouts.
func (e *rolloutDecisionEngine) decide(stage, baseKey string, cache *rolloutDecisionCache, evaluate func(bool, int, int) (TrainingRolloutResult, error)) (rolloutComparison, error) {
	base := cache.baselines[baseKey]
	if base == nil {
		base = &rolloutPathSet{}
		cache.baselines[baseKey] = base
	}
	gains := func(start, count int) ([]float64, error) {
		if need := start + count; len(base.values) < need {
			r, err := evaluate(true, len(base.values), need-len(base.values))
			if err != nil {
				return nil, err
			}
			e.account(r)
			if base.namespace != "" && base.namespace != r.Namespace {
				return nil, fmt.Errorf("baseline rollouts lost their paired future stream")
			}
			base.namespace = r.Namespace
			base.values = append(base.values, r.PathValues...)
			e.receipt.BaselinePaths += len(r.PathValues)
		}
		r, err := evaluate(false, start, count)
		if err != nil {
			return nil, err
		}
		e.account(r)
		if r.Namespace != base.namespace || len(r.PathValues) != count {
			return nil, fmt.Errorf("candidate rollouts lost their paired future stream")
		}
		out := make([]float64, count)
		for i, v := range r.PathValues {
			out[i] = v - base.values[start+i]
		}
		return out, nil
	}
	cmp, err := sequentialPairedGain(e.rule, gains)
	if err != nil {
		return cmp, err
	}
	k := len(cmp.Gains)
	e.receipt.Decisions++
	e.receipt.CandidatePaths += k
	if k > e.receipt.MaxK {
		e.receipt.MaxK = k
	}
	counts := e.receipt.ByStage[stage]
	counts.Decisions++
	counts.Paths += k
	switch {
	case cmp.HitMax:
		e.receipt.KmaxDecisions++
		counts.KmaxDecisions++
	case cmp.Exact:
		e.receipt.ExactDecisions++
	default:
		e.receipt.SignificantDecisions++
	}
	e.receipt.ByStage[stage] = counts
	return cmp, nil
}

func (e *rolloutDecisionEngine) timed(run func() (float64, error)) (float64, error) {
	start := time.Now()
	v, err := run()
	e.started += time.Since(start)
	return v, err
}

func (e *rolloutDecisionEngine) investment(sample TrainingInvestmentSample, cache *rolloutDecisionCache) (float64, error) {
	return e.timed(func() (float64, error) {
		if cache == nil {
			return 0, fmt.Errorf("rollout decision requires its per-root cache")
		}
		key := sample.Key
		memo := fmt.Sprintf("investment/%s/%d/%d/%d/%s/%s", key.Stage, key.GlobalYear, key.Country, key.Actor, key.InformationKey, key.CandidateID)
		if v, ok := cache.decisions[memo]; ok {
			e.receipt.MemoHits++
			return v, nil
		}
		baseline := sample
		var err error
		baseline.Action, err = ConditionalInvestmentBaseline(sample.View, sample.Action)
		if err != nil {
			return 0, err
		}
		baseline.Context.CandidateID, err = investmentDecisionID(baseline.Action, sample.Prepared.Countries[sample.Context.Country])
		if err != nil {
			return 0, err
		}
		baseline.Key.CandidateID = baseline.Context.CandidateID
		level, err := e.future.Investment(sample.View, investmentDecisionClone(baseline.Action), baseline.Context)
		if err != nil {
			return 0, err
		}
		value := level
		if baseline.Key.CandidateID == key.CandidateID {
			e.receipt.TrivialDecisions++
		} else {
			baseKey := fmt.Sprintf("investment/%s/%d/%d/%d/%s/%s", key.Stage, key.GlobalYear, key.Country, key.Actor, key.InformationKey, baseline.Key.CandidateID)
			cmp, err := e.decide(key.Stage, baseKey, cache, func(isBaseline bool, start, count int) (TrainingRolloutResult, error) {
				if isBaseline {
					return EvaluateTrainingInvestment(baseline, e.model, e.options(key, start, count))
				}
				return EvaluateTrainingInvestment(sample, e.model, e.options(key, start, count))
			})
			if err != nil {
				return 0, fmt.Errorf("rollout decision %s actor%d: %w", key.Stage, key.Actor, err)
			}
			value = level + cmp.Mean
		}
		if !gameFinite(value) {
			return 0, fmt.Errorf("nonfinite rollout decision value")
		}
		cache.decisions[memo] = value
		return value, nil
	})
}

func (e *rolloutDecisionEngine) power(sample TrainingPowerSample, cache *rolloutDecisionCache) (float64, error) {
	return e.timed(func() (float64, error) {
		if cache == nil {
			return 0, fmt.Errorf("rollout decision requires its per-root cache")
		}
		key := sample.Key
		ctx := sample.Context
		funds := fmt.Sprintf("%x/%x/%x", math.Float64bits(ctx.OwnAvailableCash), math.Float64bits(ctx.ProjectBudget), math.Float64bits(ctx.OwnCashCost))
		memo := fmt.Sprintf("power/%s/%d/%d/%d/%s/%s/%s", key.Stage, key.GlobalYear, key.Country, key.Actor, key.InformationKey, key.CandidateID, funds)
		if v, ok := cache.decisions[memo]; ok {
			e.receipt.MemoHits++
			return v, nil
		}
		baseline := sample
		var err error
		baseline.Action, baseline.Context, err = ConditionalPowerBaseline(sample.View, sample.Action, sample.Context)
		if err != nil {
			return 0, err
		}
		baseline.Key.CandidateID = baseline.Context.CandidateID
		level, err := e.future.Power(sample.View, baseline.Action, baseline.Context)
		if err != nil {
			return 0, err
		}
		value := level
		if baseline.Key.CandidateID == key.CandidateID {
			e.receipt.TrivialDecisions++
		} else {
			bctx := baseline.Context
			baseKey := fmt.Sprintf("power/%s/%d/%d/%d/%s/%s/%x/%x", key.Stage, key.GlobalYear, key.Country, key.Actor, key.InformationKey, baseline.Key.CandidateID,
				math.Float64bits(bctx.OwnAvailableCash), math.Float64bits(bctx.ProjectBudget))
			cmp, err := e.decide(key.Stage, baseKey, cache, func(isBaseline bool, start, count int) (TrainingRolloutResult, error) {
				if isBaseline {
					return EvaluateTrainingPower(baseline, e.model, e.options(key, start, count))
				}
				return EvaluateTrainingPower(sample, e.model, e.options(key, start, count))
			})
			if err != nil {
				return 0, fmt.Errorf("rollout decision %s actor%d: %w", key.Stage, key.Actor, err)
			}
			value = level + cmp.Mean
		}
		if !gameFinite(value) {
			return 0, fmt.Errorf("nonfinite rollout decision value")
		}
		cache.decisions[memo] = value
		return value, nil
	})
}

// Snapshot of the running totals with derived means and timings.
func (e *rolloutDecisionEngine) snapshot() RolloutDecisionReceipt {
	r := e.receipt
	r.ByStage = map[string]RolloutStageCounts{}
	for k, v := range e.receipt.ByStage {
		r.ByStage[k] = v
	}
	r.TotalRolloutPaths = r.CandidatePaths + r.BaselinePaths
	r.NominalRolloutYears = r.TotalRolloutPaths * r.Horizon
	r.Seconds = e.started.Seconds()
	if r.Decisions > 0 {
		r.MeanK = float64(r.CandidatePaths) / float64(r.Decisions)
		r.SecondsPerDecision = r.Seconds / float64(r.Decisions)
	}
	if r.TotalRolloutPaths > 0 {
		r.SecondsPerRolloutPath = r.Seconds / float64(r.TotalRolloutPaths)
		r.SecondsPerNominalYear = r.Seconds / float64(r.NominalRolloutYears)
	}
	r.Scientific, r.PosteriorCalibrated, r.FullSolverBenchmark = false, false, false
	return r
}
