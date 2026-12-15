package main

import (
	"fmt"
	"math"
	"strconv"
)

const ConditionalFeatureSchema = "ai-race-v11/conditional-action-features/1"

var conditionalStages = []string{"rights", "autonomy", "proposal", "power:emergency_expiry", "power:election", "power:amendment", "power:ordinary"}

func conditionalStageKnown(stage string) bool {
	for _, s := range conditionalStages {
		if s == stage {
			return true
		}
	}
	return false
}

// The baseline changes only the currently valued move. Earlier public
// commitments and the observer's disclosed information remain untouched.
func ConditionalInvestmentBaseline(view PlannerObservation, action InvestmentAction) (InvestmentAction, error) {
	data, err := simulationObservationData(view)
	if err != nil {
		return InvestmentAction{}, err
	}
	return conditionalInvestmentBaseline(data, action)
}
func conditionalInvestmentBaseline(data SimulationDecisionData, action InvestmentAction) (InvestmentAction, error) {
	p := data.Countries[data.Country]
	n := len(p.Holders)
	if len(action.Autonomy) != n || len(action.OwnMove) != n || len(action.OwnTargets) != n || len(action.OwnFollows) != n || len(action.Compensations) != n {
		return InvestmentAction{}, fmt.Errorf("conditional baseline has invalid owner dimensions")
	}
	a := investmentDecisionClone(action)
	switch data.Stage {
	case "rights":
		for i, h := range p.Holders {
			a.Autonomy[i] = h.Autonomy
		}
		a.Transparency = p.Transparency
	case "autonomy":
		a.OwnMove[data.Actor] = 0
	case "proposal":
		a.CentralMove = 0
		a.CentralTarget = p.Oracle
		a.CentralApproved = true
		a.RenewPrograms = false
		for i := range a.Compensations {
			a.Compensations[i] = 0
		}
	default:
		return InvestmentAction{}, fmt.Errorf("investment baseline at an unsupported stage")
	}
	return a, nil
}

func ConditionalPowerBaseline(view PlannerObservation, action PowerMove, context PowerValueContext) (PowerMove, PowerValueContext, error) {
	data, err := simulationObservationData(view)
	if err != nil {
		return PowerMove{}, context, err
	}
	return conditionalPowerBaseline(data, view.GlobalYear, action, context)
}
func conditionalPowerBaseline(data SimulationDecisionData, year int, action PowerMove, context PowerValueContext) (PowerMove, PowerValueContext, error) {
	if data.Stage != "power" || context.Actor != data.Actor || context.Country != data.Country || context.GlobalYear != year {
		return PowerMove{}, context, fmt.Errorf("power baseline changed its observer")
	}
	leader := data.Countries[data.Country].Leader
	baseline := PowerMove{Kind: "retain", Proposer: action.Proposer}
	switch context.AgendaStage {
	case "emergency_expiry":
		baseline = PowerMove{Kind: "emergency_return", Proposer: leader}
	case "election":
		baseline = PowerMove{Kind: "election", Proposer: leader, Target: leader}
	case "amendment", "ordinary":
	default:
		return PowerMove{}, context, fmt.Errorf("unknown political baseline agenda")
	}
	context.OwnCashCost = 0
	context.CandidateID = PowerMoveID(baseline)
	return baseline, context, nil
}

// Cash already paid at the current political agenda is known to this owner.
// The candidate-specific quoted cost belongs to action features instead.
func ConditionalBaseFeatures(view PlannerObservation, m *SimulationModel, context PowerValueContext) ([]float64, []string, error) {
	return conditionalBaseFeatures(view, m, context, false)
}

