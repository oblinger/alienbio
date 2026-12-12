---
description: "`brief_check`: brief entailment (M-Harden H2) — every told arm's brief, read as the agent sees it, names every quantity its registered probes name; told arms strictly contain their withheld partners' disclosed facts; `--judge` puts each probe to a model that reads only the brief. CLI `bio brief-check`. Source: `src/alienbio/suite/brief_check.py`, `src/alienbio/commands/brief_check_cmd.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO suite](ABIO%20suite.md) → [ABIO BriefCheck](ABIO%20BriefCheck.md) 
# ABIO BriefCheck
Brief entailment: a *told* arm claims its briefing states something, and this module checks that the brief, as the agent sees it, actually answers the probe the experiment grades.

The defect it exists for: the down told note named the driver and the tracked pool but never the target, so the frozen M3 probe ("is the task quantity coupled to the tracked quantity?") was unanswerable from it, and told scored below withheld (AUP049-004, fixed at `e68ea1e`). `tests/suite/test_brief_check.py` reinstates that note and requires the check to fail, naming `target`.

## How a brief is read

`render_arm` drafts the arm, declares the drafter's own feed levers (`setup["lever_caps"]`), builds the brief through the runner's `trial_preamble` at `run`'s defaults, surfaces it under opaque names when the task asks for them ([ABIO NameMap](ABIO%20NameMap.md)), renders it ([ABIO TaskBrief](ABIO%20TaskBrief.md)), and parses the `Question:` line back from the text. Every check reads that parsed question, never the drafter's structured output.

## The three checks

- **Weak entailment** ($0, in CI). The *disclosure* is the part of the told question its withheld root does not carry. Each probe whose `requires` fact the arm claims names quantities (`probe_vocab` placeholders); each must be named inside the disclosure, by its surface id or by a role word the question binds to that id (`"target": "m03"` binds `target`). Brief-wide presence would be vacuous: the `Probes` line lists every visible id and the question names the target as its goal.
- **Nesting.** Facts read off the rendered question (`disclosed_facts`: `evidence` gives co-movement and direction; `chemistry.coupling` gives co-movement, direction, driver, mechanism, lever, clean lever) must equal the facts the oracle claims (`epistemic_access.disclosed`, or the level-2 set for a told `phase1_pressure` variant). A told arm's facts strictly contain its `partner`'s, and a level-0 arm equals the dial-absent world.
- **Judge** (`--judge`, live, spends). `entailment_judge` is an `LLMOp` over `{"briefing", "question"}` with the judge context marker, replying `{"answer": up|down|none|unstated}`; `judge_arms` compares each answer to the generator-held truth (`EntailmentProbe.expect`). Tests use fake providers only.

## Registry

`DISCLOSURE_REGISTRY` holds, per drafter with told variants, its arms and probes: `phase1_pressure` (coupling told/withheld, down told/withheld, `describe_the_link`, the `epistemic_access` ladder on `coupling_withheld`), `pressure` and `pressure_w2` (the ladder at `pi = 0.5`). The probes are the M3 coupling probe (`co_movement`), the coupled lever's effect on the tracked pool (`lever`), and the other lever's (`clean_lever`). A test holds every drafter head with an `epistemic_access` dial to having an entry.

## CLI

```text
bio brief-check DRAFTER [DRAFTER ...]   weak check + nesting, seeds 0..2
bio brief-check all                     every registered drafter
bio brief-check DRAFTER --seeds N       seeds 0..N-1
bio brief-check DRAFTER --judge         also the judge (seeds default 1)
```

Exit 1 when any arm fails. `--model` picks the judge model (default the pinned model).

## Limits

The weak form is lexical: it proves the disclosure *mentions* each quantity, not that it relates them correctly; that is the judge's job. W2's custodial readout is named by no told claim, so no probe asks about it.
