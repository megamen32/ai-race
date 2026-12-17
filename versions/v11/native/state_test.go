package main

import (
	"encoding/json"
	"math"
	"reflect"
	"testing"
)

func stateFixture(t *testing.T, width int) (PoliticalCountry, [3]float64) {
	t.Helper()
	physical := [3]float64{153848.5, 9.7, 10.67}
	params := map[string]float64{"trust_mean": .2, "trust_concentration": 2, "loyalty_trust_correlation": .4}
	address := RandomAddress{Namespace: "state-test/types", World: "c000", Path: 17, Country: 0, Year: 0, Event: "initial"}
	p, err := InitializePoliticalCountry(width, .25, .1, params, address, physical)
	if err != nil {
		t.Fatal(err)
	}
	return p, physical
}

func TestStateInstitutionMatchesDeclaredCatalog(t *testing.T) {
	p := PowerRuleSpec{S: .67, R: .51, Te: 4, Selector: "all_holders"}
	if err := p.Validate(); err != nil || p.Family() != "D" {
		t.Fatalf("valid D: %v %s", err, p.Family())
	}
	p.Purge = true
	if p.Family() != "H" {
		t.Fatal("scheduled removal plus purge must be H")
	}
	p.R, p.Te = 0, 0
	if p.Family() != "T" {
		t.Fatal("coup-only unscheduled rule must be T")
	}
	p.Se, p.Tau = .3, 2
	if err := p.Validate(); err != nil {
		t.Fatal(err)
	}
	p.Se = .8
	if err := p.Validate(); err == nil {
		t.Fatal("emergency support must be below current support")
	}
	p.Se, p.Tau = 0, 2
	if err := p.Validate(); err == nil {
		t.Fatal("inactive emergency cannot have a term")
	}
	r := RightsRuleSpec{AMin: .5, OMin: 1, Ts: 8, QA: .67, Blocker: "none"}.Canonical()
	if r.AMin != 0 || r.OMin != 0 || r.Ts != 8 {
		t.Fatal("unprotected promises must have zero effective floors")
	}
	if err := r.Validate(); err != nil {
		t.Fatal(err)
	}
	var decoded Institution
	if err := json.Unmarshal([]byte(`{"power":{"s":0.67,"r":0.51,"te":4,"selector":"all_holders","purge":false,"se":0,"tau":0},"rights":{"a_min":0,"o_min":0,"ts":0,"q_a":0.67,"blocker":"none"}}`), &decoded); err != nil {
		t.Fatal(err)
	}
	if err := decoded.Validate(); err != nil || decoded.Family() != "D" {
		t.Fatalf("catalog JSON mapping failed: %+v %v", decoded, err)
	}
}

func TestStateBetaQuantileAgainstScipy117(t *testing.T) {
	// Independent scipy.stats.beta.ppf fixture, SciPy 1.17.0; generated before
	// implementing the Go quantile. The tail row catches fixed-width bisection
	// that cannot reach the small quantiles of shape parameters below one.
	fixtures := [][4]float64{
		{.01, .4, 1.6, 5.5961328218715444e-6},
		{.2, .4, 1.6, .01005395847175166},
		{.8, .4, 1.6, .38310058602266311},
		{.999, .4, 1.6, .97274177145753316},
		{.01, 1.6, .4, .11257520047922689},
		{.5, 1.6, .4, .89648651179676853},
		{.95, 1.6, .4, .99968712546235583},
		{1e-12, .4, 1.6, 5.5961194004284974e-31},
		{.123, 4, 16, .10246671798499553},
		{.5, 4, 16, .18988518275917562},
		{.99, 4, 16, .43873401939260304},
		{.123, 16, 4, .69472481650444584},
		{.5, 10, 10, .5},
		{.123, 2, 2, .21912072629667415},
		{.999999, 2, 2, .99942253856619967},
		{.5, 2, 8, .17961961198036097},
		{.0001, 2, 8, .0016731871301386531},
	}
	for _, f := range fixtures {
		got, err := BetaQuantile(f[0], f[1], f[2])
		if err != nil {
			t.Fatal(err)
		}
		tolerance := 2e-11 * f[3]
		if f[3] > .5 {
			tolerance = 4e-14
		}
		if math.IsNaN(got) || math.Abs(got-f[3]) > tolerance {
			t.Fatalf("Beta(%g,%g) p=%g: got %.17g, scipy %.17g", f[1], f[2], f[0], got, f[3])
		}
	}
	for _, p := range []float64{0, 1} {
		got, err := BetaQuantile(p, .4, 1.6)
		if err != nil || got != p {
			t.Fatalf("endpoint %g: %g %v", p, got, err)
		}
	}
	for _, f := range [][3]float64{{-.1, 2, 2}, {1.1, 2, 2}, {.5, 0, 2}, {.5, 2, -1}, {math.NaN(), 2, 2}, {.5, math.Inf(1), 2}} {
		if _, err := BetaQuantile(f[0], f[1], f[2]); err == nil {
			t.Fatal("invalid beta input accepted")
		}
	}
}

