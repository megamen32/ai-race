package main

import (
	"bufio"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"math"
	"os"
	"runtime"
	"sort"
	"sync"
	"time"
)

var sourceRevision = "uncommitted"

type EmpiricalCountry struct {
	N            int                  `json:"n"`
	Q            []float64            `json:"q"`
	VoteQ        []float64            `json:"vote_q"`
	ActorIDs     []string             `json:"actor_ids"`
	AlternativeQ map[string][]float64 `json:"alternative_q"`
}
type EmpiricalGDP struct {
	QSix    []float64 `json:"q_six"`
	Missing float64   `json:"missing_q"`
	Rest    struct {
		ISO []string  `json:"iso3"`
		Q   []float64 `json:"q"`
	} `json:"rest"`
	AlternativeQ map[string][]float64 `json:"alternative_q"`
}
type Empirical struct {
	CountryOrder []string                    `json:"country_order"`
	Forbes       map[string]EmpiricalCountry `json:"forbes"`
	GDP          map[string]EmpiricalGDP     `json:"gdp"`
}
type ExperimentCase struct {
	ID                  string  `json:"id"`
	GDP                 string  `json:"gdp_measure"`
	Focal               string  `json:"focal"`
	Depth               int     `json:"depth"`
	Width               int     `json:"width"`
	Grouping            string  `json:"grouping"`
	World               string  `json:"world"`
	WorldLeader         string  `json:"world_leader"`
	CountryLeader       string  `json:"country_leader"`
	EqualVotes          bool    `json:"equal_votes"`
	Coverage            float64 `json:"coverage"`
	Correlation         float64 `json:"interest_correlation"`
	MissingPlayers      int     `json:"missing_players"`
	PivotalSamples      int     `json:"pivotal_samples"`
	ActionCandidates    int     `json:"action_candidates"`
	CoupGrid            int     `json:"coup_grid"`
	BlockSize           int     `json:"block_size"`
	ExactLimit          int     `json:"exact_limit"`
	ForceApprox         bool    `json:"force_approx"`
	ExactValues         bool    `json:"nonlinear_subproject_values"`
	CostPerStage        bool    `json:"cost_per_stage"`
	SmallActors         int     `json:"small_actors"`
	Trades              int     `json:"trades"`
	CourseRate          float64 `json:"course_rate"`
	GDPResourceModel    string  `json:"gdp_resource_model"`
	WealthResourceModel string  `json:"wealth_resource_model"`
	ResidualResponse    string  `json:"residual_response"`
	TraceState          bool    `json:"trace_state_digest"`
}
type Profile struct {
	ID      string `json:"id"`
	RuleIDs []int  `json:"rule_ids"`
}
type RunJob struct {
	Case     ExperimentCase `json:"case"`
	Profiles []Profile      `json:"profiles"`
	Paths    int            `json:"paths"`
	Years    int            `json:"years"`
	Seed     uint64         `json:"seed"`
	Split    string         `json:"split"`
	Workers  int            `json:"workers"`
	Data     string         `json:"data"`
	Physical string         `json:"physical"`
	Output   string         `json:"output"`
}
type Record struct {
	Years                  int             `json:"years"`
	CaseID                 string          `json:"case_id"`
	ProfileID              string          `json:"profile_id"`
	Split                  string          `json:"split"`
	Seed                   uint64          `json:"seed"`
	Path                   int             `json:"path"`
	Focal                  string          `json:"focal"`
	RuleIDs                []int           `json:"rule_ids"`
	GDP                    []float64       `json:"gdp"`
	GDPRatio               []float64       `json:"gdp_ratio"`
	HitYear                []int           `json:"hit_year"`
	Race                   []float64       `json:"race"`
	Cat                    []float64       `json:"catastrophe"`
	Will                   []float64       `json:"will"`
	WorldGDP               float64         `json:"world_gdp"`
	LevelW                 []float64       `json:"level_w"`
	NaiveProduct           float64         `json:"naive_product"`
	PathAccountingW        float64         `json:"path_accounting_w"`
	GDPAll                 []float64       `json:"gdp_all"`
	HitAll                 []int           `json:"hit_year_all"`
	RaceAll                []float64       `json:"race_all"`
	WorldCapture           bool            `json:"world_capture"`
	WorldEmergency         bool            `json:"world_emergency"`
	WorldTurnovers         int             `json:"world_turnovers"`
	WorldTransferNet       float64         `json:"world_transfer_net"`
	MaxMassError           float64         `json:"max_mass_error"`
	MaxLedgerError         float64         `json:"max_ledger_error"`
	MaxChipExcess          float64         `json:"max_chip_excess"`
	TradeNet               float64         `json:"trade_net"`
	TradeCount             int             `json:"trade_count"`
	TransferForecastError  float64         `json:"transfer_forecast_error"`
	TransferSettled        float64         `json:"transfer_settled"`
	Capture                []int           `json:"capture_nodes"`
	Emergency              []int           `json:"emergency_nodes"`
	Turnover               []int           `json:"turnovers"`
	ElapsedMS              float64         `json:"elapsed_ms"`
	ParentRefundDeviation  float64         `json:"parent_refund_deviation"`
	ParentTransferSettled  float64         `json:"parent_transfer_settled"`
	PathFactorAverage      float64         `json:"path_factor_average"`
	GateCovarianceGap      float64         `json:"gate_covariance_gap"`
	WorldFactorAverage     float64         `json:"world_factor_average"`
	UnfundedProjectCommits int             `json:"unfunded_project_commits"`
	StateDigest            string          `json:"state_digest,omitempty"`
	CourseMetrics          []CourseMetrics `json:"course_metrics"`
	AnnualGDP              []float64       `json:"annual_focal_gdp,omitempty"`
	AnnualActual           []float64       `json:"annual_actual,omitempty"`
	AnnualPlan             []float64       `json:"annual_plan,omitempty"`
	AnnualReadiness        []float64       `json:"annual_readiness,omitempty"`
	AnnualR                [][]float64     `json:"annual_r_by_level,omitempty"`
	AnnualWorldR           []float64       `json:"annual_world_r,omitempty"`
}
type runContext struct {
	job     RunJob
	data    Empirical
	model   *PhysicalModel
	initial World
	weights []float64
	iso     []string
	focal   int
	rules   []Rule
}

