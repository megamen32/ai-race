package main

import (
	"fmt"
	"math"
	"math/big"
	"sort"
	"strconv"
	"strings"
)

const ControlWidthContract = "ai-race-v11-control-width/1"

// Telemetry never modifies control or inserts a protected/numerical floor.
// Owners are persistent ownership rows; PersonID may change after replacement.
// The final nonpolitical residual is one grouped record, not another voter or
// an assertion that the dispersed residual has one ultimate owner.
type ControlOwnerShare struct {
	ExtendedControl *Extended `json:"extended_control,omitempty"`
	OwnerID         string    `json:"owner_id"`
	PersonID        string    `json:"person_id"`
	Political       bool      `json:"political"`
	Control         float64   `json:"control"`
}

type ControlConcentration struct {
	Population      string  `json:"population"`
	HolderCount     int     `json:"holder_count"`
	PositiveHolders int     `json:"positive_holders"`
	TotalControl    float64 `json:"total_control"`
	HHI             float64 `json:"hhi"`
	EffectiveWidth  float64 `json:"effective_width"`
	BelowTwo        bool    `json:"below_two"`
	MinimumShare    float64 `json:"minimum_share"`
	MaximumShare    float64 `json:"maximum_share"`
}

// Year zero is the initial state. Year t>0 is the completed endpoint after t
// annual transitions, including power and stage8 control selection. It is not
// a pre-power payment record or an observation from a planning world.
type ControlSnapshot struct {
	ExtendedLeaderControl *Extended            `json:"extended_leader_control,omitempty"`
	Year                  int                  `json:"year"`
	Country               int                  `json:"country"`
	CurrentFamily         string               `json:"current_family"`
	NominalWidth          int                  `json:"nominal_width"`
	LeaderOwnerID         string               `json:"leader_owner_id"`
	LeaderControl         float64              `json:"leader_control"`
	Owners                []ControlOwnerShare  `json:"owners"`
	Political             ControlConcentration `json:"political"`
	AllRecords            ControlConcentration `json:"all_records"`
}

type ControlPathTelemetry struct {
	Schema               string            `json:"schema"`
	Contract             string            `json:"contract"`
	CaseID               string            `json:"case_id"`
	WorldID              string            `json:"world_id"`
	Namespace            string            `json:"namespace"`
	PathID               string            `json:"path_id"`
	InitialFamilies      [3]string         `json:"initial_families"`
	InitialNominalWidths [3]int            `json:"initial_nominal_widths"`
	Status               string            `json:"status"`
	Failure              string            `json:"failure,omitempty"`
	Records              []ControlSnapshot `json:"records"`
}

type ControlTelemetry struct {
	path ControlPathTelemetry
}

type ControlFirstPassage struct {
	CaseID                string  `json:"case_id"`
	WorldID               string  `json:"world_id"`
	Namespace             string  `json:"namespace"`
	PathID                string  `json:"path_id"`
	Country               int     `json:"country"`
	InitialFamily         string  `json:"initial_family"`
	Population            string  `json:"population"`
	InitialNominalWidth   int     `json:"initial_nominal_width"`
	InitialEffectiveWidth float64 `json:"initial_effective_width"`
	InitialHHI            float64 `json:"initial_hhi"`
	FirstBelowTwoYear     *int    `json:"first_below_two_year"`
	FamilyAtFirstBelowTwo string  `json:"family_at_first_below_two,omitempty"`
	InitiallyBelowTwo     bool    `json:"initially_below_two"`
	LastObservedYear      int     `json:"last_observed_year"`
	Status                string  `json:"status"`
	Failure               string  `json:"failure,omitempty"`
	RightCensored         bool    `json:"right_censored"`
	CensorReason          string  `json:"censor_reason,omitempty"`
}

