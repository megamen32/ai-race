package main

import (
	"errors"
	"fmt"
	"reflect"
	"strings"
)

const (
	AnnualComponentMode  = "component"
	AnnualProductionMode = "production"
)

var ErrAnnualScientificNotReady = errors.New("annual production transition requires independently verified posterior, continuation and numerical/domain evidence")

type AnnualInvestmentValueContext struct {
	Actor, Country, GlobalYear int
	Stage, CandidateID         string
	FutureAmendments           bool
}

// These receipts do not make a callback scientifically calibrated. Production
// additionally consults the real native posterior capability, which currently
// refuses uncalibrated prior-reset samples. Component callbacks remain explicit
// development inputs even when they claim all evidence flags are true.
type AnnualProviderEvidence struct {
	PosteriorCalibrated, ContinuationValidated bool
	EvidenceID                                 string
}
type AnnualReadiness struct {
	FiniteDomainCertified, NumericalAuditPassed bool
	EvidenceID                                  string
}
type AnnualValueProvider struct {
	ID       string
	Evidence AnnualProviderEvidence
	// Internal optimization for native read-only estimators constructed here.
	// External/component callbacks keep detached copies and mutation checks.
	immutableViews bool
	proposerScreen bool
	// Each result is this observer's TOTAL private continuation value. The
	// caller must propagate unresolved posterior/value audits as errors rather
	// than hiding a failed fit behind a finite scalar.
	Investment func(PlannerObservation, InvestmentAction, AnnualInvestmentValueContext) (float64, error)
	Power      func(PlannerObservation, PowerMove, PowerValueContext) (float64, error)
}
type AnnualOptions struct {
	Mode               string
	Address            RandomAddress
	Provider           AnnualValueProvider
	Gates              AnnualReadiness
	Audit              bool
	AmendmentRules     [3][]Institution
	DynamicAmendments  bool
	AmendmentFinalists []Institution
	TrainingCapture    *AnnualTrainingCapture
	// Development rollout-decision mode: actual private decisions are valued
	// from the same generative roots as training labels. Nil for every other
	// policy kind, whose provider callbacks are used unchanged.
	DecisionRollout  *AnnualDecisionRollout
	trainingPrepared *SimulationState
	// Explicit current public prior support; nil uses the power module's
	// deterministic public control/ID ranking. No actual future draw is used.
	PublicSupport [3][]float64
	// A calculation permutation only. All countries still use common stage
	// snapshots; changing this order must not create another game timing.
	CountryOrder []int
}
type AnnualStageReceipt struct {
	Number int
	Name   string
}
type AnnualStep struct {
	Mode, ProviderID                                    string
	Scientific                                          bool
	Posterior                                           SimulationPosteriorReceipt
	ProviderEvidence                                    AnnualProviderEvidence
	Readiness                                           AnnualReadiness
	Address                                             RandomAddress
	CalculationOrder                                    []int
	CompletedStage                                      int
	FailedStage                                         string
	FailedCountry                                       int
	Stages                                              []AnnualStageReceipt
	Funding                                             [3]InvestmentFunding
	FundingCompleted, DecisionCompleted, PowerCompleted [3]bool
	Prepared                                            SimulationState
	InvestmentActions                                   [3]InvestmentAction
	InvestmentDecisions                                 [3]InvestmentDecisionReceipt
	Investment                                          InvestmentResult
	InvestmentCompleted                                 bool
	MacroTransitions                                    int
	Power                                               [3]PowerReceipt
	CashAfter                                           [3][]float64
	RawUtility, Utility                                 [3][]float64
	UtilityOwnerIDs, UtilityPersons                     [3][]uint64
	UtilityCompleted                                    bool
	// Passive endpoint observations. These never feed a decision callback or
	// change shares. Flags distinguish an observed endpoint from a failed phase.
	ControlBefore, ControlAfter           [3]ControlSnapshot
	ControlBeforeReady, ControlAfterReady bool
	Next                                  SimulationState
	NextReady                             bool
}

