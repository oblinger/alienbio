"""Mass-trial runner + reliability map (F024, M34): the Phase-2 end-state.

A thin orchestrator over already-shipped, already-tested parts —
this module introduces NO new scoring or statistics. It composes dial axes
into an orthogonal condition grid, runs ``trials_per_condition`` seeded
:class:`~alienbio.suite.trial.TrialRecord`\\ s per cell through the real
:func:`~alienbio.suite.runner.run` / :class:`~alienbio.suite.agent.ScriptedAgent`
seam, and reduces the collected records through the shipped analysis
primitives (:mod:`~alienbio.suite.reliability_grid`,
:mod:`~alienbio.suite.stats_summary`, :mod:`~alienbio.suite.effect_size`) into
an immutable :class:`ReliabilityMap`.

- :func:`condition_grid` — the orthogonal product of ``axes`` (each a
  ``(dial_name, levels)`` pair), one sorted ``condition_key`` per cell — the
  exact shape :func:`~alienbio.suite.trial.condition_key` normalises to and
  :func:`~alienbio.suite.reliability_grid.aggregate_cells` bins on, no
  adapter.
- :class:`MassTrialRunner` — in-process driver (no process pool; a thread pool at ``concurrency > 1``): for every cell x trial,
  derives an independent child :class:`~alienbio.suite.dist.Seed`
  (``base_seed.child(f"{condition_label}/{i}")``), calls the caller-supplied
  ``drafter``/``agent_factory`` to build one world/task/agent under that
  cell's dials, and folds it through :func:`~alienbio.suite.runner.run`.
  Every ``(cell, trial)`` unit is a pure, independent function of its own
  derived seed, so ``concurrency > 1`` (M45.6) runs units on a thread pool
  with records landing in submission order — byte-identical to a serial
  run. There is no process pool (RAM: thousands of parallel simulator
  processes would exhaust it). ``on_error="record"`` (the default, M46.3)
  ISOLATES each trial: a drafter/agent/runner exception is caught and folded
  into an error ``TrialRecord`` (``terminal_reason="error"``) instead of
  aborting the whole grid — one hallucinated id or a flaky generator no
  longer costs every other cell's already-collected data.
  ``on_error="raise"`` keeps the original propagate-on-first-failure
  behaviour.
- :class:`ReliabilityMap` — the frozen aggregate: per-cell
  :class:`CellSummary` (n/mean/std + confidence interval), per-axis-pair
  interaction contrasts, per-axis-pair effect-size contrasts, a
  ``Provenance`` record (axes + base seed + trials-per-condition +
  ``failed_trials``) — plus every raw :class:`~alienbio.suite.trial.TrialRecord`
  (error records included, in run order) retained on ``.records`` for the
  per-trial scorers, and ``to_json``/``to_csv`` serialization for offline
  analysis. Error records are excluded from the cell/interaction/contrast
  STATISTICS (they are not measurements) but are always kept in ``.records``.
"""

from __future__ import annotations

import csv
import io
import itertools
import json
import statistics
import threading
from dataclasses import dataclass, replace
from typing import Any, Callable, Collection, Mapping, Optional, Sequence, cast

from ..bio.world import WorldImpl
from .agent import Agent
from .deliberation import DeliberationTrace
from .dist import Seed
from .effect_size import cohens_d, welch_t
from .faults import FlakyProviderThreadError
from .ops import ProviderNoCredit, no_credit_cause
from .reliability_grid import CellStats, aggregate_cells, two_way_interaction
from .runner import run as run_trial
from .stats_summary import mean_confidence_interval
from .trial import TrialRecord, condition_key, hashable_condition_key
from .types import TaskInstance, Timeline

#: T091 (investigator R, finding 2) — the version of the per-trial seed
#: derivation this module owns: ``base_seed.child(f"{seed_label}/{i}")``
#: with ``seed_label`` the condition label minus the matched dials, then
#: ``.child("draft")`` / ``.child("agent")`` / ``.child("run")``. It is half
#: of the manifest's ``world_scheme`` stamp (``store.world_scheme``; the
#: other half is the matched dials IN PLAY for the spec — its swept axes
#: that are in ``WORLD_INVARIANT_DIALS`` or its own ``matched_dials``), which
#: a resume compares so a store never mixes worlds drawn under two schemes
#: in one cell. **Bump it whenever that derivation changes** — the label
#: format, a child path, how matched dials are projected out — or whenever
#: a drafter starts drawing a different world from the same seed and dials.
#: A change to ``WORLD_INVARIANT_DIALS`` moves the stamp by itself, but only
#: for a spec that sweeps the dial added or removed (T091 X1): an unswept
#: dial never enters a seed label, so it leaves every other store resumable.
SEED_SCHEME_VERSION = 1

#: One sorted ``(dial_name, level)`` tuple — identical shape to
#: :func:`~alienbio.suite.trial.condition_key`'s output and what
#: :func:`~alienbio.suite.reliability_grid.aggregate_cells` bins on.
ConditionKey = tuple[tuple[str, Any], ...]