type ControlWidthRow struct {
	CaseID              string   `json:"case_id"`
	WorldID             string   `json:"world_id"`
	Namespace           string   `json:"namespace"`
	Classification      string   `json:"classification"`
	Country             int      `json:"country"`
	Family              string   `json:"family"`
	Population          string   `json:"population"`
	InitialNominalWidth int      `json:"initial_nominal_width"`
	Year                int      `json:"year"`
	ObservedPaths       int      `json:"observed_paths"`
	CompletedPaths      int      `json:"completed_paths"`
	FailedPaths         int      `json:"failed_paths"`
	OpenPaths           int      `json:"open_paths"`
	BelowTwoPaths       int      `json:"below_two_paths"`
	BelowTwoFrequency   *float64 `json:"below_two_frequency"`
	MeanEffectiveWidth  *float64 `json:"mean_effective_width"`
	MinimumWidth        *float64 `json:"minimum_width"`
	MaximumWidth        *float64 `json:"maximum_width"`
	MeanHHI             *float64 `json:"mean_hhi"`
	MeanTotalControl    *float64 `json:"mean_total_control"`
}

type ControlWidthReport struct {
	Schema           string                `json:"schema"`
	Contract         string                `json:"contract"`
	Scope            string                `json:"scope"`
	Paths            int                   `json:"paths"`
	CompletedPaths   int                   `json:"completed_paths"`
	FailedPaths      int                   `json:"failed_paths"`
	OpenPaths        int                   `json:"open_paths"`
	AllPathsComplete bool                  `json:"all_paths_complete"`
	Rows             []ControlWidthRow     `json:"rows"`
	FirstPassage     []ControlFirstPassage `json:"first_passage"`
}

func controlCanonicalID(s string) bool {
	id, err := strconv.ParseUint(s, 10, 64)
	return err == nil && strconv.FormatUint(id, 10) == s
}

func controlIdentityValid(caseID, worldID, namespace, pathID string) error {
	for _, value := range []string{caseID, worldID, namespace} {
		if strings.TrimSpace(value) == "" || len(value) > 256 {
			return fmt.Errorf("explicit control case, world and namespace required")
		}
		for _, r := range value {
			if r < 32 {
				return fmt.Errorf("control character in control evidence identity")
			}
		}
	}
	if strings.Contains("/"+namespace+"/", "/planning/") {
		return fmt.Errorf("control evidence cannot use a planning namespace")
	}
	if !controlCanonicalID(pathID) {
		return fmt.Errorf("control path must be a canonical uint64 string")
	}
	return nil
}

func controlFloat(r *big.Rat) float64 { value, _ := r.Float64(); return value }

// Exact rational arithmetic refers to the stored float64 inputs, not to an
// invented higher-precision economic state. It avoids order dependence and
// false strict-threshold answers when N_eff rounds to exactly2. HHI and width
// are independently rounded once from their rational values. Minimum/maximum
// share are normalized within the selected population, just like HHI.
func controlConcentration(owners []ControlOwnerShare, political bool) (ControlConcentration, error) {
	for _, o := range owners {
		if o.ExtendedControl != nil {
			return extendedControlConcentration(owners, political)
		}
	}
	r := ControlConcentration{Population: "all_owner_records"}
	if political {
		r.Population = "political_holders"
	}
	mass, squares := new(big.Rat), new(big.Rat)
	minimum, maximum := math.Inf(1), 0.
	for _, owner := range owners {
		if political && !owner.Political {
			continue
		}
		if !stateFraction(owner.Control) {
			return r, fmt.Errorf("nonfinite or invalid control share")
		}
		r.HolderCount++
		if owner.Control > 0 {
			r.PositiveHolders++
		}
		minimum, maximum = math.Min(minimum, owner.Control), math.Max(maximum, owner.Control)
		v := new(big.Rat).SetFloat64(owner.Control)
		mass.Add(mass, v)
		squares.Add(squares, new(big.Rat).Mul(v, v))
	}
	if r.HolderCount == 0 || mass.Sign() <= 0 || squares.Sign() <= 0 {
		return r, fmt.Errorf("control concentration requires a positive population mass")
	}
	massSquared := new(big.Rat).Mul(mass, mass)
	r.TotalControl = controlFloat(mass)
	r.HHI = controlFloat(new(big.Rat).Quo(squares, massSquared))
	r.EffectiveWidth = controlFloat(new(big.Rat).Quo(massSquared, squares))
	r.BelowTwo = new(big.Rat).Mul(big.NewRat(2, 1), squares).Cmp(massSquared) > 0
	r.MinimumShare = controlFloat(new(big.Rat).Quo(new(big.Rat).SetFloat64(minimum), mass))
	r.MaximumShare = controlFloat(new(big.Rat).Quo(new(big.Rat).SetFloat64(maximum), mass))
	return r, nil
}

