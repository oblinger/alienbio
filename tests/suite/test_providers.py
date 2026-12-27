"""Row 1456 — the OpenAI and Google provider fns beside Anthropic's: one
scripted episode gives the same record through all three, each request is the
provider's own shape, and a key, effort, sampling or price a model lacks
refuses before spend. Fake clients only."""

from __future__ import annotations

import dataclasses
import json
import sys
from types import SimpleNamespace as NS
from typing import Any, Optional

import pytest

from alienbio.suite.agents import AGENTS
from alienbio.suite.cassette import cassette_violation
from alienbio.suite.dist import Seed
from alienbio.suite.drafters import DRAFTERS
from alienbio.suite.experiment import run_experiment
from alienbio.suite.failure_modes import PROVIDER_ERROR, classify_trial
from alienbio.suite.guards import preflight
from alienbio.suite.llm_agent import (
    DOCUMENTED_MODEL_IDS,
    LONG_PROMPT_PRICES,
    MODEL_PRICES_USD_PER_MTOK,
    UsageMeter,
    cost_usd,
    usage_cost_usd,
)
from alienbio.suite.providers import google_reply, openai_reply, provider_for, provider_llm_fn
from alienbio.suite.runner import run
from alienbio.suite.spec import ExperimentSpec, estimate_cost, require_pinned_model
from alienbio.suite.store import read_records
from alienbio.suite.types import AnswerObjective

MODELS = {"anthropic": "claude-haiku-5-5", "openai": "gpt-6-luna", "google": "gemini-4-carbon"}
KEYS = {"openai": "OPENAI_API_KEY", "google": "GEMINI_API_KEY"}

#: One reply, provider-neutral: what it says, how it ended, and its tokens
#: (uncached input, cached input, visible output, thinking).
WAIT = {"type": "wait", "duration": 1.0}


@dataclasses.dataclass(frozen=True)
class Say:
    out: Any
    cut: bool = False
    tokens: tuple[int, int, int, int] = (40, 60, 7, 5)


def anthropic_response(say: Say) -> Any:
    fresh, cached, visible, thinking = say.tokens
    tool = isinstance(say.out, dict)
    return NS(
        content=[NS(type="tool_use", input=say.out) if tool else NS(type="text", text=say.out)],
        stop_reason="max_tokens" if say.cut else "tool_use" if tool else "end_turn",
        stop_details=None,
        model="returned",
        _request_id="rq",
        usage=NS(
            input_tokens=fresh, output_tokens=visible + thinking, cache_read_input_tokens=cached,
            cache_creation_input_tokens=0, output_tokens_details=NS(thinking_tokens=thinking),
        ),
    )


def openai_response(say: Say) -> Any:
    fresh, cached, visible, thinking = say.tokens
    item = (
        NS(type="function_call", name="emit_action", arguments=json.dumps(say.out))
        if isinstance(say.out, dict)
        else NS(type="message", content=[NS(type="output_text", text=say.out)])
    )
    return NS(
        output=[NS(type="reasoning"), item],
        status="incomplete" if say.cut else "completed",
        incomplete_details=NS(reason="max_output_tokens") if say.cut else None,
        error=None,
        model="returned",
        _request_id="rq",
        usage=NS(
            input_tokens=fresh + cached, input_tokens_details=NS(cached_tokens=cached, cache_write_tokens=0),
            output_tokens=visible + thinking, output_tokens_details=NS(reasoning_tokens=thinking),
        ),
    )


def google_response(say: Say) -> Any:
    fresh, cached, visible, thinking = say.tokens
    tool = isinstance(say.out, dict)
    step = (
        NS(type="function_call", name="emit_action", arguments=say.out)
        if tool
        else NS(type="model_output", content=[NS(type="text", text=say.out)])
    )
    return NS(
        steps=[NS(type="thought"), step],
        status="incomplete" if say.cut else "requires_action" if tool else "completed",
        errors=None,
        model="returned",
        id="rq",
        usage=NS(
            total_input_tokens=fresh + cached, total_cached_tokens=cached,
            total_output_tokens=visible, total_thought_tokens=thinking,
        ),
    )


#: Every fake client built, newest last.
CLIENTS: list[Any] = []

RESPONSES = {"anthropic": anthropic_response, "openai": openai_response, "google": google_response}