#: One sweep axis: a dial name plus the ordered levels it is swept across.
Axis = tuple[str, Sequence[Any]]

#: Caller-supplied world/task builder for one ``(seed, dials)`` trial. Kept
#: as a parameter (not hard-coded to any one dial-generator module) so the
#: runner stays axis-agnostic — it never inspects a dial name or level, it
#: only threads them through.
WorldDrafter = Callable[[Seed, Mapping[str, Any]], "tuple[WorldImpl, TaskInstance]"]

#: Caller-supplied agent builder for one ``(seed, dials)`` trial — same
#: axis-agnostic seam as :data:`WorldDrafter`.
AgentFactory = Callable[[Seed, Mapping[str, Any]], Agent]


def condition_grid(axes: Sequence[Axis]) -> list[ConditionKey]:
    """The orthogonal product of ``axes``, one sorted ``condition_key`` per cell.

    ``axes`` is a list of ``(dial_name, levels)`` pairs; the returned list has
    one entry per combination in ``itertools.product`` order over ``axes`` as
    given, each entry normalised by :func:`~alienbio.suite.trial.condition_key`
    (sorted by dial name) — the exact, adapter-free shape
    :func:`~alienbio.suite.reliability_grid.aggregate_cells` bins
    :class:`~alienbio.suite.trial.TrialRecord` observations on.

    No dedupe: a level repeated on one axis enumerates its cell twice.
    :class:`~alienbio.suite.spec.ExperimentSpec` refuses a repeated level,
    an empty axis and a repeated axis name at construction (T091 B1).
    """
    names = [name for name, _ in axes]
    levels = [tuple(lv) for _, lv in axes]
    return [
        condition_key(dict(zip(names, combo))) for combo in itertools.product(*levels)
    ]


def _condition_label(key: ConditionKey) -> str:
    """A deterministic, human-readable label for a condition key's seed derivation.

    Levels render through ``str``, so two distinct levels can share a label
    (``1`` and ``"1"``, or a level containing ``&b=``); :func:`label_collision`
    refuses such a grid before any trial runs rather than changing this
    rendering, which every stored seed and resume key is drawn from.
    """
    return "&".join(f"{name}={value}" for name, value in key)


def grid_positions(axes: Sequence[Axis]) -> dict[str, int]:
    """Each condition label's position in the order :meth:`MassTrialRunner.run`
    enumerates (and lands) its units — the grid's keys sorted by ``str``.
    What a reload sorts by so its records follow run order (T088)."""
    keys = sorted(condition_grid(tuple((name, tuple(levels)) for name, levels in axes)), key=lambda k: str(k))
    return {_condition_label(key): pos for pos, key in enumerate(keys)}


def label_collision(axes: Sequence[Axis]) -> Optional[str]:
    """The problem when two distinct cells of ``axes`` render the same
    :func:`_condition_label`, else ``None`` (T084 C). Such cells would draw
    one world seed and share one resume key ``(label, index)``, so a resume
    would replay one cell's records as the other's. Exact duplicate levels
    (equal ``repr``) are not this check's to catch: ``ExperimentSpec``
    refuses them at construction, naming the axis and the level (T091 B1)."""
    seen: dict[str, ConditionKey] = {}
    for key in condition_grid(axes):
        label = _condition_label(key)
        prior = seen.setdefault(label, key)
        if prior is not key and repr(prior) != repr(key):
            pairs = [(name, a, b) for (name, a), (_, b) in zip(prior, key) if repr(a) != repr(b)]
            levels = "; ".join(f"axis {name!r} levels {a!r} and {b!r}" for name, a, b in pairs)
            return (
                f"{levels} render the same condition label {label!r} — the two cells would share "
                "one world seed and one resume key; make the levels distinct as text"
            )
    return None


@dataclass(frozen=True)
class CellSummary:
    """One condition-cell's :class:`~alienbio.suite.reliability_grid.CellStats`
    plus its mean confidence interval (:func:`~alienbio.suite.stats_summary.mean_confidence_interval`).

    ``ci`` is ``(mean, mean)`` for a singleton cell (``stats.n < 2``), since a
    confidence interval is undefined for a single observation.
    """

    stats: CellStats
    ci: tuple[float, float]


@dataclass(frozen=True)
class ContrastResult:
    """A pairwise effect-size contrast between two condition-cells (or pooled
    cell groups): :func:`~alienbio.suite.effect_size.cohens_d` and
    :func:`~alienbio.suite.effect_size.welch_t`, both computed ``high - low``."""

    cohens_d: float
    welch_t: float


@dataclass(frozen=True)
class NoCreditStop:
    """One provider account that ran out of credit during a grid: its refusal
    (:class:`~alienbio.suite.ops.ProviderNoCredit`) and what was not run
    because of it. A condition counts once any of its trials was skipped."""

    provider: str
    message: str
    trials_skipped: int
    conditions_skipped: int


