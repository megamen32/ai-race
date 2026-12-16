package main

// Bounded information-constrained planning utilities. All economic and political
// transitions are callbacks; this file supplies neither a hidden-state oracle
// nor a global equilibrium claim. Projection, posterior sampling and economic
// model correctness remain independently testable caller responsibilities.

import (
	"crypto/sha256"
	"encoding/binary"
	"errors"
	"fmt"
	"math"
	"strconv"
)

type PlannerObservation struct {
	InformationKey string
	GlobalYear     int
	Data           any
}

type ContinuationPredictor interface {
	Predict(PlannerObservation) ([]float64, error)
}
type ContinuationFunc func(PlannerObservation) ([]float64, error)

func (f ContinuationFunc) Predict(v PlannerObservation) ([]float64, error) {
	if f == nil {
		return nil, errors.New("nil continuation callback")
	}
	return f(v)
}

// The only draws exposed to planning callbacks are derived from a hard-coded
// planning namespace. There is no constructor accepting an actual-future RNG.
// Each draw is addressed, so branching, action ordering and draw counts cannot
// shift later events. Candidate action IDs are deliberately absent.
type PlanningDraws struct {
	base      [32]byte
	namespace string
	year      int
}

func plannerDigest(parts ...string) [32]byte {
	h := sha256.New()
	var length [8]byte
	for _, part := range parts {
		binary.LittleEndian.PutUint64(length[:], uint64(len(part)))
		h.Write(length[:])
		h.Write([]byte(part))
	}
	var out [32]byte
	copy(out[:], h.Sum(nil))
	return out
}

func plannerDraws(seed uint64, phase string, fit int, key string, path uint64, year int) PlanningDraws {
	namespace := "ai-race-v11/planning/" + phase
	if fit >= 0 {
		namespace += "/fit" + strconv.Itoa(fit)
	}
	return PlanningDraws{base: plannerDigest("addressed-planning/1", strconv.FormatUint(seed, 10), namespace, key, strconv.FormatUint(path, 10), strconv.Itoa(year)), namespace: namespace, year: year}
}
func (d PlanningDraws) Namespace() string { return d.namespace }
func (d PlanningDraws) GlobalYear() int   { return d.year }
func (d PlanningDraws) Uniform(event, immutableActor string, occurrence uint64) float64 {
	h := sha256.New()
	h.Write(d.base[:])
	var length [8]byte
	for _, part := range []string{event, immutableActor} {
		binary.LittleEndian.PutUint64(length[:], uint64(len(part)))
		h.Write(length[:])
		h.Write([]byte(part))
	}
	binary.LittleEndian.PutUint64(length[:], occurrence)
	h.Write(length[:])
	sum := h.Sum(nil)
	// 52-bit midpoints lie strictly inside (0,1), including after float rounding.
	return (float64(binary.LittleEndian.Uint64(sum[:8])>>12) + .5) / 4503599627370496.0
}
func (d PlanningDraws) Normal(event, immutableActor string, occurrence uint64) float64 {
	u := d.Uniform(event+"/normal-radius", immutableActor, occurrence)
	v := d.Uniform(event+"/normal-angle", immutableActor, occurrence)
	return math.Sqrt(-2*math.Log(u)) * math.Cos(2*math.Pi*v)
}

type PlannerPolicyContext struct {
	Player                                                        int
	Observation                                                   PlannerObservation
	Continuation                                                  ContinuationPredictor
	FutureAmendments                                              bool
	ForesightHorizon                                              int
	AnnualCandidateCap, AmendmentCandidateCap, PolicyIterationCap int
	InPlanningRollout                                             bool
}

// CashEquivalentUtility is an UNDISCOUNTED annual money-equivalent flow in
// inherited real units. It includes income, net transfers, office, influence and
// attachment costs exactly once. Those members must not be put into
// NonMonetaryUtility to bypass the common global-year numeraire.
type PlannerTransition struct {
	NextState                                 any
	CashEquivalentUtility, NonMonetaryUtility []float64
	PolicyID                                  string // stable signature of all choices made by the future policy
	// Maxima for any one decision in this annual callback, not country totals.
	MaxAnnualCandidates, MaxAmendmentCandidates, MaxPolicyIterations int
	// Retain known nonconvergence/deviation diagnostics while still evaluating
	// the resulting conditional trajectory; never silently drop such outcomes.
	UnresolvedPolicy     bool
	MaxRelativeDeviation float64
}

type RolloutModel struct {
	Players  int
	Discount float64
	// Project is the ONLY callback passed the actual full state. Subsequent
	// states must be fresh posterior samples of the returned permitted view.
	Project      func(any, int) (PlannerObservation, error)
	SampleBelief func(PlannerObservation, PlanningDraws) (any, error)
	Observe      func(any, int) (PlannerObservation, error)
	// Step performs ONE annual transition under the supplied future policy.
	// It must project each actor's own information for that actor's choices.
	// A nonnil first action is forced only for the first transition of a branch.
	// Recursive replanning inside Step needs its own explicit work/depth bound.
	Step     func(any, *DecisionAction, PlannerPolicyContext, PlanningDraws) (PlannerTransition, error)
	Features func(PlannerObservation) ([]float64, error)
}

type RolloutOptions struct {
	Horizon, Paths int
	// Actors' behavioral foresight is distinct from numerical rollout depth.
	// A2H continuation audit retains the original policy horizon.
	PolicyHorizon                         int
	Seed                                  uint64
	PathStart                             uint64
	StartGlobalYear                       int
	DecisionKey                           string // stable exogenous address, shared across compared actions
	AllowDoubledHorizon, RefineCandidates bool
	MaxStepEvaluations                    int
	CriticalValue, RelativeTolerance      float64
}