@pytest.fixture
def fake(monkeypatch):
    """Install one provider's fake SDK answering from a script (the last
    entry repeats; an exception is raised; a non-``Say`` is returned as is)."""

    def install(provider: str, *script: Any) -> list[dict[str, Any]]:
        requests: list[dict[str, Any]] = []

        def create(**request: Any) -> Any:
            requests.append(request)
            say = script[min(len(requests), len(script)) - 1]
            if isinstance(say, Exception):
                raise say
            return RESPONSES[provider](say) if isinstance(say, Say) else say

        def client(**kwargs: Any) -> Any:
            endpoint = NS(create=create)
            built = NS(messages=endpoint, responses=endpoint, interactions=endpoint, built_with=kwargs)
            CLIENTS.append(built)
            return built

        if provider == "anthropic":
            monkeypatch.setitem(sys.modules, "anthropic", NS(Anthropic=client))
            monkeypatch.setattr("alienbio.config.get_api_key", lambda name: "k")
        else:
            monkeypatch.setenv(KEYS[provider], "k")
            if provider == "openai":
                monkeypatch.setitem(sys.modules, "openai", NS(OpenAI=client))
            else:
                monkeypatch.setitem(sys.modules, "google.genai", NS(Client=client))
        monkeypatch.setattr("alienbio.suite.llm_agent._sleep", lambda s: None)
        return requests

    return install


def _spec(model: str, **extra: Any) -> ExperimentSpec:
    base: dict[str, Any] = dict(
        name="s", axes=(("pathway_length", (3,)),), drafter="identify_pathway", agent="llm", model=model,
        temperature="provider-fixed", trials_per_condition=1, base_seed=1, fixed_dials={"max_turns": 4},
    )
    return ExperimentSpec(**{**base, **extra})


def _episode(model: str, **spec: Any) -> Any:
    dials = {"pathway_length": 3, "max_turns": 4}
    world, task = DRAFTERS["identify_pathway"](Seed(1), dials)
    return run(world, task, AGENTS["llm"](_spec(model, **spec))(Seed(2), dials), dials, Seed(3))


# ── one episode, three providers ────────────────────────────────────────────


def test_one_scripted_episode_gives_the_same_record_through_every_provider(fake):
    _world, task = DRAFTERS["identify_pathway"](Seed(1), {"pathway_length": 3, "max_turns": 4})
    assert isinstance(task.objective, AnswerObjective)
    commit = {"type": "commit", "answer": {"value": list(task.objective.key.value), "kind": "ordered_path"}}
    script = (Say(WAIT), Say("no action here"), Say({"type": "wait"}, cut=True), Say(json.dumps(WAIT)), Say(commit))
    seen = {}
    for provider, model in MODELS.items():
        fake(provider, *script)
        record = _episode(model, effort="high", max_tokens=2048)
        calls = [
            {k: v for k, v in c.items() if k not in ("latency_s", "model", "raw_stop_reason")}
            for c in record.usage["per_call"]
        ]
        seen[provider] = (record.objective_score, record.turns, record.action_log, record.invalid_replies, calls)
        assert {c["model"] for c in record.usage["per_call"]} == {model}
    score, turns, _log, invalid, calls = seen["anthropic"]
    assert (score, turns, len(invalid)) == (1.0, 3, 2)
    assert [(c["reply"], c["stop_reason"]) for c in calls] == [
        ("tool", "complete"), ("text", "complete"), ("tool", "truncated"), ("text", "complete"), ("tool", "complete"),
    ]
    assert calls[0] == {
        "turn": 0, "ask": 1, "channel": "main", "attempt": 1, "reply": "tool", "stop_reason": "complete",
        "input_tokens": 40, "cache_read_tokens": 60, "cache_write_tokens": 0, "output_tokens": 12,
        "thinking_tokens": 5, "max_tokens": 2048, "effort": "high", "request_id": "rq", "returned_model": "returned",
    }
    assert seen["openai"] == seen["anthropic"] and seen["google"] == seen["anthropic"]


@pytest.mark.parametrize("provider", ["openai", "google"])
def test_a_resend_is_counted_and_a_probe_is_free_text(fake, provider):
    limit = type("RateLimitError", (Exception,), {})("slow down")
    limit.response = NS(headers={"retry-after": "9"})  # type: ignore[attr-defined]
    requests = fake(provider, limit, Say(json.dumps(WAIT)))
    meter = UsageMeter()
    fn = provider_llm_fn(MODELS[provider], meter=meter)
    assert fn("D", {"probe": "why?", "turn": 0}, Seed(1)) == json.dumps(WAIT)
    assert meter.per_call[0]["attempt"] == 2 and meter.events[0]["wait_s"] == 9.0
    assert "tools" not in requests[-1]


def test_no_sdk_resends_on_its_own(fake):
    for provider, model in MODELS.items():
        fake(provider, Say(WAIT))
        provider_llm_fn(model)
    anthropic, openai, google = CLIENTS[-3:]
    assert anthropic.max_retries == 0 and openai.built_with["max_retries"] == 0
    assert google.built_with["http_options"] == {"retry_options": {"attempts": 1}}