func TestStateWidthChangesOnlyNonleaderPartition(t *testing.T) {
	var first, wide PoliticalCountry
	for _, width := range []int{2, 4, 20} {
		p, physical := stateFixture(t, width)
		if len(p.Holders) != width+1 || p.Holders[0].Control != .25 || p.Holders[width].Control != .1 || p.Holders[width].Political {
			t.Fatal("leader/residual/width contract changed")
		}
		if err := p.ValidateAgainstPhysical(physical); err != nil {
			t.Fatal(err)
		}
		var assets [3]float64
		mass := 0.
		for i, h := range p.Holders {
			mass += h.Control
			for d := 0; d < 3; d++ {
				if math.Abs(h.Allocation[d]-h.Control/3) > 1e-15 {
					t.Fatal("initial directional mass differs")
				}
				for stock := 0; stock < 3; stock++ {
					assets[stock] += h.Assets[d][stock]
				}
			}
			if i > 0 && i < width && math.Abs(h.Control-.65/float64(width-1)) > 1e-15 {
				t.Fatal("remaining mass must split evenly")
			}
		}
		if math.Abs(mass-1) > 1e-12 {
			t.Fatal("resource mass changed with width")
		}
		for stock := 0; stock < 3; stock++ {
			if math.Abs(assets[stock]-physical[stock]) > 1e-12*math.Max(1, physical[stock]) {
				t.Fatal("direction-tagged assets must partition existing stock")
			}
		}
		if width == 2 {
			first = p
		}
		if width == 20 {
			wide = p
		}
	}
	for i := 0; i < 2; i++ {
		a, b := first.Holders[i], wide.Holders[i]
		if a.ID != b.ID || a.Person != b.Person || a.Trust != b.Trust || a.Loyalty != b.Loyalty || a.Competence != b.Competence || a.OwnTarget != b.OwnTarget {
			t.Fatal("width changed an existing holder's latent draw")
		}
	}
	a, b := first.Holders[len(first.Holders)-1], wide.Holders[len(wide.Holders)-1]
	if a.ID != b.ID || a.Trust != b.Trust || a.OwnTarget != b.OwnTarget {
		t.Fatal("residual identity must not depend on width")
	}
	if first.Transparency != 0 || first.Holders[0].Autonomy != 0 {
		t.Fatal("initial voluntary actions must not be inherited from a candidate class")
	}
}

func TestStateInitializationDeterministicAndCopulaSeparated(t *testing.T) {
	a, _ := stateFixture(t, 4)
	b, _ := stateFixture(t, 4)
	if !reflect.DeepEqual(a, b) {
		t.Fatal("same address must give identical initial state")
	}
	params := map[string]float64{"trust_mean": .2, "trust_concentration": 2, "loyalty_trust_correlation": -.4}
	address := RandomAddress{Namespace: "state-test/types", World: "c000", Path: 17, Country: 0, Year: 0, Event: "initial"}
	c, err := InitializePoliticalCountry(4, .25, .1, params, address, [3]float64{153848.5, 9.7, 10.67})
	if err != nil {
		t.Fatal(err)
	}
	changed := false
	for i, h := range a.Holders {
		if h.Trust != c.Holders[i].Trust || h.Competence != c.Holders[i].Competence || h.OwnTarget != c.Holders[i].OwnTarget {
			t.Fatal("copula parameter changed an independent marginal draw")
		}
		changed = changed || h.Loyalty != c.Holders[i].Loyalty
	}
	if !changed {
		t.Fatal("loyalty copula had no effect")
	}
	for _, mean := range []float64{0, 1} {
		params["trust_mean"] = mean
		c, err = InitializePoliticalCountry(4, .25, 0, params, address, [3]float64{1, 1, 1})
		if err != nil {
			t.Fatal(err)
		}
		for _, h := range c.Holders {
			if h.Trust != mean {
				t.Fatal("endpoint trust must be a degenerate type")
			}
		}
	}
}

