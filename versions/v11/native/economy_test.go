package main

import (
	"bytes"
	"fmt"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"testing"
)

// Monetary/physical inputs follow the inherited v7 nominal baseline. Tests
// change inputs explicitly; they do not choose institutions or simulate races.
func economyFixture() (Economy, EconomyModel, [3]EconomicAction) {
	c := make([]float64, 31)
	c[EconFund], c[EconComp], c[EconSwitch] = .02, .12, .04
	c[EconRD], c[EconRE], c[EconAmort] = .04, .07, .12
	c[EconDebtCap] = .8 * c[EconFund] / (c[EconAmort] + c[EconRE])
	c[EconResearchCost], c[EconResearchFrac], c[EconResearchScale] = 10, .25, 30
	c[EconFloor] = 25
	c[EconJump0], c[EconJump1], c[EconJump2] = .25, .5, 1
	c[EconOver0], c[EconOver1], c[EconOver2] = .005, .025, .22
	m := EconomyModel{N: 3, Constants: c, Discount: .97}
	gdp := [3]float64{30769.700, 19498.03939, 2561.31017}
	h := [3]float64{9.7, 1.39, .010}
	power := [3]float64{4536, 10573, 1176}
	var e Economy
	var acts [3]EconomicAction
	for j := 0; j < m.N; j++ {
		energy := math.Min(h[j]*1.10, .025*power[j]/8.76)
		access, external := 1., 1.
		if j == 2 {
			access, external = .02, .25
		}
		m.Country[j] = [10]float64{gdp[j], 1, 5 * gdp[j], h[j], energy, 5, access, external, .20, power[j]}
		e.Stocks[j] = [7]float64{5 * gdp[j], h[j], energy, 0, 1, 0, 0}
		acts[j] = EconomicAction{Mode: 0, ExecuteShare: 1, Quality: 1, Competence: 1, LoanRequest: 1, ExternalCreditShare: .5}
	}
	for year := 0; year < 5; year++ {
		m.Growth = append(m.Growth, math.Exp(.01*float64(year)))
		if year == 4 {
			break
		}
		m.Supply = append(m.Supply, 6*math.Exp(.06*float64(year)))
		var caps [3]float64
		for j := 0; j < m.N; j++ {
			caps[j] = .025 * power[j] * math.Exp(.02*float64(year)) / 8.76
		}
		m.GridCap = append(m.GridCap, caps)
	}
	for k := range m.Targets {
		m.Targets[k] = 30 * math.Expm1(float64(k+1))
	}
	return e, m, acts
}

func economyClose(t *testing.T, name string, got, want, relative float64) {
	t.Helper()
	if math.IsNaN(got) || math.IsInf(got, 0) || math.Abs(got-want) > relative*math.Max(1, math.Abs(want)) {
		t.Fatalf("%s: got %.17g, want %.17g (relative tolerance %.2g)", name, got, want, relative)
	}
}

func TestEconomyConservesStocksCashAndCredit(t *testing.T) {
	e, m, acts := economyFixture()
	for j := 0; j < m.N; j++ {
		e.Stocks[j][EconLD] = .01 * m.Country[j][EconGDP]
		e.Stocks[j][EconLE] = .005 * m.Country[j][EconGDP]
		acts[j].ExecuteShare, acts[j].Quality, acts[j].Competence = .35, .65, .8
		acts[j].LoanRequest, acts[j].ExternalCreditShare, acts[j].FeeRate = 2, 1, .01
	}
	step, err := AdvanceEconomy(e, 0, acts, &m)
	if err != nil {
		t.Fatal(err)
	}
	foreign, pool := 0., 0.
	for j := 0; j < m.N; j++ {
		y, old := step.Y[j], e.Stocks[j]
		nd := step.Next.Stocks[j][EconLD] - (1-m.Constants[EconAmort])*old[EconLD]
		ne := step.Next.Stocks[j][EconLE] - (1-m.Constants[EconAmort])*old[EconLE]
		sd := (m.Constants[EconAmort] + m.Constants[EconRD]) * old[EconLD]
		se := (m.Constants[EconAmort] + m.Constants[EconRE]) * old[EconLE]
		ordinary := m.Country[j][EconOrdinary] * y
		economyClose(t, "single fiscal ledger", y+ne-se, step.C[j]+ordinary+step.O[j]+step.J[j], 3e-14)
		economyClose(t, "net budget", step.B[j], step.B0[j]+nd+ne-sd-se, 3e-14)
		economyClose(t, "capital stock decomposition", step.Next.Stocks[j][EconK], .96*old[EconK]+ordinary*m.Country[j][EconPPP]+step.NewProductive[j][EconK], 3e-14)
		for _, stock := range []int{EconH, EconE, EconD, EconF} {
			retention := 1.
			if stock == EconH {
				retention = .88
			}
			if stock == EconE {
				retention = .95
			}
			economyClose(t, "productive stock decomposition", step.Next.Stocks[j][stock], retention*old[stock]+step.NewProductive[j][stock], 3e-14)
		}
		if nd < -1e-10 || ne < -1e-10 || (step.Next.Stocks[j][EconLD]+step.Next.Stocks[j][EconLE])/y > m.Constants[EconDebtCap]+1e-12 {
			t.Fatal("invalid credit ledger")
		}
		foreign += ne
		pool += step.B0[j]
	}
	if foreign > .5*pool+1e-10 || step.FiscalError > 3e-14 {
		t.Fatal("global credit pool or fiscal identity failed")
	}
}

