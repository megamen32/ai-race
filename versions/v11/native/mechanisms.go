package main

import (
	"encoding/binary"
	"fmt"
	"hash/fnv"
	"math"
	"math/big"
	"sort"
)

func mechFinite(v float64) bool   { return !math.IsNaN(v) && !math.IsInf(v, 0) }
func mechFraction(v float64) bool { return mechFinite(v) && v >= 0 && v <= 1 }

// CompensationPool uses only the completed-year output and funding known at
// stage1. No current/future output is accepted as an argument.
func CompensationPool(lastCompletedGDP, availableConsumption, fraction float64) (float64, error) {
	if !mechFinite(lastCompletedGDP) || !mechFinite(availableConsumption) || lastCompletedGDP < 0 || availableConsumption < 0 || !mechFraction(fraction) {
		return 0, fmt.Errorf("invalid completed GDP, available funding or compensation fraction")
	}
	return math.Min(fraction*lastCompletedGDP, availableConsumption), nil
}

type MoneyTransfer struct {
	Payer, Recipient uint64
	Amount           float64
}

// ApplyMoneyTransfers posts a simultaneous, prefunded transfer batch to a
// copied ledger. A received transfer cannot finance another payment in the
// same batch. This rules out circular unfunded promises and preserves owners.
func ApplyMoneyTransfers(source map[uint64]float64, transfers []MoneyTransfer) (map[uint64]float64, error) {
	result := make(map[uint64]float64, len(source))
	debits := make(map[uint64]float64)
	for k, v := range source {
		if !mechFinite(v) || v < 0 {
			return nil, fmt.Errorf("invalid source balance")
		}
		result[k] = v
	}
	for _, tr := range transfers {
		if !mechFinite(tr.Amount) || tr.Amount < 0 {
			return nil, fmt.Errorf("invalid transfer")
		}
		if _, ok := source[tr.Payer]; !ok {
			return nil, fmt.Errorf("unknown payer")
		}
		if _, ok := source[tr.Recipient]; !ok {
			return nil, fmt.Errorf("unknown recipient")
		}
		if tr.Payer == tr.Recipient {
			continue
		}
		debits[tr.Payer] += tr.Amount
		if !mechFinite(debits[tr.Payer]) || debits[tr.Payer] > source[tr.Payer]+1e-12*math.Max(1, source[tr.Payer]) {
			return nil, fmt.Errorf("unfunded transfer batch")
		}
	}
	for _, tr := range transfers {
		if tr.Payer == tr.Recipient {
			continue
		}
		result[tr.Payer] -= tr.Amount
		result[tr.Recipient] += tr.Amount
	}
	for k, v := range result {
		if !mechFinite(v) || v < -1e-10*math.Max(1, source[k]) {
			return nil, fmt.Errorf("invalid resulting cash ledger")
		}
		if v < 0 {
			result[k] = 0
		}
	}
	return result, nil
}

// AllocateDisjointSlices partitions each owner's existing row before moving
// resources. A central decision never spends or retargets the autonomous slice.
func AllocateDisjointSlices(row [3]float64, autonomy, ownMove, centralMove float64, ownTarget, centralTarget [3]float64) ([3]float64, error) {
	var out [3]float64
	if !mechFraction(autonomy) || !mechFraction(ownMove) || !mechFraction(centralMove) {
		return out, fmt.Errorf("invalid allocation fraction")
	}
	total, ownSum, centralSum := 0., 0., 0.
	for d := 0; d < 3; d++ {
		if !mechFinite(row[d]) || row[d] < 0 || !mechFraction(ownTarget[d]) || !mechFraction(centralTarget[d]) {
			return out, fmt.Errorf("invalid allocation or target")
		}
		total += row[d]
		ownSum += ownTarget[d]
		centralSum += centralTarget[d]
	}
	if math.Abs(ownSum-1) > 1e-12 || math.Abs(centralSum-1) > 1e-12 {
		return out, fmt.Errorf("targets must be normalized")
	}
	for d := 0; d < 3; d++ {
		out[d] = autonomy*((1-ownMove)*row[d]+ownMove*total*ownTarget[d]) +
			(1-autonomy)*((1-centralMove)*row[d]+centralMove*total*centralTarget[d])
	}
	return out, nil
}

