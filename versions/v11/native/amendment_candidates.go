package main

import "fmt"

// RegisteredAmendmentCandidates uses only the current public rule, frozen
// finalists, world/country identity and global year. It does not inspect a
// private type, realized payoff, class winner or future random event.
// Main candidates are a subset of the larger audit candidate set.
func RegisteredAmendmentCandidates(current Institution, finalists []Institution, world string, country, year int, audit bool) ([]Institution, error) {
	if current.Validate() != nil || world == "" || country < 0 || country > 2 || year < 0 {
		return nil, fmt.Errorf("registered amendment search requires a valid public rule and clock")
	}
	limit := 80
	if audit {
		limit = 320
	}
	seen := map[Institution]bool{}
	rows := []Institution{}
	add := func(rule Institution) {
		rule = rule.Canonical()
		if rule.Validate() == nil && !seen[rule] {
			seen[rule] = true
			rows = append(rows, rule)
		}
	}
	// The unchanged nominal constitution is a binding restoration candidate
	// after emergency capture. Ordinary unchanged proposals are filtered later.
	add(current)
	for _, rule := range finalists {
		if rule.Validate() != nil {
			return nil, fmt.Errorf("invalid frozen amendment finalist")
		}
		add(rule)
	}
	for _, value := range []float64{.3, .4, .5, .67, .8} {
		r := current
		r.Power.S = value
		add(r)
	}
	for _, value := range []float64{0, .51, .67} {
		r := current
		r.Power.R = value
		add(r)
	}
	for _, value := range []int{0, 4, 8, 12} {
		r := current
		r.Power.Te = value
		add(r)
	}
	for _, value := range []string{"all_holders", "inner_circle"} {
		r := current
		r.Power.Selector = value
		add(r)
	}
	for _, value := range []bool{false, true} {
		r := current
		r.Power.Purge = value
		add(r)
	}
	// Emergency intensity/duration is one legal coupled option; invalid
	// intermediate pairs are never needed to enter or leave that option.
	for _, se := range []float64{0, .3, .4} {
		for _, term := range []int{0, 1, 2, 4, 8} {
			r := current
			r.Power.Se, r.Power.Tau = se, term
			add(r)
		}
	}
	for _, value := range []float64{0, .25, .5} {
		r := current
		r.Rights.AMin = value
		add(r)
	}
	for _, value := range []float64{0, .5, 1} {
		r := current
		r.Rights.OMin = value
		add(r)
	}
	for _, value := range []int{0, 4, 8} {
		r := current
		r.Rights.Ts = value
		add(r)
	}
	for _, value := range []float64{.51, .67, .8} {
		r := current
		r.Rights.QA = value
		add(r)
	}
	for _, value := range []string{"none", "opposition_quorum"} {
		r := current
		r.Rights.Blocker = value
		add(r)
	}
	address := RandomAddress{Namespace: "ai-race-v11/public-amendment-catalog/1", World: world, Country: country, Year: year, Event: powerRuleID(current)}
	for attempt := 0; len(rows) < limit && attempt < 100000; attempt++ {
		pick := func(field, size int) int {
			address.Index = uint64(attempt*16 + field)
			return int(AddressedUniform(address) * float64(size))
		}
		r := Institution{Power: PowerRuleSpec{
			S: []float64{.3, .4, .5, .67, .8}[pick(0, 5)], R: []float64{0, .51, .67}[pick(1, 3)],
			Te: []int{0, 4, 8, 12}[pick(2, 4)], Selector: []string{"all_holders", "inner_circle"}[pick(3, 2)],
			Purge: pick(4, 2) == 1, Se: []float64{0, .3, .4}[pick(5, 3)], Tau: []int{0, 1, 2, 4, 8}[pick(6, 5)],
		}, Rights: RightsRuleSpec{
			AMin: []float64{0, .25, .5}[pick(7, 3)], OMin: []float64{0, .5, 1}[pick(8, 3)],
			Ts: []int{0, 4, 8}[pick(9, 3)], QA: []float64{.51, .67, .8}[pick(10, 3)],
			Blocker: []string{"none", "opposition_quorum"}[pick(11, 2)],
		}}
		add(r)
	}
	if len(rows) < limit {
		return nil, fmt.Errorf("deterministic legal amendment coverage exhausted")
	}
	// If explicit finalists alone exceed a search cap, keep them all here.
	// ChoosePowerMove reports the actual bounded-search omissions; no finalist
	// is silently deleted from the declared destination set by this generator.
	return rows, nil
}

func annualResolveAmendments(s SimulationState, m *SimulationModel, o AnnualOptions) (AnnualOptions, error) {
	if !o.DynamicAmendments {
		return o, nil
	}
	if m == nil {
		return o, fmt.Errorf("dynamic amendments require a frozen world")
	}
	for _, rules := range o.AmendmentRules {
		if len(rules) > 0 {
			return o, fmt.Errorf("provide either the registered dynamic agenda or explicit component candidates")
		}
	}
	for c, p := range s.Countries {
		rules, err := RegisteredAmendmentCandidates(p.Rule, o.AmendmentFinalists, m.WorldID, c, s.Year, o.Audit)
		if err != nil {
			return o, err
		}
		o.AmendmentRules[c] = rules
	}
	return o, nil
}
