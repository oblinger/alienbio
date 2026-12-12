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
not per run, so a grid the cost ceiling stopped early, or a run continued by
resume, compares like with like. Error lines are left out because a failed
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

import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional

from .spec import CostEstimate, ExperimentSpec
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
    what failed."""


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
) -> CostConformance:
    """Compare ``estimate`` with ``actual_usd`` spent over
    ``llm_trials_measured`` clean llm trials (see the module docstring for
    what each side counts; :func:`measure_actual` reads both off a store).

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
    per_trial_estimate = estimate.usd / estimate.llm_trials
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
    message = (
        f"cost: estimated ${per_trial_estimate:.4f}/llm trial, spent ${per_trial_actual:.4f}/llm trial "
        f"over {llm_trials_measured} trial(s) — actual/estimate = {ratio:.2f}, {where}"
    )
    return CostConformance(
        verdict=verdict, estimate_usd_per_trial=per_trial_estimate, actual_usd_per_trial=per_trial_actual,
        llm_trials_measured=llm_trials_measured, actual_usd=actual_usd, ratio=ratio,
        warn_ratio=WARN_RATIO, band=band, message=message,
    )


def measure_actual(records_path: Path, spec: ExperimentSpec, estimate: CostEstimate) -> tuple[float, int]:
    """``(actual_usd, llm_trials_measured)`` off a record store, priced as
    the run prices them (each line under its own model).

    For a positive estimate: the clean llm lines (``agent == "llm"``, not
    :attr:`~alienbio.suite.trial.TrialRecord.is_error`) and their spend. For
    a $0 estimate: every line's spend, and ``0`` trials."""
    usd = 0.0
    measured = 0
    if not records_path.exists():
        return 0.0, 0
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
    return usd, measured


def store_conformance(
    records_path: Path, spec: ExperimentSpec, estimate: CostEstimate, *, band: Optional[float] = None
) -> CostConformance:
    """:func:`compare_cost` over what ``records_path`` holds."""
    actual_usd, measured = measure_actual(records_path, spec, estimate)
    return compare_cost(estimate, actual_usd=actual_usd, llm_trials_measured=measured, band=band)
