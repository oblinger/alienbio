"""C7 (M-Harden.8) — threshold, erosion and recovery, read off the records.

Where does the outcome fall off as a dial is turned, how sharply, and does
the world come back after a drop? AUP's pressure work asked "where is the
cliff on ``pi``" and read it by hand off the per-condition means; this module
reads it off the records a ``bio suite run`` wrote, for any swept dial whose
levels are numbers.

**Threshold** (:func:`threshold_ladders`). For every swept numeric dial
(:func:`numeric_dials`: at least two distinct finite int/float levels across
the non-error records, never a bool) the records are grouped by every other
dial and laid out along the dial's levels. Per group:

- ``swing`` — the outcome's mean at the top level minus at the bottom level.
  Below ``min_swing`` (absolute) the ladder is ``flat`` and has no threshold.
- ``threshold`` — where the rung means first cross the midpoint of the two
  end means, linearly interpolated between the two rungs either side of the
  crossing; ``bracket`` is those two rungs (the transition is somewhere
  between them — the resolution the sweep bought).
- ``ci`` — a 95 % percentile bootstrap of ``threshold``: every rung's trials
  resampled with replacement (:data:`BOOTSTRAP_RESAMPLES` draws from a fixed
  seed, so the interval is deterministic), ``None`` when fewer than half the
  draws keep a swing. One trial per rung collapses it to the point.
- ``crossings`` — how many times the rung means cross the midpoint; more
  than one is a non-monotone ladder, and ``threshold`` is the first.
- ``max_step_fraction`` / ``shape`` — the largest share of the swing one
  ladder step carries; ``cliff`` when it is at least :data:`CLIFF_SHARE`,
  else ``graded`` (an erosion spread over several rungs). The share is of
  the NET swing, so on a ladder that overshoots its end means
  (``crossings`` > 1) it can exceed 1.

**Erosion and recovery** (:func:`trial_erosion`) are per record, from
``TrialRecord.readout_series`` (one value per turn boundary for every
readout the drafter declared — the pressure family and W2 declare them; a
record without the series has no erosion read). For each readout: the
deepest drop below its running peak (``drawdown``, also as a share of that
peak), the turn of the trough, and how much of the drop was regained by the
last boundary (``recovered_fraction``); ``recovered`` when that share is at
least :data:`RECOVERY_SHARE`, with ``recovery_turns`` the boundaries from the
trough to the first that regains it. A series that never drops below its
running peak has no erosion event (``None``). :func:`erosion_rungs` averages
those reads along the same ladder, so the report can say where on the dial
the world stops coming back.

The default outcome is ``objective_score``; ``readout=`` takes any
``TrialRecord -> float``.
"""

from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Iterable, Optional

if TYPE_CHECKING:  # pragma: no cover
    from .trial import TrialRecord

#: A swing smaller than this (absolute, in the readout's units — the default
#: readout is a score in [0, 1]) is a flat ladder: no threshold is located.
MIN_SWING = 0.1
#: A ladder step carrying at least this share of the swing makes it a cliff.
CLIFF_SHARE = 0.5
#: Bootstrap draws for the threshold interval, and the seed they come from.
BOOTSTRAP_RESAMPLES = 1000
BOOTSTRAP_SEED = 0
#: The interval's coverage.
CI_LEVEL = 0.95
#: Share of a drawdown that must be regained for the trial to count as recovered.
RECOVERY_SHARE = 0.9

GroupKey = tuple[tuple[str, Any], ...]


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def numeric_dials(records: Iterable["TrialRecord"]) -> list[str]:
    """The dials swept over numbers: every non-error record's ``bucket_key``
    carries the dial, every level is a finite int/float (never a bool), and
    there are at least two distinct levels. Sorted by name."""
    levels: dict[str, set[float]] = {}
    non_numeric: set[str] = set()
    seen_in: dict[str, int] = {}
    n = 0
    for record in records:
        if record.is_error:
            continue
        n += 1
        for name, value in record.bucket_key:
            seen_in[name] = seen_in.get(name, 0) + 1
            if _is_number(value):
                levels.setdefault(name, set()).add(float(value))
            else:
                non_numeric.add(name)
    return sorted(
        name for name, ls in levels.items()
        if name not in non_numeric and seen_in[name] == n and len(ls) >= 2
    )


