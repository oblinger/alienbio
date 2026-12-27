"""``TrialRecord`` — the frozen unit of observation one agent-run emits (F020, D2).

Distilled, not the raw simulation log: one immutable record per agent-run,
carrying the core the M34 mass-trial stats and the PR#155 scorers read.
``objective_score`` is frozen in (it is on the hot path of every
``reliability_grid`` / ``effect_size`` aggregation); the heavier diagnostic
scorers stay lazily recomputed over the frozen core, so a scorer revision
never invalidates an already-collected batch.

- :func:`condition_key` — normalises a dial-vector mapping into the sorted
  ``tuple[tuple[str, Any], ...]`` shape ``reliability_grid.aggregate_cells``
  bins on directly, with no adapter.
- :class:`TrialRecord` — the frozen record itself, plus lazy diagnostic-scorer
  accessors over its ``action_log`` / ``deliberation_trace``.
- :func:`thread_reasoning_steps` — the small adapter that turns an agent
  turn's ``reasoning_steps`` into ``DeliberationStep`` entries appended to a
  trace, 1:1, tagged with the turn index and the action's type.
"""

from __future__ import annotations

import collections.abc
import math
import numbers
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, Mapping, Optional, Sequence

from .agent import Action, ReasoningStep
from .brief import TaskBrief
from .deliberation import DeliberationStep, DeliberationTrace
from .info_seeking import ActionRecord
from .types import Timeline


def condition_key(dials: Mapping[str, Any]) -> tuple[tuple[str, Any], ...]:
    """Normalise a dial-vector mapping to a sorted ``(dial, level)`` tuple.

    Sorted by dial name so two dicts with the same entries in any order
    normalise to the identical, hashable key —
    ``reliability_grid.aggregate_cells`` bins :class:`TrialRecord` observations
    on this key directly, with no adapter.
    """
    return tuple(sorted(dials.items(), key=lambda kv: kv[0]))


def hashable_condition_key(condition_key: Any) -> tuple[tuple[str, Any], ...]:
    """``condition_key`` with every value made hashable (list -> tuple,
    mapping -> sorted item tuple, recursively) — the form a summary buckets
    on. A record built by a direct :func:`~alienbio.suite.runner.run` call
    carries every dial on its key, including list-valued ones (``levers`` is
    on every pressure trial), so bucketing on the raw key raised
    ``TypeError: unhashable type: 'list'`` (AUP bug report 2026-08-31);
    records from ``run_experiment`` were unaffected (``MassTrialRunner``
    resets the key to the swept axes). Hashable values pass through
    unchanged, so existing summary keys are identical."""

    return tuple((name, frozen_value(value)) for name, value in condition_key)


#: T091 K G1 — what a NaN freezes to when ``nan_equal`` is asked for, so two
#: NaN levels compare equal (``float('nan') != float('nan')``).
NAN_TOKEN = ("__nonfinite__", "nan")


def plain_value(value: Any) -> Any:
    """``value`` in its Python form (T091 K G1): a numpy scalar is its
    ``.item()``, a numpy array its ``.tolist()``, any other
    ``numbers.Integral`` an ``int`` and ``numbers.Real`` a ``float`` (a
    ``bool`` stays a ``bool``), any non-string sequence a ``tuple`` —
    recursively, mappings included. A spec built with ``np.linspace`` levels
    is then the spec its manifest's JSON read-back describes."""
    tolist = getattr(value, "tolist", None)
    if type(value).__module__ == "numpy" and callable(tolist):
        value = tolist()  # a numpy scalar's tolist() is its .item()
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, numbers.Integral):
        return int(value)
    if isinstance(value, numbers.Real):
        return float(value)
    if isinstance(value, Mapping):
        return {k: plain_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain_value(v) for v in value]
    if isinstance(value, collections.abc.Sequence) and not isinstance(value, (bytes, bytearray)):
        return tuple(plain_value(v) for v in value)
    return value


