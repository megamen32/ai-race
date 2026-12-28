package main

import (
	"fmt"
	"math"
	"math/rand"
	"reflect"
	"testing"
)

func nodeClose(a, b float64) bool { return math.Abs(a-b) < 1e-10 }

func TestRuleCatalogAndPreviousWinners(t *testing.T) {
	rules := RuleCatalog()
	if len(rules) != 2640 {
		t.Fatalf("catalog=%d, want 2640", len(rules))
	}
	for _, z := range []struct {
		id     int
		family string
		rule   Rule
	}{
		{0, "T", Rule{S: .3, Trigger: "donor_largest"}},
		{75, "H", Rule{S: .4, TE: 12, SE: .3, Trigger: "near_threshold"}},
		{563, "D", Rule{S: .5, R: .51, TE: 4, Trigger: "donor_largest"}},
	} {
		if rules[z.id] != z.rule || rules[z.id].Family() != z.family {
			t.Fatalf("rule %d=%+v", z.id, rules[z.id])
		}
	}
}

func bruteNodeEndorse(c []float64, proposer int, threshold float64, order []int, u []float64, eps float64) NodeVote {
	var solve func(int, []int) NodeVote
	solve = func(pos int, accepted []int) NodeVote {
		if pos == len(order) {
			support := c[proposer]
			for _, i := range accepted {
				support += c[i]
			}
			return NodeVote{Passed: support+nodeSupportEpsilon >= threshold, Accepted: append([]int(nil), accepted...), Support: support}
		}
		i := order[pos]
		no := solve(pos+1, accepted)
		yes := solve(pos+1, append(append([]int(nil), accepted...), i))
		uy, un := 0., 0.
		if yes.Passed {
			uy = u[i]
		}
		if no.Passed {
			un = u[i]
		}
		if uy > un+eps {
			return yes
		}
		return no
	}
	return solve(0, nil)
}

func TestSequentialEndorsementExactSmall(t *testing.T) {
	rng := rand.New(rand.NewSource(1729))
	for n := 1; n <= 6; n++ {
		for sample := 0; sample < 80; sample++ {
			c, u := make([]float64, n), make([]float64, n)
			sum := 0.
			for i := range c {
				c[i] = rng.Float64()
				sum += c[i]
				u[i] = float64(rng.Intn(3) - 1)
			}
			for i := range c {
				c[i] /= sum
			}
			leader := rng.Intn(n)
			threshold := []float64{.3, .4, .5, .67, .8, 1}[rng.Intn(6)]
			order := rng.Perm(n)
			a := order[:0]
			for _, i := range order {
				if i != leader {
					a = append(a, i)
				}
			}
			order = a
			got := SequentialEndorsement(c, leader, threshold, order, u, 1e-10)
			want := bruteNodeEndorse(c, leader, threshold, order, u, 1e-10)
			if got.Passed != want.Passed || !nodeClose(got.Support, want.Support) || !reflect.DeepEqual(got.Accepted, want.Accepted) {
				t.Fatalf("n=%d c=%v u=%v threshold=%g got=%+v want=%+v", n, c, u, threshold, got, want)
			}
		}
	}
}

func TestBestCoalitionMinimumCardinalityAllActors(t *testing.T) {
	rng := rand.New(rand.NewSource(600))
	for n := 2; n <= 6; n++ {
		for sample := 0; sample < 80; sample++ {
			c, u := make([]float64, n), make([]float64, n)
			sum := 0.
			for i := range c {
				c[i] = rng.Float64()
				sum += c[i]
				u[i] = float64(rng.Intn(3) - 1)
			}
			for i := range c {
				c[i] /= sum
			}
			leader := rng.Intn(n)
			threshold := []float64{.3, .5, .67, .8}[rng.Intn(4)]
			best := n + 1
			for mask := 0; mask < (1 << n); mask++ {
				if mask&(1<<leader) != 0 {
					continue
				}
				support, count, ok := c[leader], 0, true
				for i := range c {
					if mask&(1<<i) != 0 {
						support += c[i]
						count++
						ok = ok && u[i] > 1e-10
					}
				}
				if ok && support+nodeSupportEpsilon >= threshold && count < best {
					best = count
				}
			}
			v := BestCoalition(c, leader, threshold, u, sample%n, 1e-10)
			if v.Passed != (best <= n) || (v.Passed && len(v.Invited) != best) {
				t.Fatalf("best=%d vote=%+v", best, v)
			}
		}
	}
	// The residual owns half the ballot. No resource-coverage cutoff removes it.
	c := []float64{.1, .4, .1, .1, .1, .1, .1}
	u := []float64{1, 1, 1, 1, 1, 1, 1}
	v := BestCoalition(c, 0, .8, u, 0, 1e-10)
	if !v.Passed || v.Support < .8-1e-12 || len(v.Accepted) < 4 {
		t.Fatalf("residual rights lost: %+v", v)
	}
}

