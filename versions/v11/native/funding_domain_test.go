package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
)

type debtProbeWorld struct {
	ID         string             `json:"id"`
	Parameters map[string]float64 `json:"parameters"`
	VectorSHA  string             `json:"vector_sha256"`
}
type debtProbeFunding struct {
	Country                                                                     int
	GDP, OldDomestic, OldExternal, BaseBudget, DomesticService, ExternalService float64
	BorrowingRoom, NewDomestic, NetProjectEnvelope                              float64
	NationalResourcesAfterOrdinary, ResourcesAfterOrdinaryAndDebtService        float64
	HouseholdCashBeforeUnfundedProjectTopup                                     float64
}
type debtProbeYear struct {
	Year                                 int
	Prepared                             SimulationState
	Actions                              [3]InvestmentAction
	Funding                              [3]debtProbeFunding
	EndEconomy                           *Economy `json:",omitempty"`
	ActualGDP, ActualConsumption         [3]float64
	Error                                string `json:",omitempty"`
	LegalFiniteGridActions               bool
	TargetsAreFrozenOwnOrCurrentOracle   bool
	PowerRetentionHasNoMandatoryElection bool
}
type debtProbeReceipt struct {
	Schema, Interpretation, EconomicSHA, WorldsSHA string
	SourceHashes                                   map[string]string
	World                                          debtProbeWorld
	Address                                        RandomAddress
	Rules                                          [3]Institution
	Initial                                        SimulationState
	RetainedYears, SearchedAddressesPerWorld       int
	ExactReplay                                    bool
	Years                                          []debtProbeYear
}

func debtProbeSHA(raw []byte) string { h := sha256.Sum256(raw); return hex.EncodeToString(h[:]) }
func debtProbeFundingAt(s SimulationState, m *SimulationModel, c int) debtProbeFunding {
	constants := m.Economy.Constants
	old := s.Economy.Stocks[c]
	r := debtProbeFunding{Country: c, GDP: EconomicOutput(s.Economy, c, s.Year, &m.Economy), OldDomestic: old[EconLD], OldExternal: old[EconLE]}
	r.BaseBudget = constants[EconFund] * r.GDP
	r.DomesticService = (constants[EconRD] + constants[EconAmort]) * old[EconLD]
	r.ExternalService = (constants[EconRE] + constants[EconAmort]) * old[EconLE]
	r.BorrowingRoom = math.Max(constants[EconDebtCap]*r.GDP-(1-constants[EconAmort])*(old[EconLD]+old[EconLE]), 0)
	r.NewDomestic = math.Min(r.BaseBudget, r.BorrowingRoom)
	r.NetProjectEnvelope = r.BaseBudget + r.NewDomestic - r.DomesticService - r.ExternalService
	r.NationalResourcesAfterOrdinary = (1-m.Economy.Country[c][EconOrdinary])*r.GDP - r.ExternalService
	r.ResourcesAfterOrdinaryAndDebtService = (1-m.Economy.Country[c][EconOrdinary])*r.GDP - r.DomesticService - r.ExternalService
	r.HouseholdCashBeforeUnfundedProjectTopup = (1-m.Economy.Country[c][EconOrdinary])*r.GDP - r.BaseBudget - r.NewDomestic + r.DomesticService
	return r
}

func debtProbeCheckLegal(before, initial SimulationState, actions [3]InvestmentAction, retained int) error {
	for c, p := range before.Countries {
		if p.Rule.Family() != "T" || p.Rule.Power.Te != 0 || p.EmergencyRemaining != 0 || p.EmergencyCaptured {
			return fmt.Errorf("power-retention history has an unhandled mandatory turnover")
		}
		a := actions[c]
		if err := investmentValidateAction(p, a, true); err != nil {
			return err
		}
		if !a.CentralApproved || a.CentralMove != 0 || a.RenewPrograms || a.CentralTarget != p.Oracle || a.Transparency != p.Transparency {
			return fmt.Errorf("stress schedule changed the common program or institutional action")
		}
		for i, h := range p.Holders {
			if h.ID != initial.Countries[c].Holders[i].ID || h.Person != initial.Countries[c].Holders[i].Person || h.OwnTarget != initial.Countries[c].Holders[i].OwnTarget {
				return fmt.Errorf("stress schedule manufactured identity or private plan")
			}
			if !stateGrid(a.Autonomy[i], 0, .25, .5, .75, 1) || !stateGrid(a.OwnMove[i], 0, .25, .5, .75, 1) || a.Compensations[i] != 0 {
				return fmt.Errorf("stress action is outside the declared finite grid or has a payment")
			}
			target := h.OwnTarget
			if before.Follows[c][i] {
				target = p.Oracle
			}
			if a.OwnTargets[i] != target || a.OwnFollows[i] != before.Follows[c][i] {
				return fmt.Errorf("stress action did not use its actual addressed own/oracle choice")
			}
			if before.Year < retained {
				if a.OwnMove[i] != 0 {
					return fmt.Errorf("warmup did not retain allocation")
				}
			} else if a.Autonomy[i] != 1 || a.OwnMove[i] != 1 {
				return fmt.Errorf("post-warmup action differs from declared stress schedule")
			}
		}
	}
	return nil
}

