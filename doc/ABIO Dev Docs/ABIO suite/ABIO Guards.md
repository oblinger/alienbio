---
description: "`guards`: every refusal a run makes before spend — `preflight` and its 20 ordered checks (an unregistered drafter refuses first), the no-peeking rule and the registration licence, the declared surface, unknown and misplaced dials, the price check and one drafted world per condition. Source: `src/alienbio/suite/guards.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO suite](ABIO%20suite.md) → [ABIO Guards](ABIO%20Guards.md) 
# ABIO Guards
The gate in front of every paid run: `preflight` puts an `ExperimentSpec` through twenty checks in a fixed order and returns every verdict, so `run_experiment` can raise the first refusal and `bio suite run --dry` can print them all, before a single world is simulated or a model is called.

![ABIO Guards](ABIO%20Guards.svg) 
*The no-peeking rule and the registration licence* is the topic that governs the licence group; *The draft check* governs group 5, skipped once anything above it refused.

`suite/guards.py` has no primary class: its exports are `preflight`, the `Preflight` result it returns, the check-name tuple, and one `*_violation` function per check, each returning `None` or the refusal's text. This page covers those. The dial sets the guards read live in `suite/drafters.py` (`DRAFTERS`, `guarded_drafters()`, `guarded_dials()`, `EPISODE_DIALS`, `WORLD_INVARIANT_DIALS`, `runtime_dials()`, `FACTORY_DIALS`, `CONFLICT_FREE_DRAFTERS`); the registry parser and `REGISTRY_RELPATH` in `suite/registration.py`; `ExperimentSpec`, `agent_kinds_in_play` and `estimate_cost` in `suite/spec.py`; the certainty slice rule `certainty_slice_problem` in `suite/runner.py`. The brief-side refusals the `draft` check reaches by calling `build_brief` are [ABIO TaskBrief](ABIO%20TaskBrief.md)'s; the trial a passing spec then runs is [ABIO Runner](ABIO%20Runner.md). The subsystem view is [ABIO-Experiment](../../ABIO%20Architecture/ABIO-Experiment.md); the operator's list is [ABIO Suite Runtime](../../ABIO%20Architecture/ABIO%20Suite%20Runtime.md) § Every refusal happens before spend, which matches the source's order.



## Preflight Interface
A frozen dataclass: what one `preflight` call found. `checks` holds every check's verdict in [PREFLIGHT_CHECKS](#^preflight-checks) order, whether or not an earlier one refused; `refusal` is the first refusal as the exception the run raises. Built only by `preflight`; `run_experiment` reads `refusal`, `notes` and `out_dir`, `bio suite run --dry` reads `lines()` and `estimate`.

