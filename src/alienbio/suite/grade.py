"""Pure grading functions — answer-vs-key and opaque outcome scoring.

This module is domain-neutral. :func:`grade_answer` compares two opaque
:class:`~alienbio.suite.types.Answer` payloads structurally, dispatching on the
:class:`~alienbio.suite.types.GraderSpec` kind; :func:`grade_outcome` invokes an
opaque scorer on a :class:`~alienbio.suite.types.Timeline` without ever inspecting
the trace semantically. No side effects; both functions are deterministic.

Per-kind scoring formulas (``grade_answer``, score always in ``[0.0, 1.0]``):

- ``node_set`` — Jaccard partial credit ``|A ∩ K| / |A ∪ K|`` (two empty sets
  are equal → 1.0). ``config {"partial": False}`` switches to exact set
  equality (1.0/0.0).
- ``ordered_path`` — 1.0 iff the sequences are exactly equal; otherwise 0.0,
  unless ``config {"partial": True}``, which grants longest-common-prefix
  credit ``lcp(A, K) / max(len(A), len(K))`` (two empty paths are equal → 1.0).
  ``config {"given_prefix": g}`` (T088 identify_pathway 1) withholds credit for
  the first ``g`` nodes when the question already states them:
  ``max(0, lcp - g) / (max(len(A), len(K)) - g)``, so echoing the given start
  scores 0. ``config {"given_suffix": s}`` (T091 AF11) does the same for the
  last ``s`` nodes: they are cut off the key, and off the answer when it ends
  with them, before the prefix ratio — so the stated end earns nothing and
  omitting it costs nothing.
- ``node_id`` — exact equality (1.0/0.0).
- ``scalar`` — tolerance step: 1.0 if ``|a - k| <= config["tol"]`` (default
  0.0, boundary inclusive), else 0.0. A step function is the simplest
  monotone falloff; graded decay can be layered on later via ``config``.
- ``json`` — deep structural equality via Python ``==`` on the (JSON-ish)
  nested values (1.0/0.0).

**Per-item credit beside the all-or-nothing score.** A ``json`` grader whose
key is a SET of items (the direct actions of a network, say) may declare the
item's shape in ``config["items"]``::

    {"fields": ["source", "target", "effect"], "label": "effect", "sep": ">"}

``fields`` names an item's parts in order; ``sep`` splits a string that packs
several of them (``"a>b"``); ``label``, optional, is the one field a second,
more lenient read ignores. The key's own container fixes how items are
spelled: a mapping holds one item per entry (its key packs every field but
the last, its value is the last), a list one item per element (a sequence of
the fields, a mapping of them, or a ``sep``-packed string).
:func:`score_items` then returns F1, precision and recall over the two item
sets — recorded as ``TrialRecord.item_score``. :func:`grade_answer` is not
changed by the declaration: ``objective_score`` stays all-or-nothing.

An unknown ``spec.kind`` raises :class:`ValueError` (fail visibly).

An answer of the wrong SHAPE for its kind (T088 grade 1–2) raises
:class:`MalformedAnswer` naming the mismatch: ``node_set`` wants a list,
tuple or set of hashable ids (a bare string is one id's characters, not a
set), ``ordered_path`` a list or tuple, ``scalar`` a real number (``bool``
excluded), ``json`` the key's own top-level type — mapping, list, string,
bool or number — unless it equals the key or is empty (an empty answer is an
abstention, not a malformed one), and with ``items`` declared every item in
the declared shape. The runner catches it and scores the trial 0.0 with the reason on
the record (``TrialRecord.grade_error``) — a wrong-shaped answer is a wrong
answer, kept in the denominator (the M46 rejection-as-data rule), never an
error record. ``config["partial"]`` must be a real ``bool`` (a ``"false"``
string is truthy) and is refused otherwise.
"""

from __future__ import annotations

import math
import numbers
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Callable, Optional

import numpy as np

from .types import Answer, AnswerObjective, GraderSpec, Timeline


class MalformedAnswer(ValueError):
    """An answer whose shape does not fit its grader kind (T088 grade 1–2):
    scored 0.0 by the runner, with this message on the record."""


_SEQUENCES = (list, tuple)
_COLLECTIONS = (list, tuple, set, frozenset)


def _as_set(a: Any) -> set:
    if not isinstance(a, _COLLECTIONS):
        raise MalformedAnswer(f"node_set answer must be a list or set of ids, got {type(a).__name__} {a!r}"[:200])
    try:
        return set(a)
    except TypeError as exc:
        raise MalformedAnswer(f"node_set answer holds an unhashable element: {exc}") from None