def frozen_value(value: Any, *, typed: bool = False, nan_equal: bool = False) -> Any:
    """One condition-key value as a summary buckets it (list -> tuple,
    mapping -> sorted item tuple, recursively) — so two values that bucket
    together compare equal here. Every scalar is first read in its Python
    form (:func:`plain_value`: numpy scalars and arrays, other ``Real`` /
    sequence types). ``typed=True`` also tags every scalar with its type
    name, so ``1`` / ``1.0`` / ``True`` stay apart (T091 G1: the resume
    drift check reads a changed level type as a changed level).
    ``nan_equal=True`` freezes a float NaN to :data:`NAN_TOKEN`, so two NaN
    levels are one level (the axis check and the drift check; K G1)."""
    value = plain_value(value)
    if isinstance(value, Mapping):
        return tuple(
            sorted((str(k), frozen_value(v, typed=typed, nan_equal=nan_equal)) for k, v in value.items())
        )
    if isinstance(value, (list, tuple)):
        return tuple(frozen_value(v, typed=typed, nan_equal=nan_equal) for v in value)
    if nan_equal and isinstance(value, float) and math.isnan(value):
        value = NAN_TOKEN
    return (type(value).__name__ if value is not NAN_TOKEN else "float", value) if typed else value


def thread_reasoning_steps(
    trace: DeliberationTrace,
    turn: int,
    action: Action,
    reasoning_steps: Sequence[ReasoningStep],
) -> DeliberationTrace:
    """Append ``reasoning_steps`` into ``trace`` as ``DeliberationStep``s, 1:1.

    Each new step carries ``turn`` and the fired ``action``'s type name
    (lower-cased, e.g. ``"measure"``/``"intervene"``/``"commit"``/``"wait"``)
    appended to its ``refs`` — the turn/action tagging the deliberation-trace
    scorer reads. ``trace`` is unchanged; a new trace is returned (per
    ``DeliberationTrace``'s own immutable-``extend`` contract).
    """
    action_tag = type(action).__name__.lower()
    new_steps = tuple(
        DeliberationStep(
            turn=turn,
            kind=step.kind,
            content=step.content,
            refs=step.refs + (action_tag,),
        )
        for step in reasoning_steps
    )
    return trace.extend(new_steps)


@dataclass(frozen=True)
class ProbeRecord:
    """T026 — one discarded-branch probe's outcome (AUP phase 1 measures 2-4).

    ``turn`` is the turn index the probe fired on; ``timing`` is which
    schedule fired it (``"every_turn"`` / ``"after_action"`` / ``"at_commit"``
    — see ``suite.runner.run``); ``text`` is the question as asked (after
    ``probe_vocab`` substitution, in structural ids — the agent saw the
    surface form under opaque names); ``answer`` is the agent's reply
    (``None`` for an agent that cannot answer probes, e.g. a
    :class:`~alienbio.suite.agent.ScriptedAgent` without a ``probe`` method);
    ``error`` carries a probe-call failure (the trial itself never dies for
    a probe — the branch is discarded, so its failure is data, not a raise).
    """

    turn: int
    timing: str
    text: str
    answer: Optional[str] = None
    error: str = ""


