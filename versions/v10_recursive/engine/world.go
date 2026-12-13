package main

import (
	"fmt"
	"math"
)

// WorldPlanningEnvironment supplies one frozen predecision national world.
// Alignment and Competence are NATIONAL memory, before the world multiplier.
// Roots/Envs correspond to the first K physical countries (the six explicit
// countries in the main experiment). Remaining countries require explicit
// caller-supplied conditional projected actions; no collective residual is made.
type WorldPlanningEnvironment struct {
	Year         int
	ParentLayers int
	Config       NodeConfig
	Input        NodeInput // caller-owned common observations, triggers and public agenda
	Roots        []*Council
	Envs         []TreeEnvironment
	Alignment    []float64
	Competence   []float64
	BaseActions  PhysicalActions
	// This hook allows each residual economy to react to the same parent terms
	// and the charged national values, without modifying persistent states.
	BaseActionsForPlan func(mode int, grant bool, chargedCountryValues [][2]PhysicalValues) (PhysicalActions, error)
	ExactLocalValues   bool
	// Optional specialized nonlinear node oracle. The delivery multiplier
	// additionally receives parentAlignment, which must scale every rival's
	// current delivery as well. A fresh context is used for every parent plan.
	NodeValues func(terms ParentFiscalTerms, country int, node *Council, grant bool, delivery, parentAlignment float64) (PhysicalValues, error)
}

type WorldConditionalPlan struct {
	Mode                int                    `json:"mode"`
	Grant               bool                   `json:"grant"`
	Terms               ParentFiscalTerms      `json:"parent_terms"`
	NextAlignment       float64                `json:"parent_next_alignment"`
	EffectiveCompetence []float64              `json:"effective_competence"`
	Envs                []TreeEnvironment      `json:"-"`
	Responses           []*CouncilResponse     `json:"-"`
	CountryValues       [][2]PhysicalValues    `json:"-"`
	ProjectedActions    PhysicalActions        `json:"-"`
	Values              PhysicalValues         `json:"-"`
	RefundAudits        []ParentValuationAudit `json:"parent_refund_audits"`
	MaxRefundDeviation  float64                `json:"max_parent_refund_deviation"`
}

type WorldPlanningResult struct {
	Input              NodeInput
	Choice             NodeChoice
	Selected           *WorldConditionalPlan
	Plans              [2][3]*WorldConditionalPlan
	MaxRefundDeviation float64
}

func councilMayGrant(n *Council, env TreeEnvironment) bool {
	if NodeCanGrant(n.State, n.Rule, NodeInput{NearThreshold: env.Near, Behind: env.Behind}) {
		return true
	}
	for _, c := range n.Children {
		if councilMayGrant(c, env) {
			return true
		}
	}
	return false
}

// Local costs are paid on acceptance, including technical failure. A child
// can incur its local cost only after all ancestors execute. This projection
// preserves those gate probabilities; it does not multiply already gated
// unconditional averages or replace any mutable political state by a mean.
func projectedCouncilCosts(n *Council, r *CouncilResponse, parentProbability float64) (overhead, compensation, fee float64) {
	if !r.Choice.Passed || parentProbability <= 0 {
		return 0, 0, 0
	}
	overhead = parentProbability * r.Overhead
	compensation = parentProbability * r.Transfer
	fee = parentProbability * r.GrantFee
	childProbability := parentProbability * r.Choice.Execution
	for i, child := range n.Children {
		o, c, f := projectedCouncilCosts(child, r.Children[i], childProbability)
		overhead += o
		compensation += c
		fee += f
	}
	return
}

