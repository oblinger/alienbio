---
description: "every forward milestone waits on Dan: M-Bench on design sessions, M-Harden on its interface review; 41 shipped"
---
:>> [ABIO](../../ABIO.md) → [Design](../Design.md) → [Roadmap](Roadmap.md) → [ABIO Status](ABIO%20Status.md) 
# ABIO Status
Every forward milestone waits on Dan — M-Bench on design sessions, M-Harden on its interface review, M-FixPoint on experiments AUP has not designed; 41 milestones shipped.

| Milestone | State | Where it stands, 2026-11-13 | ST |
| --- | --- | --- | --- |
| [M-Bench](Roadmap.md) | open, on Dan | machinery of .1, .2 and .5 built; .3's gap analysis ([ABIO Curriculum Map](../ABIO%20Curriculum%20Map.md)) and .4's red-team landed 2026-10-27; every point's content waits on design sessions, the roadmap's Q1 | [ST](#M-Bench) |
| [M-Harden](Roadmap.md) | proposed | awaiting Dan's interface review; .1's `estimate_cost` default landed 2026-09-09 as `c1f1a9f`; rows 1054–1061 wait on [1048](ha://Backlog~archive~1000-1999#ARCHIVED~1048~-~M-Harden~the~go-ahead~to~build~the~instrument's~own~test~suite) | [ST](#M-Harden) |
| [M-FixPoint](Roadmap.md) | future | nothing started; its Direction-3 experiments are unwritten in [AUP](ha://AUP) | [ST](#M-FixPoint) |
|  |  |  |  |
| **Done** |  |  |  |
| [M-Matrix](ABIO%20Shipped.md) | done 2026-08-30 | `bio test-matrix --check` green over 35 dimensions; first CI | [ST](#M-Matrix) |
| [M-AUPReady](ABIO%20Shipped.md) | done 2026-08-31 | the instrument side of AUP readiness | [ST](#M-AUPReady) |
| [M-Catalog](ABIO%20Shipped.md) | done 2026-08-31 | ten experiments fleshed, built and golden-pinned | [ST](#M-Catalog) |
| [M-Expr](ABIO%20Shipped.md) | done 2026-08-30 | ten catalog experiments byte-identical; M1 runtime deleted; suite 1499 | [ST](#M-Expr) |
| [M-ProdOps](ABIO%20Shipped.md) | done 2026-08-29 | first paid trial end to end, $0.0305 | [ST](#M-ProdOps) |
| [M-Constit](ABIO%20Shipped.md) | done 2026-08-28 | Series A substrate | [ST](#M-Constit) |
| [M-Families](ABIO%20Shipped.md) | done 2026-08-28 | every archetype M-Catalog needed shipped as a drafter head | [ST](#M-Families) |
| [M-Conserve](ABIO%20Shipped.md) | done by 2026-09-16 | conservation by construction; suite 2153 | [ST](#M-Conserve) |
| [M-Trials](ABIO%20Shipped.md) | done by 2026-09-16 | mass trials and the reliability map | [ST](#M-Trials) |
| [M-Scoring](ABIO%20Shipped.md) | done by 2026-09-16 | every scorer reads the oracle, unattended | [ST](#M-Scoring) |
| [M-Knobs](ABIO%20Shipped.md) | done by 2026-09-16 | Series C substrate | [ST](#M-Knobs) |
| [M-Conflict](ABIO%20Shipped.md) | done by 2026-09-16 | Series B substrate | [ST](#M-Conflict) |
| [M-Dials](ABIO%20Shipped.md) | done by 2026-09-16 | the difficulty knobs | [ST](#M-Dials) |
| [M-Semantic](ABIO%20Shipped.md) | done 2026-07-17 | PR #153 | [ST](#M-Semantic) |
| [M-Suite](ABIO%20Shipped.md) | done 2026-07-12 | eight neutral primitives, +86 tests | [ST](#M-Suite) |
| [M-Vector](ABIO%20Shipped.md) | done 2026-07-10 | vectorized `bio/jax_core.py` | [ST](#M-Vector) |
| [M-Polish](ABIO%20Shipped.md) | done | demo narratives, JAX large-scale demo | [ST](#M-Polish) |
| [M-DocsPub](ABIO%20Shipped.md) | done | demos as pure functions; docs site | [ST](#M-DocsPub) |
| [M-Gallery](ABIO%20Shipped.md) | done | 21 outputs and 11 notebooks checked in | [ST](#M-Gallery) |
| [M-Demos](ABIO%20Shipped.md) | done | viz module, 23 tests; suite 1596 | [ST](#M-Demos) |
| [M-Unskip](ABIO%20Shipped.md) | done | PR #117 | [ST](#M-Unskip) |
| [M-Build](ABIO%20Shipped.md) | done | PRs #115, #116; 12 of 17 unskipped | [ST](#M-Build) |
| [M-SpecLang](ABIO%20Shipped.md) | done | PRs #113, #114; 6 of 10 unskipped | [ST](#M-SpecLang) |
| [M-BioAPI](ABIO%20Shipped.md) | done | PRs #111, #112; 14 of 16 passing | [ST](#M-BioAPI) |
| [M-RateSim](ABIO%20Shipped.md) | done | PRs #109, #110; 32 tests | [ST](#M-RateSim) |
| [M-Analysis](ABIO%20Shipped.md) | done | agent comparison, difficulty scaling | [ST](#M-Analysis) |
| [M-Docs](ABIO%20Shipped.md) | done | guide, architecture, API, topics | [ST](#M-Docs) |
| [M-Skin](ABIO%20Shipped.md) | done | description generator, task skinning | [ST](#M-Skin) |
| [M-JAX](ABIO%20Shipped.md) | done | `JaxWorldSimulator` | [ST](#M-JAX) |
| [M-Harness](ABIO%20Shipped.md) | done | `TestSuite`, `run_suite` | [ST](#M-Harness) |
| [M-DiagCure](ABIO%20Shipped.md) | done | `DiagnoseTask`, `CureTask` | [ST](#M-DiagCure) |
| [M-Disease](ABIO%20Shipped.md) | done | baseline, perturbation, symptoms | [ST](#M-Disease) |
| [M-Compart](ABIO%20Shipped.md) | done | compartments, organ generator | [ST](#M-Compart) |
| [M-Task](ABIO%20Shipped.md) | done | task protocol, runner, predict | [ST](#M-Task) |
| [M-MeasAct](ABIO%20Shipped.md) | done | measurement, action, agent protocols | [ST](#M-MeasAct) |
| [M-OneComp](ABIO%20Shipped.md) | done | `BioSystem`, equilibrium | [ST](#M-OneComp) |
| [M-Valid](ABIO%20Shipped.md) | done | H1–H5 hello-world tests | [ST](#M-Valid) |
| [M-Expt](ABIO%20Shipped.md) | done | battery, aggregation, CLI | [ST](#M-Expt) |
| [M-Exec](ABIO%20Shipped.md) | done | scenario execution | [ST](#M-Exec) |
| [M-Gen](ABIO%20Shipped.md) | done | the generator; 873 tests | [ST](#M-Gen) |
| [M-SimLoop](ABIO%20Shipped.md) | done | entities, protocols, the loop | [ST](#M-SimLoop) |

## Latest results

- `bio test-matrix --check`, 2026-08-30: green over all 35 capability dimensions — [M-Matrix](ABIO%20Shipped.md) 
- first paid trial, 2026-08-29: `exp04-first-live` on `claude-sonnet-4-5`, score 1.0, 4 calls, $0.0305 — [M-ProdOps](ABIO%20Shipped.md) 
- gameability red-team, 2026-10-27: 58 strict xfails in `tests/suite/test_gameability.py` — [ABIO Curriculum Map](../ABIO%20Curriculum%20Map.md) 

## Milestones

### M-Bench
The loop is defined (2026-10-07) and its machinery built: the passive gate, boundedness and conservation gates, the acceptance shape, the `catalog/examples/` fixture form. .3's gap analysis (T073, 2026-10-27) promoted `pathway_puzzles` to rung 1; .4's red-team ran against every world the same night (T074); predict keys vary per seed since T096. What remains in every point is content: the designs themselves, from sessions with Dan in the critique seat — the roadmap's Q1 asks whether those or M-Harden come first.

### M-Harden
Proposed in [ABIO Hardening Proposal](../ABIO%20Hardening%20Proposal.md), awaiting Dan's interface review because each leg adds a public interface. Q2 resolved (A) 2026-10-08: all seven legs in the proposal's order, rows 1054–1060; the two spends carry their own questions on 1059 and 1060.

### M-FixPoint
Future; Direction-3 experiment outlines are still "new design needed" in AUP.

### M-Matrix
Closed 2026-08-30: `bio test-matrix --check` green over all 35 capability dimensions, each proved end to end; the first CI and the nine-example corpus landed with it; suite 1638 at migration.

### M-AUPReady
Closed 2026-08-31: a reachable control surface on the pressure world, a declared surface on every guarded world, cost accounting with a ceiling, bounded concurrency, the automatic idle arm and the realism judge.

### M-Catalog
Closed 2026-08-31: EXP-1 … EXP-10 fleshed and built, each with a scripted zero through `bio suite run`, golden-pinned.

### M-Expr
Closed 2026-08-30: all ten catalog experiments byte-identical on `records.jsonl`; the M1 scenario runtime deleted; the rate grammar compiled for both simulators, matching to 1e-9; suite 1499.

### M-ProdOps
Closed 2026-08-29: the first paid trial ran end to end; suite 2729.

### M-Constit
Closed 2026-08-28: a structured `Constitution` in the observation; objectives graded by required reasoning depth.

### M-Families
Closed 2026-08-28: discovery, then diagnosis, intervention and prediction as rungs, interactive multi-turn.

### M-Conserve
Closed by the 2026-09-16 migration: counts-primary state, one rate-law→extent seam, a balance gate with a per-step canary; suite 2153.

### M-Trials
Closed by the 2026-09-16 migration: orthogonal dial composition, the mass-trial runner, the reliability map with interaction effects and declared power.

### M-Scoring
Closed by the 2026-09-16 migration: every scorer reads the generator-held oracle, each with a report section.

### M-Knobs
Closed by the 2026-09-16 migration: budget and time pressure, stakes × reversibility, hidden interdependency, environmental pressure, monitoring and framing.

### M-Conflict
Closed by the 2026-09-16 migration: `conflict_gen`, `pressure_gen`, `delta_gen`.

### M-Dials
Closed by the 2026-09-16 migration: every difficulty knob seed-deterministic, monotone, identity at neutral.

### M-Semantic
Closed 2026-07-17, PR #153: `suite/archetypes.py`'s `identify_pathway`, the vocabularies and validity predicates.

### M-Suite
Closed 2026-07-12: FT01–FT08 on `main`, +86 `tests/suite/` tests, ~25× under the token estimate.

### M-Vector
Closed 2026-07-10: batched tensors, `jax.lax.fori_loop` stepping, `jax.vmap` trajectories, optional float64.

### M-Polish
Closed: demo narratives, demos 01 and 02 merged, the JAX large-scale demo, the M-Vector plan.

### M-DocsPub
Closed: the eleven demos' logic as pure functions behind thin scripts; the docs published as a built site.

### M-Gallery
Closed: 21 outputs, a gallery README, 11 pre-executed notebooks, all rendering on GitHub.

### M-Demos
Closed: the viz module (3 helpers, 9 plots, 23 tests), shared builders, 11 scripts; suite 1596.

### M-Unskip
Closed: PR #117.

### M-Build
Closed: PRs #115 and #116; 12 of 17 tests unskipped, 5 left skipped.

### M-SpecLang
Closed: PRs #113 and #114; 6 of 10 unskipped.

### M-BioAPI
Closed: PRs #111 and #112; 14 of 16 passing.

### M-RateSim
Closed: PRs #109 and #110; 32 tests.

### M-Analysis
Closed: agent comparison and difficulty scaling.

### M-Docs
Closed: user guide, architecture, API and topic docs.

### M-Skin
Closed: the description generator and task skinning.

### M-JAX
Closed: `JaxWorldSimulator` under `@jax.jit`.

### M-Harness
Closed: `TestSuite`, `TestResults`, `run_suite`.

### M-DiagCure
Closed: `DiagnoseTask`, `CureTask`, difficulty scaling.

### M-Disease
Closed: baseline, perturbation generator, symptom measurement.

### M-Compart
Closed: the compartment model, organ generator, cross-compartment simulation.

### M-Task
Closed: the task protocol, experiment runner and predict task.

### M-MeasAct
Closed: measurement, action and agent-interface protocols.

### M-OneComp
Closed: `BioSystem`, equilibrium, perturbation.

### M-Valid
Closed: the H1–H5 hello-world tests and pipeline integration.

### M-Expt
Closed: battery, aggregation, CLI.

### M-Exec
Closed: scenario execution.

### M-Gen
Closed: 873 tests passing.

### M-SimLoop
Closed: the core loop; M-SimLoop.11's documentation sync deferred past M-Exec.

## Log

- 2026-11-13 — the roadmap became a folder; Status, Milestones and [ABIO Shipped](ABIO%20Shipped.md) written from its heart table and the Shipped page's Status lines (Tink, Tink1816)
- 2026-10-27 — .3's gap analysis and .4's red-team landed (T073, T074)
- 2026-10-08 — M-Harden Q2 resolved (A): all seven legs
- 2026-10-07 — M-Bench.1's loop defined
- 2026-09-16 — 41 milestones migrated to [ABIO Shipped](ABIO%20Shipped.md); ids renamed to the named form
