"""Row 1457 — what the live agent's request looks like: the action tool under
automatic choice, the ``effort`` dial, the opt-in cached history, and
streaming above the SDK's non-streaming cap. A fake SDK records every
request; nothing here reaches a network."""

from __future__ import annotations

import json
import sys
import types
from typing import Any

import pytest

from alienbio.suite.dist import Seed
from alienbio.suite.drafters import FACTORY_DIALS, WORLD_INVARIANT_DIALS
from alienbio.suite.expr_experiment import load_experiment, spec_to_text
from alienbio.suite.guards import agent_construction_violation
from alienbio.suite.llm_agent import (
    ACTION_INPUT_SCHEMA,
    DEFAULT_DIRECTIVE,
    SDK_NONSTREAMING_MAX_TOKENS,
    LLMAgent,
    anthropic_effort_fields,
    cached_history_content,
    default_anthropic_llm_fn,
)
from alienbio.suite.observation import Observation
from alienbio.suite.spec import ExperimentSpec, spec_from_dict, spec_to_dict

OBS = Observation(({"m01": 1.0},))
WAIT = {"type": "wait", "duration": 1.0}


class FakeSDK:
    """``replies`` are dicts (a tool call) or strings (a text reply), in call
    order; the last repeats."""

    def __init__(self, monkeypatch, replies: list[Any]):
        self.requests: list[dict[str, Any]] = []
        self.streamed: list[int] = []
        fake = self

        def respond(kw: dict[str, Any]) -> Any:
            fake.requests.append(kw)
            out = replies[min(len(fake.requests), len(replies)) - 1]
            block = (
                types.SimpleNamespace(type="tool_use", input=out)
                if isinstance(out, dict)
                else types.SimpleNamespace(type="text", text=out)
            )
            usage = types.SimpleNamespace(
                input_tokens=10, output_tokens=2, cache_read_input_tokens=0, cache_creation_input_tokens=0
            )
            return types.SimpleNamespace(content=[block], usage=usage, stop_reason="end_turn")

        class _Stream:
            def __init__(self, kw):
                self.kw = kw

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return None

            def get_final_message(self):
                fake.streamed.append(self.kw["max_tokens"])
                return respond(self.kw)

        class _Messages:
            def create(self, **kw):
                return respond(kw)

            def stream(self, **kw):
                return _Stream(kw)

        class _Client:
            def __init__(self, api_key):
                self.messages = _Messages()

        monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=_Client))
        monkeypatch.setattr("alienbio.config.get_api_key", lambda name: "k")


def _spec(**extra: Any) -> ExperimentSpec:
    base: dict[str, Any] = dict(
        name="s", axes=(("pathway_length", (3,)),), drafter="identify_pathway", agent="llm",
        trials_per_condition=1, base_seed=1,
    )
    return ExperimentSpec(**{**base, **extra})


# ── automatic tool choice ───────────────────────────────────────────────────


