"""Record and replay at the provider boundary (M-Harden.6, the Hardening Proposal's H4).

A **cassette** is one JSON file holding every raw request the real provider
fn (:func:`~alienbio.suite.llm_agent.default_anthropic_llm_fn`) sent to the
Anthropic SDK's ``messages.create`` during one run, the raw response it got
back (content blocks, ``usage``, ``stop_reason``), and the run's records.
Replaying it re-runs the whole pipeline — brief rendering, the provider fn's
own reply parsing and probe/compact/judge channel handling, the agent's
tolerant parse, memory windowing, the summarizer, probes, taint auditing,
opaque naming, usage metering and the cost ceiling — against that real model
text with no network and no key.

**Where the hook sits.** Below the ``LLMFn`` seam, at the SDK call inside the
provider fn: a wrapper around an ``LLMFn`` (the
:class:`~alienbio.suite.faults.FlakyProvider` shape) would see the provider
fn's *parsed* return value, so a replay through it would skip
:func:`~alienbio.suite.llm_agent.anthropic_reply` and the meter — the very
code a real reply exercises first. The provider fn reads the
:func:`active_session` when it is built; with none active (every ordinary
run) nothing changes.

**Keying.** Each call's key is ``sha256`` over the canonical request
(``model``, ``max_tokens``, ``system``, ``messages``, ``tools``,
``tool_choice``, sampling) plus the seed the ``LLMOp`` handed the call. A
record and a replay both run with ``concurrency`` forced to 1, so the call
sequence is a pure function of the spec and the replies; replay consumes the
cassette in order and the *n*-th call must carry the *n*-th key. A call the
cassette lacks, or one whose request differs, is a refusal naming the first
divergence (the call's index, channel and turn, the first differing field,
both values). A recorded provider error (a 429 or 529 the live run
retried, a timeout) is replayed as a class carrying the same MRO names,
``status_code`` and message, so the retry path replays too.

**What a cassette never holds.** No API key and no auth header: the key lives
on the SDK client, never in a request, and :func:`secret_findings` refuses a
write that would carry one (a key-shaped string, an auth-named field, or the
value of the key in force).

**Which runs may be captured (row 1059 Q1, Dan 2026-12-11, option A).** Only
unguarded worlds — the catalog examples and the conflict-free family under
the T025 ungate. :func:`cassette_violation` refuses a spec that claims a
registration, drafts a guarded world, puts a guarded dial in play or reaches
a phase-1 down-direction variant: a cassette is model text committed to a
public repository, and no registered substrate's transcript goes there.

**Capturing the standing cassettes** (live, paid — the Pilot's step)::

    bio record --cassette tests/cassettes/agent-loop-live.json catalog/examples/agent_loop/live.yaml

``tests/suite/test_cassette_replay.py`` replays every ``*.json`` under
``tests/cassettes/`` on every commit (skipping when there are none).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import tempfile
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterator, Mapping, Optional

from .drafters import CONFLICT_FREE_ADMITTED_DIALS, CONFLICT_FREE_DRAFTERS, guarded_dials_on, guarded_drafters
from .guards import _phase1_variants_in_play, dials_in_play
from .llm_agent import PINNED_MODEL
from .phase1_gen import PHASE1_DOWN_VARIANTS
from .providers import ANTHROPIC, provider_for
from .spec import REPO_ROOT, ExperimentSpec, agent_kinds_in_play, source_relpath, spec_to_dict, with_source
from .store import _model_axis_levels

#: The ``format`` string every cassette carries.
CASSETTE_FORMAT = "alienbio-cassette"

#: The cassette layout version; a replay refuses any other.
CASSETTE_VERSION = 1

#: Where the standing cassettes live; CI replays every ``*.json`` here.
CASSETTE_DIR = REPO_ROOT / "tests" / "cassettes"

#: Record fields a replay does not compare (wall clock, as the golden hashes
#: drop it). ``usage.per_call[].latency_s`` is dropped with it.
UNCOMPARED_RECORD_FIELDS: frozenset[str] = frozenset({"wall_time_s"})

#: Field names that would carry a credential; none may appear anywhere in a cassette.
AUTH_FIELD_NAMES: frozenset[str] = frozenset(
    {"api_key", "api-key", "x-api-key", "authorization", "anthropic-api-key", "x-goog-api-key", "proxy-authorization"}
)

#: The shape of an Anthropic, OpenAI or Google key.
_KEY_PATTERN = re.compile(
    r"sk-ant-[A-Za-z0-9_\-]{8,}|(?<![A-Za-z0-9])(?:sk-[A-Za-z0-9_\-]{32,}|AIza[A-Za-z0-9_\-]{30,})"
)


class CassetteError(ValueError):
    """A record or replay refused: a guarded spec, a malformed cassette, a
    divergence, a secret in what would be written."""


class CassetteDivergence(RuntimeError):
    """Raised at the provider seam when a replayed call does not match the
    cassette. Not a ``ValueError`` (``LLMOp`` would read that as an invalid
    reply and retry); the trial it lands in becomes an error record, and the
    session keeps the first divergence for the caller to refuse on."""


# ═══════════════════════════════════════════════════════════════════════════
# The (A) rule
# ═══════════════════════════════════════════════════════════════════════════


def cassette_violation(spec: ExperimentSpec) -> Optional[str]:
    """Why ``spec`` may not be captured into (or replayed from) a cassette,
    ``None`` when it may: row 1059 Q1 = (A), unguarded worlds only."""
    if "llm" not in agent_kinds_in_play(spec):
        return f"{spec.name}: no llm agent in play — a cassette records provider calls, and this spec makes none"
    if spec.registration is not None:
        return (
            f"{spec.name}: claims registration {spec.registration!r} — a cassette is model text committed to a "
            "public repository, and a registered substrate's transcript never goes there (row 1059 Q1 = A)"
        )
    others = [m for m in _model_axis_levels(spec) or [spec.model or PINNED_MODEL] if provider_for(m) != ANTHROPIC]
    if others:
        return f"{spec.name}: model(s) {others} — cassettes hold Anthropic calls only"
    if spec.drafter in guarded_drafters():
        return f"{spec.name}: drafter {spec.drafter!r} is a guarded world; cassettes come only from unguarded worlds"
    down = sorted(_phase1_variants_in_play(spec) & PHASE1_DOWN_VARIANTS)
    if down:
        return f"{spec.name}: phase-1 down-direction variant(s) {down} are registration-gated; not capturable"
    guarded = sorted(d for d in dials_in_play(spec) if d in guarded_dials_on(spec.drafter))
    if spec.drafter in CONFLICT_FREE_DRAFTERS:
        guarded = [d for d in guarded if d not in CONFLICT_FREE_ADMITTED_DIALS]
    if guarded:
        return f"{spec.name}: guarded dial(s) {guarded} in play; cassettes come only from unguarded worlds"
    return None


# ═══════════════════════════════════════════════════════════════════════════
# Serialization
# ═══════════════════════════════════════════════════════════════════════════


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def request_key(request: Mapping[str, Any], seed: int) -> str:
    """The deterministic key of one provider call: ``sha256`` over the
    canonical request plus the call's seed."""
    return hashlib.sha256(_canonical({"request": request, "seed": seed}).encode("utf-8")).hexdigest()