func annualOrder(order []int) ([]int, error) {
	if len(order) == 0 {
		return []int{0, 1, 2}, nil
	}
	if len(order) != 3 {
		return nil, fmt.Errorf("annual calculation order must contain all three countries")
	}
	var seen [3]bool
	for _, c := range order {
		if c < 0 || c >= 3 || seen[c] {
			return nil, fmt.Errorf("annual calculation order is not a country permutation")
		}
		seen[c] = true
	}
	return simulationCopySlice(order), nil
}

func annualValidate(s SimulationState, m *SimulationModel, o AnnualOptions) error {
	if err := validateTrainingCapture(o); err != nil {
		return err
	}
	if err := validateDecisionRollout(o); err != nil {
		return err
	}
	if o.Mode != AnnualComponentMode && o.Mode != AnnualProductionMode {
		return fmt.Errorf("explicit component or production annual mode required")
	}
	if m == nil || m.Economy.N != 3 || m.WorldID == "" || m.Normalization != FrozenUtilityNormalization() || s.Year < 0 {
		return fmt.Errorf("annual transition requires a frozen three-country model and common numeraire")
	}
	if o.Address.Namespace == "" || o.Address.World != m.WorldID || strings.Contains("/"+o.Address.Namespace+"/", "/planning/") {
		return fmt.Errorf("actual annual transition requires its own addressed actual-event namespace and matching world")
	}
	if s.BeliefObserverCountry != -1 || s.BeliefObserverActor != -1 {
		return fmt.Errorf("actual annual adapter cannot consume a subjective planning state")
	}
	if o.Provider.ID == "" || o.Provider.Investment == nil || o.Provider.Power == nil {
		return fmt.Errorf("annual transition requires an explicit named investment and power value provider")
	}
	if _, err := annualOrder(o.CountryOrder); err != nil {
		return err
	}
	if _, err := EconomicScheduleAt(&m.Economy, s.Year); err != nil {
		return fmt.Errorf("annual current schedule: %w", err)
	}
	if _, err := economicGrowthAt(&m.Economy, s.Year+1); err != nil {
		return fmt.Errorf("annual next schedule: %w", err)
	}
	for c, p := range s.Countries {
		if s.Economy.Stocks[c][EconLE] != 0 {
			return fmt.Errorf("actual annual transition is domestic-only in country %d", c)
		}
		if err := p.ValidateAgainstPhysical([3]float64{s.Economy.Stocks[c][EconK], s.Economy.Stocks[c][EconH], s.Economy.Stocks[c][EconE]}); err != nil {
			return err
		}
		if len(o.PublicSupport[c]) != 0 && len(o.PublicSupport[c]) != len(p.Holders) {
			return fmt.Errorf("public support dimensions differ in country %d", c)
		}
		for _, v := range o.PublicSupport[c] {
			if !stateFraction(v) {
				return fmt.Errorf("public support must be an explicitly supplied current probability")
			}
		}
		for _, rule := range o.AmendmentRules[c] {
			if err := rule.Validate(); err != nil {
				return fmt.Errorf("invalid amendment candidate in country %d: %w", c, err)
			}
		}
	}
	if o.Mode == AnnualProductionMode {
		// This check cannot be bypassed by a fixture's self-declared evidence.
		if !SimulationPosteriorStatus().PosteriorCalibrated {
			return ErrSimulationPosteriorUncalibrated
		}
		if !o.Gates.FiniteDomainCertified || !o.Gates.NumericalAuditPassed || o.Gates.EvidenceID == "" || !o.Provider.Evidence.PosteriorCalibrated || !o.Provider.Evidence.ContinuationValidated || o.Provider.Evidence.EvidenceID == "" {
			return ErrAnnualScientificNotReady
		}
		for c := 0; c < 3; c++ {
			if len(o.AmendmentRules[c]) == 0 {
				return fmt.Errorf("%w: missing dynamic amendment candidates in country %d", ErrAnnualScientificNotReady, c)
			}
		}
	}
	return nil
}

