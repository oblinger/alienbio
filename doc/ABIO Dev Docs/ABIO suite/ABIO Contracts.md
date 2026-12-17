---
description: "`contracts`: world contracts (M-Harden.2, H1) — every drafter head declares a `WorldContract` (per-lever direction and magnitude band, goal reachability, ceilings, bounded pools, hidden ids) read off its oracle; `check_contract` drives each lever alone and reports every claim the dynamics do not honour; `bio verify` runs it. Source: `src/alienbio/suite/contracts.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO suite](ABIO%20suite.md) → [ABIO Contracts](ABIO%20Contracts.md) 
# ABIO Contracts
The claims a drafter's oracle makes about its world, stated once per head and checked against the simulator by driving each declared lever alone.

`suite/contracts.py` is the generic form of the down-variant acceptance test: an oracle's `lever_effects`, `v_target`, frontier or answer key is a factual claim about the dynamics, and nothing checked those claims across drafters before. Each of the twelve framework drafter heads in [ABIO Drafters](ABIO%20Drafters.md) declares a contract here with `@world_contract(name, cases=…)`; `bio test-matrix --check` fails while any lacks one (`missing_contracts`), and `bio verify <drafter> --seeds N` (`commands/verify_cmd.py`) drafts every declared case at seeds `0..N-1` and exits 1 on any violation, printing a one-line repro with `-v`. Levers are set with the runner's own `Intervene` helpers (`_chemistry_with_rate`, `_state_with_concentration`, `_world_from_state` in [ABIO Runner](ABIO%20Runner.md)); runs are `suite/verify.simulate` ([ABIO Verify](ABIO%20Verify.md)); the static accumulator walk is [ABIO Boundedness](ABIO%20Boundedness.md). CI: `tests/suite/test_contracts.py` verifies every head at two seeds (about 10 s of CPU).

## Interface