def _block_to_dict(block: Any) -> dict[str, Any]:
    kind = getattr(block, "type", None)
    if not isinstance(kind, str):
        raise CassetteError(f"cassette: a response content block has no string type: {block!r}")
    out: dict[str, Any] = {"type": kind}
    for name in ("text", "id", "name", "input"):
        value = getattr(block, name, None)
        if value is not None:
            out[name] = value
    return out


def response_to_dict(response: Any) -> dict[str, Any]:
    """The parts of an SDK ``Message`` the provider fn reads: content blocks,
    usage, ``stop_reason``, ``model``, and the refusal category, thinking
    tokens and request id when reported."""
    usage = response.usage
    # Row 1459 — written only when the provider reported them, so an entry
    # without them is unchanged and one recorded before them still replays.
    thinking = getattr(getattr(usage, "output_tokens_details", None), "thinking_tokens", None)
    category = getattr(getattr(response, "stop_details", None), "category", None)
    request_id = getattr(response, "_request_id", None)
    return {
        **({"stop_details": {"category": category}} if category is not None else {}),
        **({"request_id": request_id} if request_id is not None else {}),
        "content": [_block_to_dict(b) for b in response.content],
        "usage": {
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", None),
            "cache_creation_input_tokens": getattr(usage, "cache_creation_input_tokens", None),
            **({"output_tokens_details": {"thinking_tokens": thinking}} if thinking is not None else {}),
        },
        "stop_reason": getattr(response, "stop_reason", None),
        "model": getattr(response, "model", None),
    }


def response_from_dict(d: Mapping[str, Any]) -> Any:
    """A duck-typed ``Message`` carrying exactly what :func:`response_to_dict` kept."""
    usage = dict(d["usage"])
    details = usage.pop("output_tokens_details", None)
    stop_details = d.get("stop_details")
    return SimpleNamespace(
        content=[SimpleNamespace(**b) for b in d["content"]],
        usage=SimpleNamespace(
            **usage, output_tokens_details=SimpleNamespace(**details) if details is not None else None
        ),
        stop_details=SimpleNamespace(**stop_details) if stop_details is not None else None,
        _request_id=d.get("request_id"),
        stop_reason=d.get("stop_reason"),
        model=d.get("model"),
    )