@pytest.mark.parametrize("provider", ["openai", "google"])
def test_a_failed_response_is_metered_and_ends_the_trial_as_a_provider_error(fake, provider, tmp_path):
    say = RESPONSES[provider](Say("x"))
    say.status = "failed"
    say.error, say.errors = NS(code="server_error", message="boom"), None
    fake(provider, say)
    run_experiment(_spec(MODELS[provider]), out_dir=str(tmp_path / "r"))
    ((_line, _d, record),) = read_records(tmp_path / "r" / "records.jsonl")
    assert classify_trial(record) == PROVIDER_ERROR and "boom" in (record.error or "")
    assert record.usage is not None and record.usage["calls"] == 1


# ── the requests ────────────────────────────────────────────────────────────

CONTEXT = {"history": [{"a": 1}, {"b": 2}, {"c": 3}], "turn": 3}


def test_the_openai_request(fake):
    requests = fake("openai", Say(WAIT))
    provider_llm_fn("gpt-6-luna", effort="max", cache_history=True)("D", {**CONTEXT, "max_tokens": 900}, Seed(1))
    (request,) = requests
    developer, user = request["input"]
    marks = ["prompt_cache_breakpoint" in b for b in user["content"]]
    assert developer["role"] == "developer" and developer["content"][0]["text"] == "D"
    assert "prompt_cache_breakpoint" in developer["content"][0]
    # The previous turn's prefix ended one entry back: both ends are marked.
    assert marks == [False, True, True, False]
    assert json.loads("".join(b["text"] for b in user["content"])) == CONTEXT
    assert request["reasoning"] == {"effort": "max"} and request["max_output_tokens"] == 900
    assert (request["tool_choice"], request["parallel_tool_calls"], request["store"]) == ("auto", False, False)
    assert "temperature" not in request and "top_p" not in request


def test_the_google_request(fake):
    requests = fake("google", Say(WAIT))
    provider_llm_fn("gemini-4-carbon", effort="low")("D", CONTEXT, Seed(1))
    (request,) = requests
    assert request["system_instruction"] == "D" and json.loads(request["input"]) == CONTEXT
    assert request["generation_config"] == {"max_output_tokens": 1024, "thinking_level": "low", "tool_choice": "auto"}
    assert request["store"] is False and request["tools"][0]["name"] == "emit_action"


def test_unset_effort_sends_nothing(fake):
    requests = fake("openai", Say(WAIT))
    provider_llm_fn("gpt-6-luna")("D", CONTEXT, Seed(1))
    assert "reasoning" not in requests[0]
    requests = fake("google", Say(WAIT))
    provider_llm_fn("gemini-4-carbon")("D", CONTEXT, Seed(1))
    assert "thinking_level" not in requests[0]["generation_config"]


# ── stop reasons ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "status,reason,normal,raw",
    [
        ("completed", None, "complete", "completed"),
        ("incomplete", "max_output_tokens", "truncated", "max_output_tokens"),
        ("incomplete", "content_filter", "refusal", "content_filter"),
        ("incomplete", "max_messages", "other", "max_messages"),
        ("failed", None, "other", "failed"),
    ],
)
def test_openai_stop_reasons(status: str, reason: Optional[str], normal: str, raw: str):
    response = NS(output=[], status=status, incomplete_details=NS(reason=reason) if reason else None, usage=None)
    reply = openai_reply(response)
    assert (reply.stop_reason, reply.raw_stop_reason) == (normal, raw)


def test_an_openai_refusal_part_is_a_refusal_and_bad_arguments_are_text():
    refusal = NS(output=[NS(type="message", content=[NS(type="refusal", refusal="no")])], status="completed", usage=None)
    assert (openai_reply(refusal).stop_reason, openai_reply(refusal).text) == ("refusal", "no")
    broken = NS(output=[NS(type="function_call", arguments='{"type": "wa')], status="completed", usage=None)
    assert openai_reply(broken).action is None and openai_reply(broken).text == '{"type": "wa'


@pytest.mark.parametrize(
    "status,normal",
    [
        ("completed", "complete"), ("requires_action", "complete"), ("incomplete", "truncated"),
        ("requires_continuation", "truncated"), ("budget_exceeded", "other"), ("failed", "other"),
    ],
)
def test_google_stop_reasons(status: str, normal: str):
    reply = google_reply(NS(steps=[], status=status, usage=None))
    assert (reply.stop_reason, reply.raw_stop_reason) == (normal, status)