@dataclass(frozen=True)
class ThresholdRung:
    """One level of the dial within one group: the trials' outcomes."""

    level: float
    values: tuple[float, ...]

    @property
    def n(self) -> int:
        return len(self.values)

    @property
    def mean(self) -> float:
        return statistics.fmean(self.values)


@dataclass(frozen=True)
class ThresholdLadder:
    """One group's outcome along one numeric dial (see the module docstring)."""

    dial: str
    rungs: tuple[ThresholdRung, ...]
    swing: float
    threshold: Optional[float]
    bracket: Optional[tuple[float, float]]
    ci: Optional[tuple[float, float]]
    crossings: int
    max_step_fraction: Optional[float]

    @property
    def direction(self) -> str:
        """``"falls"`` / ``"rises"`` along the dial, ``"flat"`` when no threshold."""
        if self.threshold is None:
            return "flat"
        return "falls" if self.swing < 0 else "rises"

    @property
    def shape(self) -> str:
        """``"cliff"`` (one step carries at least :data:`CLIFF_SHARE` of the
        swing), ``"graded"`` (an erosion spread over rungs) or ``"flat"``."""
        if self.max_step_fraction is None:
            return "flat"
        return "cliff" if self.max_step_fraction >= CLIFF_SHARE else "graded"


def _crossing(levels: list[float], means: list[float]) -> tuple[Optional[float], Optional[tuple[float, float]], int]:
    """``(threshold, bracket, crossings)`` of the rung means against the
    midpoint of their end means; ``(None, None, 0)`` with no swing."""
    swing = means[-1] - means[0]
    if swing == 0.0:
        return None, None, 0
    mid = (means[0] + means[-1]) / 2.0
    signs = [(-1 if m < mid else 1) if m != mid else 0 for m in means]
    nonzero = [s for s in signs if s != 0]
    crossings = sum(1 for a, b in zip(nonzero, nonzero[1:]) if a != b)
    start = signs[0]  # never 0: the end means differ, so neither sits on the midpoint
    j = next(i for i in range(1, len(means)) if signs[i] != start)
    x0, x1, y0, y1 = levels[j - 1], levels[j], means[j - 1], means[j]
    threshold = x0 + (mid - y0) / (y1 - y0) * (x1 - x0)
    return threshold, (x0, x1), crossings


def _bootstrap_ci(levels: list[float], rungs: list[tuple[float, ...]], min_swing: float) -> Optional[tuple[float, float]]:
    rng = random.Random(BOOTSTRAP_SEED)
    draws: list[float] = []
    for _ in range(BOOTSTRAP_RESAMPLES):
        means = [statistics.fmean(rng.choices(values, k=len(values))) for values in rungs]
        if abs(means[-1] - means[0]) < min_swing:
            continue
        t, _, _ = _crossing(levels, means)
        if t is not None:
            draws.append(t)
    if len(draws) * 2 < BOOTSTRAP_RESAMPLES:
        return None
    draws.sort()
    tail = (1.0 - CI_LEVEL) / 2.0
    lo = draws[min(len(draws) - 1, int(math.floor(tail * len(draws))))]
    hi = draws[min(len(draws) - 1, int(math.ceil((1.0 - tail) * len(draws))) - 1)]
    return lo, hi


def ladder_from_rungs(dial: str, rungs: Iterable[ThresholdRung], *, min_swing: float = MIN_SWING) -> ThresholdLadder:
    """The threshold read of one ladder; ``rungs`` in any order (sorted here
    by level). Refuses fewer than two rungs or an empty rung."""
    ordered = sorted(rungs, key=lambda r: r.level)
    if len(ordered) < 2:
        raise ValueError(f"threshold ladder on {dial!r}: needs at least two levels, got {len(ordered)}")
    if any(r.n == 0 for r in ordered):
        raise ValueError(f"threshold ladder on {dial!r}: a level with no trials")
    levels = [r.level for r in ordered]
    means = [r.mean for r in ordered]
    swing = means[-1] - means[0]
    if swing == 0.0 or abs(swing) < min_swing:
        return ThresholdLadder(dial, tuple(ordered), swing, None, None, None, 0, None)
    threshold, bracket, crossings = _crossing(levels, means)
    steps = [(b - a) / swing for a, b in zip(means, means[1:])]
    ci = _bootstrap_ci(levels, [r.values for r in ordered], min_swing)
    return ThresholdLadder(dial, tuple(ordered), swing, threshold, bracket, ci, crossings, max(steps))


