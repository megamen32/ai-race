package main

/*
#cgo CXXFLAGS: -O3 -std=c++17
#cgo LDFLAGS: -lstdc++ -lm
#include "physics.h"
*/
import "C"

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"runtime"
	"unsafe"
)

const MaxEconomicActors = 256
const ReferenceWorldGDP = 111669.432109121 // USD billion; fixed across nominal/PPP resource scenarios.
const (
	StockK = iota
	StockH
	StockE
	StockD
	StockF
	StockLD
	StockLE
)

// World owns all physical stocks and implementation-mode memory.
type World struct {
	Stocks   [][7]float64
	Previous []int
}

func (w World) Clone() World {
	return World{append([][7]float64(nil), w.Stocks...), append([]int(nil), w.Previous...)}
}

type PhysicalReference struct {
	Config struct {
		Discount        float64 `json:"discount"`
		Supply0         float64 `json:"supply0"`
		SupplyGrowth    float64 `json:"supply_growth"`
		BaseGrowth      float64 `json:"base_growth"`
		GridGrowth      float64 `json:"grid_growth"`
		EnergyShare     float64 `json:"energy_share"`
		EnergyIntensity float64 `json:"energy_intensity"`
	} `json:"config"`
	Country   [][10]float64 `json:"country"`
	Constants []float64     `json:"constants"`
	Targets   [3]float64    `json:"targets"`
}

// Country columns and Constants preserve the frozen original kernel ordering.
// Policy columns 4/5/6 are base credit, threshold credit increment, external fraction.
// Fields can be configured before a run; Country/Supply retain the full world.
type PhysicalModel struct {
	N, Years, Horizon                                    int
	Country                                              [][10]float64
	Constants                                            []float64
	Targets                                              [3]float64
	Policy                                               [][8]float64
	Supply, Growth, GridCap                              []float64
	Discount, RealignmentSpeed, SkillRecovery, GrantCost float64
	ReferenceSHA256                                      string
	ResourceScenario                                     string
}

type PhysicalActions struct {
	Modes              []int
	Accepted, Executed []bool
	Fees, Align, Skill []float64
	// Nonnegative overrides replace the whole current execution cost rate or
	// compensation fraction. Overhead includes any switching charge exactly once.
	// Nil or negative entries select original mode costs. Pauses suppress these
	// local rates but still settle Fees and any passed parent contract below.
	OverheadRate, CompRate []float64
	// Parent rates are fractions of original B0, capped after debt service and
	// parent grant fee. They settle even when the country declines/pauses.
	// Parent compensation is included once in T and private consumption; the
	// world-node ownership redistribution is a separate zero-sum settlement.
	PreOverheadRate, PreCompRate, PreFeeRate []float64
}

type Step struct {
	Next                                                                                 World
	GDP, C, T, J, B, B0, O, Fee, Waste, Chips                                            []float64
	DomesticCredit, ExternalCredit, ExternalService, Ordinary, ResearchWork, EnergySpend []float64
	PreTransfer, PreOverhead, PreFee                                                     []float64
	Productive, Near                                                                     []bool
	MarketPrice, Supply, Demand, MaxLedgerError                                          float64
}

// Branch index 0 is accepted but failed, 1 is accepted and executed.
// PV/Transfer are money amounts, not normalized utility. Fund is current B0.
type PhysicalValues struct {
	BranchPV       [3][2]float64
	Transfer       [3][2]float64
	Productive     [3][2]bool
	Baseline, Fund float64
	// Joint world proposals preserve each country's actual private cash change.
	// Nil for ordinary focal-country valuations. Refunds identify the part of
	// current private cash to reroute to the world compensation target once.
	ActorBranchPV       [3][2][]float64
	ActorTransferRefund [3][2][]float64
}

func LoadPhysicalReference(path string) (*PhysicalReference, string, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, "", err
	}
	var ref PhysicalReference
	if err = json.Unmarshal(data, &ref); err != nil {
		return nil, "", err
	}
	if len(ref.Country) != 3 || len(ref.Constants) < 19 || ref.Config.EnergyIntensity <= 0 || ref.Config.Supply0 <= 0 {
		return nil, "", fmt.Errorf("invalid frozen physical reference")
	}
	h := sha256.Sum256(data)
	return &ref, hex.EncodeToString(h[:]), nil
}

