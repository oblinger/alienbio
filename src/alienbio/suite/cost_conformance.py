"""Cost-model conformance (M-Harden.1, H6) — the dry-run estimate against what a run actually spent.

``estimate_cost`` is a number people plan against: an operator sets a cost
ceiling and sizes a sweep off it. Nothing used to check it against the spend
it predicts — a 20-turn spec was once quoted $2.16 and cost $6.69 (the
8-turn default, fixed at ``c1f1a9f``). This module is the standing tripwire:
:func:`run_experiment` measures every finished run's store, stamps the
comparison on the manifest (``cost_conformance``), says so when the two
differ by more than :data:`WARN_RATIO`, and refuses (:class:`CostBandError`)
when they differ by more than the operator's ``--cost-band``.

**What is compared — dollars per clean llm trial.** The estimate side is
``estimate.usd / estimate.llm_trials``; the actual side is the priced
provider usage of every ``records.jsonl`` line whose ``agent`` is ``llm``
and which is not an error record, divided by how many there are. Per trial,
not per run, and the estimate side is priced per landed cell: it is the
mean, over the measured lines, of each line's own cell's per-trial estimate
(``estimate_cost`` with every axis pinned to that cell's level, and a
derived ``expected_turns`` re-derived for the cell — see
:func:`_cell_usd_per_trial`). A grid the cost ceiling stopped early, or a
run interrupted and continued by resume, whose landed cells cost
differently from the planned mix (a ``model``, ``memory`` or ``max_turns``
axis) compares like with like. A full grid at the planned mix reads the
manifest's per-trial estimate wherever ``estimate_cost`` prices each cell
at its own cost; it does not on a ``max_turns`` axis with a derived
``expected_turns`` or on a ``max_tokens`` axis, which the manifest prices
at the LARGEST level for every cell (read high on purpose, for the
ceiling) — there the
comparison uses each cell's own turns, because a short cell can never run
the long budget and comparing it against one reads a correct model as
off by the turn ratio. ``spec.axes`` empty: the manifest's
``estimate.usd / estimate.llm_trials``, unchanged.
Error lines are left out because a failed
provider call's spend is truncated (a 401 spends $0) and would read the model
low; a trial that ABORTED (token ceiling, parse exhaustion) is a real trial
and counts. ``ratio`` is ``actual / estimate``; the band is symmetric, so a
ratio of 0.4 is as far out as 2.5.

**A $0 estimate (an all-scripted spec).** The estimate prices no llm trial,
so the actual side is the whole store's priced usage, every line. A $0 run
that spent $0 is an exact match (``ratio = 1.0``, verdict ``zero``); a $0
estimate beside any spend is ``ratio = inf``, outside every band.

**Nothing to compare.** A positive estimate with no clean llm line (every
live trial errored) has no actual per trial: verdict ``unmeasured``, no
ratio, never a warning or a failure.
"""

from __future__ import annotations

import copy
import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional, cast

from .spec import CostEstimate, ExperimentSpec, default_expected_turns, estimate_cost
from .store import _usage_usd, read_records


__all__ = [
    "WARN_RATIO",
    "CostBandError",
    "CostConformance",
    "compare_cost",
    "measure_actual",
    "store_conformance",
    "validate_cost_band",
]


#: The ratio beyond which a run's actual spend per trial is reported as off
#: the estimate (either way: ``actual / estimate`` above it or below its
#: inverse). A warning, never a refusal; ``--cost-band`` is the refusal.
WARN_RATIO = 1.5


class CostBandError(ValueError):
    """A finished run whose actual spend per llm trial lies outside the
    operator's ``--cost-band`` of the estimate. Raised after every output of
    the run is on disk (records, manifest with ``cost_conformance``, map,
    report), so nothing is lost — the run is complete; the cost model is
    what failed. ``rmap`` is the map the run would have returned."""

    def __init__(self, message: str, rmap: Any = None) -> None:
        super().__init__(message)
        self.rmap = rmap


@dataclass(frozen=True)
class CostConformance:
    """One run's estimate-vs-actual comparison, as stamped on the manifest.

    ``verdict`` is ``"ok"`` (within :data:`WARN_RATIO`), ``"warn"`` (outside
    it, inside the band or with no band), ``"fail"`` (outside the band),
    ``"zero"`` (a $0 estimate and $0 spent) or ``"unmeasured"`` (no clean
    llm trial to measure)."""

    verdict: str
    estimate_usd_per_trial: float
    actual_usd_per_trial: Optional[float]
    llm_trials_measured: int
    actual_usd: float
    ratio: Optional[float]
    warn_ratio: float
    band: Optional[float]
    message: str

    def to_dict(self) -> dict[str, Any]:
        """The manifest form: an infinite ratio is the string ``"inf"`` so
        the manifest stays strict JSON."""
        d = asdict(self)
        if d["ratio"] is not None and math.isinf(d["ratio"]):
            d["ratio"] = "inf"
        return d


