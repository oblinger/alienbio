"""Fault injection at the provider seam (M-Harden.4, the Hardening Proposal's H3).

:class:`FlakyProvider` wraps any :data:`~alienbio.suite.ops.LLMFn` and makes
chosen calls fail the way a real provider call fails: an HTTP 400, 429 or
500, a timeout, a reply cut off mid-JSON, a well-formed object that is not an
action, or empty content. Every failure path downstream of the provider —
the error record, the cost and token ceilings, ``resume``'s repair,
``aggregate``'s one-line-per-trial read — is reachable only after a call has
failed, so a test that never fails a call never reaches them.

**Exception types.** The three HTTP kinds and the timeout raise the classes
the Anthropic SDK raises (``anthropic`` 1.2.0): :class:`BadRequestError`,
:class:`RateLimitError` and :class:`InternalServerError` under
:class:`APIStatusError`, :class:`APITimeoutError` under
:class:`APIConnectionError`, all under :class:`APIError` /
:class:`AnthropicError`. They are mirrored here by name, MRO and attributes
(``status_code``, ``message``, ``body``) rather than imported, because the
``llm`` extra is optional and :func:`~alienbio.suite.llm_agent._retry_kind`
classifies by class name for the same reason. ``tests/suite/test_faults.py``
pins the mirror's MRO names against the installed SDK.

**Content kinds** call the wrapped fn first — a malformed reply is a billed
reply, so a metering fake meters it — and then corrupt what came back. The
exception kinds raise before the wrapped fn is called (a refused request is
not billed).

**Triggers** — exactly one of:

- ``rate`` — each call faults with probability ``rate``;
- ``turns`` — every call whose context names one of these turns faults
  (all of them: a schema retry or a provider retry on that turn faults too);
- ``calls`` — the calls at these 0-based positions through the wrapper fault.

**Determinism.** A ``rate`` draw and the choice among several ``kinds`` are a
pure function of ``seed`` and the call's key ``(channel, turn, k)`` — its
channel (``main``, ``probe``, ``compact`` or ``judge``, read off the context's
marker key), its turn, and how many calls on that channel and turn came
before it. A discarded-branch probe therefore never shifts which main-line
calls fault, so a probes-on and a probes-off run see the same main-line
faults.

**One thread.** The ``k`` in that key — and the ``calls`` trigger's
position — count calls in arrival order, and the call carries no trial
identity to count within instead (the SDK request holds no seed, and a
fake client hands every call the same one). At ``concurrency > 1`` trials
reach the provider in scheduler order, so which TRIAL a fault lands on
would change run to run. A wrapper whose draws depend on that order
(``rate``, ``calls``, or more than one ``kinds``) therefore refuses a call
from a second thread (:class:`FlakyProviderThreadError`, a ``RuntimeError``,
so the provider fn's retry never mistakes it for an API error), and
:class:`~alienbio.suite.mass_trial.MassTrialRunner` re-raises it rather
than recording it, so the run stops on the first such call instead of
landing one error line per trial. The wrapper lives inside the SDK client,
where no preflight can see it, so the first second-thread call is the
earliest point it can be refused. A
``turns`` trigger with a single kind draws nothing and runs at any
concurrency; its counters are locked.
"""

from __future__ import annotations

import json
import random
import threading
from collections.abc import Collection
from typing import Any, Mapping, Optional, Sequence

from .dist import Seed
from .llm_agent import JUDGE_CONTEXT_KEY, is_compact_context, is_judge_context, is_probe_context
from .ops import LLMFn
from .types import Directive

#: The fault kinds, in the order the module docstring lists them.
FAULT_KINDS: tuple[str, ...] = (
    "bad_request",
    "rate_limit",
    "server_error",
    "timeout",
    "truncated_json",
    "malformed_action",
    "empty_content",
)

#: The kinds that raise (the provider refused or never answered).
RAISING_KINDS: frozenset[str] = frozenset({"bad_request", "rate_limit", "server_error", "timeout"})

#: The kinds that return a corrupted reply after the wrapped fn ran.
CONTENT_KINDS: frozenset[str] = frozenset(k for k in FAULT_KINDS if k not in RAISING_KINDS)

#: The schema-invalid object a ``malformed_action`` fault returns: valid JSON,
#: a known verb, wrong field types (``lever`` a number, ``value`` a string).
MALFORMED_ACTION: Mapping[str, Any] = {"type": "intervene", "lever": 7, "value": "high"}