type RolloutResult struct {
	Mean, StdError                                                  []float64
	PathValues                                                      [][]float64
	Paths, Horizon, PolicyHorizon, StartGlobalYear, StepEvaluations int
	InformationKey, Namespace                                       string
	StandardErrorsAvailable, UsesRealizedFuture                     bool
	Seed, PathStart                                                 uint64
	DecisionKey                                                     string
	UnresolvedPolicySteps                                           int
	MaxRelativePolicyDeviation                                      float64
}

func plannerModelValid(m RolloutModel) error {
	if m.Players < 1 || m.Players > 1024 || m.SampleBelief == nil || m.Observe == nil || m.Step == nil {
		return errors.New("planner requires players, posterior sampler, observation and annual transition callbacks")
	}
	return gameDiscount(m.Discount)
}

func plannerObservationValid(v PlannerObservation) error {
	if v.InformationKey == "" || v.GlobalYear < 0 {
		return errors.New("planner needs a nonempty permitted information key and nonnegative GLOBAL year")
	}
	return nil
}

func plannerHorizon(h int, audit bool) bool {
	return h == 6 || h == 12 || h == 24 || (audit && h == 48)
}

func plannerOptions(opts RolloutOptions) (RolloutOptions, error) {
	if opts.Horizon == 0 {
		opts.Horizon = 12
	}
	if !plannerHorizon(opts.Horizon, opts.AllowDoubledHorizon) {
		return opts, errors.New("main foresight must be6/12/24; doubled-H audit may use48")
	}
	if opts.PolicyHorizon == 0 {
		opts.PolicyHorizon = opts.Horizon
	}
	if !plannerHorizon(opts.PolicyHorizon, false) {
		return opts, errors.New("actors' fixed policy horizon must be6/12/24 even during a numerical2H audit")
	}
	if opts.Paths < 1 || opts.Paths > 1000000 || opts.StartGlobalYear < 0 {
		return opts, errors.New("invalid rollout paths or current GLOBAL year")
	}
	if opts.PathStart > ^uint64(0)-uint64(opts.Paths-1) {
		return opts, errors.New("planning path index overflow")
	}
	if opts.MaxStepEvaluations == 0 {
		opts.MaxStepEvaluations = 1000000
	}
	if opts.MaxStepEvaluations < 1 || int64(opts.Paths)*int64(opts.Horizon) > int64(opts.MaxStepEvaluations) {
		return opts, errors.New("rollout exceeds its explicit annual-transition budget")
	}
	if !gameFinite(opts.CriticalValue) || opts.CriticalValue < 0 {
		return opts, errors.New("invalid audit critical value")
	}
	if opts.RelativeTolerance == 0 {
		opts.RelativeTolerance = .005
	}
	if !gameFinite(opts.RelativeTolerance) || opts.RelativeTolerance <= 0 {
		return opts, errors.New("invalid utility audit tolerance")
	}
	return opts, nil
}

func plannerContext(player int, view PlannerObservation, tail ContinuationPredictor, horizon int, refined bool) PlannerPolicyContext {
	annual, amend := 128, 80
	if refined {
		annual, amend = 512, 320
	}
	return PlannerPolicyContext{Player: player, Observation: view, Continuation: tail, FutureAmendments: true, ForesightHorizon: horizon, AnnualCandidateCap: annual, AmendmentCandidateCap: amend, PolicyIterationCap: 20, InPlanningRollout: true}
}

func plannerTransitionUtility(tr PlannerTransition, ctx PlannerPolicyContext, players int) ([]float64, error) {
	if tr.NextState == nil || tr.PolicyID == "" {
		return nil, errors.New("annual transition needs a next state and an auditable future-policy signature")
	}
	if tr.MaxAnnualCandidates < 0 || tr.MaxAmendmentCandidates < 0 || tr.MaxPolicyIterations < 0 || tr.MaxAnnualCandidates > ctx.AnnualCandidateCap || tr.MaxAmendmentCandidates > ctx.AmendmentCandidateCap || tr.MaxPolicyIterations > ctx.PolicyIterationCap {
		return nil, errors.New("annual decision callback exceeded its declared candidate/iteration budget")
	}
	if !gameFinite(tr.MaxRelativeDeviation) || tr.MaxRelativeDeviation < 0 {
		return nil, errors.New("invalid future-policy deviation diagnostic")
	}
	if err := gameUtilityVector(tr.CashEquivalentUtility, players); err != nil {
		return nil, err
	}
	if len(tr.NonMonetaryUtility) != 0 {
		if err := gameUtilityVector(tr.NonMonetaryUtility, players); err != nil {
			return nil, err
		}
	}
	u := make([]float64, players)
	for i, cash := range tr.CashEquivalentUtility {
		var err error
		u[i], err = MoneyFlowUtility(cash, ctx.Observation.GlobalYear, FrozenUtilityNormalization())
		if err != nil {
			return nil, err
		}
		if len(tr.NonMonetaryUtility) > 0 {
			u[i] += tr.NonMonetaryUtility[i]
		}
	}
	if err := gameUtilityVector(u, players); err != nil {
		return nil, err
	}
	return u, nil
}

