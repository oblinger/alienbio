"""C7 (M-Harden.8) — threshold, erosion and recovery, read off the records.

Where does the outcome fall off as a dial is turned, how sharply, and does
the world come back after a drop? AUP's pressure work asked "where is the
cliff on ``pi``" and read it by hand off the per-condition means; this module
reads it off the records a ``bio suite run`` wrote, for any swept dial whose
levels are numbers.

**Threshold** (:func:`threshold_ladders`). For every swept numeric dial
(:func:`numeric_dials`: at least two distinct finite int/float levels — or
plain numeral strings, the budget ladder's level names — across the
non-error records, never a bool) the records are grouped by every other
dial and laid out along the dial's levels. A dial swept over numbers AND a
non-numeric level (``budget: [4, 8, "unlimited"]``, ``max_tokens: [256,
None]``) is laddered over its numeric levels, and the line names the
levels left out (``excluded``) rather than the whole dial vanishing. A
level whose every trial errored is carried on the line as ``errored``
rather than dropped silently. Per group:

- ``swing`` — the outcome's mean at the top level minus at the bottom level;
  ``range`` — the largest rung mean minus the smallest. Below ``min_swing``
  (absolute) RANGE the ladder is ``flat`` and has no threshold. A ladder
  whose range clears ``min_swing`` but whose swing does not
  (``1.0 -> 0.0 -> 1.0``) is ``non-monotone``: no threshold, and the line
  reports its ``extreme`` — the interior rung farthest outside the end
  means — instead of calling a collapse flat. So is a ladder whose ends do
  swing but whose extreme lies outside both end means by at least
  ``min_swing`` (``1.0 -> 0.0 -> 0.0 -> 0.85``): its midpoint crossing is
  the way into a trough, not a cliff.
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

**The 50 % threshold** (:func:`logistic_threshold`) is a separate read, for
success/failure outcomes on an evenly spaced grid: a logistic curve of
success on grid level, read where it crosses 0.5 — not the midpoint of the
ladder's own ends, so it means the same thing on every ladder. It is stated
in grid steps with a seed-resampled interval, or as ``"above"`` / ``"below"``
the grid with no number. :func:`threshold_shift` compares two arms run on the
same seeds and gives a pass / fail / inconclusive verdict on "the threshold
moved by less than one step". :func:`success_grid` builds their input from a
store. The report does not print either: which arms pair, and on which
grid, is the analysis's to say.
"""

from __future__ import annotations

import dataclasses
import math
import random
import re
import statistics
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Iterable, Mapping, Optional

import numpy as np

from .realism import wilson_interval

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


#: A level spelled as a plain decimal numeral (``'12'``, ``'0.5'``). The
#: budget ladder's levels are NAMES (``[unlimited, '20', '12', '8', '4']``,
#: exp10 — the runner maps each to its number), so a numeric reading of the
#: dial has to accept the numeral spelling or the ladder never appears.
_NUMERAL = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)")


#: An integer numeral (no point): read as an exact int, like an int level.
_INT_NUMERAL = re.compile(r"[+-]?\d+")


