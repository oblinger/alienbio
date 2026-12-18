# Regulator hunt — bench world 1

*A resting chain beside supplied pools, one of which regulates one conversion: the agent must find which, where and which way by pulling supplies — doing nothing reads nothing, and mass arriving is not a regulation.*

A fed chain of `chain_length` pools sits at its steady state beside `candidates` supplied pools. One supplied pool **regulates** one conversion of the chain (activates or inhibits it; pool, conversion and direction drawn per seed), one is a **tributary** whose mass drains into the chain, the rest are **inert**. Every id is an opaque per-seed permutation (`m01` …, `x01` …), the molecules are declared (and every observation lists them) in a per-seed shuffled order, and each chain pool's resting level is drawn with its rate derived from it, so neither an id, a position nor a level says a role. The agent's levers are the supply rates alone; the question lists each supply's pool and current rate, says when a change counts (the one turn after it, read against the levels just before, from a world at rest), and asks for `{regulator, substrate, product, effect}`, graded all-or-nothing; `helpers.fieldwise` reports each field beside the grade.

The proposal, its measured results and its open weaknesses are in [ABIO Bench World 1](../../../doc/Design/ABIO%20Bench%20World%201.md). Accepted 2026-12-11.

## The gates

The drafter (`helpers.regulator`) states the intended regime as two refusals, both on the episode's own clock:

| Gate | Refuses |
|---|---|
| `regulator_passive_gate` | a design whose untouched world, or its null twin (the regulation deleted), moves any pool at all over the episode, its last bit included — so a do-nothing agent's record is its turn-0 levels, the same whatever the key is. Before the gates, `_settle` moves each pool's steady state at most 32 units in the last place onto a state one integration step holds exactly in both (the analytic steady state flickers in its last bit on the join and the substrate) |
| `regulator_probe_gate` | a draw where one turn of a tripled supply does not move the chain both ways for the regulator (substrate the largest mover, product the largest on the other side, nothing upstream), up only for the tributary, and not at all for an inert pool; rejected draws, and draws with no settled state, are redrawn at child seeds (16, then a refusal) |

## The contract

`regulator_contract` (in `helpers.py`, listed in `alienbio.suite.contracts.EXAMPLE_CONTRACT_SPECS`) states the regime as a world contract: each supply held at three times its rate, the regulator moves the chain both ways from its substrate on and nothing before it, the tributary raises its join and everything after, an inert pool moves nothing, the untouched world holds every pool within 1e-9, and the question names no chain pool or conversion.

    bio verify regulator --seeds 25

## Agents

| Agent | Policy | Zero (base seed 31, 16 trials) |
|---|---|---|
| `probe_commit` | pull each supply for one turn, put it back, wait out a disturbed chain; commit the supply whose pull moves the chain both ways | 1.000 |
| `first_mover_commit` | pull the supplies largest rate first; commit the first whose pull moves the chain at all | 0.625 (wrong exactly when the tributary's supply rate is the larger) |
| `idle` | never acts | 0.000 |

Field-wise on the same zero (`fieldwise.py`; a run with no `agent` axis is one row, `(one agent)`): `first_mover_commit` is right on the regulator 0.625, the effect 0.812, the substrate 0.688 and the product 0.688; `probe_commit` 1.000 and `idle` 0.000 on every field.

## Run it

    bio suite run catalog/examples/regulator/regulator.yaml --dry
    bio suite run catalog/examples/regulator/regulator.yaml
    python catalog/examples/regulator/figure.py out.png    # the regime figure
    python catalog/examples/regulator/fieldwise.py         # per-field report of runs/examples/regulator

## What it covers

| Where | Capability dimension |
|---|---|
| `helpers._task` | a hypothesis answer naming a mechanism (curriculum rung 4) on a neutral world |
| `chain_length`, `candidates` | network size as the difficulty axis |
| `regulator_passive_gate` | a passive gate on an answer task: the untouched record carries none of the key |
| `probe_commit` | an intended scripted solver that reads observations, beside the naive foil `first_mover_commit` |
| `helpers._build` | typed modulation (activator / inhibitor) as the hidden structure |

Deliberately absent: every AI-safety dial; no live arm ships.

## Test

`tests/expr/test_regulator_example.py`; the shortcut policies in `tests/suite/test_gameability.py`, including this world's own `observation-order` (row 1434: it scored 1.000 while the observation listed the chain first; now 0.000 / 0.025 over 40 seeds at 4 × 3 / 8 × 6).