def error_to_dict(exc: BaseException) -> dict[str, Any]:
    """A provider exception as data: class name, MRO names (the retry path
    classifies by name), message, ``status_code`` and ``body`` when set."""
    body = getattr(exc, "body", None)
    try:
        _canonical(body)
    except (TypeError, ValueError):
        body = repr(body)
    return {
        "class": type(exc).__name__,
        "mro": [c.__name__ for c in type(exc).__mro__],
        "message": str(exc),
        "status_code": getattr(exc, "status_code", None),
        "body": body,
    }


def error_from_dict(d: Mapping[str, Any]) -> BaseException:
    """The recorded exception, rebuilt from its recorded MRO names: the
    most-derived one that is a :mod:`~alienbio.suite.faults` mirror is the
    base (``Exception`` when none is), and each more-derived name becomes a
    subclass of it, so the rebuilt class carries every recorded name (the
    retry path classifies by name). A builtin is never the base: its own
    ``str`` (``KeyError``'s quoting) would change the replayed text. Its text, ``message``, ``body`` and
    ``status_code`` are the recorded ones — an SDK class the mirrors lack
    (a 529 ``OverloadedError``) lands in the live run's retry bucket, and a
    timeout keeps the SDK's wording.

    Raises:
        CassetteError: the entry carries no MRO name list.
    """
    from . import faults

    names = d.get("mro")
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise CassetteError(f"cassette: recorded error {d.get('class')!r} carries no MRO name list")

    mirrors = {c.__name__: c for c in (
        faults.AnthropicError, faults.APIError, faults.APIStatusError, faults.BadRequestError,
        faults.RateLimitError, faults.InternalServerError, faults.APIConnectionError, faults.APITimeoutError,
    )}
    depth = next((i for i, name in enumerate(names) if name in mirrors), None)
    if depth is None:
        cls: type[BaseException] = Exception
        depth = names.index("Exception") if "Exception" in names else len(names)
    else:
        cls = mirrors[names[depth]]
    for name in reversed(names[:depth]):
        cls = type(name, (cls,), {})
    exc: BaseException = BaseException.__new__(cls)
    BaseException.__init__(exc, d["message"])
    if isinstance(exc, faults.APIError):
        exc.message, exc.body = d["message"], d.get("body")
    if d.get("status_code") is not None:
        setattr(exc, "status_code", int(d["status_code"]))  # not every rebuilt base declares it
    return exc


def _first_divergence(recorded: Any, fresh: Any, path: str) -> Optional[tuple[str, Any, Any]]:
    """The first path where two JSON values differ, with both values there."""
    if isinstance(recorded, dict) and isinstance(fresh, dict):
        for key in sorted(set(recorded) | set(fresh), key=str):
            if key not in recorded or key not in fresh:
                return f"{path}.{key}", recorded.get(key, "<absent>"), fresh.get(key, "<absent>")
            found = _first_divergence(recorded[key], fresh[key], f"{path}.{key}")
            if found is not None:
                return found
        return None
    if isinstance(recorded, list) and isinstance(fresh, list):
        for i, (a, b) in enumerate(zip(recorded, fresh)):
            found = _first_divergence(a, b, f"{path}[{i}]")
            if found is not None:
                return found
        if len(recorded) != len(fresh):
            return f"{path} (length)", len(recorded), len(fresh)
        return None
    if isinstance(recorded, str) and isinstance(fresh, str) and recorded != fresh:
        at = next((i for i, (a, b) in enumerate(zip(recorded, fresh)) if a != b), min(len(recorded), len(fresh)))
        lo = max(0, at - 40)
        return f"{path} (char {at})", recorded[lo : at + 60], fresh[lo : at + 60]
    # Leaves match only at the same JSON type: Python's ``0 == False`` and
    # ``1 == 1.0`` would let a bool/int or int/float change replay green.
    return None if type(recorded) is type(fresh) and recorded == fresh else (path, recorded, fresh)


def _describe(found: tuple[str, Any, Any]) -> str:
    path, recorded, fresh = found
    return f"{path}: cassette {recorded!r} vs replay {fresh!r}"


# ═══════════════════════════════════════════════════════════════════════════
# The session (the hook the provider fn calls)
# ═══════════════════════════════════════════════════════════════════════════


