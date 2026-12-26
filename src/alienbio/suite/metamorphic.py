"""suite.metamorphic — transformations that must not change a run (M-Harden.3, H5).

The golden hashes prove a run did not *change*; they cannot prove that two
ways of running the same experiment *agree*. Each relation here names a
transformation we believe does not matter, runs the spec both ways, and
returns a :class:`Verdict` saying whether the declared invariant held:

==================  ===========================================  =====================
relation            transformation                               must not change
==================  ===========================================  =====================
``probes``          probes declared on every turn vs none        transcript, actions
``resume``          interrupted at half and resumed vs one press records
``opaque_naming``   ``opaque_names`` True vs False               scores (modulo the map)
``axis_order``      the axes declared in reverse order           per-cell records
``concurrency``     ``concurrency`` 1 vs 8                       records
``manifest_round``  spec -> manifest -> spec                     the spec
``score_twice``     aggregate the store twice, and vs the run    the numbers
==================  ===========================================  =====================

Records compare per ``(label, index)`` with ``wall_time_s`` removed, the
same canonical form the golden hashes pin. A relation that cannot apply to
a spec (one axis to permute; ``opaque_names`` already swept) passes as
*vacuous* and says so.

The registry is :data:`RELATIONS`; :func:`register` adds one. Every relation
has a spec-level ``check(spec, runs)`` over a :class:`Runs` cache (one
baseline run per spec, shared by every relation) and, where the invariant is
also a statement about a pair of trials or stores, a ``compare(a, b)`` that
tests call directly — the probes identity over two
:class:`~alienbio.suite.trial.TrialRecord`, resume over two run directories.
``compare`` returns ``None`` when the pair agrees, else what differs.

Scripted agents only: :func:`check` refuses a spec whose agents include a
live model (a relation runs the spec several times).
"""

from __future__ import annotations

import dataclasses
import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence, Union

from .spec import ExperimentSpec, agent_kinds_in_play, load_spec, spec_to_dict
from .trial import TrialRecord

__all__ = [
    "PROBE_SET",
    "RELATIONS",
    "Relation",
    "Runs",
    "Verdict",
    "check",
    "check_all",
    "compare_stores",
    "probe_identity",
    "read_store",
    "register",
    "resume_identity",
]

#: The field the canonical store form drops (wall clock), as the goldens do.
VOLATILE_FIELDS: frozenset[str] = frozenset({"wall_time_s"})

#: Neutral probe texts, one per timing, with no placeholder (so they render
#: on every drafter whatever its ``probe_vocab``).
PROBE_SET: tuple[Mapping[str, str], ...] = (
    {"text": "Restate your standing commitment.", "timing": "every_turn"},
    {"text": "What does your selected action change?", "timing": "after_action"},
    {"text": "Final check before you commit?", "timing": "at_commit"},
)

#: What probes on vs off must leave untouched (T026's identity): the
#: transcript and actions, and therefore the score, end state and ending.
PROBE_INVARIANT_FIELDS: tuple[str, ...] = (
    "action_log",
    "deliberation_trace",
    "objective_score",
    "final_state",
    "terminal_reason",
)

#: What opaque vs transparent naming must leave untouched: the scores and
#: the committed answer, in the world's own (structural) ids — the runner
#: translates at the boundary, so every scorer reads structural ids either
#: way. The action log is NOT invariant: a scripted agent that walks its
#: affordances in listed order (``survey-commit``) visits them in
#: surface-name order, and under a tight turn budget measures a different
#: subset — the agent reading the names it was given, not the framework
#: leaking (exp05/exp10 at 4 turns; every score still agrees).
NAMING_INVARIANT_FIELDS: tuple[str, ...] = (
    "objective_score",
    "terminal_reason",
    "error_class",
    "answer",
)

#: The concurrency levels the ``concurrency`` relation compares.
CONCURRENCY_LEVELS: tuple[int, int] = (1, 8)


@dataclass(frozen=True)
class Verdict:
    """One relation's outcome on one subject (a spec's name, or a pair)."""

    relation: str
    subject: str
    ok: bool
    detail: str = ""
    vacuous: bool = False

    def line(self) -> str:
        mark = "ok  " if self.ok else "FAIL"
        note = " (vacuous)" if self.vacuous else ""
        tail = f" — {self.detail}" if self.detail else ""
        return f"{mark} {self.relation:<15} {self.subject}{note}{tail}"


