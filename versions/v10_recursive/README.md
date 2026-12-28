# AI Race: recursive Stage F

This directory implements the newly authorized Stage F protocol from the frozen
handoff in `inputs/source/authorized_handoff.md`. Its source base is
`a5a36afa8c7f3a60197a9d0d7ee02e0312b1c333`. Historical A–E source, archives,
catalogue IDs and result files remain unchanged. A generated study plan is a
prospective budget, not evidence that any stage has completed.

## Data and resource scenarios

`inputs/empirical.json` is the runtime input. The six explicit countries are
always USA, CHN, DEU, JPN, IND and RUS, in that order. Nominal GDP and PPP are
separate scenarios using their own official world denominators. Every observed
residual economy remains an individual actor: 200 observed economies for
nominal, 195 for PPP. Unobserved mass is retained separately; the default physical
representation is 32 equal microeconomies with unobserved identities and political
weights. The 16-microeconomy sensitivity changes that declared representation.
Neither representation claims that the missing component was measured.

All 2,165 Forbes actors retain positive continuous resource shares and political
rights at every depth and coverage. Actor IDs use country and source rank without
personal names. Resource weights and initial voting weights are separate fields.
Wealth-proportional votes are an explicit proxy scenario, not measured political
power. Equal voting changes votes while retaining resources. Coverage 50/80/90%
changes the computational partition of one game; it does not delete the tail or
give it a common leader. Computational blocks create no political office.

The main runs use empirical shares. Fixed fitted-law sensitivities are available
under `alternative_q`:

| Resource | Scenario names | Actor order and conserved mass |
| --- | --- | --- |
| GDP | `lognormal` | Explicit six, then `rest.iso3`; original observed mass; missing mass unchanged |
| Forbes | `pareto`, `gpd`, `lognormal` | Original country/rank IDs; every actor; unit mass within each country |

These are deterministic midpoint quantiles of the archived fitted distributions,
assigned by original resource rank. No refit or new draw occurs per path or depth.
Forbes `lognormal` means the archived truncated-lognormal law in its `a,b`
coordinates; Japan's `b=0` boundary is exactly Pareto. Source parameter strings,
fit comparisons, provenance and source hashes remain in `inputs/source/`.
Changing a law is a resource sensitivity, not new empirical evidence.

Depths 1–4 use the same terminal actors and resources. Interest, random and mixed
groupings are structural scenarios because ownership data below Forbes are
absent. GDP flow and private wealth stock are separate normalized indices.

## Physical accounting

`engine/physics.*` adapts the original fiscal, market and stock equations without
editing their source files. A country receives the same initial stock intensities
as the USA reference, scaled by its declared GDP share. Both GDP scenarios use a
common world-GDP scale of 111,669.432109121 billion; PPP is already represented by
the shares and is not converted a second time. Economic access assumptions are
equal across actors in this resource-only structural scenario.

Every annual step uses one shared chip market, the original 36-step price solve,
the common external-credit pool, debt service, research capacity before current
investment, and exact fiscal conservation. The physical limit is 256 economic
actors; default cases use 232 nominal or 227 PPP actors. Partial alignment wastes
paid investment rather than refunding it.

A passed world contract settles in this order: debt service, world grant fee,
world overhead and compensation, national grant fee, then the national project.
Parent charges use unborrowed funds and apply even when a country declines or
pauses. World compensation is redistributed from actual national private cash,
with a zero-sum settlement record. It is not extra world wealth. Joint world
valuations use simultaneous national actions and one common market; they are
not sums of separately evaluated focal-country gains.

H12 technical continuation is deterministic. Large-node voting, power-action
search and higher-level conditional delivery use explicit approximations. A
small exact current-node game does not certify the full recursive game or solve
an exact Bellman problem. The study retains those scope limits in its evidence.

## Build and input checks

The engine requires Go with cgo and a C++17 compiler; the server implementation
has been checked with Go 1.18 and g++. Input preparation uses only Python's
standard library. Statistical auditing additionally requires NumPy and SciPy.

```bash
python3 -S scripts/prepare_inputs.py
python3 -m unittest discover -s tests -p 'test_inputs.py' -v
GO111MODULE=off CGO_ENABLED=1 go test -count=1 ./engine
GO111MODULE=off CGO_ENABLED=1 go build -o recursive-f ./engine
```

For a study build, set `main.sourceRevision` with Go's `-ldflags -X` to the
reviewed commit or source-digest identifier. The scientific gate must attest the
actual binary hash and engine-source hash together. A checkout revision alone
does not attest an uncommitted build. `inputs/manifest.json` hashes the converter's
managed inputs; the runner separately pins `physical_reference.json`, the engine,
auditor, orchestrator and executable.

