---
description: "`cost_conformance`: M-Harden.1's tripwire on the cost model — every finished run compares `estimate_cost`'s dollars per llm trial with what its store actually spent per clean llm trial, stamps `cost_conformance` on the manifest, says so beyond 1.5x, and refuses beyond `--cost-band`. Source: `src/alienbio/suite/cost_conformance.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO suite](ABIO%20suite.md) → [ABIO CostConformance](ABIO%20CostConformance.md) 
# ABIO CostConformance
The check that holds `estimate_cost`, the number an operator plans a sweep and sets a ceiling against, to what a run actually spent.

![ABIO CostConformance](ABIO%20CostConformance.svg) 
*What is compared* is the topic behind both inputs; *A $0 estimate* and *Nothing to compare* are the two verdicts off the ratio line.

`run_experiment` calls [store_conformance](#^store-conformance) once a run finishes (fresh or resumed), after `usage_totals` and before the last manifest write, so `manifest.json` carries `cost_conformance` ([ABIO Store](ABIO%20Store.md) § The manifest). A `warn` goes to the run's `notes` callback, which `bio suite run` and `bio suite resume` both print without `-v`. A `fail` raises [CostBandError](#^cost-band-error) after `map.json`, `report.txt` and the key figure are written; `bio suite run --cost-band X` ([ABIO SuiteCmd](../ABIO%20alienbio/ABIO%20SuiteCmd.md)) turns that into exit 1, after printing any early stop and the error census from the map the exception carries (`rmap`). A run that raised mid-grid stamps nothing. The estimate is `estimate_cost(spec)`, the one the manifest pinned at start ([ABIO ExperimentSpec](ABIO%20ExperimentSpec.md)). Tests: `tests/suite/test_cost_conformance.py`, plus the golden run, which runs every catalog experiment at `cost_band=1.0`.



## cost_conformance Interface
Four functions, a dataclass, an exception and one constant.

| cost_conformance | |
| --- | --- |
| [WARN_RATIO](#^warn-ratio) | Beyond it, say so |
| [CostConformance](#^cost-conformance) | The stamped comparison |
| [CostBandError](#^cost-band-error) | Outside the band |
| [validate_cost_band](#^validate-cost-band) | A band is a ratio >= 1 |
| [compare_cost](#^compare-cost) | The verdict from two sides |
| [measure_actual](#^measure-actual) | The actual side, off a store |
| [store_conformance](#^store-conformance) | Both, over a store |

**WARN_RATIO**` = 1.5`
    `actual / estimate` above it, or below its inverse, is a `warn`. Never a refusal. ^warn-ratio

**CostConformance**`(verdict, estimate_usd_per_trial, actual_usd_per_trial, llm_trials_measured, actual_usd, ratio, warn_ratio, band, message)`
    Frozen. `verdict` is `ok`, `warn`, `fail`, `zero` or `unmeasured`. `to_dict()` is the manifest form; an infinite `ratio` is written `"inf"` so the manifest stays strict JSON. ^cost-conformance

**CostBandError**`(ValueError)`
    Raised by `run_experiment` on a `fail`, last. The message is the comparison's, plus whether the run finished or its cost ceiling stopped it (after how many of the planned trials), where the outputs are and what to change: `expected_prompt_tokens`, `expected_output_tokens`, `expected_cache_hit_rate`, or the band. A `ValueError`, so the CLI's one handler prints it and exits 1. ^cost-band-error

**validate_cost_band**`(band: Any) -> float`
    A finite number >= 1, as a float. `1.0` demands an exact match. A bool, a string, NaN, infinity or anything below 1 raises `ValueError` naming "cost band". `run_experiment` checks its `cost_band` with it before preflight, so a bad band refuses before anything is created. ^validate-cost-band

**compare_cost**`(estimate: CostEstimate, *, actual_usd: float, llm_trials_measured: int, band: Optional[float] = None, landed_mix: float = 1.0) -> CostConformance`
    § [The verdict](#the-verdict). `landed_mix` scales the estimate per trial to the cells that landed. ^compare-cost

**measure_actual**`(records_path: Path, spec: ExperimentSpec, estimate: CostEstimate) -> tuple[float, int, float]`
    `(actual_usd, llm_trials_measured, landed_mix)`. Each line is priced as the run prices it, by `store._usage_usd` under the line's own `model`. On a positive estimate, only lines with `agent == "llm"` that are not `is_error` count. `landed_mix` is the measured lines' cells' mean per-trial estimate over the planned llm cells' (§ [What is compared](#what-is-compared)); a measured line lacking an axis level raises `ValueError`. On a $0 estimate, every line's usage counts, the trial count is 0 and the mix 1.0. A missing file is `(0.0, 0, 1.0)`. ^measure-actual

**store_conformance**`(records_path, spec, estimate, *, band=None) -> CostConformance`
    `compare_cost` over `measure_actual`. ^store-conformance




# CostConformance Semantics

## What is compared
Dollars per llm trial on both sides. The estimate side is `estimate.usd / estimate.llm_trials`. The actual side is the priced usage of the clean llm lines in `records.jsonl`, divided by how many there are. The estimate side is then weighted to the cells that landed: scaled by the mean per-trial estimate of the measured lines' own cells over the mean of the planned llm cells', each cell priced by `estimate_cost` with every axis pinned to its level (on an unvalidated copy: a design's grid-wide rules do not hold for one cell). Landed cells priced at $0 give `unmeasured`. The check runs after the finished manifest and the report are written, then stamps the manifest. A full grid scales by exactly 1. So a grid the ceiling stopped early, or one a resume continued, compares like with like even when its landed cells cost differently from the planned mix (a `model` or `memory` axis); the message then says "weighted to the landed cells". A resume's reused lines count, because the store on disk is what is read; lines a resume moved to `records.retried.jsonl` do not.

Error lines are excluded because a failed call's spend is truncated (a 401 spends $0) and would read the model low. A trial that aborted (`token_ceiling`, `parse_exhausted`) is a real trial and counts.

## The verdict
`ratio = actual / estimate`, and the band is symmetric: 0.4 is as far out as 2.5. Outside `band` is `fail`. Otherwise, outside `WARN_RATIO` is `warn`, else `ok`. A band tighter than 1.5 fails before it would warn.

## A $0 estimate
A spec with no llm arm is estimated $0, so there is no per-trial estimate to divide by. The actual side becomes the whole store's priced usage. $0 spent is an exact match: `ratio = 1.0`, verdict `zero`, inside every band. Any spend is `ratio = inf`: a `warn` with no band, a `fail` with one, because some agent the estimate does not price reported provider usage.

## Nothing to compare
A positive estimate with no clean llm line (every live trial errored) has no actual per trial. The verdict is `unmeasured`, with no ratio, and it never warns or fails.

## What it found
The first pass over the recorded live runs found the estimator reading high, never low: 2.5-3.5x on every run. Re-estimated with today's `estimate_cost`, 70 of AUP's run manifests read 0.15-1.08 actual/estimate (a 12-turn, memory-6, four-probe pressure arm: $0.90 estimated, $0.35-0.36 spent). The two catalog live specs read 0.29 and 0.35. Calls per trial match (60 estimated, 57 measured). The tokens per call do not: `expected_prompt_tokens = 1500` plus P/2 of history per remembered turn prices about 6k input tokens a call, where about 2.5k were measured, and `expected_output_tokens = 300` against about 120. The matrix test pins this as a strict xfail (`test_a_live_spec_s_estimate_is_within_the_warning_ratio_of_its_recorded_actual`), which flips to XPASS when the estimator is recalibrated. Beside it, `..._is_never_below_its_recorded_actual` holds today: the estimate errs in the safe direction.




# BRIEF
- 2026-12-11 — written with the module (M-Harden.1, row 1054, H6 of the Hardening Proposal). Actuals measured from the two recorded catalog live runs and AUP's run manifests (records priced through today's table, no spend).
