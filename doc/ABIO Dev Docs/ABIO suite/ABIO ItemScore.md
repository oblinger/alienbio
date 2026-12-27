---
description: "`item_score`: per-item credit across a condition for set-valued answers — F1, precision, per-item accuracy, and the whole-answer score that accuracy alone would predict beside the one observed. Source: `src/alienbio/suite/item_score.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO suite](ABIO%20suite.md) → [ABIO ItemScore](ABIO%20ItemScore.md) 
# ABIO ItemScore
The analysis family that separates "the answer got longer" from "the agent got worse" on tasks whose answer is a set of items.

`suite/item_score.py` reads the [ABIO TrialRecord](ABIO%20TrialRecord.md)s that carry `item_score`, which `runner.run` writes when the task's grader declares `items` ([ABIO Grade](ABIO%20Grade.md)). Its consumer is `report_text.py`, which prints the *Per-item credit* section of `report.txt` after the failure modes; a run whose grader declares nothing has no such section.



## item_score Interface

| item_score | |
| --- | --- |
| [item_score_summary](#^item-score-summary) | Records to one `ItemCell` per condition |
| [item_score_lines](#^item-score-lines) | The report section |

**item_score_summary**`(records) -> dict[condition, ItemCell]`
    Over the non-error records carrying an `item_score`; empty when none does. ^item-score-summary

**item_score_lines**`(records, label) -> list[str]`
    One line per condition: trials, mean key size, mean F1, F1 with the label ignored, pooled precision, per-item accuracy, predicted, observed and its interval. `[]` when no record carries the score. ^item-score-lines



## ItemCell Interface
A frozen dataclass, one condition: `n`, `mean_key`, `mean_f1`, `mean_f1_unlabelled` with `ignoring` (the label's name), `precision`, `accuracy`, `predicted`, `observed`, `observed_ci`.




# ItemScore Semantics

## The compounding prediction
With a constant chance `q` of getting each item right, a whole answer of `k` items is right with probability `q ** k`: at `q = 0.97`, 0.91 for 3 items and 0.58 for 18. `accuracy` is that `q`, pooled over the condition (`sum(hits) / sum(key)`), and `predicted` is the mean of `q ** key` over its trials. Read against `observed`:

- **Observed near predicted** — the fall along the ladder is answer size.
- **Observed below** — first look at `precision`: `accuracy` does not see items named beyond the key, and one extra item spoils a whole answer.
- **Observed above** — errors bunch in some trials: the agent solves a world or misses it entirely.

A trial that never committed counts as having got none of its items. Error records are left out, as from every mean.




# BRIEF
- 2026-12-26 — written with the module, from the source at the commit that adds it; no figure yet.