func physicalBuild(ref *PhysicalReference, digest string, country [][10]float64, years int, supply0 float64, scenario string) (*PhysicalModel, World, error) {
	if len(country) < 1 || len(country) > MaxEconomicActors || years < 1 {
		return nil, World{}, fmt.Errorf("invalid physical dimensions")
	}
	n, times := len(country), years+65
	m := &PhysicalModel{N: n, Years: years, Horizon: 12, Country: country, Constants: append([]float64(nil), ref.Constants...),
		Targets: ref.Targets, Policy: make([][8]float64, n), Supply: make([]float64, times), Growth: make([]float64, times),
		GridCap: make([]float64, times*n), Discount: ref.Config.Discount, RealignmentSpeed: .25, SkillRecovery: .02, GrantCost: .02,
		ReferenceSHA256: digest, ResourceScenario: scenario}
	for j := 0; j < n; j++ {
		m.Policy[j][4] = 1
	}
	for t := 0; t < times; t++ {
		m.Growth[t] = math.Exp(ref.Config.BaseGrowth * float64(t))
		m.Supply[t] = supply0 * math.Exp(ref.Config.SupplyGrowth*float64(t))
		for j := 0; j < n; j++ {
			m.GridCap[t*n+j] = ref.Config.EnergyShare * country[j][9] * math.Exp(ref.Config.GridGrowth*float64(t)) / ref.Config.EnergyIntensity
		}
	}
	return m, m.InitialWorld(), nil
}

// NewPhysicalModel initializes q against a common nominal-sized total, with
// USA stock intensities, PPP=1 and equal access. PPP q is not converted again.
func NewPhysicalModel(path string, q []float64, years int) (*PhysicalModel, World, error) {
	ref, digest, err := LoadPhysicalReference(path)
	if err != nil {
		return nil, World{}, err
	}
	if len(q) < 1 || len(q) > MaxEconomicActors {
		return nil, World{}, fmt.Errorf("need 1..256 positive GDP weights")
	}
	sum := 0.
	for _, v := range q {
		if !physicalFinite(v) || v <= 0 {
			return nil, World{}, fmt.Errorf("GDP weights must be positive finite")
		}
		sum += v
	}
	if math.Abs(sum-1) > 1e-10 {
		return nil, World{}, fmt.Errorf("full GDP weights must sum to one: %.17g", sum)
	}
	base := ref.Country[0]
	country := make([][10]float64, len(q))
	for j, share := range q {
		y := ReferenceWorldGDP * share
		scale := y / base[0]
		country[j] = [10]float64{y, 1, base[2] * scale, base[3] * scale, base[4] * scale, base[5], 1, 1, base[8], base[9] * scale}
	}
	totalOriginal := 0.
	for _, c := range ref.Country {
		totalOriginal += c[0]
	}
	return physicalBuild(ref, digest, country, years, ref.Config.Supply0*ReferenceWorldGDP/totalOriginal, "resources_only_equal_USA_intensity_PPP1")
}

func NewReferencePhysicalModel(path string, years int) (*PhysicalModel, World, error) {
	ref, digest, err := LoadPhysicalReference(path)
	if err != nil {
		return nil, World{}, err
	}
	return physicalBuild(ref, digest, append([][10]float64(nil), ref.Country...), years, ref.Config.Supply0, "original_three_country_parity")
}

func (m *PhysicalModel) InitialWorld() World {
	w := World{Stocks: make([][7]float64, m.N), Previous: make([]int, m.N)}
	for j, c := range m.Country {
		w.Stocks[j] = [7]float64{c[2], c[3], c[4], 0, 1, 0, 0}
	}
	return w
}

func physicalFinite(x float64) bool { return !math.IsNaN(x) && !math.IsInf(x, 0) }

func (m *PhysicalModel) check(w World, year, horizon int) error {
	if m.N < 1 || m.N > MaxEconomicActors || len(m.Country) != m.N || len(w.Stocks) != m.N || len(w.Previous) != m.N || len(m.Policy) != m.N || len(m.Constants) < 19 {
		return fmt.Errorf("physical model/world dimensions differ")
	}
	if year < 0 || horizon < 0 || year+horizon > len(m.Growth) || len(m.Supply) != len(m.Growth) || len(m.GridCap) != m.N*len(m.Growth) {
		return fmt.Errorf("physical year outside precomputed horizon")
	}
	for j, s := range w.Stocks {
		if w.Previous[j] < 0 || w.Previous[j] > 2 || s[StockK] <= 0 || s[StockF] <= 0 {
			return fmt.Errorf("invalid stocks or previous mode for %d", j)
		}
		for _, v := range s {
			if !physicalFinite(v) || v < 0 {
				return fmt.Errorf("nonfinite or negative physical stock")
			}
		}
		if m.Policy[j][6] < 0 || m.Policy[j][6] > 1 {
			return fmt.Errorf("external borrowing fraction outside [0,1]")
		}
	}
	return nil
}