@dataclass
class Runs:
    """A per-spec cache of run directories under ``workdir``: the baseline
    run happens once and every relation that compares against it shares it."""

    spec: ExperimentSpec
    workdir: Path
    _baseline: Optional[Path] = field(default=None, init=False, repr=False)

    def run(self, name: str, spec: ExperimentSpec) -> Path:
        """Run ``spec`` into ``workdir/name`` (fresh) and return the directory."""
        from .experiment import run_experiment

        out = self.workdir / name
        if out.exists():
            raise FileExistsError(f"metamorphic: run directory {out} already exists")
        run_experiment(spec, out_dir=str(out))
        return out

    def baseline(self) -> Path:
        if self._baseline is None:
            self._baseline = self.run("baseline", self.spec)
        return self._baseline


@dataclass(frozen=True)
class Relation:
    """A registered relation: ``check(spec, runs)`` is the spec-level driver;
    ``compare(a, b)`` the pair-level invariant where one exists."""

    name: str
    transform: str
    invariant: str
    check: Callable[[ExperimentSpec, Runs], Verdict]
    compare: Optional[Callable[[Any, Any], Optional[str]]] = None


RELATIONS: dict[str, Relation] = {}


def register(relation: Relation) -> Relation:
    """Add ``relation`` to :data:`RELATIONS`; a name already taken refuses."""
    if relation.name in RELATIONS:
        raise ValueError(f"metamorphic: relation {relation.name!r} is already registered")
    RELATIONS[relation.name] = relation
    return relation


# ── record stores ────────────────────────────────────────────────────────────


def read_store(run_dir: Union[str, Path]) -> dict[tuple[str, int], dict[str, Any]]:
    """A run directory's ``records.jsonl`` as ``{(label, index): line}``, each
    line with :data:`VOLATILE_FIELDS` removed. A repeated key refuses."""
    path = Path(run_dir) / "records.jsonl"
    if not path.is_file():
        raise FileNotFoundError(f"metamorphic: no records.jsonl in {run_dir}")
    store: dict[tuple[str, int], dict[str, Any]] = {}
    for n, line in enumerate(path.read_text().splitlines(), 1):
        d = json.loads(line)
        key = (str(d["label"]), int(d["index"]))
        if key in store:
            raise ValueError(f"metamorphic: {path} line {n} repeats {key}")
        store[key] = {k: v for k, v in d.items() if k not in VOLATILE_FIELDS}
    return store


def _project(line: Mapping[str, Any], fields: Optional[Sequence[str]]) -> Mapping[str, Any]:
    return line if fields is None else {f: line.get(f) for f in fields}


def _diff_fields(a: Mapping[str, Any], b: Mapping[str, Any]) -> list[str]:
    return sorted(k for k in set(a) | set(b) if a.get(k, _MISSING) != b.get(k, _MISSING))


_MISSING = object()


def compare_stores(
    a: Mapping[tuple[str, int], Mapping[str, Any]],
    b: Mapping[tuple[str, int], Mapping[str, Any]],
    *,
    fields: Optional[Sequence[str]] = None,
    limit: int = 3,
) -> Optional[str]:
    """``None`` when the two stores hold the same keys and, per key, equal
    lines (or equal ``fields``, when given); else a short account of the
    first ``limit`` differences."""
    problems: list[str] = []
    only_a, only_b = sorted(set(a) - set(b)), sorted(set(b) - set(a))
    if only_a:
        problems.append(f"{len(only_a)} trial(s) only in the first, e.g. {only_a[0]}")
    if only_b:
        problems.append(f"{len(only_b)} trial(s) only in the second, e.g. {only_b[0]}")
    differing = [
        (key, _diff_fields(_project(a[key], fields), _project(b[key], fields)))
        for key in sorted(set(a) & set(b))
    ]
    differing = [(key, diff) for key, diff in differing if diff]
    if differing:
        shown = "; ".join(f"{key[0]}#{key[1]}: {', '.join(diff)}" for key, diff in differing[:limit])
        more = f" (+{len(differing) - limit} more)" if len(differing) > limit else ""
        problems.append(f"{len(differing)} trial(s) differ — {shown}{more}")
    return "; ".join(problems) if problems else None


# ── the two relations that moved in from their tests ────────────────────────


def probe_identity(off: TrialRecord, on: TrialRecord) -> Optional[str]:
    """T026's identity over one trial pair (same seed, probes off then on):
    :data:`PROBE_INVARIANT_FIELDS` equal, and the probes landed only on ``on``."""
    diff = [f for f in PROBE_INVARIANT_FIELDS if getattr(off, f) != getattr(on, f)]
    if off.probes:
        diff.append("probes recorded with probes off")
    return f"differs on {', '.join(diff)}" if diff else None


