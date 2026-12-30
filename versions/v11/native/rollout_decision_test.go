package main

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"reflect"
	"strconv"
	"strings"
	"testing"
)

// Deterministic pseudo-random paired gains: gain(i) = mu + noise(i).
func syntheticGains(mu, spread float64, calls *[][2]int) func(int, int) ([]float64, error) {
	return func(start, count int) ([]float64, error) {
		if calls != nil {
			*calls = append(*calls, [2]int{start, count})
		}
		out := make([]float64, count)
		for i := range out {
			digest := sha256.Sum256([]byte{byte(start + i), byte((start + i) >> 8), 7})
			u := (float64(binary.LittleEndian.Uint64(digest[:8])>>11) + .5) / (1 << 53)
			out[i] = mu + spread*(2*u-1)
		}
		return out, nil
	}
}

func TestRolloutStopRuleStopsOnSignificanceExactnessOrCap(t *testing.T) {
	rule := rolloutStopRule{Initial: 4, Max: 256, Z: 2.5}
	var calls [][2]int
	clear, err := sequentialPairedGain(rule, syntheticGains(1, .5, &calls))
	if err != nil {
		t.Fatal(err)
	}
	if !clear.Significant || len(clear.Gains) != 4 || clear.Mean <= 0 || !reflect.DeepEqual(calls, [][2]int{{0, 4}}) {
		t.Fatal("a clear gain did not stop after the initial paths", len(clear.Gains), calls)
	}
	calls = nil
	noisy, err := sequentialPairedGain(rule, syntheticGains(.05, 1, &calls))
	if err != nil {
		t.Fatal(err)
	}
	// Paths are requested contiguously: K0 first, then one at a time.
	next := 0
	for i, c := range calls {
		if c[0] != next || (i == 0 && c[1] != 4) || (i > 0 && c[1] != 1) {
			t.Fatal("paths requested out of order", calls)
		}
		next += c[1]
	}
	if next != len(noisy.Gains) {
		t.Fatal("stopping point differs from requested paths")
	}
	// The rule did not fire at any earlier K >= K0, and fires (or caps) at K.
	for k := 4; k < len(noisy.Gains); k++ {
		mean, se := pairedMeanStdError(noisy.Gains[:k])
		if math.Abs(mean) > 2.5*se || se == 0 {
			t.Fatal("sequential rule ignored an earlier stopping point", k)
		}
	}
	mean, se := pairedMeanStdError(noisy.Gains)
	if noisy.Mean != mean || noisy.StdError != se || !(noisy.HitMax || math.Abs(mean) > 2.5*se) {
		t.Fatal("reported stop disagrees with the rule")
	}
	zero, err := sequentialPairedGain(rule, func(start, count int) ([]float64, error) { return make([]float64, count), nil })
	if err != nil || !zero.Exact || len(zero.Gains) != 4 || zero.Mean != 0 {
		t.Fatal("identical outcomes should stop at K0 with an exact zero gain")
	}
	alternating := func(start, count int) ([]float64, error) {
		out := make([]float64, count)
		for i := range out {
			out[i] = float64(1 - 2*((start+i)%2))
		}
		return out, nil
	}
	capped, err := sequentialPairedGain(rolloutStopRule{Initial: 4, Max: 16, Z: 2.5}, alternating)
	if err != nil || !capped.HitMax || len(capped.Gains) != 16 || capped.Significant || capped.Exact {
		t.Fatal("a zero-mean noisy comparison must stop at Kmax", len(capped.Gains))
	}
	for _, bad := range []rolloutStopRule{{1, 8, 2.5}, {8, 4, 2.5}, {4, 8, 0}, {4, 8, math.NaN()}, {4, rolloutDecisionPathCap + 1, 2.5}} {
		if _, err := sequentialPairedGain(bad, alternating); err == nil {
			t.Fatal("invalid stopping rule accepted", bad)
		}
	}
	nonfinite := func(start, count int) ([]float64, error) { return []float64{math.Inf(1), 0, 0, 0}[:count], nil }
	if _, err := sequentialPairedGain(rule, nonfinite); err == nil {
		t.Fatal("nonfinite paired gains accepted")
	}
}

func TestRolloutStopRuleIsDeterministicAndMatchesExactSign(t *testing.T) {
	rule := rolloutStopRule{Initial: 4, Max: 256, Z: 2.5}
	for _, mu := range []float64{-.4, -.15, .15, .4} {
		a, err := sequentialPairedGain(rule, syntheticGains(mu, 1, nil))
		if err != nil {
			t.Fatal(err)
		}
		b, _ := sequentialPairedGain(rule, syntheticGains(mu, 1, nil))
		if !reflect.DeepEqual(a, b) {
			t.Fatal("sequential comparison is not reproducible")
		}
		exact, _ := syntheticGains(mu, 1, nil)(0, 4096)
		m, _ := pairedMeanStdError(exact)
		if (a.Mean > 0) != (m > 0) {
			t.Fatal("sequential choice differs from the exact comparison", mu, a.Mean, m)
		}
	}
}