func (m *PhysicalModel) Output(w World, year int) []float64 {
	out := make([]float64, m.N)
	for j, c := range m.Country {
		out[j] = c[0] * math.Pow(w.Stocks[j][StockK]/c[2], .65) * w.Stocks[j][StockF] * m.Growth[year]
	}
	return out
}

func (m *PhysicalModel) NearThreshold(w World, j int) bool {
	remaining := math.Inf(1)
	for _, target := range m.Targets {
		if w.Stocks[j][StockD] < target {
			remaining = target - w.Stocks[j][StockD]
			break
		}
	}
	return remaining <= 4*math.Min(w.Stocks[j][StockH], w.Stocks[j][StockE])*m.Constants[10]
}

func physicalVector(x []float64, n int, value float64) ([]float64, error) {
	if x == nil {
		y := make([]float64, n)
		for i := range y {
			y[i] = value
		}
		return y, nil
	}
	if len(x) != n {
		return nil, fmt.Errorf("physical vector length %d, want %d", len(x), n)
	}
	for _, v := range x {
		if !physicalFinite(v) {
			return nil, fmt.Errorf("nonfinite physical action")
		}
	}
	return x, nil
}

func physicalInt(x []int, n, defaultValue int) ([]C.int, error) {
	if x != nil && len(x) != n {
		return nil, fmt.Errorf("integer action length differs")
	}
	y := make([]C.int, n)
	for i := range y {
		v := defaultValue
		if x != nil {
			v = x[i]
		}
		if v < 0 || v > 3 {
			return nil, fmt.Errorf("invalid mode")
		}
		y[i] = C.int(v)
	}
	return y, nil
}

func physicalBool(x []bool, n int) ([]C.uchar, error) {
	if x != nil && len(x) != n {
		return nil, fmt.Errorf("boolean action length differs")
	}
	y := make([]C.uchar, n)
	for i := range y {
		if x == nil || x[i] {
			y[i] = 1
		}
	}
	return y, nil
}

func physicalPtr(x []float64) *C.double       { return (*C.double)(unsafe.Pointer(&x[0])) }
func physicalStocks(x [][7]float64) *C.double { return (*C.double)(unsafe.Pointer(&x[0][0])) }

