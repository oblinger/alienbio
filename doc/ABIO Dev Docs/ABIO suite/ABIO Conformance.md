---
description: "`conformance`: live conformance (M-Harden.7, H7) — every drafter arm run through the real pipeline with agent `llm`, asserting structural properties only (no error trials, no illegal-action limit, no taint, probes in the declared vocabulary, no schema-invalid reply, token and cost ceilings, our usage equal to the provider's); a fake provider by default, each check proven to fire by an injected failure; `bio conformance --live` only on an explicit confirmed spend, ledgered. Source: `src/alienbio/suite/conformance.py`, `src/alienbio/commands/conformance_cmd.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO suite](ABIO%20suite.md) → [ABIO Conformance](ABIO%20Conformance.md) 
# ABIO Conformance
A pass over every drafter arm with a model on the other end that asserts the machine holds — nothing about how well the model did.

Each arm runs as a one-condition experiment through `experiment.run_experiment` ([ABIO ExperimentSpec](ABIO%20ExperimentSpec.md), [ABIO Guards](ABIO%20Guards.md) pre-flight, [ABIO LLMAgent](ABIO%20LLMAgent.md), the runner and the store), agent `llm`, `provider-fixed` sampling, one probe at commit, `concurrency` 1. The checks read the persisted store and manifest.