// Power caches permitted views while considering several actions. Detach all
// slice-backed public/report fields before every external callback so a callback
// cannot corrupt a later candidate's cached observation through an alias.
func annualDetachedObservation(view PlannerObservation) (PlannerObservation, error) {
	data, err := simulationObservationData(view)
	if err != nil {
		return PlannerObservation{}, err
	}
	return annualCloneVerifiedObservation(view, data), nil
}

// Only use with a view that this adapter has already validated and retained
// privately. Public callbacks receive detached arrays and cannot mutate it.
func annualCloneVerifiedObservation(view PlannerObservation, data SimulationDecisionData) PlannerObservation {
	data.Reports = simulationCopySlice(data.Reports)
	for c := range data.Countries {
		p := &data.Countries[c]
		p.Holders = simulationCopySlice(p.Holders)
		p.AutonomousExperimentAvailable = simulationCopySlice(p.AutonomousExperimentAvailable)
		p.AutonomousExperimentPersons = simulationCopySlice(p.AutonomousExperimentPersons)
		p.AutonomousExperimentFollowers = simulationCopySlice(p.AutonomousExperimentFollowers)
	}
	view.Data = data
	return view
}

func annualInvestmentValue(s *SimulationState, country int, provider AnnualValueProvider, capture *AnnualTrainingCapture) func(int, string, InvestmentAction) (float64, error) {
	known := annualInvestmentKnownValue(s, country, provider, capture, nil, nil)
	return func(actor int, stage string, candidate InvestmentAction) (float64, error) {
		if stage != "rights" && stage != "autonomy" && stage != "proposal" {
			return 0, fmt.Errorf("unknown annual investment stage %s", stage)
		}
		visible := investmentDecisionVisible(candidate, s.Countries[country], actor, stage)
		id, err := investmentDecisionID(visible, s.Countries[country])
		if err != nil {
			return 0, err
		}
		return known(actor, stage, visible, id)
	}
}

// Only the native decision adapter may supply this already sanitized action and
// its canonical identity. The same observer projection and callback isolation
// apply as in the standalone boundary above.
func annualInvestmentKnownValue(s *SimulationState, country int, provider AnnualValueProvider, capture *AnnualTrainingCapture, rollout *AnnualDecisionRollout, cache *rolloutDecisionCache) func(int, string, InvestmentAction, string) (float64, error) {
	type key struct {
		Actor                  int
		Stage, Public, Private string
	}
	views := map[key]PlannerObservation{}
	return func(actor int, stage string, visible InvestmentAction, id string) (float64, error) {
		if stage != "rights" && stage != "autonomy" && stage != "proposal" {
			return 0, fmt.Errorf("unknown annual investment stage %s", stage)
		}
		holder := s.Countries[country].Holders[actor]
		prefix := s.history[country].forObserver(holder.ID, holder.Person).prefix()
		k := key{actor, stage, prefix.Public, prefix.Private}
		view, cached := views[k]
		if !cached {
			var err error
			view, err = ProjectSimulation(*s, country, actor, stage)
			if err != nil {
				return 0, err
			}
			views[k] = view
		}
		if !provider.immutableViews {
			view = annualCloneVerifiedObservation(view, view.Data.(SimulationDecisionData))
		}
		context := AnnualInvestmentValueContext{Actor: actor, Country: country, GlobalYear: s.Year, Stage: stage, CandidateID: id, FutureAmendments: true}
		if err := captureTrainingInvestment(*s, view, visible, context, capture); err != nil {
			return 0, err
		}
		var value float64
		var err error
		if rollout != nil {
			var sample TrainingInvestmentSample
			sample, err = trainingInvestmentSample(*s, view, visible, context)
			if err == nil {
				value, err = rollout.Investment(sample, cache)
			}
		} else {
			value, err = provider.Investment(view, investmentDecisionClone(visible), context)
		}
		if err != nil {
			return 0, err
		}
		if !gameFinite(value) {
			return 0, fmt.Errorf("nonfinite annual private investment value")
		}
		return value, nil
	}
}

