package main

import "fmt"

// SimulationModel contains frozen inputs. None of its economic schedules or
// normalization coefficients is inferred from an institutional winner.
type SimulationModel struct {
	Economy              EconomyModel
	Parameters           map[string]float64
	Normalization        UtilityNormalization
	WorldID              string
	Years                int
	MechanismMask        uint8
	OffTrust             float64
	LeaderPerfect        bool
	LeaderPerfectCountry int
}

func (m *SimulationModel) Param(name string) float64 { return m.Parameters[name] }

type SimulationState struct {
	ExtendedAutonomousInvested map[int][]Extended `json:",omitempty"`
	history                    [3]countryHistory  // persistent, observer-owned information prefixes
	Year                       int
	Economy                    Economy
	Countries                  [3]PoliticalCountry
	// Numerical transfer residuals are diagnostic state, never an observation.
	LastControlTransfers [3]ControlTransferAudit
	// PerceivedOptimal is used only in explicitly sampled subjective planning
	// worlds. Actual execution always sets this to the current true oracle.
	PerceivedOptimal  [3][3]float64
	CourseChanged     [3]bool
	Reports           [3][][]float64
	ObservedAdvantage [3][]float64
	// The prepared private reports/advice packet belongs to this Person,
	// not to whichever head may later occupy the same ownership row.
	PreparedObserverPersons [3][]uint64
	ComparisonAvailable     [3]bool
	Follows                 [3][]bool
	LastAutonomousReturns   [3][]float64
	LastAutonomousInvested  [3][]float64
	// Historical experiment identity and category do not change when a new
	// person takes over the same ownership row after execution.
	LastAutonomousPersons                      [3][]uint64
	LastAutonomousFollowers                    [3][]bool
	BeliefObserverCountry, BeliefObserverActor int
}

func simulationCopySlice[T any](v []T) []T {
	if v == nil {
		return nil
	}
	out := make([]T, len(v))
	copy(out, v)
	return out
}

func (s SimulationState) Clone() SimulationState {
	if s.ExtendedAutonomousInvested != nil {
		copied := map[int][]Extended{}
		for c, v := range s.ExtendedAutonomousInvested {
			copied[c] = simulationCopySlice(v)
		}
		s.ExtendedAutonomousInvested = copied
	}
	for c := 0; c < 3; c++ {
		s.Countries[c] = s.Countries[c].Clone()
		s.LastControlTransfers[c].UsageSubnormalResiduals = simulationCopySlice(s.LastControlTransfers[c].UsageSubnormalResiduals)
		reports := s.Reports[c]
		s.Reports[c] = simulationCopySlice(reports)
		for i, row := range reports {
			s.Reports[c][i] = simulationCopySlice(row)
		}
		s.ObservedAdvantage[c] = simulationCopySlice(s.ObservedAdvantage[c])
		s.PreparedObserverPersons[c] = simulationCopySlice(s.PreparedObserverPersons[c])
		s.Follows[c] = simulationCopySlice(s.Follows[c])
		s.LastAutonomousReturns[c] = simulationCopySlice(s.LastAutonomousReturns[c])
		s.LastAutonomousInvested[c] = simulationCopySlice(s.LastAutonomousInvested[c])
		s.LastAutonomousPersons[c] = simulationCopySlice(s.LastAutonomousPersons[c])
		s.LastAutonomousFollowers[c] = simulationCopySlice(s.LastAutonomousFollowers[c])
	}
	return s
}

type InvestmentAction struct {
	Autonomy        []float64
	Transparency    float64
	OwnMove         []float64
	OwnTargets      [][3]float64
	OwnFollows      []bool
	CentralMove     float64
	CentralTarget   [3]float64
	CentralApproved bool
	RenewPrograms   bool
	// Payments are nominal receipts funded by a proportional control levy.
	// Approval is checked by the political decision layer under current rules.
	Compensations []float64
}

