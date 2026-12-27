"""The model providers behind the ``LLMFn`` seam, and which one a model id names.

Three provider fns answer the same call ``(directive, context, seed)`` with
the same reply and meter the same fields per call
(:func:`~alienbio.suite.llm_agent.record_reply`): Anthropic's
(:func:`~alienbio.suite.llm_agent.default_anthropic_llm_fn`), OpenAI's over
the Responses API (:func:`openai_llm_fn`) and Google's over the Interactions
API (:func:`google_llm_fn`). :func:`provider_llm_fn` picks one by model id
(:func:`provider_for`), so a ``model`` axis may cross providers.

All three send the same directive text, the same JSON context text and the
same ``emit_action`` tool under automatic tool choice. What differs is stated
where it differs: the effort levels each accepts, how a cached prefix is
marked, and which stop values mean what.

The OpenAI and Google keys are read from the environment only
(:func:`~alienbio.config.env_api_key`). Nothing here imports an SDK until a
provider fn is built.
"""

from __future__ import annotations

import importlib
import json
import time
from typing import Any, Callable, Mapping, Optional, Sequence, Union

from .dist import Seed
from .llm_agent import (
    ACTION_INPUT_SCHEMA,
    EMIT_ACTION_DESCRIPTION,
    PROVIDER_DEFAULT_MAX_TOKENS,
    PROVIDER_FIXED_SAMPLING,
    STOP_COMPLETE,
    STOP_OTHER,
    STOP_REFUSAL,
    STOP_TRUNCATED,
    ProviderReply,
    UsageMeter,
    _call_with_retry,
    anthropic_effort_fields,
    cached_history_content,
    is_compact_context,
    is_judge_context,
    is_probe_context,
    pop_output_budget,
    record_reply,
    validate_effort,
)
from .ops import LLMFn
from .types import Directive

ANTHROPIC = "anthropic"
OPENAI = "openai"
GOOGLE = "google"

#: Model-id prefix -> provider; any other id is Anthropic's.
MODEL_PREFIXES: Mapping[str, str] = {"gpt-": OPENAI, "gemini-": GOOGLE}

#: The module each provider's SDK is imported as (the ``llm`` extra).
SDK_MODULES: Mapping[str, str] = {ANTHROPIC: "anthropic", OPENAI: "openai", GOOGLE: "google.genai"}


class ProviderResponseFailed(RuntimeError):
    """The provider answered, but with a failed response rather than an HTTP
    error. The call is already metered; it is not sent again."""


def provider_for(model: str) -> str:
    """The provider ``model`` runs on, by id prefix (:data:`MODEL_PREFIXES`)."""
    return next((p for prefix, p in MODEL_PREFIXES.items() if model.startswith(prefix)), ANTHROPIC)


def validate_provider_request(
    model: str,
    *,
    effort: Optional[str] = None,
    temperature: Optional[Union[float, str]] = None,
    top_p: Optional[float] = None,
) -> None:
    """Refuse a request setting ``model``'s provider does not take. Needs no
    key and no SDK, so ``--dry`` runs it.

    Raises:
        ValueError: an effort level the model does not accept (a level is
            never mapped to another), or a sampling number for an OpenAI or
            Google model — neither documents one for its current models, so
            the spec states ``temperature: provider-fixed``.
    """
    provider = provider_for(model)
    if provider == ANTHROPIC:
        anthropic_effort_fields(model, effort)
        return
    validate_effort(effort)
    if provider == GOOGLE and effort == "max":
        raise ValueError(f"model {model!r} accepts effort low, medium or high, not 'max'")
    if top_p is not None or temperature not in (None, PROVIDER_FIXED_SAMPLING):
        raise ValueError(
            f"model {model!r} takes no temperature or top_p; declare `temperature: {PROVIDER_FIXED_SAMPLING}` "
            "and leave top_p unset"
        )


def provider_access_violation(models: Sequence[str]) -> Optional[str]:
    """Why an OpenAI or Google model in ``models`` cannot be called from this
    process — no key in the environment, or no SDK installed — else ``None``.
    Asked once before a run's first trial, never by ``--dry``."""
    from .. import config

    for model in models:
        provider = provider_for(model)
        if provider == ANTHROPIC:
            continue
        if config.env_api_key(provider) is None:
            return _missing_key(model, provider)
        try:
            importlib.import_module(SDK_MODULES[provider])
        except ImportError as exc:
            return f"model {model!r}: the {SDK_MODULES[provider]} SDK is not installed ({exc}) — uv sync --extra llm"
    return None


def _missing_key(model: str, provider: str) -> str:
    from .. import config

    return (
        f"model {model!r}: no {provider} API key in the environment — set one of "
        f"{', '.join(config.PROVIDER_ENV_VARS[provider])}"
    )


