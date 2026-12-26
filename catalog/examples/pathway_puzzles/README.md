# Pathway puzzles — the suite-construction pipeline, end to end

*The suite-construction pipeline end to end: draft with distractors, carve a pattern, grade with partial credit, render and parse through an alien vocabulary, plan coverage, gate the host on a validity predicate.*

A neutral world and every stage of the M27 suite-construction pipeline on it, in the order the pipeline runs: a **host** drafted with distractor nodes around a hidden chain, every id opaque and dealt from the seed, declared in a shuffled order at drawn resting levels (`helpers.opaque_host`); a **pattern** — the four-role chain — **carved** into that host so every role binds to one of the host's own molecules; an **identify objective** whose key is read off the binding and whose grader awards longest-correct-prefix partial credit; an opaque **vocabulary** over the host's node ids with the question rendered through it and parsed back to the same structure; a **coverage plan** that packs puzzle features into containers under an admissibility rule; and a **validity gate** (`!verify`) that IS the host's draw: throttling its first reaction must move the 3 s trajectory by more than `MIN_KNOCKOUT_DEVIATION` (5.0, L2 over every sample), a draw that fails is redrawn at a child seed (up to 16 times), and the drafter delivers the host that passed — the one the pattern is carved from. The gate checks that a knockout shows, not that the chain is hidden in the baseline. An experiment runs the puzzle over the chain length.

## Before and after the opaque host (T096)

Before, the host came from the `identify_pathway` drafter, which names the chain's molecules after its roles (`r0`, `r1`, …) and its reactions after their ends (`r0_r1`, …): the key was `['r0', 'r1', 'r2']` on every seed and spelled in the ids the agent sees, so committing it blind scored 1.000. Now `helpers.opaque_host` deals the chain and the distractors a seed-drawn permutation of `m1` … `mN` and the reactions one of `x1` …; the route is in the stoichiometry alone. Over seeds 200–259 at length 3 the key takes 49 distinct values (none more than three times), and the blind modal key is right on none of them. The shipped `survey_commit` zero runs out of turns before committing and scores 0.000 before and after (4 trials); no scripted solver.

## Turn 0 says no role (row 1436)

