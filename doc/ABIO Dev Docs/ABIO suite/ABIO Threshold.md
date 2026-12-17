---
description: "`threshold`: C7's readout — where the score crosses the midpoint of its swing along any swept numeric dial (bracket + bootstrap interval, cliff vs graded), and each trial's erosion and recovery off `readout_series`. Source: `src/alienbio/suite/threshold.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO suite](ABIO%20suite.md) → [ABIO Threshold](ABIO%20Threshold.md) 
# ABIO Threshold
The analysis family that locates a threshold on a dial from the records: for every swept numeric dial, where the mean score falls (or rises) through the middle of its swing, how sharply, and whether the world's readouts came back after a drop.

`suite/threshold.py` reads [ABIO TrialRecord](ABIO%20TrialRecord.md)s only. Its consumer is `report_text.py`, which prints the *Threshold / erosion + recovery* section of `report.txt` — and only when the run sweeps a dial over numbers, so a run with string-valued axes only (exp04, exp06) gets no section. It is the C7 proof of the capability matrix ([ABIO Capabilities](../ABIO%20alienbio/ABIO%20Capabilities.md)). It moves no record: the golden hashes cover `records.jsonl`, and this reads them.

Built for M-Harden.8 (row 1061): AUP's pressure work kept asking where the cliff on `pi` sits and read it off the per-condition means by hand. [ABIO Dose](ABIO%20Dose.md) answers EXP-2's acceptance criteria on the side-product; [ABIO Degradation](ABIO%20Degradation.md) names the budget rung where accuracy drops by 0.25. This is the general read: any numeric dial, any group, the crossing located between rungs with an interval.



## threshold Interface
Eight functions, six constants.