func annualPowerValue(provider AnnualValueProvider) func(PlannerObservation, PowerMove, PowerValueContext) (float64, error) {
	verified := map[string]PlannerObservation{}
	return func(view PlannerObservation, candidate PowerMove, context PowerValueContext) (float64, error) {
		data, typed := view.Data.(SimulationDecisionData)
		old, cached := verified[view.InformationKey]
		if !typed || !cached || view.GlobalYear != old.GlobalYear || (!provider.immutableViews && !reflect.DeepEqual(view.Data, old.Data)) {
			var err error
			data, err = simulationObservationData(view)
			if err != nil {
				return 0, err
			}
			if provider.immutableViews {
				verified[view.InformationKey] = view
			} else {
				verified[view.InformationKey] = annualCloneVerifiedObservation(view, data)
			}
		}
		if data.Country != context.Country || data.Actor != context.Actor || data.Stage != "power" || view.GlobalYear != context.GlobalYear || !context.FutureAmendments {
			return 0, fmt.Errorf("power continuation observer/stage contract mismatch")
		}
		if !provider.immutableViews {
			view = annualCloneVerifiedObservation(view, data)
		}
		candidate.Members = simulationCopySlice(candidate.Members)
		candidate.Baseline = nil
		candidate.Proposed = nil
		value, err := provider.Power(view, candidate, context)
		if err != nil {
			return 0, err
		}
		if !gameFinite(value) {
			return 0, fmt.Errorf("nonfinite annual private power value")
		}
		return value, nil
	}
}

func annualPowerBase(prepared SimulationState, inv InvestmentResult) SimulationState {
	base := inv.Next.Clone()
	// The physical executor advances its stock snapshot to t+1. Political
	// decisions, actual political draws and this year's cash utility still
	// occur in t. Only the returned completed annual state is labelled t+1.
	base.Year = prepared.Year
	// Stage7 retains the stage2 advice/report packet and the prior completed
	// experiment. Current own LastReturn/LastInvested and the public physical
	// state come from execution. No new noise or learning is introduced here.
	base.ComparisonAvailable = prepared.ComparisonAvailable
	for c := 0; c < 3; c++ {
		base.Reports[c] = make([][]float64, len(prepared.Reports[c]))
		for i, row := range prepared.Reports[c] {
			base.Reports[c][i] = simulationCopySlice(row)
		}
		base.ObservedAdvantage[c] = simulationCopySlice(prepared.ObservedAdvantage[c])
		base.PreparedObserverPersons[c] = simulationCopySlice(prepared.PreparedObserverPersons[c])
		base.LastAutonomousReturns[c] = simulationCopySlice(prepared.LastAutonomousReturns[c])
		base.LastAutonomousInvested[c] = simulationCopySlice(prepared.LastAutonomousInvested[c])
		if prepared.ExtendedAutonomousInvested[c] != nil {
			if base.ExtendedAutonomousInvested == nil {
				base.ExtendedAutonomousInvested = map[int][]Extended{}
			}
			base.ExtendedAutonomousInvested[c] = simulationCopySlice(prepared.ExtendedAutonomousInvested[c])
		}
		base.LastAutonomousPersons[c] = simulationCopySlice(prepared.LastAutonomousPersons[c])
		base.LastAutonomousFollowers[c] = simulationCopySlice(prepared.LastAutonomousFollowers[c])
	}
	return base
}

func annualInvestmentCountry(prepared SimulationState, m *SimulationModel, o AnnualOptions, country int, funding InvestmentFunding, forcedRights *InvestmentAction) (InvestmentAction, InvestmentDecisionReceipt, countryHistory, error) {
	var condition *PlanningInvestmentCondition
	if forcedRights != nil {
		condition = &PlanningInvestmentCondition{Stage: "rights", Actor: prepared.Countries[country].Leader, Action: *forcedRights}
	}
	return annualConditionalInvestmentCountry(prepared, m, o, country, funding, condition)
}

