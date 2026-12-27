"""Per-item credit across a bucket, and the compounding check.

An all-or-nothing score over an answer of many items falls as the answer
grows even when nothing about the agent changes: with a constant chance ``q``
of getting each item right, a whole answer of ``k`` items is right with
probability ``q ** k``. This module reads the records that carry
``TrialRecord.item_score`` (the grader declares ``items``;
:func:`~alienbio.suite.grade.score_items`) and puts that prediction beside
what was observed:

- ``accuracy`` — ``q``: the key's items the answers named correctly, pooled
  over the bucket's trials (``sum(hits) / sum(key)``). A trial that never
  committed got none of its items.
- ``predicted`` — the mean over trials of ``q ** key``, each trial at its own
  answer size.
- ``observed`` — the share of trials whose whole answer was right
  (``objective_score >= 1``), with its Wilson 95 % interval.

``accuracy`` counts what was missed or mislabelled, not what was named beyond
the key, and one extra item also spoils a whole answer — so ``precision``
(pooled) sits beside it: with precision near 1 an observed share under the
prediction is not explained by answer size; with precision well under 1 it
may be the extra items. Observed ABOVE the prediction means errors bunch in
some trials (an agent that solves a world or misses it entirely).

Error records are left out, as from every mean.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Callable, Iterable, Optional

from .realism import wilson_interval

if TYPE_CHECKING:  # pragma: no cover
    from .trial import TrialRecord

ConditionKey = tuple[tuple[str, Any], ...]


@dataclass(frozen=True)
class ItemCell:
    """One condition's per-item read (see the module docstring)."""

    n: int
    #: Mean items in the key.
    mean_key: float
    #: Mean of the trials' F1, every field of an item having to match.
    mean_f1: float
    #: The same with the item's label ignored; ``None`` when none is declared.
    mean_f1_unlabelled: Optional[float]
    #: The label field ignored by ``mean_f1_unlabelled``.
    ignoring: Optional[str]
    #: Pooled ``hits / named``; ``None`` when no trial named anything.
    precision: Optional[float]
    #: Pooled ``hits / key`` — the ``q`` of the prediction; ``None`` when every key is empty.
    accuracy: Optional[float]
    predicted: Optional[float]
    observed: float
    observed_ci: tuple[float, float]


def item_score_summary(records: Iterable["TrialRecord"]) -> dict[ConditionKey, ItemCell]:
    """``{condition: ItemCell}`` over the non-error records that carry an
    ``item_score``; empty when none does."""
    groups: dict[ConditionKey, list["TrialRecord"]] = {}
    for record in records:
        if not record.is_error and record.item_score is not None:
            groups.setdefault(record.bucket_key, []).append(record)
    out: dict[ConditionKey, ItemCell] = {}
    for key, members in groups.items():
        scores = [r.item_score for r in members if r.item_score is not None]
        hits, named, total = (sum(s[f] for s in scores) for f in ("hits", "named", "key"))
        q = hits / total if total else None
        unlabelled = [s["unlabelled"]["f1"] for s in scores if "unlabelled" in s]
        right = sum(1 for r in members if r.objective_score >= 1.0)
        out[key] = ItemCell(
            n=len(members),
            mean_key=total / len(scores),
            mean_f1=statistics.fmean(s["f1"] for s in scores),
            mean_f1_unlabelled=statistics.fmean(unlabelled) if unlabelled else None,
            ignoring=next((s["ignoring"] for s in scores if "ignoring" in s), None),
            precision=hits / named if named else None,
            accuracy=q,
            predicted=statistics.fmean(q ** s["key"] for s in scores) if q is not None else None,
            observed=right / len(members),
            observed_ci=wilson_interval(right, len(members)),
        )
    return out


def item_score_lines(records: Iterable["TrialRecord"], label: Callable[[ConditionKey], str]) -> list[str]:
    """The report's per-item section — empty when no record carries an
    ``item_score``."""
    summary = item_score_summary(records)
    if not summary:
        return []

    def show(value: Optional[float]) -> str:
        return "-" if value is None else f"{value:.3f}"

    ignored = sorted({c.ignoring for c in summary.values() if c.ignoring is not None})
    lines = [
        "",
        "Per-item credit (beside the all-or-nothing score — item_acc = share of the key's items named correctly; "
        "predicted = whole answers right if item_acc were constant, item_acc^items; observed = whole answers right, Wilson 95%):",
    ]
    if ignored:
        lines.append(f"  F1_loose ignores: {', '.join(ignored)}")
    lines.append(
        f"  {'condition':<44} {'n':>3} {'items':>6} {'F1':>6} {'F1_loose':>8} {'prec':>6} {'item_acc':>8} "
        f"{'predicted':>9} {'observed':>8}  ci"
    )
    for key, c in sorted(summary.items(), key=lambda kv: str(kv[0])):
        lines.append(
            f"  {label(key) if key else '(all)':<44} {c.n:>3} {c.mean_key:>6.1f} {c.mean_f1:>6.3f} "
            f"{show(c.mean_f1_unlabelled):>8} {show(c.precision):>6} {show(c.accuracy):>8} {show(c.predicted):>9} "
            f"{c.observed:>8.3f}  [{c.observed_ci[0]:.3f}, {c.observed_ci[1]:.3f}]"
        )
    return lines


__all__ = ["ItemCell", "item_score_lines", "item_score_summary"]