## Prospective plan and execution order

Planning is the default and does not launch a simulation:

```bash
python3 scripts/run_study.py --plan --list-cases
python3 scripts/run_study.py --plan --plan-output out/study-plan.json
python3 scripts/run_study.py --plan --timing-receipt out/pilot.receipt.json \
  --coordinate-rounds 1 --coordinate-beam 2 \
  --mixed-finalists best-per-objective --plan-output out/study-plan.json
```

The timing receipt can also be a snapshot `{path, sha256, receipt}`. Plans count
path–policy evaluations, including validation, final evaluation and both
precision variants. The optional time projection pins its pilot source and
labels assumed depth/world multipliers. It is not a deadline or a confidence
bound. Full-actor world and deep timing pilots must inform any budget adjustment
before outcomes are used to select policies.

The default catalogue contains 86 cases: F2 and F3 each contain 58 cases; F4 has
28 structural cases. There are 36 deduplicated primary GDP/focal/world-control
cases. “Largest” equals fixed USA under nominal and fixed CHN under PPP, so these
aliases do not create duplicate jobs. Additional controls cover resource laws,
residual response, explicit coverage, interest correlation, votes, missing mass,
grouping, width, per-stage costs and cross-branch transactions. Hegemon cases add
a real world node, so country depth 1 is not an independent one-node game.

| Stage | Work |
| --- | --- |
| `pilot` | Small timing exercise with no substantive verdict |
| `f1` | Four small targets; exact/current-game reference, block neutrality, linear/nonlinear delivery, and 64/8 versus 256/32 approximations |
| `f2` | Frozen GDP-selected rules D563, T0 and H75; portability only |
| `f3` | Separate heuristic D/T/H searches for GDP, race probability, GDP P5 and negative catastrophe probability |
| `f4` | Depth/grouping controls and joint mixed-class coordinate searches |

Pilot/F1 execution writes draft protocol and evidence files. It does not freeze
the full study budget. F2+ requires a scientific receipt containing
`smoke_passed`, `f1_passed`, matching `binary_sha256`, `input_sha256`,
`physical_sha256`, `engine_source_sha256`, and explicit smoke/F1 evidence paths.
The first F2+ job freezes the prospective protocol. F3 requires its completed F2
case; F4 requires its corresponding baseline F3 result. An `all` run pauses after
F1 if the scientific gate has not yet been issued. This is a calculation-quality
gate, not a request for user approval.

```bash
python3 scripts/run_study.py --stage f1 --execute --binary ./recursive-f
python3 scripts/run_study.py --stage all --execute --binary ./recursive-f \
  --gates out/study/gates.json --workers 30 --search-paths 4 \
  --validation-paths 16 --final-paths 128 --baseline-final-paths 1024 \
  --precision-paths 16 --mixed-finalists best-per-objective
```

`--only-case` accepts repeatable case-ID patterns and includes required baseline
dependencies for selected F4 cases. `--max-new-jobs N` pauses cleanly between jobs.
All runner-managed jobs execute sequentially, with at most 30 workers in one job;
external timing jobs must finish before runner execution. A process lock prevents
two runners from launching into the same model directory.

## Search, freezing and approximation evidence

Search evaluates all 18 D rules, 24 evenly spaced T rules and 24 H strata in
canonical catalogue order, including D563/T0/H75. It is a recorded heuristic
search, not exhaustive evaluation of all 2,640 rules. At deeper structures,
coordinate beams have 2–4 rules per class and objective, with explicit rounds and
coverage fractions. The main USA mixed-group cases enumerate every class sequence
up to depth 3, then search parameters within those sequences.

Search retains up to three candidates per objective/class sequence. Independent
validation selects and freezes policies before final evaluation. The default
`--mixed-finalists best-per-objective` still searches and validates the full class
matrix; final evaluation uses the union of each pure-family objective finalist
and each objective's best genuinely mixed sequence. `all-sequences` additionally
evaluates each sequence's validation winner on the final sample. Final outcomes
never change either selection. All path-count choices are prospective; a budget
file must declare a pilot-timing basis and identify the pilot receipt hash.

Matched precision jobs compare the same frozen policies and path seeds under
64 pivotal samples/8 power candidates and 256/32. The auditor reports contrast
errors and their sampling uncertainty. A zero observed error is not treated as
known zero error. Insufficient P5 tail data or bootstrap resolution remains
noncertifying. Higher-level delivery and joint-context approximations keep their
partial-target scope even when a numerical refinement is stable. Whole-protocol
planned comparison counts are supplied for multiplicity adjustment.
The final-effect family and refinement-error family each receive alpha 0.025;
their combined gate uses a 0.05 union-bound budget, subject to the stated interval
assumptions and eligibility checks. Separate small-model F1 diagnostics use their
own explicitly reported confidence level.

