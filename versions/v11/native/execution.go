package main

import (
	"fmt"
	"math"
)

type InvestmentVetoEvent struct {
	ExtendedLoss          *Extended `json:",omitempty"`
	Owner                 uint64
	Object                int
	LossPerResource, Draw float64
	Blocked               bool
}

// Every money vector is keyed by the corresponding immutable OwnerIDs entry.
// Levies are source debits and received vectors are recipient credits, not
// additional GDP. Program shortfalls leave the underlying exposure intact.
type InvestmentLedgerReceipt struct {
	OwnerIDs                                                                       []uint64
	Stage1SafeConsumption, OldSeniorCommitments, CompensationCap, CentralExecution float64
	DirectionConversion                                                            [3]float64
	BaseCash, CompensationLevy, CompensationReceived                               []float64
	DebtLevyBaseCash, DebtLevy, DebtReceived, ProjectCashReturned                  []float64
	ProgramLevy, ProgramReceived, ProgramRequested, ProgramShortfall               []float64
	RentLevy, RentReceived, RentRequested, RentShortfall                           []float64
	RetiredAssets                                                                  [][3]float64
	AssetWriteoffValue, AutonomousAssetWriteoffValue                               []float64
	NewProductive, AutonomousProductive                                            [][5]float64
	RealizedAllocation, ProgramFunding                                             [][3]float64
	ExecutedResource, AutonomousResource                                           []float64
	VetoEvents                                                                     []InvestmentVetoEvent
}

type InvestmentFunding struct {
	GrossGDP, SafeConsumption, OldSeniorCommitments, AvailableConsumption, Cap float64
	Programs, Rents                                                            []float64
}

func investmentParam(m *SimulationModel, name string) (float64, error) {
	if m == nil {
		return 0, fmt.Errorf("missing simulation model")
	}
	v, ok := m.Parameters[name]
	if !ok || !econFinite(v) {
		return 0, fmt.Errorf("missing/nonfinite investment parameter %s", name)
	}
	return v, nil
}

// Uses only the pre-execution physical state and completed-year GDP. The
// domestic request is fixed at one base budget, so this safe consumption
// lower bound covers every realized execution fraction before new outcomes.
func InvestmentStage1Funding(s SimulationState, country int, m *SimulationModel) (InvestmentFunding, error) {
	var f InvestmentFunding
	if m == nil || country < 0 || country >= m.Economy.N || m.Economy.N > 3 || len(m.Economy.Constants) <= EconOver2 {
		return f, fmt.Errorf("invalid stage1 funding country/model")
	}
	p := s.Countries[country]
	if err := p.Validate(); err != nil {
		return f, err
	}
	rent, err := investmentParam(m, "rent_fraction")
	if err != nil {
		return f, err
	}
	capFraction, err := investmentParam(m, "compensation_cap_fraction")
	if err != nil {
		return f, err
	}
	if rent < 0 || capFraction < 0 || capFraction > 1 {
		return f, fmt.Errorf("invalid rent/cap fraction")
	}
	f.GrossGDP = EconomicOutput(s.Economy, country, s.Year, &m.Economy)
	if !econFinite(f.GrossGDP) || f.GrossGDP <= 0 {
		return f, fmt.Errorf("invalid known pre-execution output")
	}
	fund, ordinary := m.Economy.Constants[EconFund], m.Economy.Country[country][EconOrdinary]
	if !econFinite(fund) || fund < 0 || fund > 1 || !econFinite(ordinary) || ordinary < 0 || ordinary > 1 {
		return f, fmt.Errorf("invalid funding fractions")
	}
	f.SafeConsumption = math.Max((1-ordinary-2*fund)*f.GrossGDP, 0)
	f.Programs = make([]float64, len(p.Holders))
	f.Rents = make([]float64, len(p.Holders))
	if m.MechanismMask&4 != 0 {
		for i, h := range p.Holders {
			for d := 0; d < 3; d++ {
				if p.Rule.Rights.Ts == 0 || h.Expiry[d] > s.Year {
					f.Programs[i] += h.Exposure[d] * h.ProgramFunding[d]
				}
			}
			f.Rents[i] = float64(h.Vetos) * rent * f.GrossGDP
			f.OldSeniorCommitments += f.Programs[i] + f.Rents[i]
		}
	}
	if !econFinite(f.OldSeniorCommitments) {
		return f, fmt.Errorf("nonfinite senior commitments")
	}
	f.AvailableConsumption = math.Max(f.SafeConsumption-f.OldSeniorCommitments, 0)
	f.Cap, err = CompensationPool(p.LastGDP, f.AvailableConsumption, capFraction)
	return f, err
}