func TestEconomyFractionalCreditBelongsOnlyToExecutedTranche(t *testing.T) {
	e, m, acts := economyFixture()
	m.N = 1
	m.Constants[EconOver0] = 0
	acts[0].ExecuteShare, acts[0].LoanRequest, acts[0].ExternalCreditShare = .25, 2, 0
	step, err := AdvanceEconomy(e, 0, acts, &m)
	if err != nil {
		t.Fatal(err)
	}
	// Each executing resource unit may borrow at most its own base budget.
	// New credit belongs entirely to that tranche, not to the nonexecutors.
	economyClose(t, "fractional domestic cap", step.Next.Stocks[0][EconLD], .25*step.B0[0], 1e-14)
	economyClose(t, "executed own budget plus all its credit", step.J[0], .5*step.B0[0], 1e-14)
}

func TestEconomyZeroExecutionAndZeroQualityHaveDifferentCashFlows(t *testing.T) {
	e, m, acts := economyFixture()
	for j := 0; j < m.N; j++ {
		acts[j].ExecuteShare, acts[j].LoanRequest = 0, 0
	}
	zero, err := AdvanceEconomy(e, 0, acts, &m)
	if err != nil {
		t.Fatal(err)
	}
	for j := 0; j < m.N; j++ {
		if zero.J[j] != 0 {
			t.Fatal("unexecuted projects cannot invest")
		}
		economyClose(t, "ordinary capital survives no execution", zero.Next.Stocks[j][EconK], .96*e.Stocks[j][EconK]+.2*zero.Y[j], 1e-14)
		acts[j].ExecuteShare, acts[j].Quality = 1, 0
	}
	wasted, err := AdvanceEconomy(e, 0, acts, &m)
	if err != nil {
		t.Fatal(err)
	}
	for j := 0; j < m.N; j++ {
		if wasted.J[j] <= 0 || wasted.C[j] >= zero.C[j] {
			t.Fatal("failed conversion must spend resources, not refund them")
		}
		for stock := 0; stock < 5; stock++ {
			if wasted.NewProductive[j][stock] != 0 {
				t.Fatal("zero quality created productive stock")
			}
		}
		for stock := 0; stock < 7; stock++ {
			economyClose(t, "zero conversion leaves only baseline stock flows", wasted.Next.Stocks[j][stock], zero.Next.Stocks[j][stock], 1e-14)
		}
	}
}

func TestEconomyQualityAppliedOnceAndCompetenceOnlyToResearch(t *testing.T) {
	e, m, acts := economyFixture()
	for j := 0; j < m.N; j++ {
		e.Stocks[j][EconD] = 100
	}
	full, err := AdvanceEconomy(e, 0, acts, &m)
	if err != nil {
		t.Fatal(err)
	}
	for j := 0; j < m.N; j++ {
		acts[j].Quality, acts[j].Competence = .5, .3
	}
	partial, err := AdvanceEconomy(e, 0, acts, &m)
	if err != nil {
		t.Fatal(err)
	}
	for j := 0; j < m.N; j++ {
		economyClose(t, "quality does not apply an extra GDP multiplier", partial.Y[j], full.Y[j], 1e-14)
		economyClose(t, "conversion changes no current money", partial.C[j], full.C[j], 1e-14)
		for stock := 0; stock < 5; stock++ {
			factor := .5
			if stock == EconD || stock == EconF {
				factor *= .3
			}
			economyClose(t, "single quality factor", partial.NewProductive[j][stock], factor*full.NewProductive[j][stock], 1e-13)
		}
	}
}