func fileHash(path string) string {
	b, e := os.ReadFile(path)
	if e != nil {
		return "missing"
	}
	h := sha256.Sum256(b)
	return hex.EncodeToString(h[:])
}
func prepareRun(job RunJob) (*runContext, error) {
	if job.Paths < 1 || job.Years < 1 || job.Years > 60 || len(job.Profiles) == 0 {
		return nil, fmt.Errorf("invalid run size")
	}
	c := &job.Case
	if c.GDP == "" {
		c.GDP = "nominal"
	}
	if c.Focal == "" {
		c.Focal = "USA"
	}
	if c.Depth == 0 {
		c.Depth = 1
	}
	if c.Width == 0 {
		c.Width = 5
	}
	if c.Grouping == "" {
		c.Grouping = "interest"
	}
	if c.World == "" {
		c.World = "independent"
	}
	if c.WorldLeader == "" {
		c.WorldLeader = "largest"
	}
	if c.CountryLeader == "" {
		c.CountryLeader = "weighted"
	}
	if c.Coverage == 0 {
		c.Coverage = .8
	}
	if c.MissingPlayers == 0 {
		c.MissingPlayers = 32
	}
	if c.PivotalSamples == 0 {
		c.PivotalSamples = 64
	}
	if c.CoupGrid == 0 {
		c.CoupGrid = 9
	}
	if c.BlockSize == 0 {
		c.BlockSize = 64
	}
	if c.ExactLimit == 0 {
		c.ExactLimit = 6
	}
	if c.Depth < 1 || c.Depth > 4 || c.Width < 2 || c.Width > 8 || (c.World != "independent" && c.World != "hegemon") {
		return nil, fmt.Errorf("invalid case structure")
	}
	if c.Trades < 0 || c.Trades > 1 {
		return nil, fmt.Errorf("only zero or one private deal per country-year supported")
	}
	if c.Correlation < 0 || c.Correlation > 1 || c.CourseRate < 0 {
		return nil, fmt.Errorf("invalid probability/correlation configuration")
	}
	if c.GDPResourceModel == "" {
		c.GDPResourceModel = "empirical"
	}
	if c.WealthResourceModel == "" {
		c.WealthResourceModel = "empirical"
	}
	if c.ResidualResponse == "" {
		c.ResidualResponse = "adaptive"
	}
	if c.ResidualResponse != "adaptive" && c.ResidualResponse != "project_only" {
		return nil, fmt.Errorf("unknown residual response %q", c.ResidualResponse)
	}
	b, e := os.ReadFile(job.Data)
	if e != nil {
		return nil, e
	}
	var data Empirical
	if e = json.Unmarshal(b, &data); e != nil {
		return nil, e
	}
	gd, ok := data.GDP[c.GDP]
	if !ok {
		return nil, fmt.Errorf("unknown GDP measure")
	}
	weights := append([]float64(nil), gd.QSix...)
	iso := append([]string(nil), data.CountryOrder...)
	if len(weights) != 6 || len(iso) != 6 {
		return nil, fmt.Errorf("six explicit countries required")
	}
	for i, q := range gd.Rest.Q {
		weights = append(weights, q)
		iso = append(iso, gd.Rest.ISO[i])
	}
	if c.GDPResourceModel != "empirical" {
		alternative, ok := gd.AlternativeQ[c.GDPResourceModel]
		if !ok || len(alternative) != len(weights) {
			return nil, fmt.Errorf("missing or malformed GDP alternative %q", c.GDPResourceModel)
		}
		weights = append([]float64(nil), alternative...)
	}
	for _, iso := range data.CountryOrder {
		f := data.Forbes[iso]
		if c.WealthResourceModel != "empirical" {
			q, ok := f.AlternativeQ[c.WealthResourceModel]
			if !ok || len(q) != f.N {
				return nil, fmt.Errorf("missing or malformed wealth alternative %q for %s", c.WealthResourceModel, iso)
			}
			f.Q = append([]float64(nil), q...)
			data.Forbes[iso] = f
		}
	}
	for i := 0; i < c.MissingPlayers; i++ {
		weights = append(weights, gd.Missing/float64(c.MissingPlayers))
		iso = append(iso, fmt.Sprintf("MISSING-%03d", i))
	}
	sum := 0.
	for _, x := range weights {
		sum += x
	}
	if math.Abs(sum-1) > 1e-10 {
		return nil, fmt.Errorf("world mass %.17g", sum)
	}
	weights = normalizeWeights(weights)
	model, initial, e := NewPhysicalModel(job.Physical, weights, job.Years)
	if e != nil {
		return nil, e
	}
	focal := -1
	for i, s := range data.CountryOrder {
		if s == c.Focal {
			focal = i
		}
	}
	if focal < 0 {
		return nil, fmt.Errorf("focal is not an explicit country")
	}
	catalog := RuleCatalog()
	for _, p := range job.Profiles {
		if len(p.RuleIDs) != c.Depth {
			return nil, fmt.Errorf("one rule per physical country level required")
		}
		for _, id := range p.RuleIDs {
			if id < 0 || id >= len(catalog) {
				return nil, fmt.Errorf("bad rule ID")
			}
		}
	}
	return &runContext{job: job, data: data, model: model, initial: initial, weights: weights, iso: iso, focal: focal, rules: catalog}, nil
}
func councilSkill(n *Council) float64 {
	if len(n.Children) == 0 {
		return n.State.Skill
	}
	x, mass := 0., 0.
	for i, c := range n.Children {
		x += n.State.Resource[i] * councilSkill(c)
		mass += n.State.Resource[i]
	}
	return unitMemory(n.State.Skill * x / mass)
}
func councilAlignment(n *Council) float64 {
	if len(n.Children) == 0 {
		return n.State.Alignment
	}
	x, mass := 0., 0.
	for i, c := range n.Children {
		x += n.State.Resource[i] * councilAlignment(c)
		mass += n.State.Resource[i]
	}
	return unitMemory(n.State.Alignment * x / mass)
}
func maxResearch(w World) float64 {
	v := 0.
	for _, s := range w.Stocks {
		if s[StockD] > v {
			v = s[StockD]
		}
	}
	return v
}