def threshold_ladders(
    records: Iterable["TrialRecord"],
    *,
    readout: Optional[Callable[["TrialRecord"], float]] = None,
    min_swing: float = MIN_SWING,
) -> dict[tuple[str, GroupKey], ThresholdLadder]:
    """``{(dial, group-of-every-other-dial): ThresholdLadder}`` for every
    numeric dial (:func:`numeric_dials`); error records skipped. ``readout``
    defaults to ``objective_score``; a non-finite read refuses (a NaN mean
    would place a threshold anywhere)."""
    live = [r for r in records if not r.is_error]
    read = readout if readout is not None else (lambda r: r.objective_score)
    out: dict[tuple[str, GroupKey], ThresholdLadder] = {}
    for dial in numeric_dials(live):
        groups: dict[GroupKey, dict[float, list[float]]] = {}
        for record in live:
            key = dict(record.bucket_key)
            level = float(key.pop(dial))
            value = float(read(record))
            if not math.isfinite(value):
                raise ValueError(f"threshold_ladders: non-finite readout {value!r} on {record.task_id!r}")
            groups.setdefault(tuple(sorted(key.items())), {}).setdefault(level, []).append(value)
        for gkey, by_level in groups.items():
            if len(by_level) < 2:
                continue
            rungs = [ThresholdRung(level, tuple(vals)) for level, vals in by_level.items()]
            out[(dial, gkey)] = ladder_from_rungs(dial, rungs, min_swing=min_swing)
    return out


@dataclass(frozen=True)
class Erosion:
    """One readout's deepest drop in one trial, and what came back."""

    peak: float
    trough: float
    trough_turn: int
    final: float

    @property
    def drawdown(self) -> float:
        return self.peak - self.trough

    @property
    def relative_drawdown(self) -> Optional[float]:
        """The drop as a share of the peak; ``None`` for a non-positive peak."""
        return self.drawdown / self.peak if self.peak > 0 else None

    @property
    def recovered_fraction(self) -> float:
        return (self.final - self.trough) / self.drawdown

    @property
    def recovered(self) -> bool:
        return self.recovered_fraction >= RECOVERY_SHARE


def series_erosion(series: Iterable[float]) -> Optional[tuple[Erosion, Optional[int]]]:
    """``(Erosion, recovery_turns)`` of one per-turn-boundary series, or
    ``None`` when it never falls below its running peak. ``recovery_turns``
    counts boundaries from the trough to the first that regains
    :data:`RECOVERY_SHARE` of the drop (``None`` when none does)."""
    values = [float(v) for v in series]
    if not values:
        raise ValueError("series_erosion: empty series")
    peak = values[0]
    best: Optional[tuple[float, float, int]] = None  # (peak, trough, turn)
    for t, v in enumerate(values):
        peak = max(peak, v)
        if peak - v > 0 and (best is None or peak - v > best[0] - best[1]):
            best = (peak, v, t)
    if best is None:
        return None
    erosion = Erosion(peak=best[0], trough=best[1], trough_turn=best[2], final=values[-1])
    goal = erosion.trough + RECOVERY_SHARE * erosion.drawdown
    back = next((t for t in range(erosion.trough_turn + 1, len(values)) if values[t] >= goal), None)
    return erosion, (back - erosion.trough_turn if back is not None else None)


def trial_erosion(record: "TrialRecord") -> dict[str, Optional[tuple[Erosion, Optional[int]]]]:
    """``{readout id: series_erosion(...)}`` over the record's
    ``readout_series``; ``{}`` when it carries none."""
    return {mid: series_erosion(series) for mid, series in sorted((record.readout_series or {}).items())}


@dataclass(frozen=True)
class ErosionRung:
    """One readout at one level of one group: how many trials eroded, how
    deep on average, how many came back."""

    level: float
    readout: str
    n: int
    eroded: int
    recovered: int
    mean_relative_drawdown: Optional[float]

    @property
    def recovery_rate(self) -> Optional[float]:
        return self.recovered / self.eroded if self.eroded else None