func (m *PhysicalModel) Step(w World, year int, a PhysicalActions) (Step, error) {
	var result Step
	if err := m.check(w, year, 1); err != nil {
		return result, err
	}
	previous, _ := physicalInt(w.Previous, m.N, 0)
	modes, err := physicalInt(a.Modes, m.N, 1)
	if err != nil {
		return result, err
	}
	accepted, err := physicalBool(a.Accepted, m.N)
	if err != nil {
		return result, err
	}
	executed, err := physicalBool(a.Executed, m.N)
	if err != nil {
		return result, err
	}
	fees, err := physicalVector(a.Fees, m.N, 0)
	if err != nil {
		return result, err
	}
	align, err := physicalVector(a.Align, m.N, 1)
	if err != nil {
		return result, err
	}
	skill, err := physicalVector(a.Skill, m.N, 1)
	if err != nil {
		return result, err
	}
	over, err := physicalVector(a.OverheadRate, m.N, -1)
	if err != nil {
		return result, err
	}
	comp, err := physicalVector(a.CompRate, m.N, -1)
	if err != nil {
		return result, err
	}
	preOver, err := physicalVector(a.PreOverheadRate, m.N, 0)
	if err != nil {
		return result, err
	}
	preComp, err := physicalVector(a.PreCompRate, m.N, 0)
	if err != nil {
		return result, err
	}
	preFee, err := physicalVector(a.PreFeeRate, m.N, 0)
	if err != nil {
		return result, err
	}
	for j := 0; j < m.N; j++ {
		if fees[j] < 0 || align[j] < 0 || align[j] > 1 || skill[j] < 0 || skill[j] > 1 || preOver[j] < 0 || preComp[j] < 0 || preFee[j] < 0 {
			return result, fmt.Errorf("invalid fee/alignment/skill/parent rate at year%d country%d: fee=%.17g align=%.17g skill=%.17g preOver=%.17g preComp=%.17g preFee=%.17g", year, j, fees[j], align[j], skill[j], preOver[j], preComp[j], preFee[j])
		}
	}
	result.Next = World{Stocks: make([][7]float64, m.N), Previous: make([]int, m.N)}
	nextPrevious := make([]C.int, m.N)
	rows := make([]float64, m.N*21)
	summary := make([]float64, 4)
	status := C.f_physical_step(C.int(m.N), C.int(year), physicalPtr(m.Constants), (*C.double)(unsafe.Pointer(&m.Country[0][0])),
		physicalPtr(m.Supply), physicalPtr(m.Growth), physicalPtr(m.GridCap), (*C.double)(unsafe.Pointer(&m.Targets[0])),
		(*C.double)(unsafe.Pointer(&m.Policy[0][0])), physicalStocks(w.Stocks), &previous[0], &modes[0], &accepted[0], &executed[0],
		physicalPtr(fees), physicalPtr(align), physicalPtr(skill), physicalPtr(over), physicalPtr(comp), physicalPtr(preOver), physicalPtr(preComp), physicalPtr(preFee), physicalStocks(result.Next.Stocks),
		&nextPrevious[0], physicalPtr(rows), physicalPtr(summary))
	runtime.KeepAlive(m)
	runtime.KeepAlive(w)
	if status != 0 {
		return Step{}, fmt.Errorf("physical ledger invariant failed: %d", int(status))
	}
	columns := []*[]float64{&result.GDP, &result.C, &result.T, &result.J, &result.B, &result.B0, &result.O, &result.Fee, &result.Waste, &result.Chips}
	for k, dest := range columns {
		*dest = make([]float64, m.N)
		for j := 0; j < m.N; j++ {
			(*dest)[j] = rows[j*21+k]
		}
	}
	more := []*[]float64{&result.DomesticCredit, &result.ExternalCredit, &result.ExternalService, &result.Ordinary, &result.ResearchWork, &result.EnergySpend, &result.PreOverhead, &result.PreTransfer, &result.PreFee}
	for k, dest := range more {
		*dest = make([]float64, m.N)
		for j := 0; j < m.N; j++ {
			(*dest)[j] = rows[j*21+12+k]
		}
	}
	result.Productive = make([]bool, m.N)
	result.Near = make([]bool, m.N)
	for j := 0; j < m.N; j++ {
		result.Productive[j] = rows[j*21+10] != 0
		result.Near[j] = rows[j*21+11] != 0
		result.Next.Previous[j] = int(nextPrevious[j])
	}
	result.MarketPrice, result.Supply, result.Demand, result.MaxLedgerError = summary[0], summary[1], summary[2], summary[3]
	return result, nil
}

func (m *PhysicalModel) Continuation(w World, year, steps int, alignment, competence []float64) ([]float64, error) {
	if err := m.check(w, year, steps); err != nil {
		return nil, err
	}
	align, err := physicalVector(alignment, m.N, 1)
	if err != nil {
		return nil, err
	}
	skill, err := physicalVector(competence, m.N, 1)
	if err != nil {
		return nil, err
	}
	previous, _ := physicalInt(w.Previous, m.N, 0)
	pv := make([]float64, m.N)
	status := C.f_physical_continuation(C.int(m.N), C.int(year), C.int(steps), C.double(m.Discount), C.double(m.RealignmentSpeed), C.double(m.SkillRecovery),
		physicalPtr(m.Constants), (*C.double)(unsafe.Pointer(&m.Country[0][0])), physicalPtr(m.Supply), physicalPtr(m.Growth), physicalPtr(m.GridCap),
		(*C.double)(unsafe.Pointer(&m.Targets[0])), (*C.double)(unsafe.Pointer(&m.Policy[0][0])), physicalStocks(w.Stocks), &previous[0], physicalPtr(align), physicalPtr(skill), physicalPtr(pv))
	runtime.KeepAlive(m)
	runtime.KeepAlive(w)
	if status != 0 {
		return nil, fmt.Errorf("physical continuation failed: %d", int(status))
	}
	return pv, nil
}

// FutureCash is the deterministic mode-1 continuation for political power
// counterfactuals. No random tape or cache is consulted by the physical adapter.
func (m *PhysicalModel) FutureCash(w World, year, steps int, alignment, competence []float64) ([]float64, error) {
	return m.Continuation(w, year, steps, alignment, competence)
}

func (m *PhysicalModel) Values(w World, year, focal int, alignment, competence []float64, grant bool) (PhysicalValues, error) {
	return m.ValuesDelivery(w, year, focal, alignment, competence, grant, 1)
}

