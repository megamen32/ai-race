package main

// Read-only course and entrenchment observables. These objects never choose an
// action, change a political state, or provide a value to the decision solver.
import "math"

// A course episode occupies [StartYear, EndYear). Lag80Years is the first
// elapsed observation year of readiness >= .8, or the right-censor duration.
// The initial course is excluded from Lag80 but included in the D4 experiment.
type CourseEpisode struct {
	CourseID      uint64 `json:"course_id"`
	StartYear     int    `json:"start_year"`
	EndYear       int    `json:"end_year"`
	Years         int    `json:"years"`
	Initial       bool   `json:"initial"`
	EndReason     string `json:"end_reason"`
	Lag80Eligible bool   `json:"lag80_eligible"`
	Lag80Event    bool   `json:"lag80_event"`
	Lag80Censored bool   `json:"lag80_censored"`
	Lag80Years    int    `json:"lag80_years"`
	D4Eligible    bool   `json:"d4_eligible"`
	D4Success     bool   `json:"d4_success"`
	D4Censored    bool   `json:"d4_censored"`
}

// Raw episode times and explicit denominators are retained. In particular a
// censor duration must not be averaged as if it were a completed Lag80 event.
type CourseMetrics struct {
	Episodes           []CourseEpisode `json:"episodes"`
	Lag80Events        int             `json:"lag80_events"`
	Lag80Censored      int             `json:"lag80_censored"`
	Lag80ObservedYears int             `json:"lag80_observed_years"`
	Lag80EventYears    int             `json:"lag80_event_years"`
	D4Eligible         int             `json:"d4_eligible"`
	D4Success          int             `json:"d4_success"`
	D4Censored         int             `json:"d4_censored"`
}

type CourseTracker struct {
	current       CourseEpisode
	metrics       CourseMetrics
	firstFourGood bool
	initialized   bool
	finished      bool
	finishYear    int
}

// NewCourseTracker starts the initial course0 at year0. ObserveYear is called
// once after each realized year. StartCourse is called before the first year
// of the new course; its year must equal the number of years already observed.
func NewCourseTracker() *CourseTracker {
	t := &CourseTracker{}
	t.initialize()
	return t
}

func (t *CourseTracker) initialize() {
	if t.initialized {
		return
	}
	t.current = CourseEpisode{CourseID: 0, StartYear: 0, Initial: true}
	t.firstFourGood = true
	t.initialized = true
}

func (t *CourseTracker) StartCourse(year int, courseID uint64) {
	t.initialize()
	if t.finished || year != t.current.StartYear+t.current.Years || year < 0 {
		panic("course tracker: StartCourse does not follow observed years")
	}
	if courseID == t.current.CourseID {
		if t.current.Years == 0 {
			return
		}
		panic("course tracker: an unchanged course cannot close an episode")
	}
	t.closeEpisode(year, "oracle_change")
	t.current = CourseEpisode{CourseID: courseID, StartYear: year, Lag80Eligible: true}
	t.firstFourGood = true
}

// readiness is persistent resource-weighted hierarchical course alignment,
// including world alignment if present, observed after funding reconciliation
// and before power. productive means funded productive work with positive
// actual delivery; it is deliberately separate from persistent readiness.
func (t *CourseTracker) ObserveYear(readiness float64, productive bool) {
	t.initialize()
	if t.finished {
		panic("course tracker: ObserveYear after Finish")
	}
	if math.IsNaN(readiness) || math.IsInf(readiness, 0) || readiness < -1e-12 || readiness > 1+1e-12 {
		panic("course tracker: readiness outside unit interval")
	}
	t.current.Years++
	if t.current.Lag80Eligible && !t.current.Lag80Event && readiness >= .8 {
		t.current.Lag80Event = true
		t.current.Lag80Years = t.current.Years
	}
	if t.current.Years <= 4 && !productive {
		t.firstFourGood = false
	}
}

func (t *CourseTracker) closeEpisode(endYear int, reason string) {
	episode := t.current
	episode.EndYear = endYear
	episode.EndReason = reason
	if episode.Lag80Eligible {
		if episode.Lag80Event {
			t.metrics.Lag80Events++
			t.metrics.Lag80EventYears += episode.Lag80Years
		} else {
			episode.Lag80Censored = true
			episode.Lag80Years = episode.Years
			t.metrics.Lag80Censored++
		}
		t.metrics.Lag80ObservedYears += episode.Lag80Years
	}
	if episode.Years >= 4 {
		episode.D4Eligible = true
		episode.D4Success = t.firstFourGood
		t.metrics.D4Eligible++
		if episode.D4Success {
			t.metrics.D4Success++
		}
	} else {
		episode.D4Censored = true
		t.metrics.D4Censored++
	}
	t.metrics.Episodes = append(t.metrics.Episodes, episode)
}

// Finish closes the final episode at the horizon. Repeated calls at the same
// horizon return the same independent value snapshot, without double counting.
func (t *CourseTracker) Finish(horizon int) CourseMetrics {
	t.initialize()
	if t.finished {
		if horizon != t.finishYear {
			panic("course tracker: different horizon after Finish")
		}
	} else {
		if horizon < 0 || horizon != t.current.StartYear+t.current.Years {
			panic("course tracker: horizon does not match observed years")
		}
		t.closeEpisode(horizon, "horizon")
		t.finished = true
		t.finishYear = horizon
	}
	result := t.metrics
	result.Episodes = append([]CourseEpisode(nil), t.metrics.Episodes...)
	return result
}

// NodeR is the model's control-weighted entrenchment, sum_i c_i*k_i.
func NodeR(state NodeState) float64 {
	if len(state.Control) != len(state.K) {
		panic("entrenchment observable: inconsistent node vectors")
	}
	result := 0.
	for i, control := range state.Control {
		result += control * state.K[i]
	}
	return result
}

// AnnualLevelR computes an absolute-resource-mass-weighted mean of NodeR at
// each physical level. The caller observes after all power and entrenchment
// updates. Every node and every immutable weight is only read.
func AnnualLevelR(root *Council, depth int) []float64 {
	if root == nil || depth < 1 {
		panic("entrenchment observable: missing tree or invalid depth")
	}
	result, mass := make([]float64, depth), make([]float64, depth)
	var visit func(*Council)
	visit = func(node *Council) {
		if node == nil || node.Level < 0 || node.Level >= depth || node.Mass <= 0 || math.IsNaN(node.Mass) || math.IsInf(node.Mass, 0) {
			panic("entrenchment observable: invalid physical node")
		}
		result[node.Level] += node.Mass * NodeR(node.State)
		mass[node.Level] += node.Mass
		for _, child := range node.Children {
			visit(child)
		}
	}
	visit(root)
	for level := range result {
		if mass[level] <= 0 {
			panic("entrenchment observable: physical level has no represented mass")
		}
		result[level] /= mass[level]
	}
	return result
}