type ResistanceRecord struct {
	Owner                                                         uint64
	Control, Entrenchment, Direct, Assets, Programs, Compensation float64
}

// Net by immutable owner BEFORE truncating losses at zero. Administrative
// record splitting therefore changes neither resistance nor compensation.
func SabotageExecution(records []ResistanceRecord, budget, baseline, beta float64) (float64, error) {
	if !mechFinite(budget) || budget <= 0 || !mechFraction(baseline) || !mechFinite(beta) || beta < 0 {
		return 0, fmt.Errorf("invalid execution parameters")
	}
	owners := make(map[uint64]ResistanceRecord)
	for _, r := range records {
		for _, v := range []float64{r.Control, r.Entrenchment, r.Direct, r.Assets, r.Programs, r.Compensation} {
			if !mechFinite(v) || v < 0 {
				return 0, fmt.Errorf("invalid owner loss record")
			}
		}
		a, exists := owners[r.Owner]
		if exists && math.Abs(a.Entrenchment-r.Entrenchment) > 1e-12 {
			return 0, fmt.Errorf("one owner cannot have conflicting entrenchment")
		}
		a.Owner = r.Owner
		a.Entrenchment = r.Entrenchment
		a.Control += r.Control
		a.Direct += r.Direct
		a.Assets += r.Assets
		a.Programs += r.Programs
		a.Compensation += r.Compensation
		owners[r.Owner] = a
	}
	ids := make([]uint64, 0, len(owners))
	for id := range owners {
		ids = append(ids, id)
	}
	sort.Slice(ids, func(i, j int) bool { return ids[i] < ids[j] })
	resistance := 0.
	for _, id := range ids {
		r := owners[id]
		loss := math.Max(r.Direct+r.Assets+r.Programs-r.Compensation, 0)
		if !mechFinite(loss) || !mechFinite(r.Control) {
			return 0, fmt.Errorf("nonfinite aggregated loss")
		}
		if r.Control == 0 {
			if loss > 0 {
				return 0, fmt.Errorf("positive owner loss without resource ownership")
			}
			continue
		}
		// Algebraically c*(1+k)*loss/(c*B), avoiding division by tiny c.
		resistance += (1 + r.Entrenchment) * loss / budget
	}
	result := baseline * math.Exp(-beta*resistance)
	if !mechFinite(result) {
		return 0, fmt.Errorf("nonfinite execution")
	}
	return result, nil
}

// K/H/E partitions only; these are existing assets, not an added stock.
type SpecificAssetRecord struct {
	Owner       uint64
	ByDirection [3][3]float64
}

func RetireSpecificAssets(stocks [3]float64, records []SpecificAssetRecord, cut [3]float64, specificity float64) ([3]float64, []SpecificAssetRecord, [3]float64, error) {
	var zero [3]float64
	if !mechFraction(specificity) {
		return zero, nil, zero, fmt.Errorf("invalid asset specificity")
	}
	for _, v := range cut {
		if !mechFraction(v) {
			return zero, nil, zero, fmt.Errorf("invalid retirement fraction")
		}
	}
	for _, v := range stocks {
		if !mechFinite(v) || v < 0 {
			return zero, nil, zero, fmt.Errorf("invalid physical stock")
		}
	}
	sums := zero
	loss := zero
	out := append([]SpecificAssetRecord(nil), records...)
	for i, r := range records {
		for d := 0; d < 3; d++ {
			for s := 0; s < 3; s++ {
				v := r.ByDirection[d][s]
				if !mechFinite(v) || v < 0 {
					return zero, nil, zero, fmt.Errorf("invalid asset ownership partition")
				}
				sums[s] += v
				retired := v * cut[d] * specificity
				out[i].ByDirection[d][s] -= retired
				loss[s] += retired
			}
		}
	}
	next := stocks
	for s := 0; s < 3; s++ {
		if !mechFinite(sums[s]) || sums[s] > stocks[s]+1e-12*math.Max(1, stocks[s]) {
			return zero, nil, zero, fmt.Errorf("specific asset partition exceeds existing stock")
		}
		next[s] -= loss[s]
		if next[s] < 0 || !mechFinite(next[s]) {
			return zero, nil, zero, fmt.Errorf("invalid physical write-down")
		}
	}
	return next, out, loss, nil
}