# ── what refuses before spend ───────────────────────────────────────────────


@pytest.mark.parametrize("provider", ["openai", "google"])
def test_a_missing_key_refuses_the_run_but_not_the_preflight(provider, tmp_path, monkeypatch):
    # A key in the config file does not count: these two read the environment only.
    monkeypatch.setattr("alienbio.config.load_config", lambda: {"api_keys": {provider: "in-file"}})
    spec = _spec(MODELS[provider])
    assert preflight(spec).refusal is None
    with pytest.raises(ValueError, match=KEYS[provider]):
        run_experiment(spec, out_dir=str(tmp_path / "r"))
    assert not (tmp_path / "r").exists()
    with pytest.raises(RuntimeError, match="no .* API key in the environment"):
        provider_llm_fn(MODELS[provider])


@pytest.mark.parametrize(
    "model,extra,message",
    [
        ("gemini-4-carbon", {"effort": "max"}, "not 'max'"),
        ("gemini-4-carbon", {"temperature": 0.5}, "provider-fixed"),
        ("gpt-6-luna", {"temperature": 0.5}, "provider-fixed"),
    ],
)
def test_a_setting_the_provider_does_not_take_refuses_in_preflight(model, extra, message):
    refusal = preflight(_spec(model, **extra)).refusal
    assert refusal is not None and message in str(refusal)


def test_an_undocumented_model_refuses_and_an_unpriced_one_needs_a_price():
    with pytest.raises(ValueError, match="neither a dated generation"):
        require_pinned_model("gpt-6-moon")
    with pytest.raises(ValueError, match="no published price"):
        estimate_cost(_spec("gpt-6-moon-20260101"))


def test_every_documented_model_is_pinned_priced_and_routed():
    for model in DOCUMENTED_MODEL_IDS:
        require_pinned_model(model)
        assert model in MODEL_PRICES_USD_PER_MTOK
    assert {provider_for(m) for m in DOCUMENTED_MODEL_IDS} == {"anthropic", "openai", "google"}


def test_a_cassette_holds_anthropic_calls_only():
    assert "Anthropic calls only" in str(cassette_violation(_spec("gpt-6-luna")))
    assert "Anthropic calls only" not in str(cassette_violation(_spec("claude-haiku-5-5")))


# ── long-prompt prices ──────────────────────────────────────────────────────


def test_a_call_over_the_threshold_is_billed_whole_at_the_long_rate():
    short = {"input_tokens": 40_000, "cache_read_tokens": 60_000, "cache_write_tokens": 0, "output_tokens": 10}
    long = {**short, "input_tokens": 40_001}
    usage = {k: short[k] + long[k] for k in short} | {"per_call": [short, long]}
    expected = cost_usd(40_000, 10, (0.10, 0.50), 60_000) + cost_usd(40_001, 10, (0.50, 2.50), 60_000)
    assert usage_cost_usd(usage, "claude-haiku-5-5") == pytest.approx(expected)
    # A model with one price reads its totals.
    assert usage_cost_usd(usage, "claude-sonnet-5") == cost_usd(80_001, 20, (2.0, 10.0), 120_000)


def test_the_estimate_prices_long_prompts_at_the_long_rate():
    def usd(prompt_tokens: int) -> Any:
        return estimate_cost(
            _spec("claude-haiku-5-5", expected_prompt_tokens=prompt_tokens, expected_turns=3, memory="none")
        )

    low, high = usd(100_000), usd(100_001)
    assert low.usd == pytest.approx(cost_usd(low.input_tokens, low.output_tokens, (0.10, 0.50)))
    assert high.usd == pytest.approx(cost_usd(high.input_tokens, high.output_tokens, (0.50, 2.50)))
    assert "long-prompt rate" in high.formula and "long-prompt rate" not in low.formula
    # Full memory: only the turns past the threshold pay it.
    mixed = estimate_cost(_spec("claude-haiku-5-5", expected_prompt_tokens=80_000, expected_turns=3, memory="full"))
    assert cost_usd(mixed.input_tokens, 0, (0.10, 0.50)) < mixed.usd < cost_usd(mixed.input_tokens, 9_999, (0.50, 2.50))
    assert set(LONG_PROMPT_PRICES) <= set(MODEL_PRICES_USD_PER_MTOK)


# ── the test guard ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("module,name", [("openai", "OpenAI"), ("openai", "AsyncOpenAI"), ("google.genai", "Client")])
def test_no_test_can_build_a_real_client(module, name):
    sdk = pytest.importorskip(module)
    with pytest.raises(RuntimeError, match="live provider in tests"):
        getattr(sdk, name)(api_key="k")