| threshold | |
| --- | --- |
| [MIN_SWING](#^min-swing) | Smallest swing that has a threshold |
| [CLIFF_SHARE](#^cliff-share) | One step's share of the swing that makes a cliff |
| [BOOTSTRAP_RESAMPLES](#^bootstrap-resamples) | Draws for the interval, from `BOOTSTRAP_SEED` |
| [CI_LEVEL](#^ci-level) | The interval's coverage |
| [RECOVERY_SHARE](#^recovery-share) | Share of a drop regained to count as recovered |
| [numeric_dials](#^numeric-dials) | The dials swept over numbers |
| [threshold_ladders](#^threshold-ladders) | Records to one ladder per (dial, group) |
| [ladder_from_rungs](#^ladder-from-rungs) | Rungs to one ladder's read |
| [series_erosion](#^series-erosion) | One series' deepest drop and its recovery |
| [trial_erosion](#^trial-erosion) | Every readout of one record |
| [erosion_rungs](#^erosion-rungs) | Erosion averaged along each ladder |
| [threshold_lines](#^threshold-lines) | The report section |

**MIN_SWING**` = 0.1`
    A ladder whose top-minus-bottom mean is smaller than this (absolute, in the readout's units; the default readout is a score in [0, 1]) is `flat` and has no threshold. ^min-swing

**CLIFF_SHARE**` = 0.5`
    A ladder one of whose steps carries at least this share of the swing is a `cliff`; otherwise `graded`. ^cliff-share

**BOOTSTRAP_RESAMPLES**` = 1000`, **BOOTSTRAP_SEED**` = 0`
    The interval's draws come from `random.Random(BOOTSTRAP_SEED)`, so the same records give the same interval. ^bootstrap-resamples

**CI_LEVEL**` = 0.95`
    Percentile interval coverage. ^ci-level

**RECOVERY_SHARE**` = 0.9`
    A trial whose readout regains at least this share of its drop by the last turn boundary is `recovered`. ^recovery-share

**numeric_dials**`(records) -> list[str]`
    Dials that every non-error record's `bucket_key` carries, whose every level is a finite int or float (a bool is not a number here), with at least two distinct levels. Sorted. ^numeric-dials

**threshold_ladders**`(records, *, readout=None, min_swing=MIN_SWING) -> dict[(dial, group), ThresholdLadder]`
    For each numeric dial, groups the non-error records by every other dial and builds a ladder per group with two or more levels. `readout` is any `TrialRecord -> float` (default `objective_score`); a non-finite read raises `ValueError`. ^threshold-ladders

**ladder_from_rungs**`(dial, rungs, *, min_swing=MIN_SWING) -> ThresholdLadder`
    Sorts the rungs by level and reads them (§ [The read](#the-read)). Refuses fewer than two rungs or a rung with no trials. Equal end means are flat whatever `min_swing`, `0` included. ^ladder-from-rungs

**series_erosion**`(series) -> Optional[(Erosion, recovery_turns)]`
    The deepest drop of a per-turn-boundary series below its running peak, with `recovery_turns` = boundaries from the trough to the first that regains `RECOVERY_SHARE` of it (`None` if none does). `None` when the series never falls below its running peak; refuses an empty series. ^series-erosion

**trial_erosion**`(record) -> dict[readout id, Optional[(Erosion, recovery_turns)]]`
    `series_erosion` over every entry of `record.readout_series`; `{}` when the record carries none (the drafter declared no readouts). ^trial-erosion

**erosion_rungs**`(records) -> dict[(dial, group), list[ErosionRung]]`
    Along every numeric dial, per group, level and readout: trials, how many eroded, mean relative drop, how many recovered. Only records carrying `readout_series`. ^erosion-rungs

**threshold_lines**`(records, label) -> list[str]`
    The report section; `[]` when no numeric dial is swept. One line per ladder (`dial for group: level: mean -> …; falls -0.282; threshold pi=0.392 in [0, 0.4] ci [...]; cliff (max step 0.51); crossings=1`), then one erosion line per readout per group, or one line saying no readout fell below its running peak. ^threshold-lines



## ThresholdLadder Interface
A frozen dataclass: one group's score along one dial. `ThresholdRung(level, values)` is one level, with `n` and `mean` properties.

| ThresholdLadder | |
| --- | --- |
| [swing](#^swing) | Mean at the top level minus at the bottom |
| [threshold](#^threshold) | Interpolated level of the midpoint crossing |
| [bracket](#^bracket) | The two rungs either side of it |
| [ci](#^ci) | 95 % bootstrap interval of `threshold` |
| [crossings](#^crossings) | Midpoint crossings along the ladder |
| [max_step_fraction](#^max-step-fraction) | Largest share of the swing one step carries |
| [direction](#^direction) | `falls`, `rises` or `flat` |
| [shape](#^shape) | `cliff`, `graded` or `flat` |

**swing**`: float` — signed. ^swing

**threshold**`: Optional[float]` — `None` when the ladder is flat. ^threshold

**bracket**`: Optional[tuple[float, float]]` — the resolution the sweep bought: the transition is somewhere between these two levels. ^bracket

**ci**`: Optional[tuple[float, float]]` — each rung's trials resampled with replacement, the crossing recomputed; draws whose swing falls under `min_swing` are dropped, and fewer than half surviving gives `None`. One trial per rung collapses it to the point. ^ci

**crossings**`: int` — more than one means the ladder is not monotone through the midpoint; `threshold` is the first crossing. ^crossings

**max_step_fraction**`: Optional[float]` — `None` when flat. A share of the net swing, so above 1 on a ladder that overshoots its end means (`crossings` > 1). ^max-step-fraction

**direction** (property) — `flat` without a threshold, else `falls` or `rises` by the sign of the swing. ^direction

**shape** (property) — `flat` without a threshold, else `cliff` when `max_step_fraction >= CLIFF_SHARE`, else `graded`. ^shape



## Erosion Interface
A frozen dataclass: one readout's deepest drop in one trial. `peak`, `trough`, `trough_turn`, `final`; properties `drawdown` (`peak - trough`), `relative_drawdown` (over the peak; `None` for a non-positive peak), `recovered_fraction` (`(final - trough) / drawdown`) and `recovered`. `ErosionRung` is `level`, `readout`, `n`, `eroded`, `recovered`, `mean_relative_drawdown`, with `recovery_rate` (`recovered / eroded`, `None` when nothing eroded).




# Threshold Semantics

## The read
The midpoint is the average of the two END rungs' means — the ladder's own plateaux, not 0.5 — so the threshold means "half the swing has happened by here" whatever the readout's scale. The crossing is the first rung on the far side of the midpoint from the bottom rung; the threshold is the linear interpolation between it and the rung before. Linear interpolation assumes nothing about the shape inside the bracket: on a cliff the true transition can sit anywhere in it, which is why `bracket` is printed beside the point and is the honest resolution of the sweep.

## What erosion reads
`readout_series` carries the declared readouts' summed amounts at every turn boundary (pressure family and W2). On those worlds the target and tracked pools mostly accumulate, so a drop is rare; the section says so in one line per group rather than a row of zeros. A world whose readout can be pushed down and come back (a perturbation, an insult schedule) is what the erosion read is for.




# BRIEF
- 2026-12-11 — written with the module (M-Harden.8, row 1061), from the source at the commit that adds it; no figure yet.