func TestPivotalSmallExactAndApproximation(t *testing.T) {
	c := []float64{.3, .3, .2, .2}
	cfg := DefaultNodeConfig()
	dictator := PivotalWeights(c, 0, .3, cfg)
	if !reflect.DeepEqual(dictator, []float64{1, 0, 0, 0}) {
		t.Fatal(dictator)
	}
	for _, v := range PivotalWeights(c, 0, 1, cfg) {
		if !nodeClose(v, .25) {
			t.Fatal("unanimity", v)
		}
	}
	exact := PivotalWeights(c, 0, .5, cfg)
	cfg.ForceApprox = true
	cfg.PivotalSamples = 16384
	approx := PivotalWeights(c, 0, .5, cfg)
	sum := 0.
	for i := range c {
		sum += approx[i]
		if math.Abs(exact[i]-approx[i]) > .015 {
			t.Fatalf("exact=%v approximate=%v", exact, approx)
		}
	}
	if !nodeClose(sum, 1) {
		t.Fatalf("pivotal weights sum=%g", sum)
	}
	if !reflect.DeepEqual(approx, PivotalWeights(c, 0, .5, cfg)) {
		t.Fatal("pivotal numerical draws are not reproducible")
	}
}

func nodeTestInput(n int) NodeInput {
	x := NodeInput{Year: 3, Fund: 100, Rotation: 1, E0: [3]float64{.8, .85, .7}, Noise: make([]float64, n)}
	for grant := 0; grant < 2; grant++ {
		for mode := 0; mode < 3; mode++ {
			x.Values[grant].BranchPV[mode] = [2]float64{5, 40}
			x.Values[grant].Productive[mode] = [2]bool{false, true}
			if mode == 1 {
				x.Values[grant].Transfer[mode] = [2]float64{15, 15}
			}
		}
	}
	return x
}

func TestResourceConservationNoFloorRoundingAndClone(t *testing.T) {
	n := 992
	r, c := make([]float64, n), make([]float64, n)
	for i := range r {
		r[i] = 1 / float64(n)
		c[i] = r[i]
	}
	s, err := NewNodeState(r, c, 81)
	if err != nil {
		t.Fatal(err)
	}
	if s.Control[991] <= 0 {
		t.Fatal("a microactor's initial vote was rounded to zero")
	}
	s.Donor = 991
	s.Recipient = 0
	original := s.Clone()
	cfg := DefaultNodeConfig()
	for k := 0; k < 20; k++ {
		ApplyNodeProject(&s, Rule{S: .5, Trigger: "donor_largest"}, NodeChoice{Passed: true, Mode: 0}, true, k, cfg)
		FinishNodeYear(&s, cfg)
	}
	if err = s.Validate(); err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(s.Resource, original.Resource) {
		t.Fatal("politics changed owned resources")
	}
	// An explicitly executed control transfer may leave an actor dormant;
	// its identity, resource claim and future eligibility must remain present.
	if len(s.Control) != n || len(s.Resource) != n {
		t.Fatal("a dormant actor was deleted")
	}
	s.K[0] = .9
	if original.K[0] != 0 {
		t.Fatal("mutable state clone aliases original")
	}
}

func TestTransferPaidOnceAndUtilitiesUseResourceWeights(t *testing.T) {
	s, _ := NewNodeState([]float64{.1, .5, .3, .1}, []float64{.4, .2, .2, .2}, 0)
	s.Donor = 1
	s.Recipient = 2
	cfg := DefaultNodeConfig()
	cfg.Influence = 0
	cfg.OfficeValue = 0
	cfg.Sigma = 0
	in := nodeTestInput(4)
	r := Rule{S: .5, Trigger: "donor_largest"}
	u := NodeUtilities(s, r, in, cfg, 1, 1, false, .8)
	sum := 0.
	for _, x := range u {
		sum += x
	}
	expected := (.2*5 + .8*40) / 100
	if !nodeClose(sum, expected) {
		t.Fatalf("transfer duplicated in utility: sum=%g expected=%g", sum, expected)
	}
	if !nodeClose(u[0], .1*(expected-.15)) {
		t.Fatalf("cash weighted by control instead of property: %v", u)
	}
}