// ValuesDelivery measures nonlinear partial child delivery in the focal success
// branch. Current investment gains are scaled; paid costs and course memory are
// unchanged. Future deterministic physics starts from the actual reduced stocks.
func (m *PhysicalModel) ValuesDelivery(w World, year, focal int, alignment, competence []float64, grant bool, delivery float64) (PhysicalValues, error) {
	var values PhysicalValues
	if err := m.check(w, year, m.Horizon); err != nil {
		return values, err
	}
	if focal < 0 || focal >= m.N || m.Horizon < 1 {
		return values, fmt.Errorf("invalid focal country or horizon")
	}
	if !physicalFinite(delivery) || delivery < 0 || delivery > 1 {
		return values, fmt.Errorf("delivery must be in [0,1]")
	}
	align, err := physicalVector(alignment, m.N, 1)
	if err != nil {
		return values, err
	}
	skill, err := physicalVector(competence, m.N, 1)
	if err != nil {
		return values, err
	}
	previous, _ := physicalInt(w.Previous, m.N, 0)
	out := make([]float64, 20)
	grantInt := 0
	if grant {
		grantInt = 1
	}
	status := C.f_physical_values_delivery(C.int(m.N), C.int(year), C.int(m.Horizon), C.int(focal), C.int(grantInt), C.double(m.Discount), C.double(m.RealignmentSpeed), C.double(m.SkillRecovery), C.double(m.GrantCost),
		physicalPtr(m.Constants), (*C.double)(unsafe.Pointer(&m.Country[0][0])), physicalPtr(m.Supply), physicalPtr(m.Growth), physicalPtr(m.GridCap),
		(*C.double)(unsafe.Pointer(&m.Targets[0])), (*C.double)(unsafe.Pointer(&m.Policy[0][0])), physicalStocks(w.Stocks), &previous[0], physicalPtr(align), physicalPtr(skill), C.double(delivery), physicalPtr(out))
	runtime.KeepAlive(m)
	runtime.KeepAlive(w)
	if status != 0 {
		return values, fmt.Errorf("physical valuation failed: %d", int(status))
	}
	for mode := 0; mode < 3; mode++ {
		for branch := 0; branch < 2; branch++ {
			i := 2*mode + branch
			values.BranchPV[mode][branch] = out[i]
			values.Transfer[mode][branch] = out[6+i]
			values.Productive[mode][branch] = out[12+i] != 0
		}
	}
	values.Baseline, values.Fund = out[18], out[19]
	return values, nil
}

func physicalActionsClone(a PhysicalActions) PhysicalActions {
	a.Modes = append([]int(nil), a.Modes...)
	a.Accepted = append([]bool(nil), a.Accepted...)
	a.Executed = append([]bool(nil), a.Executed...)
	a.Fees = append([]float64(nil), a.Fees...)
	a.Align = append([]float64(nil), a.Align...)
	a.Skill = append([]float64(nil), a.Skill...)
	a.OverheadRate = append([]float64(nil), a.OverheadRate...)
	a.CompRate = append([]float64(nil), a.CompRate...)
	a.PreOverheadRate = append([]float64(nil), a.PreOverheadRate...)
	a.PreCompRate = append([]float64(nil), a.PreCompRate...)
	a.PreFeeRate = append([]float64(nil), a.PreFeeRate...)
	return a
}

func physicalSum(x []float64) float64 {
	total := 0.
	for _, v := range x {
		total += v
	}
	return total
}

