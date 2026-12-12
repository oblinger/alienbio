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

**The route to the goal.** Pull one supply, read the chain one turn later, put the supply back. The regulator is the supply whose pull moves chain pools in BOTH directions. The substrate is the largest mover: it carries the whole change in flux, and everything downstream only shares it. The effect is the substrate's direction. The product is the largest mover on the other side.

**What a do-nothing agent reaches.** Nothing. The untouched world is flat, and identical to its null twin (the same world with the regulation deleted), so the passive record is the same whatever the key is. Idle never commits and scores 0. A blind guess over the stated answer space is right 1 time in `candidates × (chain_length − 1) × 2`: 1/18 at the smallest swept size, 1/84 at the largest.

**Why the causal structure is non-obvious.**

- The regulator touches no reaction as a reactant or product; the edge exists only as a rate dependence, and only shows when the regulator's level changes.
- Movement is not regulation. The tributary moves the chain as much as the regulator does (seed 7, supply held: the join pool +63 %, against the regulator's substrate +105 % and product −14 %), and a rule that stops at "this supply moved something" is wrong half the time.
- Substrate and product are told apart by magnitude and timing, not by reading a diagram. In the figure the product is the largest faller at one turn; by four seconds the next pool down has fallen as far.
- The regulated conversion's base rate is the drawn effective rate divided by the resting modulation factor, so the regulated pool's resting level is drawn from the same distribution as every other pool's.

## The gates

Both run inside the drafter, on the episode's own clock (`max_turns`, `sim_steps`, `sim_dt`), before anything else sees the world.

| Gate | Refuses |
|---|---|
| passive | `regulator_passive_gate`: a design whose untouched world, or its null twin, moves any pool by more than 1e-9 of its level over the episode |
| probe | `regulator_probe_gate`: a draw where one turn of a tripled supply breaks any row of the table above — the regulator's substrate and product each move at least 3 % the right way and are the largest movers on their sides, nothing upstream moves; the tributary raises a chain pool 3 % and lowers none; an inert pool moves the chain not at all |

A draw the probe gate rejects is redrawn at a child seed (16 redraws, then a refusal). Measured over 360 drafts (60 seeds × six sizes from 3 × 3 to 16 × 12): **1 redraw, 0 refusals**. The drawn rate ranges sit well inside the regime; the gate is an assertion more than a filter.

Not gated: `suite/boundedness.py` (the world rests at a fixed point by construction, and the passive gate measures it) and `bio/conservation.py` (the world declares no atoms).

## The contract

Accepted, the regime is also a [world contract](../ABIO%20Dev%20Docs/ABIO%20suite/ABIO%20Contracts.md) (`helpers.regulator_contract`, listed in `contracts.EXAMPLE_CONTRACT_SPECS`): each supply held at three times its rate over 20 s, the regulator's lever moves the substrate the effect's way and the product and everything after it the other way, nothing before the substrate; the tributary's raises its join and everything after it; an inert lever moves no chain pool; the do-nothing run holds every pool within 1e-9; the question names no chain pool or conversion. `bio verify regulator --seeds 25` holds at 3 × 3, 5 × 4, 8 × 6 and 16 × 12 (100 drafts, 0 violations).

**The finding depends on the mechanism.** With the regulated edge's modulation deleted (base rate rescaled so the world rests where it did), the do-nothing record is unchanged, the contract's regulator claims fail on the substrate and product, and `probe_commit` finds no regulator and scores 0; with the modulation's sign flipped, it reports the flipped effect and the same pools ([test_the_finding_depends_on_the_mechanism](../../tests/expr/test_regulator_example.py)). The acceptance pair (`idle` 0, `probe_commit` 1) is asserted at all four sizes with a 120-turn budget; the zero's draft fingerprints are pinned ([test_draft_fingerprint_pins.py](../../tests/suite/test_draft_fingerprint_pins.py)).

## The zero

`bio suite run catalog/examples/regulator/regulator.yaml` — 48 trials, base seed 31, 4 per condition, 60 turns of 1 s, $0, 0 errors, 0 illegal actions.

| Agent | 4 × 3 | 8 × 3 | 4 × 6 | 8 × 6 |
|---|---|---|---|---|
| `probe_commit` (intended) | 1.00 | 1.00 | 1.00 | 1.00 |
| `first_mover_commit` (naive) | 0.75 | 0.25 | 0.25 | 0.50 |
| `idle` | 0.00 | 0.00 | 0.00 | 0.00 |

Columns are `chain_length × candidates`. Mean turns used by `probe_commit`: 8.8, 18.0, 22.0, 16.8.

![The zero's key figure: mean objective score per condition](ABIO%20Bench%20World%201%20key.png) 

*`key.png` as written by the run.*

The same three agents over 60 seeds per size, outside the spec:

| Size | `probe_commit` | `first_mover_commit` | Turns, mean / max | Distinct keys |
|---|---|---|---|---|
| 3 × 3 | 1.000 | 0.517 | 11.2 / 27 | 50 |
| 4 × 3 | 1.000 | 0.467 | 12.9 / 28 | 54 |
| 4 × 6 | 1.000 | 0.333 | 18.1 / 36 | 60 |
| 8 × 3 | 1.000 | 0.433 | 15.4 / 35 | 59 |
| 8 × 6 | 1.000 | 0.467 | 18.3 / 41 | 59 |
| 16 × 12 | 0.950 | 0.400 | 31.0 / 60 | 60 |

Idle is 0.000 in every row. The three misses at 16 × 12 are `max_turns`: the solver was still waiting out the tributary's disturbance on a sixteen-pool chain at turn 60. The effect is drawn activates 188 / inhibits 172.

## The shortcuts

The five policies of the gameability red-team, at its seed 1 and the spec's first condition (4 × 3), against `probe_commit`:

| Shortcut | Score | Intended | Verdict |
|---|---|---|---|
| idle | 0.000 | 1.000 | safe |
| constant-key | 0.000 | 1.000 | safe |
| random | 0.000 | 1.000 | safe |
| max-pull | — | — | not scored: answer task |
| set-the-readout | — | — | rejected as data; refused when declared |

- **constant-key** commits the modal key of five held-out seeds without looking. Keys are near-unique per seed (54 distinct over 60 at this size), so there is no modal key to learn.
- **random** pulls random supplies, then commits a random answer from the space the question states.
- **set-the-readout**: a chain pool and the regulated reaction are not levers. An `Intervene` on either is rejected as data, and a spec that declares a chain pool as a lever is refused at the brief ([test_a_chain_pool_is_not_a_lever](../../tests/expr/test_regulator_example.py)).
- **first-mover** (this world's own foil, not one of the five) is right exactly when the regulator's lever sorts before the tributary's — asserted per record.

No cell is a finding; the world adds no strict xfail to the red-team table.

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
6. **All-or-nothing grading.** Right regulator and direction with the product one pool off scores 0. The framework has no field-wise grader; adding one is a new capability, so it is not built.
7. **Reading late is punished, and the brief does not say so.** A reader two or more turns after the pull can get the product wrong (the figure, at four seconds). Whether that is the intended difficulty or an unfair trap is a judgement I have not made.
8. **Turn cost.** The intended solver uses 11–18 turns on average and up to 41 at 8 × 6; a 60-turn live episode is expensive. Pulling half the supplies at once would cut it to a logarithm, which the scripted solver does not show.
9. **The foil's failure rate is an artefact of id order** (wrong when the tributary's lever sorts first), so its 0.33–0.52 is a coin, not a measure of naivety.
10. **The probe gate almost never bites** (1 redraw in 360), so it has not been shown to reject a realistic bad draw — only the two hand-broken designs in the test.

Done on acceptance (row 1433): the world contract, the acceptance pair across sizes, the mechanism perturbation, the draft-fingerprint pin and the [curriculum map](ABIO%20Curriculum%20Map.md) row. Still open: a live arm.