func TestNonproportionalActorCashAndTransferRefundConserveClaims(t *testing.T) {
	s, _ := NewNodeState([]float64{.6, .3, .1}, []float64{.2, .3, .5}, 0)
	cfg := DefaultNodeConfig()
	cfg.Influence = 0
	cfg.OfficeValue = 0
	cfg.Sigma = 0
	in := nodeTestInput(3)
	in.ActorCash[0][1][0] = []float64{-2, 7, 0}
	in.ActorCash[0][1][1] = []float64{5, 10, 25}
	in.ActorTransferRefund[0][1][0] = []float64{3, 5, 7}
	in.ActorTransferRefund[0][1][1] = []float64{4, 10, 1}
	u := NodeUtilities(s, Rule{S: .5, Trigger: "donor_largest"}, in, cfg, 1, 2, false, .8)
	want := []float64{(.2*(-2) + .8*5 - (.2*3 + .8*4)) / 100, (.2*7 + .8*10 - (.2*5 + .8*10)) / 100, (.8*25 - (.2*7 + .8*1) + 15) / 100}
	sum := 0.
	for i, x := range u {
		sum += x
		if !nodeClose(x, want[i]) {
			t.Fatalf("actor%d national claim=%g, want%g", i, x, want[i])
		}
	}
	if !nodeClose(sum, (.2*5+.8*40)/100) {
		t.Fatal("national cash was pooled by resource weight or transfer credited twice")
	}
}

func TestBlockNeutralityNoiseCRNAndFullActorState(t *testing.T) {
	n := 31
	r := make([]float64, n)
	sum := 0.
	for i := range r {
		r[i] = 1 / float64(i+1)
		sum += r[i]
	}
	for i := range r {
		r[i] /= sum
	}
	s, _ := NewNodeState(r, r, 4)
	s.Donor = 0
	s.Recipient = 10
	before := s.Clone()
	in := nodeTestInput(n)
	for i := range in.Noise {
		in.Noise[i] = math.Sin(float64(i))
	}
	rule := Rule{S: .5, R: .51, TE: 4, SE: .3, Tau: 2, Trigger: "near_threshold"}
	in.NearThreshold = true
	cfg := DefaultNodeConfig()
	cfg.PivotalSamples = 96
	cfg.BlockSize = 1
	a := ChooseNode(s, rule, in, cfg)
	cfg.BlockSize = 17
	b := ChooseNode(s, rule, in, cfg)
	if !reflect.DeepEqual(a, b) {
		t.Fatalf("block size created political effects: a=%+v b=%+v", a, b)
	}
	if !reflect.DeepEqual(s, before) {
		t.Fatal("choose mutated trajectory state")
	}
	if len(a.Utilities) != n {
		t.Fatal("residual actor utility omitted")
	}
	if !reflect.DeepEqual(b, ChooseNode(s, rule, in, cfg)) {
		t.Fatal("CRN replay differs")
	}
}

func TestNearThresholdIsPhysicalFlagAndGrantUsesOldQuorum(t *testing.T) {
	s, _ := NewNodeState([]float64{.3, .3, .2, .2}, []float64{.3, .3, .2, .2}, 0)
	rule := Rule{S: .8, SE: .3, Tau: 2, Trigger: "near_threshold"}
	in := nodeTestInput(4)
	if NodeCanGrant(s, rule, in) {
		t.Fatal("near threshold inferred from year")
	}
	in.NearThreshold = true
	if !NodeCanGrant(s, rule, in) {
		t.Fatal("physical threshold flag ignored")
	}
	if NodeThreshold(s, rule) != .8 {
		t.Fatal("emergency authorized under own reduced threshold")
	}
	ApplyNodeProject(&s, rule, NodeChoice{Passed: true, Mode: 1, Grant: true}, false, 3, DefaultNodeConfig())
	if !s.Active || s.Expiry != 5 || NodeThreshold(s, rule) != .3 {
		t.Fatalf("bad grant state %+v", s)
	}
}