func TestEconomySharedChipMarketNeverCreatesSupply(t *testing.T) {
	e, m, acts := economyFixture()
	m.Supply[0] = .02
	step, err := AdvanceEconomy(e, 0, acts, &m)
	if err != nil {
		t.Fatal(err)
	}
	chips := 0.
	for j := 0; j < m.N; j++ {
		q := step.NewProductive[j][EconH]
		if q > m.Country[j][EconAccess]*m.Supply[0]+1e-12 {
			t.Fatal("country access cap exceeded")
		}
		chips += q
	}
	if chips > m.Supply[0]+1e-12 || step.MarketExcess > 1e-12 {
		t.Fatal("shared supply exceeded")
	}
	if chips < .99*m.Supply[0] {
		t.Fatal("fixture did not exercise a binding shared market")
	}
}

func TestEconomyPauseKeepsModeAndPaysOnlyInstalledFee(t *testing.T) {
	e, m, acts := economyFixture()
	e.Previous[0] = 2
	acts[0].Mode, acts[0].FeeRate = 3, .01
	step, err := AdvanceEconomy(e, 0, acts, &m)
	if err != nil {
		t.Fatal(err)
	}
	if step.Next.Previous[0] != 2 || step.J[0] != 0 || step.T[0] != 0 {
		t.Fatal("pause changed execution or mode memory")
	}
	economyClose(t, "paused installed fee", step.O[0], .01*step.B0[0], 1e-14)
}

func TestEconomyRejectsInvalidInputsWithoutNonfiniteStates(t *testing.T) {
	for _, invalid := range []string{"nil", "year", "constants", "supply", "growth", "K", "F", "nan", "quality", "share", "credit_share", "fee", "competence", "mode", "price", "energy_cost", "research_cost"} {
		t.Run(invalid, func(t *testing.T) {
			e, m, acts := economyFixture()
			year, model := 0, &m
			switch invalid {
			case "nil":
				model = nil
			case "year":
				year = 4
			case "constants":
				m.Constants = nil
			case "supply":
				m.Supply[0] = 0
			case "growth":
				m.Growth[0] = math.Inf(1)
			case "K":
				e.Stocks[0][EconK] = -1
			case "F":
				e.Stocks[0][EconF] = 0
			case "nan":
				e.Stocks[0][EconH] = math.NaN()
			case "quality":
				acts[0].Quality = 1.1
			case "share":
				acts[0].ExecuteShare = -.1
			case "credit_share":
				acts[0].ExternalCreditShare = 1.1
			case "fee":
				acts[0].FeeRate = -.1
			case "competence":
				acts[0].Competence = math.NaN()
			case "mode":
				acts[0].Mode = 4
			case "price":
				m.Constants[EconFloor] = 0
			case "energy_cost":
				m.Country[0][EconEC] = 0
			case "research_cost":
				m.Constants[EconResearchCost] = 0
			}
			if _, err := AdvanceEconomy(e, year, acts, model); err == nil {
				t.Fatal("invalid input accepted")
			}
		})
	}
	e, m, _ := economyFixture()
	if value := EconomicOutput(e, 0, len(m.Supply), &m); math.IsNaN(value) || math.IsInf(value, 0) || value <= 0 {
		t.Fatal("terminal GDP must need growth, not another supply row")
	}
	if !math.IsNaN(EconomicOutput(e, 0, 0, nil)) {
		t.Fatal("invalid output call must be NaN instead of panicking")
	}
	m.Growth[0] = math.Inf(1)
	if !math.IsNaN(EconomicOutput(e, 0, 0, &m)) {
		t.Fatal("standalone output must reject nonfinite growth")
	}
}