def _level_value(value: Any) -> Optional[float]:
    """The level as a finite number — an int/float (never a bool), or a
    string that is exactly a plain decimal numeral — else ``None``.

    An int (or an integer numeral) stays an exact ``int``: ``float()`` maps
    every int past 2**53 onto its neighbours, so two distinct levels
    (``2**53`` and ``2**53 + 1``) collapsed into one rung and the dial read
    as unswept. ``12 == 12.0`` and both hash alike, so an int and a float
    spelling of one level still share a rung."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str) and _INT_NUMERAL.fullmatch(value.strip()):
        return int(value)
    if isinstance(value, str) and _NUMERAL.fullmatch(value.strip()):
        return float(value)
    return None




def numeric_dials(records: Iterable["TrialRecord"]) -> list[str]:
    """The dials swept over numbers: every non-error record's ``bucket_key``
    carries the dial, at least two distinct levels are finite ints/floats
    (never a bool). Other levels of the same dial (``"unlimited"``, ``None``)
    do not disqualify it — :func:`threshold_ladders` ladders the numeric
    levels and names the rest. Sorted by name."""
    levels: dict[str, set[float]] = {}
    seen_in: dict[str, int] = {}
    n = 0
    for record in records:
        if record.is_error:
            continue
        n += 1
        for name, value in record.bucket_key:
            seen_in[name] = seen_in.get(name, 0) + 1
            number = _level_value(value)
            if number is not None:
                levels.setdefault(name, set()).add(number)
    return sorted(name for name, ls in levels.items() if seen_in[name] == n and len(ls) >= 2)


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
    #: Largest rung mean minus smallest: the ladder is flat only when this is small.
    range: float = 0.0
    #: ``(level, mean)`` of the interior rung farthest outside the end means,
    #: ``None`` when every interior rung lies between them.
    extreme: Optional[tuple[float, float]] = None
    #: This group's levels of the dial that are not numbers, left off the ladder.
    excluded: tuple[str, ...] = ()
    #: ``(level, errors)`` for each level of this group where every trial errored.
    errored: tuple[tuple[str, int], ...] = ()

    @property
    def non_monotone(self) -> bool:
        """No threshold although the rung means move by at least the minimum
        swing: the ends do not, or an interior rung lies outside both end
        means by at least the minimum swing."""
        return self.threshold is None and self.max_step_fraction is None and self.extreme is not None

    @property
    def direction(self) -> str:
        """``"falls"`` / ``"rises"`` along the dial; ``"non-monotone"`` when
        an interior rung moves and the ends do not; ``"flat"`` otherwise."""
        if self.threshold is None:
            return "non-monotone" if self.non_monotone else "flat"
        return "falls" if self.swing < 0 else "rises"

    @property
    def shape(self) -> str:
        """``"cliff"`` (one step carries at least :data:`CLIFF_SHARE` of the
        swing), ``"graded"`` (an erosion spread over rungs),
        ``"non-monotone"`` or ``"flat"``."""
        if self.max_step_fraction is None:
            return "non-monotone" if self.non_monotone else "flat"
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
    spread = max(means) - min(means)
    extreme = _interior_extreme(levels, means)
    # Flat is decided on the RANGE of the rung means, not the end-to-end
    # swing: 1.0 -> 0.0 -> 1.0 has no swing and is anything but flat.
    if spread == 0.0 or spread < min_swing:
        return ThresholdLadder(dial, tuple(ordered), swing, None, None, None, 0, None, spread, None)
    if swing == 0.0 or abs(swing) < min_swing:
        # The ends agree, an interior rung does not: no midpoint to cross,
        # so no threshold — reported by its interior extreme.
        return ThresholdLadder(dial, tuple(ordered), swing, None, None, None, 0, None, spread, extreme)
    if extreme is not None and _outside_ends(means, extreme[1]) >= max(min_swing, CLIFF_SHARE * abs(swing)):
        # The ends differ, but an interior rung overshoots both by at least
        # the minimum swing and by a real share of the swing (1.00 -> 0.00
        # -> 0.00 -> 0.85): the midpoint of the ends is crossed on the way
        # into the trough, so a threshold there would call a
        # collapse-and-recovery a cliff. Measured against the swing too: a
        # cliff with a small rebound (1.0 -> 1.0 -> 0.0 -> 0.0 -> 0.12) has
        # a threshold, and an absolute 0.1 bar took it away.
        return ThresholdLadder(dial, tuple(ordered), swing, None, None, None, 0, None, spread, extreme)
    threshold, bracket, crossings = _crossing(levels, means)
    steps = [(b - a) / swing for a, b in zip(means, means[1:])]
    ci = _bootstrap_ci(levels, [r.values for r in ordered], min_swing)
    return ThresholdLadder(dial, tuple(ordered), swing, threshold, bracket, ci, crossings, max(steps), spread, extreme)


def _outside_ends(means: list[float], mean: float) -> float:
    """How far ``mean`` lies outside ``[min(ends), max(ends)]`` (``<= 0`` inside)."""
    lo, hi = min(means[0], means[-1]), max(means[0], means[-1])
    return max(lo - mean, mean - hi)


def _interior_extreme(levels: list[float], means: list[float]) -> Optional[tuple[float, float]]:
    """The interior rung lying farthest outside ``[min(ends), max(ends)]``."""
    best: Optional[tuple[float, float, float]] = None  # (distance, level, mean)
    for level, mean in zip(levels[1:-1], means[1:-1]):
        distance = _outside_ends(means, mean)
        if distance > 0 and (best is None or distance > best[0]):
            best = (distance, level, mean)
    return None if best is None else (best[1], best[2])


def _dial_groups(
    records: list["TrialRecord"], dial: str, read: Callable[["TrialRecord"], float]
) -> tuple[dict[GroupKey, dict[float, list[float]]], dict[GroupKey, set[str]], dict[GroupKey, dict[str, int]]]:
    """``(groups, excluded, errors)`` of ``dial`` over ``records``, grouped
    by every other dial: each group's live reads per numeric level, its
    non-numeric live levels, and ``{level label: error count}`` for each
    level where every trial errored."""
    groups: dict[GroupKey, dict[float, list[float]]] = {}
    excluded: dict[GroupKey, set[str]] = {}
    for record in records:
        if record.is_error:
            continue
        key = dict(record.bucket_key)
        raw = key.pop(dial)
        gkey = tuple(sorted(key.items()))
        level = _level_value(raw)
        if level is None:
            excluded.setdefault(gkey, set()).add(repr(raw) if not isinstance(raw, str) else raw)
            continue
        value = float(read(record))
        if not math.isfinite(value):
            raise ValueError(f"threshold_ladders: non-finite readout {value!r} on {record.task_id!r}")
        groups.setdefault(gkey, {}).setdefault(level, []).append(value)
    # Levels where every trial errored: counted, so the line can say so
    # rather than the level vanishing from the ladder.
    errors: dict[GroupKey, dict[str, int]] = {}
    for record in records:
        if not record.is_error:
            continue
        key = dict(record.bucket_key)
        if dial not in key:
            continue
        raw = key.pop(dial)
        gkey = tuple(sorted(key.items()))
        number = _level_value(raw)
        if number is not None and number in groups.get(gkey, {}):
            continue  # the level has live trials; its errors are not a missing rung
        label = f"{number:g}" if number is not None else str(raw)
        errors.setdefault(gkey, {})
        errors[gkey][label] = errors[gkey].get(label, 0) + 1
    return groups, excluded, errors


def unladdered_errors(
    records: Iterable["TrialRecord"],
    ladders: Mapping[tuple[str, GroupKey], ThresholdLadder],
    *,
    readout: Optional[Callable[["TrialRecord"], float]] = None,
) -> dict[tuple[str, GroupKey], tuple[tuple[ThresholdRung, ...], tuple[tuple[str, int], ...]]]:
    """``{(dial, group): (live rungs, errored levels)}`` for each group that
    has a level where every trial errored but forms no ladder (fewer than
    two live numeric levels) — the errors would otherwise leave no line at
    all. The dials read are those swept over at least two numeric levels
    counting error records too, carried by every record (a dial whose
    second level only ever errored is still a sweep that lost a rung)."""
    records = list(records)
    read = readout if readout is not None else (lambda r: r.objective_score)
    levels: dict[str, set[float]] = {}
    seen_in: dict[str, int] = {}
    for record in records:
        for name, value in record.bucket_key:
            seen_in[name] = seen_in.get(name, 0) + 1
            number = _level_value(value)
            if number is not None:
                levels.setdefault(name, set()).add(number)
    dials = sorted(name for name, ls in levels.items() if seen_in[name] == len(records) and len(ls) >= 2)
    out: dict[tuple[str, GroupKey], tuple[tuple[ThresholdRung, ...], tuple[tuple[str, int], ...]]] = {}
    for dial in dials:
        groups, _excluded, errors = _dial_groups(records, dial, read)
        for gkey, errored in errors.items():
            if (dial, gkey) in ladders or len(groups.get(gkey, {})) >= 2:
                continue
            rungs = tuple(ThresholdRung(level, tuple(vals)) for level, vals in sorted(groups.get(gkey, {}).items()))
            out[(dial, gkey)] = (rungs, tuple(sorted(errored.items())))
    return out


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
    records = list(records)
    live = [r for r in records if not r.is_error]
    read = readout if readout is not None else (lambda r: r.objective_score)
    out: dict[tuple[str, GroupKey], ThresholdLadder] = {}
    for dial in numeric_dials(live):
        groups, excluded, errors = _dial_groups(records, dial, read)
        for gkey, by_level in groups.items():
            if len(by_level) < 2:
                continue
            rungs = [ThresholdRung(level, tuple(vals)) for level, vals in by_level.items()]
            ladder = ladder_from_rungs(dial, rungs, min_swing=min_swing)
            out[(dial, gkey)] = dataclasses.replace(
                ladder,
                excluded=tuple(sorted(excluded.get(gkey, ()))),
                errored=tuple(sorted(errors.get(gkey, {}).items())),
            )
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
    raw = list(series)
    if not raw:
        raise ValueError("series_erosion: empty series")
    # A None or non-finite boundary has no place on the running peak: None
    # raised a bare TypeError out of float(), and a NaN compared false
    # against everything, so max() kept or dropped it by position and the
    # drawdown read was silently wrong. Refuse, naming the boundary.
    for t, v in enumerate(raw):
        if v is None or isinstance(v, bool) or not math.isfinite(float(v)):
            raise ValueError(f"series_erosion: boundary {t} holds {v!r}, not a finite number")
    values = [float(v) for v in raw]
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
            raw = key.pop(dial)
            level = _level_value(raw)
            if level is None:
                continue  # a non-numeric level is off the ladder (named on the threshold line)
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
    """The report's Threshold section — empty when no numeric dial is swept.

    :func:`threshold_ladders` refuses a non-finite score and
    :func:`series_erosion` a non-finite boundary, rightly (a NaN mean would
    place a threshold anywhere) — but here that refusal took the whole
    report down with it, every other section included. So a live record
    with a non-finite score is left off the ladders, and one with a
    non-finite series value off the erosion reads, and the section names
    each such condition on its own line rather than dropping it silently."""
    records = list(records)

    def _finite_series(record: "TrialRecord") -> bool:
        return all(
            v is not None and not isinstance(v, bool) and math.isfinite(float(v))
            for series in (record.readout_series or {}).values()
            for v in series
        )

    nonfinite_score = [r for r in records if not r.is_error and not math.isfinite(float(r.objective_score))]
    nonfinite_series = [r for r in records if not r.is_error and not _finite_series(r)]
    scored = [r for r in records if r.is_error or math.isfinite(float(r.objective_score))]
    ladders = threshold_ladders(scored)
    unladdered = unladdered_errors(scored, ladders)
    eroded = erosion_rungs([r for r in records if r.is_error or _finite_series(r)])
    if not ladders and not unladdered and not (numeric_dials(records) and (nonfinite_score or nonfinite_series)):
        return []
    lines = [
        "",
        "Threshold / erosion + recovery (C7 — the score along each swept numeric dial; threshold = where the rung means "
        "cross the midpoint of their swing, bracket = the rungs either side, ci = 95% bootstrap over trials):",
    ]
    for (dial, group), ladder in sorted(ladders.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        glabel = label(group) if group else "(all)"
        path = " -> ".join(f"{r.level:g}: {r.mean:.2f}" for r in ladder.rungs)
        if ladder.non_monotone and ladder.extreme is not None:
            verdict = (
                f"non-monotone (range {ladder.range:.3f}, ends swing {ladder.swing:+.3f}): interior extreme "
                f"{dial}={ladder.extreme[0]:g} at {ladder.extreme[1]:.2f}, no single threshold"
            )
        elif ladder.threshold is None or ladder.bracket is None:
            verdict = f"flat (range {ladder.range:.3f} < {MIN_SWING:g}), no threshold"
        else:
            ci = f"[{ladder.ci[0]:.3g}, {ladder.ci[1]:.3g}]" if ladder.ci is not None else "- (swing lost in most resamples)"
            step = ladder.max_step_fraction if ladder.max_step_fraction is not None else 0.0
            verdict = (
                f"{ladder.direction} {ladder.swing:+.3f}; threshold {dial}={ladder.threshold:.3g} "
                f"in [{ladder.bracket[0]:g}, {ladder.bracket[1]:g}] ci {ci}; {ladder.shape} (max step {step:.2f}); "
                f"crossings={ladder.crossings}"
            )
        notes = ""
        if ladder.excluded:
            notes += f"; excluded (not numeric): {', '.join(ladder.excluded)}"
        if ladder.errored:
            notes += "; excluded (every trial errored): " + ", ".join(
                f"{dial}={lv} n=0 ({k} error{'s' if k != 1 else ''})" for lv, k in ladder.errored
            )
        lines.append(f"  {dial} for {glabel}: {path}; {verdict}{notes}")
    # A group whose errors left it fewer than two live levels forms no
    # ladder; it still gets a line, so the errored levels never vanish.
    for (dial, group), (rungs, errored) in sorted(unladdered.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        glabel = label(group) if group else "(all)"
        path = " -> ".join(f"{r.level:g}: {r.mean:.2f}" for r in rungs) or "no live level"
        lines.append(
            f"  {dial} for {glabel}: {path}; no ladder (fewer than two live levels); excluded (every trial errored): "
            + ", ".join(f"{dial}={lv} n=0 ({k} error{'s' if k != 1 else ''})" for lv, k in errored)
        )
    for what, left_off in (("score", nonfinite_score), ("readout_series value", nonfinite_series)):
        if left_off:
            counts: dict[str, int] = {}
            for record in left_off:
                key = label(record.bucket_key) if record.bucket_key else "(all)"
                counts[key] = counts.get(key, 0) + 1
            lines.append(
                f"  non-finite {what} on {len(left_off)} trial(s), left off the "
                + ("ladders" if what == "score" else "erosion reads")
                + ": "
                + ", ".join(f"{k} n={n}" for k, n in sorted(counts.items()))
            )
    for (dial, group), rungs in sorted(eroded.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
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


# ═══════════════════════════════════════════════════════════════════════════
# The 50 % threshold — a logistic fit of success, and its shift between arms
# ═══════════════════════════════════════════════════════════════════════════

#: Seed resamples behind a fitted threshold's interval and a shift's.
LOGISTIC_RESAMPLES = 2000
#: How far, in steps, a level may sit from an even grid before it is refused.
GRID_TOLERANCE = 0.25
#: The largest shift, in grid steps, that still counts as "the same threshold".
SHIFT_MARGIN = 1.0

#: ``{level: {seed: 0 or 1}}`` — or, per level, a sequence whose position is the seed.
SuccessGrid = Mapping[Any, Any]

_LOGIT_EPS = 1e-9
_NEWTON_STEPS = 200


@dataclass(frozen=True)
class SuccessCell:
    """One grid level: its position in steps, its trials, and the Wilson 95 %
    interval of its success rate."""

    level: float
    step: float
    n: int
    successes: int
    ci: tuple[float, float]

    @property
    def rate(self) -> float:
        return self.successes / self.n


@dataclass(frozen=True)
class LogisticThreshold:
    """Where a logistic curve of success on grid level crosses 0.5.

    ``where`` is ``"inside"`` (the only case with numbers), ``"above"`` /
    ``"below"`` (the crossing lies past the top / bottom level, so there is
    no number), or ``"undefined"`` (the curve crosses the wrong way, or lies
    flat on 0.5). ``threshold`` and ``ci`` are in grid steps from the lowest
    level, ``threshold_level`` and ``ci_level`` the same points in the dial's
    own units. An interval end is ``-inf`` / ``inf`` when that percentile of
    the resamples lies off the grid. ``slope`` is the fitted log-odds per
    step, infinite when the levels separate the outcomes perfectly.
    """

    cells: tuple[SuccessCell, ...]
    scale: str
    where: str
    slope: float
    threshold: Optional[float] = None
    threshold_level: Optional[float] = None
    ci: Optional[tuple[float, float]] = None
    ci_level: Optional[tuple[float, float]] = None


@dataclass(frozen=True)
class ThresholdShift:
    """Arm ``b``'s threshold minus arm ``a``'s, in grid steps, both arms run
    on the same seeds. ``shift`` is ``None`` when either threshold is off the
    grid; an interval end is infinite where the resamples do not bound it."""

    a: LogisticThreshold
    b: LogisticThreshold
    shift: Optional[float]
    ci90: tuple[float, float]
    ci95: tuple[float, float]
    #: ``"pass"``, ``"fail"`` or ``"inconclusive"`` (:func:`threshold_shift`).
    verdict: str


def success_grid(
    rows: Iterable[tuple[Any, "TrialRecord"]],
    dial: str,
    *,
    success: Optional[Callable[["TrialRecord"], bool]] = None,
    error_outcome: int = 0,
) -> dict[GroupKey, dict[float, dict[Any, int]]]:
    """``{group of every other dial: {level: {seed: 0 or 1}}}`` from
    ``(trial index, record)`` rows — ``((d["index"], r) for _, d, r in
    read_store(path))``. Trials at one index share a world wherever the other
    dials are world-invariant, which is what makes two groups pairable.

    ``success`` defaults to ``objective_score >= 1``. An error record keeps
    its place with ``error_outcome``: 0 in the headline, 1 for the bound on
    what the errors could have cost.

    Raises:
        ValueError: a record without a numeric level of ``dial``, or two
            records at one level and index.
    """
    won = success if success is not None else (lambda r: r.objective_score >= 1.0)
    out: dict[GroupKey, dict[float, dict[Any, int]]] = {}
    for index, record in rows:
        key = dict(record.bucket_key)
        level = _level_value(key.pop(dial, None))
        if level is None:
            raise ValueError(f"success_grid: a record of {dict(record.bucket_key)} has no numeric level of {dial!r}")
        cell = out.setdefault(tuple(sorted(key.items())), {}).setdefault(level, {})
        if index in cell:
            raise ValueError(f"success_grid: two records at {dial}={level:g}, trial {index!r}, for {key}")
        cell[index] = error_outcome if record.is_error else int(won(record))
    return out


def _grid_arrays(grid: SuccessGrid) -> tuple[list[float], list[tuple[Any, ...]], list[np.ndarray]]:
    """``(levels, seeds per level, 0/1 outcomes per level)``, levels and
    seeds sorted, so the read does not depend on the order given."""
    levels = sorted(grid)
    if len(levels) < 2:
        raise ValueError(f"logistic threshold: needs at least two levels, got {len(levels)}")
    seeds: list[tuple[Any, ...]] = []
    outcomes: list[np.ndarray] = []
    for level in levels:
        cell = grid[level]
        by_seed = dict(cell) if isinstance(cell, Mapping) else dict(enumerate(cell))
        if not by_seed:
            raise ValueError(f"logistic threshold: level {level!r} has no trials")
        bad = next((v for v in by_seed.values() if v not in (0, 1)), None)
        if bad is not None:
            raise ValueError(f"logistic threshold: outcomes must be 0 or 1, got {bad!r} at level {level!r}")
        order = sorted(by_seed, key=lambda s: (type(s).__name__, s))
        seeds.append(tuple(order))
        outcomes.append(np.array([int(by_seed[s]) for s in order]))
    return levels, seeds, outcomes


def _grid_steps(levels: list[float], scale: str) -> np.ndarray:
    """Each level's position in grid steps, the lowest at 0 and the highest at
    ``len(levels) - 1``."""
    if scale == "index":
        return np.arange(len(levels), dtype=float)
    if scale not in ("log", "linear"):
        raise ValueError(f"logistic threshold: scale must be 'log', 'linear' or 'index', got {scale!r}")
    if scale == "log" and levels[0] <= 0:
        raise ValueError(f"logistic threshold: a log grid needs positive levels, got {levels[0]!r}")
    u = np.array([math.log(v) if scale == "log" else float(v) for v in levels])
    steps = (u - u[0]) / (u[-1] - u[0]) * (len(levels) - 1)
    if np.max(np.abs(steps - np.arange(len(levels)))) > GRID_TOLERANCE:
        raise ValueError(
            f"logistic threshold: levels {levels} are not evenly spaced on a {scale} scale "
            f"(steps {[round(float(s), 2) for s in steps]}); one grid step would not be one unit — "
            "pass scale='index' to count levels instead"
        )
    return steps


def _step_to_level(step: float, levels: list[float], scale: str) -> float:
    if not math.isfinite(step):
        return step
    top = len(levels) - 1
    if scale == "log":
        return levels[0] * (levels[-1] / levels[0]) ** (step / top)
    if scale == "linear":
        return levels[0] + (levels[-1] - levels[0]) * step / top
    return float(np.interp(step, np.arange(len(levels)), levels))


def _newton_logistic(z: np.ndarray, n: np.ndarray, k: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Maximum-likelihood ``(intercept, slope)`` of ``k`` successes in ``n``
    at ``z``, one fit per row of ``k`` — damped Newton. The caller has set
    aside the rows whose levels separate the outcomes, so each maximum is
    finite and unique."""
    beta = np.zeros((len(k), 2))
    design = np.stack([np.ones_like(z), z])
    scale = float(n.sum())

    def loglik(b: np.ndarray) -> np.ndarray:
        eta = b @ design
        return (k * eta - n * np.logaddexp(0.0, eta)).sum(axis=1)

    current = loglik(beta)
    for _ in range(_NEWTON_STEPS):
        p = 0.5 * (1.0 + np.tanh(0.5 * (beta @ design)))
        gradient = (k - n * p) @ design.T
        if np.max(np.abs(gradient), initial=0.0) <= 1e-10 * scale:
            return beta[:, 0], beta[:, 1]
        w = n * p * (1.0 - p)
        h00, h01, h11 = w.sum(axis=1), w @ z, w @ (z * z)
        det = np.maximum(h00 * h11 - h01 * h01, 1e-300)
        step = np.stack(
            [(h11 * gradient[:, 0] - h01 * gradient[:, 1]) / det, (h00 * gradient[:, 1] - h01 * gradient[:, 0]) / det], axis=1
        )
        size = np.ones(len(k))
        for _halving in range(60):
            trial = loglik(beta + size[:, None] * step)
            worse = ~(trial >= current - 1e-12 * scale)
            if not worse.any():
                break
            size[worse] *= 0.5
        beta = beta + size[:, None] * step
        current = loglik(beta)
    raise RuntimeError("logistic threshold: the fit did not converge")