def _as_path(a: Any) -> list:
    if not isinstance(a, _SEQUENCES):
        raise MalformedAnswer(f"ordered_path answer must be a list of ids, got {type(a).__name__} {a!r}"[:200])
    return list(a)


def _as_real(a: Any) -> float:
    # T091 A7 — any ``numbers.Real`` but a bool (numpy scalars included, as
    # ``SimConfig`` accepts them); a non-finite value stays malformed.
    if isinstance(a, bool) or isinstance(a, np.bool_) or not isinstance(a, numbers.Real):
        raise MalformedAnswer(f"scalar answer must be a number, got {type(a).__name__} {a!r}"[:200])
    value = float(a)
    if not math.isfinite(value):
        raise MalformedAnswer(f"scalar answer must be finite, got {a!r}"[:200])
    return value


def _partial(config: Any, default: bool) -> bool:
    value = config.get("partial", default)
    if not isinstance(value, bool):
        raise ValueError(f"grader config 'partial' must be a bool, got {value!r}")
    return value


def _given_prefix(config: Any) -> int:
    value = config.get("given_prefix", 0)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"grader config 'given_prefix' must be a non-negative int, got {value!r}")
    return value


def _given_suffix(config: Any) -> int:
    value = config.get("given_suffix", 0)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"grader config 'given_suffix' must be a non-negative int, got {value!r}")
    return value


def _grade_node_set(a: Any, k: Any, partial: bool) -> float:
    """Jaccard ``|A∩K| / |A∪K|`` (partial) or exact set equality."""
    a_set, k_set = _as_set(a), set(k)
    if not partial:
        return 1.0 if a_set == k_set else 0.0
    union = a_set | k_set
    if not union:
        return 1.0  # both empty -> equal
    return len(a_set & k_set) / len(union)


def _grade_ordered_path(a: Any, k: Any, partial: bool, given: int = 0, given_end: int = 0) -> float:
    """1.0 iff equal; longest-common-prefix ratio when ``partial``, the first
    ``given`` and last ``given_end`` nodes (stated by the question) earning
    nothing."""
    a_seq, k_seq = _as_path(a), list(k)
    if a_seq == k_seq:
        return 1.0
    if not partial:
        return 0.0
    if given_end:
        tail = k_seq[-given_end:]
        if a_seq[-given_end:] == tail:
            a_seq = a_seq[:-given_end]
        k_seq = k_seq[:-given_end]
    lcp = 0
    for x, y in zip(a_seq, k_seq):
        if x != y:
            break
        lcp += 1
    span = max(len(a_seq), len(k_seq)) - given
    if span <= 0:
        return 0.0
    return max(0, lcp - given) / span


def _grade_scalar(a: Any, k: Any, tol: float) -> float:
    """1.0 if ``|a - k| <= tol`` (boundary inclusive), else 0.0."""
    return 1.0 if abs(_as_real(a) - float(k)) <= tol else 0.0


# ---- json: the shape check and per-item credit ----------------------------


@dataclass(frozen=True)
class ItemShape:
    """The declared shape of one item of a set-valued ``json`` key
    (``GraderSpec.config["items"]``; see the module docstring)."""

    fields: tuple[str, ...]
    label: Optional[str] = None
    sep: Optional[str] = None


def item_shape(spec: GraderSpec) -> Optional[ItemShape]:
    """The grader's ``items`` declaration parsed, ``None`` without one.

    Raises:
        ValueError: a declaration on a kind other than ``json``, an unknown
            entry, ``fields`` that are not distinct names, a ``label`` that
            is not one of them (or is the only one), or an empty ``sep``.
    """
    raw = spec.config.get("items")
    if raw is None:
        return None
    if spec.kind != "json":
        raise ValueError(f"grader config 'items' applies to kind 'json' only, got kind {spec.kind!r}")
    if not isinstance(raw, Mapping) or not set(raw) <= {"fields", "label", "sep"}:
        raise ValueError(f"grader config 'items' must be a mapping of fields / label / sep, got {raw!r}")
    fields = raw.get("fields")
    if (
        not isinstance(fields, _SEQUENCES)
        or not fields
        or not all(isinstance(f, str) and f for f in fields)
        or len(set(fields)) != len(fields)
    ):
        raise ValueError(f"grader config 'items.fields' must be a list of distinct field names, got {fields!r}")
    label = raw.get("label")
    if label is not None and (label not in fields or len(fields) < 2):
        raise ValueError(f"grader config 'items.label' must be one of two or more fields {list(fields)}, got {label!r}")
    sep = raw.get("sep")
    if sep is not None and (not isinstance(sep, str) or not sep):
        raise ValueError(f"grader config 'items.sep' must be a non-empty string, got {sep!r}")
    return ItemShape(tuple(fields), label, sep)