type InvestmentCountryResult struct {
	ExtendedInvested, ExtendedAutonomousInvested   []Extended    `json:",omitempty"`
	ExtendedInvestedByDirection                    [][3]Extended `json:",omitempty"`
	ExtendedCentralInvestedByDirection             *[3]Extended  `json:",omitempty"`
	Ledger                                         InvestmentLedgerReceipt
	Cash                                           []float64
	AttachmentCost                                 []float64
	Returns                                        []float64
	Invested                                       []float64
	InvestedByDirection                            [][3]float64
	CentralInvestedByDirection                     [3]float64
	Followers                                      []bool
	AutonomousInvested                             []float64
	AutonomousReturns                              []float64
	GDP                                            float64
	Budget, ProjectSpending, Overhead, Consumption float64
	FiscalError, ControlError, AssetError          float64
	Resistance, AlignmentGap                       float64
	VetoBlocked                                    bool
	CompensationTotal, RentTotal, ProgramTotal     float64
}
type InvestmentResult struct {
	Next      SimulationState
	Countries [3]InvestmentCountryResult
	Physical  EconomicStep
}

// Executed political moves are a separate stage after investment. A rule is
// never amended as a side effect of allocation or record splitting.
type PowerMove struct {
	Kind               string
	Proposer, Target   int
	NewRule            Institution
	Members            []bool
	Baseline, Proposed []float64
}

type CountryAnnualDecision struct {
	Investment InvestmentAction
	Power      PowerMove
}

func DefaultInvestmentAction(s PoliticalCountry) InvestmentAction {
	n := len(s.Holders)
	a := InvestmentAction{Autonomy: make([]float64, n), OwnMove: make([]float64, n), OwnTargets: make([][3]float64, n), OwnFollows: make([]bool, n), Compensations: make([]float64, n), Transparency: s.Transparency, CentralTarget: s.Oracle, CentralApproved: true}
	for i, h := range s.Holders {
		a.Autonomy[i] = h.Autonomy
		a.OwnTargets[i] = investmentDecisionPublicTarget(s, i)
	}
	return a
}

func InitializeSimulation(initial Economy, widths [3]int, rules [3]Institution, m *SimulationModel, address RandomAddress) (SimulationState, error) {
	if m == nil || m.Economy.N != 3 || m.Years != 60 {
		return SimulationState{}, fmt.Errorf("v11 requires three countries and a60-year report")
	}
	if m.Normalization != FrozenUtilityNormalization() {
		return SimulationState{}, fmt.Errorf("one approved common monetary numeraire required")
	}
	out := SimulationState{Economy: initial, BeliefObserverCountry: -1, BeliefObserverActor: -1}
	for c := 0; c < 3; c++ {
		if err := rules[c].Validate(); err != nil {
			return out, err
		}
		address.Country = c
		p, err := InitializePoliticalCountry(widths[c], .25, 0, m.Parameters, address, [3]float64{initial.Stocks[c][EconK], initial.Stocks[c][EconH], initial.Stocks[c][EconE]})
		if err != nil {
			return out, err
		}
		p.Rule = rules[c]
		p.Transparency = p.Rule.Rights.OMin
		p.LastGDP = m.Economy.Country[c][EconGDP]
		for i := range p.Holders {
			p.Holders[i].Autonomy = p.Rule.Rights.AMin
			if p.Rule.Rights.Ts > 0 {
				for d := 0; d < 3; d++ {
					p.Holders[i].Expiry[d] = p.Rule.Rights.Ts
				}
			}
			if m.MechanismMask&2 == 0 {
				p.Holders[i].Trust = m.OffTrust
				p.Holders[i].Competence = 1
				p.Holders[i].BaseCompetence = 1
				p.Holders[i].Loyalty = .5
			}
		}
		if m.MechanismMask&1 == 0 {
			p.AutonomyDisabled = true
			for i := range p.Holders {
				p.Holders[i].Autonomy = 0
			}
		}
		out.Countries[c] = p
		out.PerceivedOptimal[c] = p.Oracle
		n := len(p.Holders)
		out.Reports[c] = make([][]float64, n)
		for i := range out.Reports[c] {
			out.Reports[c][i] = make([]float64, n)
		}
		out.ObservedAdvantage[c] = make([]float64, n)
		out.Follows[c] = make([]bool, n)
		out.PreparedObserverPersons[c] = make([]uint64, n)
		out.LastAutonomousReturns[c] = make([]float64, n)
		out.LastAutonomousInvested[c] = make([]float64, n)
		out.LastAutonomousPersons[c] = make([]uint64, n)
		out.LastAutonomousFollowers[c] = make([]bool, n)
		for i, h := range p.Holders {
			out.LastAutonomousPersons[c][i] = h.Person
			out.PreparedObserverPersons[c][i] = h.Person
		}
	}
	return out, nil
}