func controlValidateSnapshot(r ControlSnapshot) error {
	if r.Year < 0 || r.Year > 60 || r.Country < 0 || r.Country > 2 || !fiscalFamily(r.CurrentFamily) || r.NominalWidth < 1 || r.NominalWidth > 20 || len(r.Owners) != r.NominalWidth+1 {
		return fmt.Errorf("invalid control endpoint year, country, family or width")
	}
	ids, persons := map[string]bool{}, map[string]bool{}
	leaderFound := false
	for i, owner := range r.Owners {
		if !controlCanonicalID(owner.OwnerID) || owner.OwnerID == "0" || ids[owner.OwnerID] || !controlCanonicalID(owner.PersonID) || owner.PersonID == "0" || persons[owner.PersonID] {
			return fmt.Errorf("control owner/person identities must be canonical, nonzero and unique")
		}
		ids[owner.OwnerID], persons[owner.PersonID] = true, true
		if owner.Political != (i < r.NominalWidth) || !stateFraction(owner.Control) {
			return fmt.Errorf("control endpoint requires political holders followed by one nonvoting residual")
		}
		if owner.OwnerID == r.LeaderOwnerID {
			value, err := controlOwnerValue(owner)
			if err != nil {
				return err
			}
			leader := extended(r.LeaderControl)
			if r.ExtendedLeaderControl != nil {
				leader = *r.ExtendedLeaderControl
			}
			leaderFound = owner.Political && value.Positive() && value == leader && leader.Float64() == r.LeaderControl
		}
	}
	if !leaderFound {
		return fmt.Errorf("control leader is not a positive political owner")
	}
	political, err := controlConcentration(r.Owners, true)
	if err != nil {
		return err
	}
	all, err := controlConcentration(r.Owners, false)
	if err != nil {
		return err
	}
	if math.Abs(all.TotalControl-1) > 1e-12 {
		return fmt.Errorf("control endpoint mass differs from one")
	}
	if r.Political != political || r.AllRecords != all {
		return fmt.Errorf("control concentration receipt does not match stored ownership")
	}
	return nil
}

func ControlSnapshotFromState(s SimulationState) ([3]ControlSnapshot, error) {
	var rows [3]ControlSnapshot
	if s.BeliefObserverCountry != -1 || s.BeliefObserverActor != -1 || s.Year < 0 || s.Year > 60 {
		return rows, fmt.Errorf("control endpoint evidence requires an actual state within the60-year report")
	}
	for c, p := range s.Countries {
		// EffectivePowerFamily labels a captured emergency T before consulting
		// the underlying rule. Validate the public institution and its memory
		// first, so that shortcut cannot turn malformed state into evidence.
		if err := p.Rule.Validate(); err != nil {
			return rows, fmt.Errorf("country%d control institution: %w", c, err)
		}
		if p.Tenure < 0 || p.EmergencyRemaining < 0 || p.EmergencyRemaining > p.Rule.Power.Tau || (p.EmergencyCaptured && (p.Rule.Power.Se <= 0 || p.Rule.Power.Tau <= 0)) {
			return rows, fmt.Errorf("country%d control endpoint has invalid tenure or emergency memory", c)
		}
		if p.Leader < 0 || p.Leader >= len(p.Holders) {
			return rows, fmt.Errorf("missing control leader")
		}
		r := ControlSnapshot{Year: s.Year, Country: c, CurrentFamily: EffectivePowerFamily(p), NominalWidth: len(p.Holders) - 1, LeaderOwnerID: strconv.FormatUint(p.Holders[p.Leader].ID, 10), LeaderControl: p.Holders[p.Leader].Control}
		if p.Holders[p.Leader].Extended != nil {
			x := holderControl(p.Holders[p.Leader])
			r.ExtendedLeaderControl = &x
		}
		for _, h := range p.Holders {
			r.Owners = append(r.Owners, ControlOwnerShare{OwnerID: strconv.FormatUint(h.ID, 10), PersonID: strconv.FormatUint(h.Person, 10), Political: h.Political, Control: h.Control, ExtendedControl: controlPointer(h)})
		}
		var err error
		r.Political, err = controlConcentration(r.Owners, true)
		if err != nil {
			return rows, err
		}
		r.AllRecords, err = controlConcentration(r.Owners, false)
		if err != nil {
			return rows, err
		}
		if err = controlValidateSnapshot(r); err != nil {
			return rows, fmt.Errorf("country%d: %w", c, err)
		}
		rows[c] = r
	}
	return rows, nil
}