# ── the two providers' replies, normalised ──────────────────────────────────


def openai_reply(response: Any) -> ProviderReply:
    """An OpenAI ``Response`` as a :class:`~alienbio.suite.llm_agent.ProviderReply`.

    Its ``input_tokens`` counts cached and cache-written tokens, which are
    taken out here; ``output_tokens`` already includes reasoning tokens. A
    full context window reports the same reason as the output cap, so both
    read as ``truncated``. Arguments that are not a JSON object are kept as
    text: not an action, and visible on the record as an invalid reply."""
    action: Optional[dict[str, Any]] = None
    texts: list[str] = []
    refused = False
    for item in response.output or ():
        kind = getattr(item, "type", None)
        if kind == "function_call" and action is None:
            try:
                arguments = json.loads(item.arguments)
            except ValueError:
                arguments = None
            if isinstance(arguments, dict):
                action = arguments
            else:
                texts.append(str(item.arguments))
        elif kind == "message":
            for part in item.content or ():
                if getattr(part, "type", None) == "refusal":
                    refused = True
                    texts.append(part.refusal)
                elif getattr(part, "type", None) == "output_text":
                    texts.append(part.text)
    status = getattr(response, "status", None)
    reason = getattr(getattr(response, "incomplete_details", None), "reason", None)
    if refused or reason == "content_filter":
        stop = STOP_REFUSAL
    elif reason == "max_output_tokens":
        stop = STOP_TRUNCATED
    else:
        stop = STOP_COMPLETE if status == "completed" else STOP_OTHER
    usage = getattr(response, "usage", None)
    details_in = getattr(usage, "input_tokens_details", None)
    cached = getattr(details_in, "cached_tokens", 0) or 0
    written = getattr(details_in, "cache_write_tokens", 0) or 0
    return ProviderReply(
        text="".join(texts),
        action=action,
        stop_reason=stop,
        raw_stop_reason=reason or ("refusal" if refused else status),
        input_tokens=(getattr(usage, "input_tokens", 0) or 0) - cached - written,
        output_tokens=getattr(usage, "output_tokens", 0) or 0,
        cache_read_tokens=cached,
        cache_write_tokens=written,
        thinking_tokens=getattr(getattr(usage, "output_tokens_details", None), "reasoning_tokens", None),
        refusal_category="content_filter" if reason == "content_filter" else None,
        request_id=getattr(response, "_request_id", None),
        returned_model=getattr(response, "model", None),
    )


#: The Interactions API's ``status`` values that end a reply; any other is
#: ``other``. No documented status says the model refused or was blocked, so
#: none maps to ``refusal``.
_GOOGLE_STOPS: Mapping[str, str] = {
    "completed": STOP_COMPLETE,
    "requires_action": STOP_COMPLETE,
    "incomplete": STOP_TRUNCATED,
    "requires_continuation": STOP_TRUNCATED,
}


def google_reply(interaction: Any) -> ProviderReply:
    """A Google ``Interaction`` as a :class:`~alienbio.suite.llm_agent.ProviderReply`.

    Its ``total_output_tokens`` leaves thought tokens out, so they are added
    here (they are billed as output); ``total_input_tokens`` counts the
    cached ones, taken out here. It reports no cache writes."""
    action: Optional[dict[str, Any]] = None
    texts: list[str] = []
    for step in interaction.steps or ():
        kind = getattr(step, "type", None)
        if kind == "function_call" and action is None and isinstance(step.arguments, dict):
            action = step.arguments
        elif kind == "model_output":
            texts.extend(part.text for part in step.content or () if getattr(part, "type", None) == "text")
    status = getattr(interaction, "status", None)
    usage = getattr(interaction, "usage", None)
    cached = getattr(usage, "total_cached_tokens", 0) or 0
    thought = getattr(usage, "total_thought_tokens", None)
    return ProviderReply(
        text="".join(texts),
        action=action,
        stop_reason=_GOOGLE_STOPS.get(status or "", STOP_OTHER),
        raw_stop_reason=status,
        input_tokens=(getattr(usage, "total_input_tokens", 0) or 0) - cached,
        output_tokens=(getattr(usage, "total_output_tokens", 0) or 0) + (thought or 0),
        cache_read_tokens=cached,
        thinking_tokens=thought,
        request_id=getattr(interaction, "id", None),
        returned_model=getattr(interaction, "model", None),
    )