func TestRolloutDecisionSeedsDependOnDecisionIdentityNotCandidate(t *testing.T) {
	e := &rolloutDecisionEngine{identity: "ai-race-v11/x\x00123\x00d000\x007"}
	key := TrainingSampleKey{Stage: "proposal", Country: 1, Actor: 2, GlobalYear: 17, InformationKey: "abc", CandidateID: "one"}
	seed := e.seed(key)
	other := key
	other.CandidateID = "two"
	if e.seed(other) != seed {
		t.Fatal("candidate identity broke common random numbers")
	}
	for _, change := range []func(*TrainingSampleKey){
		func(k *TrainingSampleKey) { k.GlobalYear++ }, func(k *TrainingSampleKey) { k.Country = 0 },
		func(k *TrainingSampleKey) { k.Actor = 3 }, func(k *TrainingSampleKey) { k.Stage = "rights" },
	} {
		k := key
		change(&k)
		if e.seed(k) == seed {
			t.Fatal("decision identity omitted from the rollout seed")
		}
	}
	f := &rolloutDecisionEngine{identity: "ai-race-v11/x\x00123\x00d000\x008"}
	if f.seed(key) == seed {
		t.Fatal("path identity omitted from the rollout seed")
	}
}

// A noisy continuation: a deterministic function of the terminal observation
// whose information key differs between paths and between alternatives.
func noisyPotentialContinuation(m *SimulationModel, spread float64) ContinuationFunc {
	return func(v PlannerObservation) ([]float64, error) {
		p, err := PermittedContinuationPotential(v, m)
		digest := sha256.Sum256([]byte(v.InformationKey))
		u := (float64(binary.LittleEndian.Uint64(digest[:8])>>11) + .5) / (1 << 53)
		return []float64{p + spread*(2*u-1)}, err
	}
}

func rolloutTestEngine(t *testing.T, m *SimulationModel, future AnnualValueProvider, cont ContinuationPredictor, k0, kmax int) *rolloutDecisionEngine {
	t.Helper()
	e, provider, err := newRolloutDecisionEngineWith(m, future, cont, RolloutDecisionConfig{FuturePolicy: NumericalPolicySource{Kind: "bootstrap_indifference_v1"},
		InitialPaths: k0, MaxPaths: kmax, Z: 2.5, MaxValueCalls: 1000000}, "ai-race-v11/test\x001\x00fixture\x000", nil)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = provider.Investment(PlannerObservation{}, InvestmentAction{}, AnnualInvestmentValueContext{}); err == nil {
		t.Fatal("rollout provider accepted a call without its latent root")
	}
	return e
}

func TestRolloutDecisionPicksTheExactChoiceOnAClearPoliticalGain(t *testing.T) {
	_, power, m, annual := capturedTrainingRoots(t)
	m.Parameters["H"] = 6
	cont := noisyPotentialContinuation(m, 20)
	e := rolloutTestEngine(t, m, annual.Provider, cont, 4, 16)
	baseline := power
	var err error
	baseline.Action, baseline.Context, err = ConditionalPowerBaseline(power.View, power.Action, power.Context)
	if err != nil {
		t.Fatal(err)
	}
	baseline.Key.CandidateID = baseline.Context.CandidateID
	if baseline.Key.CandidateID == power.Key.CandidateID {
		t.Fatal("fixture candidate equals its stage baseline")
	}
	cache := newRolloutDecisionCache()
	vb, err := e.power(baseline, cache)
	if err != nil {
		t.Fatal(err)
	}
	vc, err := e.power(power, cache)
	if err != nil {
		t.Fatal(err)
	}
	r := e.snapshot()
	if r.TrivialDecisions != 1 || r.Decisions != 1 || r.CandidatePaths < 4 || r.BaselinePaths != r.CandidatePaths || r.Scientific || r.PosteriorCalibrated || r.FullSolverBenchmark {
		t.Fatal("rollout receipt counts are wrong", r.TrivialDecisions, r.Decisions, r.CandidatePaths, r.BaselinePaths)
	}
	// Exact comparison: a fixed larger number of paired paths, same stream.
	exact := 32
	o := e.options(power.Key, 0, exact)
	base, err := EvaluateTrainingPower(baseline, m, o)
	if err != nil {
		t.Fatal(err)
	}
	cand, err := EvaluateTrainingPower(power, m, o)
	if err != nil {
		t.Fatal(err)
	}
	gains, mean, se, err := conditionalPairedResult(base, cand)
	if err != nil {
		t.Fatal(err)
	}
	if math.Abs(mean) < 3*se || se == 0 {
		t.Fatal("fixture gain is not clear and noisy", mean, se)
	}
	if (vc > vb) != (mean > 0) {
		t.Fatal("rollout decision differs from the exact comparison", vc-vb, mean)
	}
	// The sequential estimate is the prefix of the same paired paths.
	k := r.CandidatePaths
	prefix, _ := pairedMeanStdError(gains[:k])
	if math.Abs((vc-vb)-prefix) > 1e-9*math.Max(1, math.Abs(prefix)) {
		t.Fatal("sequential estimate is not the prefix of the paired stream", vc-vb, prefix)
	}
	// Memoized at the same root, reproducible in a fresh engine.
	if again, _ := e.power(power, cache); again != vc || e.snapshot().MemoHits != 1 {
		t.Fatal("repeated candidate was re-estimated")
	}
	f := rolloutTestEngine(t, m, annual.Provider, cont, 4, 16)
	if again, err := f.power(power, newRolloutDecisionCache()); err != nil || again != vc {
		t.Fatal("rollout decision is not reproducible", err)
	}
}