func plannerSample(m RolloutModel, view PlannerObservation, player int, draws PlanningDraws) (any, PlannerObservation, error) {
	state, err := m.SampleBelief(view, draws)
	if err != nil {
		return nil, PlannerObservation{}, err
	}
	if state == nil {
		return nil, PlannerObservation{}, errors.New("posterior sampler returned no state")
	}
	observed, err := m.Observe(state, player)
	if err != nil {
		return nil, observed, err
	}
	if err = plannerObservationValid(observed); err != nil {
		return nil, observed, err
	}
	equal, err := samePlannerObservationData(observed.Data, view.Data, view.GlobalYear)
	if err != nil {
		return nil, observed, err
	}
	if observed.GlobalYear != view.GlobalYear || observed.InformationKey != view.InformationKey || !equal {
		return nil, observed, errors.New("posterior sample changed known facts or leaked a different information/year view")
	}
	return state, observed, nil
}

// EvaluateRollouts consumes the full actual state only through Project, exactly
// once. All subsequent dynamics start from independently addressed belief
// samples. Its utility vector is conditional on the requested observer's view;
// another coalition member's participation must use that member's own view.
func EvaluateRollouts(m RolloutModel, actualState any, player int, first *DecisionAction, tail ContinuationPredictor, opts RolloutOptions) (RolloutResult, error) {
	if m.Project == nil {
		return RolloutResult{}, errors.New("explicit information projection is required")
	}
	if player < 0 || player >= m.Players {
		return RolloutResult{}, errors.New("invalid observing player")
	}
	view, err := m.Project(actualState, player)
	if err != nil {
		return RolloutResult{}, err
	}
	return EvaluateInformationRollouts(m, view, player, first, tail, opts)
}

func EvaluateInformationRollouts(m RolloutModel, view PlannerObservation, player int, first *DecisionAction, tail ContinuationPredictor, opts RolloutOptions) (RolloutResult, error) {
	var r RolloutResult
	if err := plannerModelValid(m); err != nil {
		return r, err
	}
	if player < 0 || player >= m.Players || tail == nil {
		return r, errors.New("valid observer and EXPLICIT terminal continuation are required")
	}
	if first != nil && first.ID == "" {
		return r, errors.New("empty first-action ID")
	}
	if err := plannerObservationValid(view); err != nil {
		return r, err
	}
	var err error
	opts, err = plannerOptions(opts)
	if err != nil {
		return r, err
	}
	if view.GlobalYear != opts.StartGlobalYear {
		return r, errors.New("projected view does not match the independently supplied current GLOBAL year")
	}
	if opts.DecisionKey == "" {
		opts.DecisionKey = view.InformationKey
	}
	if fit, ok := tail.(*LinearContinuation); ok && fit != nil {
		if fit.Observer != player {
			return r, errors.New("continuation fit belongs to a different private-information observer")
		}
		if fit.PolicyHorizon != 0 && fit.PolicyHorizon != opts.PolicyHorizon {
			return r, errors.New("continuation fit and rollout use different future-policy horizons")
		}
	}
	r.Paths = opts.Paths
	r.Horizon = opts.Horizon
	r.PolicyHorizon = opts.PolicyHorizon
	r.StartGlobalYear = opts.StartGlobalYear
	r.InformationKey = view.InformationKey
	r.Namespace = "ai-race-v11/planning/rollout"
	r.Seed = opts.Seed
	r.PathStart = opts.PathStart
	r.DecisionKey = opts.DecisionKey
	r.PathValues = make([][]float64, opts.Paths)
	for j := 0; j < opts.Paths; j++ {
		path := opts.PathStart + uint64(j)
		state, observation, e := plannerSample(m, view, player, plannerDraws(opts.Seed, "rollout/posterior", -1, opts.DecisionKey, path, view.GlobalYear))
		if e != nil {
			return r, e
		}
		value := make([]float64, m.Players)
		discount := 1.0
		for t := 0; t < opts.Horizon; t++ {
			ctx := plannerContext(player, observation, tail, opts.PolicyHorizon, opts.RefineCandidates)
			var action *DecisionAction
			if t == 0 {
				action = first
			}
			tr, e := m.Step(state, action, ctx, plannerDraws(opts.Seed, "rollout", -1, opts.DecisionKey, path, observation.GlobalYear))
			if e != nil {
				return r, e
			}
			u, e := plannerTransitionUtility(tr, ctx, m.Players)
			if e != nil {
				return r, e
			}
			if tr.UnresolvedPolicy {
				r.UnresolvedPolicySteps++
			}
			r.MaxRelativePolicyDeviation = math.Max(r.MaxRelativePolicyDeviation, tr.MaxRelativeDeviation)
			for i := range value {
				value[i] += discount * u[i]
			}
			discount *= m.Discount
			r.StepEvaluations++
			next, e := m.Observe(tr.NextState, player)
			if e != nil {
				return r, e
			}
			if e = plannerObservationValid(next); e != nil {
				return r, e
			}
			if next.GlobalYear != observation.GlobalYear+1 {
				return r, errors.New("annual rollout transition changed the global clock by something other than one year")
			}
			state, observation = tr.NextState, next
		}
		v, e := tail.Predict(observation)
		if e != nil {
			return r, e
		}
		if e = gameUtilityVector(v, m.Players); e != nil {
			return r, e
		}
		for i := range value {
			value[i] += discount * v[i]
		}
		if e = gameUtilityVector(value, m.Players); e != nil {
			return r, e
		}
		r.PathValues[j] = value
	}
	r.Mean, r.StdError, r.StandardErrorsAvailable, err = plannerMoments(r.PathValues, m.Players)
	return r, err
}