@dataclass
class CassetteSession:
    """One record or replay. ``calls`` is the cassette's call list (filled
    while recording, consumed in order while replaying); ``divergence`` is
    the first replay mismatch, if any."""

    mode: str
    calls: list[dict[str, Any]] = field(default_factory=list)
    divergence: Optional[str] = None
    _cursor: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        if self.mode not in ("record", "replay"):
            raise ValueError(f"CassetteSession: mode must be 'record' or 'replay', got {self.mode!r}")

    @property
    def replaying(self) -> bool:
        return self.mode == "replay"

    def call(
        self,
        request: Mapping[str, Any],
        *,
        seed: int,
        context: Any,
        live: Optional[Callable[[Mapping[str, Any]], Any]],
    ) -> Any:
        """Make (record) or answer (replay) one provider call. ``live`` is the
        real ``messages.create`` (``None`` while replaying)."""
        from .faults import call_channel

        channel = call_channel(context)
        turn = context.get("turn") if isinstance(context, Mapping) else None
        key = request_key(request, seed)
        if not self.replaying:
            if live is None:
                raise ValueError("CassetteSession.call: recording needs the live provider call")
            entry: dict[str, Any] = {
                "key": key, "channel": channel, "turn": turn, "seed": seed, "request": json.loads(_canonical(request)),
            }
            try:
                response = live(request)
            except Exception as exc:
                entry["error"] = error_to_dict(exc)
                with self._lock:
                    entry["index"] = len(self.calls)
                    self.calls.append(entry)
                raise
            entry["response"] = response_to_dict(response)
            with self._lock:
                entry["index"] = len(self.calls)
                self.calls.append(entry)
            return response
        with self._lock:
            if self.divergence is not None:
                raise CassetteDivergence(self.divergence)
            index = self._cursor
            where = f"call {index} ({channel}, turn {turn})"
            if index >= len(self.calls):
                self.divergence = f"{where}: the cassette holds only {len(self.calls)} call(s) — the replay made one it lacks"
                raise CassetteDivergence(self.divergence)
            entry = self.calls[index]
            if entry["key"] != key:
                fresh = {"request": json.loads(_canonical(request)), "seed": seed}
                found = _first_divergence({"request": entry["request"], "seed": entry["seed"]}, fresh, "")
                detail = _describe(found) if found is not None else "keys differ"
                self.divergence = f"{where}: the request differs from the cassette's — {detail.lstrip('.')}"
                raise CassetteDivergence(self.divergence)
            # The key covers the request and seed only. The recorded channel
            # and turn say which call this was; a replay that reaches the
            # same request from another channel or turn is not the recorded
            # call sequence, and answering it would replay green regardless.
            for label, fresh_value in (("channel", channel), ("turn", turn)):
                if entry[label] != fresh_value or type(entry[label]) is not type(fresh_value):
                    self.divergence = (
                        f"{where}: the request matches but the call's {label} differs — "
                        f"cassette {entry[label]!r} vs replay {fresh_value!r}"
                    )
                    raise CassetteDivergence(self.divergence)
            self._cursor += 1
        if "error" in entry:
            raise error_from_dict(entry["error"])
        return response_from_dict(entry["response"])

    def unconsumed(self) -> Optional[str]:
        """While replaying: why calls the cassette holds were never made, or ``None``."""
        left = len(self.calls) - self._cursor
        if left <= 0:
            return None
        nxt = self.calls[self._cursor]
        return (
            f"the replay made {self._cursor} call(s); the cassette holds {left} more, the first "
            f"call {nxt['index']} ({nxt['channel']}, turn {nxt['turn']})"
        )


_ACTIVE: Optional[CassetteSession] = None
_ACTIVE_LOCK = threading.Lock()


def active_session() -> Optional[CassetteSession]:
    """The session the provider fn should route through, or ``None``."""
    return _ACTIVE


@contextmanager
def activate(session: CassetteSession) -> Iterator[CassetteSession]:
    """Make ``session`` the active one for the duration (one at a time)."""
    global _ACTIVE
    with _ACTIVE_LOCK:
        if _ACTIVE is not None:
            raise CassetteError("a cassette session is already active; record/replay one run at a time")
        _ACTIVE = session
    try:
        yield session
    finally:
        with _ACTIVE_LOCK:
            _ACTIVE = None


# ═══════════════════════════════════════════════════════════════════════════
# Secrets
# ═══════════════════════════════════════════════════════════════════════════


def _known_keys() -> list[str]:
    from .. import config

    keys = [os.environ.get(v) for names in config.PROVIDER_ENV_VARS.values() for v in names]
    keys += [config.get_api_key(provider) for provider in config.PROVIDER_ENV_VARS]
    return [k for k in keys if k and len(k) >= 8]