func conditionalBaseFeatures(view PlannerObservation, m *SimulationModel, context PowerValueContext, skipNames bool) ([]float64, []string, error) {
	features, names, err := permittedValueFeaturesMode(view, m, true, skipNames)
	if err != nil {
		return nil, nil, err
	}
	data := view.Data.(SimulationDecisionData)
	b := permittedFeatureBuilder{values: features, names: names, skipNames: skipNames}
	stage := data.Stage
	if stage == "power" {
		if context.Actor != data.Actor || context.Country != data.Country || context.GlobalYear != view.GlobalYear || !context.FutureAmendments || context.OwnAvailableCash < 0 || context.ProjectBudget < 0 || !gameFinite(context.OwnAvailableCash) || !gameFinite(context.ProjectBudget) {
			return nil, nil, fmt.Errorf("conditional political information is incomplete")
		}
		stage = "power:" + context.AgendaStage
	}
	if !conditionalStageKnown(stage) {
		return nil, nil, fmt.Errorf("unknown conditional decision stage")
	}
	for _, s := range conditionalStages {
		b.flagParts(stage == s, "condition/stage_", s)
	}
	cash, budget := 0., 0.
	if data.Stage == "power" {
		cash, err = MoneyFlowUtility(context.OwnAvailableCash, view.GlobalYear, m.Normalization)
		if err != nil {
			return nil, nil, err
		}
		budget, err = MoneyFlowUtility(context.ProjectBudget, view.GlobalYear, m.Normalization)
		if err != nil {
			return nil, nil, err
		}
	}
	b.log("condition/own_available_cash", cash)
	b.log("condition/project_budget", budget)
	return b.values, b.names, nil
}

func ConditionalInvestmentFeatures(view PlannerObservation, m *SimulationModel, a InvestmentAction) ([]float64, []string, error) {
	data, err := simulationObservationData(view)
	if err != nil {
		return nil, nil, err
	}
	return conditionalInvestmentFeatures(data, view.GlobalYear, m, a)
}
func conditionalInvestmentFeatures(data SimulationDecisionData, year int, m *SimulationModel, a InvestmentAction) ([]float64, []string, error) {
	values, err := conditionalInvestmentValues(data, year, m, a)
	if err != nil {
		return nil, nil, err
	}
	return values, simulationCopySlice(conditionalInvestmentNames), nil
}

// Every action has the same padded, versioned columns. Names are constructed
// once; the hot private-value path only constructs the changing numeric vector.
var conditionalInvestmentNames = func() []string {
	names := []string{"action/transparency", "action/central_move", "action/approved", "action/renew"}
	for d := 0; d < 3; d++ {
		names = append(names, "action/central_target"+strconv.Itoa(d))
	}
	for i := 0; i < 21; i++ {
		prefix := "action/holder" + strconv.Itoa(i) + "/"
		for _, suffix := range []string{"exists", "autonomy", "move", "follows", "target0", "target1", "target2", "payment"} {
			names = append(names, prefix+suffix)
		}
	}
	return append(names, "action/own_net_transfer")
}()

func conditionalInvestmentValues(data SimulationDecisionData, year int, m *SimulationModel, a InvestmentAction) ([]float64, error) {
	if m == nil || m.Normalization != FrozenUtilityNormalization() {
		return nil, fmt.Errorf("conditional features require the common numeraire")
	}
	n := len(data.Countries[data.Country].Holders)
	if data.Stage == "power" || !conditionalStageKnown(data.Stage) || len(a.Autonomy) != n || len(a.OwnMove) != n || len(a.OwnTargets) != n || len(a.OwnFollows) != n || len(a.Compensations) != n {
		return nil, fmt.Errorf("invalid disclosed investment dimensions or stage")
	}
	values := make([]float64, 0, len(conditionalInvestmentNames))
	values = append(values, a.Transparency, a.CentralMove, simulationFeatureFlag(a.CentralApproved), simulationFeatureFlag(a.RenewPrograms))
	values = append(values, a.CentralTarget[:]...)
	total, own := 0., 0.
	for i := 0; i < 21; i++ {
		exists := i < n
		values = append(values, simulationFeatureFlag(exists))
		autonomy, move, payment := 0., 0., 0.
		target := [3]float64{}
		follows := false
		if exists {
			autonomy, move, payment, target, follows = a.Autonomy[i], a.OwnMove[i], a.Compensations[i], a.OwnTargets[i], a.OwnFollows[i]
			if !stateFraction(autonomy) || !stateFraction(move) || payment < 0 || !gameFinite(payment) || !stateSimplex(target, 1) {
				return nil, fmt.Errorf("invalid disclosed investment payload")
			}
			total += payment
			if i == data.Actor {
				own = payment
			}
		}
		values = append(values, autonomy, move, simulationFeatureFlag(follows))
		values = append(values, target[:]...)
		value, e := MoneyFlowUtility(payment, year, m.Normalization)
		if e != nil {
			return nil, e
		}
		values = append(values, signedFeatureLog(value))
	}
	net := own - data.Countries[data.Country].Holders[data.Actor].Control*total
	amount, e := MoneyFlowUtility(net, year, m.Normalization)
	if e != nil {
		return nil, e
	}
	values = append(values, signedFeatureLog(amount))
	for _, v := range values {
		if !gameFinite(v) {
			return nil, fmt.Errorf("nonfinite investment action features")
		}
	}
	return values, nil
}

