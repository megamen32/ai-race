package main

import (
	"fmt"
	"reflect"
)

// PlanningPowerStart is a sampled within-year ledger, with prior investment
// already executed. It is never an actor's observation or a provider input.
// A posterior or independent generative training controller owns this bundle.
type PlanningPowerStart struct {
	Prepared   SimulationState
	Current    SimulationState
	Investment InvestmentResult
	Cash       [3][]float64
}

func AdvancePlanningPowerYear(start PlanningPowerStart, view PlannerObservation, action PowerMove, context PowerValueContext, m *SimulationModel, draws PlanningDraws, options PlanningYearOptions) (PlanningYearStep, error) {
	var result PlanningYearStep
	s := start.Current
	address, err := planningSimulationAddress(draws, m, "power-remainder", s.Year)
	if err != nil {
		return result, err
	}
	data, err := simulationObservationData(view)
	if err != nil {
		return result, err
	}
	country, actor := s.BeliefObserverCountry, s.BeliefObserverActor
	if data.Stage != "power" || data.Country != country || data.Actor != actor || context.Stage != "power" ||
		context.Country != country || context.Actor != actor || context.GlobalYear != s.Year || !context.FutureAmendments ||
		options.Provider.ID == "" || options.Provider.Investment == nil || options.Provider.Power == nil || options.MaxValueCalls < 1 ||
		options.Rights != nil || options.Condition != nil {
		return result, fmt.Errorf("conditional power year requires its focal information, current agenda and an explicit bounded provider")
	}
	if _, err = powerAgendaIndex(context.AgendaStage); err != nil || context.AgendaStage == "" {
		return result, fmt.Errorf("conditional power year has no current agenda stage")
	}
	if err = CheckSimulationBeliefKnownFacts(view, s); err != nil {
		return result, err
	}
	if start.Prepared.Year != s.Year || start.Investment.Next.Year != s.Year+1 || !reflect.DeepEqual(s.Economy, start.Investment.Next.Economy) {
		return result, fmt.Errorf("power continuation changed already executed physical stocks or the annual clock")
	}
	for c, p := range s.Countries {
		if len(start.Cash[c]) != len(p.Holders) {
			return result, fmt.Errorf("power sample omitted current owner balances")
		}
		for _, v := range start.Cash[c] {
			if !gameFinite(v) || v < 0 {
				return result, fmt.Errorf("power sample has an invalid funded balance")
			}
		}
	}
	if context.OwnAvailableCash != start.Cash[country][actor] || context.ProjectBudget != start.Investment.Physical.B0[country] ||
		(context.CandidateID != "" && context.CandidateID != PowerMoveID(action)) {
		return result, fmt.Errorf("power sample changed the focal actor's known funding or disclosed action")
	}
	costs, _, err := powerCosts(s.Countries[country], action, m, PowerPhaseOptions{ProjectBudget: context.ProjectBudget})
	if err != nil {
		return result, err
	}
	if context.OwnCashCost != costs[actor] {
		return result, fmt.Errorf("conditional power cost differs from the observer's quoted cost")
	}
	o := AnnualOptions{Provider: options.Provider, Audit: options.Audit, AmendmentRules: options.AmendmentRules, DynamicAmendments: options.DynamicAmendments, AmendmentFinalists: options.AmendmentFinalists}
	o, err = annualResolveAmendments(s, m, o)
	if err != nil {
		return result, err
	}
	o.Provider.Power = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if result.ValueCalls >= options.MaxValueCalls {
			return 0, fmt.Errorf("planning annual value-call budget exhausted")
		}
		result.ValueCalls++
		return options.Provider.Power(v, a, c)
	}
	merged := s.Clone()
	var purges [3]int
	var cashAfter [3][]float64
	for c := range s.Countries {
		var condition *planningPowerCondition
		if c == country {
			condition = &planningPowerCondition{Action: action, Stage: context.AgendaStage}
		}
		local, receipt, history, cause := annualConditionalPowerCountry(s, start.Investment, m, o, address, c, condition, start.Cash[c])
		result.Power[c] = receipt
		if cause != nil {
			return result, cause
		}
		merged.Countries[c], merged.history[c] = local.Countries[c], history
		cashAfter[c], purges[c] = receipt.CashAfter, receipt.PurgeCount
	}
	result.Investment.Result = start.Investment
	merged.Year = s.Year + 1
	result.RawUtility, _, err = AnnualPrivateUtility(merged, start.Investment, cashAfter, s.Year, m)
	if err != nil {
		return result, err
	}
	result.Next, err = FinalizeSimulationMemories(start.Prepared, merged, start.Investment, m, address, purges)
	return result, err
}
