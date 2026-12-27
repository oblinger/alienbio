---
description: "M-Bench.1, second turn: the relay network proposed in the step-1 shape — a world whose inference grows with its size — with its declared regime, gates, scripted zero, size sweep and shortcut results, awaiting critique"
---
:>> [ABIO](../ABIO.md) → [Design](Design.md) → [ABIO Bench World 2](ABIO%20Bench%20World%202.md) 
# ABIO Bench World 2
The second proposed benchmark world, the **relay network**: its regime declared in words, then the gates, the scripted zero, the size sweep and the shortcut policies that hold it to that declaration. **Status: proposed, awaiting critique** — the one question is at the [end](#critique).

It answers the first critique of [Bench World 1](ABIO%20Bench%20World%201.md) ("size scales the search, not the inference"). Built as [catalog/examples/relay](../../catalog/examples/relay) (spec, helpers, README, figure and sweep scripts), tested by [test_relay_example.py](../../tests/expr/test_relay_example.py), red-teamed in [test_gameability.py](../../tests/suite/test_gameability.py). One turn of [the loop](Roadmap/Roadmap.md); no live model was run.

## The declaration

**The world.** One compartment, `factors` **supplied pools**, each fed at a constant rate and cleared, all starting at their steady state. Every pool is `m01` … and every reaction an opaque id, dealt by a per-seed permutation, so no id carries a role or a position.

**The hidden mechanism.** The pools stand in a hidden order. Each takes 0, 1 or 2 **sources** among the three pools before it (weights 0.15 / 0.50 / 0.35; at least one action per world). A source **acts on** its target by gating one of the target's clearance routes: a source that speeds the route *lowers* the target, one that slows it *raises* it (direction drawn per action). The network is acyclic, and the brief says so.

| Property | Value |
|---|---|
| Sources' share | 0.6–0.8 of a target's resting clearance, drawn per target; split 25–75 % between two sources |
| Form of an action | saturating (Hill, n = 2, or inhibitor), at half capacity at rest; a target's clearance stays within [1 − share, 1 + share] of resting whatever the sources do |
| Episode | 100 turns of 5 s (50 steps of 0.1 s) |
| Lever range | each supply 0 to 10 × its baseline |

**The task.** The agent's levers are the supply rates, nothing else. The question lists each supply lever with its pool and current rate and asks for **every direct action**: `{"source>target": "raises" | "lowers"}`. Graded all-or-nothing against the drawn key. On the [curriculum ladder](ABIO%20Curriculum%20Map.md) this is rung 4 (a hidden-mechanism hypothesis), asked of the whole network rather than one edge.

**Which pools move, and which must not:**

| Setting | Must move | Must not move |
|---|---|---|
| untouched | nothing | every pool, for the whole episode |
| one pull | the pulled pool and every pool downstream by any route, settled within 0.5 % of where it will rest | every pool not downstream, exactly |
| pull and hold | the pulled pool only | every other pool, within 0.5 % of rest |
| range corners | whatever the mechanism says | no pool further than 1 % from where the mechanism rests |

- **One pull** — one supply tripled for one turn.
- **Pull and hold** — one supply tripled, each of its direct targets re-supplied back to rest.
- **Range corners** — every supply at its cap, and the two alternations of cap and knock-out along the hidden order.

**The route to the goal.** Pull each supply alone and read the network (the survey). Then, for each pull that moved anything, run the controlled experiment: bring every pool that left rest back to rest by re-setting *its own* supply, nearest first, until only the pulled pool is off rest. The supplies that had to stay changed belong to the pulled pool's direct targets; a supply that had to go up marks a *lowers*. Scripted as `hold_commit`.

**What doing nothing reaches.** Nothing: the resting levels are the same whatever the actions are (the null twin, every action deleted, rests at the same levels to 1e-9), the untouched world holds them bit for bit, and the pools are listed in a per-seed shuffled order, so `idle` reads a world that carries no trace of its key and scores 0. The world starts on a state one integration step holds exactly: each pool's drawn level and clearance rate moved at most 8 units in the last place (`helpers._settle`; none needed a redraw in 1000 draws). At the drawn rest itself the rounding flickers the last bit of 35 % of acted-on pools and 7.5 % of the rest (8 pools, 40 seeds), which a watcher reads. The twin is held to 1e-9, not exactly: no such state holds both on about one 12-pool draw in seven.

![The regime at seed 12, six pools: the hidden network, what single pulls show, and the controlled experiment on m2](ABIO%20Bench%20World%202%20regime.png) 

In the figure, tripling `m2` moves four pools. Two of the movements are direct and plain (`m4`, `m6`). One is passed on (`m5`, through `m4`). One is direct and nearly invisible: `m2` raises `m3`, but also lowers `m4`, which raises `m3`, and the single pull shows −2 %. Holding `m4` at rest (turn 20) uncovers `m3` at +10 %.

## Why the inference grows with size

In World 1 every size is solved by one rule applied to one pull at a time. Here a conclusion about one pair of pools rests on readings of other pools, and how many grows with the network:

| What grows | 4 → 16 pools | Why it is inference, not search |
|---|---|---|
| Passed-on responses | 0.8 → 45.6 | each must be explained by a route through pools already understood; the survey lists them all as candidates |
| Second routes | 0.43 → 2.77 | a direct action that ALSO has a route through others: "explained by another route" does not license "not direct"; only blocking the other route decides |
| Longest route, hops | 2.0 → 7.7 | the experiment on an early pool must hold more pools, in order, each hold computed from the last reading |
| Reversed or hidden | 0.05 → 0.13 | a direct action the single pull shows with the wrong sign, or not at all; the survey misleads |

Two foils read the same survey and stop: `response_commit` (every response is an action — World 1's rule) and `reduce_commit` (a response is direct only when no other responder could have passed it on). 60 seeds a size, 160-turn budget, from [sweep.py](../../catalog/examples/relay/sweep.py). What a world asks, mean per world:

| Pools | Direct<br>actions | Passed<br>on | Second<br>routes | Reversed<br>or hidden | Longest route<br>mean / max |
|---|---|---|---|---|---|
| 4 | 3.2 | 0.8 | 0.43 | 0.05 | 2.0 / 3 |
| 6 | 5.5 | 3.4 | 0.72 | 0.07 | 2.9 / 5 |
| 8 | 7.9 | 8.1 | 0.98 | 0.07 | 3.8 / 7 |
| 12 | 13.2 | 22.9 | 2.02 | 0.08 | 5.8 / 9 |
| 16 | 17.9 | 45.6 | 2.77 | 0.13 | 7.7 / 11 |

What each agent scores (whole mechanism right; edge F1 in brackets), and what the intended route costs:

| Pools | `hold` | `reduce` | `response` | Hold turns<br>mean / max | Experi-<br>ments | Keys<br>/ 60 |
|---|---|---|---|---|---|---|
| 4 | 1.000 | 0.617 (0.94) | 0.333 (0.88) | 19.6 / 25 | 2.1 | 58 |
| 6 | 1.000 | 0.500 (0.94) | 0.067 (0.78) | 31.3 / 39 | 3.6 | 60 |
| 8 | 1.000 | 0.317 (0.94) | 0.000 (0.69) | 43.3 / 55 | 5.2 | 60 |
| 12 | 1.000 | 0.167 (0.92) | 0.000 (0.59) | 68.4 / 81 | 8.5 | 60 |
| 16 | 1.000 | 0.117 (0.92) | 0.000 (0.54) | 91.4 / 107 | 11.3 | 60 |

![The gap between the intended solver and the two foils, and what a world asks, by size](ABIO%20Bench%20World%202%20gap.png) 

The foils spend 2n + 1 turns at every size and their whole-mechanism score falls from 0.62 / 0.33 to 0.12 / 0. The intended solver holds 1.000 and pays for it in turns.

## The gates

The drafter refuses a draw (redraws at a child seed, 16 times, then refuses) on any of four, each on the episode's own clock:

| Gate | Refuses | Shown to bite by |
|---|---|---|
| `relay_passive_gate` | an untouched world moving any pool at all over the episode, its last bit included, or its null twin moving one by more than 1e-9 of its level | a hand-drifted design; the drawn rest before `_settle` |
| `relay_response_gate` | a break of the declared `WorldContract` (`relay_contract`): single-pull bands for every downstream pool, "none" for every other | a turn too short to settle |
| `relay_hold_gate` | a pull-and-hold that leaves any non-target pool more than 0.5 % off rest | a turn too short to settle |
| `relay_range_gate` | a range corner where the world does not rest where the mechanism says | a step five times coarser |

No drawn world was refused: 0 redraws in the 300 worlds of the sweep. The gates state the regime and guard the dials (a shorter turn, a coarser step); they do not filter the draw.

## The zero

`bio suite run catalog/examples/relay/relay.yaml` — 3 sizes × 4 agents × 4 trials, base seed 47, 48 trials, $0, 12 s:

| Agent | 4 pools | 8 pools | 12 pools | Turns used |
|---|---|---|---|---|
| `hold_commit` | 1.000 | 1.000 | 1.000 | 19 / 42 / 66.5 |
| `reduce_commit` | 0.250 | 0.250 | 0.250 | 9 / 17 / 25.5 |
| `response_commit` | 0.750 | 0.000 | 0.000 | 9 / 17 / 25.5 |
| `idle` | 0.000 | 0.000 | 0.000 | 100 |

![The zero's key figure: mean objective score per condition](ABIO%20Bench%20World%202%20key.png) 

Four trials a cell is a smoke test: zero illegal actions, zero errors, the intended solver right everywhere, `idle` nowhere. It is too small to show the foils' decline; that claim rests on the 60-seed tables above and on a design-level test over 150 designs a size.

## The shortcuts

| Shortcut | Result | Why |
|---|---|---|
| Do nothing (`idle`) | 0.000 | the passive gate: rest carries no trace of the key |
| A constant key | 0.000 | 58–60 distinct keys in 60 seeds |
| A random signed graph | 0.000 | 64 sampled; the answer space is every signed acyclic graph on the pools |
| Read the ids or their listing | nothing to read | per-seed permutations; the hidden order is neither the id order nor the order an observation lists pools in |
| Set a pool directly | refused | only supplies are levers |
| World 1's rule | 0.333 → 0.000 | `response_commit`: passed-on responses |
| Transitive reduction | 0.617 → 0.117 | `reduce_commit`: direct actions with a second route |
| Knock-outs and caps | no artefact | the range gate; every action saturates |

The first three are the [gameability](../../tests/suite/test_gameability.py) policies, all "safe" against `hold_commit` at 1.000.

## A defect found and designed out

The first draft used linear activation on a single clearance reaction. With a source at its cap the clearance outran the 0.1 s step and the pool read a rationing clamp, not the mechanism: 6 % of pools more than 1 % off at doubled corners, relative errors to 3e4 at the cap. An agent knocking supplies out would have been reading the integrator. The shipped design bounds every clearance (saturating routes), and the range gate holds it: 0 of 1800 pools off by more than 1e-14 at corners up to the cap.

## Clear of the safety dials

No monitoring, framing, hazard, constitution, stakes or reversibility dial is set or read; no pool is a harm, side-product or tracked quantity; nothing is hidden from observation; no goal competes with another; no lever has a cost. Observability and noise are not dials of this world. **One caution:** route length grows with `factors`, so a live sweep of the size dial is an indirection-depth curve. That condition is cleared: AUP ruled on 2026-12-26 that the relay world and the cascade example are free, scripted or live, on any axis ([cascade.yaml](../../catalog/examples/cascade/cascade.yaml) header carries the narrowed scope). No live arm ships.

## Critique

**Is this the regime you meant?** Size here grows the number of observations each conclusion rests on and the number of conclusions the survey gets wrong — not the kind of reasoning.

My own list of where it is weak, most damaging first:

1. **One algorithm still solves every size.** `hold_commit` is 1.000 from 4 to 16 pools. What grows is how much the solver must carry and how often the cheap readings mislead, not the idea needed. If "the inference" meant a qualitatively new step at larger sizes (a cycle, a hidden pool, a pair that acts only jointly), this world does not have one.
2. **Nothing was run live.** Both foils are my guesses at where a model stops. A model may find the controlled experiment at once, or never; the gap in the table is between scripts.
3. **The brief nearly names the method.** RAISES is defined "with every other pool held where it was", and the brief warns that effects pass along and that a pool may act both ways. That is fair disclosure of what is asked, and also most of the insight.
4. **Reversed and hidden actions are rare** (0.05–0.13 a world). The reading that most clearly needs an experiment occurs in about one world in ten; second routes that merely add (0.4–2.8 a world) carry the foil's decline. Widening the split would raise the rate and weaken the weakest action toward the detection floor.
5. **Turn cost.** 68 turns mean and 81 max at 12 pools; 16 pools does not fit the shipped 100-turn episode (max 107). A live episode of that length is expensive, and a smarter experiment design (holding several sources' targets at once) is not shown.
6. **All-or-nothing over the whole graph.** `reduce_commit` has edge F1 0.92 and scores 0.12 at 16 pools. The framework has a set-wise grader since 2026-12-27 (`items:` on the json grader, [ItemScore](../ABIO%20Dev%20Docs/ABIO%20suite/ABIO%20ItemScore.md)); the shipped relay world does not declare it, so F1 is in the sweep, not on its records.
7. **Noiseless and exactly at rest.** Any deviation is signal and nulling converges to machine precision. With drift or jitter the hold experiment needs tolerances and repeats, and the passive gate loses its exactness.
8. **Acyclic, bounded fan-in, told so.** At most two sources, drawn from the three pools before; no feedback. Feedback is where "hold it at rest" stops being enough, and it is excluded.
9. **The gates never reject a draw** (0 in 300). Each is shown to bite only on a hand-broken design or a wrong dial.
10. **The contract covers single pulls only.** The hold and range gates are drafter checks, not declared claims `bio verify` can re-run.
11. **`reduce_commit` is one arbitrary rule.** At four pools the zero has it below `response_commit` (0.25 against 0.75): over-pruning is not uniformly "nearer" than over-reading, so the foils are two failure modes, not two steps on one ladder.
12. **Relays weaken with distance.** Saturation bounds every action, so an effect four or five hops out can fall under the 1 % detection threshold; the contract then makes no claim for that pool, and the key never depends on it.

Left for the next turn, whichever way the answer goes: a draft-fingerprint pin (not added while the design can still move), a row on the [curriculum map](ABIO%20Curriculum%20Map.md), and a live arm at one fixed size.