func TestSingletonNoArtificialVoter(t *testing.T) {
	s, err := NewNodeState([]float64{1}, []float64{1}, 0)
	if err != nil {
		t.Fatal(err)
	}
	in := nodeTestInput(1)
	cfg := DefaultNodeConfig()
	r := Rule{S: .8, R: .67, TE: 4, Trigger: "donor_largest"}
	x := ChooseNode(s, r, in, cfg)
	if !x.Passed || x.Support != 1 || len(x.Coalition) != 0 {
		t.Fatalf("singleton %+v", x)
	}
	ApplyNodeProject(&s, r, x, true, 0, cfg)
	log := NodePowerStep(&s, r, NodePowerInput{Year: 0, Fund: 100, FundFraction: .1, AvailableFraction: .5}, cfg)
	if log.PurgeTarget != -1 || log.Coup || log.Vote || len(s.Control) != 1 {
		t.Fatal("singleton acquired artificial politics")
	}
	s.Active = true
	s.Expiry = 1
	NodePowerStep(&s, r, NodePowerInput{Year: 0, Fund: 100, FundFraction: .1, AvailableFraction: .5}, cfg)
	if s.Active {
		t.Fatal("singleton's finite emergency failed to expire")
	}
}

func bruteNodeChoice(s NodeState, r Rule, in NodeInput, cfg NodeConfig) NodeChoice {
	best := NodeChoice{Mode: 3, Target: -1, Utilities: make([]float64, len(s.Control))}
	grants := 1
	if NodeCanGrant(s, r, in) {
		grants = 2
	}
	for grant := 0; grant < grants; grant++ {
		for mode := 0; mode < 3; mode++ {
			if mode == 1 && !cfg.CompensationEnabled {
				continue
			}
			last := 1
			if mode == 1 {
				last = len(s.Control)
			}
			for q := 0; q < last; q++ {
				target := -1
				if mode == 1 {
					target = q
				}
				compensated := nodeCompensated(s, in.Values[grant], mode, target, in.Fund, cfg)
				execution := nodeExecution(s, in, cfg, mode, compensated)
				u := NodeUtilities(s, r, in, cfg, mode, target, grant == 1, execution)
				if u[s.Leader] <= best.LeaderUtility+cfg.TieEpsilon {
					continue
				}
				passing := false
				for mask := 0; mask < (1 << len(s.Control)); mask++ {
					if mask&(1<<s.Leader) != 0 {
						continue
					}
					var order []int
					for z := 0; z < len(s.Control); z++ {
						i := (in.Rotation + z) % len(s.Control)
						if mask&(1<<i) != 0 {
							order = append(order, i)
						}
					}
					if bruteNodeEndorse(s.Control, s.Leader, NodeThreshold(s, r), order, u, cfg.TieEpsilon).Passed {
						passing = true
						break
					}
				}
				if passing {
					best = NodeChoice{Passed: true, Mode: mode, Target: target, Grant: grant == 1, Compensated: compensated, Execution: execution, LeaderUtility: u[s.Leader], Utilities: u}
				}
			}
		}
	}
	return best
}

func TestOptimizedProjectSearchMatchesExhaustiveSmallGame(t *testing.T) {
	rng := rand.New(rand.NewSource(20261213))
	cfg := DefaultNodeConfig()
	for sample := 0; sample < 160; sample++ {
		n := 2 + rng.Intn(5)
		resource, control := make([]float64, n), make([]float64, n)
		sumR, sumC := 0., 0.
		for i := range resource {
			resource[i] = rng.Float64()
			control[i] = rng.Float64()
			sumR += resource[i]
			sumC += control[i]
		}
		for i := range resource {
			resource[i] /= sumR
			control[i] /= sumC
		}
		s, _ := NewNodeState(resource, control, rng.Intn(n))
		s.Donor = rng.Intn(n)
		s.Recipient = (s.Donor + 1) % n
		for i := range s.K {
			s.K[i] = rng.Float64()
		}
		s.Alignment = rng.Float64()
		r := Rule{S: []float64{.3, .5, .67, .8}[rng.Intn(4)], R: .51, TE: 4, Trigger: "donor_largest"}
		if r.S > .3 {
			r.SE = .3
			r.Tau = 2
			r.Trigger = "near_threshold"
		}
		in := nodeTestInput(n)
		in.NearThreshold = true
		in.Rotation = rng.Intn(n)
		for i := range in.Noise {
			in.Noise[i] = rng.NormFloat64()
		}
		for grant := range in.Values {
			for mode := 0; mode < 3; mode++ {
				in.Values[grant].BranchPV[mode] = [2]float64{20 * rng.NormFloat64(), 70 * rng.Float64()}
				in.Values[grant].Transfer[mode] = [2]float64{}
				if mode == 1 {
					in.Values[grant].Transfer[mode] = [2]float64{20 * rng.Float64(), 20 * rng.Float64()}
				}
			}
		}
		got, want := ChooseNode(s, r, in, cfg), bruteNodeChoice(s, r, in, cfg)
		if got.Passed != want.Passed || got.Mode != want.Mode || got.Target != want.Target || got.Grant != want.Grant || !nodeClose(got.LeaderUtility, want.LeaderUtility) {
			t.Fatalf("sample=%d optimized=%+v exhaustive=%+v", sample, got, want)
		}
	}
}