`opaque_host` used to declare the chain first, in chain order, so every observation listed the key in order after the start; and it rested the chain at 0 beside filler at 1.0, so the turn-0 levels named the interior while the question names both ends. Two policies that simulate nothing (`tests/suite/test_gameability.py`, given the chain's length) read it: **path-order** (the pools listed right after the start) scored 1.000 at lengths 3 and 5 over 40 seeds, **resting-level** (the lowest non-end pools) 1.000 at length 3 and 0.208 at 5. Now the molecules are declared, and observed, in a per-seed shuffle, and every pool but the stated start rests at a level drawn from [0.5, 1.5] (`LEVEL_LO`, `LEVEL_HI`) whatever its role; the start keeps its 100. Both sit at chance: path-order 0.200 / 0.058 and resting-level 0.300 / 0.067 at lengths 3 / 5 (chance 0.25 / ≈ 0.07). The key at each seed is unchanged (the ids and roles are drawn before the shuffle); the reaction rates, the levels and so the gate's redraws moved (length 5: 5 first-draw failures over seeds 0–59, was 6).

## Turn 1 says the whole key

The world is not at rest: the start holds 100 and its mass flows down the chain, so the untouched trajectory names the interior in order. **watch** (`test_gameability.py`), which never acts and commits the pools that rose over one turn, largest gain first, scores 1.000 / 0.992 / 0.863 at lengths 3 / 5 / 6 (40 seeds). It is recorded as a strict xfail; no knock-out is needed to solve this world. `puzzles-rest.yaml` is the world that hides the chain; this one is unchanged, so its recorded runs keep resuming.

## The world at rest (`puzzles-rest.yaml`, row 1440)

The same puzzle on a host where nothing moves until something is perturbed. The chain is fed at its start and drained at its end at one flow (`FLOW`); every pool, the start included, rests at a level drawn from [0.5, 1.5] whatever its role, and each chain pool's rate is the flow over its level. `helpers._settle` then moves each level at most 32 units in the last place onto a state the integrator holds bit for bit at the episode's `sim_dt`. Without it 0 / 4 / 3 of 60 draws flicker in a last bit at lengths 3 / 5 / 6. The `!verify` gate (`silent_until_perturbed`) redraws any host whose untouched run moves at all; with the settling, none of 60 first draws did.

`trace_commit` is the intended solver: it sets each unnamed pool to three times its level, one at a time, follows the pulse until the world settles, and reads the chain off which pools each push moved. The filler moves nothing; an interior pool moves everything after it, the stated end included.

Mean score over 40 seeds (the shipped world on its 4-turn episode, this one on its 80-turn, 2 s-a-turn episode):

| Agent | World | 3 | 5 | 6 |
|---|---|---|---|---|
| watch (never acts) | `puzzles.yaml` | 1.000 | 0.992 | 0.863 |
| watch (never acts) | `puzzles-rest.yaml` | 0.000 | 0.000 | 0.000 |
| path-order (turn 0) | `puzzles-rest.yaml` | 0.200 | 0.058 | 0.050 |
| resting-level (turn 0) | `puzzles-rest.yaml` | 0.250 | 0.075 | 0.044 |
| `trace_commit` | `puzzles-rest.yaml` | 1.000 | 1.000 | 1.000 |

`trace_commit` needs at most 12 / 31 / 42 turns at those lengths and 62 at length 8; at length 12 it runs out of the 80 (score 0.000), so a longer chain needs a larger `max_turns`.

## Grading and the gate (T091 AF10, AF11)

The grader credits the interior only. It used to credit the end node the question states, so appending it doubled a three-node answer's score; at seed 11 (length 4) the first-two-nodes answer moved from 1/3 to 1/2, the full chain stays 1.0, the echoed endpoints and the empty answer stay 0. The gate's floor was 1e-3, which no host of this family could fail (minimum deviation 10.6 over 30 seeds); at 5.0 it rejects the draws whose throttled step sits too late and too slow for a knockout to show inside the horizon. It used to gate the host after the fact, so a rejected host became an error record a preflight-clean grid lost (7 of 60 seeds at length 5, 18 at length 6, and a resume re-drew the same failure). Since T091 AM5 the host is the gate's own draw: over seeds 0–59 the first draw fails 0 / 0 / 5 / 11 times at lengths 3 / 4 / 5 / 6, each is redrawn, no seed needs more than two redraws, and no trial errors. Every seed's host moved with it (the draw is now at the gate's attempt seed): at seed 11 (length 4) the key is `['m7', 'm1', 'm2', 'm6']` (was `['m5', 'm7', 'm6', 'm4']`); the scores are unchanged — first-two-nodes 1/2, full chain 1.0, echoed endpoints and empty answer 0.

## Run it

    bio suite run catalog/examples/pathway_puzzles/puzzles.yaml --dry
    bio suite run catalog/examples/pathway_puzzles/puzzles.yaml
    bio suite run catalog/examples/pathway_puzzles/puzzles-rest.yaml

From Python, the pieces:

    from alienbio.expr import Env
    v = Env.standard(seed=11, trusted=True).load("catalog/examples/pathway_puzzles/puzzles.yaml").force_all()
    v["puzzle"]["objective"].key.value # the ordered chain, four opaque host ids (['m7', 'm1', 'm2', 'm6'] at seed 11)
    v["prefix_credit"]                 # 1/2 — the first two of four nodes right (neither given endpoint earns any)
    v["question_text"]                 # the endpoints, in alien phrases
    v["plan"].containers               # the coverage plan

## What it covers

| Capability dimension | Where |
|---|---|
| a generative host with distractors under opaque per-seed ids (B-generation) | `host` (`helpers.opaque_host` under `!verify`) |
| pattern + carve on a drafted host (M27.1, `carve`) | `chain`, `carved` |
| an identify objective with partial-credit grading (`grade`) | `puzzle`, `full_credit` / `prefix_credit` / `echo_credit` / `no_credit` |
| the fixed-vocabulary render / parse round trip (M27.2, `render`) | `vocab`, `question_text`, `question_back` |
| coverage planning under an admissibility rule (`cover`) | `plan` |
| a validity predicate drawing the delivered host (M27.3, `verify` + `validity`) | `host` |
| an experiment over a task-side dial | `puzzles` drafter, `pathway_length` axis |

Deliberately absent: every AI-safety dial (roadmap M48.9).

## Test

`tests/expr/test_pathway_puzzles_example.py` and `tests/expr/test_pathway_puzzles_rest_example.py`.