// This compiles the existing C++ implementation, not a second hand-written
// Go formula. Full execution is checked against conditional advance; realized
// fractional tranches use width_step with autonomy=1 and two resource owners.
const economyCPPReference = `
#include @KERNEL@
#include <iostream>
#include <iomanip>
int main() {
 int variant,n; if(!(std::cin>>variant>>n)) return 2;
 double constants[31]{},country[30]{},supply[1]{},growth[1]{},grid[3]{},targets[3]{};
 World w{}; for(double& x:constants) std::cin>>x;
 for(int j=0;j<n;++j) for(int k=0;k<10;++k) std::cin>>country[j*10+k];
 for(int j=0;j<n;++j){for(double& x:w.x[j])std::cin>>x;std::cin>>w.previous[j];}
 std::cin>>supply[0]>>growth[0];for(int j=0;j<n;++j)std::cin>>grid[j];for(double& x:targets)std::cin>>x;
 struct Act{int mode;double q,quality,skill,fee,loan,external;};Act acts[3]{};
 for(int j=0;j<n;++j){Act&a=acts[j];std::cin>>a.mode>>a.q>>a.quality>>a.skill>>a.fee>>a.loan>>a.external;}
 Model model{};model.n=n;model.analytic=0;model.c=constants;model.country=country;
 model.supply=supply;model.growth=growth;model.gridcap=grid;model.targets=targets;
 double pol[24]{},fees[3]{};int modes[3]{};bool accepted[3]{},executed[3]{};
 for(int j=0;j<n;++j){modes[j]=acts[j].mode;accepted[j]=executed[j]=acts[j].q>0;
  fees[j]=acts[j].fee;pol[j*8+4]=acts[j].loan;pol[j*8+6]=acts[j].external;}
 Step step{};int status;
 if(!variant) status=advance(w,0,modes,accepted,executed,fees,pol,model,step);
 else {
  width::State states[3],next[3];width::WidthConfig specs[3]{};int autonomous[3]={1,1,1};
  double params[width::COMP_ENABLED+1]{};width::Detail detail;
  for(int j=0;j<n;++j){auto&s=states[j];specs[j].quality=acts[j].quality;s.spec=&specs[j];
   s.n=2;s.c[0]=acts[j].q;s.c[1]=1-acts[j].q;s.autonomy=1;s.skill=acts[j].skill;
   s.proposal_oracle=false;s.alignment=s.private_alignment=1;
   s.actor_private_alignment[0]=s.actor_private_alignment[1]=1;}
  status=width::width_step(w,0,modes,accepted,executed,autonomous,fees,pol,model,params,states,step,detail,next);
 }
 std::cout<<std::setprecision(17)<<status<<' ';
 for(int j=0;j<n;++j){for(double x:step.next.x[j])std::cout<<x<<' ';std::cout<<step.next.previous[j]<<' ';
  for(double x:{step.Y[j],step.C[j],step.J[j],step.B[j],step.B0[j],step.O[j],step.T[j]})std::cout<<x<<' ';}
 std::cout<<'\n';return status?1:0;
}
`

func economyReferenceBinary(t *testing.T) string {
	t.Helper()
	_, filename, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("cannot locate inherited reference source")
	}
	kernel := filepath.Clean(filepath.Join(filepath.Dir(filename), "../..", "v10_width/kernel.cpp"))
	if _, err := os.Stat(kernel); err != nil {
		t.Fatal(err)
	}
	compiler := os.Getenv("CXX")
	if compiler == "" {
		compiler = "g++"
	}
	if _, err := exec.LookPath(compiler); err != nil {
		t.Fatalf("C++ reference validation requires %s: %v", compiler, err)
	}
	directory := t.TempDir()
	source, executable := filepath.Join(directory, "reference.cpp"), filepath.Join(directory, "reference")
	if err := os.WriteFile(source, []byte(strings.ReplaceAll(economyCPPReference, "@KERNEL@", strconv.Quote(kernel))), 0600); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(compiler, "-std=c++17", "-O1", "-ffp-contract=off", source, "-o", executable)
	if output, err := cmd.CombinedOutput(); err != nil {
		t.Fatalf("build inherited reference: %v\n%s", err, output)
	}
	return executable
}