def _is_empty(a: Any) -> bool:
    """An answer that says nothing — what the reports count as an abstention."""
    return a is None or (isinstance(a, (str, dict, *_COLLECTIONS)) and len(a) == 0)


def _json_type(value: Any) -> str:
    """The JSON type a value reads as (``bool`` is not a number)."""
    if isinstance(value, Mapping):
        return "mapping"
    if isinstance(value, _SEQUENCES):
        return "list"
    if isinstance(value, str):
        return "string"
    if isinstance(value, (bool, np.bool_)):
        return "bool"
    if isinstance(value, numbers.Real):
        return "number"
    return type(value).__name__


def _check_json_shape(a: Any, k: Any) -> None:
    if k is None or _is_empty(a):
        return
    want, got = _json_type(k), _json_type(a)
    if want != got:
        raise MalformedAnswer(f"json answer must be a {want}, as the key is, got {got} {a!r}"[:200])


def _split(text: str, sep: Optional[str], count: int) -> Optional[tuple[str, ...]]:
    parts = (text,) if count == 1 else tuple(text.split(sep)) if sep is not None else ()
    return parts if len(parts) == count and all(parts) else None


def _item(raw: Any, shape: ItemShape) -> Optional[tuple[Any, ...]]:
    """One list element as its field values, ``None`` when it does not fit."""
    fields = shape.fields
    if isinstance(raw, str):
        return _split(raw, shape.sep, len(fields))
    if isinstance(raw, Mapping):
        if set(raw) != set(fields):
            return None
        values = tuple(raw[f] for f in fields)
    elif isinstance(raw, _SEQUENCES) and len(raw) == len(fields):
        values = tuple(raw)
    else:
        return None
    return values if all(isinstance(v, (str, bool, numbers.Real)) for v in values) else None


def _items(value: Any, shape: ItemShape) -> tuple[set[tuple[Any, ...]], list[Any]]:
    """``(items, misfits)`` of a mapping or list — a repeated item is one
    item, a misfit is an entry that is not an item of ``shape``."""
    items: set[tuple[Any, ...]] = set()
    misfits: list[Any] = []
    if isinstance(value, Mapping):
        for packed, last in value.items():
            head = _split(packed, shape.sep, len(shape.fields) - 1) if isinstance(packed, str) else None
            if head is None or not isinstance(last, (str, bool, numbers.Real)):
                misfits.append({packed: last})
            else:
                items.add((*head, last))
        return items, misfits
    for raw in value:
        item = _item(raw, shape)
        if item is None:
            misfits.append(raw)
        else:
            items.add(item)
    return items, misfits


def check_items(objective: Any) -> None:
    """Refuse an ``items`` declaration its own key does not fit — called
    before turn 0, so a bad declaration costs nothing.

    Raises:
        ValueError: whatever :func:`item_shape` refuses, or a key that is not
            a mapping or list of items of the declared shape.
    """
    if not isinstance(objective, AnswerObjective):
        return
    shape = item_shape(objective.grader)
    if shape is None:
        return
    key = objective.key.value
    if not isinstance(key, (Mapping, *_SEQUENCES)):
        raise ValueError(f"grader config 'items' needs a mapping or list key, got {type(key).__name__}")
    if isinstance(key, Mapping) and len(shape.fields) < 2:
        raise ValueError("grader config 'items' needs at least two fields for a mapping key")
    misfits = _items(key, shape)[1]
    if misfits:
        raise ValueError(f"grader config 'items' {list(shape.fields)} does not fit the key's entry {misfits[0]!r}")


def _overlap(named: set[Any], key: set[Any], misfits: int) -> dict[str, Any]:
    """F1 / precision / recall of two item sets; each misfit is a named item
    that is wrong. Nothing named scores 0 — unless the key is empty too."""
    hits, n_named = len(named & key), len(named) + misfits
    both_empty = not n_named and not key
    return {
        "f1": 1.0 if both_empty else 2 * hits / (n_named + len(key)),
        "precision": hits / n_named if n_named else float(both_empty),
        "recall": hits / len(key) if key else float(both_empty),
        "hits": hits,
        "named": n_named,
        "key": len(key),
    }