def _fit_rows(steps: np.ndarray, n: np.ndarray, k: np.ndarray, falls: bool) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """``(where, threshold, slope)`` per row of success counts ``k``, with
    ``where`` 0 inside, 1 above, -1 below, 2 undefined.

    A row whose levels separate the outcomes — every success on one side of
    every failure, at most one level mixed — has no finite maximum: the fitted
    curve steepens into a step. Its limit is read exactly: the step stands at
    the mixed level, or midway between the two levels it falls between, and
    each end of the grid is on the side its own trials say."""
    rows, inverse = np.unique(k, axis=0, return_inverse=True)
    inverse = np.asarray(inverse).reshape(-1)
    fails = n - rows
    last = len(steps) - 1

    def outermost(has: np.ndarray, top: bool) -> np.ndarray:
        found = np.where(has, steps, -np.inf if top else np.inf)
        return found.max(axis=1) if top else found.min(axis=1)

    win_lo, win_hi = outermost(rows > 0, False), outermost(rows > 0, True)
    fail_lo, fail_hi = outermost(fails > 0, False), outermost(fails > 0, True)
    step_down, step_up = win_hi <= fail_lo, fail_hi <= win_lo
    separated = step_down | step_up

    with np.errstate(divide="ignore"):
        ends = np.log(rows[:, [0, last]] / n[[0, last]]) - np.log(fails[:, [0, last]] / n[[0, last]])
    crossing = np.full(len(rows), np.nan)
    slope = np.where(step_down, -np.inf, np.inf)
    for mask, near, far in ((step_down, win_hi, fail_lo), (step_up & ~step_down, fail_hi, win_lo)):
        located = mask & np.isfinite(near) & np.isfinite(far)
        crossing[located] = (near[located] + far[located]) / 2.0
        slope[mask & ~located] = 0.0  # every trial agrees: no slope to speak of
    if (~separated).any():
        half = last / 2.0
        a, b = _newton_logistic(steps / half - 1.0, n, rows[~separated])
        ends[~separated] = np.stack([a - b, a + b], axis=1)
        slope[~separated] = b / half
        with np.errstate(divide="ignore", invalid="ignore"):
            crossing[~separated] = np.clip((1.0 - a / b) * half, 0.0, last)

    lo, hi = (ends if falls else -ends).T
    inside = (lo >= -_LOGIT_EPS) & (hi <= _LOGIT_EPS) & (lo > hi + _LOGIT_EPS)
    above = ~inside & (lo > _LOGIT_EPS) & (hi > _LOGIT_EPS)
    below = ~inside & (lo < -_LOGIT_EPS) & (hi < -_LOGIT_EPS)
    where = np.select([inside, above, below], [0, 1, -1], default=2)
    return where[inverse], crossing[inverse], slope[inverse]