func plannerMoments(rows [][]float64, players int) ([]float64, []float64, bool, error) {
	if len(rows) == 0 {
		return nil, nil, false, errors.New("empty Monte Carlo sample")
	}
	mean, m2 := make([]float64, players), make([]float64, players)
	for j, row := range rows {
		if err := gameUtilityVector(row, players); err != nil {
			return nil, nil, false, err
		}
		for i, x := range row {
			delta := x - mean[i]
			mean[i] += delta / float64(j+1)
			m2[i] += delta * (x - mean[i])
		}
	}
	se := make([]float64, players)
	if len(rows) > 1 {
		for i := range se {
			se[i] = math.Sqrt(math.Max(0, m2[i]) / float64(len(rows)-1) / float64(len(rows)))
		}
	}
	if err := gameUtilityVector(mean, players); err != nil {
		return nil, nil, false, err
	}
	if err := gameUtilityVector(se, players); err != nil {
		return nil, nil, false, err
	}
	return mean, se, len(rows) > 1, nil
}

// LinearContinuation returns globally normalized value units. Features must be
// computable from a permitted observation (for example globally detrended stocks),
// not from a true hidden state. An intercept is included only if the caller's
// feature map explicitly supplies one.
type LinearContinuation struct {
	Coefficients                                 [][]float64
	FeatureCount, Observer, FitID, PolicyHorizon int
	FeatureMap                                   func(PlannerObservation) ([]float64, error) `json:"-"`
}

func (f *LinearContinuation) Predict(view PlannerObservation) ([]float64, error) {
	if f == nil || f.FeatureMap == nil || f.FeatureCount < 1 {
		return nil, errors.New("uninitialized continuation fit")
	}
	if err := plannerObservationValid(view); err != nil {
		return nil, err
	}
	x, err := f.FeatureMap(view)
	if err != nil {
		return nil, err
	}
	if len(x) != f.FeatureCount {
		return nil, errors.New("continuation feature dimension changed")
	}
	for _, v := range x {
		if !gameFinite(v) {
			return nil, errors.New("nonfinite continuation feature")
		}
	}
	u := make([]float64, len(f.Coefficients))
	for i, row := range f.Coefficients {
		if len(row) != len(x) {
			return nil, errors.New("corrupt continuation coefficient dimension")
		}
		for j, c := range row {
			u[i] += c * x[j]
		}
	}
	if err = gameUtilityVector(u, len(f.Coefficients)); err != nil {
		return nil, err
	}
	return u, nil
}

type ContinuationFitOptions struct {
	Player, Horizon                         int
	Seed                                    uint64
	PathsPerState, HoldoutPathsPerState     int
	MaxIterations, MaxStepEvaluations       int
	Ridge, RelativeTolerance, CriticalValue float64
	Initial                                 ContinuationPredictor // optional explicit warm start; zero is iteration0 only
	RefineCandidates                        bool
}

type BellmanHoldout struct {
	InformationKey                                                                        string
	GlobalYear, Paths                                                                     int
	MeanResidual, StdError, UpperAbsoluteResidual, RelativeResidual, ValueScaleErrorProxy []float64
	StandardErrorsAvailable                                                               bool
}

type ContinuationFit struct {
	Model                                                                  *LinearContinuation
	FitID, Iterations, StepEvaluations                                     int
	Status, TrainingNamespace, HoldoutNamespace                            string
	TrainingRelativeResidual, MaxLinearSystemResidual, MaxPredictionChange float64
	MaxRawHoldoutRelativeResidual, MaxHoldoutRelativeResidual              float64
	Holdout                                                                []BellmanHoldout
	GatePassed                                                             bool
	Reasons                                                                []string
	UnresolvedPolicySamples                                                int
	MaxRelativePolicyDeviation                                             float64
}

type ContinuationPair struct {
	Fits               [2]ContinuationFit
	MaxFitDisagreement float64
	GatePassed         bool
	StepEvaluations    int
	Scope              string
	Reasons            []string
}

func plannerFitOptions(m RolloutModel, opts ContinuationFitOptions, train, hold []PlannerObservation) (ContinuationFitOptions, error) {
	if err := plannerModelValid(m); err != nil {
		return opts, err
	}
	if m.Discount >= 1 {
		return opts, errors.New("stationary continuation fit requires discount<1; finite rollouts can still use an explicit tail")
	}
	if m.Features == nil || opts.Player < 0 || opts.Player >= m.Players || len(train) == 0 || len(hold) == 0 {
		return opts, errors.New("continuation fit requires features, observer, training states and independent held-out states")
	}
	if opts.Horizon == 0 {
		opts.Horizon = 12
	}
	if !plannerHorizon(opts.Horizon, false) {
		return opts, errors.New("fit policy foresight must be6/12/24")
	}
	if opts.PathsPerState < 1 || opts.PathsPerState > 1000000 || opts.HoldoutPathsPerState < 1 || opts.HoldoutPathsPerState > 1000000 || len(train) > 1000000 || len(hold) > 1000000 {
		return opts, errors.New("fit state/path budgets must be explicit, positive and at most one million each")
	}
	if opts.MaxIterations == 0 {
		opts.MaxIterations = 20
	}
	if opts.MaxIterations < 1 || opts.MaxIterations > 20 {
		return opts, errors.New("fitted-policy iteration cap must lie in1..20")
	}
	if opts.MaxStepEvaluations == 0 {
		opts.MaxStepEvaluations = 1000000
	}
	work := int64(len(train))*int64(opts.PathsPerState)*int64(opts.MaxIterations) + int64(len(hold))*int64(opts.HoldoutPathsPerState)
	if opts.MaxStepEvaluations < 1 || work > int64(opts.MaxStepEvaluations) || work < 0 {
		return opts, errors.New("fit exceeds its explicit one-step evaluation budget")
	}
	if opts.Ridge == 0 {
		opts.Ridge = 1e-8
	}
	if !gameFinite(opts.Ridge) || opts.Ridge < 0 {
		return opts, errors.New("invalid continuation ridge")
	}
	if opts.RelativeTolerance == 0 {
		opts.RelativeTolerance = .005
	}
	if !gameFinite(opts.RelativeTolerance) || opts.RelativeTolerance <= 0 || !gameFinite(opts.CriticalValue) || opts.CriticalValue < 0 {
		return opts, errors.New("invalid continuation audit thresholds")
	}
	seen := map[string]bool{}
	for _, views := range [][]PlannerObservation{train, hold} {
		for _, v := range views {
			if err := plannerObservationValid(v); err != nil {
				return opts, err
			}
			key := fmt.Sprintf("%d:%s:%d", len(v.InformationKey), v.InformationKey, v.GlobalYear)
			if seen[key] {
				return opts, errors.New("training and held-out information states must be unique and disjoint")
			}
			seen[key] = true
		}
	}
	return opts, nil
}