func (ctx *runContext) simulate(profile Profile, path int) (Record, error) {
	start := time.Now()
	job := ctx.job
	c := job.Case
	m := ctx.model
	world := ctx.initial.Clone()
	n := m.N
	stateHasher := sha256.New()
	storeAnnual := job.Split != "search" && job.Split != "validation"
	trackers := make([]*CourseTracker, 6)
	for j := range trackers {
		trackers[j] = NewCourseTracker()
	}
	record := Record{Years: job.Years, CaseID: c.ID, ProfileID: profile.ID, Split: job.Split, Seed: job.Seed, Path: path, Focal: c.Focal, RuleIDs: append([]int(nil), profile.RuleIDs...), GDP: make([]float64, 6), GDPRatio: make([]float64, 6), HitYear: make([]int, 6), Race: make([]float64, 6), Cat: make([]float64, 6), Will: make([]float64, 6), LevelW: make([]float64, c.Depth), Capture: make([]int, 6), Emergency: make([]int, 6), Turnover: make([]int, 6)}
	cfg := DefaultNodeConfig()
	cfg.PivotalSamples = c.PivotalSamples
	cfg.ActionCandidates = c.ActionCandidates
	cfg.CoupGridPoints = c.CoupGrid
	cfg.ExactLimit = c.ExactLimit
	cfg.ForceApprox = c.ForceApprox
	cfg.ExplicitCoverage = c.Coverage
	cfg.BlockSize = c.BlockSize
	roots := make([]*Council, 6)
	for j, iso := range ctx.data.CountryOrder {
		q := ctx.data.Forbes[iso].Q
		if c.SmallActors > 0 && len(q) > c.SmallActors {
			q = normalizeWeights(q[:c.SmallActors])
		}
		leaves := make([]Leaf, len(q))
		for i, w := range q {
			id := stableHash(fmt.Sprintf("%s/Forbes/%d", iso, i+1))
			leaves[i] = Leaf{ID: id, Weight: w, Interest: int(nodeMix(id^0x496e746572657374) % 8)}
		}
		rules := make([]Rule, c.Depth)
		for l := range rules {
			id := 563
			if j == ctx.focal {
				id = profile.RuleIDs[l]
			}
			rules[l] = ctx.rules[id]
		}
		var e error
		roots[j], e = BuildCouncil(leaves, c.Depth, c.Width, c.Grouping, rules, job.Seed, path, c.EqualVotes, c.CountryLeader)
		if e != nil {
			return record, e
		}
		record.HitYear[j] = job.Years + 1
	}
	worldLeader := 0
	if c.WorldLeader == "largest" {
		for j := 1; j < 6; j++ {
			if ctx.weights[j] > ctx.weights[worldLeader] {
				worldLeader = j
			}
		}
	} else {
		found := false
		for j, iso := range ctx.data.CountryOrder {
			if iso == c.WorldLeader {
				worldLeader = j
				found = true
			}
		}
		if !found {
			return record, fmt.Errorf("invalid fixed world leader")
		}
	}
	politicalWeights := append([]float64(nil), ctx.weights...)
	if c.EqualVotes {
		for i := range politicalWeights {
			politicalWeights[i] = 1 / float64(n)
		}
	}
	worldState, e := NewNodeState(ctx.weights, politicalWeights, worldLeader)
	if e != nil {
		return record, e
	}
	for i, id := range ctx.iso {
		worldState.ActorIDs[i] = stableHash(id)
	}
	worldRule := ctx.rules[profile.RuleIDs[0]]
	climate := make([]int, n)
	restAlignment := make([]float64, n)
	restAge := make([]int, n)
	restK := make([]float64, n)
	plans, actuals := make([]float64, n), make([]float64, n)
	hit := make([]int, n)
	peak := make([]float64, n)
	for j := 0; j < n; j++ {
		climate[j] = int(eventUniform(job.Seed, path, 0, stableHash(ctx.iso[j]), 12) * 2)
		hit[j] = job.Years + 1
		peak[j] = m.Country[j][0]
	}
	levelNum, levelDen := make([]float64, c.Depth), make([]float64, c.Depth)
	course := uint64(0)
	pathAccount, planAccount, pathFactors, factorWeight, worldFactors := 0., 0., 0., 0., 0.
	for year := 0; year < job.Years; year++ {
		if year > 0 && eventUniform(job.Seed, path, year, stableHash("world-course"), 1) < -math.Expm1(-c.CourseRate) {
			course++
			for _, tracker := range trackers {
				tracker.StartCourse(year, course)
			}
			for _, r := range roots {
				setCouncilCourse(r, course)
			}
			for j := 6; j < n; j++ {
				restAlignment[j] = 0
				restAge[j] = 0
			}
			ChangeNodeCourse(&worldState, worldState.Recipient, (worldState.Recipient+1+int(eventUniform(job.Seed, path, year, stableHash("world-course"), 2)*float64(n-1)))%n, course)
		}
		align, skill := make([]float64, n), make([]float64, n)
		for j := 0; j < n; j++ {
			skill[j] = 1
			if j < 6 {
				align[j] = councilAlignment(roots[j])
				skill[j] = councilSkill(roots[j])
			} else {
				align[j] = restAlignment[j]
			}
		}
		outputs := m.Output(world, year)
		values := make([][2]PhysicalValues, 6)
		envs := make([]TreeEnvironment, 6)
		responses := make([]*CouncilResponse, 6)
		for j := 0; j < 6; j++ {
			if c.World == "independent" {
				values[j][0], e = m.Values(world, year, j, align, skill, false)
				if e != nil {
					return record, e
				}
				values[j][1] = values[j][0]
			}
			// Only granted-policy branches need the second physical continuation.
			needGrant := false
			var inspect func(*Council)
			inspect = func(q *Council) {
				if q.Rule.SE > 0 && !q.State.Active {
					needGrant = true
				}
				for _, k := range q.Children {
					inspect(k)
				}
			}
			inspect(roots[j])
			if needGrant && c.World == "independent" {
				values[j][1], e = m.Values(world, year, j, align, skill, true)
				if e != nil {
					return record, e
				}
			}
			layers := c.Depth
			if c.World == "hegemon" {
				layers++
			}
			envs[j] = TreeEnvironment{Year: year, Seed: job.Seed, Path: path, CountryID: stableHash(ctx.iso[j]), Depth: c.Depth, CostLayers: layers, Fund: outputs[j] * m.Constants[0], Output: outputs[j], Near: m.NearThreshold(world, j), Behind: world.Stocks[j][StockD]+1e-12 < maxResearch(world), Climate: climate[j], Correlation: c.Correlation, Values: values[j], Config: cfg, CostPerStage: c.CostPerStage, PrivateBudget: outputs[j] * .5, DealFraction: .01, MaxDeals: c.Trades}
			if c.ExactValues && c.World == "independent" {
				memo := independentDeliveryMemo(m, world, year, j, align, skill, optimizationDeliveryMemo != "off")
				// These branches were evaluated immediately above with exactly the
				// same frozen inputs and delivery1; no new approximation is made.
				memo.Seed(align[j], skill[j], false, 1, values[j][0], ParentValuationAudit{})
				if needGrant {
					memo.Seed(align[j], skill[j], true, 1, values[j][1], ParentValuationAudit{})
				}
				envs[j].DeliveredNodeValues = func(node *Council, grant bool, delivery float64) PhysicalValues {
					v, _, err := memo.Value(node.State.Alignment, node.State.Skill, grant, delivery)
					if err != nil {
						panic(err)
					}
					return v
				}
			}
			if c.World == "independent" {
				responses[j] = PrepareCouncilResponse(roots[j], envs[j])
			}
		}
		parentEnabled := true
		worldChoice := NodeChoice{Mode: 3, Target: -1}
		parentTerms := ParentFiscalTerms{}
		parentAlignment, parentSkill := 1., 1.
		if c.World == "hegemon" {
			win := NodeInput{Year: year, Rotation: year % n, Climate: climate[worldState.Leader], E0: [3]float64{1, 1, 1}, Noise: make([]float64, n), Behind: world.Stocks[worldState.Leader][StockD]+1e-12 < maxResearch(world)}
			common := eventNormal(job.Seed, path, year, stableHash("world-politics"), 80)
			for j := 0; j < n; j++ {
				win.Fund += outputs[j] * m.Constants[0]
				win.Noise[j] = math.Sqrt(c.Correlation)*common + math.Sqrt(1-c.Correlation)*eventNormal(job.Seed, path, year, stableHash(ctx.iso[j]), 81)
				win.NearThreshold = win.NearThreshold || m.NearThreshold(world, j)
			}
			layers := c.Depth + 1
			if c.CostPerStage {
				layers = 1
			}
			planning := WorldPlanningEnvironment{Year: year, ParentLayers: layers, Config: cfg, Input: win, Roots: roots, Envs: envs, Alignment: align, Competence: skill, ExactLocalValues: c.ExactValues}
			planning.BaseActionsForPlan = func(mode int, grant bool, charged [][2]PhysicalValues) (PhysicalActions, error) {
				ds := ctx.residualDecisions(path, year, course, charged, restK, cfg)
				return ctx.projectedResidualActions(world, ds, restAlignment, cfg), nil
			}
			prepared, err := PrepareWorldPlan(m, world, worldState, worldRule, planning)
			if err != nil {
				return record, err
			}
			record.ParentRefundDeviation = math.Max(record.ParentRefundDeviation, prepared.MaxRefundDeviation)
			worldChoice = prepared.Choice
			parentEnabled = worldChoice.Passed && eventUniform(job.Seed, path, year, stableHash("world-politics"), 82) < worldChoice.Execution
			selected := prepared.Selected
			if selected == nil {
				selected = prepared.Plans[0][0]
			} // denied children only age; this counterfactual supplies the isolated-gate diagnostic
			if selected == nil {
				return record, fmt.Errorf("missing default conditional world plan")
			}
			envs, responses, values = selected.Envs, selected.Responses, selected.CountryValues
			if worldChoice.Passed {
				parentTerms = selected.Terms
				parentAlignment = selected.NextAlignment
				parentSkill = worldState.Skill
			}
		}
		actions := emptyActions(n)
		realizations := make([]TreeRealization, 6)
		for j := 0; j < 6; j++ {
			r := responses[j]
			z := NewTreeRealization(c.Depth)
			z.Expected = r.Expected
			z.Delivery = realizeCouncil(roots[j], r, envs[j], parentEnabled, &z)
			z.MaxMassError = math.Abs(councilLeafMass(roots[j]) - 1)
			realizations[j] = z
			actions.Modes[j] = z.Mode
			actions.Accepted[j] = z.RootPassed
			actions.Executed[j] = z.RootExecuted
			actions.Align[j] = z.Delivery
			actions.Skill[j] = councilSkill(roots[j])
			actions.OverheadRate[j] = z.OverheadRate
			if actions.Modes[j] != world.Previous[j] && z.RootPassed {
				actions.OverheadRate[j] += .04
			}
			actions.CompRate[j] = z.CompensationRate
			actions.Fees[j] = z.GrantRate
			actions.Align[j] *= parentAlignment
			actions.Skill[j] *= parentSkill
			record.MaxMassError = math.Max(record.MaxMassError, z.MaxMassError)
		}
		residual := ctx.residualDecisions(path, year, course, values, restK, cfg)
		ctx.realizeResidualActions(&actions, world, residual, restAlignment, restK, restAge, path, year, parentEnabled, parentAlignment, parentSkill, cfg)
		for j := 0; j < n; j++ {
			actions.PreOverheadRate[j] = parentTerms.Overhead
			actions.PreCompRate[j] = parentTerms.Compensation
			actions.PreFeeRate[j] = parentTerms.GrantFee
		}
		idealModes := make([]int, n)
		yes := make([]bool, n)
		ones := make([]float64, n)
		for j := 0; j < n; j++ {
			idealModes[j] = 1
			yes[j] = true
			ones[j] = 1
		}
		ideal, err := m.Step(world, year, PhysicalActions{Modes: idealModes, Accepted: yes, Executed: yes, Align: ones, Skill: ones})
		if err != nil {
			return record, err
		}
		step, err := m.Step(world, year, actions)
		if err != nil {
			return record, err
		}
		for j := 0; j < 6; j++ {
			ReconcileCouncilFunding(&realizations[j], step.Productive[j])
			record.UnfundedProjectCommits += realizations[j].UnfundedProjectCommits
		}
		for j := 6; j < n; j++ {
			if !step.Productive[j] && restAlignment[j] != align[j] {
				restAlignment[j] = align[j]
				record.UnfundedProjectCommits++
			}
		}
		if c.World == "hegemon" {
			net, settled, err := settleWorldTransfer(&step, worldChoice)
			if err != nil {
				return record, err
			}
			record.WorldTransferNet += net
			record.ParentTransferSettled += settled
			if math.Abs(net) > 1e-8*math.Max(1, settled) {
				return record, fmt.Errorf("world transfer is not zero-sum")
			}
		}
		for j := 0; j < 6; j++ {
			if err := ReconcileTreeTransfers(&realizations[j], math.Max(0, step.T[j]-step.PreTransfer[j])); err != nil {
				return record, err
			}
			record.TradeCount += realizations[j].TradeCount
			record.TradeNet += realizations[j].TradeNet
			record.TransferForecastError += realizations[j].TransferForecastError
			record.TransferSettled += realizations[j].TransferSettledTotal
		}
		if c.World == "hegemon" {
			productive := false
			for j := 0; j < n; j++ {
				productive = productive || (step.Productive[j] && actions.Align[j] > 0)
			}
			ApplyNodeProject(&worldState, worldRule, worldChoice, parentEnabled && productive, year, cfg)
		}
		// Memoized two-point competence continuation. The interpolation is an
		// explicitly audited subproject valuation approximation, not physical state
		// compression; actual stocks and all political states remain pathwise.
		// Current delivered work includes technical/voting gates. Future forecasts
		// start from persistent post-project memory, even when this year's gate
		// failed. This single pre-power snapshot is shared by every power proposal.
		forecastAlignment, forecastSkill := persistentPoliticalMemory(roots, restAlignment, worldState, c.World == "hegemon")
		for j, tracker := range trackers {
			tracker.ObserveYear(forecastAlignment[j], step.Productive[j] && actions.Align[j] > 0)
		}
		future, err := m.FutureCash(step.Next, year+1, m.Horizon-1, forecastAlignment, forecastSkill)
		if err != nil {
			return record, err
		}
		for j := 0; j < 6; j++ {
			changedSkill := append([]float64(nil), forecastSkill...)
			changedSkill[j] *= 1 - cfg.Xi
			lower, err := m.FutureCash(step.Next, year+1, m.Horizon-1, forecastAlignment, changedSkill)
			if err != nil {
				return record, err
			}
			base := m.Discount * future[j]
			low := m.Discount * lower[j]
			forecast := func(ratio float64) float64 {
				if cfg.Xi == 0 {
					return base
				}
				return base + (1-ratio)/cfg.Xi*(low-base)
			}
			councilPower(roots[j], envs[j], step.C[j]/math.Max(step.GDP[j], 1e-12), forecast, &realizations[j])
			loss := step.GDP[j] * realizations[j].PowerCost
			if loss > step.C[j]+1e-8 {
				return record, fmt.Errorf("tree power costs exceed consumption")
			}
			step.GDP[j] -= loss
			step.C[j] -= loss
			record.Capture[j] = realizations[j].Capture
			record.Emergency[j] = realizations[j].Emergency
			record.Turnover[j] += realizations[j].Turnover
			record.MaxMassError = math.Max(record.MaxMassError, realizations[j].MaxMassError)
		}
		if c.World == "hegemon" {
			y, fund, available, costShares := worldCostAvailability(step)
			pcfg := cfg
			if !c.CostPerStage {
				pcfg.Chi /= float64(c.Depth + 1)
				pcfg.ResistanceCost /= float64(c.Depth + 1)
			}
			// One common post-production snapshot is used for every power proposal.
			// Only the competence coordinate affects this finite technical closure;
			// retaining a cache by that coordinate is sufficient for this callback.
			forecastMemo := map[uint64][]float64{}
			effective := append([]float64(nil), forecastSkill...)
			originalWorldSkill := worldState.Skill
			forecastActors := func(candidate NodeState) []float64 {
				key := math.Float64bits(candidate.Skill)
				if found, ok := forecastMemo[key]; ok {
					return found
				}
				ss := append([]float64(nil), effective...)
				ratio := 1.
				if originalWorldSkill > 0 {
					ratio = candidate.Skill / originalWorldSkill
				}
				for j := range ss {
					ss[j] *= ratio
				}
				cash, err := m.FutureCash(step.Next, year+1, m.Horizon-1, forecastAlignment, ss)
				if err != nil {
					panic(err)
				}
				for j := range cash {
					cash[j] *= m.Discount
				}
				forecastMemo[key] = cash
				return cash
			}
			p := NodePowerInput{Year: year, Rotation: year % n, Fund: fund, FundFraction: fund / y, AvailableFraction: available, CostShares: costShares, CashForecastActors: forecastActors, ExpiryDraw: eventUniform(job.Seed, path, year, stableHash("world-politics"), 83), CoupDraw: eventUniform(job.Seed, path, year, stableHash("world-politics"), 84), PurgeDraw: func(target int) float64 { return eventUniform(job.Seed, path, year, stableHash(ctx.iso[target]), 85) }}
			power := NodePowerStep(&worldState, worldRule, p, pcfg)
			for j := 0; j < n; j++ {
				loss := step.GDP[j] * power.Cost
				if loss > step.C[j]+1e-8 {
					return record, fmt.Errorf("world power cost overdraws country %d", j)
				}
				step.GDP[j] -= loss
				step.C[j] -= loss
			}
			if power.Replaced {
				record.WorldTurnovers++
			}
			FinishNodeYear(&worldState, pcfg)
			if err := worldState.Validate(); err != nil {
				return record, err
			}
			record.MaxMassError = math.Max(record.MaxMassError, math.Abs(physicalSum(worldState.Control)-1))
		}
		for j := 0; j < n; j++ {
			age := restAge[j]
			if j < 6 {
				age = roots[j].State.Age
			}
			scheduled := math.Min(1, float64(age)*cfg.RealignmentSpeed)
			plan := ideal.J[j] * scheduled
			actual := step.J[j] * actions.Align[j]
			plans[j] += plan
			actuals[j] += math.Min(actual, plan)
			if j == ctx.focal {
				pathAccount += math.Min(actual, plan)
				planAccount += plan
				for l := 0; l < c.Depth; l++ {
					levelNum[l] += ideal.J[j] * realizations[j].IsolatedLevelNumerator[l]
					levelDen[l] += ideal.J[j] * realizations[j].IsolatedLevelMass[l]
				}
			}
			if j == ctx.focal && storeAnnual {
				record.AnnualGDP = append(record.AnnualGDP, step.GDP[j])
				record.AnnualActual = append(record.AnnualActual, actual)
				record.AnnualPlan = append(record.AnnualPlan, plan)
				record.AnnualReadiness = append(record.AnnualReadiness, forecastAlignment[j])
				record.AnnualR = append(record.AnnualR, AnnualLevelR(roots[j], c.Depth))
				if c.World == "hegemon" {
					record.AnnualWorldR = append(record.AnnualWorldR, NodeR(worldState))
				}
			}
			if j == ctx.focal {
				pathFactors += ideal.J[j] * realizations[j].Delivery * parentAlignment
				factorWeight += ideal.J[j]
				if parentEnabled {
					worldFactors += ideal.J[j] * parentAlignment
				}
			}
			if step.GDP[j] > peak[j] {
				peak[j] = step.GDP[j]
			}
			if j < 6 && step.GDP[j] < .8*peak[j] {
				record.Cat[j] = 1
			}
			if hit[j] > job.Years && math.Log1p(step.Next.Stocks[j][StockD]/m.Constants[11]) >= 2 {
				hit[j] = year + 1
			}
			if eventUniform(job.Seed, path, year, stableHash(ctx.iso[j]), 92) >= .85 {
				climate[j] = 1 - climate[j]
			}
			if j < 6 {
				record.GDP[j] = step.GDP[j]
			}
		}
		record.GDPAll = append([]float64(nil), step.GDP...)
		record.WorldGDP = 0
		for _, y := range step.GDP {
			record.WorldGDP += y
		}
		record.MaxLedgerError = math.Max(record.MaxLedgerError, step.MaxLedgerError)
		record.MaxChipExcess = math.Max(record.MaxChipExcess, step.Demand-step.Supply)
		world = step.Next
		if c.TraceState {
			if err := writeStateDigest(stateHasher, year, course, world, worldState, roots, climate, restAlignment, restAge, restK, hit, peak); err != nil {
				return record, err
			}
		}
	}
	first := job.Years + 1
	for _, h := range hit {
		if h < first {
			first = h
		}
	}
	ties := 0
	if first <= job.Years {
		for _, h := range hit {
			if h == first {
				ties++
			}
		}
	}
	for j := 0; j < 6; j++ {
		record.GDPRatio[j] = record.GDP[j] / m.Country[j][0]
		record.HitYear[j] = hit[j]
		if ties > 0 && hit[j] == first {
			record.Race[j] = 1 / float64(ties)
		}
		if plans[j] > 0 {
			record.Will[j] = actuals[j] / plans[j]
		}
	}
	record.HitAll = append([]int(nil), hit...)
	record.RaceAll = make([]float64, n)
	for j := 0; j < n; j++ {
		if ties > 0 && hit[j] == first {
			record.RaceAll[j] = 1 / float64(ties)
		}
	}
	record.WorldCapture = worldState.CaptureEver
	record.WorldEmergency = worldState.Active
	record.NaiveProduct = 1
	for l := 0; l < c.Depth; l++ {
		if levelDen[l] > 0 {
			record.LevelW[l] = levelNum[l] / levelDen[l]
		}
		record.NaiveProduct *= record.LevelW[l]
	}
	if planAccount > 0 {
		record.PathAccountingW = pathAccount / planAccount
	}
	if factorWeight > 0 {
		record.PathFactorAverage = pathFactors / factorWeight
		record.WorldFactorAverage = worldFactors / factorWeight
	}
	if c.World == "hegemon" {
		record.NaiveProduct *= record.WorldFactorAverage
	}
	record.GateCovarianceGap = record.PathFactorAverage - record.NaiveProduct
	record.ElapsedMS = float64(time.Since(start).Microseconds()) / 1000
	record.CourseMetrics = make([]CourseMetrics, 6)
	for j, tracker := range trackers {
		metrics := tracker.Finish(job.Years)
		if j != ctx.focal || !storeAnnual {
			metrics.Episodes = nil
		}
		record.CourseMetrics[j] = metrics
	}
	if c.TraceState {
		record.StateDigest = hex.EncodeToString(stateHasher.Sum(nil))
	}
	return record, nil
}