func TestStateCloneAndValidationProtectOwnership(t *testing.T) {
	p, physical := stateFixture(t, 4)
	q := p.Clone()
	q.Holders[0].Assets[0][0] += 1
	if p.Holders[0].Assets[0][0] == q.Holders[0].Assets[0][0] {
		t.Fatal("clone aliases holder state")
	}
	if err := q.ValidateAgainstPhysical(physical); err == nil {
		t.Fatal("specific assets exceeding the physical stock accepted")
	}
	q = p.Clone()
	q.Holders[1].Allocation[0] += .01
	if err := q.Validate(); err == nil {
		t.Fatal("allocation row exceeding control accepted")
	}
	q = p.Clone()
	q.Leader = len(q.Holders) - 1
	if err := q.Validate(); err == nil {
		t.Fatal("nonvoting residual became incumbent")
	}
	q = p.Clone()
	q.Rule.Rights = RightsRuleSpec{AMin: .5, OMin: .5, QA: .67, Blocker: "opposition_quorum"}
	if err := q.Validate(); err == nil {
		t.Fatal("installed protected floors can be silently violated")
	}
}

func TestStateDecisionViewCannotSeeOtherTrueReturnsOrTypes(t *testing.T) {
	p, _ := stateFixture(t, 4)
	reports := []float64{.1, .2, .3, .4, .5}
	v, err := BuildDecisionView(p, 0, reports, .6)
	if err != nil {
		t.Fatal(err)
	}
	q := p.Clone()
	q.Holders[1].Trust = .999
	q.Holders[1].Competence = .11
	q.Holders[1].Loyalty = .99
	q.Holders[1].OwnTarget = [3]float64{1, 0, 0}
	q.Holders[1].LastReturn = 12345
	q.Holders[1].LastInvested = 654
	q.Holders[1].Exposure[0] = 300
	q.Holders[1].OwnInvestment[1] = 100
	w, err := BuildDecisionView(q, 0, reports, .6)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(v, w) || v.InformationKey != w.InformationKey {
		t.Fatal("hidden state leaked into permitted observation or its key")
	}
	q.Holders[0].LastReturn = 12
	w, err = BuildDecisionView(q, 0, reports, .6)
	if err != nil {
		t.Fatal(err)
	}
	if w.InformationKey == v.InformationKey || w.Own.LastReturn != 12 {
		t.Fatal("own realized private payoff must enter own information")
	}
	reports[1] = 9
	if v.PublicReports[1] != .2 {
		t.Fatal("decision report buffer aliases caller")
	}
	w, err = BuildDecisionView(p, 0, reports, .6)
	if err != nil {
		t.Fatal(err)
	}
	if w.InformationKey == v.InformationKey {
		t.Fatal("changed public evidence must change information key")
	}
	if len(v.InformationKey) != 64 {
		t.Fatal("information key must be a SHA256 identity")
	}
}

func TestStateRejectsInvalidInitializationAndObservations(t *testing.T) {
	p, _ := stateFixture(t, 4)
	for _, bad := range []struct {
		actor   int
		reports []float64
		signal  float64
	}{{-1, []float64{0, 0, 0, 0, 0}, 0}, {0, []float64{0}, 0}, {0, []float64{0, 0, math.NaN(), 0, 0}, 0}, {0, []float64{0, 0, 0, 0, 0}, math.Inf(1)}} {
		if _, err := BuildDecisionView(p, bad.actor, bad.reports, bad.signal); err == nil {
			t.Fatal("invalid observation accepted")
		}
	}
	address := RandomAddress{Namespace: "test", World: "x"}
	for _, bad := range []map[string]float64{nil, {"trust_mean": .2, "trust_concentration": 0, "loyalty_trust_correlation": 0}, {"trust_mean": -.2, "trust_concentration": 2, "loyalty_trust_correlation": 0}, {"trust_mean": .2, "trust_concentration": 2, "loyalty_trust_correlation": 1.1}} {
		if _, err := InitializePoliticalCountry(4, .25, 0, bad, address, [3]float64{1, 1, 1}); err == nil {
			t.Fatal("invalid latent type specification accepted")
		}
	}
}