// This is an existence probe, not a statistical study or a policy optimizer.
// Every action is on the declared finite grid. No counterfactual own targets,
// fabricated oracle directions, altered debt, or forced advice draws are used.
// The adverse path may be unattractive to any optimizing player; a total game
// still needs an explicit rule for every legally reachable off-policy history.
func TestReachableProjectEnvelopeDeficit(t *testing.T) {
	source := os.Getenv("V11_DEBT_SOURCE")
	if source == "" {
		source = filepath.Clean("../../..")
	}
	output := os.Getenv("V11_DEBT_RECEIPT")
	if output == "" {
		output = filepath.Join(t.TempDir(), "reachable-deficit.json")
	}
	economicRaw, err := os.ReadFile(filepath.Join(source, "versions/v11/inputs/economic-input.json"))
	if err != nil {
		t.Fatal(err)
	}
	worldsRaw, err := os.ReadFile(filepath.Join(source, "versions/v11/worlds.json"))
	if err != nil {
		t.Fatal(err)
	}
	var economic struct {
		Initial Economy      `json:"initial"`
		Model   EconomyModel `json:"model"`
	}
	if err = json.Unmarshal(economicRaw, &economic); err != nil {
		t.Fatal(err)
	}
	var worlds struct {
		Populations struct {
			Confirmation []debtProbeWorld `json:"confirmation"`
		} `json:"populations"`
	}
	if err = json.Unmarshal(worldsRaw, &worlds); err != nil {
		t.Fatal(err)
	}
	hashes := map[string]string{}
	for _, name := range []string{"economy.go", "execution.go", "mechanisms.go", "model.go", "state.go", "utility.go", "dynamics.go"} {
		raw, e := os.ReadFile(filepath.Join(source, "versions/v11/native", name))
		if e != nil {
			t.Fatal(e)
		}
		hashes[name] = debtProbeSHA(raw)
	}
	rule := Institution{Power: PowerRuleSpec{S: .3, R: 0, Te: 0, Selector: "all_holders"}, Rights: RightsRuleSpec{QA: .67, Blocker: "none"}}
	rules := [3]Institution{rule, rule, rule}
	const retained = 8
	const addresses = 128
	requestedWorld, requestedPath := os.Getenv("V11_DEBT_WORLD"), os.Getenv("V11_DEBT_PATH")
	if requestedWorld == "" && requestedPath == "" {
		requestedWorld, requestedPath = "c022", "2"
	}
	exact := requestedWorld != "" || requestedPath != ""
	firstPath, lastPath := 0, addresses
	order := []string{"c016", "c000", "c003", "c010", "c018", "c022", "c025", "c044", "c048", "c059"}
	if exact {
		if requestedWorld == "" || requestedPath == "" {
			t.Fatal("exact replay requires BOTH V11_DEBT_WORLD and V11_DEBT_PATH")
		}
		number, e := strconv.ParseUint(requestedPath, 10, 31)
		if e != nil {
			t.Fatal("invalid exact replay path", e)
		}
		firstPath, lastPath = int(number), int(number)+1
		order = []string{requestedWorld}
	}
	searched := 0
	for _, wanted := range order {
		var world debtProbeWorld
		found := false
		for _, w := range worlds.Populations.Confirmation {
			if w.ID == wanted {
				world = w
				found = true
				break
			}
		}
		if !found {
			t.Fatalf("frozen world %s missing", wanted)
		}
		params := map[string]float64{}
		for k, v := range world.Parameters {
			params[k] = v
		}
		params["compensation_cap_fraction"] = .1
		model := SimulationModel{Economy: economic.Model, Parameters: params, Normalization: FrozenUtilityNormalization(), WorldID: world.ID, Years: 60, MechanismMask: 63, LeaderPerfectCountry: -1}
		for path := firstPath; path < lastPath; path++ {
			address := RandomAddress{Namespace: "v11/legal-project-funding-support-check", World: world.ID, Path: uint64(path)}
			s, e := InitializeSimulation(economic.Initial, [3]int{4, 4, 4}, rules, &model, address)
			if e != nil {
				t.Fatal(e)
			}
			receipt := debtProbeReceipt{Schema: "v11-reachable-project-envelope-deficit/1", Interpretation: "Admissible addressed stress-action history; no claim of probability, optimizing choice, or aggregate insolvency. No model output is produced after the funding failure.", EconomicSHA: debtProbeSHA(economicRaw), WorldsSHA: debtProbeSHA(worldsRaw), SourceHashes: hashes, World: world, Address: address, Rules: rules, Initial: s.Clone(), RetainedYears: retained, SearchedAddressesPerWorld: lastPath - firstPath, ExactReplay: exact}
			for year := 0; year < 60; year++ {
				address.Year = year
				before, e := PrepareSimulationYear(s, &model, address)
				if e != nil {
					t.Fatal(e)
				}
				row := debtProbeYear{Year: year, Prepared: before.Clone()}
				for c := 0; c < 3; c++ {
					a := DefaultInvestmentAction(before.Countries[c])
					for i, h := range before.Countries[c].Holders {
						a.OwnFollows[i] = before.Follows[c][i]
						a.OwnTargets[i] = h.OwnTarget
						if a.OwnFollows[i] {
							a.OwnTargets[i] = before.Countries[c].Oracle
						}
						// Full autonomy is a legal leader choice. A holder may
						// retain during warmup or fully adopt its chosen plan.
						if year >= retained {
							a.Autonomy[i] = 1
							a.OwnMove[i] = 1
						}
					}
					row.Actions[c] = a
					row.Funding[c] = debtProbeFundingAt(before, &model, c)
				}
				if e = debtProbeCheckLegal(before, receipt.Initial, row.Actions, retained); e != nil {
					t.Fatalf("invalid stress action world=%s path=%d year=%d: %v", world.ID, path, year, e)
				}
				row.LegalFiniteGridActions, row.TargetsAreFrozenOwnOrCurrentOracle, row.PowerRetentionHasNoMandatoryElection = true, true, true
				inv, e := ExecuteInvestments(before, row.Actions, &model, address)
				if e != nil {
					if !strings.Contains(e.Error(), "negative/nonfinite net budget") {
						t.Fatalf("unexpected error world=%s path=%d year=%d: %v", world.ID, path, year, e)
					}
					row.Error = e.Error()
					receipt.Years = append(receipt.Years, row)
					raw, e := json.MarshalIndent(receipt, "", "  ")
					if e != nil {
						t.Fatal(e)
					}
					raw = append(raw, '\n')
					file, e := os.OpenFile(output, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
					if e != nil {
						t.Fatal(e)
					}
					if _, e = file.Write(raw); e != nil {
						file.Close()
						t.Fatal(e)
					}
					if e = file.Close(); e != nil {
						t.Fatal(e)
					}
					t.Logf("FOUND %s path=%d failure-year=%d economic-sha=%s receipt=%s", world.ID, path, year, receipt.EconomicSHA, output)
					for _, f := range row.Funding {
						if f.NetProjectEnvelope < 0 {
							t.Logf("country=%d Y=%.17g LD=%.17g B0=%.17g serviceD=%.17g room=%.17g newD=%.17g B=%.17g resources-after-ordinary=%.17g resources-after-ordinary-and-debt-service=%.17g", f.Country, f.GDP, f.OldDomestic, f.BaseBudget, f.DomesticService, f.BorrowingRoom, f.NewDomestic, f.NetProjectEnvelope, f.NationalResourcesAfterOrdinary, f.ResourcesAfterOrdinaryAndDebtService)
						}
					}
					return
				}
				row.EndEconomy = &inv.Next.Economy
				for c := 0; c < 3; c++ {
					row.ActualGDP[c] = inv.Countries[c].GDP
					row.ActualConsumption[c] = inv.Countries[c].Consumption
				}
				receipt.Years = append(receipt.Years, row)
				s, e = FinalizeSimulationMemories(before, inv.Next, inv, &model, address, [3]int{})
				if e != nil {
					t.Fatalf("memory world=%s path=%d year=%d: %v", world.ID, path, year, e)
				}
			}
			searched++
		}
	}
	if exact {
		t.Fatalf("exact replay world=%s path=%s no longer reaches a deficit in60 years", requestedWorld, requestedPath)
	}
	t.Log(fmt.Sprintf("No deficit found in bounded probe: %d completed paths. This is not a proof of total fiscal feasibility.", searched))
}