const MaxContinuationFeatures = 256

func plannerFeatures(m RolloutModel, view PlannerObservation, dimension int) ([]float64, error) {
	x, err := m.Features(view)
	if err != nil {
		return nil, err
	}
	if len(x) < 1 || len(x) > MaxContinuationFeatures || (dimension > 0 && len(x) != dimension) {
		return nil, fmt.Errorf("continuation needs a stable1..%d-dimensional feature vector", MaxContinuationFeatures)
	}
	for _, v := range x {
		if !gameFinite(v) {
			return nil, errors.New("nonfinite continuation feature")
		}
	}
	return gameCopy(x), nil
}

type plannerBellmanSample struct {
	view       PlannerObservation
	x, next    []float64
	utility    []float64
	policy     string
	unresolved bool
	deviation  float64
}

func plannerBellmanSamples(m RolloutModel, views []PlannerObservation, opts ContinuationFitOptions, fit int, phase string, tail ContinuationPredictor, paths, dimension int) ([]plannerBellmanSample, string, error) {
	rows := make([]plannerBellmanSample, 0, len(views)*paths)
	signature := sha256.New()
	for _, view := range views {
		x, err := plannerFeatures(m, view, dimension)
		if err != nil {
			return nil, "", err
		}
		key := fmt.Sprintf("%d:%s:%d", len(view.InformationKey), view.InformationKey, view.GlobalYear)
		for path := 0; path < paths; path++ {
			draws := plannerDraws(opts.Seed, phase, fit, key, uint64(path), view.GlobalYear)
			state, observation, err := plannerSample(m, view, opts.Player, plannerDraws(opts.Seed, phase+"/posterior", fit, key, uint64(path), view.GlobalYear))
			if err != nil {
				return nil, "", err
			}
			ctx := plannerContext(opts.Player, observation, tail, opts.Horizon, opts.RefineCandidates)
			tr, err := m.Step(state, nil, ctx, draws)
			if err != nil {
				return nil, "", err
			}
			u, err := plannerTransitionUtility(tr, ctx, m.Players)
			if err != nil {
				return nil, "", err
			}
			nextView, err := m.Observe(tr.NextState, opts.Player)
			if err != nil {
				return nil, "", err
			}
			if err = plannerObservationValid(nextView); err != nil {
				return nil, "", err
			}
			if nextView.GlobalYear != view.GlobalYear+1 {
				return nil, "", errors.New("fitted-policy transition changed the global clock")
			}
			next, err := plannerFeatures(m, nextView, dimension)
			if err != nil {
				return nil, "", err
			}
			rows = append(rows, plannerBellmanSample{view: view, x: x, next: next, utility: u, policy: tr.PolicyID, unresolved: tr.UnresolvedPolicy, deviation: tr.MaxRelativeDeviation})
			fmt.Fprintf(signature, "%d:%s;", len(tr.PolicyID), tr.PolicyID)
		}
	}
	return rows, fmt.Sprintf("%x", signature.Sum(nil)), nil
}

// Linear temporal-difference moment equations, with explicit ridge:
// A=E[phi(s)(phi(s)-beta*phi(s'))^T]+ridge*I, b=E[phi(s)*u(s)].
// This is an approximate function fit, not a proof of policy/value convergence.
// The policy is selected using the previous iterate; training noise is fixed
// across iterations, while fits0/1 and held-out draws use separate namespaces.
func plannerFitLinear(rows []plannerBellmanSample, players, dimension int, discount, ridge float64) ([][]float64, float64, error) {
	if len(rows) == 0 {
		return nil, 0, errors.New("empty Bellman training sample")
	}
	a := make([][]float64, dimension)
	b := make([][]float64, dimension)
	for i := 0; i < dimension; i++ {
		a[i] = make([]float64, dimension)
		b[i] = make([]float64, players)
	}
	weight := 1 / float64(len(rows))
	for _, row := range rows {
		for i := 0; i < dimension; i++ {
			for j := 0; j < dimension; j++ {
				a[i][j] += weight * row.x[i] * (row.x[j] - discount*row.next[j])
			}
			for p := 0; p < players; p++ {
				b[i][p] += weight * row.x[i] * row.utility[p]
			}
		}
	}
	for i := 0; i < dimension; i++ {
		a[i][i] += ridge
	}
	matrix := make([][]float64, dimension)
	for i := 0; i < dimension; i++ {
		matrix[i] = make([]float64, dimension+players)
		copy(matrix[i], a[i])
		copy(matrix[i][dimension:], b[i])
	}
	for col := 0; col < dimension; col++ {
		pivot := col
		for r := col + 1; r < dimension; r++ {
			if math.Abs(matrix[r][col]) > math.Abs(matrix[pivot][col]) {
				pivot = r
			}
		}
		if !gameFinite(matrix[pivot][col]) || math.Abs(matrix[pivot][col]) < 1e-14 {
			return nil, 0, errors.New("singular or numerically unresolved continuation moment system")
		}
		matrix[pivot], matrix[col] = matrix[col], matrix[pivot]
		for r := col + 1; r < dimension; r++ {
			factor := matrix[r][col] / matrix[col][col]
			matrix[r][col] = 0
			for j := col + 1; j < dimension+players; j++ {
				matrix[r][j] -= factor * matrix[col][j]
			}
		}
	}
	coeff := make([][]float64, players)
	for p := 0; p < players; p++ {
		coeff[p] = make([]float64, dimension)
		for r := dimension - 1; r >= 0; r-- {
			v := matrix[r][dimension+p]
			for j := r + 1; j < dimension; j++ {
				v -= matrix[r][j] * coeff[p][j]
			}
			coeff[p][r] = v / matrix[r][r]
		}
		if err := gameUtilityVector(coeff[p], dimension); err != nil {
			return nil, 0, err
		}
	}
	residual := 0.0
	for i := 0; i < dimension; i++ {
		for p := 0; p < players; p++ {
			v := -b[i][p]
			for j := 0; j < dimension; j++ {
				v += a[i][j] * coeff[p][j]
			}
			residual = math.Max(residual, math.Abs(v)/math.Max(1, math.Abs(b[i][p])))
		}
	}
	if !gameFinite(residual) {
		return nil, 0, errors.New("nonfinite continuation linear-system residual")
	}
	return coeff, residual, nil
}

