package main

import (
	"encoding/hex"
	"fmt"
	"strings"
)

type PlanningYearOptions struct {
	Provider       AnnualValueProvider
	Audit          bool
	AmendmentRules [3][]Institution
	MaxValueCalls  int
	Rights         *InvestmentAction // forces only the focal incumbent's stage-three proposal
}

type PlanningInvestmentPhase struct {
	Decisions [3]InvestmentAction
	Receipts  [3]InvestmentDecisionReceipt
	Result    InvestmentResult
}

type PlanningYearStep struct {
	Next       SimulationState
	Investment PlanningInvestmentPhase
	Power      [3]PowerReceipt
	RawUtility [3][]float64
	ValueCalls int
}

func planningSimulationAddress(draws PlanningDraws, m *SimulationModel, event string, year int) (RandomAddress, error) {
	if m == nil || m.WorldID == "" || m.Economy.N != 3 || m.Normalization != FrozenUtilityNormalization() ||
		draws.GlobalYear() != year || !strings.HasPrefix(draws.Namespace(), "ai-race-v11/planning/") {
		return RandomAddress{}, fmt.Errorf("planning requires its own addressed draws, a frozen model and matching global year")
	}
	return RandomAddress{World: m.WorldID, Year: year, Namespace: draws.Namespace() + "/" + event + "/" + hex.EncodeToString(draws.base[:])}, nil
}

// AdvancePlanningYear starts from a sampled, prepared year with an exact view
// for the focal decision. It explicitly runs subjective economic conversion
// and actual choice primitives under independent planning events. No state
// is cast to an actual path, and no scientific execution or telemetry receipt
// is created. Continuation values come from the supplied information-only
// provider and its work is bounded by an explicit allowance on this step.
func AdvancePlanningYear(prepared SimulationState, view PlannerObservation, m *SimulationModel, draws PlanningDraws, options PlanningYearOptions) (PlanningYearStep, error) {
	var result PlanningYearStep
	address, err := planningSimulationAddress(draws, m, "annual-transition", prepared.Year)
	if err != nil {
		return result, err
	}
	data, err := simulationObservationData(view)
	if err != nil {
		return result, err
	}
	country, actor := prepared.BeliefObserverCountry, prepared.BeliefObserverActor
	if data.Stage != "rights" || country != data.Country || actor != data.Actor ||
		options.Provider.ID == "" || options.Provider.Investment == nil || options.Provider.Power == nil || options.MaxValueCalls < 1 {
		return result, fmt.Errorf("planning requires a sampled rights-stage state, its focal view and an explicit bounded value provider")
	}
	if options.Rights != nil && prepared.Countries[country].Leader != actor {
		return result, fmt.Errorf("only the incumbent's own rights action can be forced at this stage")
	}
	if err = CheckSimulationBeliefKnownFacts(view, prepared); err != nil {
		return result, err
	}
	if err = econValidate(prepared.Economy, prepared.Year, [3]EconomicAction{}, &m.Economy); err != nil {
		return result, err
	}
	if prepared.Year+1 >= len(m.Economy.Growth) {
		return result, fmt.Errorf("planned year requires the next physical schedule row")
	}
	o := AnnualOptions{Provider: options.Provider, Audit: options.Audit, AmendmentRules: options.AmendmentRules}
	useValueCall := func() error {
		if result.ValueCalls >= options.MaxValueCalls {
			return fmt.Errorf("planning annual value-call budget exhausted")
		}
		result.ValueCalls++
		return nil
	}
	o.Provider.Investment = func(v PlannerObservation, a InvestmentAction, c AnnualInvestmentValueContext) (float64, error) {
		if err := useValueCall(); err != nil {
			return 0, err
		}
		return options.Provider.Investment(v, a, c)
	}
	o.Provider.Power = func(v PlannerObservation, a PowerMove, c PowerValueContext) (float64, error) {
		if err := useValueCall(); err != nil {
			return 0, err
		}
		return options.Provider.Power(v, a, c)
	}
	var investmentHistory [3]countryHistory
	for c, p := range prepared.Countries {
		if prepared.Economy.Stocks[c][EconLE] != 0 {
			return result, fmt.Errorf("planned year is domestic-only in country %d", c)
		}
		h := p.Holders[p.Leader]
		prefix := prepared.history[c].forObserver(h.ID, h.Person).private
		if prefix == nil || prefix.event.Year != prepared.Year || prefix.event.Stage != "signals" {
			prepared.history[c], err = prepared.history[c].withObservations(prepared, c, "signals")
			if err != nil {
				return result, err
			}
		}
	}
	for c := range prepared.Countries {
		funding, err := InvestmentStage1Funding(prepared, c, m)
		if err != nil {
			return result, err
		}
		var forced *InvestmentAction
		if c == country {
			forced = options.Rights
		}
		decision, receipt, history, err := annualInvestmentCountry(prepared, m, o, c, funding, forced)
		result.Investment.Decisions[c], result.Investment.Receipts[c], investmentHistory[c] = decision, receipt, history
		if err != nil {
			return result, err
		}
	}
	inv, err := ExecuteInvestments(prepared, result.Investment.Decisions, m, address)
	if err != nil {
		return result, err
	}
	result.Investment.Result = inv
	base := annualPowerBase(prepared, inv)
	base.history = investmentHistory
	for c := range base.Countries {
		base.history[c], err = base.history[c].withObservations(base, c, "execution")
		if err != nil {
			return result, err
		}
	}
	merged := base
	var purges [3]int
	var cashAfter [3][]float64
	for c := range base.Countries {
		local, receipt, history, err := annualPowerCountry(base, inv, m, o, address, c)
		result.Power[c] = receipt
		if err != nil {
			return result, err
		}
		merged.Countries[c], merged.history[c] = local.Countries[c], history
		cashAfter[c], purges[c] = receipt.CashAfter, receipt.PurgeCount
	}
	merged.Year = prepared.Year + 1
	result.RawUtility, _, err = AnnualPrivateUtility(merged, inv, cashAfter, prepared.Year, m)
	if err != nil {
		return result, err
	}
	result.Next, err = FinalizeSimulationMemories(prepared, merged, inv, m, address, purges)
	return result, err
}