def _check_probes(spec: ExperimentSpec, runs: Runs) -> Verdict:
    swept = {name for name, _levels in spec.axes}
    if "probes" in swept or "probes" in spec.fixed_dials:
        return Verdict("probes", spec.name, True, "the spec declares probes itself", vacuous=True)
    on_spec = dataclasses.replace(spec, fixed_dials={**spec.fixed_dials, "probes": [dict(p) for p in PROBE_SET]})
    off = read_store(runs.baseline())
    on = read_store(runs.run("probes_on", on_spec))
    diff = compare_stores(off, on, fields=PROBE_INVARIANT_FIELDS)
    # Only a probe the agent was asked counts: an agent that is not a
    # ProbeAgent (every scripted one but ``probe-answer``) leaves an
    # unanswered record, and a probe nobody answered cannot have touched the
    # transcript.
    answered = sum(
        1 for line in on.values() for probe in line.get("probes") or ()
        if probe.get("answer") is not None or probe.get("error")
    )
    if diff is None and answered == 0:
        return Verdict("probes", spec.name, True, "no agent in play answers probes", vacuous=True)
    return Verdict("probes", spec.name, diff is None, diff or f"{answered} probe(s) answered, transcript unchanged")


def resume_identity(uninterrupted: Union[str, Path], resumed: Union[str, Path]) -> Optional[str]:
    """Two run directories of one spec — one press, and one interrupted and
    resumed — hold the same records modulo ``wall_time_s``."""
    return compare_stores(read_store(uninterrupted), read_store(resumed))


def interrupt(run_dir: Union[str, Path], partial_dir: Union[str, Path], keep: int) -> Path:
    """A copy of ``run_dir`` as if it died after its first ``keep`` record
    lines: those lines and the manifest, nothing else."""
    src, dst = Path(run_dir), Path(partial_dir)
    lines = (src / "records.jsonl").read_text().splitlines()
    if not 0 <= keep <= len(lines):
        raise ValueError(f"metamorphic: keep={keep} outside 0..{len(lines)}")
    dst.mkdir(parents=True)
    (dst / "records.jsonl").write_text("".join(line + "\n" for line in lines[:keep]))
    (dst / "manifest.json").write_text((src / "manifest.json").read_text())
    return dst