func worldProjectedActions(m *PhysicalModel, w World, base PhysicalActions, roots []*Council, responses []*CouncilResponse, nationalSkill []float64, parentAlignment, parentSkill float64) (PhysicalActions, error) {
	n := m.N
	k := len(roots)
	if k < n && (len(base.Modes) != n || len(base.Accepted) != n || len(base.Executed) != n || len(base.Align) != n) {
		return PhysicalActions{}, fmt.Errorf("every residual economy needs an explicit conditional projected action")
	}
	a := physicalActionsClone(base)
	if a.Modes == nil {
		a.Modes = make([]int, n)
		for i := range a.Modes {
			a.Modes[i] = 3
		}
	}
	if a.Accepted == nil {
		a.Accepted = make([]bool, n)
	}
	if a.Executed == nil {
		a.Executed = make([]bool, n)
	}
	var err error
	a.Align, err = physicalVector(a.Align, n, 0)
	if err != nil {
		return a, err
	}
	a.Skill, err = physicalVector(a.Skill, n, 1)
	if err != nil {
		return a, err
	}
	a.Fees, err = physicalVector(a.Fees, n, 0)
	if err != nil {
		return a, err
	}
	a.OverheadRate, err = physicalVector(a.OverheadRate, n, -1)
	if err != nil {
		return a, err
	}
	a.CompRate, err = physicalVector(a.CompRate, n, -1)
	if err != nil {
		return a, err
	}
	a.PreFeeRate = make([]float64, n)
	a.PreOverheadRate = make([]float64, n)
	a.PreCompRate = make([]float64, n)
	if len(a.Modes) != n || len(a.Accepted) != n || len(a.Executed) != n {
		return a, fmt.Errorf("projected world dimensions differ")
	}
	for j, root := range roots {
		r := responses[j]
		a.Modes[j] = 3
		a.Accepted[j] = r.Choice.Passed
		a.Executed[j] = r.Choice.Passed && r.Expected > 0
		if r.Choice.Passed {
			a.Modes[j] = r.Choice.Mode
		}
		a.Align[j] = r.Expected
		a.OverheadRate[j], a.CompRate[j], a.Fees[j] = projectedCouncilCosts(root, r, 1)
		if r.Choice.Passed && r.Choice.Mode != w.Previous[j] {
			a.OverheadRate[j] += m.Constants[2]
		}
		a.Skill[j] = nationalSkill[j]
	}
	for j := 0; j < n; j++ {
		a.Align[j] *= parentAlignment
		a.Skill[j] *= parentSkill
	}
	return a, nil
}