// Funding moves proportionally while the old row is positive. Returning from
// an exactly zero allocation is an explicit program restart with funding1;
// it is a declared discontinuity, not an inferred smooth restoration law.
func investmentFundingRow(oldFunding, oldRow, newRow [3]float64) [3]float64 {
	out := oldFunding
	for d := 0; d < 3; d++ {
		if oldRow[d] > 0 {
			out[d] = math.Min(1, oldFunding[d]*newRow[d]/oldRow[d])
		} else if newRow[d] > 0 {
			out[d] = 1
		}
	}
	return out
}

func investmentRows(h Holder, a InvestmentAction, i int, centralMove float64) ([3]float64, [3]float64, [3]float64, error) {
	whole, err := AllocateDisjointSlices(h.Allocation, a.Autonomy[i], a.OwnMove[i], centralMove, a.OwnTargets[i], a.CentralTarget)
	var autonomous, central [3]float64
	if err != nil {
		return autonomous, central, whole, err
	}
	for d := 0; d < 3; d++ {
		autonomous[d] = a.Autonomy[i] * ((1-a.OwnMove[i])*h.Allocation[d] + a.OwnMove[i]*h.Control*a.OwnTargets[i][d])
		central[d] = (1 - a.Autonomy[i]) * ((1-centralMove)*h.Allocation[d] + centralMove*h.Control*a.CentralTarget[d])
	}
	return autonomous, central, whole, nil
}

func investmentAssetValue(amount [3]float64, country [10]float64, constants []float64) float64 {
	return amount[EconK]/country[EconPPP] + amount[EconH]*constants[EconFloor] + amount[EconE]*country[EconEC]
}

func investmentCuts(oldRow, newRow [3]float64) [3]float64 {
	var cuts [3]float64
	for d := 0; d < 3; d++ {
		if oldRow[d] > 0 {
			cuts[d] = math.Max(oldRow[d]-newRow[d], 0) / oldRow[d]
		}
	}
	return cuts
}

func investmentLoss(h Holder, row [3]float64, specificity float64, country [10]float64, constants []float64) float64 {
	cuts := investmentCuts(h.Allocation, row)
	var retired [3]float64
	for d := 0; d < 3; d++ {
		for stock := 0; stock < 3; stock++ {
			retired[stock] += h.Assets[d][stock] * cuts[d] * specificity
		}
	}
	return investmentAssetValue(retired, country, constants)
}

func investmentGrant(h Holder, row [3]float64, p PoliticalCountry, year int, enabled bool) float64 {
	if !enabled {
		return 0
	}
	funding := investmentFundingRow(h.ProgramFunding, h.Allocation, row)
	total := 0.
	for d := 0; d < 3; d++ {
		if p.Rule.Rights.Ts == 0 || h.Expiry[d] > year {
			total += h.Exposure[d] * funding[d]
		}
	}
	return total
}

type investmentWork struct {
	extended                                                           *extendedInvestmentWork
	funding                                                            InvestmentFunding
	autonomous, central, rows, funded, qualityRows, autoQualityRows    [][3]float64
	qualityMass, autoQualityMass, executedMass, autoMass               []float64
	totalExecution, totalQuality, totalCompetence, quality, competence float64
	compensations                                                      []float64
	retiredByDirection                                                 [][3][3]float64
}

func newInvestmentReceipt(n int) InvestmentLedgerReceipt {
	return InvestmentLedgerReceipt{OwnerIDs: make([]uint64, n), BaseCash: make([]float64, n), CompensationLevy: make([]float64, n), CompensationReceived: make([]float64, n), ProgramLevy: make([]float64, n), ProgramReceived: make([]float64, n), ProgramRequested: make([]float64, n), ProgramShortfall: make([]float64, n), RentLevy: make([]float64, n), RentReceived: make([]float64, n), RentRequested: make([]float64, n), RentShortfall: make([]float64, n), RetiredAssets: make([][3]float64, n), AssetWriteoffValue: make([]float64, n), AutonomousAssetWriteoffValue: make([]float64, n), NewProductive: make([][5]float64, n), AutonomousProductive: make([][5]float64, n), RealizedAllocation: make([][3]float64, n), ProgramFunding: make([][3]float64, n), ExecutedResource: make([]float64, n), AutonomousResource: make([]float64, n)}
}

func investmentValidateAction(p PoliticalCountry, a InvestmentAction, autonomyEnabled bool) error {
	n := len(p.Holders)
	if len(a.Autonomy) != n || len(a.OwnMove) != n || len(a.OwnTargets) != n || len(a.OwnFollows) != n || len(a.Compensations) != n {
		return fmt.Errorf("investment action dimensions differ from immutable owners")
	}
	if !stateFraction(a.Transparency) || a.Transparency+1e-12 < p.Rule.Rights.OMin || !stateFraction(a.CentralMove) || !stateSimplex(a.CentralTarget, 1) {
		return fmt.Errorf("invalid transparency or central move/target")
	}
	if p.AutonomyDisabled == autonomyEnabled {
		return fmt.Errorf("effective autonomy intervention does not match the recorded mask")
	}
	for i := 0; i < n; i++ {
		if !stateFraction(a.Autonomy[i]) || !stateFraction(a.OwnMove[i]) || !stateSimplex(a.OwnTargets[i], 1) || !econFinite(a.Compensations[i]) || a.Compensations[i] < 0 {
			return fmt.Errorf("invalid owner action %d", i)
		}
		if autonomyEnabled {
			if a.Autonomy[i]+1e-12 < p.Rule.Rights.AMin {
				return fmt.Errorf("action violates protected autonomy floor")
			}
		} else if a.Autonomy[i] != 0 {
			return fmt.Errorf("disabled autonomy must be exactly zero")
		}
	}
	return nil
}