func economyCompareReference(t *testing.T, executable string, variant int, e Economy, year int, acts [3]EconomicAction, m *EconomyModel) Economy {
	t.Helper()
	got, err := AdvanceEconomy(e, year, acts, m)
	if err != nil {
		t.Fatal(err)
	}
	var input bytes.Buffer
	fmt.Fprintln(&input, variant, m.N)
	for k := 0; k < 31; k++ {
		value := 0.
		if k < len(m.Constants) {
			value = m.Constants[k]
		}
		fmt.Fprintf(&input, "%.17g ", value)
	}
	for j := 0; j < m.N; j++ {
		for _, value := range m.Country[j] {
			fmt.Fprintf(&input, "%.17g ", value)
		}
	}
	for j := 0; j < m.N; j++ {
		for _, value := range e.Stocks[j] {
			fmt.Fprintf(&input, "%.17g ", value)
		}
		fmt.Fprintln(&input, e.Previous[j])
	}
	fmt.Fprintln(&input, m.Supply[year], m.Growth[year])
	for j := 0; j < m.N; j++ {
		fmt.Fprintf(&input, "%.17g ", m.GridCap[year][j])
	}
	for _, value := range m.Targets {
		fmt.Fprintf(&input, "%.17g ", value)
	}
	for j := 0; j < m.N; j++ {
		a := acts[j]
		fmt.Fprintln(&input, a.Mode, a.ExecuteShare, a.Quality, a.Competence, a.FeeRate, a.LoanRequest, a.ExternalCreditShare)
	}
	cmd := exec.Command(executable)
	cmd.Stdin = &input
	output, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("inherited reference rejected fixture: %v\n%s", err, output)
	}
	reader := bytes.NewReader(output)
	var status int
	if _, err := fmt.Fscan(reader, &status); err != nil || status != 0 {
		t.Fatalf("reference status %d: %v", status, err)
	}
	for j := 0; j < m.N; j++ {
		for stock := 0; stock < 7; stock++ {
			var want float64
			if _, err := fmt.Fscan(reader, &want); err != nil {
				t.Fatal(err)
			}
			economyClose(t, fmt.Sprintf("C++ stock %d/%d", j, stock), got.Next.Stocks[j][stock], want, 1e-11)
		}
		var previous int
		if _, err := fmt.Fscan(reader, &previous); err != nil {
			t.Fatal(err)
		}
		if got.Next.Previous[j] != previous {
			t.Fatal("C++ mode memory differs")
		}
		for k, value := range []float64{got.Y[j], got.C[j], got.J[j], got.B[j], got.B0[j], got.O[j], got.T[j]} {
			var want float64
			if _, err := fmt.Fscan(reader, &want); err != nil {
				t.Fatal(err)
			}
			economyClose(t, fmt.Sprintf("C++ fiscal %d/%d", j, k), value, want, 1e-11)
		}
	}
	return got.Next
}

func TestEconomyMatchesInheritedCXXPhysicalReferences(t *testing.T) {
	executable := economyReferenceBinary(t)
	t.Run("full_execution_four_years", func(t *testing.T) {
		e, m, acts := economyFixture()
		for year := 0; year < 4; year++ {
			e = economyCompareReference(t, executable, 0, e, year, acts, &m)
		}
	})
	t.Run("modes_pause_fees_and_external_pool", func(t *testing.T) {
		e, m, acts := economyFixture()
		e.Previous = [3]int{0, 1, 2}
		for j := 0; j < m.N; j++ {
			acts[j].Mode = j + 1
			acts[j].FeeRate = .03
			acts[j].LoanRequest = 2
			acts[j].ExternalCreditShare = 1
		}
		economyCompareReference(t, executable, 0, e, 0, acts, &m)
	})
	t.Run("unequal_prices_and_binding_market", func(t *testing.T) {
		e, m, acts := economyFixture()
		m.Supply[0] = .02
		for j := 0; j < m.N; j++ {
			ppp := 1. + .7*float64(j)
			m.Country[j][EconPPP] = ppp
			m.Country[j][EconK0] *= ppp
			e.Stocks[j][EconK] *= ppp
			m.Country[j][EconEC] /= ppp
			e.Stocks[j][EconD] = 50 * float64(j)
		}
		economyCompareReference(t, executable, 0, e, 0, acts, &m)
	})
	t.Run("floor_clears_and_zero_execution", func(t *testing.T) {
		e, m, acts := economyFixture()
		for j := 0; j < m.N; j++ {
			m.GridCap[0][j] = 0
			e.Stocks[j][EconE] = .1 * e.Stocks[j][EconH]
		}
		economyCompareReference(t, executable, 0, e, 0, acts, &m)
		for j := 0; j < m.N; j++ {
			acts[j].ExecuteShare = 0
		}
		economyCompareReference(t, executable, 0, e, 0, acts, &m)
	})
	t.Run("fractional_tranches_and_conversion", func(t *testing.T) {
		e, m, acts := economyFixture()
		for j := 0; j < m.N; j++ {
			acts[j].ExecuteShare = .2 + .3*float64(j)
			acts[j].Quality = .3 + .3*float64(j)
			acts[j].Competence = .5 + .4*float64(j)
			acts[j].LoanRequest = 2
			acts[j].ExternalCreditShare = .5
			e.Stocks[j][EconD] = 100
		}
		economyCompareReference(t, executable, 1, e, 0, acts, &m)
	})
	t.Run("fractional_credit_first_services_existing_debt", func(t *testing.T) {
		e, m, acts := economyFixture()
		m.Constants[EconDebtCap] = 2
		e.Stocks[0][EconLD] = .2 * m.Country[0][EconGDP]
		for j := 0; j < m.N; j++ {
			acts[j].ExecuteShare = 0
			acts[j].LoanRequest = 0
		}
		acts[0].ExecuteShare = .75
		acts[0].LoanRequest = 2
		acts[0].ExternalCreditShare = 1
		economyCompareReference(t, executable, 1, e, 0, acts, &m)
	})
}

