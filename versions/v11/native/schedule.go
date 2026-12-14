package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
)

const InheritedEconomicScheduleContract = "ai-race-v11/inherited-infinite-economic-schedules/1"

// The law is inherited from versions/v7/economy.py and the v10_width input
// builder. Binding it is explicit; a finite fixture never gains an invented
// future. Existing serialized rows remain authoritative bit for bit.
type EconomicScheduleContract struct {
	ID                                                       string
	Supply0, SupplyLogGrowth, GrowthLogGrowth, GridLogGrowth float64
	Grid0                                                    [3]float64
}

type EconomicScheduleRow struct {
	Supply, Growth float64
	GridCap        [3]float64
}

type EconomicScheduleReceipt struct {
	Contract, FrozenInputSHA256 string
	FrozenYears                 int
	Formula                     string
}

func BindInheritedEconomicSchedules(m EconomyModel) (EconomyModel, EconomicScheduleReceipt, error) {
	var receipt EconomicScheduleReceipt
	if m.N != 3 || len(m.Supply) < 1 || len(m.GridCap) != len(m.Supply) || len(m.Growth) != len(m.Supply)+1 || m.Schedule != nil {
		return m, receipt, fmt.Errorf("binding requires the original unbound three-country schedule prefix and terminal growth row")
	}
	contract := EconomicScheduleContract{ID: InheritedEconomicScheduleContract, Supply0: 6, SupplyLogGrowth: .06, GrowthLogGrowth: .01, GridLogGrowth: .02}
	for c := range contract.Grid0 {
		contract.Grid0[c] = .025 * m.Country[c][9] / 8.76
	}
	// Validate the declared inherited law, never estimate a new growth trend
	// from outcomes or normalize by a country's own realized growth.
	close := func(actual, expected float64) bool {
		return econFinite(actual) && actual > 0 && math.Abs(actual-expected) <= 1e-12*expected
	}
	for year, value := range m.Growth {
		if !close(value, math.Exp(.01*float64(year))) {
			return m, receipt, fmt.Errorf("frozen growth row%d violates the inherited law", year)
		}
	}
	for year, value := range m.Supply {
		if !close(value, 6*math.Exp(.06*float64(year))) {
			return m, receipt, fmt.Errorf("frozen supply row%d violates the inherited law", year)
		}
		for c, grid := range m.GridCap[year] {
			if !close(grid, contract.Grid0[c]*math.Exp(.02*float64(year))) {
				return m, receipt, fmt.Errorf("frozen grid row%d country%d violates the inherited law", year, c)
			}
		}
	}
	raw, err := json.Marshal(m)
	if err != nil {
		return m, receipt, err
	}
	digest := sha256.Sum256(raw)
	receipt = EconomicScheduleReceipt{Contract: InheritedEconomicScheduleContract, FrozenInputSHA256: hex.EncodeToString(digest[:]), FrozenYears: len(m.Supply), Formula: "supply=6*exp(.06*t); growth=exp(.01*t); grid=.025*power*exp(.02*t)/8.76; t is global year"}
	m.Constants = simulationCopySlice(m.Constants)
	m.Supply = simulationCopySlice(m.Supply)
	m.Growth = simulationCopySlice(m.Growth)
	m.GridCap = simulationCopySlice(m.GridCap)
	m.Schedule = &contract
	return m, receipt, nil
}

func economicScheduleContract(m *EconomyModel) (*EconomicScheduleContract, error) {
	if m == nil || m.Schedule == nil {
		return nil, fmt.Errorf("no explicit infinite schedule contract")
	}
	s := m.Schedule
	if s.ID != InheritedEconomicScheduleContract || s.Supply0 != 6 || s.SupplyLogGrowth != .06 || s.GrowthLogGrowth != .01 || s.GridLogGrowth != .02 {
		return nil, fmt.Errorf("invalid inherited schedule contract")
	}
	for c, value := range s.Grid0 {
		if !econFinite(value) || value <= 0 || value != .025*m.Country[c][9]/8.76 {
			return nil, fmt.Errorf("invalid inherited grid origin")
		}
	}
	return s, nil
}

func economicGrowthAt(m *EconomyModel, year int) (float64, error) {
	if m == nil || year < 0 {
		return 0, fmt.Errorf("invalid economic schedule year")
	}
	if year < len(m.Growth) {
		value := m.Growth[year]
		if !econFinite(value) || value <= 0 {
			return 0, fmt.Errorf("invalid frozen growth row")
		}
		return value, nil
	}
	s, err := economicScheduleContract(m)
	if err != nil {
		return 0, err
	}
	value := math.Exp(s.GrowthLogGrowth * float64(year))
	if !econFinite(value) || value <= 0 {
		return 0, fmt.Errorf("global growth year%d exceeds binary64 range; no horizon truncation applied", year)
	}
	return value, nil
}

func EconomicScheduleAt(m *EconomyModel, year int) (EconomicScheduleRow, error) {
	var row EconomicScheduleRow
	growth, err := economicGrowthAt(m, year)
	if err != nil {
		return row, err
	}
	row.Growth = growth
	if year < len(m.Supply) && year < len(m.GridCap) {
		row.Supply, row.GridCap = m.Supply[year], m.GridCap[year]
	} else {
		s, err := economicScheduleContract(m)
		if err != nil {
			return row, err
		}
		row.Supply = s.Supply0 * math.Exp(s.SupplyLogGrowth*float64(year))
		for c := range row.GridCap {
			row.GridCap[c] = s.Grid0[c] * math.Exp(s.GridLogGrowth*float64(year))
		}
	}
	if !econFinite(row.Supply) || row.Supply <= 0 {
		return row, fmt.Errorf("global supply year%d exceeds binary64 range or is invalid; no horizon truncation applied", year)
	}
	for _, v := range row.GridCap {
		if !econFinite(v) || v < 0 {
			return row, fmt.Errorf("invalid global grid row%d", year)
		}
	}
	return row, nil
}