def test_the_tool_is_offered_not_forced(monkeypatch):
    sdk = FakeSDK(monkeypatch, [WAIT])
    default_anthropic_llm_fn("claude-haiku-5-5")("D", {"turn": 0}, Seed(1))
    req = sdk.requests[0]
    assert req["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
    assert [t["name"] for t in req["tools"]] == ["emit_action"]
    assert "output_config" not in req and "thinking" not in req


def test_a_text_reply_is_parsed_and_one_without_an_action_is_counted_and_retried(monkeypatch):
    sdk = FakeSDK(monkeypatch, ["Let me think about it.", 'I will wait. {"type": "wait", "duration": 1.0}'])
    agent = LLMAgent(default_anthropic_llm_fn("claude-haiku-5-5"), Seed(1))
    action, _ = agent.act(OBS)
    assert type(action).__name__ == "Wait"
    assert agent.parse_failures == 1 and len(sdk.requests) == 2


# ── the explanation field ───────────────────────────────────────────────────


def test_no_field_named_reasoning_is_asked_for_and_both_names_are_read():
    assert "reasoning" not in ACTION_INPUT_SCHEMA["properties"] and '"reasoning"' not in DEFAULT_DIRECTIVE
    assert "note" in ACTION_INPUT_SCHEMA["properties"] and '"note"' in DEFAULT_DIRECTIVE
    for field in ("note", "reasoning"):
        contexts: list[Any] = []

        def llm_fn(directive, context, seed, field=field):
            contexts.append(context)
            return {**WAIT, field: "resting"}

        agent = LLMAgent(llm_fn, Seed(1))
        _, steps = agent.act(OBS)
        assert [s.content for s in steps] == ["resting"]
        action, _ = agent.act(OBS)
        entry = contexts[1]["history"][0]
        assert entry["note"] == "resting" and "reasoning" not in entry and field not in entry["action"]


# ── effort ──────────────────────────────────────────────────────────────────


def test_effort_is_sent_with_adaptive_thinking(monkeypatch):
    sdk = FakeSDK(monkeypatch, [WAIT])
    default_anthropic_llm_fn("claude-haiku-5-5", effort="high")("D", {"turn": 0}, Seed(1))
    assert sdk.requests[0]["output_config"] == {"effort": "high"}
    assert sdk.requests[0]["thinking"] == {"type": "adaptive"}


def test_effort_a_model_does_not_accept_is_refused_never_mapped():
    assert anthropic_effort_fields("claude-opus-4-5-20251101", "high") == {"output_config": {"effort": "high"}}
    assert anthropic_effort_fields("claude-haiku-4-5-20251001", None) == {}
    for model, effort in (
        ("claude-haiku-4-5-20251001", "low"),
        ("claude-sonnet-4-5-20250929", "high"),
        ("claude-opus-4-5-20251101", "max"),
        ("claude-sonnet-5", "extreme"),
    ):
        with pytest.raises(ValueError):
            anthropic_effort_fields(model, effort)


def test_effort_and_cache_history_thread_through_the_spec_and_the_yaml_form():
    plain = spec_to_dict(_spec())
    assert "effort" not in plain and "cache_history" not in plain  # an unset spec is unchanged
    spec = _spec(effort="high", cache_history=True)
    assert spec_from_dict(spec_to_dict(spec)) == spec
    assert load_experiment("inline.yaml", text=spec_to_text(spec), trusted=False) == spec
    with pytest.raises(ValueError, match="effort"):
        _spec(effort="extreme")
    with pytest.raises(ValueError, match="cache_history"):
        _spec(cache_history="yes")
    assert {"effort", "cache_history"} <= FACTORY_DIALS & set(WORLD_INVARIANT_DIALS)


def test_an_effort_axis_overrides_the_spec_and_reaches_the_request(monkeypatch):
    from alienbio.suite.agents import AGENTS

    sdk = FakeSDK(monkeypatch, [WAIT])
    factory = AGENTS["llm"](_spec(effort="low", model="claude-sonnet-5"))
    factory(Seed(1), {}).act(OBS)
    factory(Seed(1), {"effort": "max"}).act(OBS)
    assert [r["output_config"]["effort"] for r in sdk.requests] == ["low", "max"]


def test_the_preflight_agent_check_refuses_a_bad_arm():
    assert agent_construction_violation(_spec(effort="high", model="claude-sonnet-5")) is None
    refused = agent_construction_violation(_spec(effort="high", model="claude-haiku-4-5-20251001"))
    assert refused is not None and "no effort control" in refused
    for bad in ({"memory": 3}, {"history_token_limit": 500}):
        refused = agent_construction_violation(_spec(cache_history=True, **bad))
        assert refused is not None and "cache_history" in refused


# ── cached history ──────────────────────────────────────────────────────────


def _text(content: Any) -> str:
    return content if isinstance(content, str) else "".join(b["text"] for b in content)


def _run(monkeypatch, *, cache_history: bool, turns: int = 4) -> list[dict[str, Any]]:
    from alienbio.suite.agent import ActionOutcome

    sdk = FakeSDK(monkeypatch, [{**WAIT, "note": "n"}])
    agent = LLMAgent(default_anthropic_llm_fn("claude-haiku-5-5", cache_history=cache_history), Seed(1))
    for turn in range(turns):
        action, _ = agent.act(OBS)
        agent.notice(ActionOutcome(turn=turn, action=action, accepted=True))
    return sdk.requests


def test_cached_history_tells_the_model_the_same_json(monkeypatch):
    plain = _run(monkeypatch, cache_history=False)
    cached = _run(monkeypatch, cache_history=True)
    assert all(isinstance(r["messages"][0]["content"], str) for r in plain)
    for a, b in zip(plain, cached):
        assert json.loads(_text(a["messages"][0]["content"])) == json.loads(_text(b["messages"][0]["content"]))
    assert json.loads(_text(cached_history_content({"turn": 0, "compartments": [], "history": []}))) == {
        "turn": 0, "compartments": [], "history": []
    }


def test_each_turns_cached_prefix_is_a_prefix_of_the_next(monkeypatch):
    contents = [r["messages"][0]["content"] for r in _run(monkeypatch, cache_history=True)]
    assert len(contents[0]) == 1  # turn 0 has no history to cache
    for earlier, later in zip(contents[1:], contents[2:]):
        marked = [i for i, b in enumerate(earlier) if "cache_control" in b]
        assert marked == [len(earlier) - 2]  # one breakpoint, on the newest history entry
        upto = marked[0] + 1
        assert [b["text"] for b in earlier[:upto]] == [b["text"] for b in later[:upto]]
        assert len(later) == len(earlier) + 1  # one new block a turn, inside the lookback


def test_a_probe_call_keeps_the_one_string_form(monkeypatch):
    sdk = FakeSDK(monkeypatch, ["an answer"])
    fn = default_anthropic_llm_fn("claude-haiku-5-5", cache_history=True)
    fn("D", {"probe": "p?", "turn": 1, "history": [{"turn": 0}]}, Seed(1))
    assert isinstance(sdk.requests[0]["messages"][0]["content"], str)


# ── streaming ───────────────────────────────────────────────────────────────


def test_a_cap_above_the_sdks_non_streaming_limit_is_streamed(monkeypatch):
    sdk = FakeSDK(monkeypatch, [WAIT])
    default_anthropic_llm_fn("claude-haiku-5-5", SDK_NONSTREAMING_MAX_TOKENS)("D", {"turn": 0}, Seed(1))
    assert sdk.streamed == []
    out = default_anthropic_llm_fn("claude-haiku-5-5")("D", {"turn": 0, "max_tokens": 32_000}, Seed(1))
    assert sdk.streamed == [32_000] and out == WAIT


def test_the_streaming_limit_is_the_installed_sdks():
    anthropic = pytest.importorskip("anthropic")
    from anthropic._base_client import BaseClient

    calc = BaseClient._calculate_nonstreaming_timeout
    owner = types.SimpleNamespace()
    calc(owner, SDK_NONSTREAMING_MAX_TOKENS, None)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        calc(owner, SDK_NONSTREAMING_MAX_TOKENS + 1, None)  # type: ignore[arg-type]
    assert anthropic is not None