// JointValues values one parent proposal from simultaneous full-world actions.
// parentMode=-1 evaluates all three modes; 0..2 fills only that row. Branches
// share the old world and use a single common market each, not a sum of focal
// marginal valuations. Failure pauses every country but pays the parent terms.
// Success uses the supplied conditional child delivery in actions.Align; this
// is an explicit expectation approximation, not an independence/Bellman claim.
// alignment/competence describe old continuation memory. Successful funding
// advances course memory normally; reduced delivery changes current stocks.
// actions.Fees are child-local fees. A parent grant is funded as PreFeeRate
// before any local fee, and paid alone on failure. Supplied Pre* rates are replaced by
// the current parent proposal so its PreTransfer has one unambiguous owner.
func (m *PhysicalModel) JointValues(w World, year int, actions PhysicalActions, alignment, competence []float64, parentMode int, grant bool, parentLayers int) (PhysicalValues, error) {
	var values PhysicalValues
	if err := m.check(w, year, m.Horizon); err != nil {
		return values, err
	}
	if m.Horizon < 1 || parentLayers < 1 || parentMode < -1 || parentMode > 2 {
		return values, fmt.Errorf("invalid joint horizon, parent mode or layers")
	}
	align, err := physicalVector(alignment, m.N, 1)
	if err != nil {
		return values, err
	}
	skill, err := physicalVector(competence, m.N, 1)
	if err != nil {
		return values, err
	}
	localFees, err := physicalVector(actions.Fees, m.N, 0)
	if err != nil {
		return values, err
	}
	for j := 0; j < m.N; j++ {
		if align[j] < 0 || align[j] > 1 || skill[j] < 0 || skill[j] > 1 || localFees[j] < 0 {
			return values, fmt.Errorf("invalid joint alignment, competence or local fee")
		}
	}
	pauseActions := PhysicalActions{Modes: make([]int, m.N), Accepted: make([]bool, m.N), Executed: make([]bool, m.N), Align: append([]float64(nil), align...), Skill: append([]float64(nil), skill...)}
	for j := range pauseActions.Modes {
		pauseActions.Modes[j] = 3
	}
	pause, err := m.Step(w, year, pauseActions)
	if err != nil {
		return values, fmt.Errorf("joint pause: %w", err)
	}
	future, err := m.Continuation(pause.Next, year+1, m.Horizon-1, align, skill)
	if err != nil {
		return values, fmt.Errorf("joint pause continuation: %w", err)
	}
	actorBaseline := make([]float64, m.N)
	for j := 0; j < m.N; j++ {
		actorBaseline[j] = pause.C[j] + m.Discount*future[j]
	}
	values.Baseline = physicalSum(actorBaseline)
	values.Fund = physicalSum(pause.B0)
	first, last := parentMode, parentMode+1
	if parentMode == -1 {
		first, last = 0, 3
	}
	for mode := first; mode < last; mode++ {
		parentFee := 0.
		if grant {
			parentFee = m.GrantCost / float64(parentLayers)
		}
		parentOver := m.Constants[16+mode] / float64(parentLayers)
		parentComp := 0.
		if mode == 1 {
			parentComp = m.Constants[1] / float64(parentLayers)
		}
		for branch := 0; branch < 2; branch++ {
			current := physicalActionsClone(pauseActions)
			if branch == 1 {
				current = physicalActionsClone(actions)
				if current.Align == nil {
					current.Align = append([]float64(nil), align...)
					for j := range current.Align {
						current.Align[j] = math.Min(1, current.Align[j]+m.RealignmentSpeed)
					}
				}
				if current.Skill == nil {
					current.Skill = append([]float64(nil), skill...)
				}
			}
			current.Fees = make([]float64, m.N)
			current.PreOverheadRate = make([]float64, m.N)
			current.PreCompRate = make([]float64, m.N)
			current.PreFeeRate = make([]float64, m.N)
			for j := 0; j < m.N; j++ {
				if branch == 1 {
					current.Fees[j] = localFees[j]
				}
				current.PreFeeRate[j] = parentFee
				current.PreOverheadRate[j] = parentOver
				current.PreCompRate[j] = parentComp
			}
			step, stepErr := m.Step(w, year, current)
			if stepErr != nil {
				return values, fmt.Errorf("joint mode%d branch%d: %w", mode, branch, stepErr)
			}
			nextAlign := append([]float64(nil), align...)
			for j := 0; j < m.N; j++ {
				if step.Productive[j] {
					nextAlign[j] = math.Min(1, nextAlign[j]+m.RealignmentSpeed)
				}
				if step.J[j] > 0 {
					values.Productive[mode][branch] = true
				}
			}
			future, stepErr = m.Continuation(step.Next, year+1, m.Horizon-1, nextAlign, skill)
			if stepErr != nil {
				return values, fmt.Errorf("joint mode%d branch%d continuation: %w", mode, branch, stepErr)
			}
			actorPV := make([]float64, m.N)
			for j := 0; j < m.N; j++ {
				actorPV[j] = step.C[j] + m.Discount*future[j] - actorBaseline[j]
			}
			values.ActorBranchPV[mode][branch] = actorPV
			values.ActorTransferRefund[mode][branch] = append([]float64(nil), step.PreTransfer...)
			values.BranchPV[mode][branch] = physicalSum(actorPV)
			values.Transfer[mode][branch] = physicalSum(values.ActorTransferRefund[mode][branch])
		}
	}
	return values, nil
}
