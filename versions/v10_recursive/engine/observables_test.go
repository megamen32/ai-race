package main

import (
	"encoding/json"
	"math"
	"reflect"
	"testing"
)

func TestCourseTrackerCompletedAndRightCensoredLags(t *testing.T) {
	tracker := NewCourseTracker()
	tracker.ObserveYear(.8, true)
	tracker.ObserveYear(1, true)
	tracker.StartCourse(2, 1)
	tracker.ObserveYear(.4, true)
	tracker.ObserveYear(.8, true)
	tracker.ObserveYear(.2, false) // Later loss cannot erase an observed first hit.
	tracker.StartCourse(5, 2)
	tracker.ObserveYear(.79, true)
	tracker.StartCourse(6, 3)
	tracker.ObserveYear(.25, true)
	tracker.ObserveYear(.5, true)
	got := tracker.Finish(8)
	if got.Lag80Events != 1 || got.Lag80Censored != 2 || got.Lag80EventYears != 2 || got.Lag80ObservedYears != 5 {
		t.Fatalf("wrong event/censor counts or elapsed durations: %+v", got)
	}
	if len(got.Episodes) != 4 {
		t.Fatal("lost course episodes")
	}
	initial, event, nextCourse, horizon := got.Episodes[0], got.Episodes[1], got.Episodes[2], got.Episodes[3]
	if !initial.Initial || initial.Lag80Eligible || initial.Lag80Event || initial.Lag80Censored || initial.Lag80Years != 0 {
		t.Fatal("initial course counted as a reorientation")
	}
	if !event.Lag80Eligible || !event.Lag80Event || event.Lag80Censored || event.Lag80Years != 2 || event.Years != 3 || event.StartYear != 2 || event.EndYear != 5 {
		t.Fatalf("wrong completed lag: %+v", event)
	}
	if !nextCourse.Lag80Censored || nextCourse.Lag80Years != 1 || nextCourse.EndReason != "oracle_change" {
		t.Fatalf("next oracle change was not right censoring: %+v", nextCourse)
	}
	if !horizon.Lag80Censored || horizon.Lag80Years != 2 || horizon.EndReason != "horizon" {
		t.Fatalf("horizon was not right censoring: %+v", horizon)
	}
	if got.D4Eligible != 0 || got.D4Success != 0 || got.D4Censored != 4 {
		t.Fatal("short episodes entered the D4 denominator")
	}
	if !reflect.DeepEqual(got, tracker.Finish(8)) {
		t.Fatal("Finish changed an already closed tracker")
	}
	got.Episodes[0].CourseID = 99
	if tracker.Finish(8).Episodes[0].CourseID != 0 {
		t.Fatal("returned metrics expose the tracker's episode storage")
	}
}

func TestCourseTrackerD4UsesFirstFourFundedYearsAndExplicitDenominators(t *testing.T) {
	tracker := NewCourseTracker()
	for i := 0; i < 4; i++ {
		tracker.ObserveYear(float64(i+1)/4, true)
	}
	tracker.ObserveYear(1, false) // Fifth year cannot reverse D4 success.
	tracker.StartCourse(5, 1)
	for i := 0; i < 4; i++ {
		tracker.ObserveYear(float64(i+1)/4, i != 1)
	}
	tracker.StartCourse(9, 2)
	for i := 0; i < 3; i++ {
		tracker.ObserveYear(1, true)
	}
	got := tracker.Finish(12)
	if got.D4Eligible != 2 || got.D4Success != 1 || got.D4Censored != 1 {
		t.Fatalf("wrong D4 numerator/denominator/censors: %+v", got)
	}
	if !got.Episodes[0].D4Success || !got.Episodes[0].Initial || got.Episodes[1].D4Success || !got.Episodes[1].D4Eligible || !got.Episodes[2].D4Censored {
		t.Fatal("D4 did not include initial course or misclassified execution failure")
	}
	if got.Lag80Events != 2 || got.Lag80Censored != 0 || got.Lag80EventYears != 5 {
		t.Fatal("readiness event incorrectly depends on funded-execution indicator")
	}
	encoded, err := json.Marshal(got)
	if err != nil {
		t.Fatal(err)
	}
	var restored CourseMetrics
	if err = json.Unmarshal(encoded, &restored); err != nil || !reflect.DeepEqual(got, restored) {
		t.Fatal("episode durations or counts lost in JSON")
	}
}

func TestCourseTrackerThresholdAndChronology(t *testing.T) {
	tracker := NewCourseTracker()
	tracker.ObserveYear(1, true)
	tracker.StartCourse(1, 7)
	tracker.ObserveYear(math.Nextafter(.8, 0), true)
	tracker.ObserveYear(.8, true)
	got := tracker.Finish(3)
	if got.Lag80Events != 1 || got.Episodes[1].Lag80Years != 2 {
		t.Fatal("Lag80 did not use the exact declared readiness threshold")
	}
	panics := func(name string, fn func()) {
		t.Helper()
		defer func() {
			if recover() == nil {
				t.Errorf("invalid observation chronology accepted: %s", name)
			}
		}()
		fn()
	}
	panics("missing year", func() { NewCourseTracker().StartCourse(2, 1) })
	panics("wrong horizon", func() { NewCourseTracker().Finish(3) })
	panics("invalid readiness", func() { NewCourseTracker().ObserveYear(1.001, true) })
	panics("observe after finish", func() { tracker.ObserveYear(1, true) })
}

func TestAnnualLevelRUsesResourceMassAndPreservesPoliticalState(t *testing.T) {
	state := func(control, k []float64) NodeState {
		s, err := NewNodeState(control, control, 0)
		if err != nil {
			t.Fatal(err)
		}
		s.K = append([]float64(nil), k...)
		return s
	}
	root := &Council{ID: 1, Level: 0, Mass: 1, State: state([]float64{.5, .5}, []float64{.2, .6})}
	a := &Council{ID: 2, Level: 1, Mass: .25, State: state([]float64{1}, []float64{.8})}
	b := &Council{ID: 3, Level: 1, Mass: .75, State: state([]float64{.2, .8}, []float64{.2, .4})}
	root.Children = []*Council{a, b}
	before := treeStates(root)
	got := AnnualLevelR(root, 2)
	if len(got) != 2 || math.Abs(NodeR(root.State)-.4) > 1e-14 || math.Abs(got[0]-.4) > 1e-14 || math.Abs(got[1]-.47) > 1e-14 {
		t.Fatalf("wrong control*K or resource-mass weighted level mean: %+v", got)
	}
	if !reflect.DeepEqual(before, treeStates(root)) {
		t.Fatal("observing R changed political state")
	}
	// This is a weighted mean within the supplied subtree, not an unnormalized
	// total and not an equal-node mean. Scale every node's absolute mass together.
	root.Mass *= .4
	a.Mass *= .4
	b.Mass *= .4
	scaled := AnnualLevelR(root, 2)
	for i := range got {
		if math.Abs(scaled[i]-got[i]) > 1e-14 {
			t.Fatal("level R depends on total represented resource units")
		}
	}
}