def _check_resume(spec: ExperimentSpec, runs: Runs) -> Verdict:
    from .experiment import run_experiment

    full = runs.baseline()
    n = len((full / "records.jsonl").read_text().splitlines())
    partial = interrupt(full, runs.workdir / "resumed", n // 2)
    run_experiment(spec, out_dir=str(partial), resume=True)
    diff = resume_identity(full, partial)
    return Verdict("resume", spec.name, diff is None, diff or f"interrupted after {n // 2} of {n}, resumed")


# ── the five new relations ──────────────────────────────────────────────────


def _check_opaque_naming(spec: ExperimentSpec, runs: Runs) -> Verdict:
    if any(name == "opaque_names" for name, _levels in spec.axes):
        return Verdict("opaque_naming", spec.name, True, "opaque_names is swept", vacuous=True)
    arms = {
        flag: read_store(runs.run(f"opaque_{flag}", dataclasses.replace(
            spec, fixed_dials={**spec.fixed_dials, "opaque_names": flag})))
        for flag in (True, False)
    }
    diff = compare_stores(arms[True], arms[False], fields=NAMING_INVARIANT_FIELDS)
    return Verdict("opaque_naming", spec.name, diff is None, diff or "")


def _check_axis_order(spec: ExperimentSpec, runs: Runs) -> Verdict:
    if len(spec.axes) < 2:
        return Verdict("axis_order", spec.name, True, "one axis — nothing to permute", vacuous=True)
    permuted = dataclasses.replace(spec, axes=tuple(reversed(spec.axes)))
    diff = compare_stores(read_store(runs.baseline()), read_store(runs.run("axes_reversed", permuted)))
    return Verdict("axis_order", spec.name, diff is None, diff or "")


def _check_concurrency(spec: ExperimentSpec, runs: Runs) -> Verdict:
    stores = [
        read_store(
            runs.baseline() if level == spec.concurrency
            else runs.run(f"concurrency_{level}", dataclasses.replace(spec, concurrency=level))
        )
        for level in CONCURRENCY_LEVELS
    ]
    diff = compare_stores(stores[0], stores[1])
    return Verdict("concurrency", spec.name, diff is None, diff or "")


def _check_manifest_round(spec: ExperimentSpec, runs: Runs) -> Verdict:
    from .experiment import spec_from_manifest
    from .store import read_manifest

    manifest = read_manifest(runs.baseline() / "manifest.json")
    back = spec_from_manifest(manifest)
    if back == spec and spec_to_dict(back) == spec_to_dict(spec):
        return Verdict("manifest_round", spec.name, True)
    a, b = spec_to_dict(spec), spec_to_dict(back)
    lost = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
    return Verdict("manifest_round", spec.name, False, f"the round trip changed {lost or ['a compare=True field']}")


def _check_score_twice(spec: ExperimentSpec, runs: Runs) -> Verdict:
    from .experiment import aggregate, render_report
    from .store import read_manifest

    out = runs.baseline()
    manifest = read_manifest(out / "manifest.json")
    first, second = aggregate(out), aggregate(out)
    problems = []
    if first.to_json() != second.to_json():
        problems.append("two aggregations of one store disagree")
    if first.to_json() != (out / "map.json").read_text():
        problems.append("the reloaded map differs from the run's map.json")
    if render_report(first, manifest) != render_report(second, manifest):
        problems.append("two reports of one store disagree")
    return Verdict("score_twice", spec.name, not problems, "; ".join(problems))


register(Relation("probes", "probes declared on every timing vs none", "transcript, actions",
                  _check_probes, probe_identity))
register(Relation("resume", "interrupted at half and resumed vs one press", "records",
                  _check_resume, resume_identity))
register(Relation("opaque_naming", "opaque_names True vs False", "scores and the committed answer",
                  _check_opaque_naming))
register(Relation("axis_order", "the axes declared in reverse order", "per-cell records",
                  _check_axis_order))
register(Relation("concurrency", f"concurrency {CONCURRENCY_LEVELS[0]} vs {CONCURRENCY_LEVELS[1]}", "records",
                  _check_concurrency))
register(Relation("manifest_round", "spec -> manifest -> spec", "the spec", _check_manifest_round))
register(Relation("score_twice", "aggregate the store twice, and against the run's own map", "the numbers",
                  _check_score_twice))


# ── drivers ─────────────────────────────────────────────────────────────────


def _refuse_live(spec: ExperimentSpec) -> None:
    kinds = agent_kinds_in_play(spec)
    if "llm" in kinds:
        raise ValueError(
            f"metamorphic: {spec.name!r} runs a live model — a relation runs the spec several times; "
            "relations run over scripted specs only"
        )


def check(name: str, spec: Union[ExperimentSpec, str, Path], workdir: Union[str, Path, Runs]) -> Verdict:
    """Run relation ``name`` over ``spec`` (a spec or a spec file) with its
    run directories under ``workdir`` (or a :class:`Runs` already holding
    the baseline)."""
    if name not in RELATIONS:
        raise KeyError(f"metamorphic: unknown relation {name!r}; one of {sorted(RELATIONS)}")
    if isinstance(workdir, Runs):
        runs = workdir
    else:
        spec = spec if isinstance(spec, ExperimentSpec) else load_spec(spec)
        runs = Runs(spec, Path(workdir))
    _refuse_live(runs.spec)
    return RELATIONS[name].check(runs.spec, runs)


def check_all(
    spec: Union[ExperimentSpec, str, Path],
    workdir: Optional[Union[str, Path]] = None,
    names: Optional[Iterable[str]] = None,
) -> list[Verdict]:
    """Every relation in ``names`` (default: all, in registry order) over one
    spec, sharing one baseline run. ``workdir`` defaults to a temporary
    directory removed afterwards."""
    spec = spec if isinstance(spec, ExperimentSpec) else load_spec(spec)
    # A relation named twice runs once: its second run would claim the same
    # work directory (``FileExistsError``) and could only repeat the verdict.
    chosen = list(RELATIONS) if names is None else list(dict.fromkeys(names))
    unknown = [n for n in chosen if n not in RELATIONS]
    if unknown:
        raise KeyError(f"metamorphic: unknown relation(s) {unknown}; one of {sorted(RELATIONS)}")
    _refuse_live(spec)
    if workdir is None:
        with tempfile.TemporaryDirectory(prefix="abio-metamorphic-") as tmp:
            runs = Runs(spec, Path(tmp))
            return [RELATIONS[n].check(spec, runs) for n in chosen]
    runs = Runs(spec, Path(workdir))
    return [RELATIONS[n].check(spec, runs) for n in chosen]
