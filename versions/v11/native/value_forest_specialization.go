package main

import "fmt"

// Specialization resolves only the leading observation-only comparisons of
// each tree. The base belongs to a private immutable observation cache. Action
// branches, later base comparisons, leaves and summation remain in the original
// frozen forest. Storage is bounded by the original tree count, not node count.
type specializedValueForest struct {
	forest       *frozenValueForest
	base         []float64
	roots        []int
	featureCount int
	nodes        int
}

func (f *frozenValueForest) specializeBase(base []float64, budget int) (*specializedValueForest, error) {
	if f == nil || len(base) > f.artifact.FeatureCount {
		return nil, fmt.Errorf("value-forest base dimension differs")
	}
	if budget < len(f.trees) {
		return nil, nil
	}
	out := &specializedValueForest{forest: f, base: base,
		featureCount: f.artifact.FeatureCount - len(base), nodes: len(f.trees),
		roots: make([]int, len(f.trees))}
	for k, tree := range f.trees {
		index := 0
		for tree[index].Feature >= 0 && tree[index].Feature < len(base) {
			node := tree[index]
			x := base[node.Feature]
			if !gameFinite(x) {
				return nil, fmt.Errorf("value forest received nonfinite split information")
			}
			index = node.Right
			if x <= node.Threshold {
				index = node.Left
			}
		}
		out.roots[k] = index
	}
	return out, nil
}

func (f *specializedValueForest) predictAction(action []float64) (float64, error) {
	if f == nil || len(action) != f.featureCount {
		return 0, fmt.Errorf("value-forest action dimension differs")
	}
	return f.forest.predictPartsFrom(f.base, action, f.roots)
}
