package main

import (
	"reflect"
	"testing"
)

func TestRegisteredAmendmentCandidatesAreLegalNestedAndDeterministic(t *testing.T) {
	s, _, _ := powerTestFixture(t, 4, .25)
	current := s.Countries[0].Rule
	finalist := current
	finalist.Rights = RightsRuleSpec{AMin: .5, OMin: 1, Ts: 8, QA: .8, Blocker: "opposition_quorum"}
	finalist.Power = PowerRuleSpec{S: .3, R: 0, Te: 0, Selector: "inner_circle", Purge: true}
	base, err := RegisteredAmendmentCandidates(current, []Institution{finalist}, "d000", 0, 17, false)
	if err != nil {
		t.Fatal(err)
	}
	audit, err := RegisteredAmendmentCandidates(current, []Institution{finalist}, "d000", 0, 17, true)
	if err != nil {
		t.Fatal(err)
	}
	again, err := RegisteredAmendmentCandidates(current, []Institution{finalist}, "d000", 0, 17, false)
	if err != nil || !reflect.DeepEqual(base, again) {
		t.Fatal("registered amendment search depends on mutable RNG state")
	}
	if len(base) != 80 || len(audit) != 320 {
		t.Fatalf("amendment coverage ignores declared caps: %d %d", len(base), len(audit))
	}
	seen := map[Institution]bool{}
	for _, rule := range audit {
		if rule.Validate() != nil || seen[rule] {
			t.Fatal("illegal or duplicate amendment")
		}
		seen[rule] = true
	}
	for _, rule := range base {
		if !seen[rule] {
			t.Fatal("audit grid dropped a primary candidate")
		}
	}
	if !seen[current] || !seen[finalist] {
		t.Fatal("current binding restoration or a class finalist was omitted")
	}
	neighbor := current
	neighbor.Power.Te = 12
	found := false
	for _, rule := range base {
		found = found || rule == neighbor
	}
	if !found {
		t.Fatal("current-rule coordinate alternative omitted")
	}
	if _, err = RegisteredAmendmentCandidates(current, nil, "d000", 0, -1, false); err == nil {
		t.Fatal("invalid global clock accepted")
	}
}

func TestDynamicAnnualAmendmentsRefreshAfterRuleChanges(t *testing.T) {
	s, m, o := annualFixture(t)
	o.DynamicAmendments = true
	resolved, err := annualResolveAmendments(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	for c := range resolved.AmendmentRules {
		if len(resolved.AmendmentRules[c]) != 80 {
			t.Fatal("future amendments missing for a country")
		}
	}
	if o.AmendmentRules[0] != nil {
		t.Fatal("resolution mutated caller options")
	}
	old := resolved.AmendmentRules[0]
	s.Countries[0].Rule.Power.Te = 12
	s.Year++
	next, err := annualResolveAmendments(s, m, o)
	if err != nil {
		t.Fatal(err)
	}
	if reflect.DeepEqual(old, next.AmendmentRules[0]) {
		t.Fatal("future annual agenda retained a stale initial-rule catalog")
	}
	o.AmendmentRules[0] = old
	if _, err = annualResolveAmendments(s, m, o); err == nil {
		t.Fatal("ambiguous static and dynamic agendas accepted")
	}
}