func NewControlTelemetry(caseID, worldID, namespace, pathID string, initial SimulationState) (*ControlTelemetry, error) {
	if err := controlIdentityValid(caseID, worldID, namespace, pathID); err != nil {
		return nil, err
	}
	if initial.Year != 0 {
		return nil, fmt.Errorf("control evidence must start with the actual t0 state")
	}
	rows, err := ControlSnapshotFromState(initial)
	if err != nil {
		return nil, err
	}
	p := ControlPathTelemetry{Schema: "ai-race-v11-control-path/1", Contract: ControlWidthContract, CaseID: caseID, WorldID: worldID, Namespace: namespace, PathID: pathID, Status: "open"}
	for c, r := range rows {
		p.InitialFamilies[c], p.InitialNominalWidths[c] = r.CurrentFamily, r.NominalWidth
		p.Records = append(p.Records, r)
	}
	return &ControlTelemetry{path: p}, nil
}

func (t *ControlTelemetry) RecordState(s SimulationState) error {
	if t == nil || t.path.Status != "open" {
		return fmt.Errorf("control path is not open")
	}
	if s.Year != len(t.path.Records)/3 {
		return fmt.Errorf("control endpoints must include each completed year exactly once in order")
	}
	rows, err := ControlSnapshotFromState(s)
	if err != nil {
		return err
	}
	// Validate every country before appending any row. Person replacement is
	// legal; changing ownership identity, nominal width or row order is not.
	for c, r := range rows {
		initial := t.path.Records[c]
		if r.NominalWidth != initial.NominalWidth {
			return fmt.Errorf("nominal width changed within a control path")
		}
		for i, owner := range r.Owners {
			if owner.OwnerID != initial.Owners[i].OwnerID || owner.Political != initial.Owners[i].Political {
				return fmt.Errorf("control ownership identities or row order changed")
			}
		}
	}
	t.path.Records = append(t.path.Records, rows[:]...)
	return nil
}

func (t *ControlTelemetry) Finish(failure string) error {
	if t == nil || t.path.Status != "open" {
		return fmt.Errorf("control path is not open")
	}
	if failure != "" {
		if strings.TrimSpace(failure) == "" {
			return fmt.Errorf("empty control failure explanation")
		}
		t.path.Status, t.path.Failure = "failed", failure
		return nil
	}
	if len(t.path.Records) != 183 {
		return fmt.Errorf("completed control path requires all three countries and61 endpoints including t0")
	}
	t.path.Status = "complete"
	return nil
}

func (t *ControlTelemetry) Snapshot() ControlPathTelemetry {
	if t == nil {
		return ControlPathTelemetry{}
	}
	p := t.path
	p.Records = append([]ControlSnapshot(nil), p.Records...)
	for i := range p.Records {
		p.Records[i].Owners = append([]ControlOwnerShare(nil), p.Records[i].Owners...)
		if p.Records[i].ExtendedLeaderControl != nil {
			x := *p.Records[i].ExtendedLeaderControl
			p.Records[i].ExtendedLeaderControl = &x
		}
		for j := range p.Records[i].Owners {
			if p.Records[i].Owners[j].ExtendedControl != nil {
				x := *p.Records[i].Owners[j].ExtendedControl
				p.Records[i].Owners[j].ExtendedControl = &x
			}
		}
	}
	return p
}