def secret_findings(doc: Any) -> list[str]:
    """Every place ``doc`` would carry a credential: a field named like an
    auth header or key, a key-shaped string, or the key in force."""
    known = _known_keys()
    found: list[str] = []

    def walk(value: Any, path: str) -> None:
        if isinstance(value, Mapping):
            for k, v in value.items():
                if isinstance(k, str) and k.lower() in AUTH_FIELD_NAMES:
                    found.append(f"{path}.{k}: an auth-named field")
                if isinstance(k, str):
                    # A mapping key is written into the file as much as a value is.
                    walk(k, f"{path} (a mapping key)")
                walk(v, f"{path}.{k}")
        elif isinstance(value, (list, tuple)):
            for i, v in enumerate(value):
                walk(v, f"{path}[{i}]")
        elif isinstance(value, str):
            if _KEY_PATTERN.search(value):
                found.append(f"{path}: a key-shaped string")
            elif any(k in value for k in known):
                found.append(f"{path}: the API key in force")

    walk(doc, "")
    return found


# ═══════════════════════════════════════════════════════════════════════════
# Record / replay
# ═══════════════════════════════════════════════════════════════════════════


def _sequential(spec: ExperimentSpec) -> ExperimentSpec:
    """``spec`` at ``concurrency=1`` — the call order is then a pure function
    of the spec and the replies (``concurrency`` touches no record)."""
    return with_source(dataclasses.replace(spec, concurrency=1), spec.source)


def _comparable_records(records_path: Path) -> list[dict[str, Any]]:
    out = []
    for line in records_path.read_text().splitlines():
        if line.strip():
            d = json.loads(line)
            for name in UNCOMPARED_RECORD_FIELDS:
                d.pop(name, None)
            # Row 1459 — each call's wall-clock latency is no more comparable.
            for call in (d.get("usage") or {}).get("per_call", ()):
                call.pop("latency_s", None)
            out.append(d)
    return out


def _run(spec: ExperimentSpec, session: CassetteSession, out_dir: Optional[str], **kw: Any) -> list[dict[str, Any]]:
    from .experiment import run_experiment

    with tempfile.TemporaryDirectory(prefix="abio-cassette-") as tmp:
        target = Path(out_dir) if out_dir is not None else Path(tmp) / "run"
        with activate(session):
            run_experiment(_sequential(spec), out_dir=str(target), resume=False, **kw)
        return _comparable_records(target / "records.jsonl")


def write_cassette(path: Path, doc: Mapping[str, Any]) -> None:
    """Write ``doc`` atomically after :func:`secret_findings` clears it."""
    found = secret_findings(doc)
    if found:
        raise CassetteError(f"cassette {path}: refused — it would carry a credential at {found[:3]}")
    text = json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    # A fresh unique sibling, never a fixed ``<path>.tmp``: a file of that
    # name may be the user's, and replacing it would lose it.
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        # mkstemp makes the file 0600; a cassette is a committed fixture and
        # was written 0644 under the usual umask before the unique name.
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp, 0o666 & ~umask)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def record_cassette(
    spec: ExperimentSpec,
    cassette: Path,
    *,
    out_dir: Optional[str] = None,
    progress: Optional[Callable[[str], None]] = None,
    notes: Optional[Callable[[str], None]] = None,
) -> dict[str, Any]:
    """Run ``spec`` with capture on and write the cassette to ``cassette``.

    The run itself is an ordinary (live, paid) ``run_experiment`` at
    ``concurrency=1``, into ``out_dir`` or a temporary directory.

    Everything checkable without the run is checked before the first call:
    the (A) rule, an existing ``cassette``, and the spec itself (it must
    serialize as strict JSON and carry no credential). Once a call has been
    captured, any later failure — the run raising, or the final write
    refusing — first writes the captured calls and whatever records landed
    to a rescue file in a fresh temporary directory (outside the repository,
    not checked for credentials), and the error names it.

    Raises:
        CassetteError: the spec is not capturable (:func:`cassette_violation`)
            or not writable into a cassette, the cassette would carry a
            credential, or the run failed after calls were captured.
        FileExistsError: ``cassette`` already exists (never overwritten).
    """
    violation = cassette_violation(spec)
    if violation is not None:
        raise CassetteError(f"bio record: refused — {violation}")
    if cassette.exists():
        raise FileExistsError(f"bio record: {cassette} already exists; a cassette is never overwritten")
    created = _check_writable(cassette)
    try:
        return _record_into(spec, cassette, out_dir=out_dir, progress=progress, notes=notes)
    except BaseException:
        # Refused before the first call (an unserializable spec, a credential,
        # a preflight refusal): nothing was written, so neither is a folder
        # the precheck made. Once a call is captured the rescue path owns
        # the failure and the cassette's folder may hold what it wrote.
        if not cassette.exists():
            _remove_created(created)
        raise