type TrustUpdate struct {
	Eta, Revision, Mean, Scale float64
	Leader                     bool
	Tenure, TenureScale        float64
}

// observedAdvantage must be constructed from actually observed, per-resource
// returns. The caller cannot supply an oracle counterfactual as an observation.
func UpdateObservedTrust(p, observedAdvantage float64, comparisonAvailable bool, c TrustUpdate) (float64, error) {
	if !mechFraction(p) || !mechFinite(observedAdvantage) || !mechFraction(c.Eta) || !mechFraction(c.Revision) || !mechFraction(c.Mean) || !mechFinite(c.Scale) || c.Scale <= 0 || !mechFinite(c.Tenure) || c.Tenure < 0 {
		return 0, fmt.Errorf("invalid observed trust update")
	}
	if !comparisonAvailable {
		return p, nil
	}
	eta := c.Eta
	if c.Leader {
		if !mechFinite(c.TenureScale) || c.TenureScale <= 0 {
			return 0, fmt.Errorf("positive tenure-learning scale required")
		}
		eta /= 1 + c.Tenure/c.TenureScale
	}
	next := (1-c.Revision)*(p+eta*p*(1-p)*math.Tanh(observedAdvantage/c.Scale)) + c.Revision*c.Mean
	if !mechFraction(next) {
		return 0, fmt.Errorf("trust update left probability interval")
	}
	return next, nil
}

func EffectiveOfficeTrust(latent float64, isIncumbent, perfectOffice bool) float64 {
	if isIncumbent && perfectOffice {
		return 1
	}
	return latent
}

type RandomAddress struct {
	Namespace, World string
	Path             uint64
	Country          int
	Actor            uint64
	Year             int
	Event            string
	Index            uint64
}

// Stable field-delimited address hashing. All random draws are pure functions:
// disabling an event or changing candidate counts cannot shift another event.
func AddressedUniform(a RandomAddress) float64 {
	h := fnv.New64a()
	var b [8]byte
	put := func(v uint64) { binary.LittleEndian.PutUint64(b[:], v); _, _ = h.Write(b[:]) }
	str := func(s string) { put(uint64(len(s))); _, _ = h.Write([]byte(s)) }
	str(a.Namespace)
	str(a.World)
	put(a.Path)
	put(uint64(a.Country))
	put(a.Actor)
	put(uint64(a.Year))
	str(a.Event)
	put(a.Index)
	x := h.Sum64() + 0x9e3779b97f4a7c15
	x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9
	x = (x ^ (x >> 27)) * 0x94d049bb133111eb
	x ^= x >> 31
	return (float64(x>>12) + .5) / 4503599627370496.0
}

func AddressedNormal(a RandomAddress) float64 {
	a.Index *= 2
	u := AddressedUniform(a)
	a.Index++
	return math.Sqrt(-2*math.Log(u)) * math.Cos(2*math.Pi*AddressedUniform(a))
}

func AddressedPoisson(a RandomAddress, rate float64) (int, error) {
	if !mechFinite(rate) || rate < 0 || rate > 100 {
		return 0, fmt.Errorf("invalid bounded annual Poisson rate")
	}
	if rate == 0 {
		return 0, nil
	}
	threshold := math.Exp(-rate)
	p := 1.
	for k := 0; k < 10000; k++ {
		a.Index = uint64(k)
		p *= AddressedUniform(a)
		if p <= threshold {
			return k, nil
		}
	}
	return 0, fmt.Errorf("Poisson numerical cap reached")
}

func BlockVeto(a RandomAddress, positivePerUnitLoss, slope float64) bool {
	if positivePerUnitLoss <= 0 || slope <= 0 {
		return false
	}
	return AddressedUniform(a) < -math.Expm1(-slope*positivePerUnitLoss)
}

type ControlRecord struct {
	Owner           uint64
	Control, Return float64
}
type ControlSelectionReceipt struct {
	ExtendedOld, ExtendedNew map[uint64]Extended `json:",omitempty"`
	MassTransferred          float64
	Old, New                 map[uint64]float64
	BoundaryOwner            uint64  `json:",omitempty"`
	BoundaryCorrection       float64 `json:",omitempty"`
}