func TestPowerStageConservesFullStateAndCosts(t *testing.T) {
	cfg := DefaultNodeConfig()
	cfg.ActionCandidates = 0
	for n := 2; n <= 6; n++ {
		for sample := 0; sample < 50; sample++ {
			r := make([]float64, n)
			sum := 0.
			for i := range r {
				r[i] = 1 / float64(i+1)
				sum += r[i]
			}
			for i := range r {
				r[i] /= sum
			}
			s, _ := NewNodeState(r, r, sample%n)
			s.Donor = (sample + 1) % n
			s.Recipient = (sample + 2) % n
			for i := range s.K {
				s.K[i] = float64((sample+i)%10) / 10
			}
			s.Fear = .3
			s.Active = true
			s.Expiry = sample
			s.Skill = .8
			original := s.Clone()
			rule := Rule{S: .67, Purge: true, R: .51, TE: 4, SE: .3, Tau: 2, Trigger: "near_threshold"}
			in := NodePowerInput{Year: sample, Rotation: sample % n, Fund: 100, FundFraction: .1, AvailableFraction: .03,
				PurgeDraw: func(int) float64 { return float64(sample % 2) }, ExpiryDraw: float64(sample % 2), CoupDraw: float64(sample % 2),
				CashForecast: func(s NodeState) float64 { return 1000 * s.Skill }}
			log := NodePowerStep(&s, rule, in, cfg)
			if err := s.Validate(); err != nil {
				t.Fatalf("n=%d sample=%d: %v", n, sample, err)
			}
			if !reflect.DeepEqual(s.Resource, original.Resource) || !reflect.DeepEqual(s.ActorIDs, original.ActorIDs) {
				t.Fatal("power action changed ownership or deleted identity")
			}
			if log.Cost < 0 || log.Cost > in.AvailableFraction+1e-12 {
				t.Fatalf("unfunded power action: %+v", log)
			}
			expected := 0.
			if log.PurgeTarget >= 0 {
				expected += cfg.Chi
			}
			if log.Resisted {
				expected += cfg.ResistanceCost
			}
			if log.Coup {
				expected += cfg.ResistanceCost
			}
			if !nodeClose(log.Cost, expected) {
				t.Fatalf("power expense repeated: %+v", log)
			}
			if log.Replaced != (s.Leader != original.Leader) {
				t.Fatal("turnover event disconnected from next state")
			}
		}
	}
}