class AnthropicError(Exception):
    """Mirror of ``anthropic.AnthropicError``."""


class APIError(AnthropicError):
    """Mirror of ``anthropic.APIError``: ``message`` and ``body``."""

    def __init__(self, message: str, *, body: Optional[object]) -> None:
        super().__init__(message)
        self.message = message
        self.body = body


class APIStatusError(APIError):
    """Mirror of ``anthropic.APIStatusError``: an HTTP error reply, ``status_code`` set."""

    status_code: int = 0

    def __init__(self, message: str, *, body: Optional[object]) -> None:
        super().__init__(message, body=body)


class BadRequestError(APIStatusError):
    """Mirror of ``anthropic.BadRequestError`` (HTTP 400)."""

    status_code = 400


class RateLimitError(APIStatusError):
    """Mirror of ``anthropic.RateLimitError`` (HTTP 429)."""

    status_code = 429


class InternalServerError(APIStatusError):
    """Mirror of ``anthropic.InternalServerError`` (HTTP 500)."""

    status_code = 500


class APIConnectionError(APIError):
    """Mirror of ``anthropic.APIConnectionError``."""

    def __init__(self, *, message: str = "Connection error.") -> None:
        super().__init__(message, body=None)


class APITimeoutError(APIConnectionError):
    """Mirror of ``anthropic.APITimeoutError``."""

    def __init__(self) -> None:
        super().__init__(message="Request timed out.")


#: The SDK's error ``type`` string per status kind, for the reply body.
_ERROR_TYPES: Mapping[str, tuple[type[APIStatusError], str]] = {
    "bad_request": (BadRequestError, "invalid_request_error"),
    "rate_limit": (RateLimitError, "rate_limit_error"),
    "server_error": (InternalServerError, "api_error"),
}


def fault_exception(kind: str) -> APIError:
    """The exception a raising ``kind`` raises, shaped as the SDK shapes it:
    ``Error code: <status> - <body>`` for an HTTP kind, ``Request timed out.``
    for ``timeout``."""
    if kind == "timeout":
        return APITimeoutError()
    if kind not in _ERROR_TYPES:
        raise ValueError(f"fault_exception: {kind!r} is not a raising kind; expected one of {sorted(RAISING_KINDS)}")
    cls, error_type = _ERROR_TYPES[kind]
    body = {"type": "error", "error": {"type": error_type, "message": f"injected {kind} fault"}}
    return cls(f"Error code: {cls.status_code} - {body}", body=body)


def call_channel(context: Any) -> str:
    """The channel a call rides, read off its context's marker key."""
    if is_probe_context(context):
        return "probe"
    if is_compact_context(context):
        return "compact"
    if is_judge_context(context):
        return JUDGE_CONTEXT_KEY
    return "main"


def _call_turn(context: Any) -> Optional[int]:
    if isinstance(context, Mapping):
        turn = context.get("turn")
        if isinstance(turn, int) and not isinstance(turn, bool):
            return turn
    return None


def _int_set(name: str, values: Optional[Collection[int]]) -> Optional[frozenset[int]]:
    if values is None:
        return None
    if isinstance(values, (str, bytes)) or not isinstance(values, Collection):
        raise ValueError(f"FlakyProvider: {name} must be a collection of ints, got {values!r}")
    out: set[int] = set()
    for v in values:
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise ValueError(f"FlakyProvider: {name} entries must be non-negative ints, got {v!r}")
        out.add(v)
    if not out:
        raise ValueError(f"FlakyProvider: {name} is empty — no call would fault")
    return frozenset(out)


class FlakyProviderThreadError(RuntimeError):
    """An order-dependent :class:`FlakyProvider` called from a second thread
    (see the module docstring's *One thread*)."""