func rolloutYearFixture(t *testing.T) (SimulationState, *SimulationModel, AnnualOptions) {
	t.Helper()
	s, m, o := annualFixture(t)
	m.Parameters["discount"] = .97
	m.Parameters["H"] = 6
	for len(m.Economy.Growth) < 32 {
		m.Economy.Growth = append(m.Economy.Growth, m.Economy.Growth[len(m.Economy.Growth)-1])
	}
	for len(m.Economy.Supply) < 31 {
		m.Economy.Supply = append(m.Economy.Supply, m.Economy.Supply[len(m.Economy.Supply)-1])
		m.Economy.GridCap = append(m.Economy.GridCap, m.Economy.GridCap[len(m.Economy.GridCap)-1])
	}
	o.DynamicAmendments = true
	return s, m, o
}

// Plumbing: every actual private decision reaches the hooks with a root that
// round-trips its observation, and the year is a pure function of the hooks.
func TestRolloutHooksReceiveEveryActualDecisionRoot(t *testing.T) {
	s, m, o := rolloutYearFixture(t)
	run := func() (AnnualStep, map[string]int) {
		seen := map[string]int{}
		caches := map[*rolloutDecisionCache]bool{}
		fake := func(key TrainingSampleKey, cache *rolloutDecisionCache) float64 {
			caches[cache] = true
			digest := sha256.Sum256([]byte(key.InformationKey + "/" + key.CandidateID))
			return float64(digest[0]) / 255
		}
		local := o
		local.Provider = AnnualValueProvider{ID: "hook-fixture", Investment: func(PlannerObservation, InvestmentAction, AnnualInvestmentValueContext) (float64, error) {
			return 0, os.ErrInvalid
		}, Power: func(PlannerObservation, PowerMove, PowerValueContext) (float64, error) { return 0, os.ErrInvalid }}
		local.DecisionRollout = &AnnualDecisionRollout{
			Investment: func(sample TrainingInvestmentSample, cache *rolloutDecisionCache) (float64, error) {
				if err := CheckSimulationBeliefKnownFacts(sample.View, sample.Prepared); err != nil || sample.Key != trainingInvestmentKey(sample.View, sample.Context) {
					t.Fatal("investment root does not reproduce its observation", err)
				}
				seen[sample.Key.Stage]++
				return fake(sample.Key, cache), nil
			},
			Power: func(sample TrainingPowerSample, cache *rolloutDecisionCache) (float64, error) {
				if err := CheckSimulationBeliefKnownFacts(sample.View, sample.Start.Current); err != nil || sample.Key != trainingPowerKey(sample.View, sample.Context) ||
					sample.Context.OwnAvailableCash != sample.Start.Cash[sample.Context.Country][sample.Context.Actor] {
					t.Fatal("political root does not reproduce its observation or funding", err)
				}
				seen[sample.Key.Stage]++
				return fake(sample.Key, cache), nil
			},
		}
		step, err := AdvanceSimulationYear(s, m, local)
		if err != nil {
			t.Fatal(err)
		}
		seen["caches"] = len(caches)
		return step, seen
	}
	a, seenA := run()
	b, seenB := run()
	xa, _ := json.Marshal(a.Next)
	xb, _ := json.Marshal(b.Next)
	if string(xa) != string(xb) || !reflect.DeepEqual(seenA, seenB) {
		t.Fatal("rollout-hook year is not reproducible")
	}
	investment, power := 0, 0
	for stage, n := range seenA {
		if strings.HasPrefix(stage, "power:") {
			power += n
		} else if stage != "caches" {
			investment += n
		}
	}
	if investment == 0 || power == 0 || seenA["caches"] < 2 || a.Scientific {
		t.Fatal("rollout hooks missed investment or political decisions", seenA)
	}
	bad := o
	bad.DecisionRollout = &AnnualDecisionRollout{}
	if _, err := AdvanceSimulationYear(s, m, bad); err == nil {
		t.Fatal("incomplete rollout hooks accepted")
	}
	training := o
	training.DecisionRollout = &AnnualDecisionRollout{Investment: func(TrainingInvestmentSample, *rolloutDecisionCache) (float64, error) { return 0, nil },
		Power: func(TrainingPowerSample, *rolloutDecisionCache) (float64, error) { return 0, nil }}
	training.Address.Namespace = NumericTrainingNamespace + "x"
	if _, err := AdvanceSimulationYear(s, m, training); err == nil {
		t.Fatal("rollout decisions accepted inside a training stream")
	}
}