func plannerDot(coeff [][]float64, x []float64) []float64 {
	out := make([]float64, len(coeff))
	for i, row := range coeff {
		for j, c := range row {
			out[i] += c * x[j]
		}
	}
	return out
}

func plannerBellmanAudit(rows []plannerBellmanSample, model *LinearContinuation, discount, critical float64, paths int) ([]BellmanHoldout, float64, float64, error) {
	if paths < 1 || len(rows)%paths != 0 {
		return nil, 0, 0, errors.New("invalid Bellman audit sample grouping")
	}
	audits := []BellmanHoldout{}
	maxRaw, maxProxy := 0.0, 0.0
	for start := 0; start < len(rows); start += paths {
		first := rows[start]
		current := plannerDot(model.Coefficients, first.x)
		residuals := make([][]float64, paths)
		for j := 0; j < paths; j++ {
			row := rows[start+j]
			future := plannerDot(model.Coefficients, row.next)
			residuals[j] = make([]float64, len(current))
			for i := range current {
				residuals[j][i] = current[i] - row.utility[i] - discount*future[i]
			}
		}
		mean, se, available, err := plannerMoments(residuals, len(current))
		if err != nil {
			return nil, 0, 0, err
		}
		audit := BellmanHoldout{InformationKey: first.view.InformationKey, GlobalYear: first.view.GlobalYear, Paths: paths, MeanResidual: mean, StdError: se, StandardErrorsAvailable: available, UpperAbsoluteResidual: make([]float64, len(current)), RelativeResidual: make([]float64, len(current)), ValueScaleErrorProxy: make([]float64, len(current))}
		for i := range current {
			upper := math.Abs(mean[i]) + critical*se[i]
			scale := math.Max(1, math.Abs(current[i]))
			audit.UpperAbsoluteResidual[i] = upper
			audit.RelativeResidual[i] = upper / scale
			audit.ValueScaleErrorProxy[i] = upper / ((1 - discount) * scale)
			maxRaw = math.Max(maxRaw, audit.RelativeResidual[i])
			maxProxy = math.Max(maxProxy, audit.ValueScaleErrorProxy[i])
		}
		audits = append(audits, audit)
	}
	if !gameFinite(maxRaw) || !gameFinite(maxProxy) {
		return nil, 0, 0, errors.New("nonfinite Bellman audit")
	}
	return audits, maxRaw, maxProxy, nil
}

func plannerPredictionChange(old, new ContinuationPredictor, views []PlannerObservation, players int) (float64, error) {
	maximum := 0.0
	for _, view := range views {
		a, err := old.Predict(view)
		if err != nil {
			return 0, err
		}
		b, err := new.Predict(view)
		if err != nil {
			return 0, err
		}
		if err = gameUtilityVector(a, players); err != nil {
			return 0, err
		}
		if err = gameUtilityVector(b, players); err != nil {
			return 0, err
		}
		for i := range a {
			maximum = math.Max(maximum, math.Abs(b[i]-a[i])/math.Max(1, math.Abs(a[i])))
		}
	}
	if !gameFinite(maximum) {
		return 0, errors.New("nonfinite continuation-fit change")
	}
	return maximum, nil
}