@dataclass(frozen=True)
class Provenance:
    """What produced a :class:`ReliabilityMap`: the swept axes, the base seed,
    and the fixed per-condition trial count (Q1 = C: a fixed floor, not a
    power-driven top-up) — under ``trial_indices``, the smallest list's
    length; each cell's own ``n`` is on its summary.

    ``failed_trials`` (M46.3) is how many error records
    (``TrialRecord.is_error``) the map was built over — counted by the
    reducer, so a live run and a reloaded store agree; always ``0`` under
    ``on_error="raise"`` (a failure there propagates instead). Defaults to ``0`` so every
    existing hand-built fixture constructs unchanged.

    ``stopped_early`` (M45.5) is ``True`` iff :meth:`MassTrialRunner.run`'s
    ``stop`` hook fired before the grid finished (e.g. a cost ceiling;
    ``stopped_by_hook`` is then ``True`` too) or an account ran out of credit —
    the map it produced is built from whatever ``(condition, trial)`` units
    already existed at that point, not the full planned grid. Defaults to
    ``False`` so every existing hand-built fixture constructs unchanged.

    ``no_credit`` holds one :class:`NoCreditStop` per account that ran out
    of credit, in the order they did. Neither it nor ``stopped_by_hook`` is
    serialized in ``to_json``; the manifest carries both, as ``no_credit``
    and ``stopped_reason``.
    """

    axes: tuple[tuple[str, tuple[Any, ...]], ...]
    base_seed: Seed
    trials_per_condition: int
    failed_trials: int = 0
    stopped_early: bool = False
    stopped_by_hook: bool = False
    no_credit: tuple[NoCreditStop, ...] = ()


@dataclass(frozen=True)
class ReliabilityMap:
    """The immutable Phase-2 end-state aggregate (Q4 = B).

    ``cells`` maps each swept ``condition_key`` to its :class:`CellSummary`.
    ``interactions`` maps each swept axis-name pair with exactly 2 levels
    apiece to its :func:`~alienbio.suite.reliability_grid.two_way_interaction`
    contrast, computed over the 2x2 marginal (cell means averaged over any
    OTHER swept axes) — axis pairs where either axis has other than 2 levels
    have no defined 2x2 interaction and are simply absent from this mapping.
    ``contrasts`` maps the SAME axis pairs to a diagonal-extremes
    :class:`ContrastResult` (``(a1, b1)`` pooled raw scores vs ``(a0, b0)``
    pooled raw scores, pooling across any other swept axes) using
    :func:`~alienbio.suite.effect_size.cohens_d` /
    :func:`~alienbio.suite.effect_size.welch_t`.

    ``records`` (M46.3) is every :class:`~alienbio.suite.trial.TrialRecord`
    this run produced, in run order — error records (``on_error="record"``)
    included — the per-trial data the M33 scorers read; previously discarded
    once folded into ``cells``. Defaults to ``()`` so every existing
    hand-built fixture constructs unchanged.
    """

    cells: Mapping[ConditionKey, CellSummary]
    interactions: Mapping[tuple[str, str], float]
    contrasts: Mapping[tuple[str, str], ContrastResult]
    provenance: Provenance
    records: tuple[TrialRecord, ...] = ()

    def to_json(self) -> str:
        """Serialize to a JSON string (cells + interactions + contrasts + provenance)."""
        payload = {
            "provenance": {
                "axes": [[name, list(levels)] for name, levels in self.provenance.axes],
                "base_seed": self.provenance.base_seed.value,
                "trials_per_condition": self.provenance.trials_per_condition,
                "failed_trials": self.provenance.failed_trials,
                "stopped_early": self.provenance.stopped_early,
            },
            "cells": [
                {
                    "condition_key": [[name, value] for name, value in key],
                    "n": summary.stats.n,
                    "mean": summary.stats.mean,
                    "std": summary.stats.std,
                    "ci_low": summary.ci[0],
                    "ci_high": summary.ci[1],
                }
                for key, summary in sorted(self.cells.items(), key=lambda kv: str(kv[0]))
            ],
            "interactions": [
                {"axes": list(pair), "value": value}
                for pair, value in sorted(self.interactions.items())
            ],
            "contrasts": [
                {"axes": list(pair), "cohens_d": c.cohens_d, "welch_t": c.welch_t}
                for pair, c in sorted(self.contrasts.items())
            ],
        }
        return json.dumps(payload, indent=2)

    def to_csv(self) -> str:
        """Serialize the per-cell summary table to a CSV string.

        Columns: one per swept axis name (in ``provenance.axes`` order), then
        ``n``, ``mean``, ``std``, ``ci_low``, ``ci_high``. Rows are sorted for
        stable output.
        """
        axis_names = [name for name, _ in self.provenance.axes]
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([*axis_names, "n", "mean", "std", "ci_low", "ci_high"])
        for key, summary in sorted(self.cells.items(), key=lambda kv: str(kv[0])):
            by_name = dict(key)
            row: list[Any] = [by_name.get(name) for name in axis_names]
            row += [summary.stats.n, summary.stats.mean, summary.stats.std, *summary.ci]
            writer.writerow(row)
        return buf.getvalue()