// ExecuteInvestments is one physical/cash stage, not a political optimizer.
// CentralApproved must come from the separate legal/individual decision layer.
// Only the common proposal is exposed to sabotage and acquired-object vetoes.
// Its resistance is evaluated once at the fully proposed common move relative
// to autonomous-only action; physical retirement uses the resulting realized
// move. This avoids an undeclared fixed point e=f(loss(e)).
//
// Aggregate funded directions determine one conversion vector. Each owner is
// credited for its actual autonomous/common tranches, so specialization is not
// penalized when the aggregate matches the oracle. Quality enters the inherited
// productive conversion once; diagnostic allocation gaps never multiply GDP.
//
// Old physical assets are retired at year end after ordinary depreciation.
// The macro budget and common equipment market use pre-retirement stocks.
// Surviving redeployable assets move to expanded directions without creating
// stock. Nominal investment receipts and productive asset receipts are separate.
// Program exposure, entrenchment, own-investment accumulation, trust learning,
// and political moves are left to their subsequent, explicitly owned stages.
func ExecuteInvestments(s SimulationState, actions [3]InvestmentAction, m *SimulationModel, address RandomAddress) (InvestmentResult, error) {
	var result InvestmentResult
	if m == nil || m.Economy.N != 3 || s.Year < 0 {
		return result, fmt.Errorf("investment requires three countries and current/next physical schedule rows")
	}
	if _, err := economicGrowthAt(&m.Economy, s.Year+1); err != nil {
		return result, err
	}
	if err := econValidate(s.Economy, s.Year, [3]EconomicAction{}, &m.Economy); err != nil {
		return result, err
	}
	if address.Namespace == "" || address.World == "" {
		return result, fmt.Errorf("actual veto events require an explicit random address")
	}
	quality, err := investmentParam(m, "own_plan_quality")
	if err != nil {
		return result, err
	}
	specificity, err := investmentParam(m, "asset_specificity")
	if err != nil {
		return result, err
	}
	beta, err := investmentParam(m, "sabotage_beta")
	if err != nil {
		return result, err
	}
	vetoSlope, err := investmentParam(m, "veto_loss_slope")
	if err != nil {
		return result, err
	}
	attachment, err := investmentParam(m, "attachment_cost")
	if err != nil {
		return result, err
	}
	if !stateFraction(quality) || !stateFraction(specificity) || beta < 0 || vetoSlope < 0 || attachment < 0 {
		return result, fmt.Errorf("invalid execution/quality/loss parameter")
	}
	if m.MechanismMask&16 == 0 {
		specificity = 0
	}
	if m.MechanismMask&8 == 0 {
		attachment = 0
	}
	lower := m.MechanismMask&4 != 0
	actual := s.BeliefObserverCountry == -1 && s.BeliefObserverActor == -1
	if !actual && (s.BeliefObserverCountry < 0 || s.BeliefObserverCountry > 2 || s.BeliefObserverActor < 0 || s.BeliefObserverActor >= len(s.Countries[s.BeliefObserverCountry].Holders)) {
		return result, fmt.Errorf("invalid subjective-state marker")
	}
	result.Next = s.Clone()
	result.Next.Year = s.Year + 1
	var work [3]investmentWork
	var macro [3]EconomicAction
	for c := 0; c < 3; c++ {
		p, a := s.Countries[c], actions[c]
		n := len(p.Holders)
		if err = p.ValidateAgainstPhysical([3]float64{s.Economy.Stocks[c][EconK], s.Economy.Stocks[c][EconH], s.Economy.Stocks[c][EconE]}); err != nil {
			return InvestmentResult{}, err
		}
		if err = investmentValidateAction(p, a, m.MechanismMask&1 != 0); err != nil {
			return InvestmentResult{}, err
		}
		f, err := InvestmentStage1Funding(s, c, m)
		if err != nil {
			return InvestmentResult{}, err
		}
		w := &work[c]
		w.funding = f
		w.compensations = append([]float64(nil), a.Compensations...)
		r := &result.Countries[c]
		r.Ledger = newInvestmentReceipt(n)
		receipt := &r.Ledger
		receipt.Stage1SafeConsumption, receipt.OldSeniorCommitments, receipt.CompensationCap = f.SafeConsumption, f.OldSeniorCommitments, f.Cap
		compTotal := 0.
		for _, v := range w.compensations {
			compTotal += v
		}
		if !econFinite(compTotal) || compTotal > f.Cap+1e-12*math.Max(1, f.Cap) {
			return InvestmentResult{}, fmt.Errorf("country %d compensation offer exceeds known stage1 funding", c)
		}
		if !a.CentralApproved {
			for i := range w.compensations {
				w.compensations[i] = 0
			}
			compTotal = 0
		}
		baseline, proposed := make([][3]float64, n), make([][3]float64, n)
		changed := false
		proposedMove := 0.
		if a.CentralApproved {
			proposedMove = a.CentralMove
		}
		for i, h := range p.Holders {
			_, _, baseline[i], err = investmentRows(h, a, i, 0)
			if err != nil {
				return InvestmentResult{}, err
			}
			_, _, proposed[i], err = investmentRows(h, a, i, proposedMove)
			if err != nil {
				return InvestmentResult{}, err
			}
			for d := 0; d < 3; d++ {
				if math.Abs(proposed[i][d]-baseline[i][d]) > 1e-14 {
					changed = true
				}
			}
		}
		execution := 1.
		if changed {
			budget := m.Economy.Constants[EconFund] * f.GrossGDP
			if budget <= 0 {
				return InvestmentResult{}, fmt.Errorf("common reallocation needs a positive reference project budget")
			}
			records := make([]ResistanceRecord, n)
			for i, h := range p.Holders {
				assetLoss := math.Max(investmentLoss(h, proposed[i], specificity, m.Economy.Country[c], m.Economy.Constants)-investmentLoss(h, baseline[i], specificity, m.Economy.Country[c], m.Economy.Constants), 0)
				programLoss := math.Max(investmentGrant(h, baseline[i], p, s.Year, lower)-investmentGrant(h, proposed[i], p, s.Year, lower), 0)
				k := 0.
				if lower {
					k = h.Entrenchment
				}
				records[i] = ResistanceRecord{Owner: h.ID, Control: h.Control, Entrenchment: k, Direct: h.Control * compTotal, Assets: assetLoss, Programs: programLoss, Compensation: w.compensations[i]}
				net := math.Max(records[i].Direct+assetLoss+programLoss-w.compensations[i], 0)
				r.Resistance += (1 + k) * net / budget
				if !econFinite(r.Resistance) {
					return InvestmentResult{}, fmt.Errorf("nonfinite proposed resistance")
				}
				if lower && h.Vetos > 0 {
					if !holderHasControl(h) && net > 0 {
						return InvestmentResult{}, fmt.Errorf("owned veto loss has no resource denominator")
					}
					loss := 0.
					if h.Control > 0 {
						loss = net / (h.Control * budget)
					}
					var extendedLoss *Extended
					if h.Extended != nil {
						value, e := extendedVetoLoss(h, a, i, proposedMove, compTotal, w.compensations[i], budget, specificity, p, s.Year, m, c, lower)
						if e != nil {
							return InvestmentResult{}, e
						}
						extendedLoss = &value
						loss = value.Float64()
					}
					if !econFinite(loss) && extendedLoss == nil {
						return InvestmentResult{}, fmt.Errorf("nonfinite owned veto loss per resource")
					}
					for object := 0; object < h.Vetos; object++ {
						drawAddress := address
						drawAddress.Country = c
						drawAddress.Actor = h.ID
						drawAddress.Year = s.Year
						drawAddress.Event = address.Event + "/investment/owned-veto"
						drawAddress.Index = uint64(object)
						draw := AddressedUniform(drawAddress)
						blocked := loss > 0 && draw < -math.Expm1(-vetoSlope*loss)
						reportedLoss := loss
						if !stateFinite(reportedLoss) {
							reportedLoss = 0
						}
						receipt.VetoEvents = append(receipt.VetoEvents, InvestmentVetoEvent{Owner: h.ID, Object: object, LossPerResource: reportedLoss, Draw: draw, Blocked: blocked, ExtendedLoss: extendedLoss})
						r.VetoBlocked = r.VetoBlocked || blocked
					}
				}
			}
			execution, err = SabotageExecution(records, budget, 1, beta)
			if err != nil {
				return InvestmentResult{}, err
			}
			if r.VetoBlocked {
				execution = 1
				proposedMove = 0
				for i := range w.compensations {
					w.compensations[i] = 0
				}
			}
		}
		receipt.CentralExecution = execution
		w.autonomous = make([][3]float64, n)
		w.central = make([][3]float64, n)
		w.rows = make([][3]float64, n)
		w.funded = make([][3]float64, n)
		w.qualityRows = make([][3]float64, n)
		w.autoQualityRows = make([][3]float64, n)
		w.executedMass = make([]float64, n)
		w.autoMass = make([]float64, n)
		w.qualityMass = make([]float64, n)
		w.autoQualityMass = make([]float64, n)
		w.retiredByDirection = make([][3][3]float64, n)
		var fundedDirection [3]float64
		for i, h := range p.Holders {
			w.autonomous[i], w.central[i], w.rows[i], err = investmentRows(h, a, i, execution*proposedMove)
			if err != nil {
				return InvestmentResult{}, err
			}
			for d := 0; d < 3; d++ {
				w.funded[i][d] = w.autonomous[i][d] + execution*w.central[i][d]
				fundedDirection[d] += w.funded[i][d]
				w.executedMass[i] += w.funded[i][d]
				w.autoMass[i] += w.autonomous[i][d]
			}
			w.totalExecution += w.executedMass[i]
			receipt.OwnerIDs[i] = h.ID
			receipt.RealizedAllocation[i] = w.rows[i]
			receipt.ProgramFunding[i] = investmentFundingRow(h.ProgramFunding, h.Allocation, w.rows[i])
			receipt.ExecutedResource[i] = w.executedMass[i]
			receipt.AutonomousResource[i] = w.autoMass[i]
		}
		if w.totalExecution > 1+1e-12 || w.totalExecution < 0 {
			return InvestmentResult{}, fmt.Errorf("executed resource mass is outside [0,1]")
		}
		// Summing disjoint rows may land one ulp above one. The algebraic
		// resource total is exactly bounded; reject material excess above.
		if w.totalExecution > 1 {
			w.totalExecution = 1
		}
		if extendedCountry(p) {
			w.extended = newExtendedInvestmentWork(p, a, execution, proposedMove)
		}
		optimal := p.Oracle
		if s.BeliefObserverCountry >= 0 {
			optimal = s.PerceivedOptimal[c]
		}
		if !stateSimplex(optimal, 1) {
			return InvestmentResult{}, fmt.Errorf("invalid actual/subjective current recommendation")
		}
		for d := 0; d < 3; d++ {
			receipt.DirectionConversion[d] = 1
			if fundedDirection[d] > 0 && w.totalExecution > 0 {
				x := fundedDirection[d] / w.totalExecution
				receipt.DirectionConversion[d] = quality + (1-quality)*math.Min(1, optimal[d]/x)
			}
		}
		if w.extended != nil {
			for d := 0; d < 3; d++ {
				if w.extended.fundedDirection[d].Positive() && w.extended.total.Positive() {
					x := w.extended.fundedDirection[d].Div(w.extended.total).Float64()
					if x > 0 {
						receipt.DirectionConversion[d] = quality + (1-quality)*math.Min(1, optimal[d]/x)
					}
				}
			}
		}
		qualityLoss := 0.
		maxCompetence := 0.
		for i, h := range p.Holders {
			if h.Competence > 1.5 {
				return InvestmentResult{}, fmt.Errorf("competence exceeds the certified physical bound")
			}
			maxCompetence = math.Max(maxCompetence, h.Competence)
			for d := 0; d < 3; d++ {
				q := receipt.DirectionConversion[d]
				w.qualityRows[i][d] = q * w.funded[i][d]
				w.autoQualityRows[i][d] = q * w.autonomous[i][d]
				w.qualityMass[i] += w.qualityRows[i][d]
				w.autoQualityMass[i] += w.autoQualityRows[i][d]
				qualityLoss += (1 - q) * w.funded[i][d]
			}
			w.totalQuality += w.qualityMass[i]
			w.totalCompetence += h.Competence * w.qualityMass[i]
		}
		w.quality, w.competence = 1, 0
		if w.totalExecution > 0 {
			w.quality = 1 - qualityLoss/w.totalExecution
		}
		if w.totalQuality > 0 {
			loss := 0.
			for i, h := range p.Holders {
				loss += (maxCompetence - h.Competence) * w.qualityMass[i]
			}
			w.competence = maxCompetence - loss/w.totalQuality
		}
		macro[c] = EconomicAction{Mode: 0, ExecuteShare: w.totalExecution, Quality: w.quality, Competence: w.competence, LoanRequest: 1, ExternalCreditShare: 0}
		gap := 0.
		var allocation [3]float64
		for _, row := range w.rows {
			for d, v := range row {
				allocation[d] += v
			}
		}
		for d := 0; d < 3; d++ {
			gap += math.Abs(allocation[d] - optimal[d])
		}
		r.AlignmentGap = .5 * gap
	}
	physical, err := AdvanceEconomy(s.Economy, s.Year, macro, &m.Economy)
	if err != nil {
		return InvestmentResult{}, err
	}
	result.Physical = physical
	result.Next.Economy = physical.Next
	retention := [3]float64{.96, .88, .95}
	for c := 0; c < 3; c++ {
		p, a := s.Countries[c], actions[c]
		w := &work[c]
		r := &result.Countries[c]
		receipt := &r.Ledger
		n := len(p.Holders)
		receipt.DebtLevyBaseCash = make([]float64, n)
		receipt.DebtLevy = make([]float64, n)
		receipt.DebtReceived = make([]float64, n)
		receipt.ProjectCashReturned = make([]float64, n)
		r.Cash = make([]float64, n)
		r.AttachmentCost = make([]float64, n)
		r.Returns = make([]float64, n)
		r.Invested = make([]float64, n)
		r.InvestedByDirection = make([][3]float64, n)
		r.Followers = make([]bool, n)
		r.AutonomousInvested = make([]float64, n)
		r.AutonomousReturns = make([]float64, n)
		r.Budget, r.ProjectSpending, r.Overhead, r.Consumption = physical.B0[c], physical.J[c], physical.O[c], physical.C[c]
		r.FiscalError = physical.FiscalError
		var totalRetired [3]float64
		for i, h := range p.Holders {
			next := &result.Next.Countries[c].Holders[i]
			cuts := investmentCuts(h.Allocation, w.rows[i])
			gains := [3]float64{}
			totalGain := 0.
			for d := 0; d < 3; d++ {
				gains[d] = math.Max(w.rows[i][d]-h.Allocation[d], 0)
				totalGain += gains[d]
				r.AttachmentCost[i] += attachment * cuts[d] * h.OwnInvestment[d]
			}
			var movable [3]float64
			for d := 0; d < 3; d++ {
				for stock := 0; stock < 3; stock++ {
					displaced := h.Assets[d][stock] * cuts[d]
					retired := specificity * displaced
					w.retiredByDirection[i][d][stock] = retired
					receipt.RetiredAssets[i][stock] += retired
					totalRetired[stock] += retired
					movable[stock] += displaced - retired
					next.Assets[d][stock] = h.Assets[d][stock] - displaced
				}
			}
			for d := 0; d < 3; d++ {
				for stock := 0; stock < 3; stock++ {
					if totalGain > 0 {
						next.Assets[d][stock] += movable[stock] * gains[d] / totalGain
					}
					next.Assets[d][stock] *= retention[stock]
					if stock == EconK {
						next.Assets[d][stock] += m.Economy.Country[c][EconOrdinary] * physical.Y[c] * m.Economy.Country[c][EconPPP] * w.rows[i][d]
					}
					if w.totalQuality > 0 {
						next.Assets[d][stock] += physical.NewProductive[c][stock] * w.qualityRows[i][d] / w.totalQuality
					}
				}
			}
			receipt.AssetWriteoffValue[i] = investmentAssetValue(receipt.RetiredAssets[i], m.Economy.Country[c], m.Economy.Constants)
			for d := 0; d < 3; d++ {
				autoCut := math.Max(a.Autonomy[i]*h.Allocation[d]-w.autonomous[i][d], 0)
				commonCut := math.Max((1-a.Autonomy[i])*h.Allocation[d]-w.central[i][d], 0)
				if autoCut+commonCut > 0 {
					receipt.AutonomousAssetWriteoffValue[i] += investmentAssetValue(w.retiredByDirection[i][d], m.Economy.Country[c], m.Economy.Constants) * autoCut / (autoCut + commonCut)
				}
			}
			next.Allocation = w.rows[i]
			next.Autonomy = a.Autonomy[i]
			next.ProgramFunding = receipt.ProgramFunding[i]
			for stock := 0; stock < 5; stock++ {
				weight, autoWeight, total := w.qualityMass[i], w.autoQualityMass[i], w.totalQuality
				if stock == EconD || stock == EconF {
					weight *= h.Competence
					autoWeight *= h.Competence
					total = w.totalCompetence
				}
				if total > 0 {
					receipt.NewProductive[i][stock] = physical.NewProductive[c][stock] * weight / total
					receipt.AutonomousProductive[i][stock] = physical.NewProductive[c][stock] * autoWeight / total
				}
			}
			if w.totalExecution > 0 {
				r.Invested[i] = physical.J[c] * w.executedMass[i] / w.totalExecution
				r.AutonomousInvested[i] = physical.J[c] * w.autoMass[i] / w.totalExecution
				for d := 0; d < 3; d++ {
					r.InvestedByDirection[i][d] = physical.J[c] * w.funded[i][d] / w.totalExecution
					commonSpent := physical.J[c] * receipt.CentralExecution * w.central[i][d] / w.totalExecution
					r.CentralInvestedByDirection[d] += commonSpent
					commonRenewal := a.CentralApproved && !r.VetoBlocked && (a.RenewPrograms || a.CentralMove > 0) && commonSpent > 0
					autonomousRenewal := a.OwnMove[i] > 0 && physical.J[c]*w.autonomous[i][d]/w.totalExecution > 0
					if commonRenewal {
						result.Next.Countries[c].ProgramAuthors[d] = p.Holders[p.Leader].Person
					}
					if p.Rule.Rights.Ts > 0 && (commonRenewal || autonomousRenewal) {
						next.Expiry[d] = s.Year + p.Rule.Rights.Ts
					}
				}
			}
		}
		for stock := 0; stock < 3; stock++ {
			result.Next.Economy.Stocks[c][stock] -= retention[stock] * totalRetired[stock]
			if !econFinite(result.Next.Economy.Stocks[c][stock]) || result.Next.Economy.Stocks[c][stock] < 0 {
				return InvestmentResult{}, fmt.Errorf("old asset retirement exceeds physical stock")
			}
		}
		r.GDP = EconomicOutput(result.Next.Economy, c, s.Year+1, &m.Economy)
		if !econFinite(r.GDP) || r.GDP <= 0 {
			return InvestmentResult{}, fmt.Errorf("invalid completed post-execution GDP")
		}
		result.Next.Countries[c].LastGDP = r.GDP
		result.Next.Countries[c].Transparency = a.Transparency
		followerMass, ownMass := 0., 0.
		result.Next.Follows[c] = make([]bool, n)
		for i := 0; i < n; i++ {
			productiveValue := func(v [5]float64) float64 {
				return v[EconK]/m.Economy.Country[c][EconPPP] + v[EconH]*m.Economy.Constants[EconFloor] + v[EconE]*m.Economy.Country[c][EconEC] + v[EconD]*m.Economy.Constants[EconResearchCost]/m.Economy.Country[c][EconPPP] + r.GDP*v[EconF]/result.Next.Economy.Stocks[c][EconF]
			}
			if r.Invested[i] > 0 {
				r.Returns[i] = (productiveValue(receipt.NewProductive[i]) - receipt.AssetWriteoffValue[i]) / r.Invested[i]
			}
			if r.AutonomousInvested[i] > 0 {
				r.AutonomousReturns[i] = (productiveValue(receipt.AutonomousProductive[i]) - receipt.AutonomousAssetWriteoffValue[i]) / r.AutonomousInvested[i]
				r.Followers[i] = a.OwnFollows[i]
				if a.OwnFollows[i] {
					followerMass += r.AutonomousInvested[i]
				} else {
					ownMass += r.AutonomousInvested[i]
				}
			}
			if !econFinite(r.Returns[i]) || !econFinite(r.AutonomousReturns[i]) || !econFinite(r.AttachmentCost[i]) {
				return InvestmentResult{}, fmt.Errorf("nonfinite attributed realized return or attachment cost")
			}
			// Allegiance is the person's current belief/action draw, even when
			// there is no autonomous experiment. Experiment partitions above
			// still require positive funded resources and do not invent data.
			next := &result.Next.Countries[c].Holders[i]
			next.LastReturn = r.Returns[i]
			next.LastInvested = r.Invested[i]
			next.LastFollowed = a.OwnFollows[i]
			result.Next.Follows[c][i] = a.OwnFollows[i]
		}
		if err := extendedInvestmentOutcomes(p, a, w, physical, &result.Next.Countries[c], r, m, c, s.Year, specificity, attachment); err != nil {
			return InvestmentResult{}, err
		}
		result.Next.ComparisonAvailable[c] = followerMass > 0 && ownMass > 0
		if r.ExtendedAutonomousInvested != nil {
			var f, o Extended
			for i, v := range r.ExtendedAutonomousInvested {
				if a.OwnFollows[i] {
					f = f.Add(v)
				} else {
					o = o.Add(v)
				}
			}
			result.Next.ComparisonAvailable[c] = f.Positive() && o.Positive()
		}
		// Surviving OLD grants/rents are senior. Previously prefunded promised
		// compensation is next; newly restored grant increments are junior.
		oldPrograms, oldRents, newPrograms := make([]float64, n), make([]float64, n), make([]float64, n)
		oldDemand, newDemand, compTotal := 0., 0., 0.
		for i := range p.Holders {
			receipt.ProgramRequested[i] = investmentGrant(result.Next.Countries[c].Holders[i], w.rows[i], result.Next.Countries[c], s.Year, lower)
			if w.extended != nil {
				receipt.ProgramRequested[i] = extendedGrant(result.Next.Countries[c].Holders[i], w.extended.rows[i], result.Next.Countries[c], s.Year, lower).Float64()
			}
			receipt.RentRequested[i] = w.funding.Rents[i]
			oldPrograms[i] = math.Min(receipt.ProgramRequested[i], w.funding.Programs[i])
			oldRents[i] = w.funding.Rents[i]
			newPrograms[i] = math.Max(receipt.ProgramRequested[i]-w.funding.Programs[i], 0)
			oldDemand += oldPrograms[i] + oldRents[i]
			newDemand += newPrograms[i]
			compTotal += w.compensations[i]
		}
		oldRatio := 1.
		if oldDemand > 0 {
			oldRatio = math.Min(1, physical.C[c]/oldDemand)
		}
		oldPaid := oldDemand * oldRatio
		remaining := math.Max(physical.C[c]-oldPaid, 0)
		if compTotal > remaining+1e-10*math.Max(1, physical.C[c]) {
			return InvestmentResult{}, fmt.Errorf("approved compensation is not prefunded after old commitments")
		}
		remaining = math.Max(remaining-compTotal, 0)
		newRatio := 1.
		if newDemand > 0 {
			newRatio = math.Min(1, remaining/newDemand)
		}
		for i := 0; i < n; i++ {
			receipt.ProgramReceived[i] = oldRatio*oldPrograms[i] + newRatio*newPrograms[i]
			receipt.RentReceived[i] = oldRatio * oldRents[i]
			receipt.CompensationReceived[i] = w.compensations[i]
			r.ProgramTotal += receipt.ProgramReceived[i]
			r.RentTotal += receipt.RentReceived[i]
			r.CompensationTotal += w.compensations[i]
			receipt.ProgramShortfall[i] = math.Max(receipt.ProgramRequested[i]-receipt.ProgramReceived[i], 0)
			receipt.RentShortfall[i] = math.Max(receipt.RentRequested[i]-receipt.RentReceived[i], 0)
		}
		cashSum := 0.
		var assetTotals [3]float64
		control := 0.
		for i, h := range p.Holders {
			receipt.BaseCash[i] = holderControlProduct(h, physical.C[c])
			// These are a decomposition of BaseCash, not a second payment.
			// The same immutable owners/control at execution fund both levies
			// and receive only the actually paid domestic creditor cash.
			fiscal := physical.Funding[c]
			receipt.DebtLevyBaseCash[i] = holderControlProduct(h, fiscal.PreDebtCash)
			receipt.DebtLevy[i] = holderControlProduct(h, fiscal.Levy)
			receipt.DebtReceived[i] = holderControlProduct(h, fiscal.ServicePaid)
			refund := physical.B[c] - physical.O[c] - physical.T[c] - physical.J[c]
			receipt.ProjectCashReturned[i] = holderControlProduct(h, physical.T[c]+refund)
			decomposed := receipt.DebtLevyBaseCash[i] - receipt.DebtLevy[i] + receipt.DebtReceived[i] + receipt.ProjectCashReturned[i]
			if !econFinite(decomposed) || math.Abs(decomposed-receipt.BaseCash[i]) > 1e-10*math.Max(1, physical.Y[c]) {
				return InvestmentResult{}, fmt.Errorf("owner debt cash decomposition failed")
			}
			receipt.CompensationLevy[i] = holderControlProduct(h, r.CompensationTotal)
			receipt.ProgramLevy[i] = holderControlProduct(h, r.ProgramTotal)
			receipt.RentLevy[i] = holderControlProduct(h, r.RentTotal)
			r.Cash[i] = receipt.BaseCash[i] - receipt.CompensationLevy[i] - receipt.ProgramLevy[i] - receipt.RentLevy[i] + receipt.CompensationReceived[i] + receipt.ProgramReceived[i] + receipt.RentReceived[i]
			if !econFinite(r.Cash[i]) || r.Cash[i] < -1e-10*math.Max(1, physical.C[c]) {
				return InvestmentResult{}, fmt.Errorf("funded transfers created an invalid owner cash balance")
			}
			if r.Cash[i] < 0 {
				r.Cash[i] = 0
			}
			cashSum += r.Cash[i]
			control += h.Control
			for _, row := range result.Next.Countries[c].Holders[i].Assets {
				for stock, v := range row {
					assetTotals[stock] += v
				}
			}
		}
		r.FiscalError = math.Max(r.FiscalError, math.Abs(cashSum-physical.C[c])/math.Max(1, physical.Y[c]))
		r.ControlError = math.Abs(control - 1)
		for stock := 0; stock < 3; stock++ {
			r.AssetError = math.Max(r.AssetError, math.Max(assetTotals[stock]-result.Next.Economy.Stocks[c][stock], 0)/math.Max(1, result.Next.Economy.Stocks[c][stock]))
		}
		if r.FiscalError > 1e-10 || r.ControlError > 1e-12 || r.AssetError > 1e-12 {
			return InvestmentResult{}, fmt.Errorf("investment ownership/cash invariant failed")
		}
		if err = result.Next.Countries[c].ValidateAgainstPhysical([3]float64{result.Next.Economy.Stocks[c][EconK], result.Next.Economy.Stocks[c][EconH], result.Next.Economy.Stocks[c][EconE]}); err != nil {
			return InvestmentResult{}, err
		}
	}
	result.Physical.Next = result.Next.Economy
	return result, nil
}