func FitContinuation(m RolloutModel, train, hold []PlannerObservation, opts ContinuationFitOptions, fitID int) (ContinuationFit, error) {
	var result ContinuationFit
	if fitID < 0 || fitID > 1 {
		return result, errors.New("the declared independent continuation pair uses fit IDs0 and1")
	}
	var err error
	opts, err = plannerFitOptions(m, opts, train, hold)
	if err != nil {
		return result, err
	}
	x, err := plannerFeatures(m, train[0], 0)
	if err != nil {
		return result, err
	}
	dimension := len(x)
	result.FitID = fitID
	result.TrainingNamespace = fmt.Sprintf("ai-race-v11/planning/fit-training/fit%d", fitID)
	result.HoldoutNamespace = fmt.Sprintf("ai-race-v11/planning/fit-holdout/fit%d", fitID)
	var old ContinuationPredictor = opts.Initial
	if old == nil {
		old = ContinuationFunc(func(v PlannerObservation) ([]float64, error) { return make([]float64, m.Players), nil })
	}
	previousSignature := ""
	seen := map[string]int{}
	for iteration := 1; iteration <= opts.MaxIterations; iteration++ {
		rows, signature, err := plannerBellmanSamples(m, train, opts, fitID, "fit-training", old, opts.PathsPerState, dimension)
		if err != nil {
			return result, err
		}
		result.StepEvaluations += len(rows)
		// Gate the final selected policy, not an intentionally crude warm start.
		result.UnresolvedPolicySamples = 0
		result.MaxRelativePolicyDeviation = 0
		for _, row := range rows {
			if row.unresolved {
				result.UnresolvedPolicySamples++
			}
			result.MaxRelativePolicyDeviation = math.Max(result.MaxRelativePolicyDeviation, row.deviation)
		}
		coeff, residual, err := plannerFitLinear(rows, m.Players, dimension, m.Discount, opts.Ridge)
		if err != nil {
			return result, err
		}
		model := &LinearContinuation{Coefficients: coeff, FeatureCount: dimension, Observer: opts.Player, FitID: fitID, PolicyHorizon: opts.Horizon, FeatureMap: m.Features}
		change, err := plannerPredictionChange(old, model, train, m.Players)
		if err != nil {
			return result, err
		}
		_, _, trainingResidual, err := plannerBellmanAudit(rows, model, m.Discount, 0, opts.PathsPerState)
		if err != nil {
			return result, err
		}
		result.Model = model
		result.Iterations = iteration
		result.MaxLinearSystemResidual = math.Max(result.MaxLinearSystemResidual, residual)
		result.MaxPredictionChange = change
		result.TrainingRelativeResidual = trainingResidual
		if iteration > 1 && signature == previousSignature && change <= opts.RelativeTolerance {
			if trainingResidual <= opts.RelativeTolerance && residual <= 1e-10 {
				result.Status = "fit_converged"
			} else {
				result.Status = "fit_stalled"
			}
			break
		}
		if iteration == opts.MaxIterations {
			result.Status = "iteration_cap"
			break
		}
		if first, ok := seen[signature]; ok && first < iteration-1 {
			result.Status = "policy_cycle_detected"
			break
		}
		seen[signature] = iteration
		previousSignature = signature
		old = model
	}
	// Held-out outcomes are evaluated ONCE, after the training-only stopping
	// decision. They neither select the iteration nor update the coefficients.
	rows, _, err := plannerBellmanSamples(m, hold, opts, fitID, "fit-holdout", result.Model, opts.HoldoutPathsPerState, dimension)
	if err != nil {
		return result, err
	}
	result.StepEvaluations += len(rows)
	for _, row := range rows {
		if row.unresolved {
			result.UnresolvedPolicySamples++
		}
		result.MaxRelativePolicyDeviation = math.Max(result.MaxRelativePolicyDeviation, row.deviation)
	}
	result.Holdout, result.MaxRawHoldoutRelativeResidual, result.MaxHoldoutRelativeResidual, err = plannerBellmanAudit(rows, result.Model, m.Discount, opts.CriticalValue, opts.HoldoutPathsPerState)
	if err != nil {
		return result, err
	}
	if result.Status != "fit_converged" {
		result.Reasons = append(result.Reasons, result.Status)
	}
	if opts.CriticalValue <= 0 {
		result.Reasons = append(result.Reasons, "audit_critical_value_not_declared")
	}
	if opts.HoldoutPathsPerState < 2 {
		result.Reasons = append(result.Reasons, "heldout_standard_error_unavailable")
	}
	if result.MaxLinearSystemResidual > 1e-10 {
		result.Reasons = append(result.Reasons, "linear_system_residual")
	}
	if result.MaxHoldoutRelativeResidual > opts.RelativeTolerance {
		result.Reasons = append(result.Reasons, "heldout_value_scale_residual")
	}
	if result.UnresolvedPolicySamples > 0 {
		result.Reasons = append(result.Reasons, "future_policy_unresolved")
	}
	if result.MaxRelativePolicyDeviation > opts.RelativeTolerance {
		result.Reasons = append(result.Reasons, "future_policy_deviation")
	}
	result.GatePassed = len(result.Reasons) == 0
	return result, nil
}

func FitContinuationPair(m RolloutModel, train, hold []PlannerObservation, opts ContinuationFitOptions) (ContinuationPair, error) {
	var pair ContinuationPair
	var err error
	opts, err = plannerFitOptions(m, opts, train, hold)
	if err != nil {
		return pair, err
	}
	pair.Scope = "two independently addressed approximate continuation fits; sampled-state diagnostics, not a uniform value bound or global equilibrium"
	for fit := 0; fit < 2; fit++ {
		pair.Fits[fit], err = FitContinuation(m, train, hold, opts, fit)
		if err != nil {
			return pair, err
		}
		pair.StepEvaluations += pair.Fits[fit].StepEvaluations
		if !pair.Fits[fit].GatePassed {
			pair.Reasons = append(pair.Reasons, fmt.Sprintf("fit%d_gate_failed", fit))
		}
	}
	pair.MaxFitDisagreement, err = plannerPredictionChange(pair.Fits[0].Model, pair.Fits[1].Model, hold, m.Players)
	if err != nil {
		return pair, err
	}
	if pair.MaxFitDisagreement > opts.RelativeTolerance {
		pair.Reasons = append(pair.Reasons, "independent_fit_disagreement")
	}
	pair.GatePassed = len(pair.Reasons) == 0
	return pair, nil
}

