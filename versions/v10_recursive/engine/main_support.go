package main

import (
	"encoding/json"
	"fmt"
	"io"
	"math"
)

// The optional audit digest covers every stored political and economic state
// after every year, in a fixed tree order. It is not a digest of final means.
func writeStateDigest(dst io.Writer, year int, course uint64, w World, worldState NodeState, roots []*Council, climate []int, alignment []float64, age []int, entrenchment []float64, hit []int, peak []float64) error {
	type councilSnapshot struct {
		ID    uint64
		Level int
		Mass  float64
		State NodeState
	}
	states := []councilSnapshot{}
	var visit func(*Council)
	visit = func(node *Council) {
		states = append(states, councilSnapshot{node.ID, node.Level, node.Mass, node.State})
		for _, child := range node.Children {
			visit(child)
		}
	}
	for _, root := range roots {
		visit(root)
	}
	snapshot := struct {
		Year         int
		Course       uint64
		World        World
		WorldState   NodeState
		Councils     []councilSnapshot
		Climate      []int
		Alignment    []float64
		Age          []int
		Entrenchment []float64
		Hit          []int
		Peak         []float64
	}{year, course, w, worldState, states, climate, alignment, age, entrenchment, hit, peak}
	return json.NewEncoder(dst).Encode(snapshot)
}

func emptyActions(n int) PhysicalActions {
	a := PhysicalActions{Modes: make([]int, n), Accepted: make([]bool, n), Executed: make([]bool, n), Fees: make([]float64, n), Align: make([]float64, n), Skill: make([]float64, n), OverheadRate: make([]float64, n), CompRate: make([]float64, n), PreOverheadRate: make([]float64, n), PreCompRate: make([]float64, n), PreFeeRate: make([]float64, n)}
	for j := 0; j < n; j++ {
		a.Modes[j] = 3
		a.Skill[j] = 1
	}
	return a
}

type residualDecision struct {
	Accept              bool
	Execution, Exposure float64
}

// Weighted probabilities may exceed one by a few floating-point ulps. Only
// this numerical neighbourhood is projected; actual invalid values still fail
// the strict physical input validation with their country/year diagnostics.
func unitMemory(x float64) float64 {
	if x > 1 && x <= 1+1e-12 {
		return 1
	}
	if x < 0 && x >= -1e-12 {
		return 0
	}
	return x
}

func persistentPoliticalMemory(roots []*Council, restAlignment []float64, worldState NodeState, withWorld bool) (alignment, skill []float64) {
	n := len(restAlignment)
	alignment = make([]float64, n)
	skill = make([]float64, n)
	for j := 0; j < n; j++ {
		alignment[j] = restAlignment[j]
		skill[j] = 1
		if j < len(roots) {
			alignment[j] = councilAlignment(roots[j])
			skill[j] = councilSkill(roots[j])
		}
		if withWorld {
			alignment[j] *= worldState.Alignment
			skill[j] *= worldState.Skill
		}
	}
	return
}

// Every observed residual economy and every explicitly declared missing-mass
// microeconomy retains an individual response and persistent state. This is a
// structural closure for unobserved internal politics, not measured behaviour.
// The project_only control removes the adaptive entrenchment penalty; both
// controls use exactly the same project shocks and full world voting rights.
func (ctx *runContext) residualDecisions(path, year int, course uint64, values [][2]PhysicalValues, entrenchment []float64, cfg NodeConfig) []residualDecision {
	benefit, fund := 0., 0.
	for _, v := range values {
		benefit += v[0].BranchPV[0][1]
		fund += v[0].Fund
	}
	benefit /= math.Max(fund, 1e-12)
	decisions := make([]residualDecision, ctx.model.N)
	common := eventNormal(ctx.job.Seed, path, year, stableHash("world-politics"), 80)
	rho := ctx.job.Case.Correlation
	for j := 6; j < ctx.model.N; j++ {
		id := stableHash(ctx.iso[j])
		noise := math.Sqrt(rho)*common + math.Sqrt(1-rho)*eventNormal(ctx.job.Seed, path, year, id, 90)
		exposure := math.Cos((float64(nodeMix(id)%8) - float64(course%8)) * math.Pi / 4)
		entrenched := entrenchment[j]
		if ctx.job.Case.ResidualResponse == "project_only" {
			entrenched = 0
		}
		decisions[j] = residualDecision{
			Accept:    benefit+cfg.Sigma*noise+exposure*.2-entrenched*math.Max(-exposure, 0) > 0,
			Execution: .94 * math.Exp(-cfg.Beta*math.Max(-exposure, 0)*(.1+entrenched)),
			Exposure:  exposure,
		}
	}
	return decisions
}

