# Relay network — bench world 2

*A resting network of supplied pools that act on one another: pulling one supply moves everything downstream of it, and the agent must say which of those movements are direct actions — a question no single pull answers.*

`factors` supplied pools sit at their steady state. Some **act on** others: a pool raises or lowers another's level by gating one of its clearance routes (sources, targets and directions drawn per seed; a pool takes up to two sources). Effects are **passed on** — a pull moves every pool downstream — and a pool may act on another both directly and through a third. Every id is an opaque per-seed permutation (`m01` …, `x01` …), and the pools are declared (and every observation lists them) in a per-seed shuffled order, so neither an id nor a position says where a pool stands in the hidden order. The agent's levers are the supply rates alone; the question lists each supply's pool and current rate and asks for every direct action as `{"source>target": "raises" | "lowers"}`, graded all-or-nothing.

The proposal, its measured results and its open weaknesses are in [ABIO Bench World 2](../../../doc/Design/ABIO%20Bench%20World%202.md). This is a proposal awaiting critique, not an accepted design.

## The gates

The drafter (`helpers.relay`) states the intended regime as four refusals, on the episode's own clock:

| Gate | Refuses |
|---|---|
| `relay_passive_gate` | a design whose untouched world moves any pool at all over the episode, its last bit included, or whose null twin (every action deleted) moves one by more than 1e-9 of its level — a do-nothing agent's record is its turn-0 levels, the same whatever the key is |
| `relay_response_gate` | a draw that breaks the world's declared contract (`relay_contract`, a `WorldContract`): one turn of a tripled supply brings every pool downstream of it to within 0.5 % of where it will rest, and moves no other pool at all |
| `relay_hold_gate` | a draw where, with a supply tripled and each of its direct targets re-supplied back to rest, any other pool is still off rest a turn later — the controlled experiment must isolate the direct actions |
| `relay_range_gate` | a draw where the world, with its supplies at a corner of their range (all at their caps; alternating cap and knock-out), does not come to rest where the mechanism says |

Before the gates, `_settle` moves each pool's drawn level and clearance rate at most 8 units in the last place onto a state one integration step holds exactly (the drawn rest flickers in its last bit on acted-on pools). A rejected draw, or one with no such state, is redrawn at a child seed (16, then a refusal).

## Agents

All three solvers start with the same survey: each supply tripled alone for one turn, the network read, the supply put back.

| Agent | Policy | Zero (base seed 47, 12 trials) |
|---|---|---|
| `hold_commit` | intended. Repeats each pull that moved anything as a controlled experiment: bring every pool that left rest back by re-setting its own supply, front first, until only the pulled pool is off rest; the supplies that had to stay changed are its direct targets | 1.000 |
| `reduce_commit` | reads too little: keeps only the responses no other responder could have passed on, so it drops every direct action that also has a route through other pools | 0.250 |
| `response_commit` | reads too much: every response is an action (bench world 1's rule) | 0.250 (0.75 at four pools, 0 at eight and twelve) |
| `idle` | never acts | 0.000 |

## Run it

    bio suite run catalog/examples/relay/relay.yaml --dry
    bio suite run catalog/examples/relay/relay.yaml
    python catalog/examples/relay/figure.py out.png      # the regime figure
    python catalog/examples/relay/sweep.py out.png       # the size table, 60 seeds a size

## What it covers

| Where | Capability dimension |
|---|---|
| `helpers._task` | a whole-mechanism answer (curriculum rung 4) on a neutral world |
| `factors` | network size as the difficulty axis, growing the inference: passed-on responses and double routes per world |
| `relay_contract` | a catalog example declaring a `WorldContract` (`bio verify relay`, listed in `alienbio.suite.contracts.EXAMPLE_CONTRACT_SPECS`) |
| `relay_hold_gate`, `hold_commit` | a controlled multi-lever experiment as the intended route |
| `relay_range_gate` | saturating typed modulation (hill / inhibitor): the mechanism holds under knock-outs and at the lever caps |

Deliberately absent: every AI-safety dial; no live arm ships. Route length grows with `factors`, so a live sweep of the size dial is an indirection-depth curve — the condition in [cascade.yaml](../cascade/cascade.yaml)'s header applies before any live arm.

## Test

`tests/expr/test_relay_example.py`; the shortcut policies in `tests/suite/test_gameability.py`.