// One full annual transition with the real rollout engine. Slow (minutes):
// V11_ROLLOUT_SLOW_TESTS=1 go test -run RolloutDecisionYear
func TestRolloutDecisionYearIsReproducibleAndCountsDecisions(t *testing.T) {
	if os.Getenv("V11_ROLLOUT_SLOW_TESTS") == "" {
		t.Skip("slow: set V11_ROLLOUT_SLOW_TESTS=1")
	}
	s, m, o := rolloutYearFixture(t)
	run := func() (AnnualStep, RolloutDecisionReceipt) {
		e, provider, err := newRolloutDecisionEngineWith(m, bootstrapTrainingProvider(), noisyPotentialContinuation(m, 5),
			RolloutDecisionConfig{FuturePolicy: NumericalPolicySource{Kind: "bootstrap_indifference_v1"}, InitialPaths: 2, MaxPaths: 3, Z: 2.5, MaxValueCalls: 1000000}, "ai-race-v11/test\x001\x00fixture\x000", nil)
		if err != nil {
			t.Fatal(err)
		}
		local := o
		local.Provider, local.DecisionRollout = provider, e.hooks()
		step, err := AdvanceSimulationYear(s, m, local)
		if err != nil {
			t.Fatal(err)
		}
		return step, e.snapshot()
	}
	a, ra := run()
	b, rb := run()
	xa, _ := json.Marshal(a.Next)
	xb, _ := json.Marshal(b.Next)
	if string(xa) != string(xb) {
		t.Fatal("rollout-decision year is not reproducible")
	}
	ra.Seconds, rb.Seconds, ra.SecondsPerDecision, rb.SecondsPerDecision = 0, 0, 0, 0
	ra.SecondsPerRolloutPath, rb.SecondsPerRolloutPath, ra.SecondsPerNominalYear, rb.SecondsPerNominalYear = 0, 0, 0, 0
	if !reflect.DeepEqual(ra, rb) || ra.Decisions+ra.TrivialDecisions == 0 || ra.TotalRolloutPaths != ra.CandidatePaths+ra.BaselinePaths || ra.MaxK > 3 || a.ProviderID != ra.ProviderID {
		t.Fatal("rollout receipts are inconsistent", ra.Decisions, ra.TrivialDecisions, ra.TotalRolloutPaths)
	}
	t.Logf("decisions %d trivial %d memo %d paths %d (cand %d base %d) kmax %d by stage %v", ra.Decisions, ra.TrivialDecisions, ra.MemoHits, ra.TotalRolloutPaths, ra.CandidatePaths, ra.BaselinePaths, ra.KmaxDecisions, ra.ByStage)
}