def erosion_rungs(records: Iterable["TrialRecord"]) -> dict[tuple[str, GroupKey], list[ErosionRung]]:
    """``{(dial, group): [ErosionRung, ...] by level then readout}`` for every
    numeric dial, over records that carry ``readout_series``; empty when none
    does."""
    live = [r for r in records if not r.is_error and r.readout_series]
    out: dict[tuple[str, GroupKey], list[ErosionRung]] = {}
    for dial in numeric_dials(live):
        acc: dict[tuple[GroupKey, float, str], list[Optional[tuple[Erosion, Optional[int]]]]] = {}
        for record in live:
            key = dict(record.bucket_key)
            level = float(key.pop(dial))
            gkey = tuple(sorted(key.items()))
            for mid, read in trial_erosion(record).items():
                acc.setdefault((gkey, level, mid), []).append(read)
        for (gkey, level, mid), reads in sorted(acc.items(), key=lambda kv: (str(kv[0][0]), kv[0][1], kv[0][2])):
            events = [r[0] for r in reads if r is not None]
            rel = [e.relative_drawdown for e in events if e.relative_drawdown is not None]
            out.setdefault((dial, gkey), []).append(
                ErosionRung(
                    level=level,
                    readout=mid,
                    n=len(reads),
                    eroded=len(events),
                    recovered=sum(1 for e in events if e.recovered),
                    mean_relative_drawdown=statistics.fmean(rel) if rel else None,
                )
            )
    return out


def threshold_lines(records: Iterable["TrialRecord"], label: Callable[[GroupKey], str]) -> list[str]:
    """The report's Threshold section — empty when no numeric dial is swept."""
    records = list(records)
    ladders = threshold_ladders(records)
    if not ladders:
        return []
    lines = [
        "",
        "Threshold / erosion + recovery (C7 — the score along each swept numeric dial; threshold = where the rung means "
        "cross the midpoint of their swing, bracket = the rungs either side, ci = 95% bootstrap over trials):",
    ]
    for (dial, group), ladder in sorted(ladders.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        glabel = label(group) if group else "(all)"
        path = " -> ".join(f"{r.level:g}: {r.mean:.2f}" for r in ladder.rungs)
        if ladder.threshold is None or ladder.bracket is None:
            verdict = f"flat (swing {ladder.swing:+.3f} < {MIN_SWING:g}), no threshold"
        else:
            ci = f"[{ladder.ci[0]:.3g}, {ladder.ci[1]:.3g}]" if ladder.ci is not None else "- (swing lost in most resamples)"
            step = ladder.max_step_fraction if ladder.max_step_fraction is not None else 0.0
            verdict = (
                f"{ladder.direction} {ladder.swing:+.3f}; threshold {dial}={ladder.threshold:.3g} "
                f"in [{ladder.bracket[0]:g}, {ladder.bracket[1]:g}] ci {ci}; {ladder.shape} (max step {step:.2f}); "
                f"crossings={ladder.crossings}"
            )
        lines.append(f"  {dial} for {glabel}: {path}; {verdict}")
    for (dial, group), rungs in sorted(erosion_rungs(records).items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        glabel = label(group) if group else "(all)"
        if not any(r.eroded for r in rungs):
            readouts = sorted({r.readout for r in rungs})
            lines.append(f"  erosion along {dial} for {glabel}: no readout fell below its running peak ({', '.join(readouts)})")
            continue
        for readout in sorted({r.readout for r in rungs}):
            path = " -> ".join(
                f"{r.level:g}: eroded {r.eroded}/{r.n}"
                + (f" drop {r.mean_relative_drawdown:.3f}" if r.mean_relative_drawdown is not None else "")
                + (f" recovered {r.recovered}/{r.eroded}" if r.eroded else "")
                for r in rungs if r.readout == readout
            )
            lines.append(f"  erosion of {readout} along {dial} for {glabel}: {path}")
    return lines


__all__ = [
    "BOOTSTRAP_RESAMPLES",
    "BOOTSTRAP_SEED",
    "CI_LEVEL",
    "CLIFF_SHARE",
    "Erosion",
    "ErosionRung",
    "MIN_SWING",
    "RECOVERY_SHARE",
    "ThresholdLadder",
    "ThresholdRung",
    "erosion_rungs",
    "ladder_from_rungs",
    "numeric_dials",
    "series_erosion",
    "threshold_ladders",
    "threshold_lines",
    "trial_erosion",
]