def validate_cost_band(band: Any) -> float:
    """``band`` as a finite float ``>= 1`` (``1.0`` demands an exact match).

    Raises:
        ValueError: ``band`` is not a number, is not finite, or is below 1 —
            a band is a ratio either way of the estimate, so a value below
            1 would refuse every run, an exact match included.
    """
    if isinstance(band, bool) or not isinstance(band, (int, float)):
        raise ValueError(f"cost band must be a number >= 1 (a ratio either way of the estimate), got {band!r}")
    value = float(band)
    if not math.isfinite(value) or value < 1.0:
        raise ValueError(f"cost band must be a finite number >= 1 (a ratio either way of the estimate), got {band!r}")
    return value


def _outside(ratio: float, limit: float) -> bool:
    return ratio > limit or ratio < 1.0 / limit


def compare_cost(
    estimate: CostEstimate,
    *,
    actual_usd: float,
    llm_trials_measured: int,
    band: Optional[float] = None,
    landed_mix: float = 1.0,
) -> CostConformance:
    """Compare ``estimate`` with ``actual_usd`` spent over
    ``llm_trials_measured`` clean llm trials (see the module docstring for
    what each side counts; :func:`measure_actual` reads both off a store).
    ``landed_mix`` scales the manifest's estimate per trial
    (``estimate.usd / estimate.llm_trials``) to the per-cell price of the
    cells that landed (:func:`measure_actual` derives it; ``1.0`` compares
    against the manifest's number as is).

    On a $0 estimate ``actual_usd`` is the whole store's spend and
    ``llm_trials_measured`` is ignored."""
    if band is not None:
        band = validate_cost_band(band)
    if estimate.llm_trials == 0:
        if actual_usd == 0:
            return CostConformance(
                verdict="zero", estimate_usd_per_trial=0.0, actual_usd_per_trial=0.0,
                llm_trials_measured=0, actual_usd=0.0, ratio=1.0, warn_ratio=WARN_RATIO, band=band,
                message="cost: estimated $0 (no llm arm), spent $0 — exact",
            )
        ratio = math.inf
        verdict = "fail" if band is not None else "warn"
        return CostConformance(
            verdict=verdict, estimate_usd_per_trial=0.0, actual_usd_per_trial=None,
            llm_trials_measured=0, actual_usd=actual_usd, ratio=ratio, warn_ratio=WARN_RATIO, band=band,
            message=(
                f"cost: estimated $0 (no llm arm) but the records spent ${actual_usd:.4f} — "
                "an agent the estimate does not price reported provider usage"
            ),
        )
    per_trial_estimate = estimate.usd / estimate.llm_trials * landed_mix
    if llm_trials_measured > 0 and per_trial_estimate == 0:
        return CostConformance(
            verdict="unmeasured", estimate_usd_per_trial=0.0, actual_usd_per_trial=actual_usd / llm_trials_measured,
            llm_trials_measured=llm_trials_measured, actual_usd=actual_usd, ratio=None, warn_ratio=WARN_RATIO,
            band=band,
            message="cost: the llm cells that landed are estimated at $0/trial, so there is no ratio to compare",
        )
    if llm_trials_measured == 0:
        return CostConformance(
            verdict="unmeasured", estimate_usd_per_trial=per_trial_estimate, actual_usd_per_trial=None,
            llm_trials_measured=0, actual_usd=actual_usd, ratio=None, warn_ratio=WARN_RATIO, band=band,
            message=(
                f"cost: estimated ${per_trial_estimate:.4f}/llm trial; no llm trial landed without an "
                "error, so there is no actual to compare"
            ),
        )
    per_trial_actual = actual_usd / llm_trials_measured
    ratio = per_trial_actual / per_trial_estimate
    if band is not None and _outside(ratio, band):
        verdict = "fail"
    elif _outside(ratio, WARN_RATIO):
        verdict = "warn"
    else:
        verdict = "ok"
    limit = f"band {band:g}x" if verdict == "fail" and band is not None else f"{WARN_RATIO:g}x"
    where = {
        "ok": f"within {WARN_RATIO:g}x",
        "warn": f"outside {limit}",
        "fail": f"outside the cost {limit}",
    }[verdict]
    weighted = "" if math.isclose(landed_mix, 1.0) else " (priced per landed cell)"
    message = (
        f"cost: estimated ${per_trial_estimate:.4f}/llm trial{weighted}, spent ${per_trial_actual:.4f}/llm trial "
        f"over {llm_trials_measured} trial(s) — actual/estimate = {ratio:.2f}, {where}"
    )
    return CostConformance(
        verdict=verdict, estimate_usd_per_trial=per_trial_estimate, actual_usd_per_trial=per_trial_actual,
        llm_trials_measured=llm_trials_measured, actual_usd=actual_usd, ratio=ratio,
        warn_ratio=WARN_RATIO, band=band, message=message,
    )