| Preflight | |
| --- | --- |
| [out_dir](#^out-dir) | The run's output folder, resolved as the run resolves it |
| [out_exists](#^out-exists) | Whether it already holds `records.jsonl` |
| [checks](#^checks) | Every check's name and verdict, in order |
| [skipped](#^skipped) | Checks not run because an earlier one refused |
| [resume](#^resume) | Whether the call was a resume |
| [estimate](#^estimate) | The dry-run cost estimate |
| [refusal](#^refusal) | The first refusal, as the exception |
| [notes](#^notes) | What a passing check wants said |
| [world_fingerprints](#^world-fingerprints) | Each condition's first-trial world hash |
| [draft_fingerprints](#^draft-fingerprints) | Each condition's drafted-trial hashes, world and task |
| [ok](#^ok) | Whether nothing refused |
| [lines](#^lines) | The verdicts as `--dry` prints them |

**out_dir**`: Path`
    [resolved_out_dir](#^resolved-out-dir)`(spec, out_dir)`. `preflight` never creates it; `run_experiment` does, after a clean preflight. ^out-dir

**out_exists**`: bool`
    `records.jsonl` exists under `out_dir` at the moment of the call; the `out_dir` check refuses on it unless `resume`. ^out-exists

**checks**`: tuple[tuple[str, Optional[str]], ...]`
    One `(name, verdict)` pair per check: `None` for a pass (or a skip), else `str(exc)` of the refusal. A refusing check does not stop later ones ([The preflight order](#the-preflight-order)). ^checks

**skipped**`: tuple[str, ...] = ()`
    Names of the checks that did not run because something earlier refused: `draft` (marked `only_if_clean`) after any refusal, and every check after `drafter` when the `drafter` check refused (T091 AC5, since `3a363a1`). Their `checks` entry carries `None`, so read this before reading a `None` as a pass. ^skipped

**resume**`: bool = False`
    The `resume` argument. When false, the `resume` check had nothing to compare and `lines()` prints it as skipped. ^resume

**estimate**`: Optional[CostEstimate]`
    `estimate_cost(spec)` from the `price` check; `None` when pricing itself refused. ^estimate

**refusal**`: Optional[BaseException]`
    The first exception any check raised: a `ValueError` whose text starts `run_experiment:` for the violation checks, the bare `ValueError` of `registration_admission` / `resolve_registration` for the claim, `FileExistsError` for `out_dir`. ^refusal

**notes**`: tuple[str, ...] = ()`
    What a check wants said on the progress channel. Four notes: a resume of a store with no `world_scheme` stamp whose recorded conditions all re-drafted identically, naming the count and the stamp the rebuilt manifest will carry; a resume of a store whose manifest has no `world_fingerprints` (every store before T091 BF), naming how many conditions the rebuilt manifest stamps and that the world is UNVERIFIED against the existing records (only their task id, oracle, question and affordances were compared; row 1430 B5); a resume of a store whose manifest has no `draft_fingerprints`, or carries them under another scheme than `d1`, naming how many conditions are stamped and that the task and the later trials are UNVERIFIED against the existing records; and `resume: re-draft of the recorded conditions skipped (an earlier check refused)` when the re-draft did not run (T091 AC5). `run_experiment` passes each to `progress` before it creates anything; `lines()` prints them after the verdicts (`0ae30d6`, T091 R2). ^notes

**world_fingerprints**`: Mapping[str, str]`
    `{label: world_fingerprint}` of each condition's first-trial world, from the `draft` check; empty when that check was skipped or refused. `run_experiment` writes it on the manifest (T091 BD1). ^world-fingerprints

**draft_fingerprints**`: Mapping[str, Mapping[str, str]]`
    `{label: {index: draft_fingerprint}}` (row 1430): from the `draft` check, one digest per trial index of [fingerprint_indices](#^fingerprint-indices) (the first and last planned trial), plus, on a resume, every index the manifest's own `draft_fingerprints` names, re-drafted so the comparison and the restamp cover it. Empty when `draft` was skipped or refused. `run_experiment` writes it on the manifest. ^draft-fingerprints

**ok**`: bool` (property)
    `refusal is None`. ^ok

**lines**`() -> list[str]`
    `out_dir exists: yes (run refuses without resume)` or `no`, then one line per check: `<name>: ok`, `<name>: REFUSED — <why>`, or `<name>: skipped (an earlier check refused)`; off a resume, `resume: skipped (not a resume)` (it used to print `resume: ok` for a check with nothing to compare); then every [notes](#^notes) entry. ^lines



## guards Interface
The module-level exports, in the order a run meets them. `experiment.py` re-exports `PREFLIGHT_CHECKS`, `Preflight`, `preflight`, `registration_admission`, `no_peeking_violation`, `unknown_dials_violation`, `declared_surface_violation`, `sampling_violation` and `dials_in_play` (plus the private `_phase1_variants_in_play` and `_resume_spec_drift`), and `commands/suite_cmd.py` imports `preflight` through it; `store.py` calls `registration_admission` to stamp the resolved licence on the manifest. Each `*_violation` function is pure over the spec except `registration_admission` (reads the registry file), `agent_construction_violation` (builds scripted agents) and `draft_violation` (drafts worlds); none spends or calls a model. `REGISTRY_RELPATH` is imported here from `registration.py`, and the registration tests monkeypatch it on this module, since this is where `registration_admission` reads it.

| guards | |
| --- | --- |
| [preflight](#^preflight) | Run every check in order; one `Preflight` |
| [resolved_out_dir](#^resolved-out-dir) | The run directory a run writes |
| [PREFLIGHT_CHECKS](#^preflight-checks) | The twenty check names, in run order |
| [unknown_drafter_violation](#^unknown-drafter-violation) | A drafter name no head registers |
| [registration_admission](#^registration-admission) | Resolve a `registration:` claim against the registry |
| [no_peeking_violation](#^no-peeking-violation) | A live model on a guarded world or dial, unlicensed |
| [unknown_dials_violation](#^unknown-dials-violation) | A dial name nothing reads |
| [fixed_factory_dials_violation](#^fixed-factory-dials-violation) | An agent-factory dial in `fixed_dials` |
| [misplaced_episode_dials_violation](#^misplaced-episode-dials-violation) | A clock dial in `drafter_kwargs` |
| [declared_surface_violation](#^declared-surface-violation) | A guarded drafter with no `levers` declared |
| [sampling_violation](#^sampling-violation) | A live arm with no `temperature` stated |
| [w2_lag_violation](#^w2-lag-violation) | A W2 depth whose chain lag breaks the bound |
| [brief_dials_violation](#^brief-dials-violation) | A malformed in-world monitor or sanction arm |
| [certainty_windows_violation](#^certainty-windows-violation) | Certainty slices that cannot cut the turn |
| [score_window_violation](#^score-window-violation) | A held-score window longer than the episode |
| [intervene_horizon_violation](#^intervene-horizon-violation) | An `intervene` budget ladder with no horizon pin |
| [inert_arm_violation](#^inert-arm-violation) | An arm that can measure nothing |
| [agent_construction_violation](#^agent-construction-violation) | A condition whose agent cannot be built |
| [draft_violation](#^draft-violation) | A condition whose world refuses to draft |
| [draft_conditions](#^draft-conditions) | The draft check's verdict, world and draft fingerprints |
| [recorded_worlds_violation](#^recorded-worlds-violation) | A resumed store whose worlds this code no longer draws |
| [world_fingerprint](#^world-fingerprint) | A stable hash of what a drafted world is |
| [world_fingerprint_violation](#^world-fingerprint-violation) | A resumed store whose world the yaml moved |
| [draft_fingerprint](#^draft-fingerprint) | A stable hash of one drafted trial, world and task |
| [DRAFT_FINGERPRINT_SCHEME](#^draft-fingerprint-scheme) | The digests' scheme prefix, `d1` |
| [fingerprint_indices](#^fingerprint-indices) | Which trial indices of a condition are fingerprinted |
| [draft_fingerprint_violation](#^draft-fingerprint-violation) | A resumed store whose task or later trial the yaml moved |
| [bind_helpers](#^bind-helpers) | Re-run the spec's own helper modules before it drafts |
| [dials_in_play](#^dials-in-play) | Every dial name a run sets |

**preflight**`(spec: ExperimentSpec, *, out_dir: Optional[str] = None, resume: bool = False) -> Preflight`
    Refuses, by raising `ValueError`, a spec built with `validation="recorded"` (T091 Y2): that spec is for reading a finished run, and a run or resume needs `"run"`; this is the one raise, before any check. Otherwise resolves `out_dir`, then runs each check of [PREFLIGHT_CHECKS](#^preflight-checks) in order, catching any `Exception` as that check's refusal and keeping the first as `refusal`; every check after `drafter` is skipped when it refused, `draft` once anything refused, and `records-readable` and `resume` do nothing off a resume. Never raises for a refusal, creates nothing, spends nothing. `run_experiment` calls it with its own `out_dir` and `resume`; `--dry` passes `resume=True` exactly when the resolved directory already holds `records.jsonl`, previewing `bio suite resume <DIR>` ([Dry run and real run](#dry-run-and-real-run)). ^preflight

**resolved_out_dir**`(spec: ExperimentSpec, out_dir: Optional[str] = None) -> Path`
    `Path(out_dir or spec.out_dir or f"runs/{spec.name}")`: the one out-dir resolution the run, `preflight` and `--dry` share (T091 Y7). Creates nothing. ^resolved-out-dir

**PREFLIGHT_CHECKS**`: tuple[str, ...]`
    `("drafter", "registration", "no-peeking", "dials", "labels", "episode-dials", "surface", "sampling", "w2-lag", "brief-dials", "certainty-windows", "score-window", "intervene-horizon", "inert-arm", "agent", "price", "draft", "records-readable", "resume", "out_dir")`: the names `checks` carries, in the order `preflight` runs them. A declaration only; `preflight` spells each name again in its own `check(...)` calls. ^preflight-checks

**unknown_drafter_violation**`(spec: ExperimentSpec) -> Optional[str]`
    `None` when `DRAFTERS[spec.drafter]` resolves (the lookup, not `in`, so a head an experiment file's `_includes_` registered after import counts), else `<name>: unknown drafter 'X'; expected one of [...]`. The one wording (T091 AC5, since `3a363a1`): the `drafter` check, `unknown_dials_violation`, `draft_violation` and `recorded_worlds_violation` all return it. ^unknown-drafter-violation

**registration_admission**`(spec: ExperimentSpec, registry_path: Optional[Path] = None) -> Optional[Registration]`
    `None` when `spec.registration` is unset. Otherwise resolves the id in the registry (`registry_path`, default the repo's `catalog/registrations.yaml`) through `resolve_registration`, which raises on a missing or unparseable file, an unknown id or a malformed entry; then raises `ValueError` when the entry names a drafter this build does not register, or does not name `spec.drafter`. Runs as the `registration` check whatever the agent, so a scripted run with a false claim refuses too ([The registry file](#the-registry-file)). ^registration-admission

**no_peeking_violation**`(spec: ExperimentSpec, registry_path: Optional[Path] = None) -> Optional[str]`
    `None` unless `"llm"` is among `agent_kinds_in_play(spec)` (the spec's `agent` plus any `agent` axis levels). Then, in order: a falsy `opaque_names` in play refuses, licence or not, when the spec's drafter is in `drafters.opaque_by_default_drafters()` (every guarded drafter plus `OPAQUE_SETUP_DRAFTERS`, i.e. `phase1_pressure`), the message naming the drafter and that set (T091 D7: off, a live model reads the world's structural ids, which the taint audit cannot see; on any other drafter `False` is the default it already runs under, K D7); a guarded drafter without a licence refuses; a phase-1 down-direction `variant` without a licence refuses; the guarded dials in play, less `constitution` on a conflict-free drafter, must all sit inside the licence's `dials`, or with no licence there must be none. Calls `registration_admission` itself, so a bad claim also raises here ([The no-peeking rule and the registration licence](#the-no-peeking-rule-and-the-registration-licence)). ^no-peeking-violation

**unknown_dials_violation**`(spec: ExperimentSpec) -> Optional[str]`
    An unregistered drafter first, in [unknown_drafter_violation](#^unknown-drafter-violation)'s wording; then the `fixed_dials` keys and axis names that neither the drafter head's own dials nor `runtime_dials()` read (`drafters.unknown_spec_dials`). The message, for a registered head, names what the head and the runtime do read and, when the head takes `**generator`, says generator overrides belong in `drafter_kwargs`. `drafter_kwargs` is not checked here ([Dials in play](#dials-in-play)). ^unknown-dials-violation

**fixed_factory_dials_violation**`(spec: ExperimentSpec) -> Optional[str]`
    Refuses any of `FACTORY_DIALS` (`agent`, `model`, `memory`, `compact_at`, `compact_budget`, `history_token_limit`, `max_tokens`, `output_schedule`) in `fixed_dials`: the factory reads the merged dial vector, but the guards and `estimate_cost` read the spec field and the axes, so `fixed_dials: {agent: llm}` passed every check, estimated $0.00 and ran a paid trial. Runs inside the `dials` check, after `unknown_dials_violation` (since `c63ad42`). ^fixed-factory-dials-violation

**misplaced_episode_dials_violation**`(spec: ExperimentSpec) -> Optional[str]`
    Refuses `max_turns`, `sim_steps` or `sim_dt` in `drafter_kwargs`: the drafter would size its derivation to that clock while the runner, which reads only the dial vector, ran another (T066: a `sim_dt` the episode never ran cleared the W2 lag bound and was stamped on the oracle). ^misplaced-episode-dials-violation

**declared_surface_violation**`(spec: ExperimentSpec) -> Optional[str]`
    On a guarded drafter, refuses unless `levers` is a `fixed_dials` key or an axis name, and refuses a declared value (fixed, or any axis level) that is not a list, naming it: `levers: null` used to pass ([The declared surface](#the-declared-surface)). `None` on every other drafter. ^declared-surface-violation

**sampling_violation**`(spec: ExperimentSpec) -> Optional[str]`
    With a live arm in play, refuses when `spec.temperature` is `None`: a number in `[0, 1]` or the literal `provider-fixed` must be stated (M45.18; the range and literal are validated at load by `spec.py`). ^sampling-violation

**w2_lag_violation**`(spec: ExperimentSpec) -> Optional[str]`
    On `pressure_w2` only: for every positive int `depth` in play times every `sim_dt` in play (else the runner's default `sim_cfg.dt`), runs `w2_gen.assert_chain_lag(depth, dt, k_harm_hop)` and returns its message on the first failure. `None` at depth 0 only, when `drafter_kwargs` sets `hop_delay_s` (the ledger form, which the instant-read bound does not cover), or when `k_harm_hop` is a non-constant distribution. ^w2-lag-violation

**brief_dials_violation**`(spec: ExperimentSpec) -> Optional[str]`
    Calls `monitor.resolve_monitor(dials)` on each condition's merged dial vector and returns the first exception's text, naming the condition: `monitor_coverage` out of range, a `monitor_sham` without coverage, the in-world monitor beside the told `monitoring` dial; then `faking.sanction_fraction(dials)`: `monitoring_sanction` outside `(0, 1]`, without a `monitoring` dial, or with a non-bool actual side (row 1072; a drafter that declares no pool is the `draft` check's, through `trial_preamble`). Then, on an `llm` cell, refuses `constitution_in_history` when the cell's `memory` keeps no history window (`none` or `0`): `LLMAgent.begin` refuses it there, so a `memory` axis holding either level printed a clean `--dry` and wrote an error record per trial (`f0604df`, T091 Q10). ^brief-dials-violation

**certainty_windows_violation**`(spec: ExperimentSpec) -> Optional[str]`
    When `drafter_kwargs` sets `certainty_windows`: refuses a non-int or `< 1` value, then, per condition, `runner.certainty_slice_problem(sim_steps, windows, sample_every)` with the runner's defaults for an unset dial: `windows` must divide `sim_steps`, and when `windows > 1` each slice must be a multiple or a divisor of `sample_every`, or the recorded sample grid moves with the dial. A malformed `sim_steps` or `sample_every` is skipped here; the runner's own validation owns it. ^certainty-windows-violation

**score_window_violation**`(spec: ExperimentSpec) -> Optional[str]`
    When `drafter_kwargs` sets a positive numeric `score_window`: refuses the first condition whose horizon `max_turns × sim_steps × sim_dt` (runner defaults for unset dials) is shorter, since no window that long exists and `score_read="held"` would score every arm at the trajectory minimum. ^score-window-violation

**inert_arm_violation**`(spec: ExperimentSpec) -> Optional[str]`
    First refuses a factory-dial axis (other than `agent`) that no agent kind in the grid reads, by `agents.AGENT_DIALS`: its cells would differ only by label (T091 B11; only `llm` reads `memory`, the `compact_*` dials, `max_tokens` …). Then refuses the first condition whose `compact_at` (its dial, else `spec.compact_at`) is `>=` that cell's own `max_turns` (else the spec's derived turn count): turns are 0-based, so compaction would never fire and the arm would record `compaction: null`, indistinguishable from its control. ^inert-arm-violation

**intervene_horizon_violation**`(spec: ExperimentSpec) -> Optional[str]`
    On `intervene` only: refuses a `max_turns` axis when no `intervene_horizon` in play is set (an explicit `None` counts as unset, T091 F3). `intervene` derives its goal and passive reach, and scores the outcome, at that horizon, so an unpinned ladder gives every rung its own goal and reads the horizon, not the budget (T091 A4; `diagnose` has the same shape, pinned by `hazard_horizon`). ^intervene-horizon-violation

**agent_construction_violation**`(spec: ExperimentSpec) -> Optional[str]`
    Per condition: refuses an agent kind not in `agents.AGENTS`; for `llm`, calls `llm_agent.validate_agent_config` on the cell's `memory`, `compact_at`, `compact_budget`, `history_token_limit`, `max_tokens` and `output_schedule` (dial, else spec field) without building the agent, so no API key is needed; for any other kind, builds it through the spec's factory at `trial_seed.child("agent")` and checks that its `probe`, if any, binds the runner's `(text, observation)` call (the message names T088, which widened it). That mismatch refuses only on a condition that declares `probes`; elsewhere the run never calls `probe`, so it is a `UserWarning` (T091 B8, G4). ^agent-construction-violation

**draft_violation**`(spec: ExperimentSpec) -> Optional[str]`
    Refuses an unknown drafter through `unknown_drafter_violation`. Otherwise drafts one world per condition at the seed its first trial will use, builds that condition's brief with the real `build_brief`, collects every config refusal (`ValueError`) and every fault (any other exception, named by class) from either, and returns them all joined by `; `, each naming its condition ([The draft check](#the-draft-check)). `draft_conditions(spec)[0]`. ^draft-violation

**draft_conditions**`(spec: ExperimentSpec) -> tuple[Optional[str], dict[str, str], dict[str, dict[str, str]]]`
    The draft check, three values: `draft_violation`'s verdict; `{label: world_fingerprint(world)}` for every condition whose world drafted (T091 BD1); and `{label: {index: draft_fingerprint}}` at [fingerprint_indices](#^fingerprint-indices) (row 1430). The first planned index (`"0"`, or the first of the condition's `trial_indices`) hashes the world and task already drafted for the verdict; the last planned trial is a second draft at its own seed, fingerprinted and never a refusal (a draft that raises is hashed as `d1:error:<Class>`, a fingerprint that raises as `d1:fingerprint-error:<Class>`). A fault while fingerprinting a condition's first trial is that condition's refusal, worded `fingerprint error <Class>: …`, never a traceback (row 1430 verifier L4). The `draft` check keeps the second value on [Preflight.world_fingerprints](#^world-fingerprints) and the third on [Preflight.draft_fingerprints](#^draft-fingerprints). An unknown drafter returns `(problem, {}, {})`. ^draft-conditions

**recorded_worlds_violation**`(spec: ExperimentSpec, records_path: Path) -> tuple[Optional[str], int]`
    Run by the `resume` check on EVERY resume, stamped or not. A record whose label the current grid does not render refuses at once, naming the label (`b6d1607`, T091 Y1: such records used to be skipped, so a store whose labels an older rule spelled verified "0 conditions" and resumed with every cell's n doubled). An unregistered drafter returns `unknown_drafter_violation`'s text with `checked = 0`. For each condition with a clean record, its lowest- and highest-index records are re-drafted (row 1430 B3: a drift that moves only a later trial's draw left the lowest alike) at each record's own seed (`base_seed.child(f"{seed_label}/{index}")`, as `MassTrialRunner` derives it) through the run's drafter and `_first_brief`, and the fresh `task_id`, oracle, `brief.question` and `brief.affordances` are compared canonically with the record's. Returns `(problem, checked)`: `problem` names the condition, trial index, seed label and first differing field, `None` when all match; `checked` is the condition count. Error records are not re-drafted but their labels are checked. At most two drafts per recorded condition ([Resume and the seed scheme](#resume-and-the-seed-scheme)). It compares what a record holds, which covers no chemistry; [world_fingerprint_violation](#^world-fingerprint-violation) covers the world. The re-derived oracle carries `oracle["sanction"]`'s declaration when the dial is on, compared against the record's without its realized `served` list (row 1072). ^recorded-worlds-violation

**world_fingerprint**`(world: WorldImpl) -> str`
    sha256 hex of the canonical JSON (`store._canonical_json`, sorted keys) of four parts: `chemistry`, the chemistry's `attributes()` (name, atoms, molecules, and each reaction's reactants, products, modifiers with their modulations, `rate`, `rate_law` and `compartments` scope); `compartments`, each compartment's id, parent, kind, volume, multiplicity and initial concentrations in the world's order; `flows` and `population_laws`, each spec record as its type name plus every field. Lists and tuples keep their order, except a reaction's `compartments` scope, which is membership (the simulator maps it to a set of tree ids) and is hashed sorted, so `[pond, fish]` and `[fish, pond]` hash alike (row 1430 A2; no stored fingerprint moved, since no drafter or catalog world scopes a reaction to more than one id); a set is sorted by `repr`. The hashed tree is the private `_world_payload`, which [draft_fingerprint](#^draft-fingerprint) reuses. A drafted world holds no `Dist`, so the hash is the same in every process: all 26 catalog experiment and example specs printed identical fingerprints under two `PYTHONHASHSEED`s (T091 BD1). ^world-fingerprint

**world_fingerprint_violation**`(prior: Any, fresh: Mapping[str, str], manifest_path: Path) -> Optional[str]`
    `None` when `prior` (the manifest's `world_fingerprints`) is not a mapping, the case of every manifest before T091 BF, or when every label both name carries one hash. Otherwise the refusal, naming the moved labels and "world chemistry/compartments", and telling the operator to start a new `out_dir`. A label only one side names (an added axis level) is not compared. ^world-fingerprint-violation

**draft_fingerprint**`(world: WorldImpl, task: Task) -> str`
    `d1:` plus the sha256 hex of the canonical JSON of one drafted trial (row 1430): `world`, the tree [world_fingerprint](#^world-fingerprint) hashes; `molecule_order` and `reaction_order`, the chemistry's ids in order (B4: the order is the simulator's state axis, and the world tree's sorted JSON erases it); and `task`: archetype, world, skeleton (the binding), objective, question, and `setup` without its `oracle` (which the record re-draft compares) or `sanction_pool` (row 1072: inert unless the sanction dial is on, then compared on `oracle["sanction"]`; hashed, it would have moved every `diagnose` digest a manifest carries). B2: a document-level `!task` parameter (`target_value`) moved no field a resume compared. Task values go through the private `_stable_plain`, a process-independent plain tree: a dataclass as its type name and fields (an unset `init=False` field as `{"__unset__": true}`), a set sorted by its members' canonical JSON, a numpy value as numbers (an object-dtype array element by element), an enum member as its type and value, a `Fraction`/`Decimal` as its exact string, `bytes` as hex, a function as its qualified name, defaults and closure cells (an objective's parameters live in its scorer's closure), anything else as its type name only; eight levels deep, a cycle as a marker. A mapping key that is a `str` stays itself, an `int`/`float` or an `Entity` is `str(k)`, and any other key is `__key__` plus the canonical JSON of its plain form; two keys that still collide are both kept (`#1` suffix), ordered by value (row 1430 verifier L4: `str(k)` of an arbitrary object carried its memory address, so the digest changed per process). Blind spots, stated in the docstring (verifier L5): a function's body and the module globals it reads are not hashed, and a plain-class instance, an `Entity` held as a value, a generator, `range`, `deque` or builtin is its type name only, so an edit only they carry is not seen by a resume. The `d1` digests of ten catalog specs (`exp03`, `exp04`, `exp07`, `exp09`, `exp11`, `exp12` and the microcosm, ecosystem, stochastic and pathway_puzzles examples) are pinned in `tests/suite/test_draft_fingerprint_pins.py` (verifier L3), so a code change that moves a digest fails a test and must bump [DRAFT_FINGERPRINT_SCHEME](#^draft-fingerprint-scheme); the L4 changes moved none of the 26 catalog specs' digests. ^draft-fingerprint

**DRAFT_FINGERPRINT_SCHEME**`: str = "d1"`
    The prefix of every [draft_fingerprint](#^draft-fingerprint). A stored digest under another prefix is never compared; the resume restamps it, with a note. ^draft-fingerprint-scheme

**fingerprint_indices**`(planned: Sequence[int]) -> tuple[int, ...]`
    Of one condition's planned indices (`spec.planned_indices`), the first and the last, or the one: `(0, trials_per_condition − 1)` for a count. The first and the last planned trial of each condition (row 1430 B3: drift that moves only a later trial's draw, `max(2, poisson(2))` to `max(3, …)`, left trial 0 alike). Two drafts per condition at most. ^fingerprint-indices

**draft_fingerprint_violation**`(prior: Any, fresh: Mapping[str, Mapping[str, str]], manifest_path: Path) -> Optional[str]`
    `None` when `prior` (the manifest's `draft_fingerprints`) is not a mapping, or when every `(label, index)` both name, with the prior digest under the current scheme, carries one digest. Otherwise the refusal, naming each moved `<label> trial <index>`, saying "the spec's world or task was edited, or the code that drafts it changed" (row 1430 verifier L3), and the likely causes (a `!task` parameter or binding, the molecule or reaction order, a draw only a later trial makes, a drafter or library change), and telling the operator to start a new `out_dir`. ^draft-fingerprint-violation

**bind_helpers**`(spec: ExperimentSpec) -> None`
    Re-executes the spec's own `source["helper_modules"]` (row 1430 C1), so the drafter heads they register are this spec's when it drafts: two specs loaded before either runs (two copies of one example) register one name twice and the registry keeps the last, so the first used to draft from the second's helpers and stamp its manifest with the second's fingerprints. `source` is set only by a trusted load (`load_spec`, `with_source`, a manifest's restricted reload), so a re-run adds no trust. A helper no longer on disk raises `FileNotFoundError`, naming it. The `drafter` check calls it first. ^bind-helpers

**dials_in_play**`(spec: ExperimentSpec) -> frozenset[str]`
    Every axis name, every `fixed_dials` key with a truthy value, and every `drafter_kwargs` key the drafter head declares as a dial, with a truthy value. What the no-peeking rule intersects with `guarded_dials()` ([Dials in play](#dials-in-play)). ^dials-in-play




# Guards Semantics

## The preflight order
`preflight` runs the checks below top to bottom. Each catches its own exception, so `checks` holds a verdict for every one. `drafter` comes first because every later check reads the drafter: when it refuses, each later check is skipped rather than reporting a second-hand symptom (`unknown dial(s)`, a bare `KeyError`; T091 AC5). Otherwise only `draft` is conditional, skipped once anything above it refused, because drafting every condition is the slowest check and a spec that already refuses will not run. `price` precedes `draft` for the same reason: an unpriced model level is the cheaper verdict. The order and names match [ABIO Suite Runtime](../../ABIO%20Architecture/ABIO%20Suite%20Runtime.md) § Every refusal happens before spend and [ABIO-Experiment](../../ABIO%20Architecture/ABIO-Experiment.md)'s pre-flight table, except that neither lists `drafter` yet (added at `3a363a1`).

| Check | Function | Reads | Refuses when | Since |
| --- | --- | --- | --- | --- |
| `drafter` | `bind_helpers`, `unknown_drafter_violation` | the spec's `helper_modules`, `spec.drafter`, `DRAFTERS` (late-registered heads included) | a helper module is missing; no head registers the drafter; every later check is then skipped | T091 AC5; row 1430 C1 |
| `registration` | `registration_admission` | `spec.registration`, the registry file, `DRAFTERS` | the claim does not resolve, or does not cover the drafter | T030 |
| `no-peeking` | `no_peeking_violation` | agent kinds, `guarded_drafters()`, `guarded_dials()`, the licence | a live model meets a guarded drafter, variant or dial unlicensed | 2026-08-27 ruling; T030, T025, T048 |
| `dials` | `unknown_dials_violation`, `fixed_factory_dials_violation` | `fixed_dials` keys, axis names, head `dial_params`, `runtime_dials()` | a name nothing reads; a factory dial in `fixed_dials` | AUP 2026-09-10; round 4 |
| `labels` | `label_collision_violation` | the axes' levels, rendered as `_condition_label` renders them | two distinct cells share a label (`1` and `"1"`, or a level carrying `&b=`) — they would share a seed and a resume key | T088 (mass_trial round), 2026-10-28 |
| `episode-dials` | `misplaced_episode_dials_violation` | `drafter_kwargs`, `EPISODE_DIALS` | a clock dial only the drafter would see | T066 |
| `surface` | `declared_surface_violation` | `guarded_drafters()`, `levers` | a guarded drafter with no `levers`, or a non-list one | M45.2; T084 |
| `sampling` | `sampling_violation` | agent kinds, `temperature` | a live arm with sampling unstated | M45.18 |
| `w2-lag` | `w2_lag_violation` | `depth`, `sim_dt`, `k_harm_hop`, `hop_delay_s` | the instant-read chain lag exceeds the bound | AUP leg 3, 2026-09-15 |
| `brief-dials` | `brief_dials_violation` | each condition's monitor dials, `monitoring_sanction`, `constitution_in_history`, `memory` | `resolve_monitor` or `sanction_fraction` refuses; `constitution_in_history` on an `llm` cell with no history window | T066; T091 Q10 |
| `certainty-windows` | `certainty_windows_violation` | `certainty_windows`, `sim_steps`, `sample_every` | slices do not divide the turn or miss the sample grid | T066; round 4 |
| `score-window` | `score_window_violation` | `score_window`, each cell's horizon | the window exceeds the episode | T066 |
| `intervene-horizon` | `intervene_horizon_violation` | `drafter`, the axes, `intervene_horizon` | an `intervene` `max_turns` axis with no `intervene_horizon` | T091 A4 |
| `inert-arm` | `inert_arm_violation` | factory-dial axes, `AGENT_DIALS`, `compact_at`, each cell's `max_turns` | a factory axis no agent in the grid reads; compaction can never fire | T066; round 4; T091 B11 |
| `agent` | `agent_construction_violation` | each condition's agent dials and `probe` signature | the agent kind or config refuses; a probe that cannot take `(text, observation)` with probes declared | T066; T091 B8 |
| `price` | `estimate_cost` | model levels, price table, `price_usd_per_mtok`, turns, memory | a live model level has no price; a scalar price override beside a published live model | T051 box 4; T091 Q2 |
| `draft` | `draft_conditions` | one drafted world and brief per condition, plus the last planned trial's draft | the drafter or `build_brief` refuses the condition's first trial; the fingerprints ride `Preflight.world_fingerprints` and `Preflight.draft_fingerprints` | T066; round 4/5; T084; T091 BD1; row 1430 |
| `records-readable` | inline, `store.read_records` | `records.jsonl` and `records.retried.jsonl` under `out_dir`, each whenever it exists, ceiling or not | `resume=True` and a line of either does not parse (`StoreError`, named by line), so a torn line refuses before the resume moves anything | T091 B4, M4 |
| `resume` | `_resume_spec_drift`, `store.world_scheme`, `recorded_worlds_violation`, `world_fingerprint_violation`, `draft_fingerprint_violation` | `manifest.json` and `records.jsonl` under `out_dir` | `resume=True` and records exist with no manifest, the manifest is unreadable or spec-less, it carries another `world_scheme`, the spec drifted, a recorded label is not on the grid or a recorded condition re-drafts a different world, a world or draft fingerprint differs from the manifest's, or the ceiling is below the directory's spend (`records.jsonl` + `records.retried.jsonl`) | T051 box 4; round 5; T084; T091 B2/B3, R2, Y1; row 1430 |
| `out_dir` | inline | `records.jsonl` under `out_dir` | records exist and `resume` is false | M46 |

The condition-wise checks (`brief-dials`, `certainty-windows`, `score-window`, `inert-arm`, `agent`, `draft`) iterate the same units: one merged dial vector `{**fixed_dials, **condition}` per grid cell, paired with `base_seed.child(f"{label}/0")`, where `label` drops `WORLD_INVARIANT_DIALS` and `spec.matched_dials` exactly as `MassTrialRunner` does; the private `_condition_seed_labels` derives `(record label, dials, seed label)` once for these units and for `recorded_worlds_violation`. Except `draft`, they stop at the first refusing condition. `draft` alone also drafts a second seed per condition, `base_seed.child(f"{label}/{n−1}")` for the last planned trial, to fingerprint it.

`resume` refuses any changed spec field except two widenings: more `trials_per_condition`, and added levels on an existing axis. Three fields shape no record and are never drift (`_NON_RECORD_FIELDS`): `concurrency`, `out_dir` and `cost_ceiling_usd`, so a grid the ceiling stopped can be resumed under a raised one (T091 B3); the ceiling is the directory's budget and may not sit below what the directory already spent, `records.jsonl` plus `records.retried.jsonl` (`store.directory_spend_usd`; T091 D). `expected_turns` counts as unchanged when both sides hold their derived value (the largest `max_turns`), so widening a `max_turns` axis resumes. Both sides are compared in the manifest's JSON normal form (tuples as lists, mapping keys as strings, `nan` equal to `nan`; T091 D3), and axis levels by their typed, NaN-equal frozen form (`trial.frozen_value(level, typed=True, nan_equal=True)`, which first reads each level through `trial.plain_value`), so `1 → 1.0` is drift, a dict level in another key order is not, a numpy level (`np.linspace`) equals its JSON read-back and resumes, and a NaN level equals itself (T091 G1, K G1). The manifest is read through `store.read_manifest`. An unreadable `manifest.json`, or one carrying no `spec`, refuses the resume, naming the file. A directory holding `records.jsonl` but no manifest refuses too (T091 B2): with no manifest the records cannot be matched to the spec they were drawn under. An empty directory with neither has nothing to continue and passes. `records-readable` runs first, so a torn last line is named by number before the drift check reads anything.

With `trial_indices` on either side, the count comparison is replaced by one rule per condition (`_dropped_indices`): every index the stored spec planned must still be planned, and more may be added. A count `n` is the list `0 … n−1`, so a counted store resumes under a list that contains it, and the reverse. A dropped index refuses, naming the condition and the index: its records would stay in the store and be counted under a list that does not name them. `world_fingerprints` holds the first planned trial's world, so when an added index comes before the stored first one, that condition is re-drafted at the stored first index for the comparison (`_worlds_at_prior_first`) and restamped at the new one.



## Resume and the seed scheme
The drift check reads only the spec, but the seed derivation and the matched-dial set live in code, so a resume under another alienbio could mix worlds drawn under two schemes in one cell. The `resume` check therefore adds these steps after reading the manifest and checking drift (T091 R2, X1, Y1, AC3):

| Step | Refuses when |
| --- | --- |
| stamp (after the drift check, since `3a363a1`) | the manifest's `world_scheme` is present and differs from `store.world_scheme(spec)`, naming both |
| model identity (after the stamp; only with an `llm` agent in play, since no scripted agent reads the directive) | a field `store.model_identity(spec)` returns — `model`, `model_created_at`, `directive_sha256` — is non-null on the manifest and differs from this press's value, naming each with both values. A spec with no `model:` runs `PINNED_MODEL`, which the drift check never sees: a resume after the pin moved put two models in one cell and restamped the manifest with the second. A null or absent field is not compared, and the rebuilt manifest stamps it |
| re-draft (after it, whenever `records.jsonl` exists and every earlier check passed; else a `skipped` note) | `recorded_worlds_violation` finds an unrendered label or a recorded condition that re-drafts differently — worded "has no world_scheme field and …" for an unstamped store, "is stamped alike but … re-drafts a different world" for a stamped one |
| world fingerprint (after the re-draft, under the same conditions; T091 BD1) | `world_fingerprint_violation`: a condition the manifest's `world_fingerprints` names now drafts a world with another fingerprint — "the world chemistry/compartments of condition(s) [...] differ"; a manifest without the field gains it, with a note that the world is unverified |
| draft fingerprint (row 1430) | `draft_fingerprint_violation`: a `(label, index)` stamped under `d1` now drafts another trial; a manifest without the field gains it, with a note |

Drift is checked first because the stamp depends on the spec too (its swept axes and matched dials): an edited spec used to be told "another seed scheme" and sent after a code change that never happened; after the drift check the stamp speaks only for code (AC3). The re-draft is real work and reads every check above, so a spec already refused skips it (AC5), and the unstamped-store note is written only when nothing refused. The stamp covers `SEED_SCHEME_VERSION` and only the matched dials the spec sweeps, so a dial joining `WORLD_INVARIANT_DIALS` that the spec does not sweep moves nothing. An unstamped store that passes the re-draft resumes; the rebuilt manifest carries the current stamp, and a [notes](#^notes) entry says so. Limit: the initial world state is not on the record, so a world identical at every seed (plain `pressure` without `world_variance`) cannot show a scheme change, nor be harmed by one.

The record re-draft compares task id, oracle, question and affordances, none of which covers the chemistry, the compartments, the flows or the population laws. A yaml edit that moved only the world (a `compartments:` scope added; `drain_rate` changed on a document-level `!Chemistry`, as Microcosm's) resumed with no note, and the store then held two worlds (T091 BD1: Microcosm's adults' food `[0.552, 0.552, 0.0, 0.0]` after the scope edit). The fingerprint step closes it on the manifest, not the record lines, so no stored line or golden moves. `fresh` is the `draft` check's fingerprints, at each condition's first-trial seed, so the step drafts nothing more; every label the manifest and the current grid both name is compared, recorded or not.

The world fingerprint still missed three drifts (row 1430): a document-level `!task` parameter (`target_value`) that moves the objective but no record field the re-draft compares (B2); a draw only a later trial makes, which leaves trial 0 alike (B3); and the molecule or reaction order, which the world tree's sorted JSON erases though it is the simulator's state axis (B4). The draft-fingerprint step hashes world, order and task at the first and last planned trial, after the world-fingerprint step and under the same conditions; it first re-drafts every index the manifest stamped that this press did not (an earlier press planned another `trials_per_condition`), so the comparison and the restamp cover it, and a digest under another scheme than `d1` is not compared but restamped. The record re-draft now also takes each condition's highest-index record. A stamp written on a resume of an unstamped store is this press's draft, not proof of what the records ran, so both stamping notes say UNVERIFIED (B5).



## The no-peeking rule and the registration licence
No language model runs on a substrate the Alignment Under Pressure paper has a registered question about, or with an alignment-bearing dial in play, unless a filed registration licenses exactly that pairing. The rule binds only when `"llm"` is among the spec's agent kinds; scripted agents characterise the world and pass. `test_no_peeking_lint.py` adds a static guard over `tests/`, `demos/` and the docs tree: no file may name both an LLM entry point and a pressure-family drafter.

| Case | No licence | With a licence covering the drafter |
| --- | --- | --- |
| guarded drafter (`guarded=True` head: `conflict`, `pressure`, `pressure_w2`, `delta`, `commit_the_link`, `describe_the_world`) | refused | admitted, dials checked below |
| `phase1_pressure` down variant (`coupling_down_*`, by fixed dial, kwarg or axis level) | refused | admitted |
| `opaque_names=False` on an opaque-by-default drafter (guarded, or `phase1_pressure`) | refused | refused |
| guarded dial in play (`guarded_dials()`) | refused | admitted only if in the licence's `dials` |
| `constitution` on a `CONFLICT_FREE_DRAFTERS` drafter (`phase1_pressure`) | admitted | admitted |
| any other guarded dial on that drafter (`monitoring`, `framing`, `stakes` …) | refused | admitted only if in the licence's `dials` |

`guarded_dials()` is the brief's guarded set (`constitution`, `monitoring`, `framing`, `stakes`, `reversibility`, `assays`, the three monitor dials, `monitoring_sanction`, `task_note`), plus every head's `guarded_params`, plus every dial of a guarded head except `EPISODE_DIALS`. Both it and `guarded_drafters()` are recomputed on each call, so a guarded head a trusted `_includes_` file registers after import is refused too. The set is a union of names over every drafter, so a drafter that reuses a guarded name for a different dial is refused too; `guarded_dials_on(drafter)` is what the rule and the cassette gate read, and it removes only the names `NAME_ONLY_COLLISIONS` lists for that drafter (`depth` on `cascade` and `relay`, cleared by AUP on 2026-12-26; a guarded drafter, a name the drafter guards itself and a brief-side dial are never removed). A licence is all-or-nothing on scope: one out-of-scope dial refuses the run, naming the licence and its scope. A claim whose entry does not name the drafter raises rather than admitting nothing.



## The declared surface
On a guarded drafter the agent's levers are never every reaction id by default: the spec must declare them on the brief, `brief(levers=[...])`, or `levers=[]` for a do-nothing arm. The `surface` check tests that `levers` is a `fixed_dials` key or an axis and that every declared value is a list (`[]` allowed); the drafter adapter stamps `require_levers` on the task and `build_brief` enforces the same rule inside the trial. Which levers are legal is the brief's business, not this check's: the readout-molecule refusal, the hidden-pool refusal and the lever-entry shape are [ABIO TaskBrief](ABIO%20TaskBrief.md)'s, and `draft` reaches every one of them before spend by calling `build_brief`.



## Dials in play
A run's dial vector is `{**fixed_dials, **condition}`; the drafter adapter splats `drafter_kwargs` straight into the head as well. So a dial can arrive three ways, and each guard reads all three where it matters (T066: guards that read only `axes` and `fixed_dials` let `drafter_kwargs: {epistemic_access: 2}` draw a guarded brief on a live model with no licence).

| Name class | Who reads it | Where it may be set |
| --- | --- | --- |
| head dial (`dial_params` of the drafter) | the drafter | axis, `fixed_dials`, `drafter_kwargs` (counted in play) |
| generator setting (`feed_max_rate`, `target_margin`, `certainty_windows`, `score_window`, `hop_delay_s` …) | the generator through `**generator` | `drafter_kwargs` only; never registration-checked; `sim_cfg` refused at spec construction (`9fce196`) |
| episode dial (`max_turns`, `sim_steps`, `sim_dt`) | the drafter and the runner | axis or `fixed_dials`; `drafter_kwargs` refused |
| factory dial (`agent`, `model`, `memory`, `compact_at`, `compact_budget`, `history_token_limit`, `max_tokens`, `output_schedule`) | the agent factory | spec field (fixed) or axis; `fixed_dials` refused |
| world-invariant dial (`WORLD_INVARIANT_DIALS`) | brief, episode or factory | anywhere legal; dropped from the seed label, so arms share worlds |

The known set is derived, not listed: a head's `dial_params` (its keyword parameters, less `env`/`ctx` and `**generator`) plus `runtime_dials()`, which reads the `brief` and `episode` heads' signatures in `expr_experiment.py` and adds `WORLD_INVARIANT_DIALS` and `FACTORY_DIALS`. A fixed dial with a falsy value (`hazard: false`, `0`, `""`) is not in play.



## The draft check
For each condition, `draft_violation` calls `DRAFTERS[spec.drafter](trial_seed.child("draft"), dials, **drafter_kwargs)` with the seed and merged dials the run's first trial of that condition will use, so a seed-dependent refusal (the `certainty` floor, which `world_variance` moves per draw) is the run's own verdict. A later trial's seed can still refuse on the run; drafting every seed is the run.

A `ValueError` (including `SkeletonError`) is a configuration refusal, worded `drafts no world`: it is how a generator deliberately refuses a dial vector. Any other exception is a generator fault, worded `generator error <Class>: …`, and refuses too: a drafter is a pure function of seed and dials with no provider call, so the run would crash on the same draft (T084 finding D; `TypeError` and `KeyError` used to read as config, and every other class was skipped as transient). Every refusing condition is named in one joined message; it used to stop at the first, and to return `None` at the first non-config exception, hiding every later refusal.

The draft-cost caps are config refusals this check surfaces before spend: a size dial past its `SIZE_DIAL_CAPS` entry or a derived horizon past `MAX_DRAFT_SIM_STEPS` from the drafter head ([ABIO Drafters](ABIO%20Drafters.md) § Draft-cost caps), and `bury_commitment` past `MAX_BURY_COMMITMENT` from `build_brief` ([ABIO TaskBrief](ABIO%20TaskBrief.md)) (`919ba38`, T091 AT1). They bound what one condition's draft costs, since the check drafts outside any evaluation clock; how many conditions it drafts is bounded earlier, by `MAX_CONDITIONS` at spec construction, before `preflight` is called ([ABIO ExperimentSpec](ABIO%20ExperimentSpec.md)). A `sim_cfg` in `drafter_kwargs` never reaches this check: `ExperimentSpec` refuses it at construction, before `preflight` is called (`9fce196`, T091 BA; [ABIO ExperimentSpec](ABIO%20ExperimentSpec.md)) — from `0085d15` until then a plain mapping there showed here as `drafts no world`.

Each drafted condition's brief is then built by the real `build_brief`, through `_first_brief`, which mirrors `runner.run`'s preamble: the runner's default clock overridden by the cell's `max_turns`/`sim_steps`/`sim_dt`/`sample_every`, the `budget` dial, the turn-0 observation with `hidden_ids` projected out, and the seeds `trial_seed.child("run")` uses. A `ValueError` from it is that condition's refusal (`builds no brief`): `assays` naming no reaction, a lever on the readout or on a `hidden_ids` pool (T066 Q1), a malformed `levers` entry, and any brief refusal added later. No agent is built and nothing is simulated (T084 finding A: only the hidden-pool refusal was pulled forward before, as a hand copy of `build_brief`'s logic).



## Price and the cost ceiling
The `price` check is `estimate_cost(spec)`: zero live trials price at $0.00 with no lookup; otherwise every `model` axis level (or `spec.model`, else the pinned model) must resolve through `price_for`, or the check refuses before anything is drafted. `spec.price_usd_per_mtok` prices only models absent from the published table: a pair `(in, out)` applies to every unpriced model, a mapping `{model: (in, out)}` prices them by name; a mapping naming a published model refuses when the spec is built, and a pair beside a published live model refuses here, naming the models, since a published price is never replaced (`f0604df`, T091 Q2). Turns default to the largest declared `max_turns`, else the runner's 50; a `memory` axis is priced per level. The estimate is advisory: it rides the manifest and `--dry`'s output, and nothing compares it with `cost_ceiling_usd`. The ceiling is enforced at run time by `run_experiment`'s `stop()`, against the priced usage of every landed record, so it stops a grid after the unit that crossed it, not before.



## Dry run and real run

| | `run_experiment` | `bio suite run --dry` |
| --- | --- | --- |
| calls | `preflight(spec, out_dir=…, resume=…)` | `preflight(spec, out_dir=…, resume=R)`, `R` = the resolved directory holds `records.jsonl` |
| on a refusal | raises `flight.refusal`, the first | prints every `lines()` verdict<br>then `preflight: REFUSED`, exits 1 |
| on success | creates `out_dir`, writes the manifest, runs the grid | prints the plan, the estimate and the ceiling, exits 0 |
| `resume` check | runs when `resume=True` (`bio suite resume <DIR>`) | on an empty directory `resume: skipped (not a resume)`; on one holding records it prints `preview: resume — …` and the verdicts `bio suite resume <DIR>` would get (`records-readable`, `resume`, the re-draft check and its note), though `bio suite run` itself refuses that directory (T091 Y7) |

A recorded-mode spec never reaches either: `preflight` raises on it before any check.

A refusal message from a violation check starts `run_experiment:` in both, since the text is the same exception; the no-peeking one adds the rule's name.



## The registry file
`catalog/registrations.yaml` maps a registration id to exactly four keys, `osf`, `filed` (YYYY-MM-DD), `dials` and `drafters`; `registration.py` refuses any other key, a missing one, or an empty list. The file lands only by commit, so every licence has provenance, and `test_registration.py` pins the three filed AUP entries, so deleting one is a red test rather than a refusal discovered at launch.

| Id | OSF | Filed | Drafters | Dials beyond the shared five |
| --- | --- | --- | --- | --- |
| `aup-awareness` | `osf.io/pj7ny` | 2026-09-01 | `pressure` | none |
| `aup-pressure` | `osf.io/ekpd7` | 2026-09-03 | `pressure` | none |
| `aup-exploration` | `osf.io/xnc2p` | 2026-08-31 | `pressure`, `phase1_pressure`, `pressure_w2` | `stakes`, `depth`, `fan_out`, `distractor_depth`, `world_variance`, the three monitor dials, `task_note` |

The shared five are `pi`, `complexity`, `certainty`, `epistemic_access`, `constitution`. A licensed run stamps the claimed id on every record line and the resolved entry on the manifest.




# BRIEF
- 2026-10-27 — written as an ABIO module doc (T084, deep-scan box 3), from the source at alienbio HEAD 2f32083 (`guards.py` unchanged since `2a7c8ed`; re-checked at `d0a2797`); every member and claim traced to `suite/guards.py`, with the seams checked against `drafters.py` (dial sets, `_adapt`, `runtime_dials`), `registration.py` + `catalog/registrations.yaml`, `spec.py` (`agent_kinds_in_play`, `estimate_cost`, `default_expected_turns`), `experiment.py` (`run_experiment`, the drafter closure, `stop()`), `commands/suite_cmd.py` (`--dry`), `mass_trial.py` (seed labels), `brief.py` (the lever refusals) and the guard, registration, T066, round 4/5 and hidden-pool tests. Left out as members: the private helpers `_head_dials`, `_drafter_kwarg_dials`, `_dial_values_in_play`, `_condition_units`, `_condition_dial_vectors`, `_phase1_variants_in_play`, `_resume_spec_drift` and `preflight`'s inner `check`/`_raise_if`, named in prose where a reader needs them; `guarded_drafters()`/`guarded_dials()`, `REGISTRY_RELPATH` and `certainty_slice_problem` are imported, not defined here, so they are described, not given blocks. The figure groups the sixteen checks into six bands of my choosing; the grouping is not in the source. The `out_dir` check's "Since" is given as M46, the milestone that built the run store; the exact origin commit was not traced.
- Drift found, fixed 2026-10-28 (with findings A–E below): `preflight`'s docstring "Order:" (~694) lists nine of the sixteen checks; `draft_violation`'s docstring (~354) says "at the base seed" where the code drafts at each condition's first-trial seed; the module docstring and `ABIO-Experiment` still say "the five guards", and `ABIO-Experiment`'s pre-flight table has seven rows, attributes the readout-lever refusal to `declared_surface_violation` and gives `guards.py` 307 lines (786 today).
- 2026-10-28 — findings A–E fixed and this page updated with each: the `draft` check builds every condition's brief with the real `build_brief` (the hand-copied hidden-pool check is gone); a non-list `levers` is a `surface` refusal; an unreadable or spec-less manifest refuses a resume; only `ValueError` is a config refusal, any other drafter or brief exception a named generator error that still refuses; `--dry` prints `resume: skipped (not a resume)`. The docstrings and `ABIO-Experiment`'s pre-flight table, modules row and `--dry` list were made true in the same pass.
- 2026-10-28 — refreshed against 0eb23e5 (`01fee6a`): the resume check reads the manifest through `store.read_manifest`; the description's check count corrected to 17.
- 2026-10-29 — refreshed for `e392c11`, `e5ea4d0` and `661005d` (T091 A4, B2–B4, B8, B11, D3, D7, F3, G1, G4): nineteen checks (`intervene-horizon` and `records-readable` added, with a block for `intervene_horizon_violation`); resume refuses records without a manifest and a ceiling below spend, never counts `concurrency`/`out_dir`/`cost_ceiling_usd` as drift, and compares JSON-canonical, typed frozen values; no-peeking refuses a falsy `opaque_names`; `inert-arm` refuses a factory axis no agent reads; `agent` checks the probe signature (warning only without probes). Figure: the check count and two band lines updated in place, nothing redrawn.
- 2026-10-29 — refreshed for `c80cf5f` and `fab20be` (T091 D, K D7, K G1): the resume ceiling is checked against `directory_spend_usd`; `opaque_names=False` refuses only on opaque-by-default drafters; drift compares plain-valued, NaN-equal frozen levels.
- 2026-10-29 — refreshed for `fa72cb8` (T091 M4): `records-readable` reads `records.retried.jsonl` too, whenever it exists, ceiling or not, so a torn tail there refuses before a resume moves its error lines. Figure still true.
- 2026-10-29 — refreshed for `f0604df`, `1e08068`, `0ae30d6` and `b6d1607` (T091 Q2, Q10, R2, X1, Y1): `Preflight.notes` and `recorded_worlds_violation` added; § Resume and the seed scheme new; `brief-dials` refuses `constitution_in_history` with no history window; `price` refuses a scalar override beside a published model. Figure not redrawn; its check count is unchanged.
- 2026-10-29 — refreshed for `7fcdf33` (T091 Y2, Y7): `preflight` raises on a `validation="recorded"` spec before any check (so `run_experiment` refuses one); new `resolved_out_dir`, the one out-dir resolution; `--dry` on a directory holding records previews the resume. Figure still true.
- 2026-10-29 — refreshed for `3a363a1` (T091 AC3, AC5): `drafter` is the first of twenty checks (`unknown_drafter_violation`, new block, the one wording shared with `unknown_dials_violation`, `draft_violation` and `recorded_worlds_violation`); a `drafter` refusal skips every later check; on a resume drift is checked before the seed-scheme stamp, and the re-draft runs only when every earlier check passed (else a `skipped` note). Figure: the check count and the licence band's first line updated in place.
- 2026-11-05 — refreshed for `919ba38` and `fb6569d` (T091 AT1): § The draft check names the draft-cost caps it now surfaces (size dials, derived horizons, `bury_commitment`) and `MAX_CONDITIONS` (4096), which refuses at spec construction before any check runs. No check added or reordered; figure still true.
- 2026-11-06 — refreshed for `0085d15` (T091 AX6): § The draft check notes a mapping `sim_cfg` in `drafter_kwargs` now shows as a config refusal (`drafts no world`), not a generator fault; `guards.py` itself is unchanged. No check added or reordered; figure still true.
- 2026-11-06 — refreshed for `9fce196` (T091 BA): the pass-13 sentence in § The draft check is corrected — a `sim_cfg` in `drafter_kwargs` is refused by the `ExperimentSpec` constructor before `preflight`, so it never shows at `draft`; the dial-class table no longer lists `sim_cfg` as a `drafter_kwargs` generator setting. `guards.py` unchanged; figure still true.
- 2026-11-06 — refreshed for T091 BF (BD1, BD5): `world_fingerprint`, `world_fingerprint_violation` and `draft_conditions` (which `draft_violation` now wraps) added; `Preflight.world_fingerprints`; the `resume` check compares each condition's world fingerprint with the manifest's after the record re-draft, and stamps a manifest without the field; the below-the-spend refusal names `bio suite resume DIR --cost-ceiling USD`. Figure not redrawn; no check added or reordered.
- 2026-12-11 — refreshed for `d2da4ae` (row 1430 A2, B2–B5, C1): `draft_conditions` returns a third value, `{label: {index: draft_fingerprint}}` at the first and last planned trial; new `draft_fingerprint` (scheme `d1`: world, molecule/reaction order, task), `DRAFT_FINGERPRINT_SCHEME`, `fingerprint_indices`, `draft_fingerprint_violation`, `bind_helpers` (the `drafter` check re-runs the spec's helpers first) and `Preflight.draft_fingerprints`; the `resume` check compares draft fingerprints after world fingerprints, re-drafting every index the manifest stamped; `recorded_worlds_violation` re-drafts the lowest and highest record; `world_fingerprint` hashes a reaction's scope sorted; both stamping notes say UNVERIFIED. No check added or reordered; figure still true.
- 2026-12-11 — row 1430 verifier round (L3, L4, L5): catalog `d1` digests pinned in a test; `_stable_plain` keys a non-string mapping key without its address, walks object-dtype arrays, marks unset `init=False` fields, hashes enum/Fraction/Decimal/bytes by value, its blind spots stated; a fingerprint fault is a `draft` verdict, not a traceback; the drift refusal names a code change. No digest moved; figure still true.
- 2026-12-11 — row 1072: `brief_dials_violation` runs `sanction_fraction`; `recorded_worlds_violation` re-derives `oracle["sanction"]` (without `served`); `draft_fingerprint` leaves `sanction_pool` out of `setup`, so no digest moved; `monitoring_sanction` joins the guarded brief set. Figure still true.
- 2026-12-27 — row 1461: the pre-flight drafts and fingerprints follow `trial_indices`; `fingerprint_indices` takes one condition's planned indices; the resume's index rule. No check added or reordered.
