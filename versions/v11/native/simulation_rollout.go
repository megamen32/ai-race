package main

import (
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
	"strconv"
)

type SimulationRolloutOptions struct {
	Country, Actor int
	Stage          string // defaults to rights; applies only to the initial decision
	Posterior      func(PlannerObservation, PlanningDraws, *SimulationModel) (SimulationState, error)
	Year           PlanningYearOptions
}

// A rollout values one person. Their successor in the same ownership row
// becomes a separate decision maker and does not inherit the original utility.
type sampledSimulationRollout struct {
	prepared   SimulationState
	identity   observerIdentity
	departed   bool
	globalYear int
	stage      string
}

type departedSimulationObserver struct {
	Country int
	Owner   uint64
	Person  uint64
}

// NewSimulationRolloutModel connects the planner to sampled economic and
// political transitions through one focal investment-stage information set.
// This constructor does not validate its caller's posterior or continuation.
func NewSimulationRolloutModel(m *SimulationModel, options SimulationRolloutOptions) (RolloutModel, error) {
	out := RolloutModel{}
	if options.Stage == "" {
		options.Stage = "rights"
	}
	if m == nil || options.Posterior == nil || options.Country < 0 || options.Country > 2 || options.Actor < 0 || options.Actor > 20 ||
		(options.Stage != "rights" && options.Stage != "autonomy" && options.Stage != "proposal") {
		return out, fmt.Errorf("simulation rollout needs a model, observer and explicit posterior")
	}
	if err := gameDiscount(m.Param("discount")); err != nil {
		return out, err
	}
	out.Players, out.Discount = 1, m.Param("discount")
	out.Project = func(state any, player int) (PlannerObservation, error) {
		s, ok := state.(SimulationState)
		if !ok || player != 0 {
			return PlannerObservation{}, fmt.Errorf("simulation rollout projection requires its single focal observer")
		}
		return ProjectSimulation(s, options.Country, options.Actor, options.Stage)
	}
	out.SampleBelief = func(v PlannerObservation, draws PlanningDraws) (any, error) {
		data, err := simulationObservationData(v)
		if err != nil {
			return nil, err
		}
		if data.Country != options.Country || data.Actor != options.Actor || data.Stage != options.Stage {
			return nil, fmt.Errorf("simulation rollout posterior has a different focal information set")
		}
		s, err := options.Posterior(v, draws, m)
		if err != nil {
			return nil, err
		}
		if s.BeliefObserverCountry != options.Country || s.BeliefObserverActor != options.Actor {
			return nil, fmt.Errorf("simulation rollout requires a subjective posterior sample")
		}
		if err = CheckSimulationBeliefKnownFacts(v, s); err != nil {
			return nil, err
		}
		return sampledSimulationRollout{prepared: s, identity: observerIdentity{Owner: data.Own.ID, Person: data.Own.Person}, globalYear: v.GlobalYear, stage: options.Stage}, nil
	}
	out.Observe = func(state any, player int) (PlannerObservation, error) {
		s, ok := state.(sampledSimulationRollout)
		if !ok || player != 0 {
			return PlannerObservation{}, fmt.Errorf("observation requires the sampled focal trajectory")
		}
		if s.departed {
			data := departedSimulationObserver{Country: options.Country, Owner: s.identity.Owner, Person: s.identity.Person}
			digest := plannerDigest("ai-race-v11/departed-observer/1", strconv.Itoa(data.Country), strconv.FormatUint(data.Owner, 10),
				strconv.FormatUint(data.Person, 10), strconv.Itoa(s.globalYear))
			return PlannerObservation{GlobalYear: s.globalYear, Data: data, InformationKey: hex.EncodeToString(digest[:])}, nil
		}
		return ProjectSimulation(s.prepared, options.Country, options.Actor, s.stage)
	}
	out.Features = simulationValueFeatures
	out.Step = func(state any, first *DecisionAction, ctx PlannerPolicyContext, draws PlanningDraws) (PlannerTransition, error) {
		s, ok := state.(sampledSimulationRollout)
		var transition PlannerTransition
		if !ok || ctx.Player != 0 || !ctx.InPlanningRollout || !ctx.FutureAmendments || ctx.Observation.GlobalYear != s.globalYear {
			return transition, fmt.Errorf("invalid focal simulation rollout state and context")
		}
		if s.departed {
			s.globalYear++
			return PlannerTransition{NextState: s, CashEquivalentUtility: []float64{0}, PolicyID: "departed"}, nil
		}
		year := options.Year
		year.Rights = nil
		year.Condition = nil
		year.Audit = ctx.AnnualCandidateCap == 512
		if first != nil {
			action, ok := first.Data.(InvestmentAction)
			if !ok {
				return transition, fmt.Errorf("an investment-stage rollout requires an investment action")
			}
			year.Condition = &PlanningInvestmentCondition{Stage: s.stage, Actor: options.Actor, Action: action}
		}
		step, err := AdvancePlanningYear(s.prepared, ctx.Observation, m, draws, year)
		if err != nil {
			return transition, err
		}
		transition, err = simulationPolicyDiagnostics(step, options.Country, options.Actor)
		if err != nil {
			return transition, err
		}
		s.globalYear++
		s.stage = "rights"
		next := step.Next.Countries[options.Country].Holders[options.Actor]
		if next.ID != s.identity.Owner {
			return transition, fmt.Errorf("planning transition changed the immutable ownership identity")
		}
		s.departed = next.Person != s.identity.Person
		if !s.departed {
			// Prepare the next year's information once, with a different
			// addressed channel. The macro path itself has already advanced.
			address, err := planningSimulationAddress(draws, m, "next-year-signals", s.globalYear-1)
			if err != nil {
				return transition, err
			}
			s.prepared, err = PreparePlanningObservation(step.Next, m, address)
			if err != nil {
				return transition, err
			}
		} else {
			s.prepared = SimulationState{}
		}
		transition.NextState = s
		return transition, nil
	}
	return out, nil
}