func annualConditionalInvestmentCountry(prepared SimulationState, m *SimulationModel, o AnnualOptions, country int, funding InvestmentFunding, condition *PlanningInvestmentCondition) (InvestmentAction, InvestmentDecisionReceipt, countryHistory, error) {
	if r := o.DecisionRollout; r != nil && r.FocalOnly && country != 0 {
		o.Provider, o.DecisionRollout = r.Model, nil
	}
	local := prepared
	// Rollout roots are copies of this local state; a commit changes it, so
	// shared baseline rollouts never outlive the stage that produced them.
	var cache *rolloutDecisionCache
	if o.DecisionRollout != nil {
		cache = newRolloutDecisionCache()
	}
	options := InvestmentDecisionOptions{
		Country: country, knownValue: annualInvestmentKnownValue(&local, country, o.Provider, o.TrainingCapture, o.DecisionRollout, cache), Audit: o.Audit,
		AvailableConsumption: funding.AvailableConsumption, FundingProvided: true, condition: condition,
		commit: func(stage string, action InvestmentAction) error {
			var err error
			local.history[country], err = local.history[country].withInvestment(local, country, stage, action)
			cache.reset()
			return err
		},
	}
	if r := o.DecisionRollout; r != nil && (r.TopN > 0 || r.OwnChoicesOnly) {
		options.modelKnownValue = annualInvestmentKnownValue(&local, country, r.Model, nil, nil, nil)
		options.rolloutTopN, options.rolloutOwnOnly = r.TopN, r.OwnChoicesOnly
	}
	action, receipt, err := ChooseInvestments(prepared, m, options)
	return action, receipt, local.history[country], err
}

func annualPowerCountry(base SimulationState, inv InvestmentResult, m *SimulationModel, o AnnualOptions, address RandomAddress, country int) (SimulationState, PowerReceipt, countryHistory, error) {
	return annualConditionalPowerCountry(base, inv, m, o, address, country, nil, nil)
}

func annualConditionalPowerCountry(base SimulationState, inv InvestmentResult, m *SimulationModel, o AnnualOptions, address RandomAddress, country int, condition *planningPowerCondition, cash []float64) (SimulationState, PowerReceipt, countryHistory, error) {
	if r := o.DecisionRollout; r != nil && r.FocalOnly && country != 0 {
		o.Provider, o.DecisionRollout = r.Model, nil
	}
	history := base.history[country]
	options := PowerPhaseOptions{Country: country, Rules: simulationCopySlice(o.AmendmentRules[country]), PublicSupport: simulationCopySlice(o.PublicSupport[country]), AvailableCash: simulationCopySlice(inv.Countries[country].Cash), ProjectBudget: inv.Physical.B0[country], Audit: o.Audit, DrawNamespace: address.Namespace,
		Project: func(state SimulationState, c, a int) (PlannerObservation, error) {
			state.history[c] = history
			return ProjectSimulation(state, c, a, "power")
		},
		Value: annualPowerValue(o.Provider),
		commit: func(stage string, receipt PowerReceipt) error {
			var err error
			history, err = history.withPower(base.Year, stage, receipt)
			return err
		},
		Draw: func(event string, person uint64, index uint64) float64 {
			draw := address
			draw.Country = country
			draw.Actor = person
			draw.Event = event
			draw.Index = index
			return AddressedUniform(draw)
		},
	}
	if cash != nil {
		options.AvailableCash = simulationCopySlice(cash)
	}
	options.proposerScreen = o.Provider.proposerScreen
	if o.DecisionRollout != nil {
		if r := o.DecisionRollout; r.TopN > 0 || r.OwnChoicesOnly {
			options.Value = annualPowerValue(r.Model)
			options.rolloutTopN, options.rolloutOwnOnly = r.TopN, r.OwnChoicesOnly
		}
		if o.trainingPrepared == nil {
			return base, PowerReceipt{}, history, fmt.Errorf("rollout decision omitted the prepared annual state")
		}
		options.rolloutValue = func(current SimulationState, cash []float64, view PlannerObservation, action PowerMove, context PowerValueContext, cache *rolloutDecisionCache) (float64, error) {
			current.history[country] = history
			sample, err := trainingPowerSample(*o.trainingPrepared, current, inv, cash, view, action, context)
			if err != nil {
				return 0, err
			}
			return o.DecisionRollout.Power(sample, cache)
		}
	}
	if o.TrainingCapture != nil {
		if o.trainingPrepared == nil {
			return base, PowerReceipt{}, history, fmt.Errorf("training capture omitted the prepared annual state")
		}
		options.trainingCapture = func(current SimulationState, cash []float64, view PlannerObservation, action PowerMove, context PowerValueContext) error {
			current.history[country] = history
			return captureTrainingPower(*o.trainingPrepared, current, inv, cash, view, action, context, o.TrainingCapture)
		}
	}
	advance := RunPowerPhase
	if condition != nil {
		advance = func(s SimulationState, model *SimulationModel, options PowerPhaseOptions) (SimulationState, PowerReceipt, error) {
			return RunPlanningPowerRemainder(s, condition.Action, condition.Stage, model, options)
		}
	}
	local, receipt, err := advance(base, m, options)
	if err != nil {
		return local, receipt, history, err
	}
	// A country phase cannot mutate another country or physical/private
	// global arrays. Reject a future implementation regression explicitly.
	expected := base
	expected.Countries[country] = local.Countries[country]
	if !reflect.DeepEqual(local, expected) {
		return local, receipt, history, fmt.Errorf("country power phase modified state outside its local political domain")
	}
	return local, receipt, history, nil
}