func ConditionalPowerFeatures(view PlannerObservation, m *SimulationModel, a PowerMove, context PowerValueContext) ([]float64, []string, error) {
	data, err := simulationObservationData(view)
	if err != nil {
		return nil, nil, err
	}
	return conditionalPowerFeatures(data, view.GlobalYear, m, a, context)
}
func conditionalPowerFeatures(data SimulationDecisionData, year int, m *SimulationModel, a PowerMove, context PowerValueContext) ([]float64, []string, error) {
	values, err := conditionalPowerValues(data, year, m, a, context)
	if err != nil {
		return nil, nil, err
	}
	return values, simulationCopySlice(conditionalPowerNames), nil
}

var conditionalPowerKinds = []string{"retain", "amend", "election", "recall", "coup", "purge", "emergency_grant", "emergency_return", "emergency_capture"}

var conditionalPowerNames = func() []string {
	b := permittedFeatureBuilder{}
	for _, kind := range conditionalPowerKinds {
		b.flag("action/kind_"+kind, false)
	}
	for _, name := range []string{"proposer", "target", "own_target", "own_proposer", "own_cash_cost"} {
		b.add("action/"+name, 0)
	}
	b.rule("action/new_rule/", Institution{})
	for i := 0; i < 21; i++ {
		b.flag("action/member"+strconv.Itoa(i), false)
	}
	return b.names
}()

func conditionalPowerValues(data SimulationDecisionData, year int, m *SimulationModel, a PowerMove, context PowerValueContext) ([]float64, error) {
	if m == nil || m.Normalization != FrozenUtilityNormalization() {
		return nil, fmt.Errorf("conditional features require the common numeraire")
	}
	n := len(data.Countries[data.Country].Holders)
	known := false
	values := make([]float64, 0, len(conditionalPowerNames))
	for _, kind := range conditionalPowerKinds {
		values = append(values, simulationFeatureFlag(a.Kind == kind))
		known = known || a.Kind == kind
	}
	if data.Stage != "power" || !known || a.Proposer < 0 || a.Proposer >= n || a.Target < 0 || a.Target >= n || (len(a.Members) != 0 && len(a.Members) != n) || !gameFinite(context.OwnCashCost) || context.OwnCashCost < 0 {
		return nil, fmt.Errorf("invalid disclosed political action")
	}
	proposer := a.Proposer
	if a.Kind == "retain" || a.Kind == "amend" || a.Kind == "recall" {
		proposer = -1
	}
	values = append(values, float64(proposer), float64(a.Target), simulationFeatureFlag(a.Target == data.Actor), simulationFeatureFlag(proposer == data.Actor))
	cost, e := MoneyFlowUtility(context.OwnCashCost, year, m.Normalization)
	if e != nil {
		return nil, e
	}
	values = append(values, signedFeatureLog(cost))
	rule := data.Countries[data.Country].Rule
	if a.Kind == "amend" {
		if e := a.NewRule.Validate(); e != nil {
			return nil, e
		}
		rule = a.NewRule
	}
	values = append(values, rule.Power.S, rule.Power.R, float64(rule.Power.Te),
		simulationFeatureFlag(rule.Power.Selector == "all_holders"), simulationFeatureFlag(rule.Power.Purge),
		rule.Power.Se, float64(rule.Power.Tau), rule.Rights.AMin, rule.Rights.OMin, float64(rule.Rights.Ts),
		rule.Rights.QA, simulationFeatureFlag(rule.Rights.Blocker == "opposition_quorum"))
	for i := 0; i < 21; i++ {
		values = append(values, simulationFeatureFlag(i < len(a.Members) && a.Members[i]))
	}
	for _, v := range values {
		if math.IsNaN(v) || math.IsInf(v, 0) {
			return nil, fmt.Errorf("nonfinite political action features")
		}
	}
	return values, nil
}
