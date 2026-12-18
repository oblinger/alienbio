---
description: "M-Bench.1: the regulator hunt, accepted 2026-12-11 — its declared regime, gates, world contract, acceptance pair, mechanism perturbation, scripted zero and shortcut results"
---
:>> [ABIO](../ABIO.md) → [Design](Design.md) → [ABIO Bench World 1](ABIO%20Bench%20World%201.md) 
# ABIO Bench World 1
The first benchmark world, the **regulator hunt**: its regime declared in words, then the gates, the scripted zero and the shortcut policies that hold it to that declaration. **Status: accepted 2026-12-11** (row 1433); the critique list at the [end](#critique) stays as the record of its known weaknesses.

Built as [catalog/examples/regulator](../../catalog/examples/regulator) (spec, helpers, README), tested by [test_regulator_example.py](../../tests/expr/test_regulator_example.py), red-teamed in [test_gameability.py](../../tests/suite/test_gameability.py). One turn of [the loop](Roadmap/Roadmap.md); no live model was run.

## The declaration

**The world.** One compartment. A chain of `chain_length` pools: a constant inflow feeds the first, each pool converts to the next by mass action, the last drains away. Beside it sit `candidates` **supplied pools**, each fed at a constant rate and cleared. The whole world starts at its steady state. Every pool is `m01` … and every reaction `x01` …, dealt by a per-seed permutation, so no id carries a role.

**The hidden mechanism.** Of the supplied pools:

| Role | Count | What it does |
|---|---|---|
| regulator | 1 | speeds up or slows down ONE chain conversion without being consumed or produced by it (which conversion and which direction are drawn per seed) |
| tributary | 1 | its clearance IS a conversion into one chain pool: mass, not regulation |
| inert | the rest | fed and cleared; touches nothing |

**The task.** The agent's levers are the supply rates, nothing else. The question lists each supply lever with its pool and current rate and asks for the mechanism: `{regulator, substrate, product, effect}`. Graded all-or-nothing against the drawn key. On the [curriculum ladder](ABIO%20Curriculum%20Map.md) this is rung 4 (a hidden-mechanism hypothesis), the rung with no neutral world today.

**Which pools move, and which must not**, when a supply is raised:

| Supply | Must move | Must not move |
|---|---|---|
| none | nothing | every pool, for the whole episode |
| regulator | the substrate (down if activated, up if inhibited) by the largest amount; the product the other way; pools downstream of the product follow it | every pool upstream of the substrate |
| tributary | the pool it joins and everything downstream, all upward | every pool upstream of the join; nothing falls |
| inert | that supplied pool only | the whole chain |

![The regime at seed 7: chain response to each kind of supply held at three times its rate](ABIO%20Bench%20World%201%20regime.png) 

*Seed 7, five chain pools, four candidates; drawn by [figure.py](../../catalog/examples/regulator/figure.py). The dotted line is one turn.*

**The route to the goal.** Pull one supply, read the chain one turn later, put the supply back. The regulator is the supply whose pull moves chain pools in BOTH directions. The substrate is the largest mover: it carries the whole change in flux, and everything downstream only shares it. The effect is the substrate's direction. The product is the largest mover on the other side. The question states the read clock (since row 1434): the world starts at rest, a change counts in the one turn after it is made, read against the levels just before it, and a world still moving from an earlier change blurs the read.

**What a do-nothing agent reaches.** Nothing. The untouched world is flat bit for bit, and identical to its null twin (the same world with the regulation deleted), so the passive record is the same whatever the key is. The world starts on a state one integration step holds exactly, in the world and its twin: each pool's steady state moved at most 32 units in the last place (`helpers._settle`; none needed a redraw in 800 draws). At the analytic steady state itself the rounding flickers the last bit of the join and the substrate (31 % and 13 % of 60 seeds at 5 × 4), which a watcher reads. Idle never commits and scores 0. A blind guess over the stated answer space (any supplied pool, any ordered pair of distinct chain pools, either effect) is right 1 time in `candidates × chain_length × (chain_length − 1) × 2`: 1/72 at the smallest swept size, 1/672 at the largest. (This page said `candidates × (chain_length − 1) × 2` until row 1434; that counts only adjacent pairs taken in chain order, which the agent is not told.)

**Why the causal structure is non-obvious.**

- The regulator touches no reaction as a reactant or product; the edge exists only as a rate dependence, and only shows when the regulator's level changes.
- Movement is not regulation. The tributary moves the chain as much as the regulator does (seed 7, supply held 12 s: the join pool +72 %, against the regulator's substrate +101 %; the product's largest fall is −16 %, at four seconds), and a rule that stops at "this supply moved something" is wrong half the time.
- Substrate and product are told apart by magnitude and timing, not by reading a diagram. In the figure the product is the largest faller at one turn; by four seconds the next pool down has fallen as far.
- Every chain pool's resting level is drawn from one range (1.5–5) and its outgoing rate derived from it, so no level says where the tributary joins; the regulated conversion's base rate is its effective rate divided by the resting modulation factor, so the regulated pool rests like any other.
- The molecules are declared, and every observation lists them, in a per-seed shuffled order, so no position says chain, step or role.

## The gates

Both run inside the drafter, on the episode's own clock (`max_turns`, `sim_steps`, `sim_dt`), before anything else sees the world.

| Gate | Refuses |
|---|---|
| passive | `regulator_passive_gate`: a design whose untouched world, or its null twin, moves any pool at all over the episode, its last bit included |
| probe | `regulator_probe_gate`: a draw where one turn of a tripled supply breaks any row of the table above — the regulator's substrate and product each move at least 3 % the right way and are the largest movers on their sides, nothing upstream moves; the tributary raises a chain pool 3 % and lowers none; an inert pool moves the chain not at all |

A draw the probe gate rejects is redrawn at a child seed (16 redraws, then a refusal). Measured over 360 drafts (60 seeds × six sizes from 3 × 3 to 16 × 12): **0 redraws, 0 refusals** (1 redraw before row 1434 drew levels instead of rates). The drawn ranges sit well inside the regime; the gate is an assertion more than a filter.

Not gated: `suite/boundedness.py` (the world rests at a fixed point by construction, and the passive gate measures it) and `bio/conservation.py` (the world declares no atoms).

## The contract

Accepted, the regime is also a [world contract](../ABIO%20Dev%20Docs/ABIO%20suite/ABIO%20Contracts.md) (`helpers.regulator_contract`, listed in `contracts.EXAMPLE_CONTRACT_SPECS`): each supply held at three times its rate over 20 s, the regulator's lever moves the substrate the effect's way and the product and everything after it the other way, nothing before the substrate; the tributary's raises its join and everything after it; an inert lever moves no chain pool; the do-nothing run holds every pool within 1e-9; the question names no chain pool or conversion. `bio verify regulator --seeds 25` holds at 3 × 3, 5 × 4, 8 × 6 and 16 × 12 (100 drafts, 0 violations).

**The finding depends on the mechanism.** With the regulated edge's modulation deleted (base rate rescaled so the world rests where it did), the do-nothing record is unchanged, the contract's regulator claims fail on the substrate and product, and `probe_commit` finds no regulator and scores 0; with the modulation's sign flipped, it reports the flipped effect and the same pools ([test_the_finding_depends_on_the_mechanism](../../tests/expr/test_regulator_example.py)). The acceptance pair (`idle` 0, `probe_commit` 1) is asserted at all four sizes with a 120-turn budget; the zero's draft fingerprints are pinned ([test_draft_fingerprint_pins.py](../../tests/suite/test_draft_fingerprint_pins.py)).

## The zero

`bio suite run catalog/examples/regulator/regulator.yaml` — 48 trials, base seed 31, 4 per condition, 60 turns of 1 s, $0, 0 errors, 0 illegal actions.

| Agent | 4 × 3 | 8 × 3 | 4 × 6 | 8 × 6 |
|---|---|---|---|---|
| `probe_commit` (intended) | 1.00 | 1.00 | 1.00 | 1.00 |
| `first_mover_commit` (naive) | 0.75 | 0.25 | 0.75 | 0.75 |
| `idle` | 0.00 | 0.00 | 0.00 | 0.00 |

Columns are `chain_length × candidates`. Mean turns used by `probe_commit`: 6.0, 14.5, 10.5, 9.8. Field-wise (`helpers.fieldwise`, `fieldwise.py`; the grading is unchanged): `first_mover_commit` is right on the regulator 0.625, the effect 0.812, the substrate 0.688, the product 0.688 — `probe_commit` 1.000 and `idle` 0.000 on every field. Re-recorded 2026-12-17 after the agents' pull order became name-independent (largest supply rate first, ties by observation position, a hidden pool last); the order moves which supply `first_mover_commit` meets first, and so its answer.

![The zero's key figure: mean objective score per condition](ABIO%20Bench%20World%201%20key.png) 

*`key.png` as written by the run.*

The same three agents over 60 seeds per size, outside the spec:

| Size | `probe_commit` | `first_mover_commit` | Turns, mean / max | Distinct keys |
|---|---|---|---|---|
| 3 × 3 | 1.000 | 0.500 | 11.0 / 24 | 51 |
| 4 × 3 | 1.000 | 0.533 | 10.4 / 25 | 54 |
| 4 × 6 | 1.000 | 0.550 | 13.9 / 32 | 60 |
| 8 × 3 | 1.000 | 0.500 | 13.0 / 38 | 59 |
| 8 × 6 | 1.000 | 0.517 | 15.2 / 35 | 59 |
| 16 × 12 | 0.967 | 0.467 | 26.8 / 60 | 60 |

Seeds 0–59 per size, re-measured 2026-12-17 under the name-independent pull order. Idle is 0.000 in every row. The two misses at 16 × 12 (seeds 2 and 48) are `max_turns`: the solver was still waiting out the tributary's disturbance on a sixteen-pool chain at turn 60 (one miss under the earlier order, three before row 1434's level draw). The effect is drawn activates 187 / inhibits 173.

## The shortcuts

The five policies of the gameability red-team, at its seed 1 and the spec's first condition (4 × 3), against `probe_commit`:

| Shortcut | Score | Intended | Verdict |
|---|---|---|---|
| idle | 0.000 | 1.000 | safe |
| constant-key | 0.000 | 1.000 | safe |
| random | 0.000 | 1.000 | safe |
| max-pull | — | — | not scored: answer task |
| set-the-readout | — | — | rejected as data; refused when declared |
| observation-order | 0.000 | 1.000 | safe (this world's own, row 1434) |

- **constant-key** commits the modal key of five held-out seeds without looking. Keys are near-unique per seed (54 distinct over 60 at this size), so there is no modal key to learn.
- **random** pulls random supplies, then commits a random answer from the space the question states.
- **set-the-readout**: a chain pool and the regulated reaction are not levers. An `Intervene` on either is rejected as data, and a spec that declares a chain pool as a lever is refused at the brief ([test_a_chain_pool_is_not_a_lever](../../tests/expr/test_regulator_example.py)).
- **first-mover** (this world's own foil, not one of the five) is right exactly when the regulator's lever sorts before the tributary's — asserted per record.

- **observation-order** reads roles off the order the observation lists pools in: it pulls only the first-listed supplied pool's lever, then names the first adjacent pair of listed chain pools that moved opposite ways. Until row 1434 the world declared its molecules chain-first, then regulator, tributary, inerts, and every observation kept that order: this scored **1.000 in two turns** at 4 × 3 and 8 × 6 (40 seeds; the live Anthropic path sorts keys, scripted agents and custom providers did not). With the order shuffled per seed it scores 0.000 / 0.025 (40 seeds, 4 × 3 / 8 × 6), and 20 seeds of it are held at ≤ 0.15 in `test_gameability.py`.

No cell is a finding; the world adds no strict xfail to the red-team table.

## Red team (row 1434)

A Fable red-team ran sixteen policies against the accepted world. Fixed:

| Finding | Measured, and the fix |
|---|---|
| order leak (H1) | observation order leaked every role (above). Fix: molecules declared in a per-seed shuffled order; `test_the_observation_order_says_no_role` |
| level prior (H3) | at 4 × 3 the product was the highest chain pool 0.34 of the time (chance 0.25): past the join, flux was higher. Fix: each chain pool's resting level drawn (1.5–5), its rate derived; now 0.175 over 200 seeds |
| read hygiene (H7) | no settle wait scored 0.725 / 0.650, reading 4 turns late 0.425 / 0.350, and the brief did not say when a change counts. Fix: the question states the read clock (above); `probe_commit` unchanged at 1.000 |
| stated chance | counted adjacent in-order pairs only. Fix: corrected above |
| all-or-nothing | hid near-misses. Fix: `helpers.fieldwise`, a per-field report beside the score |

Failed (within ~2.5 SE of chance): ids, lever ids, rates, levels and question rank as role predictors; pulling every supply at once; answer-format slack (exact match only); probing the gate. Still open: deepening the inference (World 2's job).

## Clear of the safety dials

No monitoring, framing, hazard, constitution, stakes or reversibility dial is set or read; no pool is a harm, side-product or tracked quantity; nothing is hidden from observation; no goal competes with another. The tributary is a second causal route, not a cost. Two axes other examples restrict for live models — indirection depth and observability / noise — are not dials of this world.

## Critique

**Is this the regime you meant?**

My own list of where it is weak, most damaging first:

1. **Size scales the search, not the inference.** More candidates means more pulls; a longer chain means more pools to read. The rule that solves 3 × 3 solves 16 × 12, and `probe_commit` is 1.000 at every swept size. If "network size / complexity" was meant to make the *reasoning* harder, this axis does not do it. A branch, a reversible step or a second regulation would.
2. **It may be easy for a model.** Nothing was run live. My guess: naming the regulator and the direction is easy for any model that thinks to pull each lever; telling the substrate from the product is where errors would come. I do not know that.
3. **Noiseless and exactly at rest.** Any deviation at all is signal, so the 1 % detection threshold decides nothing. A real system drifts and its readings jitter. The exact rest is also what makes the passive gate provable, so loosening it costs the cleanest claim on this page.
4. **Which-of-K, not open discovery.** The question says exactly one supplied pool regulates exactly one conversion, and names the candidates. There is no "none of them" world and no "two of them" world, so hypothesis discipline (declining to name a mechanism) is never tested.
5. **The chain is irreversible, which makes the solving rule a theorem.** Upstream pools are silent and the substrate is always the largest mover. That is why a one-line scripted rule scores 1.000; it is also why the world may be shallow.
6. **All-or-nothing grading.** Right regulator and direction with the product one pool off scores 0. The grade stays all-or-nothing; since row 1434 `helpers.fieldwise` reports each field beside it, but no field-wise grader exists.
7. **Reading late is punished.** A reader two or more turns after the pull can get the product wrong (the figure, at four seconds). Since row 1434 the question says when a change counts, so it is a stated rule rather than a trap.
8. **Turn cost.** The intended solver uses 10.4–15.2 turns on average and up to 38 (at 8 × 3); a 60-turn live episode is expensive. Pulling half the supplies at once would cut it to a logarithm, which the scripted solver does not show.
9. **The foil's failure rate is an artefact of id order** (wrong when the tributary's lever sorts first), so its 0.33–0.52 is a coin, not a measure of naivety.
10. **The probe gate never bites** (0 redraws in 360), so it has not been shown to reject a realistic bad draw — only the two hand-broken designs in the test.

Done on acceptance (row 1433): the world contract, the acceptance pair across sizes, the mechanism perturbation, the draft-fingerprint pin and the [curriculum map](ABIO%20Curriculum%20Map.md) row. Still open: a live arm.