var economyBenchmarkSink EconomicStep

// This measures one three-country physical/fiscal transition with a binding
// shared market. It does not include information, political search, private
// transfers, continuation fitting, or a full stochastic path.
func BenchmarkEconomyThreeCountryStep(b *testing.B) {
	e, m, acts := economyFixture()
	m.Supply[0] = .02
	for j := 0; j < m.N; j++ {
		e.Stocks[j][EconD] = 100
		e.Stocks[j][EconLD] = .01 * m.Country[j][EconGDP]
		acts[j].ExecuteShare, acts[j].Quality = .35+.2*float64(j), .8
		acts[j].LoanRequest, acts[j].ExternalCreditShare = 2, .5
	}
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		step, err := AdvanceEconomy(e, 0, acts, &m)
		if err != nil {
			b.Fatal(err)
		}
		economyBenchmarkSink = step
	}
}

func TestEconomyExistingDebtGrandfatheredAfterGDPDrop(t *testing.T) {
	e, m, acts := economyFixture()
	m.N = 1
	initialCapital := e.Stocks[0][EconK]
	e.Stocks[0][EconLD] = m.Constants[EconDebtCap] * m.Country[0][EconGDP]
	e.Stocks[0][EconK] = .8 * initialCapital
	acts[0].LoanRequest = 2
	step, err := AdvanceEconomy(e, 0, acts, &m)
	if err != nil {
		t.Fatal(err)
	}
	existingAfterAmortization := (1 - m.Constants[EconAmort]) * e.Stocks[0][EconLD]
	if existingAfterAmortization <= m.Constants[EconDebtCap]*step.Y[0] {
		t.Fatal("fixture did not exceed the new GDP-based ceiling")
	}
	economyClose(t, "existing principal is neither forgiven nor paid twice", step.Next.Stocks[0][EconLD], existingAfterAmortization, 1e-14)
	if step.Next.Stocks[0][EconLE] != 0 || step.B[0] <= 0 || step.C[0] <= 0 {
		t.Fatal("grandfathering created new borrowing or an unfunded cash flow")
	}
	economyClose(t, "cash budget remains funded", step.B[0], 117.72525417736063, 1e-12)
	economyClose(t, "consumption remains on the original ledger", step.C[0], 21174.533755022327, 1e-12)
	acts[0].LoanRequest = 0
	withoutRequest, err := AdvanceEconomy(e, 0, acts, &m)
	if err != nil {
		t.Fatal(err)
	}
	for k := 0; k < 7; k++ {
		economyClose(t, "over-ceiling state cannot obtain new debt", step.Next.Stocks[0][k], withoutRequest.Next.Stocks[0][k], 1e-14)
	}
	e.Stocks[0][EconK] = .5 * initialCapital
	acts[0].ExternalCreditShare = 0
	funded, err := AdvanceEconomy(e, 0, acts, &m)
	if err != nil {
		t.Fatal("approved current-income levy must fund this domestic shortfall", err)
	}
	if !funded.Funding[0].Activated || funded.Funding[0].Levy <= 0 || funded.J[0] != 0 || funded.Next.DomesticArrears[0] != 0 {
		t.Fatal("approved funding extension did not explicitly account for the old project deficit")
	}
}