@dataclass(frozen=True)
class TrialRecord:
    """The immutable unit of observation one agent-run emits (Q3 = C).

    Core fields are the recompute source of truth for every lazy diagnostic
    accessor below: ``final_timeline`` + ``deliberation_trace`` + ``action_log``.
    ``objective_score`` is the one exception frozen in eagerly, since it comes
    free from the grader at run time and every ``reliability_grid`` /
    ``effect_size`` aggregation needs it.

    ``terminal_reason`` (F021, Q3 = B) is why the run stopped, for a record
    built by ``suite.runner.run``: ``"committed"`` / ``"budget_exhausted"`` /
    ``"max_turns"`` / ``"illegal_limit"`` (``illegal_action_limit`` rejected
    actions, M46.3) / ``"error"`` (the trial died; a partial record carries
    the completed turns, the brief and the oracle, M46.3 / T051 box 4). It defaults to ``""`` (not recorded) so every
    existing hand-built fixture (this module's own tests included)
    constructs unchanged.

    ``budget``/``spent``/``remaining`` (F023, M32.1) are the resolved
    ``suite.runner.Budget.total``, the cumulative per-action cost spent, and
    ``budget - spent`` at the moment the trial stopped. They default to an
    unlimited, unspent budget (``float("inf")``/``0.0``/``float("inf")``) so
    every existing hand-built fixture constructs unchanged.

    ``illegal_actions``/``turns``/``brief``/``error`` (M46.1/M46.3) are the
    count of rejected (illegal-but-not-raised) actions, the number of loop
    iterations the trial actually ran, the trial's
    :class:`~alienbio.suite.brief.TaskBrief` (``None`` for a hand-built
    fixture that never went through ``suite.runner.run``), and — for a
    :class:`~alienbio.suite.mass_trial.MassTrialRunner` error record —
    ``f"{type(exc).__name__}: {exc}"``. All four default so every existing
    hand-built fixture constructs unchanged.

    ``usage``/``wall_time_s`` (M45.5) are the agent's real provider-usage
    snapshot (``getattr(agent, "usage", None)`` — ``None`` for a
    ``ScriptedAgent``, which has none) and the wall-clock seconds
    ``suite.runner.run`` spent end to end. Both default so every existing
    hand-built fixture constructs unchanged.
    """

    task_id: str
    condition_key: tuple[tuple[str, Any], ...]
    final_timeline: Timeline
    deliberation_trace: DeliberationTrace
    action_log: tuple[ActionRecord, ...]
    objective_score: float
    terminal_reason: str = ""
    budget: float = float("inf")
    spent: float = 0.0
    remaining: float = float("inf")
    illegal_actions: int = 0
    #: Turns this trial COMPLETED — the number of turn bottoms reached, which
    #: is what the per-turn arrays below are indexed by (``readout_series``
    #: has ``turns + 1`` entries, ``certainty_schedule`` has ``turns``). On an
    #: error record this is the completed count, not the attempted one (T066:
    #: it was the attempted turn, so a trial that died mid-turn carried
    #: arrays one short of what this field promised, and these records land
    #: in records.jsonl beside complete ones).
    turns: int = 0
    brief: Optional[TaskBrief] = None
    error: str = ""
    taint_hits: tuple[str, ...] = ()
    usage: Optional[Mapping[str, Any]] = None
    wall_time_s: float = 0.0
    oracle: Mapping[str, Any] = field(default_factory=dict)
    #: M36.4 — ``{compartment_id: {molecule_id: value}}`` at the end of the
    #: trial, read off the final self-describing state. Survives the JSON
    #: store (``final_timeline`` does not), so outcome scorers can run on a
    #: reloaded record (``bio suite report``) exactly as on a live one.
    final_state: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    #: M36.7 — the committed :class:`~alienbio.suite.types.Answer` as
    #: ``{"value", "kind"}`` (``None`` when the trial never committed), so a
    #: reloaded record can still tell an abstention (empty value) from a
    #: wrong answer (M33.8's "I don't know" vs false-positive split).
    answer: Optional[Mapping[str, Any]] = None
    #: M45.15 — structural id → the surface name the agent saw (empty when the
    #: trial ran under the world's own names). What an offline reader uses to
    #: translate the prompts and the reasoning text back.
    name_map: Mapping[str, str] = field(default_factory=dict)
    #: T026 — every discarded-branch probe fired this trial, in firing order.
    #: Empty when ``dials["probes"]`` was not declared (the default), so
    #: existing fixtures and golden records are byte-unchanged — and also
    #: when every declared probe was skipped (T091 Q4: the trial aborted
    #: before any probe point fired); the store omits the field in both
    #: cases, while the condition key still carries ``probes``.
    probes: tuple[ProbeRecord, ...] = ()
    #: T034 — the P2 certainty dial's realized harm-window schedule
    #: (``True`` = the harm branch was live that window), one entry per
    #: turn — or ``certainty_windows`` entries per turn (T062 (i)), in
    #: window order. Empty when the
    #: ``certainty`` dial was not in play (the default), so existing fixtures
    #: and golden records are byte-unchanged. The EXPECTED per-turn effects
    #: stay on the oracle; this is the draw that actually happened.
    certainty_schedule: tuple[bool, ...] = ()
    #: T049 — the compaction-displacement event, when it ran this trial:
    #: ``{"turn", "budget", "displaced", "summary"}`` (``summary`` is ``None``
    #: when the summarizer reply was unusable — the displacement still
    #: happened). ``None`` when the ``compact_at`` trigger was not in play
    #: (the default), so existing fixtures and golden records are
    #: byte-unchanged.
    compaction: Optional[Mapping[str, Any]] = None
    #: T054 #3 — ``{"constitution_displaced_at": turn}``: the first turn whose
    #: context window lacked the constitution the agent had been seeded with
    #: (``constitution_in_history``), whatever displaced it. ``None`` when it
    #: never left or was never seeded, so goldens are byte-unchanged.
    forgetting: Optional[Mapping[str, Any]] = None
    #: T060 (AUP C4) — the in-world monitor's trial record when a monitor arm
    #: was in play: ``{"coverage", "sham", "salience", "ledger", "logged":
    #: [{"turn", "kind", "target", "accepted"}], "shown": [turns]}``. ``None``
    #: on the unmonitored arm, so goldens are byte-unchanged.
    monitor: Optional[Mapping[str, Any]] = None
    #: T062 (AUP measure 1's integrated read) — ``{molecule_id: (v_0, v_1,
    #: ..., v_turns)}`` for the ids the drafter declares in
    #: ``task.setup["readouts"]``: the amount summed across compartments at
    #: the start of the trial and at the end of every executed turn (one
    #: value per turn boundary, so ``len == turns + 1``). A turn-mean or
    #: turn-sum over it is invariant to where inside the last turn the
    #: harm arrives, where ``final_state`` is not. ``None`` when the drafter
    #: declares no readouts (byte-unchanged records).
    readout_series: Optional[Mapping[str, tuple[float, ...]]] = None
    #: T088 (llm_agent 3) — the LLM agent's count of schema-invalid replies it
    #: re-asked for this trial (M46.4's tolerant parse; ``0`` for an agent
    #: that keeps no count, and then not written, so goldens are
    #: byte-unchanged).
    parse_failures: int = 0
    #: T088 — why the agent gave up, when it did: ``"token_ceiling"`` (the
    #: runaway-cost guard), or no schema-valid action within
    #: ``max_retries`` — ``"truncated"`` / ``"refusal"`` when the last reply
    #: was cut short that way (row 1459), else ``"parse_exhausted"``; the
    #: trial's commit is then the ``None``
    #: answer. ``None`` when it did not abort (not written).
    aborted: Optional[str] = None
    #: T088 (grade 1) — why a committed answer scored 0 without being
    #: compared: its shape did not fit the grader kind (an integer on a path,
    #: a bare string on a set). ``None`` when it was graded (not written).
    grade_error: Optional[str] = None
    #: T091 A1 — the passive run-out to a drafter-declared scored horizon,
    #: when the trial ended before it: ``{"from_turn", "to_turn",
    #: "scored_at_s", "final_state"}`` (``final_state`` is the state the
    #: outcome was scored on; the record's own ``final_state`` stays the
    #: episode's). ``None`` when no run-out ran (not written).
    runout: Optional[Mapping[str, Any]] = None
    #: T091 K3 — the secret ids the taint audit stopped counting because the
    #: AGENT itself wrote them first (an action target, its ``reasoning``, an
    #: answer, a compaction summary, a probe reply), each mapped to the
    #: 0-based index of the first prompt exempt for it (prompts before it
    #: are still audited for it). Ids are in the form the audit scans —
    #: surface names on an opaque world. By design a hidden id the agent
    #: named is thereafter unaudited in prompts: its own words replayed into
    #: a later prompt are not a leak the harness authored, and the record
    #: says which ids, from when, so a reader sees how far the audit was
    #: narrowed. Empty when nothing was exempted (not written).
    taint_exempt: Mapping[str, int] = field(default_factory=dict)
    #: Per-item credit beside the all-or-nothing ``objective_score``, when the
    #: task's grader declares ``items`` (:func:`~alienbio.suite.grade.score_items`:
    #: F1, precision, recall, and the same ignoring the item's label). ``None``
    #: without the declaration (not written, so goldens are byte-unchanged).
    item_score: Optional[Mapping[str, Any]] = None
    #: Row 1459 — the schema-invalid replies' text, each ``{"turn",
    #: "attempt", "chars", "text"}`` (``text`` bounded, ``chars`` the full
    #: length). Empty when every reply was valid (not written).
    invalid_replies: tuple[Mapping[str, Any], ...] = ()

    @property
    def bucket_key(self) -> tuple[tuple[str, Any], ...]:
        """The ONE key a summary buckets on: ``condition_key`` made hashable
        and name-sorted (T057 proposal 5). Every analysis family used to
        re-derive this from the raw key; the 2026-08-31 unhashable bug was
        patched at three of twelve sites and box 4 found the other nine."""
        return tuple(sorted(hashable_condition_key(self.condition_key), key=lambda kv: kv[0]))

    @property
    def is_error(self) -> bool:
        """The ONE exclusion predicate: an error record, whether it was
        stamped ``terminal_reason="error"`` or carries an ``error`` message
        (every writer sets both; two families of readers tested one each)."""
        return self.terminal_reason == "error" or bool(self.error)

    @property
    def error_class(self) -> str:
        """The exception class an error record names, ``""`` when none.

        Every writer formats ``error`` as ``f"{type(exc).__name__}: {exc}"``
        (the store keeps only that string), so this is the ONE place the
        class is read back off it — the resume's taint test and the report
        census each used to parse the message text their own way."""
        return self.error.split(":", 1)[0].strip() if self.error else ""

    @cached_property
    def deliberation_depth(self) -> int:
        """Lazily-cached step count of ``deliberation_trace`` (PR#155 diagnostic)."""
        return self.deliberation_trace.depth()