class FlakyProvider:
    """An :data:`~alienbio.suite.ops.LLMFn` that fails chosen calls of ``inner``.

    ``kinds`` (a non-empty sequence of :data:`FAULT_KINDS`) are the faults
    drawn from; ``rate`` / ``turns`` / ``calls`` is the trigger (exactly one,
    see the module docstring); ``seed`` fixes every draw. ``injected`` logs
    one ``{"call", "channel", "turn", "kind"}`` entry per fault, ``calls``
    counts every call through the wrapper.

    Raises:
        ValueError: an unknown or empty ``kinds``, a ``rate`` outside
            ``(0, 1]``, an empty or non-int ``turns`` / ``calls``, or not
            exactly one trigger.
    """

    def __init__(
        self,
        inner: LLMFn,
        *,
        kinds: Sequence[str],
        rate: Optional[float] = None,
        turns: Optional[Collection[int]] = None,
        calls: Optional[Collection[int]] = None,
        seed: int = 0,
    ) -> None:
        if isinstance(kinds, str) or not kinds:
            raise ValueError(f"FlakyProvider: kinds must be a non-empty sequence of {list(FAULT_KINDS)}, got {kinds!r}")
        unknown = [k for k in kinds if k not in FAULT_KINDS]
        if unknown:
            raise ValueError(f"FlakyProvider: unknown fault kind(s) {unknown}; expected some of {list(FAULT_KINDS)}")
        triggers = [name for name, v in (("rate", rate), ("turns", turns), ("calls", calls)) if v is not None]
        if len(triggers) != 1:
            raise ValueError(f"FlakyProvider: give exactly one trigger of rate / turns / calls, got {triggers or 'none'}")
        if rate is not None:
            if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not 0.0 < rate <= 1.0:
                raise ValueError(f"FlakyProvider: rate must be a number in (0, 1], got {rate!r}")
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError(f"FlakyProvider: seed must be an int, got {seed!r}")
        self.inner = inner
        self.kinds: tuple[str, ...] = tuple(kinds)
        self.rate: Optional[float] = None if rate is None else float(rate)
        self.turns = _int_set("turns", turns)
        self.calls_at = _int_set("calls", calls)
        self.seed = seed
        self.calls = 0
        self.injected: list[dict[str, Any]] = []
        self._per_key: dict[tuple[str, Optional[int]], int] = {}
        self._lock = threading.Lock()
        self._thread: Optional[int] = None
        #: Whether a fault's placement depends on call arrival order.
        self.order_dependent = self.rate is not None or self.calls_at is not None or len(self.kinds) > 1

    def _draw(self, channel: str, turn: Optional[int]) -> random.Random:
        k = self._per_key.get((channel, turn), 0)
        self._per_key[(channel, turn)] = k + 1
        return random.Random(f"faults/{self.seed}/{channel}/{turn}/{k}")

    def _fault_for(self, index: int, channel: str, turn: Optional[int]) -> Optional[str]:
        rng = self._draw(channel, turn)
        if self.rate is not None:
            fires = rng.random() < self.rate
        elif self.turns is not None:
            fires = turn is not None and turn in self.turns
        else:
            assert self.calls_at is not None
            fires = index in self.calls_at
        if not fires:
            return None
        return self.kinds[rng.randrange(len(self.kinds))]

    def __call__(self, directive: Directive, context: Any, seed: Seed) -> Any:
        channel = call_channel(context)
        turn = _call_turn(context)
        with self._lock:
            if self.order_dependent:
                me = threading.get_ident()
                if self._thread is None:
                    self._thread = me
                elif me != self._thread:
                    raise FlakyProviderThreadError(
                        "FlakyProvider: called from a second thread — its rate / calls / multi-kind "
                        "draws follow call arrival order, so at concurrency > 1 which trial faults "
                        "would depend on the scheduler; run at concurrency 1, or use a turns "
                        "trigger with one kind"
                    )
            index = self.calls
            self.calls += 1
            kind = self._fault_for(index, channel, turn)
            if kind is not None:
                self.injected.append({"call": index, "channel": channel, "turn": turn, "kind": kind})
        if kind is None:
            return self.inner(directive, context, seed)
        if kind in RAISING_KINDS:
            raise fault_exception(kind)
        out = self.inner(directive, context, seed)
        if kind == "empty_content":
            return ""
        if kind == "malformed_action":
            return dict(MALFORMED_ACTION)
        # truncated_json — the reply's text cut in half: an object's opening
        # survives, its closing brace does not, so no parse recovers it.
        text = out if isinstance(out, str) else json.dumps(out, sort_keys=True)
        return text[: len(text) // 2]


__all__ = [
    "APIConnectionError",
    "APIError",
    "APIStatusError",
    "APITimeoutError",
    "AnthropicError",
    "BadRequestError",
    "CONTENT_KINDS",
    "FAULT_KINDS",
    "FlakyProvider",
    "FlakyProviderThreadError",
    "InternalServerError",
    "MALFORMED_ACTION",
    "RAISING_KINDS",
    "RateLimitError",
    "call_channel",
    "fault_exception",
]