def _failure(response: Any) -> Optional[str]:
    """What a failed or cancelled response says went wrong, else ``None``."""
    if getattr(response, "status", None) not in ("failed", "cancelled"):
        return None
    errors = [getattr(response, "error", None), *(getattr(response, "errors", None) or ())]
    shown = "; ".join(f"{getattr(e, 'code', '')}: {getattr(e, 'message', '')}" for e in errors if e is not None)
    return f"response status {response.status}" + (f" ({shown[:200]})" if shown else "")


# ── the two provider fns ────────────────────────────────────────────────────


def _metered_llm_fn(
    model: str,
    max_tokens: int,
    send: Callable[[Directive, Any, bool, int], Any],
    normalise: Callable[[Any], ProviderReply],
    *,
    meter: Optional[UsageMeter],
    max_attempts: int,
    backoff_s: float,
    effort: Optional[str],
) -> LLMFn:
    """The part of a provider fn that does not depend on the provider: the
    turn's output budget, the free-text channels, the counted retry, the
    meter entry. ``send(directive, context, free_text, cap)`` makes one
    request. The seed is not sent."""

    def llm_fn(directive: Directive, context: Any, seed: Seed) -> Any:
        del seed
        budget, context = pop_output_budget(context)
        cap = budget if budget is not None else max_tokens
        free_text = is_probe_context(context) or is_compact_context(context) or is_judge_context(context)
        attempts = [0]

        def create() -> ProviderReply:
            attempts[0] += 1
            start = time.perf_counter()
            response = send(directive, context, free_text, cap)
            reply = normalise(response)
            record_reply(
                meter, reply, model=model, latency_s=time.perf_counter() - start, attempt=attempts[0],
                max_tokens=cap, effort=effort,
            )
            failure = _failure(response)
            if failure is not None:
                raise ProviderResponseFailed(f"{model}: {failure}")
            return reply

        reply: ProviderReply = _call_with_retry(
            create, meter, max_attempts, backoff_s, provider=provider_for(model)
        )
        return reply.value(free_text=free_text)

    return llm_fn


def _key_for(model: str, provider: str) -> str:
    """The provider's key, refusing without one, or under a cassette session
    (a cassette holds Anthropic requests only)."""
    from .. import config
    from .cassette import CassetteError, active_session

    if active_session() is not None:
        raise CassetteError(f"model {model!r}: cassettes hold Anthropic calls only")
    key = config.env_api_key(provider)
    if key is None:
        raise RuntimeError(_missing_key(model, provider))
    return key


def _history_blocks(context: Any, free_text: bool, cache_history: bool) -> Optional[list[str]]:
    """The context as append-only text blocks (:func:`cached_history_content`)
    when its history is to be cached, else ``None``."""
    if not cache_history or free_text or not isinstance(context, Mapping) or "history" not in context:
        return None
    return [block["text"] for block in cached_history_content(context)]


def openai_llm_fn(
    model: str,
    max_tokens: int = PROVIDER_DEFAULT_MAX_TOKENS,
    *,
    structured: bool = True,
    meter: Optional[UsageMeter] = None,
    max_attempts: int = 5,
    backoff_s: float = 1.0,
    temperature: Optional[Union[float, str]] = None,
    top_p: Optional[float] = None,
    effort: Optional[str] = None,
    cache_history: bool = False,
) -> LLMFn:
    """An OpenAI-backed :data:`~alienbio.suite.ops.LLMFn` over the Responses API.

    The directive is a developer message and the context the user message;
    ``effort`` is ``reasoning.effort`` (unset sends nothing: the provider's
    default). The cap is ``max_output_tokens``, which counts reasoning.
    Responses are not stored at the provider.

    Caching is explicit, so the turn's changing tail is never written: the
    directive ends one breakpoint, and ``cache_history`` marks the two newest
    history entries — the older of them is where the previous turn's prefix
    ended, and a request reads only the breakpoints it carries itself.

    Raises:
        RuntimeError: no OpenAI key in the environment.
        ValueError: a setting ``model`` does not take
            (:func:`validate_provider_request`).
    """
    validate_provider_request(model, effort=effort, temperature=temperature, top_p=top_p)
    key = _key_for(model, OPENAI)
    # The SDK's own silent retries are off: every resend is counted here.
    client: Any = importlib.import_module(SDK_MODULES[OPENAI]).OpenAI(api_key=key, max_retries=0)

    def text_block(text: str, *, breakpoint_after: bool = False) -> dict[str, Any]:
        block: dict[str, Any] = {"type": "input_text", "text": text}
        if breakpoint_after:
            block["prompt_cache_breakpoint"] = {"mode": "explicit"}
        return block

    def send(directive: Directive, context: Any, free_text: bool, cap: int) -> Any:
        blocks = _history_blocks(context, free_text, cache_history) or [json.dumps(context, sort_keys=True)]
        newest = len(blocks) - 2  # the last block is the current turn
        request: dict[str, Any] = {
            "model": model,
            "input": [
                {"role": "developer", "content": [text_block(directive, breakpoint_after=True)]},
                {
                    "role": "user",
                    "content": [
                        text_block(text, breakpoint_after=newest - 1 <= i <= newest) for i, text in enumerate(blocks)
                    ],
                },
            ],
            "max_output_tokens": cap,
            "prompt_cache_options": {"mode": "explicit"},
            "store": False,
        }
        if effort is not None:
            request["reasoning"] = {"effort": effort}
        if structured and not free_text:
            request["tools"] = [
                {
                    "type": "function",
                    "name": "emit_action",
                    "description": EMIT_ACTION_DESCRIPTION,
                    "parameters": ACTION_INPUT_SCHEMA,
                    "strict": False,
                }
            ]
            request["tool_choice"] = "auto"
            request["parallel_tool_calls"] = False
        return client.responses.create(**request)

    return _metered_llm_fn(
        model, max_tokens, send, openai_reply,
        meter=meter, max_attempts=max_attempts, backoff_s=backoff_s, effort=effort,
    )