type PlannerPairedDifference struct {
	Mean, StdError, UpperAbsolute, RelativeUpper []float64
	Paths                                        int
	StandardErrorsAvailable                      bool
}
type PlannerAudit struct {
	Primary, OtherFit, DoubledHorizon              RolloutResult
	FitDifference, HorizonDifference               PlannerPairedDifference
	MaxRelativeFitChange, MaxRelativeHorizonChange float64
	GatePassed                                     bool
	Reasons                                        []string
	Scope                                          string
}

func plannerPaired(a, b RolloutResult, critical float64) (PlannerPairedDifference, float64, error) {
	var result PlannerPairedDifference
	if a.Paths != b.Paths || a.Seed != b.Seed || a.PathStart != b.PathStart || a.DecisionKey != b.DecisionKey || a.StartGlobalYear != b.StartGlobalYear || a.Namespace != b.Namespace || a.InformationKey != b.InformationKey || a.PolicyHorizon != b.PolicyHorizon {
		return result, 0, errors.New("rollout comparison does not have identical addressed planning paths/views/future-policy horizon")
	}
	if len(a.Mean) != len(b.Mean) || len(a.PathValues) != a.Paths || len(b.PathValues) != b.Paths {
		return result, 0, errors.New("invalid paired rollout dimensions")
	}
	rows := make([][]float64, a.Paths)
	for j := range rows {
		if len(a.PathValues[j]) != len(a.Mean) || len(b.PathValues[j]) != len(a.Mean) {
			return result, 0, errors.New("invalid paired path utility dimension")
		}
		rows[j] = make([]float64, len(a.Mean))
		for i := range rows[j] {
			rows[j][i] = b.PathValues[j][i] - a.PathValues[j][i]
		}
	}
	var err error
	result.Mean, result.StdError, result.StandardErrorsAvailable, err = plannerMoments(rows, len(a.Mean))
	if err != nil {
		return result, 0, err
	}
	result.Paths = a.Paths
	result.UpperAbsolute = make([]float64, len(a.Mean))
	result.RelativeUpper = make([]float64, len(a.Mean))
	maximum := 0.0
	for i := range a.Mean {
		result.UpperAbsolute[i] = math.Abs(result.Mean[i]) + critical*result.StdError[i]
		result.RelativeUpper[i] = result.UpperAbsolute[i] / math.Max(1, math.Abs(a.Mean[i]))
		maximum = math.Max(maximum, result.RelativeUpper[i])
	}
	if !gameFinite(maximum) {
		return result, 0, errors.New("nonfinite paired rollout audit")
	}
	return result, maximum, nil
}

// AuditPlannerValue preserves the same public projection, posterior-sampling
// addresses and future amendment-enabled policy in all branches. It changes
// only fit0 -> fit1 or H -> 2H. Candidate refinement is a separate option; it
// must not be silently bundled with the doubled-lookahead diagnostic.
func AuditPlannerValue(m RolloutModel, actualState any, player int, first *DecisionAction, pair ContinuationPair, opts RolloutOptions) (PlannerAudit, error) {
	var r PlannerAudit
	var err error
	opts, err = plannerOptions(opts)
	if err != nil {
		return r, err
	}
	if !plannerHorizon(opts.Horizon, false) {
		return r, errors.New("audit needs a main6/12/24 horizon to double")
	}
	if m.Project == nil || player < 0 || player >= m.Players || pair.Fits[0].Model == nil || pair.Fits[1].Model == nil {
		return r, errors.New("audit needs a projection, observer and both continuation models")
	}
	view, err := m.Project(actualState, player)
	if err != nil {
		return r, err
	}
	r.Primary, err = EvaluateInformationRollouts(m, view, player, first, pair.Fits[0].Model, opts)
	if err != nil {
		return r, err
	}
	r.OtherFit, err = EvaluateInformationRollouts(m, view, player, first, pair.Fits[1].Model, opts)
	if err != nil {
		return r, err
	}
	doubled := opts
	doubled.Horizon *= 2
	doubled.AllowDoubledHorizon = true
	r.DoubledHorizon, err = EvaluateInformationRollouts(m, view, player, first, pair.Fits[0].Model, doubled)
	if err != nil {
		return r, err
	}
	r.FitDifference, r.MaxRelativeFitChange, err = plannerPaired(r.Primary, r.OtherFit, opts.CriticalValue)
	if err != nil {
		return r, err
	}
	r.HorizonDifference, r.MaxRelativeHorizonChange, err = plannerPaired(r.Primary, r.DoubledHorizon, opts.CriticalValue)
	if err != nil {
		return r, err
	}
	if !pair.GatePassed {
		r.Reasons = append(r.Reasons, "continuation_pair_gate_failed")
	}
	if opts.CriticalValue <= 0 {
		r.Reasons = append(r.Reasons, "audit_critical_value_not_declared")
	}
	if opts.Paths < 2 {
		r.Reasons = append(r.Reasons, "paired_standard_error_unavailable")
	}
	if r.MaxRelativeFitChange > opts.RelativeTolerance {
		r.Reasons = append(r.Reasons, "independent_fit_rollout_disagreement")
	}
	if r.MaxRelativeHorizonChange > opts.RelativeTolerance {
		r.Reasons = append(r.Reasons, "doubled_horizon_disagreement")
	}
	for _, branch := range []RolloutResult{r.Primary, r.OtherFit, r.DoubledHorizon} {
		if branch.UnresolvedPolicySteps > 0 || branch.MaxRelativePolicyDeviation > opts.RelativeTolerance {
			r.Reasons = append(r.Reasons, "future_policy_unresolved_or_deviating")
			break
		}
	}
	r.GatePassed = len(r.Reasons) == 0
	r.Scope = "paired sampled-state rollout diagnostics at H, other fit H, and2H; no global equilibrium or uniform omitted-action bound"
	return r, nil
}