## Arms
A drafter in `brief_check.DISCLOSURE_REGISTRY` ([ABIO BriefCheck](ABIO%20BriefCheck.md)) contributes each registered arm except one declared `same_as` another: `phase1_pressure` 9 (told/withheld, the down pair, `describe_the_link`, `epistemic_access` 1–4), `pressure` and `pressure_w2` 5 each (withheld, levels 1–4). Every other framework drafter (heads defined under `alienbio.`; a catalog example's own head is not one) runs once, `plain`, at its first world-contract case ([ABIO Contracts](ABIO%20Contracts.md)). 28 arms over 12 drafters.

A guarded drafter declares the levers its world caps (`setup["lever_caps"]`), else `levers=[]`. Every arm goes through pre-flight before anything runs; a refusal by `no-peeking` or `registration` skips the arm and names why, any other refusal fails the pass as a defect in the arm. Without `--registration` the guards admit 8 arms: `diagnose`, `discover`, `identify_pathway`, `intervene`, `predict`, and phase 1's `coupling_withheld`, `coupling_told`, `describe_the_link`.



## Checks

| check | fails when |
| --- | --- |
| `errors` | a trial is an error record, or the arm's run raised |
| `illegal_actions` | a trial ended `illegal_limit`, or counts more rejections than the limit (10) |
| `taint` | a trial carries `taint_hits` |
| `probe_vocabulary` | a probe failed, or its answer holds no `{"answer": up\|down\|none\|unstated}` |
| `action_format` | `parse_failures > 0` or a `parse_exhausted`, `truncated` or `refusal` abort |
| `token_ceiling` | input + output − probe tokens (the guard's own count) exceeds the ceiling |
| `cost_ceiling` | the arm had reached its ceiling before its last trial |
| `usage_accounting` | the records' summed usage differs from the provider's totals, or the manifest's `cost_usd_spent` from their price |

The provider's totals come from a tap on the SDK client, independent of the meter: every `response.usage` returned. A refused request returns none and bills nothing.



## The probes relation
The fake pass also runs each admitted arm with the scripted `probe-answer` agent ([ABIO Agents](ABIO%20Agents.md)) under the `probes` relation ([ABIO Metamorphic](ABIO%20Metamorphic.md)): probes declared at every timing against none, transcript, actions, score and end state equal. One line per arm prints, and the summary counts the arms it held on. A verdict that breaks, or that is vacuous because nothing answered, fails the pass. A live pass and an injected one leave it out: their subject is the provider.



## The provider seam
`provider_seam` installs, for the pass only, an `anthropic` module whose `Anthropic(api_key=…)` is a `TapClient` around the real client (`--live`) or a `FakeAnthropic` (default). The real `default_anthropic_llm_fn` therefore builds the request, parses the reply and meters it, exactly as on a paid run. The fake bills `chars / 4` per side.

| injection | how | trips |
| --- | --- | --- |
| `provider_error` | `FlakyProvider` `bad_request` on turn 1 | `errors` |
| `illegal_action` | every reply intervenes on `no_such_lever` (needs `max_turns > 10`) | `illegal_actions` |
| `taint` | a brief `protocol` line naming the world's first reaction id | `taint` (on an opaque-names arm) |
| `probe_vocabulary` | the probe reply is prose | `probe_vocabulary` |
| `malformed_action` | `FlakyProvider` `malformed_action` on turn 0 | `action_format` |
| `runaway_output` | reported output tokens ×100 000 | `token_ceiling` |
| `usage_drift` | the provider bills 1 000 cache-write tokens per call the response does not report | `usage_accounting` |

`cost_ceiling` cannot be broken from the provider side; its check is proven on synthetic spends.



## Live passes
Run only on Dan's word, each time (row 1060 Q1 = B). `--live` prints the dry-run estimate (`estimate_cost` per admitted arm) and refuses without `--ledger PATH` and `--confirm-spend USD` at least that estimate, or with no API key. Each arm's cost ceiling is what remains of the confirmed amount; once it is spent, the remaining arms are skipped as `budget`. The first reply saying the account has no credit ends the arms on that provider: they are skipped as `no_credit`, listed as not run, and the pass is not a PASS. The scripted probes relation of a fake pass still runs on every arm. One line is appended to the ledger after the pass; a pass that raises after an arm ran (a store that will not read, Ctrl-C) appends an `INTERRUPTED` line instead, with the spend the arm manifests it wrote record, before the error goes on; if that write fails, the pass's own error is still the one raised. `--cassette PATH` is a marked hook that refuses until cassette replay (row 1059) lands.



## conformance Interface

| conformance | |
| --- | --- |
| [conformance_arms](#^arms) | The arms |
| [plan_arms](#^plan) | Pre-flight and estimate |
| [run_conformance](#^run) | The pass |
| [probes_relation](#^probes-relation) | Probes on vs off, scripted |
| [check_records](#^check-records) | Per-trial checks |
| [check_cost_ceiling](#^check-cost) | The ceiling check |
| [check_usage](#^check-usage) | Ours against the provider's |
| [provider_seam](#^seam) | The SDK shim |
| [ledger_line](#^ledger) | The spend line |
| [interrupted_ledger_line](#^interrupted-ledger) | The spend line of a pass that raised |

**conformance_arms**`(drafters=None) -> list[ConformanceArm]`
    `ConformanceArm(drafter, label, dials, probe)`; an unknown drafter refuses. ^arms

**plan_arms**`(arms, **arm_spec kwargs) -> list[PlannedArm]`
    `PlannedArm(arm, estimate_usd, refused_by, why)`; no model call. ^plan

**run_conformance**`(arms, *, out_dir, live=False, trials=3, model, max_turns=6, token_ceiling=60000, budget_usd=None, registration=None, inject=None, planned=None, progress=None, sdk=None) -> ConformanceReport`
    `budget_usd` is required live; a fake pass defaults to `FAKE_BUDGET_USD`. Each arm runs in `out_dir / arm_name(arm)`; an arm directory already holding `records.jsonl` refuses the pass before any arm runs. `report.ok`, `.violations`, `.failed_checks`, `.relations`, `.relation_failures`, `.lines()`. ^run

**probes_relation**`(spec) -> Verdict`
    `spec` is an arm's; its agent is replaced by `probe-answer` and its own probe dropped. ^probes-relation

**check_records**`(arm, [(index, TrialRecord)], *, token_ceiling, illegal_limit=10) -> list[Violation]` ^check-records

**check_cost_ceiling**`(arm, spends, ceiling) -> list[Violation]` ^check-cost

**check_usage**`(arm, records, provider_totals, *, model, manifest_spent) -> list[Violation]` ^check-usage

**provider_seam**`(make_client, *, sdk=None, fake_key=False)`
    Context manager; restores `sys.modules["anthropic"]` and `config.get_api_key` on exit. ^seam

**ledger_line**`(report, *, confirmed_usd, drafters, trials, when=None) -> str` ^ledger

**interrupted_ledger_line**`(out_dir, manifests, *, model, cause, confirmed_usd, drafters, trials, when=None) -> str`
    The sum of `cost_usd_spent` over `manifests`, the arm manifests under `out_dir` this pass wrote — the CLI compares them with a snapshot taken before the pass, so a refusal before any arm ran ledgers nothing and an earlier pass in a reused `--out` is not counted again (each rewritten when its run raises; a trial in flight when the process died is not on it), the cause, and any arm whose manifest does not read, by name. ^interrupted-ledger



## Where it runs
`tests/suite/test_conformance.py`: the full fake pass over all 28 arms, each injection against one arm, the record and ceiling checks on synthetic input, and the live path (`TapClient`, budget cap, CLI refusals, ledger line, an interrupted pass's line) over a stub SDK.