func controlValidatePath(p ControlPathTelemetry) error {
	if p.Schema != "ai-race-v11-control-path/1" || p.Contract != ControlWidthContract {
		return fmt.Errorf("unsupported control path contract")
	}
	if err := controlIdentityValid(p.CaseID, p.WorldID, p.Namespace, p.PathID); err != nil {
		return err
	}
	if len(p.Records) < 3 || len(p.Records) > 183 || len(p.Records)%3 != 0 {
		return fmt.Errorf("control path needs complete three-country endpoint snapshots")
	}
	for i, r := range p.Records {
		if r.Year != i/3 || r.Country != i%3 {
			return fmt.Errorf("control endpoints are missing, duplicated or out of order")
		}
		if err := controlValidateSnapshot(r); err != nil {
			return err
		}
		initial := p.Records[r.Country]
		if p.InitialFamilies[r.Country] != initial.CurrentFamily || p.InitialNominalWidths[r.Country] != initial.NominalWidth || r.NominalWidth != initial.NominalWidth {
			return fmt.Errorf("initial family/nominal width receipt is inconsistent")
		}
		for j, owner := range r.Owners {
			if owner.OwnerID != initial.Owners[j].OwnerID || owner.Political != initial.Owners[j].Political {
				return fmt.Errorf("ownership identities changed within control evidence")
			}
		}
	}
	switch p.Status {
	case "complete":
		if p.Failure != "" || len(p.Records) != 183 {
			return fmt.Errorf("complete control path needs all61 endpoints and no failure")
		}
	case "failed":
		if strings.TrimSpace(p.Failure) == "" {
			return fmt.Errorf("failed control path needs its failure explanation")
		}
	case "open":
		if p.Failure != "" {
			return fmt.Errorf("open control path hides a failure")
		}
	default:
		return fmt.Errorf("unknown control path status")
	}
	return nil
}

type controlRowAccumulator struct {
	row              ControlWidthRow
	width, hhi, mass *big.Rat
}