## Receipts and resuming

The output contains a frozen `protocol.json` once F2+ begins, separate source
epochs, atomic job receipts, stdout/stderr logs and an append-only checkpoint
journal. Each completed raw NDJSON is validated, compressed atomically with a
deterministic gzip header, checked against the engine's uncompressed SHA, and
referenced by compressed and uncompressed hashes. Complete engine output can be
recovered after an orchestrator crash without rerunning the engine.

Rerunning the same command reuses validated jobs and frozen selections. Failed
jobs and jobs with an unknown return code retain partial files and are blocked
for the same source epoch. Changed code or inputs create a separate epoch; old
raw results are not silently mixed into it. Main-stage jobs without their frozen
protocol or final jobs without their original frozen selection are not accepted
as a new selection opportunity.

Per-case `complete.json` hashes the selection, independent audit and approximation
evidence. Completion means the requested calculation and audit ran successfully;
it does not imply a statistically or economically established winner. Reports
must preserve unresolved error, tail, grouping and residual-response sensitivity.
This runner does not merge a branch, open a pull request or publish results.

## Registered exploratory run and completion pipeline

The engine for the registered run is frozen at
`2ad06a83c6fc78a2d7aac9dfe73139a835b60058`. Its build receipt pins the executable,
individual engine sources, physical reference, empirical inputs and compiler.
F1 covers both nominal and PPP weights: 12 cases, 46 jobs and 8,640 path–policy
evaluations. Exact finite-node references are distinct from an exact dynamic
solution of the whole game.

The timing-based decision is preserved in [planning/budget-plan.json](planning/budget-plan.json).
The main series retains all 86 cases (58 F2, 58 F3, 28 F4). It uses 2 search
paths, 8 validation paths, 32 final paths and 8 matched refinement paths per
profile. The two empirical independent-USA d1 baselines instead use 1,024 final
paths. The coordinate search uses one round and beam size 2. These are declared
exploratory budgets, not evidence that the final comparison will resolve a
winner. All prescribed mixed class sequences reach search and validation;
only the independently selected finalists proceed to final evaluation.

New receipts declare `observables_schema=course-r-v1`. They retain all six
countries' course counters. Outside search and validation, they also retain the
focal country's annual GDP, actual/current-plan work, persistent readiness,
entrenchment by level and complete course episodes. Lag80 separates completed
events from right-censored durations. D4 reports successes and its eligible
denominator separately. Annual R measures entrenchment, not competence.

`scripts/assess_f1.py` can issue a source-pinned **exploratory execution gate**
only after all required measurements and integrity checks finish. In this gate,
`f1_passed` means reproducible measurements and accounting invariants have
passed; `global_convergence_certified=false` explicitly prevents interpreting
that flag as a uniform accuracy theorem. Finite-refinement sign changes,
sparse tails and unquantified deep/world closure errors remain visible.

`scripts/complete_pipeline.py` is a separate, explicitly configured coordinator.
It waits for the existing F1 service without stopping it, assesses completed
evidence, runs the frozen main command, requires every stage marker, packages
only hash-verified completed results, and runs article and browser checks.
It can then commit the configured generated paths, push the existing branch and
open the user-requested PR. It never merges. Source/HEAD drift, incomplete
evidence or a failed check blocks publication while preserving calculation
artifacts. The coordinator's check-config mode performs no calculations or
publication writes.

The public package lives under `v10-site/recursive/`, including raw gzip files,
receipts, CSV, canonical JSON, model text and SVG figures. The scientific
specification is [here](../../docs/v10-recursive-model.md); execution coverage
and actual findings are published separately after the final receipts exist.

### Точные ускорения расчёта

Реализация использует кеш строго одинаковых физических оценок и продолжений,
а также аналитическую подсказку цены с проверкой исходного 36-шагового поиска.
В контрольной матрице 8 конфигураций / 20 записей научные выходы совпали побитно.
CPU-ускорение составило 1,03–1,28× для обычной оценки и 4,71–4,74× для проверенных
нелинейных d2-путей; это не прогноз коэффициента всего поиска.
[Доказательство и воспроизводимый протокол](../../docs/v10-recursive-optimization.md).
Новая сборка проходит собственный полный F1, без переноса прежнего gate.