func TestPowerUsesActualNationalCashAndGDPIncidence(t *testing.T) {
	s, _ := NewNodeState([]float64{.6, .4}, []float64{.9, .1}, 0)
	cfg := DefaultNodeConfig()
	cfg.ActionCandidates = 0
	r := Rule{S: .3, Purge: true, Trigger: "donor_largest"}
	in := NodePowerInput{Fund: 100, FundFraction: .1, AvailableFraction: .5, CostShares: []float64{.01, .99}, CashForecast: func(NodeState) float64 { return 1000 }}
	before := s.Clone()
	log := NodePowerLog{}
	if nodeChoosePurge(s, r, in, cfg, &log) < 0 {
		t.Fatal("test must have a profitable purge under unchanged national cash")
	}
	// Aggregate future money is identical, but the incumbent's own country
	// loses fifty units when competence is damaged. That private loss matters.
	in.CashForecastActors = func(state NodeState) []float64 {
		if state.Skill < 1 {
			return []float64{50, 950}
		}
		return []float64{100, 900}
	}
	if nodeChoosePurge(s, r, in, cfg, &log) >= 0 {
		t.Fatal("power utility replaced national cash with a pooled resource claim")
	}
	cost := cfg.ResistanceCost / in.FundFraction
	shares := nodePowerCostShares(s, in)
	sum := 0.
	for i := range shares {
		value := nodeCoupUtility([]float64{0, 0}, []float64{0, 0}, shares, .5, cost, i)
		sum += value
		if !nodeClose(value, -cost*in.CostShares[i]) {
			t.Fatal("power cost used ownership rather than actual GDP")
		}
	}
	if !nodeClose(sum, -cost) || !reflect.DeepEqual(s, before) {
		t.Fatal("cost incidence created money or mutated immutable resource shares")
	}
}

func TestCoupApproximationFeasibleAndMonotoneCaseExact(t *testing.T) {
	rng := rand.New(rand.NewSource(7331))
	cfg := DefaultNodeConfig()
	cfg.CoupGridPoints = 17
	maxGap := 0.
	misses := 0
	for sample := 0; sample < 400; sample++ {
		n := 3 + rng.Intn(4)
		control := make([]float64, n)
		sum := 0.
		for i := range control {
			control[i] = rng.Float64()
			sum += control[i]
		}
		for i := range control {
			control[i] /= sum
		}
		s, _ := NewNodeState(control, control, 0)
		uy, un := make([]float64, n), make([]float64, n)
		for i := range uy {
			un[i] = rng.Float64() - .7
			uy[i] = un[i] + rng.Float64()
			if sample >= 200 {
				uy[i] = rng.Float64() - .5
			}
		}
		in := NodePowerInput{FundFraction: .1}
		candidate := 1
		exact := nodeExactCoup(s, candidate, uy, un, in, cfg)
		approx := nodeApproxCoup(s, candidate, uy, un, in, cfg)
		if approx.utility > exact.utility+1e-10 {
			t.Fatal("approximate action exceeded exhaustive best")
		}
		for _, i := range approx.coalition {
			if nodeCoupUtility(uy, un, s.Resource, approx.probability, cfg.ResistanceCost/in.FundFraction, i) <= cfg.TieEpsilon {
				t.Fatal("unwilling actor included in approximate coup")
			}
		}
		gap := exact.utility - approx.utility
		if gap > maxGap {
			maxGap = gap
		}
		if gap > 1e-10 {
			misses++
		}
		if sample < 200 && gap > 1e-10 {
			t.Fatalf("monotone case failed: exact=%+v approximate=%+v", exact, approx)
		}
	}
	t.Logf("400 finite coup games: approximate utility gap max %.9g; %d differing solutions; monotone 200 cases exact", maxGap, misses)
}

func BenchmarkNodeChooseAndPower(b *testing.B) {
	for _, n := range []int{6, 149, 992} {
		b.Run(fmt.Sprintf("actors_%d", n), func(b *testing.B) {
			resource := make([]float64, n)
			sum := 0.
			for i := range resource {
				resource[i] = 1 / math.Pow(float64(i+1), .7)
				sum += resource[i]
			}
			for i := range resource {
				resource[i] /= sum
			}
			base, _ := NewNodeState(resource, resource, 0)
			base.Donor = 1
			base.Recipient = n - 1
			cfg := DefaultNodeConfig()
			input := nodeTestInput(n)
			rule := Rule{S: .5, Purge: true, R: .51, TE: 4, Trigger: "donor_largest"}
			power := NodePowerInput{Year: 3, Fund: 100, FundFraction: .1, AvailableFraction: .5, PurgeDraw: func(int) float64 { return .4 }, ExpiryDraw: .4, CoupDraw: .4, CashForecast: func(s NodeState) float64 { return s.Skill * 1000 }}
			b.ReportAllocs()
			b.ResetTimer()
			for k := 0; k < b.N; k++ {
				s := base.Clone()
				choice := ChooseNode(s, rule, input, cfg)
				ApplyNodeProject(&s, rule, choice, true, 3, cfg)
				NodePowerStep(&s, rule, power, cfg)
				FinishNodeYear(&s, cfg)
			}
		})
	}
}