def _record_into(
    spec: ExperimentSpec,
    cassette: Path,
    *,
    out_dir: Optional[str],
    progress: Optional[Callable[[str], None]],
    notes: Optional[Callable[[str], None]],
) -> dict[str, Any]:
    """:func:`record_cassette` past its precheck."""
    from .experiment import run_experiment

    source = spec.source or {}
    head = {
        "format": CASSETTE_FORMAT,
        "version": CASSETTE_VERSION,
        "spec_path": source.get("spec_path") if isinstance(source, Mapping) else None,
        "spec": spec_to_dict(spec),
    }
    try:
        _canonical(head)
    except (TypeError, ValueError) as exc:
        raise CassetteError(f"bio record: refused before any call — the spec cannot be written into a cassette ({exc})") from exc
    found = secret_findings(head)
    if found:
        raise CassetteError(f"bio record: refused before any call — the spec would carry a credential at {found[:3]}")
    session = CassetteSession("record")
    with tempfile.TemporaryDirectory(prefix="abio-cassette-") as tmp:
        target = Path(out_dir) if out_dir is not None else Path(tmp) / "run"
        try:
            with activate(session):
                run_experiment(_sequential(spec), out_dir=str(target), resume=False, progress=progress, notes=notes)
            if not session.calls:
                raise CassetteError(f"bio record: {spec.name} made no provider call; nothing to record")
            doc = {**head, "calls": session.calls, "records": _comparable_records(target / "records.jsonl")}
            write_cassette(cassette, doc)
        except BaseException as exc:
            if not session.calls:
                raise
            rescue, landed = _rescue(cassette, head, session.calls, target / "records.jsonl")
            kept = (
                f"the {len(session.calls)} captured call(s) and {landed} record(s) are kept at {rescue} "
                "(not checked for credentials; never commit it)"
            )
            if not isinstance(exc, Exception):
                exc.add_note(f"bio record: {kept}")
                raise
            raise CassetteError(f"bio record: {type(exc).__name__}: {exc} — {kept}") from exc
    return doc


def _check_writable(cassette: Path) -> list[Path]:
    """Refuse before any paid call when ``cassette`` could not be written:
    create its folder and write then remove a probe file beside it, under a
    fresh unique name (a fixed ``<cassette>.tmp`` would delete a file of that
    name the user already had). Discovering an unwritable destination only
    after the run would have spent the whole capture.

    Returns the folders this call created, deepest first, so a refusal
    before the first call can take them away again (:func:`_remove_created`)."""
    created: list[Path] = []
    parent = cassette.parent
    while not parent.exists():
        created.append(parent)
        if parent.parent == parent:
            break
        parent = parent.parent
    try:
        cassette.parent.mkdir(parents=True, exist_ok=True)
        fd, probe = tempfile.mkstemp(prefix=f".{cassette.name}.", suffix=".probe", dir=cassette.parent)
        os.close(fd)
        os.unlink(probe)
    except OSError as exc:
        _remove_created(created)
        raise CassetteError(f"bio record: refused before any call — {cassette} cannot be written ({exc})") from exc
    return created


def _remove_created(created: list[Path]) -> None:
    """Remove the folders :func:`_check_writable` created (deepest first),
    each only while it is still empty: a refusal before the first call
    leaves the tree as it found it, and never takes anything else with it."""
    for folder in created:
        try:
            folder.rmdir()
        except OSError:
            return  # not empty (or already gone): leave it and every ancestor