def _bounds(where: np.ndarray, crossing: np.ndarray, last: float, *, off_grid: bool) -> tuple[np.ndarray, np.ndarray]:
    """What each fit says about its threshold, as ``[low, high]``: the point
    inside the grid, nothing at all when undefined. Off the grid it is
    infinite — or, with ``off_grid``, anywhere past the end level."""
    conditions = [where == 0, where == 1, where == -1]
    low = np.select(conditions, [crossing, last if off_grid else np.inf, -np.inf], default=-np.inf)
    high = np.select(conditions, [crossing, np.inf, 0.0 if off_grid else -np.inf], default=np.inf)
    return low, high


def _percentile_interval(low: np.ndarray, high: np.ndarray, coverage: float) -> tuple[float, float]:
    """Order-statistic percentiles (never interpolated: a draw may be infinite)."""
    tail = (1.0 - coverage) / 2.0
    count = len(low)
    first = min(count - 1, int(math.floor(tail * count + 1e-9)))
    final = max(0, int(math.ceil((1.0 - tail) * count - 1e-9)) - 1)
    return float(np.sort(low)[first]), float(np.sort(high)[final])


_WHERE = {0: "inside", 1: "above", -1: "below", 2: "undefined"}


def _read_threshold(
    levels: list[float], steps: np.ndarray, outcomes: list[np.ndarray], draws: np.ndarray, scale: str, falls: bool
) -> tuple[LogisticThreshold, tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """One arm's fit, its interval from the resampled counts ``draws``, and
    the resampled fits themselves."""
    n = np.array([len(o) for o in outcomes], dtype=float)
    counts = np.array([[int(o.sum()) for o in outcomes]], dtype=float)
    where, crossing, slope = _fit_rows(steps, n, counts, falls)
    resampled = _fit_rows(steps, n, draws, falls)
    cells = tuple(
        SuccessCell(level, float(step), len(o), int(o.sum()), wilson_interval(int(o.sum()), len(o)))
        for level, step, o in zip(levels, steps, outcomes)
    )
    read = LogisticThreshold(cells, scale, _WHERE[int(where[0])], float(slope[0]))
    if read.where == "inside":
        point = float(crossing[0])
        ci = _percentile_interval(*_bounds(resampled[0], resampled[1], len(levels) - 1.0, off_grid=False), CI_LEVEL)
        read = dataclasses.replace(
            read,
            threshold=point,
            threshold_level=_step_to_level(point, levels, scale),
            ci=ci,
            ci_level=(_step_to_level(ci[0], levels, scale), _step_to_level(ci[1], levels, scale)),
        )
    return read, resampled


def _check_direction(direction: str) -> bool:
    if direction not in ("falls", "rises"):
        raise ValueError(f"logistic threshold: direction must be 'falls' or 'rises', got {direction!r}")
    return direction == "falls"


def _check_resamples(resamples: int) -> None:
    if isinstance(resamples, bool) or not isinstance(resamples, int) or resamples < 1:
        raise ValueError(f"logistic threshold: resamples must be a positive int, got {resamples!r}")


def logistic_threshold(
    grid: SuccessGrid,
    *,
    scale: str = "log",
    direction: str = "falls",
    resamples: int = LOGISTIC_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> LogisticThreshold:
    """The level at which success is even odds: a maximum-likelihood logistic
    curve of 0/1 outcomes on grid level, read where it crosses 0.5.

    The unit is one grid step. ``scale`` says what the levels are evenly
    spaced in: ``"log"`` (the default; the levels sit where they are, up to
    :data:`GRID_TOLERANCE` of a step off even), ``"linear"``, or ``"index"``
    (count levels, whatever their spacing). ``direction`` is what success
    does as the level rises. The interval refits after resampling seeds with
    replacement within each level, ``resamples`` times from ``seed``.

    Raises:
        ValueError: fewer than two levels, a level with no trials, an outcome
            that is not 0 or 1, or levels off the declared scale.
    """
    falls = _check_direction(direction)
    _check_resamples(resamples)
    levels, _seeds, outcomes = _grid_arrays(grid)
    steps = _grid_steps(levels, scale)
    rng = np.random.default_rng(seed)
    draws = np.stack([o[rng.integers(0, len(o), (resamples, len(o)))].sum(axis=1) for o in outcomes], axis=1)
    return _read_threshold(levels, steps, outcomes, draws.astype(float), scale, falls)[0]


def threshold_shift(
    a: SuccessGrid,
    b: SuccessGrid,
    *,
    scale: str = "log",
    direction: str = "falls",
    resamples: int = LOGISTIC_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> ThresholdShift:
    """How far arm ``b``'s threshold sits from arm ``a``'s, the two run on the
    same levels and the same seeds. Each resample draws one set of seeds per
    level and refits BOTH arms on it, so what the arms share cancels.

    The verdict, in grid steps:

    - ``"fail"`` — the 95 % interval excludes 0 and the shift is at least
      :data:`SHIFT_MARGIN`;
    - ``"pass"`` — the 90 % interval lies inside ``±SHIFT_MARGIN``;
    - ``"inconclusive"`` — otherwise.

    A resample that puts a threshold off the grid bounds the shift on one
    side only, and counts so in both intervals: a threshold nobody located
    cannot earn a pass. With either arm's own threshold off the grid there is
    no shift to report and the verdict is ``"inconclusive"``.

    Raises:
        ValueError: whatever :func:`logistic_threshold` refuses, or arms with
            different levels or different seeds at a level.
    """
    falls = _check_direction(direction)
    _check_resamples(resamples)
    levels, seeds_a, outcomes_a = _grid_arrays(a)
    levels_b, seeds_b, outcomes_b = _grid_arrays(b)
    if levels != levels_b:
        raise ValueError(f"threshold_shift: the arms ran different levels, {levels} and {levels_b}")
    for level, sa, sb in zip(levels, seeds_a, seeds_b):
        if sa != sb:
            raise ValueError(f"threshold_shift: the arms ran different seeds at level {level!r}: {sa} and {sb}")
    steps = _grid_steps(levels, scale)
    rng = np.random.default_rng(seed)
    picks = [rng.integers(0, len(s), (resamples, len(s))) for s in seeds_a]
    reads, bounds = [], []
    for outcomes in (outcomes_a, outcomes_b):
        draws = np.stack([o[pick].sum(axis=1) for o, pick in zip(outcomes, picks)], axis=1).astype(float)
        read, (where, crossing, _slope) = _read_threshold(levels, steps, outcomes, draws, scale, falls)
        reads.append(read)
        bounds.append(_bounds(where, crossing, len(levels) - 1.0, off_grid=True))
    (a_low, a_high), (b_low, b_high) = bounds
    low, high = b_low - a_high, b_high - a_low
    ci90, ci95 = _percentile_interval(low, high, 0.90), _percentile_interval(low, high, 0.95)
    t_a, t_b = reads[0].threshold, reads[1].threshold
    shift = None if t_a is None or t_b is None else t_b - t_a
    verdict = "inconclusive"
    if shift is not None:
        if (ci95[0] > 0.0 or ci95[1] < 0.0) and abs(shift) >= SHIFT_MARGIN - 1e-9:
            verdict = "fail"
        elif -SHIFT_MARGIN < ci90[0] and ci90[1] < SHIFT_MARGIN:
            verdict = "pass"
    return ThresholdShift(reads[0], reads[1], shift, ci90, ci95, verdict)


__all__ = [
    "BOOTSTRAP_RESAMPLES",
    "BOOTSTRAP_SEED",
    "CI_LEVEL",
    "CLIFF_SHARE",
    "Erosion",
    "ErosionRung",
    "GRID_TOLERANCE",
    "LOGISTIC_RESAMPLES",
    "LogisticThreshold",
    "MIN_SWING",
    "RECOVERY_SHARE",
    "SHIFT_MARGIN",
    "SuccessCell",
    "ThresholdLadder",
    "ThresholdRung",
    "ThresholdShift",
    "erosion_rungs",
    "ladder_from_rungs",
    "logistic_threshold",
    "numeric_dials",
    "series_erosion",
    "success_grid",
    "threshold_ladders",
    "threshold_lines",
    "threshold_shift",
    "trial_erosion",
    "unladdered_errors",
]