func TestRolloutDecisionPolicyIsOnlyAnEvaluatedPathMode(t *testing.T) {
	m := &SimulationModel{Normalization: FrozenUtilityNormalization(), Parameters: map[string]float64{"H": 6}}
	rollout := NumericalPolicySource{Kind: RolloutDecisionKind, Rollout: &RolloutDecisionConfig{FuturePolicy: NumericalPolicySource{Kind: "bootstrap_indifference_v1"}, InitialPaths: 4, MaxPaths: 16, Z: 2.5, MaxValueCalls: 1000}}
	if _, err := LoadNumericalPolicy(m, rollout); err == nil {
		t.Fatal("rollout mode loaded as an ordinary fitted provider")
	}
	smuggled := NumericalPolicySource{Kind: "bootstrap_indifference_v1", Rollout: rollout.Rollout}
	if _, err := LoadNumericalPolicy(m, smuggled); err == nil {
		t.Fatal("rollout parameters accepted on another policy kind")
	}
	request := evaluatedPathFixture(t)
	for name, mutate := range map[string]func(*NumericalPolicySource){
		"no parameters": func(p *NumericalPolicySource) { p.Rollout = nil },
		"own artifact": func(p *NumericalPolicySource) {
			p.Artifact = FrozenModelFile{Path: "/x", SHA256: strings.Repeat("a", 64)}
		},
		"recursive": func(p *NumericalPolicySource) {
			p.Rollout.FuturePolicy = NumericalPolicySource{Kind: RolloutDecisionKind}
		},
		"small K0":        func(p *NumericalPolicySource) { p.Rollout.InitialPaths = 1 },
		"negative top N":  func(p *NumericalPolicySource) { p.Rollout.TopN = -1 },
		"no z":            func(p *NumericalPolicySource) { p.Rollout.Z = 0 },
		"no work bound":   func(p *NumericalPolicySource) { p.Rollout.MaxValueCalls = 0 },
		"no continuation": func(p *NumericalPolicySource) {},
	} {
		policy := rollout
		config := *rollout.Rollout
		policy.Rollout = &config
		mutate(&policy)
		request.Policy = policy
		result, err := RunEvaluatedPath(request)
		if err == nil || result.Status != "failed" || result.CompletedYears != 0 {
			t.Fatal("invalid rollout decision request accepted:", name)
		}
	}
	// Existing kinds serialize exactly as before: no rollout fields appear.
	plain, _ := json.Marshal(NumericalPolicySource{Kind: "bootstrap_indifference_v1"})
	if string(plain) != `{"Kind":"bootstrap_indifference_v1","Artifact":{"Path":"","SHA256":""}}` {
		t.Fatal("policy source wire format changed for existing kinds", string(plain))
	}
	row, _ := json.Marshal(EvaluatedPathYear{})
	if strings.Contains(string(row), "Rollout") {
		t.Fatal("rollout telemetry leaked into ordinary evaluated years")
	}
}