def score_items(objective: Any, answer: Optional[Answer]) -> Optional[dict[str, Any]]:
    """Per-item credit for ``answer`` (``None`` = no commit, or an aborted
    one), or ``None`` when the objective's grader declares no ``items``.

    Returns ``{"f1", "precision", "recall", "hits", "named", "key"}`` over
    the item sets, every field of an item having to match. With a ``label``
    declared, ``"ignoring"`` names it and ``"unlabelled"`` holds the same six
    numbers with that field dropped from both sides (so one pair named under
    two labels is one item there). ``"malformed"``, only when non-zero, counts
    entries that are not items: each is named and wrong. No commit, an empty
    answer and an answer of the wrong container all score 0.
    """
    if not isinstance(objective, AnswerObjective):
        return None
    shape = item_shape(objective.grader)
    if shape is None:
        return None
    key = objective.key.value
    key_items, _ = _items(key, shape)
    if answer is None or answer.value is None:
        # Not committing is never credit, not even against an empty key.
        named, misfits, committed = set(), 0, False
    else:
        committed = _json_type(answer.value) == _json_type(key) or _is_empty(answer.value)
        named, bad = _items(answer.value, shape) if committed and not _is_empty(answer.value) else (set(), [])
        misfits = len(bad)

    def read(a: set[Any], k: set[Any]) -> dict[str, Any]:
        out = _overlap(a, k, misfits)
        return out if committed else {**out, "f1": 0.0, "precision": 0.0, "recall": 0.0}

    out = read(named, key_items)
    if misfits:
        out["malformed"] = misfits
    if shape.label is not None:
        at = shape.fields.index(shape.label)
        out["ignoring"] = shape.label
        out["unlabelled"] = read(*({i[:at] + i[at + 1:] for i in side} for side in (named, key_items)))
    return out


def _grade_json(a: Any, k: Any, spec: GraderSpec) -> float:
    """Deep equality; an unequal answer is then checked for its shape, so the
    record says "malformed" rather than a silent 0."""
    if a == k:
        return 1.0
    _check_json_shape(a, k)
    shape = item_shape(spec)
    if shape is not None and not _is_empty(a):
        misfits = _items(a, shape)[1]
        if misfits:
            raise MalformedAnswer(
                f"json answer entry {misfits[0]!r} is not an item of fields {list(shape.fields)}"[:200]
            )
    return 0.0


def grade_answer(answer: Answer, key: Answer, spec: GraderSpec) -> float:
    """Grade ``answer`` against ``key``, dispatching on ``spec.kind``.

    Returns a score in ``[0.0, 1.0]``. Values are opaque JSON-ish payloads
    compared structurally; the exact per-kind formulas are documented in the
    module docstring. Partial-credit behaviour is driven by ``spec.config``
    (``"partial"`` for node_set / ordered_path, ``"tol"`` for scalar).
    Raises :class:`ValueError` on an unknown kind or a non-bool
    ``partial``, and :class:`MalformedAnswer` on an answer of the wrong shape.
    """
    config = spec.config
    if spec.kind == "node_set":
        return _grade_node_set(
            answer.value, key.value, partial=_partial(config, True)
        )
    if spec.kind == "ordered_path":
        return _grade_ordered_path(
            answer.value, key.value, partial=_partial(config, False),
            given=_given_prefix(config), given_end=_given_suffix(config),
        )
    if spec.kind == "node_id":
        return 1.0 if answer.value == key.value else 0.0
    if spec.kind == "scalar":
        return _grade_scalar(answer.value, key.value, tol=float(config.get("tol", 0.0)))
    if spec.kind == "json":
        return _grade_json(answer.value, key.value, spec)
    raise ValueError(f"unknown grader kind: {spec.kind!r}")


def grade_outcome(trace: Timeline, scorer: Callable[[Any], float], target: Any) -> float:
    """Score an outcome by invoking the opaque ``scorer`` on the whole ``trace``.

    The scorer receives the full :class:`~alienbio.suite.types.Timeline` (it picks
    whatever it needs, e.g. the final :class:`~alienbio.protocols.bio.WorldState`)
    and its return value is passed through as a float, unmodified. ``target`` is
    opaque context kept for interface symmetry with
    :class:`~alienbio.suite.types.OutcomeObjective`; it is never inspected here —
    a scorer that needs it closes over it. The trace is never inspected
    semantically by this function.
    """
    del target  # opaque; scorers close over any context they need
    return float(scorer(trace))