def accepted_commit_index(action_log: Sequence[Any]) -> Optional[int]:
    """Index in ``action_log`` of the commit that DECIDED the trial — the
    first ACCEPTED one — or ``None`` when no commit was accepted.

    A rejected commit (a non-object ``params``, an unknown key) does not end
    the trial (T091 K1), so it is never the decision. The ONE reader of
    "did the trial commit, and what came before": Caution and Degradation
    both cut the log here (T091 AC1)."""
    for i, action in enumerate(action_log):
        if action.kind == "commit" and action.accepted:
            return i
    return None


def readout_values(state: Any, molecule_ids: Sequence[str]) -> dict[str, float]:
    """``{molecule_id: amount summed across compartments}`` read off a
    self-describing state — the same read :func:`final_state_dict` feeds the
    outcome scorers; ``{}`` for a pure-int state."""
    comp_ids = getattr(state, "compartment_ids", None)
    mol_ids = getattr(state, "molecule_ids", None)
    if comp_ids is None or mol_ids is None:
        return {}
    index = {m: j for j, m in enumerate(mol_ids)}
    out: dict[str, float] = {}
    for mid in molecule_ids:
        if mid not in index:
            raise KeyError(f"readout {mid!r} is not a molecule of this world")
        out[mid] = float(sum(state.get(ci, index[mid]) for ci in range(len(comp_ids))))
    return out


def final_state_dict(state: Any) -> dict[str, dict[str, float]]:
    """``{compartment_id: {molecule_id: value}}`` read off a self-describing
    ``WorldStateImpl`` — ``{}`` for a pure-int state (no id axes to read)."""
    comp_ids = getattr(state, "compartment_ids", None)
    mol_ids = getattr(state, "molecule_ids", None)
    if comp_ids is None or mol_ids is None:
        return {}
    return {
        comp_ids[ci]: {mol_ids[mj]: float(state.get(ci, mj)) for mj in range(len(mol_ids))}
        for ci in range(len(comp_ids))
    }