func simulationPolicyDiagnostics(step PlanningYearStep, country, actor int) (PlannerTransition, error) {
	out := PlannerTransition{CashEquivalentUtility: []float64{step.RawUtility[country][actor]}}
	chosen := make([]string, 0, 6)
	for _, receipt := range step.Investment.Receipts {
		out.UnresolvedPolicy = out.UnresolvedPolicy || receipt.CandidateCapHit || receipt.IterationCapHit || receipt.CycleDetected
		out.MaxPolicyIterations = maxPlannerInt(out.MaxPolicyIterations, receipt.MaxResponseIterations)
		chosen = append(chosen, receipt.SelectedActionID)
	}
	for i, receipt := range step.Power {
		out.UnresolvedPolicy = out.UnresolvedPolicy || receipt.CandidateLimitHit
		// The phase receipt stores raw private utility vectors. Sign only
		// the disclosed policy outcome, with stable move and person identities.
		moves := make([]string, 0, len(receipt.Moves))
		for _, move := range receipt.Moves {
			moves = append(moves, PowerMoveID(move))
		}
		raw, err := json.Marshal(struct {
			Country  int
			Moves    []string
			Leader   uint64
			Replaced []PowerHeadReplacement
		}{i, moves, receipt.NewLeaderPerson, receipt.ReplacedHeads})
		if err != nil {
			return out, err
		}
		chosen = append(chosen, string(raw))
	}
	key := plannerDigest(chosen...)
	out.PolicyID = hex.EncodeToString(key[:])
	return out, nil
}

func maxPlannerInt(a, b int) int {
	if a > b {
		return a
	}
	return b
}

const simulationContinuationFeatures = 65

// simulationValueFeatures is a development feature map for continuation
// fitting. It uses only permitted facts and keeps the global clock and the
// approved common money scale in every branch.
func simulationValueFeatures(view PlannerObservation) ([]float64, error) {
	if _, ok := view.Data.(departedSimulationObserver); ok {
		return make([]float64, simulationContinuationFeatures), nil
	}
	data, err := simulationObservationData(view)
	if err != nil {
		return nil, err
	}
	p := data.Countries[data.Country]
	h := p.Holders[data.Actor]
	x := make([]float64, 0, simulationContinuationFeatures)
	x = append(x, 1, float64(view.GlobalYear)/60, h.Control, h.Autonomy, data.Own.Trust, data.Own.Competence,
		data.Own.BaseCompetence, data.Own.Loyalty, math.Log1p(p.Fear), float64(p.Tenure)/20, p.Transparency,
		p.Rule.Rights.QA, p.Rule.Power.S, p.Rule.Power.R, p.Rule.Rights.AMin, p.Rule.Rights.OMin, float64(p.EmergencyRemaining),
		simulationFeatureFlag(p.EmergencyCaptured), simulationFeatureFlag(data.ComparisonAvailable), data.OwnSignal,
		data.OwnAutonomousReturn, simulationFeatureFlag(data.OwnPreviousFollowed), simulationFeatureFlag(data.OwnCurrentFollows))
	money := FrozenUtilityNormalization()
	detrend := math.Exp(-money.LogGrowth*float64(view.GlobalYear)) / money.InitialScale
	for c, stocks := range data.Economy.Stocks {
		for _, value := range stocks {
			x = append(x, math.Log1p(value))
		}
		x = append(x, math.Log1p(data.Countries[c].LastGDP*detrend), math.Log1p(data.Economy.DomesticArrears[c]*detrend))
	}
	for d, funding := range data.Own.ProgramFunding {
		x = append(x, math.Log1p(data.Own.Exposure[d]*detrend), math.Log1p(data.Own.OwnInvestment[d]*detrend), funding, h.Allocation[d], data.Own.OwnTarget[d])
	}
	if len(x) != simulationContinuationFeatures {
		return nil, fmt.Errorf("inconsistent continuation feature dimension")
	}
	return x, nil
}

func simulationFeatureFlag(value bool) float64 {
	if value {
		return 1
	}
	return 0
}
