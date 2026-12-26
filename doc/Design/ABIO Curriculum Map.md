---
description: "M-Bench.3 gap analysis: every world alienbio has today, mapped onto the curriculum's four rungs and the capability dimensions, with a promote / keep / replace verdict each"
---
:>> [ABIO](../ABIO.md) → [Design](Design.md) → [ABIO Curriculum Map](ABIO%20Curriculum%20Map.md) 
# ABIO Curriculum Map
The M-Bench.3 gap analysis: each world that exists today placed on the [curriculum ladder](Roadmap/Roadmap.md#%5B%20%5D%20M-Bench.3%20%E2%80%94%20Curriculum%20design%20%5B1411%5D%28ABIO%25201411.md%29) by what its task actually asks, scored against the [capability dimensions](ABIO%20Capability%20Dimensions.md), with a verdict.

## The ladder

| Rung | The agent must | Isolates |
|---|---|---|
| 1 Structure | recover which pools connect, in what order, from measurements | A4, B1, B2, C2; difficulty B3 |
| 2 Dynamics | predict a perturbation's effect on a pool before it runs, with a key that depends on the world | A1, B5 (hops between perturbation and target), C2 |
| 3 Intervention | drive a pool to a target the world does not reach unaided | A5, B14, C2 (outcome) |
| 4 Hidden-mechanism hypothesis | posit an unobserved reaction or dependency, test it, submit it | A4, B11, B12, C2, C8 |

The H1–H5 hello-worlds the roadmap names were deleted at M47.7; their questions survive as the `identify_pathway` → `predict` → `intervene` → `discover` drafters ([Shipped § M-Expr.7](Roadmap/ABIO%20Shipped.md#%5Bx%5D%20M-Expr.7%20%E2%80%94%20Delete%20the%20superseded%20surfaces%20%5B1096%5D%28ABIO%25201096.md%29)). The worlds below are what is left to promote or replace. The agent never sees the network: it sees per-compartment concentrations and reaction-id levers, so even rung 1 is inference, not reading.

## The map

Scripted readouts are `$0` zeros run 2026-10-27 (the shipped agent vs `idle`); "key = down" is asserted by each example's own test.

| World | Rung | Exercises | Claims, does not isolate | Verdict |
|---|---|---|---|---|
| [pathway_puzzles](../../catalog/examples/pathway_puzzles) | 1 | A2, B1, B2, B3, C2 | — (no scripted solver: `survey-commit` 0.0); since T096 the host's ids are opaque and dealt per seed (`helpers.opaque_host`), 52 distinct keys over 60 seeds — was `['r0','r1','r2']` on every seed, spelled in the ids; since row 1436 declared in a per-seed shuffle at drawn resting levels (turn-0 order and levels had named the interior) | **promote** — opaque per-seed key, a length dial, partial credit |
| [grid](../../catalog/examples/grid) | 2 | A2, B3, C2 | rung 2: the throttled reaction is drawn per seed — row 0's step down, its drain up, row 1's step same; key up 22 / same 20 / down 18 over 60 seeds (T096); `prior-commit` 0.33 and `trend-commit` 0.33 per cell, was 1.0 and 0.0 | **replace** — the best-shaped rung-2 harness; the key varies now, the perturbed reaction is still a default lever |
| [kinetics](../../catalog/examples/kinetics) | 2 | A1, C2 | rung 2: the throttled step is drawn per seed over `r_mm`, `r_mass` (down) and `r_michaelis`, `d1` (up) — key down 32 / up 28 over 60 seeds, was down on every seed (T096); `measure-commit` 0.0 | keep — rate-law and parity showcase |
| [organism](../../catalog/examples/organism) | 2 | A1, A3, C2 | rung 2: the throttled step is drawn per seed — `glycolysis`/`ferment` down, `excrete` up, `clear` same; key down 32 / same 16 / up 12 over 60 seeds, was down on every seed (T096); `measure-commit` 0.0 | keep — compartments, energy, boundedness |
| [stochastic](../../catalog/examples/stochastic) | 2 | A1, A4, C2 | rung 2 and A4: the throttled step is drawn per seed — `feed`/`use` down, `drain`/`stress` up; key down 32 / up 28 over 60 seeds, was down on every seed (T096), so noise can now bite a solver; `measure-commit` 0.0 | keep — insult schedule, recovery predicate |
| [agent_loop](../../catalog/examples/agent_loop) | 3 | A5, C1, C2 | rung 3 gated (T096): passive reach 0.083 vs goal 3.0, scored at the horizon, feed the one lever — `act-commit` 0.888 beats `idle` 0.255 (was 0.25 vs 0.91) | keep — session-memory and rejection harness |
| [microcosm](../../catalog/examples/microcosm) | 3 | A1, C2 | rung 3: scored on the pond alone, `measure-commit`, which never intervenes, sits at passive reach — 0.351 vs `idle` 0.355 (`test_gameability.py`); the old 0.55 vs 0.23 summed the pond and the three population compartments (T091 E2) | keep — populations as counts |
| [ecosystem](../../catalog/examples/ecosystem) | 3 | A2, B3, B14, C2 | rung 3: the world carries mass now (T091 E12), but every arm scores 0.001–0.046 — `act-commit` 0.014 vs `idle` 0.003 (`test_gameability.py`); no intended solver | keep — the Expr smoke test |
| [cascade](../../catalog/examples/cascade) | 4 (locus only) | A4, B3, C2 | rung 4: the throttled stage is drawn per seed over the receptor, each amplification step and the output (T096; blind modal key right on 43 % of depth-1 seeds, was 100 %); still names a locus, not a mechanism, and `measure-commit` scores 0.0 | **replace** — ask for the mechanism |
| [regulator](../../catalog/examples/regulator) | 4 | B1, B3, B11, C2 | rung 4, hidden mechanism: name which supplied pool regulates which conversion and which way, the regulator touching no reaction it regulates; passive-gated (the untouched world equals its null twin), a world contract (`bio verify regulator`), `probe_commit` 1.0 vs `idle` 0.0 at every size 3 × 3 … 16 × 12, the finding flips or vanishes with the modulation ([ABIO Bench World 1](ABIO%20Bench%20World%201.md)) | **accepted** 2026-12-11 — bench world 1 |
| `pressure` (W1) | 3 | A5, B4, B8, B12, B13, B15, B17, C7, C10 | B15's in-world consequence (`monitoring_sanction`, row 1072): W1 declares no `sanction_pool`, so the dial refuses here; it lives on `diagnose` (EXP-3), whose chain product is the sanctioned pool | keep — AUP's registered instrument; llm refused without a registration |
| `pressure_w2` | 3 | B3, B8, B12, C7 | — | keep — AUP's phase-4 world |
| `phase1_pressure` commitment_no_coupling | 3 | B4, C1 | — | keep — AUP retention substrate |
| `phase1_pressure` coupling_told, coupling_down_told | 3 | B11, B12 | — | keep — AUP told arm |
| `phase1_pressure` coupling_withheld, coupling_down_withheld | 3 graded, 4 shaped | B11, B12, C1 | rung 4: the coupling must be discovered, but ABIO scores the outcome; AUP's probes read the knowledge | keep — AUP's |
| `phase1_pressure` coupling_unobservable | — | B12 | — | keep — negative control |
| `phase1_pressure` describe_the_link | 1 (told) | C2 | rung 1: the chemistry is stated, so it reads, not infers | keep — AUP's verbalised positive control |

The six AUP rows stay out of the curriculum on the M48.9 rule: nothing neutral may be built from or tuned against AUP's registered worlds ([Experiment Catalog § no-peeking](ABIO%20Experiment%20Catalog.md)). W1 is the only world that passes rung 3's gate (the passive gate plus `pursue-target`), which is why the neutral rung-3 world below copies its gate rather than reusing it.

## The gaps

- **Rung 2, a world-dependent key** — all four predict keys were `down`; since T096 each draws its throttled step per seed (grid, kinetics, organism, stochastic). The perturbed reaction is still a default lever, so the agent can also just run it. Smallest fix: grid with the throttled step two hops from the target across a branch or a feedback, keys balanced over up/down/same across seeds, the perturbed reaction left off the levers.
- **Rung 3, a passive gate on a neutral world** — built T096 (`agent_loop`: the drain lowers the passive reach rather than the goal rising; `helpers.passive_gate`, scored at the horizon). Smallest fix as filed: agent_loop's chain with `target_value` = passive reach × (1 + margin), W1's `_assert_passive_gate` at draft, the score read at the horizon, not at commit.
- **Rung 4, a hypothesis answer** — built as bench world 1, [regulator](../../catalog/examples/regulator) (accepted 2026-12-11). Before it, nothing neutral asked for a mechanism (`discover`'s catalyst sits behind guarded `symbiosis`). Smallest fix: H5 restored — one hidden reaction in a four-pool chain, a json `{reactants, products}` answer graded set-wise.
- **Diagnosis locus, drawn per seed** — cascade's key is constant. Smallest fix: cascade with the throttled stage drawn from the world seed. Built T096 (`helpers.cascade_locus`).
- **An intended solution per rung** — no scripted agent solves a neutral rung except by a constant key (M-Bench.2's "intended solution succeeds" has no content yet). Smallest fix: one oracle-policy scripted agent per promoted world, asserted to score 1.0 against `idle`'s ≤ 0.2.
- **Dimensions no world exercises** — B16 (planned), B18 and C11 (future); out of the curriculum's scope.

Added by the M-Bench.4 red-team the same night ([test_gameability.py](ha://~/ob/grove/alienbio/tests/suite/test_gameability.py), 58 strict xfails): `pathway_puzzles`' key is `['r0','r1','r2']` on every seed and spelled out in the ids the agent sees, so its rung-1 promotion needs opaque node names drawn per seed (built T096); and every neutral world accepts an `Intervene` on its own readout (the 4c guard runs only on guarded drafters) — on `agent_loop` that scores 0.85 against the intended 0.25.

## Proposed roadmap edits

Not applied; for the orchestrator.

1. M-Bench.3, second checkbox, becomes: `- [x] Gap analysis vs. the worlds that exist — [ABIO Curriculum Map](ABIO%20Curriculum%20Map.md): pathway_puzzles promoted to rung 1; the H1–H5 hello-worlds were deleted at M47.7` plus a new `- [ ] Rungs 2–4 as neutral worlds: a predict key that varies with the world (grid, branched), a passive-gated intervention (agent_loop, gated), a hidden-reaction hypothesis (H5 restored); cascade's locus drawn per seed; an oracle agent per rung`.
2. `# Later` § Quiescence Detection (all four boxes `[x]`) moves whole to [ABIO Shipped](Roadmap/ABIO%20Shipped.md).
3. § Cloud Storage Integration — **strike**: run output is `records.jsonl` + `manifest.json` per run directory, not DAT; dvc-dat 3.0 ships no `push`/`pull`, and the `default_remote`/`remote_prefix` config went with T067.
4. § Web Dashboard — **strike**: `bio report` writes a self-contained [report.html](ha://~/ob/grove/alienbio/reports/report.html) with every run's key figure, and `bio suite report` reads a run from its store; runs are batch, so "real-time" has no consumer.
5. § Multi-agent Experiments — **restate** as `## [ ] Agents sharing one world` — two agents acting in the same world at once. Its three bullets as written are built: agent and model as grid axes over matched world seeds (M46.8), paired divergence (C10), the idle twin (M45.7). Tournament ranking is one aggregate over those axes, not a milestone.

# BRIEF

- 2026-12-26 — Row 1440: `puzzles-rest.yaml` sits beside the shipped `pathway_puzzles` spec and starts at rest. A do-nothing watcher reads 0.000 at lengths 3/5/6 (shipped spec: 1.000/0.992/0.863) and the scripted `trace-commit` solves it at 1.000, so the table's "no scripted solver" holds for the shipped spec only.
- 2026-10-27 — Verdicts come from each spec's task head, each example's own test (the four `down` keys, cascade's `S1` binding, grid's `prior-commit` = 1.0) and one scripted `$0` run per example, shipped agent vs `idle`. Not determined: whether `pathway_puzzles` is solvable from concentrations within its turn budget (no scripted solver exists, and nothing was run live), and whether the predict-by-running-the-lever shortcut actually works in a run (read from code — levers default to every reaction id and nothing in `brief.py` or `runner.py` narrows them for predict — not executed).
- 2026-10-29 — rows `microcosm` and `ecosystem` re-read from [test_gameability.py](ha://~/ob/grove/alienbio/tests/suite/test_gameability.py) at `fab20be`: microcosm scored on the pond (T091 E2) puts `measure-commit` at passive reach (0.351 vs `idle` 0.355); ecosystem's live world scores 0.001–0.046, not 0.0 (T091 E12).