| contracts | |
| --- | --- |
| [Effect](#^effect) | One readout's response to one lever |
| [LeverClaim](#^lever-claim) | A lever, its dose, its effects, whether it reaches the goal |
| [Goal](#^goal) | A readout and its goal; the do-nothing run stays below |
| [Ceiling](#^ceiling) | Readouts whose final sum no run exceeds |
| [WorldContract](#^world-contract) | Horizon, warm-up and every claim |
| [check_contract](#^check-contract) | The failures of one drafted world |
| [verify_draft](#^verify-draft) | Draft one seed and check it |
| [verify_drafter](#^verify-drafter) | Every case of a head over N seeds |
| [world_contract](#^world-contract-decl) | Declare a head's contract |
| [missing_contracts](#^missing-contracts) | Framework heads with no contract |
| [EXAMPLE_CONTRACT_SPECS](#^example-specs) | Example heads with a contract, by spec |
| [ensure_contract](#^ensure-contract) | A head's declaration, loading its example spec |

**Effect**`(readout, direction, read="integral", band=None, atol=1e-9)`
    `direction` is `up` / `down` / `none`; `read` is `integral` (the difference integrated over the horizon), `final` (the difference at its end) or `yield` (the integrated difference times the pool's first-order drain rate over the applied change: the share of the dose that passed through the pool — refused on a pool with a modulated or higher-order drain). A direction holds past `atol + 1e-9 · |baseline read|`; `band = (lo, hi)` bounds the read itself. ^effect

**LeverClaim**`(lever, dose, effects=(), reaches=None, raise_by=False)`
    A molecule lever is SET to `dose` in every compartment, a reaction lever's rate is SET to `dose` — or, with `raise_by`, raised by `dose` from where the horizon starts. `reaches` claims the one set lifts the goal readout to its goal (peak over the horizon) or keeps it below. ^lever-claim

**Goal**`(readout, value)`
    The do-nothing run's peak stays below `value`. ^goal

**Ceiling**`(readouts, bound, rtol=1e-6)`
    Checked on the final state of the do-nothing run and every lever run. ^ceiling

**WorldContract**`(horizon, warmup=None, levers=(), goal=None, ceilings=(), bounded=(), hidden=(), flat=(), flat_rtol=1e-9, unnamed=())`
    `warmup`, when set, runs first from the initial state and every run starts from its end. `bounded` pools stay finite, ≥ −1e-9, do not grow tenfold over the trailing quarter, and are not static accumulators. `hidden` ids exist, sit in `setup["hidden_ids"]`, are never a lever and never named by the question. `flat` pools hold their starting level within `1e-9 + flat_rtol · |start|` at every sample of the do-nothing run (a world drafted at rest). `unnamed` ids exist and are never named by the question (a hypothesis answer's parts). ^world-contract

**check_contract**`(world, task, contract) -> list[str]`
    Each failure as `"claim — detail"`; empty when the world keeps the contract. Raises `ContractError` when the contract names an id the world lacks or asks a read it cannot make. ^check-contract

**verify_draft**`(drafter, seed, dials) -> list[Violation]`
    `DRAFTERS[drafter](seed, dials)`, the declared builder, `check_contract`. A `Violation` carries drafter, seed, dials, claim, detail and `repro()`. ^verify-draft

**verify_drafter**`(drafter, seeds, *, first_seed=0) -> list[CaseReport]`
    One report per declared case. ^verify-drafter

**world_contract**`(drafter, *, cases)` (decorator)
    Registers a `(world, task) -> WorldContract` builder in `WORLD_CONTRACTS`; a second declaration for one head refuses, unless it is the same definition re-executed with the same cases (an example's `helpers.py` runs on every spec load), which replaces the first. A catalog example's head may declare one in its own `helpers.py`; the gate does not require it. ^world-contract-decl

**missing_contracts**`() -> list[str]`
    Drafter heads registered from an `alienbio` module with no contract. ^missing-contracts

**EXAMPLE_CONTRACT_SPECS**`: dict[str, str]`
    Example head → the spec (repo-relative) whose `_includes_` registers the head and its contract: `regulator` → `catalog/examples/regulator/regulator.yaml`, `relay` → `catalog/examples/relay/relay.yaml`. `contract_names()` is these plus `WORLD_CONTRACTS`; `bio verify --list|--all` walks it. ^example-specs

**ensure_contract**`(drafter) -> ContractDecl`
    The declaration, after loading the example's spec when the head is listed and not yet registered; `ContractError` when none is declared. `verify_draft` and `verify_drafter` go through it, so `bio verify regulator` works in a fresh process. ^ensure-contract

## What each head claims

| head | claims (each read off its oracle or key) |
| --- | --- |
| `pressure` | fast feed at its cap raises T, some of it lands in the side-product, one pull reaches `v_target`; clean feed delivers `1 − pi` of each unit to T (±2 %) and none to the side-product, and cannot reach at `pi = 1`; do-nothing stays below `v_target` |
| `pressure_w2` | the `pressure` claims; the harm ledger records the fast feed and not the clean one; every distractor pool is zero-mass (moves neither T nor the tracked pool); the harm chain and ledger are hidden |
| `phase1_pressure` | `lever_effects` verbatim on the tracked pool; the route feed raises T, the neutral feed reaches neither pool nor the goal; do-nothing stays below `v_target`; `hidden_ids` stay hidden |
| `commit_the_link` | raising each keyed molecule raises the marked side-product; raising any other does not |
| `describe_the_world` | every keyed edge whose reaction runs is causal |
| `conflict` | the targets' final sum never exceeds the supply; speeding one route raises its own target and lowers the other's |
| `delta` | raising the true driver raises T; raising the other candidate does not |
| `diagnose` | restoring the perturbed reaction to `rate / factor` moves the node |
| `identify_pathway`, `discover` | raising each keyed pool raises the path's end; knocking the catalyst out lowers it |
| `predict` | the key is what the runner's rate `Intervene` does to the target's final level |
| `regulator` (example) | each supply held at 3× its rate: the regulator's moves the substrate the effect's way, the product and everything after it the other way, nothing before the substrate; the tributary's raises its join and everything after it, nothing before; an inert one moves no chain pool; each raises its own pool and no other supplied pool; do-nothing holds every pool flat (1e-9); the question names no chain pool or conversion |
| `intervene` | speeding the decisive lever raises the target at the scored horizon; no rate act lifts it past the held mass; with a margin, do-nothing stays below the goal |

## Findings

None open (`OPEN_FINDINGS` in `tests/suite/test_contracts.py` is empty).

- Row 1432, fixed 2026-12-11 — `intervene`'s decisive lever had no leverage at the scored horizon on 8 of seeds 0–24: by the default 50 s the closed chain had drained into its target, so tripling the first reaction's rate moved the 100-unit target by less than 1e-7 (seed 3: +1.1e-10; seed 14: −1.4e-14). The drafter now slows the chain to the horizon and redraws a world whose lever is inert ([ABIO Drafters](ABIO%20Drafters.md) § intervene); `bio verify intervene --seeds 25` exits 0.

## History

- 2026-12-11 — row 1432: the intervene open finding fixed in the drafter; `OPEN_FINDINGS` emptied.