// Projection is used only for the current conditional world valuation. It
// never mutates the actors. Realization below commits their shared-CRN draws.
func (ctx *runContext) projectedResidualActions(w World, decisions []residualDecision, alignment []float64, cfg NodeConfig) PhysicalActions {
	a := emptyActions(ctx.model.N)
	layers := 1
	if ctx.job.Case.World == "hegemon" && !ctx.job.Case.CostPerStage {
		layers = ctx.job.Case.Depth + 1
	}
	for j := 6; j < ctx.model.N; j++ {
		d := decisions[j]
		a.Accepted[j] = d.Accept
		a.Executed[j] = d.Accept
		a.Align[j] = alignment[j]
		if d.Accept {
			a.Modes[j] = 0
			a.Align[j] = math.Min(1, alignment[j]+cfg.RealignmentSpeed) * d.Execution
		}
		a.OverheadRate[j] = ctx.model.Constants[16] / float64(layers)
		if d.Accept && w.Previous[j] != 0 {
			a.OverheadRate[j] += ctx.model.Constants[2]
		}
	}
	return a
}

func (ctx *runContext) realizeResidualActions(a *PhysicalActions, w World, decisions []residualDecision, alignment, entrenchment []float64, age []int, path, year int, parentEnabled bool, parentAlignment, parentSkill float64, cfg NodeConfig) {
	local := ctx.projectedResidualActions(w, decisions, alignment, cfg)
	for j := 6; j < ctx.model.N; j++ {
		accept := parentEnabled && decisions[j].Accept
		execute := accept && eventUniform(ctx.job.Seed, path, year, stableHash(ctx.iso[j]), 91) < decisions[j].Execution
		if execute {
			alignment[j] = math.Min(1, alignment[j]+cfg.RealignmentSpeed)
		}
		age[j]++
		a.Modes[j] = 3
		if accept {
			a.Modes[j] = 0
		}
		a.Accepted[j] = accept
		a.Executed[j] = execute
		a.Align[j] = alignment[j] * parentAlignment
		a.Skill[j] = parentSkill
		a.OverheadRate[j] = local.OverheadRate[j]
		entrenchment[j] = (1-cfg.Delta)*entrenchment[j] + cfg.Delta*math.Max(-decisions[j].Exposure, 0)
	}
}

// World compensation has one owner. The physical ledger first credits each
// contributor locally; this exact zero-sum settlement removes those temporary
// credits and pays the recipient selected by the full world coalition game.
func settleWorldTransfer(step *Step, choice NodeChoice) (net, total float64, err error) {
	for _, x := range step.PreTransfer {
		total += x
	}
	if total <= 0 {
		return 0, 0, nil
	}
	if !choice.Passed || choice.Mode != 1 || choice.Target < 0 || choice.Target >= len(step.C) {
		return 0, total, fmt.Errorf("world compensation has no valid recipient")
	}
	before := physicalSum(step.C)
	for j, x := range step.PreTransfer {
		step.C[j] -= x
		if step.C[j] < -1e-9 {
			return 0, total, fmt.Errorf("world compensation overdraws country %d", j)
		}
	}
	step.C[choice.Target] += total
	return physicalSum(step.C) - before, total, nil
}

// Charge a common output loss only when every country can pay its own share.
// This guards country-level liquidity even when total world consumption is high.
func worldCostAvailability(step Step) (output, fund, available float64, shares []float64) {
	output = physicalSum(step.GDP)
	fund = physicalSum(step.B0)
	available = 1
	shares = make([]float64, len(step.GDP))
	for j, y := range step.GDP {
		if y > 0 {
			shares[j] = y / output
			available = math.Min(available, step.C[j]/y)
		}
	}
	return
}
