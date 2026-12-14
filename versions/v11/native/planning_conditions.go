package main

import (
	"fmt"
	"reflect"
)

// A condition is an intervention on the candidate currently being valued.
// It never grants the observer another person's simultaneous private action,
// and it never allows a later decision to rewrite earlier public commitments.
type PlanningInvestmentCondition struct {
	Stage  string
	Actor  int
	Action InvestmentAction
}

func planningInvestmentCondition(s SimulationState, data SimulationDecisionData, options PlanningYearOptions) (*PlanningInvestmentCondition, error) {
	if options.Rights != nil && options.Condition != nil {
		return nil, fmt.Errorf("provide one conditional action, not two")
	}
	condition := options.Condition
	if options.Rights != nil {
		condition = &PlanningInvestmentCondition{Stage: "rights", Actor: data.Actor, Action: *options.Rights}
	}
	if condition == nil {
		if data.Stage != "rights" {
			return nil, fmt.Errorf("a later investment view requires its explicit conditional action")
		}
		return nil, nil
	}
	copy := *condition
	copy.Action = investmentDecisionClone(condition.Action)
	condition = &copy
	p := s.Countries[data.Country]
	if condition.Stage != data.Stage || condition.Actor != data.Actor || condition.Actor < 0 || condition.Actor >= len(p.Holders) {
		return nil, fmt.Errorf("conditional action and observation refer to different stages or actors")
	}
	if condition.Stage == "rights" {
		if p.Leader != condition.Actor {
			return nil, fmt.Errorf("only the incumbent's own rights action can be forced at this stage")
		}
		return condition, nil
	}
	if condition.Stage != "autonomy" && condition.Stage != "proposal" {
		return nil, fmt.Errorf("unsupported conditional investment stage %q", condition.Stage)
	}
	// These are the observer's own authenticated public nodes, not a second
	// source of hidden state or a fresh simulated history after the fact.
	nodes, err := checkedHistoryNodes(data.history.public, s.Year)
	if err != nil {
		return nil, err
	}
	var rights, commitments *InvestmentAction
	for _, node := range nodes {
		if node.event.Year != s.Year {
			continue
		}
		if node.event.Stage == "proposal" {
			return nil, fmt.Errorf("the conditional proposal was already committed")
		}
		if node.event.Stage != "rights" && node.event.Stage != "autonomous_commitments" {
			continue
		}
		var action InvestmentAction
		if err := decodeHistoryPayload(node.event.Payload, &action); err != nil {
			return nil, err
		}
		if node.event.Stage == "rights" {
			if rights != nil {
				return nil, fmt.Errorf("current-year rights were committed more than once")
			}
			rights = &action
		} else {
			if rights == nil || commitments != nil {
				return nil, fmt.Errorf("autonomous commitments have invalid stage order")
			}
			commitments = &action
		}
	}
	if rights == nil || !reflect.DeepEqual(rights.Autonomy, condition.Action.Autonomy) || rights.Transparency != condition.Action.Transparency {
		return nil, fmt.Errorf("conditional action changed earlier publicly committed rights")
	}
	if condition.Stage == "autonomy" {
		if commitments != nil {
			return nil, fmt.Errorf("simultaneous autonomous choices have already been disclosed")
		}
		return condition, nil
	}
	if commitments == nil {
		return nil, fmt.Errorf("proposal view lacks the public autonomous commitments")
	}
	// Sanitization handles unobserved, unfunded private targets consistently
	// with the production information contract. Central fields are new here.
	if len(condition.Action.OwnMove) != len(p.Holders) || len(condition.Action.OwnTargets) != len(p.Holders) ||
		len(condition.Action.OwnFollows) != len(p.Holders) {
		return nil, fmt.Errorf("conditional action has invalid owner dimensions")
	}
	visible := investmentDecisionVisible(condition.Action, p, -1, "proposal")
	if !reflect.DeepEqual(visible.OwnMove, commitments.OwnMove) || !reflect.DeepEqual(visible.OwnTargets, commitments.OwnTargets) ||
		!reflect.DeepEqual(visible.OwnFollows, commitments.OwnFollows) {
		return nil, fmt.Errorf("conditional proposal changed an earlier publicly disclosed autonomous commitment")
	}
	for i, holder := range p.Holders {
		if commitments.OwnMove[i] != 0 {
			continue
		}
		// A public zero-funded row intentionally hides its owner's allegiance.
		// Restore that owner's hypothetical committed choice from this posterior
		// sample, never from the sanitized candidate or the actual trajectory.
		var found bool
		for node := s.history[data.Country].forObserver(holder.ID, holder.Person).private; node != nil && node.event.Year == s.Year; node = node.previous {
			if node.event.Stage != "own_autonomous_commitment" {
				continue
			}
			var own struct {
				Owner, Person uint64
				Move          float64
				Target        [3]float64
				Follows       bool
			}
			if err := decodeHistoryPayload(node.event.Payload, &own); err != nil {
				return nil, err
			}
			if own.Owner != holder.ID || own.Person != holder.Person || !stateFraction(own.Move) || !stateSimplex(own.Target, 1) {
				return nil, fmt.Errorf("sampled private commitment has the wrong identity or support")
			}
			condition.Action.OwnMove[i], condition.Action.OwnTargets[i], condition.Action.OwnFollows[i] = own.Move, own.Target, own.Follows
			found = true
			break
		}
		if !found {
			return nil, fmt.Errorf("posterior sample omitted a hidden autonomous commitment")
		}
	}
	return condition, nil
}

// Proposal values are conditional on adoption; the actual negotiation layer
// separately obtains each person's value and checks its coalition. Requiring
// consent again here would recursively ask for the value being computed.
func (c *investmentDecisionContext) conditionProposal(action InvestmentAction) (InvestmentAction, error) {
	total := 0.
	for _, amount := range action.Compensations {
		total += amount
	}
	if total > c.receipt.CompensationPool+1e-12 {
		return action, fmt.Errorf("conditional proposal exceeds the declared compensation pool")
	}
	id, err := investmentDecisionID(investmentDecisionVisible(action, c.p, -1, "proposal"), c.p)
	if err != nil {
		return action, err
	}
	c.receipt.SelectedActionID = id
	c.record(InvestmentStageDecisionReceipt{Stage: "proposal", ActorID: fmt.Sprint(c.p.Holders[c.p.Leader].ID), SelectedActionID: id, Status: "conditional_disclosed_offer_without_recursive_consent"})
	return action, nil
}