// Descriptive rows never pool distinct case/world/namespace cells or starting
// nominal widths. The three family rows exist even when one has no observed
// paths; its means remain null rather than implying zero width or zero risk.
// First-passage summaries retain failed/open right censoring. Neither rows nor
// summaries filter a primary initial-width comparison on its realized outcome.
func AggregateControlTelemetry(paths []ControlPathTelemetry) (ControlWidthReport, error) {
	out := ControlWidthReport{Schema: "ai-race-v11-control-width-report/1", Contract: ControlWidthContract, Scope: "descriptive actual completed annual endpoints; political normalized control primary, grouped-residual companion; failed/open paths retained; no implicit pooling across experiments or conditional H6 outcome selection", Paths: len(paths)}
	seen := map[string]bool{}
	rows := map[string]*controlRowAccumulator{}
	for _, p := range paths {
		if err := controlValidatePath(p); err != nil {
			return out, err
		}
		pathKey := strings.Join([]string{p.CaseID, p.WorldID, p.Namespace, p.PathID}, "\x00")
		if seen[pathKey] {
			return out, fmt.Errorf("duplicate control path; resume must reuse its receipt")
		}
		seen[pathKey] = true
		switch p.Status {
		case "complete":
			out.CompletedPaths++
		case "failed":
			out.FailedPaths++
		case "open":
			out.OpenPaths++
		}
		lastYear := len(p.Records)/3 - 1
		for c := 0; c < 3; c++ {
			for _, population := range []string{"political_holders", "all_owner_records"} {
				initial := p.Records[c].Political
				if population == "all_owner_records" {
					initial = p.Records[c].AllRecords
				}
				first := ControlFirstPassage{CaseID: p.CaseID, WorldID: p.WorldID, Namespace: p.Namespace, PathID: p.PathID, Country: c, InitialFamily: p.InitialFamilies[c], Population: population, InitialNominalWidth: p.InitialNominalWidths[c], InitialEffectiveWidth: initial.EffectiveWidth, InitialHHI: initial.HHI, InitiallyBelowTwo: initial.BelowTwo, LastObservedYear: lastYear, Status: p.Status, Failure: p.Failure}
				for year := 0; year <= lastYear; year++ {
					r := p.Records[year*3+c]
					metric := r.Political
					if population == "all_owner_records" {
						metric = r.AllRecords
					}
					if metric.BelowTwo {
						y := year
						first.FirstBelowTwoYear = &y
						first.FamilyAtFirstBelowTwo = r.CurrentFamily
						break
					}
				}
				if first.FirstBelowTwoYear == nil {
					first.RightCensored = true
					first.CensorReason = p.Status
					if p.Status == "complete" {
						first.CensorReason = "report_horizon"
					}
				}
				out.FirstPassage = append(out.FirstPassage, first)
			}
		}
		for _, r := range p.Records {
			for _, classification := range []string{"initial", "current"} {
				family := r.CurrentFamily
				if classification == "initial" {
					family = p.InitialFamilies[r.Country]
				}
				for _, metric := range []ControlConcentration{r.Political, r.AllRecords} {
					for _, rowFamily := range []string{"D", "T", "H"} {
						key := fmt.Sprintf("%s\x00%s\x00%s\x00%02d\x00%03d\x00%02d\x00%s\x00%s\x00%s", p.CaseID, p.WorldID, p.Namespace, r.Country, r.Year, p.InitialNominalWidths[r.Country], classification, rowFamily, metric.Population)
						a := rows[key]
						if a == nil {
							a = &controlRowAccumulator{row: ControlWidthRow{CaseID: p.CaseID, WorldID: p.WorldID, Namespace: p.Namespace, Classification: classification, Country: r.Country, Family: rowFamily, Population: metric.Population, InitialNominalWidth: p.InitialNominalWidths[r.Country], Year: r.Year}, width: new(big.Rat), hhi: new(big.Rat), mass: new(big.Rat)}
							rows[key] = a
						}
						if rowFamily != family {
							continue
						}
						a.row.ObservedPaths++
						switch p.Status {
						case "complete":
							a.row.CompletedPaths++
						case "failed":
							a.row.FailedPaths++
						case "open":
							a.row.OpenPaths++
						}
						if metric.BelowTwo {
							a.row.BelowTwoPaths++
						}
						a.width.Add(a.width, new(big.Rat).SetFloat64(metric.EffectiveWidth))
						a.hhi.Add(a.hhi, new(big.Rat).SetFloat64(metric.HHI))
						a.mass.Add(a.mass, new(big.Rat).SetFloat64(metric.TotalControl))
						if a.row.MinimumWidth == nil || metric.EffectiveWidth < *a.row.MinimumWidth {
							v := metric.EffectiveWidth
							a.row.MinimumWidth = &v
						}
						if a.row.MaximumWidth == nil || metric.EffectiveWidth > *a.row.MaximumWidth {
							v := metric.EffectiveWidth
							a.row.MaximumWidth = &v
						}
					}
				}
			}
		}
	}
	keys := make([]string, 0, len(rows))
	for key := range rows {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	for _, key := range keys {
		a := rows[key]
		if a.row.ObservedPaths > 0 {
			n := big.NewRat(int64(a.row.ObservedPaths), 1)
			w := controlFloat(new(big.Rat).Quo(a.width, n))
			h := controlFloat(new(big.Rat).Quo(a.hhi, n))
			m := controlFloat(new(big.Rat).Quo(a.mass, n))
			f := float64(a.row.BelowTwoPaths) / float64(a.row.ObservedPaths)
			a.row.MeanEffectiveWidth = &w
			a.row.MeanHHI = &h
			a.row.MeanTotalControl = &m
			a.row.BelowTwoFrequency = &f
		}
		out.Rows = append(out.Rows, a.row)
	}
	sort.Slice(out.FirstPassage, func(i, j int) bool {
		a, b := out.FirstPassage[i], out.FirstPassage[j]
		return fmt.Sprintf("%s\x00%s\x00%s\x00%s\x00%d\x00%s", a.CaseID, a.WorldID, a.Namespace, a.PathID, a.Country, a.Population) < fmt.Sprintf("%s\x00%s\x00%s\x00%s\x00%d\x00%s", b.CaseID, b.WorldID, b.Namespace, b.PathID, b.Country, b.Population)
	})
	out.AllPathsComplete = len(paths) > 0 && out.CompletedPaths == len(paths)
	return out, nil
}