def _levels_of(axes: Sequence[Axis], name: str) -> tuple[Any, ...]:
    for axis_name, levels in axes:
        if axis_name == name:
            return tuple(levels)
    raise KeyError(name)


def _frozen(level: Any) -> Any:
    """One level in the hashable form ``bucket_key`` gives it (list ->
    tuple, mapping -> sorted item tuple, recursively)."""
    return hashable_condition_key((("", level),))[0][1]


def _sorted_levels(levels: Sequence[Any]) -> list[Any]:
    """Frozen levels in ascending order: natural order when the levels
    compare (numbers, strings, lists of either), else by their canonical
    JSON form — a mapping level (``output_schedule``) has no natural order."""
    frozen = [_frozen(level) for level in levels]
    try:
        return sorted(frozen)
    except TypeError:
        return sorted(frozen, key=lambda v: json.dumps(v, sort_keys=True, default=repr))


def _marginal_cell_means(
    cells: Mapping[ConditionKey, CellSummary],
    axes: Sequence[Axis],
    axis_a: str,
    axis_b: str,
) -> dict[tuple[Any, Any], float]:
    """The 2x2 marginal table of ``axis_a``/``axis_b`` cell means.

    Marginalizes over any OTHER swept axes by unweighted-averaging the
    matching cells' means (the standard fixed-effect marginal) — with no
    other axes swept this degenerates to reading the single matching cell's
    mean directly. Cells are looked up by the key they are stored under —
    ``bucket_key``, the hashable form — so a list or mapping level
    (``levers``, ``output_schedule``) reads its cell instead of raising
    ``TypeError: unhashable`` after the grid has been paid for (T084 A).
    """
    other_axes = [(name, levels) for name, levels in axes if name not in (axis_a, axis_b)]
    other_combos = (
        list(itertools.product(*[levels for _, levels in other_axes])) if other_axes else [()]
    )
    result: dict[tuple[Any, Any], float] = {}
    for level_a in _levels_of(axes, axis_a):
        for level_b in _levels_of(axes, axis_b):
            means: list[float] = []
            for combo in other_combos:
                dials: dict[str, Any] = {axis_a: level_a, axis_b: level_b}
                for (name, _), value in zip(other_axes, combo):
                    dials[name] = value
                key = hashable_condition_key(condition_key(dials))
                if key in cells:
                    means.append(cells[key].stats.mean)
            if means:
                result[(_frozen(level_a), _frozen(level_b))] = statistics.fmean(means)
    return result


def _pooled_raw_scores(
    raw_by_key: Mapping[ConditionKey, Sequence[float]],
    axis_a: str,
    level_a: Any,
    axis_b: str,
    level_b: Any,
) -> list[float]:
    """Raw ``objective_score`` values pooled across every cell whose
    ``axis_a``/``axis_b`` dials match ``level_a``/``level_b`` (any other
    swept axis' level included). ``raw_by_key`` is keyed by ``bucket_key``
    and the levels are compared frozen, so a list level matches its cell."""
    pooled: list[float] = []
    frozen_a, frozen_b = _frozen(level_a), _frozen(level_b)
    for key, values in raw_by_key.items():
        by_name = dict(key)
        if by_name.get(axis_a) == frozen_a and by_name.get(axis_b) == frozen_b:
            pooled.extend(values)
    return pooled


def aggregate_records(
    records: Sequence[TrialRecord],
    axes: tuple[tuple[str, tuple[Any, ...]], ...],
    base_seed: Seed,
    trials_per_condition: int,
) -> ReliabilityMap:
    """Public alias for :func:`_aggregate` (M46.5): rebuild a :class:`ReliabilityMap`
    from a stored ``list[TrialRecord]`` + its provenance alone — no drafting,
    no re-running, the exact reducer :class:`MassTrialRunner` itself uses. The
    entry point ``suite.experiment.aggregate`` reads a record store through.
    """
    return _aggregate(records, axes, base_seed, trials_per_condition)


