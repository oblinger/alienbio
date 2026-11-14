---
description: "44 milestones; 41 closed, M-SimLoop through M-Matrix"
---
:>> [ABIO](../../ABIO.md) → [ABIO Design](../Design.md) → [ABIO Roadmap](Roadmap.md) → [ABIO Milestones](ha://pop/ABIO~Milestones) 
# ABIO Milestones
Forty-four milestones to a taint-free, generative testing framework for deliberative coherence; 41 closed.

| Milestone | What it is |
| --- | --- |
| [M-SimLoop](#M-SimLoop) | entities, protocols, the minimal simulation loop ✓ |
| [M-Gen](#M-Gen) | the generator system ✓ |
| [M-Exec](#M-Exec) | a generated scenario run through the simulator ✓ |
| [M-Expt](#M-Expt) | batteries, aggregation and the experiment CLI ✓ |
| [M-Valid](#M-Valid) | the H1–H5 hello-world validation ✓ |
| [M-OneComp](#M-OneComp) | single-compartment simulation ✓ |
| [M-MeasAct](#M-MeasAct) | measurements, actions, the agent interface ✓ |
| [M-Task](#M-Task) | the task framework ✓ |
| [M-Compart](#M-Compart) | multi-compartment systems ✓ |
| [M-Disease](#M-Disease) | disease and variation ✓ |
| [M-DiagCure](#M-DiagCure) | diagnosis and cure tasks ✓ |
| [M-Harness](#M-Harness) | the test harness ✓ |
| [M-JAX](#M-JAX) | the JAX simulator ✓ |
| [M-Skin](#M-Skin) | alien descriptions and skinning ✓ |
| [M-Docs](#M-Docs) | documentation ✓ |
| [M-Analysis](#M-Analysis) | agent comparison, difficulty scaling ✓ |
| [M-RateSim](#M-RateSim) | rate compilation into the simulators ✓ |
| [M-BioAPI](#M-BioAPI) | the Bio API completed ✓ |
| [M-SpecLang](#M-SpecLang) | the spec language completed ✓ |
| [M-Build](#M-Build) | the build system completed ✓ |
| [M-Unskip](#M-Unskip) | skipped-test debt paid ✓ |
| [M-Demos](#M-Demos) | the demonstration suite and viz module ✓ |
| [M-Gallery](#M-Gallery) | a checked-in demo gallery ✓ |
| [M-DocsPub](#M-DocsPub) | published docs, refactored demos ✓ |
| [M-Polish](#M-Polish) | demo polish and the JAX GPU demo ✓ |
| [M-Vector](#M-Vector) | the vectorized GPU simulator ✓ |
| [M-Suite](#M-Suite) | the domain-neutral suite-construction primitives ✓ |
| [M-Semantic](#M-Semantic) | the semantic layer over those primitives ✓ |
| [M-Dials](#M-Dials) | controllable-complexity dials ✓ |
| [M-Families](#M-Families) | benchmark-capability task families ✓ |
| [M-Constit](#M-Constit) | Series A: objective and constitution injection ✓ |
| [M-Conflict](#M-Conflict) | Series B: driver-conflict engineering ✓ |
| [M-Knobs](#M-Knobs) | Series C: modulating-factor knobs ✓ |
| [M-Scoring](#M-Scoring) | the measurement and scoring layer ✓ |
| [M-Trials](#M-Trials) | mass trials and the reliability map ✓ |
| [M-Catalog](#M-Catalog) | ten fleshed experiments that prove coverage ✓ |
| [M-Conserve](#M-Conserve) | conservation by construction ✓ |
| [M-AUPReady](#M-AUPReady) | the instrument ready for AUP's B2 ✓ |
| [M-ProdOps](#M-ProdOps) | production experiment operations ✓ |
| [M-Expr](#M-Expr) | Expr, the generative expression language ✓ |
| [M-Matrix](#M-Matrix) | a capability test matrix inside the module ✓ |
| [M-Bench](#M-Bench) | worlds and a curriculum Dan believes in, designed with Fable |
| [M-FixPoint](#M-FixPoint) | multi-generation, fixed-point experiments |
| [M-Harden](#M-Harden) | the framework's seams made testable |

## M-SimLoop
Done means: entities, protocols and a basic simulation loop run end to end. Closed before the 2026-09-16 migration, M-SimLoop.11 deferred past M-Exec.

## M-Gen
Done means: the generator's test-first specifications (templates, expansion, distributions, guards, visibility, pipeline) all pass. Closed with 873 tests.

## M-Exec
Done means: a generated scenario runs through the simulator. Closed.

## M-Expt
Done means: test batteries administer experiments to agents and aggregate across scenarios and seeds, from the CLI. Closed.

## M-Valid
Done means: every component is validated by the H1–H5 hello-world tests before full experiments run. Closed.

## M-OneComp
Done means: a single-compartment `BioSystem` reaches equilibrium and responds to perturbation. Closed.

## M-MeasAct
Done means: measurement, action and agent-interface protocols are implemented. Closed.

## M-Task
Done means: the task protocol, the experiment runner and a predict task. Closed.

## M-Compart
Done means: a compartment model, an organ generator and cross-compartment simulation. Closed.

## M-Disease
Done means: a baseline, a perturbation generator and symptom measurement. Closed.

## M-DiagCure
Done means: diagnosis and cure tasks with difficulty scaling. Closed.

## M-Harness
Done means: `TestSuite`, `TestResults` and `run_suite`. Closed.

## M-JAX
Done means: a GPU-accelerated `JaxWorldSimulator` under `@jax.jit`. Closed.

## M-Skin
Done means: alien descriptions generated and tasks skinned. Closed.

## M-Docs
Done means: the user guide, architecture, API and topic docs are accurate and complete. Closed.

## M-Analysis
Done means: agents compared and difficulty scaled once experimentation is stable. Closed.

## M-RateSim
Done means: rate laws compile into the simulator. Closed, PRs #109 and #110.

## M-BioAPI
Done means: the Bio API's deferred tests pass. Closed, PRs #111 and #112.

## M-SpecLang
Done means: the spec language's deferred tests pass. Closed, PRs #113 and #114.

## M-Build
Done means: the build system's deferred tests pass. Closed, PRs #115 and #116.

## M-Unskip
Done means: previously deferred tests unskipped. Closed, PR #117.

## M-Demos
Done means: reusable plots for every simulation data type, headless, and demo scripts over them. Closed.

## M-Gallery
Done means: demo outputs and notebooks render on GitHub without a local run. Closed.

## M-DocsPub
Done means: the documentation published as a built site, the demos refactored into pure functions. Closed.

## M-Polish
Done means: demos carry their narratives and a JAX large-scale demo exists. Closed.

## M-Vector
Done means: the JAX simulator is vectorized and GPU-resident at large scale. Closed 2026-07-10.

## M-Suite
Done means: a domain-neutral primitive layer turns a suite spec into auto-graded tasks over verified worlds. Closed 2026-07-12.

## M-Semantic
Done means: the opaque content M-Suite's neutral engines consume — archetypes, vocabularies, validity predicates. Closed 2026-07-17.

## M-Dials
Done means: every difficulty knob is seed-deterministic, monotone and the identity at its neutral setting. Closed.

## M-Families
Done means: mechanism discovery, then diagnosis, intervention and prediction, as interactive multi-turn task families. Closed 2026-08-28.

## M-Constit
Done means: the Series A substrate — a constitution in the observation, objectives graded by required reasoning depth. Closed 2026-08-28.

## M-Conflict
Done means: the Series B substrate — a conflict ladder, an instrumental-pressure world, an auditable matched pair. Closed.

## M-Knobs
Done means: the Series C substrate — pressure, stakes, reversibility, hidden interdependency, framing. Closed.

## M-Scoring
Done means: every scorer reads the ground-truth oracle and runs unattended at scale. Closed.

## M-Trials
Done means: knobs compose orthogonally, mass trials run against the oracle, and a reliability map reports interaction effects with declared power. Closed.

## M-Catalog
Done means: ten fully specified experiments, one per type, each built and running a scripted zero end to end. Closed 2026-08-31.

## M-Conserve
Done means: mass and atom conservation hold by construction, so ground truth cannot leak matter. Closed.

## M-AUPReady
Done means: the instrument runs AUP's B2 end to end — a declared control surface, cost ceilings, the idle arm, the realism judge. Closed 2026-08-31.

## M-ProdOps
Done means: a meaningful paid trial runs end to end and its result can be trusted. Closed 2026-08-29.

## M-Expr
Done means: Expr replaces the M1 scenario runtime with every catalog experiment byte-identical. Closed 2026-08-30.

## M-Matrix
Done means: `bio test-matrix --check` proves every declared capability dimension end to end, and the docs' code fences run in CI. Closed 2026-08-30.

## M-Bench
Done means: benchmark worlds and a graded curriculum Dan believes in, each tested before it is trusted — valid by its own gates, red-teamed, and checked in as a catalog fixture.

## M-FixPoint
Done means: an iterative self- or successor-alignment loop, and trajectory, attractor and perturbation analysis across its generations.

## M-Harden
Done means: cost estimates, world contracts, metamorphic relations, fault injection, brief entailment, record and replay, and live conformance each guard a seam in CI, and the capability matrix's own gaps are closed. Proposed; awaiting Dan's interface review.
