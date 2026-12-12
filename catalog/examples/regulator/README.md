# Regulator hunt — bench world 1

*A resting chain beside supplied pools, one of which regulates one conversion: the agent must find which, where and which way by pulling supplies — doing nothing reads nothing, and mass arriving is not a regulation.*

A fed chain of `chain_length` pools sits at its steady state beside `candidates` supplied pools. One supplied pool **regulates** one conversion of the chain (activates or inhibits it; pool, conversion and direction drawn per seed), one is a **tributary** whose mass drains into the chain, the rest are **inert**. Every id is an opaque per-seed permutation (`m01` …, `x01` …). The agent's levers are the supply rates alone; the question lists each supply's pool and current rate and asks for `{regulator, substrate, product, effect}`, graded all-or-nothing.

The proposal, its measured results and its open weaknesses are in [ABIO Bench World 1](../../../doc/Design/ABIO%20Bench%20World%201.md). Accepted 2026-12-11.

## The gates

The drafter (`helpers.regulator`) states the intended regime as two refusals, both on the episode's own clock:

| Gate | Refuses |
|---|---|
| `regulator_passive_gate` | a design whose untouched world, or its null twin (the regulation deleted), moves any pool by more than 1e-9 of its level over the episode — so a do-nothing agent's record is the same whatever the key is |
| `regulator_probe_gate` | a draw where one turn of a tripled supply does not move the chain both ways for the regulator (substrate the largest mover, product the largest on the other side, nothing upstream), up only for the tributary, and not at all for an inert pool; rejected draws are redrawn at child seeds (16, then a refusal) |

## The contract

`regulator_contract` (in `helpers.py`, listed in `alienbio.suite.contracts.EXAMPLE_CONTRACT_SPECS`) states the regime as a world contract: each supply held at three times its rate, the regulator moves the chain both ways from its substrate on and nothing before it, the tributary raises its join and everything after, an inert pool moves nothing, the untouched world holds every pool within 1e-9, and the question names no chain pool or conversion.

    bio verify regulator --seeds 25

## Agents

| Agent | Policy | Zero (base seed 31, 16 trials) |
|---|---|---|
| `probe_commit` | pull each supply for one turn, put it back, wait out a disturbed chain; commit the supply whose pull moves the chain both ways | 1.000 |
| `first_mover_commit` | commit the first supply whose pull moves the chain at all | 0.438 (wrong exactly when the tributary's lever sorts first) |
| `idle` | never acts | 0.000 |

## Run it

    bio suite run catalog/examples/regulator/regulator.yaml --dry
    bio suite run catalog/examples/regulator/regulator.yaml
    python catalog/examples/regulator/figure.py out.png    # the regime figure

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

`tests/expr/test_regulator_example.py`; the shortcut policies in `tests/suite/test_gameability.py`.