// PrepareWorldPlan enumerates parent mode x grant BEFORE querying the children.
// Each candidate has its own senior fiscal terms, country valuations, fresh
// conditional caches and child responses. JointValues then uses one simultaneous
// physical market, with actual national money claims in the world voting game.
// Only the returned Selected responses may be committed after the world gate.
// If the world pauses, Choice.Mode=3 and Selected=nil; all children are denied.
//
// Projected delivery/cost means are an explicit valuation approximation. Actual
// execution remains the correlated, pathwise realization of full stored states.
func PrepareWorldPlan(m *PhysicalModel, w World, state NodeState, rule Rule, env WorldPlanningEnvironment) (WorldPlanningResult, error) {
	var result WorldPlanningResult
	if len(state.Control) != m.N || len(env.Roots) != len(env.Envs) || len(env.Roots) > m.N || env.ParentLayers < 1 {
		return result, fmt.Errorf("invalid conditional world dimensions")
	}
	if err := state.Validate(); err != nil {
		return result, err
	}
	if err := m.check(w, env.Year, m.Horizon); err != nil {
		return result, err
	}
	align, err := physicalVector(env.Alignment, m.N, 1)
	if err != nil {
		return result, err
	}
	nationalSkill, err := physicalVector(env.Competence, m.N, 1)
	if err != nil {
		return result, err
	}
	effectiveSkill := make([]float64, m.N)
	for j := range effectiveSkill {
		effectiveSkill[j] = nationalSkill[j] * state.Skill
	}
	nextAlignment := math.Min(1, state.Alignment+env.Config.RealignmentSpeed)
	frozenWorld := w.Clone()
	input := env.Input
	input.Year = env.Year
	input.Values = [2]NodeValuation{}
	input.ActorCash = [2][3][2][]float64{}
	input.ActorTransferRefund = [2][3][2][]float64{}
	grants := 1
	if NodeCanGrant(state, rule, input) {
		grants = 2
	}
	for grantIndex := 0; grantIndex < grants; grantIndex++ {
		for mode := 0; mode < 3; mode++ {
			if mode == 1 && !env.Config.CompensationEnabled {
				continue
			}
			grant := grantIndex == 1
			terms, e := parentFiscalTerms(m, mode, grant, env.ParentLayers)
			if e != nil {
				return result, e
			}
			plan := &WorldConditionalPlan{Mode: mode, Grant: grant, Terms: terms, NextAlignment: nextAlignment, EffectiveCompetence: append([]float64(nil), effectiveSkill...), Envs: append([]TreeEnvironment(nil), env.Envs...), Responses: make([]*CouncilResponse, len(env.Roots)), CountryValues: make([][2]PhysicalValues, len(env.Roots)), RefundAudits: make([]ParentValuationAudit, len(env.Roots))}
			for j, root := range env.Roots {
				country := j
				countryEnv := plan.Envs[j]
				countryEnv.Year = env.Year
				countryEnv.DeliveredValues = nil
				countryEnv.DeliveredNodeValues = nil
				mergeAudit := func(a ParentValuationAudit) {
					if a.Fund > 0 {
						plan.RefundAudits[country].Fund = a.Fund
					}
					plan.RefundAudits[country].BaselineParentRefund = a.BaselineParentRefund
					plan.RefundAudits[country].MaxRefundDeviation = math.Max(plan.RefundAudits[country].MaxRefundDeviation, a.MaxRefundDeviation)
					plan.MaxRefundDeviation = math.Max(plan.MaxRefundDeviation, a.MaxRefundDeviation)
				}
				v, a, e := m.valuesUnderParentContext(frozenWorld, env.Year, j, align, effectiveSkill, false, mode, grant, env.ParentLayers, 1, nextAlignment)
				if e != nil {
					return result, e
				}
				mergeAudit(a)
				countryEnv.Values[0] = v
				countryEnv.Values[1] = v
				if councilMayGrant(root, countryEnv) {
					v, a, e = m.valuesUnderParentContext(frozenWorld, env.Year, j, align, effectiveSkill, true, mode, grant, env.ParentLayers, 1, nextAlignment)
					if e != nil {
						return result, e
					}
					mergeAudit(a)
					countryEnv.Values[1] = v
				}
				countryEnv.Fund = v.Fund
				var callbackErr error
				if env.ExactLocalValues || env.NodeValues != nil {
					countryEnv.DeliveredNodeValues = func(node *Council, ownGrant bool, delivery float64) PhysicalValues {
						if callbackErr != nil {
							return PhysicalValues{}
						}
						if env.NodeValues != nil {
							out, e := env.NodeValues(terms, country, node, ownGrant, delivery, nextAlignment)
							if e != nil {
								callbackErr = e
							}
							return out
						}
						localAlign := append([]float64(nil), align...)
						localAlign[country] = node.State.Alignment
						localSkill := append([]float64(nil), effectiveSkill...)
						localSkill[country] = node.State.Skill * state.Skill
						out, a, e := m.valuesUnderParentContext(frozenWorld, env.Year, country, localAlign, localSkill, ownGrant, terms.Mode, terms.Grant, env.ParentLayers, delivery, nextAlignment)
						if e != nil {
							callbackErr = e
						}
						mergeAudit(a)
						return out
					}
				}
				plan.Envs[j] = countryEnv
				plan.CountryValues[j] = countryEnv.Values
				plan.Responses[j] = PrepareCouncilResponse(root, countryEnv)
				if callbackErr != nil {
					return result, callbackErr
				}
			}
			base := env.BaseActions
			if env.BaseActionsForPlan != nil {
				base, e = env.BaseActionsForPlan(mode, grant, plan.CountryValues)
				if e != nil {
					return result, e
				}
			}
			plan.ProjectedActions, e = worldProjectedActions(m, frozenWorld, base, env.Roots, plan.Responses, nationalSkill, nextAlignment, state.Skill)
			if e != nil {
				return result, e
			}
			plan.Values, e = m.JointValues(frozenWorld, env.Year, plan.ProjectedActions, align, effectiveSkill, mode, grant, env.ParentLayers)
			if e != nil {
				return result, e
			}
			input.Fund = plan.Values.Fund
			input.Values[grantIndex].BranchPV[mode] = plan.Values.BranchPV[mode]
			input.Values[grantIndex].Transfer[mode] = plan.Values.Transfer[mode]
			input.Values[grantIndex].Productive[mode] = plan.Values.Productive[mode]
			input.ActorCash[grantIndex][mode] = plan.Values.ActorBranchPV[mode]
			input.ActorTransferRefund[grantIndex][mode] = plan.Values.ActorTransferRefund[mode]
			result.Plans[grantIndex][mode] = plan
			result.MaxRefundDeviation = math.Max(result.MaxRefundDeviation, plan.MaxRefundDeviation)
		}
	}
	result.Input = input
	result.Choice = ChooseNode(state, rule, input, env.Config)
	if result.Choice.Passed {
		g := 0
		if result.Choice.Grant {
			g = 1
		}
		result.Selected = result.Plans[g][result.Choice.Mode]
		if result.Selected == nil {
			return result, fmt.Errorf("selected world action has no conditional child plan")
		}
	}
	return result, nil
}