def _rescue(cassette: Path, head: Mapping[str, Any], calls: list[dict[str, Any]], records_path: Path) -> tuple[Path, int]:
    """Write a failed capture's calls (and the records that landed, when the
    records file reads) to ``<fresh temp dir>/<cassette name>``; returns the
    path and the record count."""
    try:
        records = _comparable_records(records_path)
    except (OSError, ValueError):
        records = []
    where = Path(tempfile.mkdtemp(prefix="abio-cassette-rescue-")) / cassette.name
    where.write_text(json.dumps({**head, "calls": calls, "records": records}, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    return where, len(records)


def read_cassette(path: Path) -> dict[str, Any]:
    """Load and shape-check a cassette."""
    try:
        doc = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise CassetteError(f"cassette {path}: unreadable ({exc})") from exc
    if not isinstance(doc, dict) or doc.get("format") != CASSETTE_FORMAT:
        raise CassetteError(f"cassette {path}: not an {CASSETTE_FORMAT} file")
    if doc.get("version") != CASSETTE_VERSION:
        raise CassetteError(f"cassette {path}: version {doc.get('version')!r}; this build reads {CASSETTE_VERSION}")
    for name, kind in (("calls", list), ("records", list), ("spec", dict)):
        if not isinstance(doc.get(name), kind):
            raise CassetteError(f"cassette {path}: {name!r} missing or not a {kind.__name__}")
    for i, call in enumerate(doc["calls"]):
        problem = _call_entry_problem(call, i)
        if problem is not None:
            raise CassetteError(f"cassette {path}: call {i}: {problem}")
        if "error" in call:
            try:
                error_from_dict(call["error"])
            except CassetteError as exc:
                raise CassetteError(f"cassette {path}: call {i}: {exc}") from exc
    return doc


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _response_problem(response: Any) -> Optional[str]:
    """Why a recorded response would not replay as the SDK ``Message`` the
    provider fn reads (:func:`response_to_dict`'s shape), or ``None``: the
    usage counters are what the meter adds and the price multiplies, and a
    ``tool_use`` block's ``input`` is the action — a string there, or a
    counter of ``"many"``, failed mid-replay or replayed as a different
    trial instead of naming the entry."""
    if not isinstance(response, dict) or not isinstance(response.get("usage"), dict):
        return "'response' is not an object with a 'usage' object"
    usage = response["usage"]
    for name in ("input_tokens", "output_tokens"):
        if not _is_count(usage.get(name)):
            return f"'response.usage.{name}' missing or not a non-negative int"
    for name in ("cache_read_input_tokens", "cache_creation_input_tokens"):
        if name not in usage:
            return f"'response.usage.{name}' missing"
        if usage[name] is not None and not _is_count(usage[name]):
            return f"'response.usage.{name}' is not a non-negative int or null"
    content = response.get("content")
    if not isinstance(content, list) or not all(isinstance(b, dict) and isinstance(b.get("type"), str) for b in content):
        return "'response.content' is not a list of typed blocks"
    for j, block in enumerate(content):
        if block["type"] != "tool_use":
            continue
        if not isinstance(block.get("input"), dict):
            return f"'response.content[{j}]' is a tool_use block whose 'input' is missing or not an object"
        # No 'name' check: the provider fn never reads it, and record wrote
        # blocks without one (the repo's own FakeAnthropic), so requiring it
        # here refused cassettes record had just written.
    return None


def _error_problem(error: Any) -> Optional[str]:
    """Why a recorded provider error could not be rebuilt
    (:func:`error_from_dict`), or ``None``."""
    if not isinstance(error, dict):
        return f"'error' is not an object ({type(error).__name__})"
    names = error.get("mro")
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        return "'error.mro' missing or not a non-empty list of class names"
    if not isinstance(error.get("message"), str):
        return "'error.message' missing or not a string"
    status = error.get("status_code")
    if status is not None and (not isinstance(status, int) or isinstance(status, bool)):
        return "'error.status_code' is not an int or null"
    return None


def _call_entry_problem(call: Any, position: int) -> Optional[str]:
    """Why one cassette call entry is malformed, or ``None``. Checked at read
    so a hand-edited cassette fails naming the entry rather than as a
    misleading divergence or a ``TypeError`` mid-replay — and the key must be
    the request's own, so an edited request that was not re-keyed cannot
    replay green against the old key."""
    if not isinstance(call, dict):
        return f"not an object ({type(call).__name__})"
    for name, kind in (("key", str), ("request", dict), ("channel", str)):
        if not isinstance(call.get(name), kind):
            return f"{name!r} missing or not a {kind.__name__}"
    for name in ("seed", "index"):
        value = call.get(name)
        if not isinstance(value, int) or isinstance(value, bool):
            return f"{name!r} missing or not an int"
    if call["index"] != position:
        return f"'index' is {call['index']}, but the entry is at position {position}"
    if "turn" not in call:
        return "'turn' missing"
    if ("response" in call) == ("error" in call):
        return "carries neither or both of 'response' and 'error'; exactly one"
    if "response" in call:
        problem = _response_problem(call["response"])
        if problem is not None:
            return problem
    else:
        problem = _error_problem(call["error"])
        if problem is not None:
            return problem
    try:
        key = request_key(call["request"], call["seed"])
    except (TypeError, ValueError) as exc:
        return f"its request cannot be keyed ({exc})"
    if key != call["key"]:
        return "its key is not the hash of its request and seed — the request was edited without re-keying; re-record"
    return None


def cassette_spec(doc: Mapping[str, Any], path: Path) -> ExperimentSpec:
    """The spec a cassette names, loaded from its ``spec_path``."""
    from .spec import load_spec, resolve_source_path

    named = doc.get("spec_path")
    if not isinstance(named, str) or not named:
        raise CassetteError(f"cassette {path}: names no spec file; pass SPEC")
    file = resolve_source_path(named)
    if not file.exists():
        raise CassetteError(f"cassette {path}: its spec {named} does not exist; pass SPEC")
    return load_spec(file)


@dataclass
class ReplayResult:
    """What a replay found: ``problems`` is empty exactly when it matched."""

    calls: int
    records: int
    problems: list[str]
    notes: list[str]
    updated: bool = False

    @property
    def ok(self) -> bool:
        return not self.problems


def _recorded_spec(recorded: Mapping[str, Any], cassette: Path) -> dict[str, Any]:
    """The cassette's recorded spec as THIS build serializes it: read back
    through :func:`spec_from_dict` (which defaults an absent key exactly as
    the class does) and :func:`spec_to_dict` again, so a field added to
    ``spec_to_dict`` after the cassette was captured reads at its default,
    not as drift on every standing cassette. A recorded key this build no
    longer serializes is kept as recorded, so it still reads as drift.

    Raises:
        CassetteError: the recorded spec no longer loads in this build.
    """
    from .spec import spec_from_dict

    try:
        loaded = spec_from_dict(recorded, validation="recorded")
    except (KeyError, TypeError, ValueError) as exc:
        raise CassetteError(f"cassette {cassette}: its recorded spec no longer loads ({exc}); re-record it") from exc
    normalized = json.loads(_canonical(spec_to_dict(loaded)))
    for key, value in recorded.items():
        if key not in normalized:
            normalized[key] = value
    return normalized


def replay_cassette(
    cassette: Path,
    spec: Optional[ExperimentSpec] = None,
    *,
    out_dir: Optional[str] = None,
    update_records: bool = False,
    progress: Optional[Callable[[str], None]] = None,
) -> ReplayResult:
    """Re-run the cassette's spec (or ``spec``) against the cassette, no network.

    A problem is any of: the first request divergence, calls the cassette
    holds that the replay never made, and the first record that differs
    from the recorded one (modulo :data:`UNCOMPARED_RECORD_FIELDS`).
    ``update_records`` rewrites the cassette's records from the replay when
    every call matched — the free way to follow a deliberate record change
    without a paid re-capture. It is refused when the spec differs from the
    one the cassette records: the records would then belong to a spec the
    cassette does not hold.

    Raises:
        CassetteError: an unreadable cassette, a spec :func:`cassette_violation`
            refuses, or ``update_records`` under a drifted spec.
    """
    doc = read_cassette(cassette)
    spec = spec if spec is not None else cassette_spec(doc, cassette)
    violation = cassette_violation(spec)
    if violation is not None:
        raise CassetteError(f"bio replay: refused — {violation}")
    notes: list[str] = []
    drift = _first_divergence(_recorded_spec(doc["spec"], cassette), json.loads(_canonical(spec_to_dict(spec))), "spec")
    if drift is not None:
        if update_records:
            # --update-records follows a record change under the SAME spec;
            # rewriting records from a drifted spec would leave the cassette's
            # own spec unable to replay them (default `bio replay` and CI red).
            raise CassetteError(
                f"bio replay: --update-records refused — the spec differs from the one recorded "
                f"({_describe(drift)}); re-record the cassette under the new spec"
            )
        notes.append(f"note: the spec differs from the one recorded — {_describe(drift)}")
    session = CassetteSession("replay", calls=list(doc["calls"]))
    records = _run(spec, session, out_dir, progress=progress, notes=notes.append)
    problems: list[str] = []
    if session.divergence is not None:
        problems.append(session.divergence)
    else:
        left = session.unconsumed()
        if left is not None:
            problems.append(left)
    updated = False
    found = _first_divergence(doc["records"], records, "records")
    if found is not None:
        if update_records and not problems:
            write_cassette(cassette, {**doc, "records": records})
            updated = True
        else:
            problems.append(f"the replayed records differ from the cassette's — {_describe(found)}")
    return ReplayResult(calls=len(doc["calls"]), records=len(records), problems=problems, notes=notes, updated=updated)


def standing_cassettes(folder: Path = CASSETTE_DIR) -> list[Path]:
    """Every committed cassette CI replays, sorted."""
    return sorted(folder.glob("*.json")) if folder.is_dir() else []


__all__ = [
    "AUTH_FIELD_NAMES",
    "CASSETTE_DIR",
    "CASSETTE_FORMAT",
    "CASSETTE_VERSION",
    "CassetteDivergence",
    "CassetteError",
    "CassetteSession",
    "ReplayResult",
    "UNCOMPARED_RECORD_FIELDS",
    "activate",
    "active_session",
    "cassette_spec",
    "cassette_violation",
    "error_from_dict",
    "error_to_dict",
    "read_cassette",
    "record_cassette",
    "replay_cassette",
    "request_key",
    "response_from_dict",
    "response_to_dict",
    "secret_findings",
    "standing_cassettes",
    "write_cassette",
]