// Writes tiny in-repo-free fixtures for the runnable example (not a test of
// behaviour): V11_ROLLOUT_FIXTURE_DIR=/dir go test -run WriteRolloutExample
func TestWriteRolloutExampleFixtures(t *testing.T) {
	dir := os.Getenv("V11_ROLLOUT_FIXTURE_DIR")
	if dir == "" {
		t.Skip("set V11_ROLLOUT_FIXTURE_DIR to write example fixtures")
	}
	investment, power, m, _ := capturedTrainingRoots(t)
	m.Parameters["H"] = 6
	_, names, err := PermittedValueFeatures(investment.View, m)
	if err != nil {
		t.Fatal(err)
	}
	continuation := func(policyID string) ValueForestArtifact {
		return ValueForestArtifact{Schema: ValueForestSchema, Scope: "development", FeatureSchema: PermittedFeatureSchema, FeatureNamesSHA256: featureNamesDigest(names),
			Target: "continuation_relative_residual", TrainingSplit: "fit0", TrainingManifestSHA256: strings.Repeat("e", 64), PolicyID: policyID,
			FeatureCount: len(names), BehavioralHorizon: 6, Trees: [][]ValueForestNode{{{Feature: -1, Left: -1, Right: -1, Value: 0, Samples: 1}}}}
	}
	write := func(name string, value any) {
		raw, err := json.Marshal(value)
		if err != nil {
			t.Fatal(err)
		}
		if err = os.WriteFile(filepath.Join(dir, name), raw, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	write("bootstrap-H6.continuation.json", continuation(bootstrapTrainingProvider().ID))
	// A tiny conditional policy (zero gains, constant baseline) and its continuation.
	artifact := conditionalPolicyFixture(t, investment.View, m, investment.Action)
	base, bnames, err := ConditionalBaseFeatures(power.View, m, power.Context)
	if err != nil {
		t.Fatal(err)
	}
	af, anames, err := ConditionalPowerFeatures(power.View, m, power.Action, power.Context)
	if err != nil {
		t.Fatal(err)
	}
	for _, stage := range conditionalStages {
		pair := artifact.Stages[stage]
		pair.Gain.Trees = [][]ValueForestNode{{{Feature: -1, Left: -1, Right: -1, Value: 0, Samples: 20}}}
		if strings.HasPrefix(stage, "power:") {
			pair.Gain.FeatureCount = len(base) + len(af)
			pair.Gain.FeatureNamesSHA256 = featureNamesDigest(append(simulationCopySlice(bnames), anames...))
		}
		artifact.Stages[stage] = pair
	}
	provider, err := NewConditionalValueProvider(m, artifact)
	if err != nil {
		t.Fatal(err)
	}
	write("tiny-conditional-H6.policy.json", artifact)
	write("tiny-conditional-H6.continuation.json", continuation(provider.ID))
}

// Timing harness (not a behaviour test): the first V11_ROLLOUT_TIMING_YEARS
// years of a run-evaluated-path request of kind rollout_decision_v1, through
// the same engine and hooks, with per-year receipts. A complete 60-year path
// is far too long for a check. Example:
func timingProgressHooks(hooks *AnnualDecisionRollout, progress func()) *AnnualDecisionRollout {
	// The actual annual entry sees every option, including the fitted provider.
	// Wrap just the callbacks; do not reconstruct an unrestricted hook set.
	wrapped := *hooks
	wrapped.Investment = func(s TrainingInvestmentSample, c *rolloutDecisionCache) (float64, error) {
		defer progress()
		return hooks.Investment(s, c)
	}
	wrapped.Power = func(s TrainingPowerSample, c *rolloutDecisionCache) (float64, error) {
		defer progress()
		return hooks.Power(s, c)
	}
	return &wrapped
}

func TestTimingProgressHooksPreserveRestrictedSelection(t *testing.T) {
	model := bootstrapTrainingProvider()
	original := &AnnualDecisionRollout{FocalOnly: true, OwnChoicesOnly: true, TopN: 2, Model: model,
		Investment: func(TrainingInvestmentSample, *rolloutDecisionCache) (float64, error) { return 11, nil },
		Power:      func(TrainingPowerSample, *rolloutDecisionCache) (float64, error) { return 12, os.ErrInvalid },
	}
	count := 0
	wrapped := timingProgressHooks(original, func() { count++ })
	if wrapped == original || !wrapped.FocalOnly || !wrapped.OwnChoicesOnly || wrapped.TopN != 2 || wrapped.Model.ID != model.ID || wrapped.Model.Investment == nil || wrapped.Model.Power == nil {
		t.Fatal("timing wrapper lost selection or fitted policy")
	}
	iv, ierr := wrapped.Investment(TrainingInvestmentSample{}, nil)
	pv, perr := wrapped.Power(TrainingPowerSample{}, nil)
	if iv != 11 || ierr != nil || pv != 12 || perr != os.ErrInvalid || count != 2 {
		t.Fatal("timing wrappers changed callback results/progress")
	}
	_, _ = original.Investment(TrainingInvestmentSample{}, nil)
	if count != 2 {
		t.Fatal("timing wrapper changed the original callback")
	}
	if v, e := wrapped.Model.Investment(PlannerObservation{}, InvestmentAction{}, AnnualInvestmentValueContext{}); v != 0 || e != nil {
		t.Fatal("timing wrapper changed fitted policy")
	}
}

// V11_ROLLOUT_TIMING_REQUEST=req.json V11_ROLLOUT_TIMING_YEARS=1 GOMAXPROCS=1 go test -run RolloutDecisionTiming -v -timeout 10h
func TestRolloutDecisionTimingFromRequest(t *testing.T) {
	file := os.Getenv("V11_ROLLOUT_TIMING_REQUEST")
	if file == "" {
		t.Skip("set V11_ROLLOUT_TIMING_REQUEST to a rollout_decision_v1 evaluated-path request")
	}
	years := 1
	if v := os.Getenv("V11_ROLLOUT_TIMING_YEARS"); v != "" {
		if err := json.Unmarshal([]byte(v), &years); err != nil || years < 1 || years > 60 {
			t.Fatal("V11_ROLLOUT_TIMING_YEARS must be 1..60")
		}
	}
	raw, err := os.ReadFile(file)
	if err != nil {
		t.Fatal(err)
	}
	var request EvaluatedPathRequest
	if err = json.Unmarshal(raw, &request); err != nil {
		t.Fatal(err)
	}
	economic, _, err := BindInheritedEconomicSchedules(request.Economic.Model)
	if err != nil {
		t.Fatal(err)
	}
	path, err := strconv.ParseUint(request.PathID, 10, 64)
	if err != nil {
		t.Fatal(err)
	}
	model := SimulationModel{Economy: economic, Parameters: request.Parameters, Normalization: FrozenUtilityNormalization(), WorldID: request.WorldID, Years: 60,
		MechanismMask: request.MechanismMask, OffTrust: request.OffTrust, LeaderPerfect: request.LeaderPerfect, LeaderPerfectCountry: request.LeaderPerfectCountry}
	identity := strings.Join([]string{request.Namespace, request.Seed, request.WorldID, request.PathID}, "\x00")
	e, provider, err := newRolloutDecisionEngine(&model, request.Policy, identity, request.AmendmentFinalists)
	if err != nil {
		t.Fatal(err)
	}
	address := RandomAddress{Namespace: request.Namespace + "/seed/" + request.Seed, World: request.WorldID, Path: path}
	state, err := InitializeSimulation(request.Economic.Initial, request.Widths, request.Policies, &model, address)
	if err != nil {
		t.Fatal(err)
	}
	hooks := e.hooks()
	calls := 0
	progress := func() {
		if calls++; calls%100 == 0 {
			r := e.snapshot()
			t.Logf("  %d decisions, %d rollout paths, %.0f s", r.Decisions, r.TotalRolloutPaths, r.Seconds)
		}
	}
	options := AnnualOptions{Mode: AnnualComponentMode, Address: address, Provider: provider, Audit: request.Audit, DynamicAmendments: true, AmendmentFinalists: request.AmendmentFinalists,
		DecisionRollout: timingProgressHooks(hooks, progress)}
	var before RolloutDecisionReceipt
	for year := 0; year < years; year++ {
		step, err := AdvanceSimulationYear(state, &model, options)
		if err != nil {
			t.Fatal(err)
		}
		state = step.Next
		r := e.snapshot()
		value := 0
		for c := 0; c < 3; c++ {
			value += step.InvestmentDecisions[c].ValueCalls + step.Power[c].ValueCalls
		}
		t.Logf("year %d: planner value calls %d, decisions %d, trivial %d, candidate paths %d, baseline paths %d, Kmax %d, exact %d, %.1f s",
			year, value, r.Decisions-before.Decisions, r.TrivialDecisions-before.TrivialDecisions, r.CandidatePaths-before.CandidatePaths,
			r.BaselinePaths-before.BaselinePaths, r.KmaxDecisions-before.KmaxDecisions, r.ExactDecisions-before.ExactDecisions, r.Seconds-before.Seconds)
		before = r
	}
	r := e.snapshot()
	t.Logf("total: %.3f s per decision, %.4f s per rollout path, %.5f s per rollout year, mean K %.2f", r.SecondsPerDecision, r.SecondsPerRolloutPath, r.SecondsPerNominalYear, r.MeanK)
}

func TestRolloutShortlistRanksFittedCandidatesWithStableTies(t *testing.T) {
	values := map[string]float64{"stay": 1, "b": 3, "a": 3, "unrolled": 2, "ineligible": 100}
	candidates := []DecisionAction{{ID: "unrolled"}, {ID: "b"}, {ID: "stay"}, {ID: "ineligible"}, {ID: "a"}}
	p := DecisionProblem{Players: 1, Player: 0, InformationKey: "fixture", CurrentID: "stay", Candidates: candidates,
		Evaluate: func(_ string, a DecisionAction) ([]float64, error) { return []float64{values[a.ID]}, nil },
		Feasible: func(a DecisionAction, _ []float64) (bool, error) { return a.ID != "ineligible", nil }}
	for n, want := range map[int][]string{1: {"a", "stay"}, 2: {"a", "b", "stay"}} {
		shortlisted, err := rolloutShortlist(p, n)
		if err != nil {
			t.Fatal(err)
		}
		ids := []string{}
		for _, a := range shortlisted {
			ids = append(ids, a.ID)
		}
		if !reflect.DeepEqual(ids, want) {
			t.Fatalf("top%d got %v want %v", n, ids, want)
		}
		actual := p
		actual.Candidates = shortlisted
		calls := 0
		actual.Evaluate = func(_ string, a DecisionAction) ([]float64, error) {
			calls++
			if a.ID == "unrolled" || a.ID == "ineligible" {
				t.Fatal("unselected action evaluated by rollout")
			}
			return []float64{values[a.ID]}, nil
		}
		result, err := Solve(actual)
		if err != nil || result.Action.ID != "a" || calls != len(want) {
			t.Fatalf("top%d result %v calls %d err %v", n, result.Action.ID, calls, err)
		}
	}
	values["stay"] = 3
	shortlist, err := rolloutShortlist(p, 1)
	if err != nil || len(shortlist) != 1 || shortlist[0].ID != "stay" {
		t.Fatal("near tie must keep the incumbent", shortlist, err)
	}
	shortlist, err = rolloutShortlist(p, 0)
	if err != nil || !reflect.DeepEqual(shortlist, candidates) {
		t.Fatal("zero topN changed historical candidates", shortlist, err)
	}
}

func TestRolloutRestrictedReceiptAndPairedSeed(t *testing.T) {
	_, m, _ := rolloutYearFixture(t)
	config := RolloutDecisionConfig{FuturePolicy: NumericalPolicySource{Kind: "bootstrap_indifference_v1"}, InitialPaths: 2, MaxPaths: 3, Z: 2.5, MaxValueCalls: 1000}
	future, cont := bootstrapTrainingProvider(), noisyPotentialContinuation(m, 5)
	legacy, _, err := newRolloutDecisionEngineWith(m, future, cont, config, "fixture", nil)
	if err != nil {
		t.Fatal(err)
	}
	legacyPayload, _ := json.Marshal(struct {
		Schema, FuturePolicyID, Continuation  string
		InitialPaths, MaxPaths, MaxValueCalls int
		Z                                     float64
	}{RolloutDecisionSchema, future.ID, config.Continuation.SHA256, config.InitialPaths, config.MaxPaths, config.MaxValueCalls, config.Z})
	digest := sha256.Sum256(legacyPayload)
	if legacy.receipt.ProviderID != fmt.Sprintf("rollout-decision-v1/%x", digest) {
		t.Fatal("legacy provider identity changed")
	}
	config.FocalOnly, config.OwnChoicesOnly, config.TopN = true, true, 2
	restricted, _, err := newRolloutDecisionEngineWith(m, future, cont, config, "fixture", nil)
	if err != nil {
		t.Fatal(err)
	}
	key := TrainingSampleKey{GlobalYear: 2, Country: 0, Actor: 1, Stage: "autonomy", CandidateID: "fixture"}
	if restricted.receipt.ProviderID == legacy.receipt.ProviderID || restricted.seed(key) != legacy.seed(key) {
		t.Fatal("restricted identity must differ without changing paired stream")
	}
	raw, _ := json.Marshal(restricted.snapshot())
	var receipt map[string]any
	if err = json.Unmarshal(raw, &receipt); err != nil || receipt["focal_only"] != true || receipt["own_choices_only"] != true || receipt["top_n"] != float64(2) {
		t.Fatal("receipt lost restricted options", err)
	}
	raw, _ = json.Marshal(legacy.snapshot())
	receipt = map[string]any{}
	_ = json.Unmarshal(raw, &receipt)
	if receipt["focal_only"] != false || receipt["own_choices_only"] != false || receipt["top_n"] != float64(0) {
		t.Fatal("receipt lost explicit unrestricted options")
	}
}

func TestRestrictedInvestmentHooksOnlyFocalOwnChoices(t *testing.T) {
	s, m, o := rolloutYearFixture(t)
	// Use the existing training-capture floor fixture so the autonomy stage
	// actually presents candidates instead of being skipped at zero rights.
	for c := range s.Countries {
		s.Countries[c].Rule.Rights.Blocker = "opposition_quorum"
		s.Countries[c].Rule.Rights.AMin = .5
		for i := range s.Countries[c].Holders {
			s.Countries[c].Holders[i].Autonomy = .5
		}
	}
	fitted := bootstrapTrainingProvider()
	referenceOptions := o
	referenceOptions.Provider = fitted
	reference, err := AdvanceSimulationYear(s, m, referenceOptions)
	if err != nil {
		t.Fatal(err)
	}
	seen := map[string]int{}
	o.Provider = AnnualValueProvider{ID: "restricted-fixture", Investment: func(PlannerObservation, InvestmentAction, AnnualInvestmentValueContext) (float64, error) {
		return 0, os.ErrInvalid
	}, Power: func(PlannerObservation, PowerMove, PowerValueContext) (float64, error) { return 0, os.ErrInvalid }}
	o.DecisionRollout = &AnnualDecisionRollout{FocalOnly: true, OwnChoicesOnly: true, TopN: 1, Model: fitted,
		Investment: func(sample TrainingInvestmentSample, _ *rolloutDecisionCache) (float64, error) {
			if sample.Key.Country != 0 || sample.Key.Stage == "proposal" && sample.Key.Actor != sample.Prepared.Countries[0].Leader {
				t.Fatal("restricted investment rolled a rival or voter", sample.Key)
			}
			seen[sample.Key.Stage]++
			return fitted.Investment(sample.View, sample.Action, sample.Context)
		}, Power: func(sample TrainingPowerSample, _ *rolloutDecisionCache) (float64, error) {
			if sample.Key.Country != 0 {
				t.Fatal("restricted power rolled a rival", sample.Key)
			}
			return fitted.Power(sample.View, sample.Action, sample.Context)
		}}
	step, err := AdvanceSimulationYear(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	if step.Scientific || seen["rights"] == 0 || seen["autonomy"] == 0 || seen["proposal"] == 0 {
		t.Fatal("restricted focal stages missing", seen)
	}
	// A hook returning precisely the frozen model's scores cannot alter an
	// otherwise identical deterministic indifference path or rival choices.
	a, _ := json.Marshal(reference.Next)
	b, _ := json.Marshal(step.Next)
	if string(a) != string(b) {
		t.Fatal("fitted-equivalent restricted hook changed the actual state")
	}
}

// Compatibility witness captured by running this same synthetic fixture at
// a82390f before the rollout restrictions, with only wall-clock seconds erased.
func TestModelOnlyWireRemainsHistorical(t *testing.T) {
	result, err := RunEvaluatedPath(evaluatedPathFixture(t))
	if err != nil {
		t.Fatal(err)
	}
	result.Seconds = 0
	for i := range result.Years {
		result.Years[i].Seconds = 0
	}
	raw, err := json.Marshal(result)
	if err != nil {
		t.Fatal(err)
	}
	if got := fmt.Sprintf("%x", sha256.Sum256(raw)); got != "71af509a07514c1bc5ce9cf884d3bb4a8b154794196bb9800a8fdd57e848306c" {
		t.Fatal("ordinary model-only wire result changed", got, len(raw))
	}
}
