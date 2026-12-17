package main

import "fmt"

// Homogeneous bootstrap experiments remain replayable. New on-policy training
// can bind the focal institution/width and the protocol's unchanged rivals.
// Width/Rule still name the focal country; no rival defaults are invented here.
func trainingConfiguration(width int, rule Institution, widths *[3]int, rules *[3]Institution) ([3]int, [3]Institution, error) {
	w, r := [3]int{width, width, width}, [3]Institution{rule, rule, rule}
	if (widths == nil) != (rules == nil) {
		return w, r, fmt.Errorf("training widths and institutions must be supplied together")
	}
	if widths != nil {
		w, r = *widths, *rules
		if w[0] != width || r[0] != rule {
			return w, r, fmt.Errorf("focal training identity differs from its full country configuration")
		}
	}
	for c := 0; c < 3; c++ {
		if w[c] < 2 || w[c] > 20 {
			return w, r, fmt.Errorf("training country width outside2..20")
		}
		if err := r[c].Validate(); err != nil {
			return w, r, err
		}
	}
	return w, r, nil
}