// Selection reallocates the same control mass among the same immutable owners.
// It is separate from imitation and cash accounting. The receipt must be used
// to update ownership rows/assets in the enclosing model; it creates no votes.
func SelectControl(records []ControlRecord, rate float64) ([]ControlRecord, ControlSelectionReceipt, error) {
	receipt := ControlSelectionReceipt{Old: map[uint64]float64{}, New: map[uint64]float64{}}
	if !mechFraction(rate) {
		return nil, receipt, fmt.Errorf("invalid control selection rate")
	}
	returns := map[uint64]float64{}
	total := 0.
	for _, r := range records {
		if !mechFinite(r.Control) || r.Control < 0 || !mechFinite(r.Return) {
			return nil, receipt, fmt.Errorf("invalid control record")
		}
		receipt.Old[r.Owner] += r.Control
		returns[r.Owner] += r.Control * r.Return
		total += r.Control
	}
	if !mechFinite(total) || total <= 0 || total > 1+1e-12 {
		return nil, receipt, fmt.Errorf("invalid total control mass")
	}
	out := append([]ControlRecord(nil), records...)
	ids := make([]uint64, 0, len(receipt.Old))
	maxLog := math.Inf(-1)
	for id, c := range receipt.Old {
		ids = append(ids, id)
		if c > 0 {
			returns[id] /= c
			v := rate * returns[id]
			if !mechFinite(v) {
				return nil, receipt, fmt.Errorf("nonfinite selection score")
			}
			maxLog = math.Max(maxLog, v)
		}
	}
	sort.Slice(ids, func(i, j int) bool { return ids[i] < ids[j] })
	denominator := 0.
	for _, id := range ids {
		c := receipt.Old[id]
		if c > 0 {
			receipt.New[id] = c * math.Exp(rate*returns[id]-maxLog)
			denominator += receipt.New[id]
		}
	}
	for _, id := range ids {
		receipt.New[id] = total * receipt.New[id] / denominator
		receipt.MassTransferred += math.Abs(receipt.New[id]-receipt.Old[id]) / 2
	}
	if rate > 0 {
		for _, id := range ids {
			// Enter before component products lose their relative precision.
			// Shares are not raised to this boundary; their full exponents are kept.
			if receipt.Old[id] > 0 && receipt.New[id] < math.Ldexp(1, -900) {
				return selectExtendedControl(records, nil, rate)
			}
		}
	}
	if rate == 0 {
		for _, id := range ids {
			receipt.New[id] = receipt.Old[id]
		}
		receipt.MassTransferred = 0
		return out, receipt, nil
	}
	if err := reconcileControlSelectionBoundary(&receipt, ids, total); err != nil {
		return nil, receipt, err
	}
	for i, r := range out {
		if receipt.Old[r.Owner] > 0 {
			out[i].Control = receipt.New[r.Owner] * r.Control / receipt.Old[r.Owner]
		}
	}
	return out, receipt, nil
}

// Reconcile only an invalid upper boundary produced by binary64 accumulation.
// All representable minority targets remain bitwise unchanged. This introduces
// no protected minimum, and does not normalize ordinary selection trajectories.
func reconcileControlSelectionBoundary(receipt *ControlSelectionReceipt, ids []uint64, total float64) error {
	for _, id := range ids {
		before := receipt.New[id]
		if before <= 1 {
			continue
		}
		rest := new(big.Rat)
		for _, other := range ids {
			if other != id {
				rest.Add(rest, new(big.Rat).SetFloat64(receipt.New[other]))
			}
		}
		target, _ := new(big.Rat).Sub(big.NewRat(1, 1), rest).Float64()
		correction := target - before
		bound := (8*float64(len(ids)) + 8) * math.Ldexp(1, -52) * total
		if !mechFraction(target) || !mechFinite(correction) || math.Abs(correction) > bound {
			return fmt.Errorf("control selection exceeds binary64 roundoff bound")
		}
		receipt.New[id] = target
		receipt.BoundaryOwner = id
		receipt.BoundaryCorrection = correction
	}
	if receipt.BoundaryCorrection != 0 {
		receipt.MassTransferred = 0
		for _, id := range ids {
			receipt.MassTransferred += math.Abs(receipt.New[id]-receipt.Old[id]) / 2
		}
	}
	return nil
}