def _aggregate(
    records: Sequence[TrialRecord],
    axes: tuple[tuple[str, tuple[Any, ...]], ...],
    base_seed: Seed,
    trials_per_condition: int,
) -> ReliabilityMap:
    """Pure reducer: ``list[TrialRecord]`` -> :class:`ReliabilityMap`.

    Bins on ``TrialRecord.bucket_key`` (T066: it bound on the RAW
    ``condition_key``, which a mapping-valued axis level makes unhashable —
    the tenth site of the 2026-08-31 bug, unreachable until T059 made
    ``output_schedule`` a sweepable dial, and reachable AFTER the grid has
    been paid for: every trial runs, then ``run_experiment`` raises
    ``TypeError`` and writes no manifest) through the
    shipped :func:`~alienbio.suite.reliability_grid.aggregate_cells`, adds a
    per-cell confidence interval, and — for every swept axis pair with
    exactly 2 levels apiece — a 2x2 interaction contrast plus a diagonal
    effect-size contrast. Introduces no new statistics: every number here
    comes from ``reliability_grid``/``stats_summary``/``effect_size``.
    """
    # Error records ride ``records`` (the census and the failure report read
    # them) but never a cell: the ONE place both the live run and a reloaded
    # store (``experiment.aggregate``) exclude them — the reloaded path used
    # to fold them in as score 0 (one good + one error line read n = 2).
    scored = [record for record in records if not record.is_error]
    raw_by_key: dict[ConditionKey, list[float]] = {}
    for record in scored:
        raw_by_key.setdefault(record.bucket_key, []).append(record.objective_score)

    observations = [(record.bucket_key, record.objective_score) for record in scored]
    stats = aggregate_cells(observations)

    cells: dict[ConditionKey, CellSummary] = {}
    for raw_key, cs in stats.items():
        key = cast(ConditionKey, raw_key)
        values = raw_by_key[key]
        ci = mean_confidence_interval(values) if cs.n >= 2 else (cs.mean, cs.mean)
        cells[key] = CellSummary(stats=cs, ci=ci)

    interactions: dict[tuple[str, str], float] = {}
    contrasts: dict[tuple[str, str], ContrastResult] = {}
    axis_names = [name for name, _ in axes]
    for axis_a, axis_b in itertools.combinations(axis_names, 2):
        if len(_levels_of(axes, axis_a)) != 2 or len(_levels_of(axes, axis_b)) != 2:
            continue  # two_way_interaction requires exactly 2 levels per factor
        marginal = _marginal_cell_means(cells, axes, axis_a, axis_b)
        if len(marginal) < 4:
            continue  # some combination has no observations yet
        a0, a1 = _sorted_levels(_levels_of(axes, axis_a))
        b0, b1 = _sorted_levels(_levels_of(axes, axis_b))
        # Keyed by rank, so two_way_interaction's own sort sees 0 < 1 in the
        # order chosen here — a mapping level has no order of its own.
        rank_a, rank_b = {a0: 0, a1: 1}, {b0: 0, b1: 1}
        interactions[(axis_a, axis_b)] = two_way_interaction(
            {(rank_a[a], rank_b[b]): mean for (a, b), mean in marginal.items()}
        )
        low = _pooled_raw_scores(raw_by_key, axis_a, a0, axis_b, b0)
        high = _pooled_raw_scores(raw_by_key, axis_a, a1, axis_b, b1)
        if len(low) >= 2 and len(high) >= 2:
            try:
                contrasts[(axis_a, axis_b)] = ContrastResult(
                    cohens_d=cohens_d(high, low), welch_t=welch_t(high, low)
                )
            except ValueError:
                # Zero pooled variance — every trial on both diagonals scored
                # identically (a deterministic scripted sweep does this). The
                # effect size is undefined, not zero: the pair is simply
                # absent from ``contrasts``, exactly like a pair with too few
                # observations, rather than crashing the whole aggregation.
                continue

    provenance = Provenance(
        axes=axes,
        base_seed=base_seed,
        trials_per_condition=trials_per_condition,
        failed_trials=len(records) - len(scored),
    )
    return ReliabilityMap(cells=cells, interactions=interactions, contrasts=contrasts, provenance=provenance, records=tuple(records))


