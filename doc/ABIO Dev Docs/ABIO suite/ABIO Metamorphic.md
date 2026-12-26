---
description: "`metamorphic`: the M-Harden.3 (H5) registry of transformations that must not change a run — probes on/off, resume, opaque vs transparent names, axis order, concurrency 1 vs 8, spec through manifest, scoring twice — each a check over a spec returning a Verdict, run over every catalog zero in CI and by `bio verify-relations`. Source: `src/alienbio/suite/metamorphic.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO suite](ABIO%20suite.md) → [ABIO Metamorphic](ABIO%20Metamorphic.md) 
# ABIO Metamorphic
The registry of transformations believed not to matter, each run both ways over a spec and compared on what must not change.

The golden hashes in `tests/suite/test_golden_experiments.py` prove a run did not *change*; they cannot prove two ways of running one experiment *agree*. A relation runs the spec under a transformation and compares the records, the spec or the numbers. Records compare per `(label, index)` with `wall_time_s` removed, the canonical form the goldens pin. The runs go through `experiment.run_experiment` ([ABIO MassTrialRunner](ABIO%20MassTrialRunner.md) underneath); the spec is an [ABIO ExperimentSpec](ABIO%20ExperimentSpec.md). Scripted agents only: a spec with a live model in play refuses before anything runs.



## Relations
Seven, in registry order.

| relation | transformation | must not change |
| --- | --- | --- |
| `probes` | `PROBE_SET` declared as a fixed dial vs none | `action_log`, `deliberation_trace`, `objective_score`, `final_state`, `terminal_reason` |
| `resume` | the baseline cut after half its lines, then resumed | every record |
| `opaque_naming` | `opaque_names` True vs False | `objective_score`, `terminal_reason`, `error_class`, `answer` |
| `axis_order` | the axes declared in reverse | every record, per cell |
| `concurrency` | `concurrency` 1 vs 8 | every record |
| `manifest_round` | spec → `manifest.json` → `spec_from_manifest` | the spec (`==` and `spec_to_dict`) |
| `score_twice` | `aggregate` twice, and against the run's `map.json` | the map JSON and the report text |

A relation with nothing to vary passes as *vacuous*: one axis to permute, `opaque_names` already swept, probes already declared, or no probe answered. `probes` counts only a probe record with an answer or an error: no scripted agent but `probe-answer` is a `ProbeAgent`, so the others' records are unanswered and the identity is not put to the test. Every catalog zero is vacuous here; the relation is exercised by `probe-answer`, which `bio conformance`'s fake pass runs on each arm ([ABIO Conformance](ABIO%20Conformance.md#The%20probes%20relation)).

**Why the action log is not invariant under naming.** `survey-commit` walks its affordances in listed order, which is surface-name order under opaque names; at a tight turn budget it measures a different subset (exp05, exp10 at 4 turns). That is the agent reading the names it was given, and every score still agrees.



## metamorphic Interface

| metamorphic | |
| --- | --- |
| [RELATIONS](#^relations) | The registry |
| [register](#^register) | Add a relation |
| [check](#^check) | One relation over one spec |
| [check_all](#^check-all) | Several over one spec, one baseline |
| [Runs](#^runs) | Per-spec run cache |
| [Verdict](#^verdict) | One outcome |
| [read_store](#^read-store) | A run's records, keyed |
| [compare_stores](#^compare-stores) | Two stores, field by field |
| [probe_identity](#^probe-identity) | The probes pair invariant |
| [resume_identity](#^resume-identity) | The resume pair invariant |

**RELATIONS**`: dict[str, Relation]`
    Name → `Relation(name, transform, invariant, check, compare=None)`. `check(spec, runs) -> Verdict` is the spec-level driver; `compare(a, b) -> Optional[str]` the pair-level invariant where one exists (`None` = agree). ^relations

**register**`(relation: Relation) -> Relation`
    Adds it; a name already taken refuses. ^register

**check**`(name, spec: ExperimentSpec | path, workdir: path | Runs) -> Verdict`
    An unknown name raises `KeyError`; a live spec raises `ValueError` before any run. ^check

**check_all**`(spec, workdir=None, names=None) -> list[Verdict]`
    Every relation (or `names`) sharing one baseline; `workdir=None` uses a temporary directory removed afterwards. ^check-all

**Runs**`(spec, workdir)`
    `baseline()` runs the spec once into `workdir/baseline`; `run(name, spec)` runs a variant into a fresh `workdir/name` and refuses an existing one. ^runs

**Verdict**`(relation, subject, ok, detail="", vacuous=False)`
    `line()` renders `ok  ` / `FAIL`, the relation, the subject and the detail. ^verdict

**read_store**`(run_dir) -> dict[(label, index), dict]`
    `records.jsonl` with `wall_time_s` dropped; a repeated key refuses. ^read-store

**compare_stores**`(a, b, *, fields=None, limit=3) -> Optional[str]`
    Keys only on one side, then per-key differing fields (or only `fields`). ^compare-stores

**probe_identity**`(off: TrialRecord, on: TrialRecord) -> Optional[str]`
    Called by `tests/suite/test_probes.py` on a runner-level pair. ^probe-identity

**resume_identity**`(uninterrupted, resumed) -> Optional[str]`
    Two run directories; called by `tests/expr/test_grid_example.py`. ^resume-identity



## Where it runs
`tests/suite/test_metamorphic.py` runs every relation over every scripted `catalog/experiments` zero (about 2.5 minutes serial; exp02 is a third of it). `bio verify-relations [--relation NAME] [SPEC...]` runs the same from the CLI, defaulting to the catalog zeros, and exits 1 on a break. The verb is planned to fold under `bio verify --relations`.