func main() {
	jobPath := flag.String("job", "", "JSON run job")
	flag.Parse()
	if *jobPath == "" {
		fmt.Fprintln(os.Stderr, "usage: recursive-f -job run.json")
		os.Exit(2)
	}
	b, e := os.ReadFile(*jobPath)
	if e != nil {
		panic(e)
	}
	job := RunJob{Case: ExperimentCase{GDP: "nominal", Focal: "USA", Depth: 1, Width: 5, Grouping: "interest", World: "independent", WorldLeader: "largest", CountryLeader: "weighted", Coverage: .8, Correlation: .2, MissingPlayers: 32, PivotalSamples: 64, ActionCandidates: 8, CoupGrid: 9, BlockSize: 64, ExactLimit: 6, CourseRate: .25}}
	if e = json.Unmarshal(b, &job); e != nil {
		panic(e)
	}
	ctx, e := prepareRun(job)
	if e != nil {
		panic(e)
	}
	job = ctx.job
	workers := job.Workers
	if workers < 1 {
		workers = 1
	}
	if workers > 30 {
		panic("maximum30workers per authorized resource allocation")
	}
	runtime.GOMAXPROCS(workers)
	f, e := os.Create(job.Output + ".partial")
	if e != nil {
		panic(e)
	}
	buf := bufio.NewWriterSize(f, 1<<20)
	encoder := json.NewEncoder(buf)
	type task struct {
		profile Profile
		path    int
	}
	type answer struct {
		record Record
		err    error
	}
	tasks := make(chan task, workers)
	answers := make(chan answer, workers)
	var wg sync.WaitGroup
	for i := 0; i < workers; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for t := range tasks {
				r, err := ctx.simulate(t.profile, t.path)
				answers <- answer{r, err}
			}
		}()
	}
	go func() {
		for _, p := range job.Profiles {
			for path := 0; path < job.Paths; path++ {
				tasks <- task{p, path}
			}
		}
		close(tasks)
		wg.Wait()
		close(answers)
	}()
	completed := 0
	start := time.Now()
	for a := range answers {
		if a.err != nil {
			panic(a.err)
		}
		if e = encoder.Encode(a.record); e != nil {
			panic(e)
		}
		completed++
		if completed%job.Paths == 0 {
			buf.Flush()
			fmt.Fprintf(os.Stderr, "{\"completed\":%d,\"total\":%d,\"seconds\":%.3f}\n", completed, len(job.Profiles)*job.Paths, time.Since(start).Seconds())
		}
	}
	if e = buf.Flush(); e != nil {
		panic(e)
	}
	if e = f.Sync(); e != nil {
		panic(e)
	}
	f.Close()
	if e = os.Rename(job.Output+".partial", job.Output); e != nil {
		panic(e)
	}
	receipt := map[string]interface{}{"schema_version": "recursive-f-run-v1", "observables_schema": "course-r-v1", "case": job.Case, "profiles": job.Profiles, "paths": job.Paths, "years": job.Years, "seed": job.Seed, "split": job.Split, "records": completed, "workers": workers, "seconds": time.Since(start).Seconds(), "revision": sourceRevision, "input_sha256": fileHash(job.Data), "physical_sha256": fileHash(job.Physical), "output_sha256": fileHash(job.Output), "country_order": ctx.data.CountryOrder, "world_actors": ctx.iso, "tolerances": map[string]float64{"mass": 1e-10, "ledger": 1e-8, "chip": 1e-7}}
	keys := []string{}
	for k := range receipt {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	_ = keys
	rb, _ := json.MarshalIndent(receipt, "", "  ")
	if e = os.WriteFile(job.Output+".receipt.json", append(rb, '\n'), 0644); e != nil {
		panic(e)
	}
}