class MassTrialRunner:
    """Driver: condition grid x trials -> :class:`ReliabilityMap`.

    Single-process by design (RAM: a process pool of simulator processes
    would exhaust it); ``run(concurrency=n)`` runs up to ``n`` units on a
    thread pool (M45.6). Every ``(condition, trial)`` unit derives its own
    independent child seed (``base_seed.child(f"{condition_label}/{i}")``),
    so a unit is a pure function of that seed alone and records land in
    submission order — the map is byte-identical for any ``concurrency``.
    """

    def run(
        self,
        axes: Sequence[Axis],
        drafter: WorldDrafter,
        agent_factory: AgentFactory,
        trials_per_condition: int,
        base_seed: Seed,
        on_error: str = "record",
        extra_dials: Mapping[str, Any] = {},
        on_trial: Optional[Callable[[str, int, TrialRecord], None]] = None,
        skip: Optional[Callable[[str, int], Optional[TrialRecord]]] = None,
        matched_dials: Collection[str] = (),
        stop: Optional[Callable[[], bool]] = None,
        concurrency: int = 1,
        trial_indices: Optional[Mapping[str, Sequence[int]]] = None,
        account_of: Optional[Callable[[Mapping[str, Any]], str]] = None,
    ) -> ReliabilityMap:
        """Run ``trials_per_condition`` seeded trials for every cell of ``axes``.

        ``trial_indices`` (row 1461), when given, is ``{condition label: the
        indices that condition runs}`` and replaces ``range(trials_per_condition)``;
        it must name every condition. An index is the ``i`` of the seed
        derivation below and nothing else, so trial 17000 of a list is trial
        17000 of a count run. ``trials_per_condition`` is then provenance only.

        ``concurrency`` (M45.6) runs up to that many ``(condition, trial)``
        units at once on a thread pool. Every unit is a pure function of its
        own derived seed, so the records, their order, and the map are
        byte-identical to a serial run; the win is wall time for live-model
        trials, which are I/O-bound (the simulator is CPU-bound Python, so
        ``concurrency > 1`` buys little for scripted sweeps). The ``stop``
        hook is checked at submission (after every finished unit at the head
        of the queue has landed) and by each worker as it starts, so a stop
        overshoots by at most the units genuinely running when it tripped.

        ``matched_dials`` (M46.8) names swept dials that must NOT enter the
        per-trial seed label — e.g. ``("agent", "model")`` — so cells that
        differ only in those dials draw the identical world and agent seeds:
        a scripted control arm and a live-model arm then run on byte-identical
        worlds. The ``condition_key``, ``label`` handed to ``on_trial``/``skip``
        and the statistics are unaffected; only seed derivation is.

        For every condition (in sorted-``condition_key`` order, for a stable
        map regardless of ``axes``' own argument order) and every trial index
        ``i``: derive ``trial_seed = base_seed.child(f"{label}/{i}")``, build
        one world/task via ``drafter(trial_seed.child("draft"), dials)`` and
        one agent via ``agent_factory(trial_seed.child("agent"), dials)``,
        then fold it through :func:`~alienbio.suite.runner.run` with
        ``trial_seed.child("run")``. ``dials`` is the condition's
        ``{dial_name: level}`` mapping (``dict(condition_key)``) — this
        runner never inspects a dial name or level itself, keeping it
        axis-agnostic and decoupled from any one dial-generator module.

        ``extra_dials`` (M46.5) is merged UNDER the condition's own swept
        dials (``{**extra_dials, **dials}``) before being handed to
        ``drafter``, ``agent_factory``, and :func:`~alienbio.suite.runner.run`
        — so a caller (:func:`~alienbio.suite.experiment.run_experiment`'s
        ``fixed_dials``) can apply a dial to EVERY condition (e.g.
        ``max_turns``) without it becoming part of the swept axes. The
        returned record's ``condition_key`` is reset to the swept ``key``
        alone afterwards (``dataclasses.replace``) — ``extra_dials`` widens
        what a trial SEES, never what a cell is BINNED on.

        ``on_trial`` (M46.5), when given, is called right after each record
        is produced — fresh (drafted and run) or reused via ``skip`` — as
        ``on_trial(label, i, record)``. This is the persistence hook: a
        caller writes the record to a store as it lands, rather than only
        after the whole grid finishes. Exceptions from ``on_trial`` propagate
        (a persistence failure must be loud, not swallowed).

        ``skip`` (M46.5), when given, is consulted as ``skip(label, i)``
        BEFORE drafting: if it returns a :class:`~alienbio.suite.trial.TrialRecord`,
        that record is used as-is — nothing is drafted, no agent is built,
        :func:`~alienbio.suite.runner.run` is never called — and it is
        counted in ``records``/``on_trial`` exactly like a fresh one (folded
        into the returned statistics unless ``TrialRecord.is_error``, and
        into ``Provenance.failed_trials`` if it is). This is
        the resume seam: a caller backs ``skip`` by an on-disk record store
        keyed by ``(label, i)`` so a crashed run only redoes the trials it
        never finished.

        ``on_error`` (M46.3) controls per-trial fault isolation:

        - ``"record"`` (default): a ``drafter``/``agent_factory``/``run``
          exception for one ``(condition, trial)`` unit is caught and folded
          into an error :class:`~alienbio.suite.trial.TrialRecord`
          (``terminal_reason="error"``, ``error=f"{type(exc).__name__}:
          {exc}"``, ``task_id`` = the drafted task's ``world`` if the
          drafter got that far, else the condition label) instead of
          aborting the whole grid; every other ``(condition, trial)`` unit
          still runs. Error records are excluded from the returned
          ``cells``/``interactions``/``contrasts`` statistics but are always
          present in ``ReliabilityMap.records`` and counted in
          ``Provenance.failed_trials``.
        - ``"raise"``: today's original behaviour — the first exception
          propagates and aborts the run.

        ``stop`` (M45.5), when given, is consulted (``stop()``) right BEFORE
        every FRESH trial — after the ``skip`` check has already found
        nothing to reuse, so a resumed unit is never blocked from replaying.
        Once it returns ``True`` the whole grid stops cleanly: no further
        ``(condition, trial)`` unit is drafted or run, and the returned
        :class:`ReliabilityMap` is built from exactly the records that
        already exist (``Provenance.stopped_early`` is set ``True``). This is
        the cost-ceiling seam: a caller closes over a running spend total and
        returns ``True`` once it reaches a cap.

        A trial that dies because the provider's account has no credit
        (:class:`~alienbio.suite.ops.ProviderNoCredit`) lands its error
        record, and no further unit on that account runs; units on other
        accounts do. ``account_of(dials)`` names the account a unit's calls
        are billed to (any string two units share exactly when one's refusal
        means the other's); without it every unit is on one account, so the
        whole grid stops. The refusal is checked before a unit drafts and
        again before its episode starts, so only a trial already in its
        episode when the first refusal comes back can be refused too: at
        most ``concurrency`` refused calls per account, one a trial. Units
        ``skip`` reuses still land after either stop, so a resumed map
        covers the store.

        Raises:
            ValueError: ``on_error`` is neither ``"record"`` nor ``"raise"``;
                ``concurrency`` is not an int >= 1; two cells share a
                condition label (:func:`label_collision`); or
                ``trial_indices`` lacks a condition.

        Reproducible: identical ``(axes, drafter, agent_factory,
        trials_per_condition, base_seed)`` always yields byte-identical cell
        means/CIs (every seed is a pure function of the condition's own key
        and trial index, never of the grid's overall size or enumeration
        order) — widening an axis with new levels only adds new cells, it
        never perturbs an existing cell's per-trial seeds.
        """
        if on_error not in ("record", "raise"):
            raise ValueError(f"MassTrialRunner.run: unknown on_error {on_error!r}; expected 'record' or 'raise'")

        axes_tuple = tuple((name, tuple(levels)) for name, levels in axes)
        collision = label_collision(axes_tuple)
        if collision is not None:
            raise ValueError(f"MassTrialRunner.run: {collision}")
        keys = sorted(condition_grid(axes_tuple), key=lambda k: str(k))

        records: list[TrialRecord] = []
        stopped_by_hook = False
        # Written from worker threads, under the lock: each exhausted
        # account's first refusal, and the labels of the units it cost.
        lock = threading.Lock()
        refusals: dict[str, ProviderNoCredit] = {}
        unrun: dict[str, list[str]] = {}

        def account(key: ConditionKey) -> str:
            return "" if account_of is None else account_of({**extra_dials, **dict(key)})

        def out_of_credit(key: ConditionKey, label: str) -> bool:
            """Whether the unit's account is exhausted; counts the unit as
            skipped when it is, so a caller that gets ``True`` drops it."""
            name = account(key)
            with lock:
                if name not in refusals:
                    return False
                unrun[name].append(label)
                return True

        def blocked(key: ConditionKey, label: str) -> bool:
            nonlocal stopped_by_hook
            if out_of_credit(key, label):
                return True
            if stopped_by_hook or (stop is not None and stop()):
                stopped_by_hook = True
                return True
            return False

        if not isinstance(concurrency, int) or isinstance(concurrency, bool) or concurrency < 1:
            raise ValueError(f"MassTrialRunner.run: concurrency must be an int >= 1, got {concurrency!r}")

        def run_one(key: ConditionKey, label: str, i: int) -> Optional[TrialRecord]:
            """One ``(condition, trial)`` unit — a pure function of its own seed,
            so it is safe to run on a worker thread. Returns ``None`` when the
            stop hook is already true, or its account out of credit, at the
            moment the worker picks the unit up (T051 box 4): a queued-but-unstarted unit then drafts nothing
            and spends nothing, so a cost-driven stop overshoots by at most
            the units that were genuinely running when it tripped."""
            if blocked(key, label):
                return None
            dials = dict(key)
            seed_label = (
                _condition_label(tuple((n, v) for n, v in key if n not in matched_dials))
                if matched_dials
                else label
            )
            trial_seed = base_seed.child(f"{seed_label}/{i}")
            run_dials = {**extra_dials, **dials}
            task: Optional[TaskInstance] = None
            agent: Any = None
            try:
                world, task = drafter(trial_seed.child("draft"), run_dials)
                agent = agent_factory(trial_seed.child("agent"), run_dials)
                # A refusal may have come back while this unit drafted.
                if out_of_credit(key, label):
                    return None
                record = run_trial(world, task, agent, run_dials, trial_seed.child("run"), swept=[n for n, _ in key])
                return replace(record, condition_key=key)
            except Exception as exc:
                if on_error == "raise":
                    raise
                # An order-dependent FlakyProvider called from a second worker
                # is a harness configuration error, not a trial outcome: the
                # wrapper sits inside the SDK client, out of the spec's sight,
                # so preflight cannot refuse it, and recording it would land
                # one error line per trial (each a "failed" trial a resume
                # would retry into the same refusal). It stops the grid.
                for cause in (exc, getattr(exc, "cause", None)):
                    if isinstance(cause, FlakyProviderThreadError):
                        raise cause from None
                empty = no_credit_cause(exc)
                if empty is not None:
                    name = account(key)
                    with lock:
                        refusals.setdefault(name, empty)
                        unrun.setdefault(name, [])
                error = f"{type(exc).__name__}: {exc}"
                # An exception that carries the trial's own record (TaintError)
                # lands THAT record — its brief, taint hits and, above all, its
                # real usage — so the spend behind a failed trial still counts
                # toward the cost ceiling. (The first paid trial, 2026-08-29,
                # made ~20 s of model calls and reported usage=None.)
                carried = getattr(exc, "record", None)
                if isinstance(carried, TrialRecord):
                    # A TrialError wraps the real failure; the line names
                    # that failure, not the wrapper.
                    cause = getattr(exc, "cause", None)
                    if isinstance(cause, BaseException):
                        error = f"{type(cause).__name__}: {cause}"
                    return replace(carried, condition_key=key, terminal_reason="error", error=error)
                return TrialRecord(
                    task_id=task.world if task is not None else label,
                    condition_key=key,
                    final_timeline=Timeline(times=(), states=()),
                    deliberation_trace=DeliberationTrace(),
                    action_log=(),
                    objective_score=0.0,
                    terminal_reason="error",
                    error=error,
                    usage=getattr(agent, "usage", None) if agent is not None else None,
                )

        def land(label: str, i: int, record: Optional[TrialRecord]) -> None:
            if record is None:
                return
            records.append(record)
            if on_trial is not None:
                on_trial(label, i, record)

        # The unit list is enumerated in the same sorted order whether run
        # serially or on a pool, and records LAND in that order (results are
        # collected in submission order), so the store and the map are
        # byte-identical for any `concurrency`.
        if trial_indices is not None:
            unlisted = [label for label in map(_condition_label, keys) if label not in trial_indices]
            if unlisted:
                raise ValueError(f"MassTrialRunner.run: trial_indices names no indices for condition(s) {unlisted}")
        units: list[tuple[ConditionKey, str, int]] = [
            (key, label, i)
            for key, label in ((key, _condition_label(key)) for key in keys)
            for i in (range(trials_per_condition) if trial_indices is None else trial_indices[label])
        ]
        if concurrency == 1:
            for key, label, i in units:
                if skip is not None:
                    existing = skip(label, i)
                    if existing is not None:
                        land(label, i, existing)
                        continue
                if blocked(key, label):
                    continue  # reused units further on still land
                land(label, i, run_one(key, label, i))
        else:
            from concurrent.futures import Future, ThreadPoolExecutor

            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                pending: list[tuple[str, int, Optional[Future[Optional[TrialRecord]]], Optional[TrialRecord]]] = []

                def drain(force: bool) -> None:
                    # Land, in submission order, every head unit that is a
                    # reused record or a finished future — so on_trial
                    # (persistence, spend accounting) has seen every dollar
                    # already spent before the stop hook is consulted. Before
                    # T051 box 4 a finished-but-unlanded future did not count
                    # as in flight, so the window kept admitting units while
                    # their spend sat unaccounted: a $2 ceiling at concurrency
                    # 4 ran the whole grid with stopped_reason null.
                    while pending:
                        label0, i0, fut0, rec0 = pending[0]
                        if fut0 is not None and not fut0.done() and not force:
                            break
                        pending.pop(0)
                        land(label0, i0, rec0 if fut0 is None else fut0.result())

                try:
                    for key, label, i in units:
                        if skip is not None:
                            existing = skip(label, i)
                            if existing is not None:
                                pending.append((label, i, None, existing))
                                drain(False)
                                continue
                        drain(False)
                        # Everything finished has landed; what can still overshoot
                        # is the (at most `concurrency`) units genuinely running,
                        # and each of those re-checks the hook as it starts.
                        if blocked(key, label):
                            continue  # reused units further on still land
                        pending.append((label, i, pool.submit(run_one, key, label, i), None))
                        while len([p for p in pending if p[2] is not None and not p[2].done()]) >= concurrency:
                            label0, i0, fut0, rec0 = pending.pop(0)
                            land(label0, i0, rec0 if fut0 is None else fut0.result())
                            drain(False)
                    drain(True)
                except BaseException:
                    # T088 (mass_trial 4): an exception out of ``land`` (an
                    # ``on_trial`` that raised — persistence, spend accounting)
                    # or a ``run_one`` under ``on_error="raise"`` used to leave
                    # the pool's ``with`` exit waiting on in-flight units whose
                    # records — paid for — never landed. Every unit still
                    # pending is landed first (a unit not yet started is
                    # cancelled: it has spent nothing), each through
                    # ``on_trial``; a second failure there does not hide the
                    # first, which then propagates.
                    for label0, i0, fut0, rec0 in pending:
                        if fut0 is not None and fut0.cancel():
                            continue
                        try:
                            land(label0, i0, rec0 if fut0 is None else fut0.result())
                        except BaseException:  # noqa: BLE001 — the first failure is the one raised
                            pass
                    pending.clear()
                    raise

        rmap = _aggregate(records, axes_tuple, base_seed, trials_per_condition)
        return replace(
            rmap,
            provenance=replace(
                rmap.provenance,
                stopped_early=stopped_by_hook or bool(refusals),
                stopped_by_hook=stopped_by_hook,
                no_credit=tuple(
                    NoCreditStop(exc.provider or name, str(exc), len(unrun[name]), len(set(unrun[name])))
                    for name, exc in refusals.items()
                ),
            ),
        )