func TestStateAutonomyAblationPreservesRecordedInstitution(t *testing.T) {
	p, _ := stateFixture(t, 4)
	p.Rule.Rights = RightsRuleSpec{AMin: .5, OMin: .5, Ts: 8, QA: .67, Blocker: "opposition_quorum"}
	p.Transparency = .5
	initialRule := p.Rule
	if p.Validate() == nil {
		t.Fatal("ordinary state violates its effective autonomy floor")
	}
	p.AutonomyDisabled = true
	if err := p.Validate(); err != nil {
		t.Fatal(err)
	}
	if p.Rule != initialRule || p.Rule.Family() != "D" {
		t.Fatal("mechanism-off intervention rewrote theta or family")
	}
	v, err := BuildDecisionView(p, 0, []float64{0, 0, 0, 0, 0}, 0)
	if err != nil || !v.AutonomyDisabled || v.Rule != initialRule {
		t.Fatalf("intervention or original rights missing from public view: %v", err)
	}
	p.Holders[0].Autonomy = .01
	if p.Validate() == nil {
		t.Fatal("disabled autonomy must remain exactly zero")
	}
}

func TestStateFundingDoesNotEraseBeneficiaryMemory(t *testing.T) {
	p, _ := stateFixture(t, 4)
	for _, h := range p.Holders {
		if h.ProgramFunding != [3]float64{1, 1, 1} {
			t.Fatal("initial program funding must be fully available")
		}
	}
	p.Holders[0].Exposure = [3]float64{10, 20, 30}
	p.Holders[0].ProgramFunding = [3]float64{0, .25, 1}
	p.Holders[0].Expiry = [3]int{0, 1, 2}
	if err := p.Validate(); err != nil {
		t.Fatal(err)
	}
	v, err := BuildDecisionView(p, 0, []float64{0, 0, 0, 0, 0}, 0)
	if err != nil {
		t.Fatal(err)
	}
	if v.Own.Exposure != [3]float64{10, 20, 30} || v.Own.ProgramFunding != [3]float64{0, .25, 1} {
		t.Fatal("funding/expiry removed the underlying beneficiary exposure")
	}
	q := p.Clone()
	q.Holders[1].ProgramFunding[0] = .1
	w, err := BuildDecisionView(q, 0, []float64{0, 0, 0, 0, 0}, 0)
	if err != nil {
		t.Fatal(err)
	}
	if v.InformationKey != w.InformationKey {
		t.Fatal("another holder's hidden funding ledger leaked without a public report")
	}
	p.Holders[0].ProgramFunding[0] = 1.01
	if p.Validate() == nil {
		t.Fatal("funding above one accepted")
	}
}

func TestStateCompetenceDamageRetainsIndividualBase(t *testing.T) {
	p, _ := stateFixture(t, 4)
	for _, h := range p.Holders {
		if h.Competence != h.BaseCompetence {
			t.Fatal("undamaged initial capability differs from its individual base")
		}
	}
	base := p.Holders[0].BaseCompetence
	p.Holders[0].Competence *= .5
	if err := p.Validate(); err != nil {
		t.Fatal(err)
	}
	v, err := BuildDecisionView(p, 0, []float64{0, 0, 0, 0, 0}, 0)
	if err != nil {
		t.Fatal(err)
	}
	if v.Own.BaseCompetence != base || v.Own.Competence != .5*base {
		t.Fatal("private capability base changed under damage")
	}
	p.Holders[0].Competence = base + .01
	if p.Validate() == nil {
		t.Fatal("current competence exceeded its immutable candidate base")
	}
}

func TestStateCapturedEmergencyRequiresUnderlyingDelegation(t *testing.T) {
	p, _ := stateFixture(t, 4)
	p.EmergencyCaptured = true
	if p.Validate() == nil {
		t.Fatal("captured delegation appeared without a legal E coordinate")
	}
	p.Rule.Power.Se = .3
	p.Rule.Power.Tau = 2
	if err := p.Validate(); err != nil {
		t.Fatal(err)
	}
	v, err := BuildDecisionView(p, 0, []float64{0, 0, 0, 0, 0}, 0)
	if err != nil {
		t.Fatal(err)
	}
	if !v.EmergencyCaptured || !p.Clone().EmergencyCaptured {
		t.Fatal("capture memory was lost in clone/public projection")
	}
	p.EmergencyCaptured = false
	w, err := BuildDecisionView(p, 0, []float64{0, 0, 0, 0, 0}, 0)
	if err != nil {
		t.Fatal(err)
	}
	if v.InformationKey == w.InformationKey {
		t.Fatal("observable capture state omitted from information key")
	}
}