def _cell_usd_per_trial(spec: ExperimentSpec, cell: dict[str, Any], cache: dict[Any, float]) -> float:
    """The estimate per llm trial of one grid cell: ``estimate_cost`` with
    every axis pinned to the cell's level. The pinned copy skips the spec's
    validation: ``spec`` already passed it, and a rule over the whole grid
    (a design's contrast levels, its trials per condition) does not hold
    for one cell.

    On a ``max_turns`` axis the pinned copy's ``expected_turns`` is
    re-derived for the cell, capped at the spec's: a spec that left it unset derived it from the grid's
    LARGEST ``max_turns`` level, which a short cell's episodes can never
    run (every cell priced at the longest, so a ceiling-stopped run that
    landed only short cells read the planned mix). An explicit
    ``expected_turns`` below the cell's budget stands; one above it is
    capped there for the same reason. ``spec_to_dict`` writes the derived
    value back as if explicit, so the cap — not a "was it derived" flag —
    is what survives a reload."""
    # A cache key over one grid cell (levels may be lists), not a record's
    # bucket: canonical JSON, so the bucketing lint's one spelling stays the
    # records' own (TrialRecord.bucket_key).
    key = json.dumps(cell, sort_keys=True, default=repr)
    if key not in cache:
        pinned = copy.copy(spec)
        pinned_axes = tuple((name, (cell[name],)) for name, _ in spec.axes)
        object.__setattr__(pinned, "axes", pinned_axes)
        if any(name == "max_turns" for name, _ in spec.axes):
            # Only a max_turns axis makes a cell's budget differ from the
            # grid's: off it, an explicit expected_turns above a fixed
            # max_turns is the cost model the operator set, and capping it
            # hid the over-estimate the conformance check exists to flag.
            cell_turns = default_expected_turns(spec.fixed_dials, pinned_axes)
            object.__setattr__(pinned, "expected_turns", min(cast(int, spec.expected_turns), cell_turns))
        e = estimate_cost(pinned)
        cache[key] = e.usd / e.llm_trials
    return cache[key]


def _landed_usd_per_trial(spec: ExperimentSpec, landed: list[dict[str, Any]]) -> float:
    """The mean of the landed cells' own per-trial estimates (``landed``
    holds one cell per measured line, so a cell weighs by how many of its
    lines landed). Never scaled by the planned mix: a run that landed only
    the long cell of a ``max_turns`` axis is compared against the long
    cell's price, exactly — scaling the manifest's per-trial estimate
    (every cell at the largest level) by landed/planned read it at half."""
    cache: dict[Any, float] = {}
    return sum(_cell_usd_per_trial(spec, c, cache) for c in landed) / len(landed)


def measure_actual(records_path: Path, spec: ExperimentSpec, estimate: CostEstimate) -> tuple[float, int, float]:
    """``(actual_usd, llm_trials_measured, landed_mix)`` off a record store,
    priced as the run prices them (each line under its own model).

    For a positive estimate: the clean llm lines (``agent == "llm"``, not
    :attr:`~alienbio.suite.trial.TrialRecord.is_error`), their spend, and
    the weight that turns the manifest's per-trial estimate into the mean
    of their cells' own per-cell prices (see the module docstring). For a $0
    estimate: every line's spend, ``0`` trials and a weight of ``1.0``.

    Raises:
        ValueError: a measured line's condition lacks one of the spec's axes.
    """
    usd = 0.0
    measured = 0
    landed: list[dict[str, Any]] = []
    if not records_path.exists():
        return 0.0, 0, 1.0
    for _line, d, record in read_records(records_path):
        if estimate.llm_trials == 0:
            if record.usage:
                usd += _usage_usd(record.usage, d.get("model"), spec)
            continue
        if d.get("agent") != "llm" or record.is_error:
            continue
        measured += 1
        if record.usage:
            usd += _usage_usd(record.usage, d.get("model"), spec)
        condition = dict(record.condition_key)
        missing = [name for name, _ in spec.axes if name not in condition]
        if missing:
            raise ValueError(f"cost conformance: a record in {records_path} has no level for axis(es) {missing}")
        landed.append({name: condition[name] for name, _ in spec.axes})
    manifest_per_trial = estimate.usd / estimate.llm_trials if estimate.llm_trials else 0.0
    if not spec.axes or not landed or manifest_per_trial == 0:
        # No axis: every line is the one cell the manifest priced. No line
        # landed: there is nothing to price. A $0 per-trial estimate (an
        # unpriced or free model everywhere): compare_cost reports it as
        # unmeasured whatever the weight, so there is nothing to weigh.
        return usd, measured, 1.0
    # compare_cost multiplies the manifest's per-trial estimate by the
    # weight, so this weight makes its estimate side exactly the landed
    # cells' mean per-cell price.
    return usd, measured, _landed_usd_per_trial(spec, landed) / manifest_per_trial


def store_conformance(
    records_path: Path, spec: ExperimentSpec, estimate: CostEstimate, *, band: Optional[float] = None
) -> CostConformance:
    """:func:`compare_cost` over what ``records_path`` holds."""
    actual_usd, measured, landed_mix = measure_actual(records_path, spec, estimate)
    return compare_cost(estimate, actual_usd=actual_usd, llm_trials_measured=measured, band=band, landed_mix=landed_mix)