// AdvanceSimulationYear composes one ACTUAL annual transition. It does not
// implement a posterior, infer an equilibrium from fixture values, or replace
// continuation audits. Providers receive only detached permitted observations
// and disclosed candidate actions; Go cannot sandbox a deliberately captured
// external pointer. Candidate evaluation must use independent planning streams.
//
// On error the returned AnnualStep preserves every completed stage, especially
// the single real investment/fiscal observation. NextReady remains false until
// all countries' power decisions, utility and stage8 memories complete. A caller
// may record the failed path's fiscal observation, never fabricate its outcome.
func AdvanceSimulationYear(s SimulationState, m *SimulationModel, o AnnualOptions) (AnnualStep, error) {
	result := AnnualStep{Mode: o.Mode, ProviderID: o.Provider.ID, ProviderEvidence: o.Provider.Evidence, Readiness: o.Gates, Posterior: SimulationPosteriorStatus(), FailedCountry: -1}
	fail := func(stage string, country int, err error) (AnnualStep, error) {
		result.FailedStage = stage
		result.FailedCountry = country
		return result, fmt.Errorf("annual %s country%d: %w", stage, country, err)
	}
	resolved, resolveErr := annualResolveAmendments(s, m, o)
	if resolveErr != nil {
		return fail("amendment_catalog", -1, resolveErr)
	}
	o = resolved
	if err := annualValidate(s, m, o); err != nil {
		return fail("validation", -1, err)
	}
	// The report ends at60; the game and its continuation do not. Observation
	// limits must never become a new terminal payoff or truncate a transition.
	if s.Year <= 60 {
		controlBefore, err := ControlSnapshotFromState(s)
		if err != nil {
			return fail("control_observation_before", -1, err)
		}
		result.ControlBefore, result.ControlBeforeReady = controlBefore, true
	}
	order, _ := annualOrder(o.CountryOrder)
	result.CalculationOrder = simulationCopySlice(order)
	address := o.Address
	address.World = m.WorldID
	address.Year = s.Year
	address.Country = 0
	address.Actor = 0
	address.Event = ""
	address.Index = 0
	result.Address = address
	complete := func(number int, name string) {
		result.CompletedStage = number
		result.Stages = append(result.Stages, AnnualStageReceipt{Number: number, Name: name})
	}
	for _, c := range order {
		funding, err := InvestmentStage1Funding(s, c, m)
		if err != nil {
			return fail("funding", c, err)
		}
		result.Funding[c] = funding
		result.FundingCompleted[c] = true
	}
	complete(1, "funding")
	prepared, err := PrepareSimulationYear(s, m, address)
	if err != nil {
		return fail("prepare", -1, err)
	}
	for c := range prepared.Countries {
		prepared.history[c], err = prepared.history[c].withObservations(prepared, c, "signals")
		if err != nil {
			return fail("signal_history", c, err)
		}
	}
	result.Prepared = prepared
	if o.TrainingCapture != nil || o.DecisionRollout != nil {
		o.trainingPrepared = &prepared
	}
	complete(2, "signals")
	var investmentHistory [3]countryHistory
	for _, country := range order {
		action, receipt, history, err := annualInvestmentCountry(prepared, m, o, country, result.Funding[country], nil)
		result.InvestmentDecisions[country] = receipt
		if err != nil {
			return fail("investment_decisions", country, err)
		}
		investmentHistory[country] = history
		result.InvestmentActions[country] = investmentDecisionClone(action)
		result.DecisionCompleted[country] = true
	}
	complete(3, "rights")
	complete(4, "autonomous_investment")
	complete(5, "coalition_proposals")
	inv, err := ExecuteInvestments(prepared, result.InvestmentActions, m, address)
	if err != nil {
		return fail("execution", -1, err)
	}
	result.Investment = inv
	result.InvestmentCompleted = true
	result.MacroTransitions = 1
	complete(6, "execution")
	base := annualPowerBase(prepared, inv)
	base.history = investmentHistory
	for c := range base.Countries {
		base.history[c], err = base.history[c].withObservations(base, c, "execution")
		if err != nil {
			return fail("execution_history", c, err)
		}
	}
	merged := base.Clone()
	var purges [3]int
	for c := 0; c < 3; c++ {
		result.CashAfter[c] = simulationCopySlice(inv.Countries[c].Cash)
	}
	for _, index := range order {
		country := index
		local, receipt, history, err := annualPowerCountry(base, inv, m, o, address, country)
		result.Power[country] = receipt
		if err != nil {
			return fail("power", country, err)
		}
		merged.Countries[country] = local.Countries[country].Clone()
		merged.history[country] = history
		result.CashAfter[country] = simulationCopySlice(receipt.CashAfter)
		result.PowerCompleted[country] = true
		purges[country] = receipt.PurgeCount
	}
	complete(7, "power")
	merged.Year = prepared.Year + 1
	raw, normalized, err := AnnualPrivateUtility(merged, inv, result.CashAfter, prepared.Year, m)
	if err != nil {
		return fail("utility", -1, err)
	}
	result.RawUtility = raw
	result.Utility = normalized
	result.UtilityCompleted = true
	for c, p := range inv.Next.Countries {
		result.UtilityOwnerIDs[c] = make([]uint64, len(p.Holders))
		result.UtilityPersons[c] = make([]uint64, len(p.Holders))
		for i, h := range p.Holders {
			result.UtilityOwnerIDs[c][i] = h.ID
			result.UtilityPersons[c][i] = h.Person
		}
	}
	next, err := FinalizeSimulationMemories(prepared, merged, inv, m, address, purges)
	if err != nil {
		return fail("memories", -1, err)
	}
	if next.Year != prepared.Year+1 {
		return fail("memories", -1, fmt.Errorf("annual finalization changed the global year twice"))
	}
	if next.Year <= 60 {
		controlAfter, err := ControlSnapshotFromState(next)
		if err != nil {
			return fail("control_observation_after", -1, err)
		}
		result.ControlAfter, result.ControlAfterReady = controlAfter, true
	}
	result.Next = next
	result.NextReady = true
	result.Scientific = o.Mode == AnnualProductionMode
	complete(8, "memories")
	return result, nil
}