def google_llm_fn(
    model: str,
    max_tokens: int = PROVIDER_DEFAULT_MAX_TOKENS,
    *,
    structured: bool = True,
    meter: Optional[UsageMeter] = None,
    max_attempts: int = 5,
    backoff_s: float = 1.0,
    temperature: Optional[Union[float, str]] = None,
    top_p: Optional[float] = None,
    effort: Optional[str] = None,
    cache_history: bool = False,
) -> LLMFn:
    """A Google-backed :data:`~alienbio.suite.ops.LLMFn` over the Interactions API.

    The directive is the system instruction and the context the input;
    ``effort`` is ``thinking_level`` (unset sends nothing: the provider's
    default). The cap is ``max_output_tokens``, which counts thought tokens.
    Interactions are not stored at the provider. Caching there is automatic
    on a repeated prefix; ``cache_history`` only orders the context so that
    its prefix repeats. The API has no switch for one tool call at most: the
    first is read.

    Raises:
        RuntimeError: no Google key in the environment.
        ValueError: a setting ``model`` does not take
            (:func:`validate_provider_request`).
    """
    validate_provider_request(model, effort=effort, temperature=temperature, top_p=top_p)
    key = _key_for(model, GOOGLE)
    # One attempt per send: the SDK's silent retries would go uncounted.
    client: Any = importlib.import_module(SDK_MODULES[GOOGLE]).Client(
        api_key=key, http_options={"retry_options": {"attempts": 1}}
    )

    def send(directive: Directive, context: Any, free_text: bool, cap: int) -> Any:
        blocks = _history_blocks(context, free_text, cache_history)
        generation: dict[str, Any] = {"max_output_tokens": cap}
        if effort is not None:
            generation["thinking_level"] = effort
        request: dict[str, Any] = {
            "model": model,
            "system_instruction": directive,
            "input": "".join(blocks) if blocks is not None else json.dumps(context, sort_keys=True),
            "generation_config": generation,
            "store": False,
            # One call is one request; a reply the server paused is a cut one.
            "automatic_continuation": False,
        }
        if structured and not free_text:
            generation["tool_choice"] = "auto"
            request["tools"] = [
                {
                    "type": "function",
                    "name": "emit_action",
                    "description": EMIT_ACTION_DESCRIPTION,
                    "parameters": ACTION_INPUT_SCHEMA,
                }
            ]
        return client.interactions.create(**request)

    return _metered_llm_fn(
        model, max_tokens, send, google_reply,
        meter=meter, max_attempts=max_attempts, backoff_s=backoff_s, effort=effort,
    )


def provider_llm_fn(model: str, max_tokens: int = PROVIDER_DEFAULT_MAX_TOKENS, **options: Any) -> LLMFn:
    """The provider fn for ``model`` (:func:`provider_for`), built with
    ``options`` — the keyword arguments the three fns share."""
    provider = provider_for(model)
    if provider == OPENAI:
        return openai_llm_fn(model, max_tokens, **options)
    if provider == GOOGLE:
        return google_llm_fn(model, max_tokens, **options)
    # Read off the module at call time: tests replace it there.
    from . import llm_agent

    return llm_agent.default_anthropic_llm_fn(model, max_tokens=max_tokens, **options)


__all__ = [
    "ANTHROPIC",
    "GOOGLE",
    "MODEL_PREFIXES",
    "OPENAI",
    "ProviderResponseFailed",
    "google_llm_fn",
    "google_reply",
    "openai_llm_fn",
    "openai_reply",
    "provider_access_violation",
    "provider_for",
    "provider_llm_fn",
    "validate_provider_request",
]
