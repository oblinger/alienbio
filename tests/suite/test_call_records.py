"""Row 1459 — what a live record keeps of each provider call: stop reason, cap,
effort, thinking tokens, ids; the text of every reply that held no action;
the abort tags and failure modes for a cut-short reply; the provider/harness
error split; and the two episode limits. Fake clients only."""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace
from typing import Any, Optional

import pytest

from alienbio.suite.agents import AGENTS
from alienbio.suite.cassette import response_from_dict, response_to_dict
from alienbio.suite.dist import Seed
from alienbio.suite.drafters import DRAFTERS, WORLD_INVARIANT_DIALS, guarded_dials
from alienbio.suite.experiment import run_experiment
from alienbio.suite.failure_modes import MODES, classify_trial
from alienbio.suite.faults import fault_exception
from alienbio.suite.llm_agent import (
    MAX_INVALID_REPLIES,
    MAX_INVALID_REPLY_CHARS,
    LLMAgent,
    UnusableReply,
    UsageMeter,
    anthropic_reply,
    default_anthropic_llm_fn,
)
from alienbio.suite.report_text import render_report
from alienbio.suite.runner import run
from alienbio.suite.spec import ExperimentSpec
from alienbio.suite.store import record_from_json, record_to_json

WAIT = {"type": "wait", "duration": 1.0}
COMMIT = {"type": "commit", "answer": {"value": [], "kind": "ordered_path"}}


def message(
    out: Any, stop: Optional[str] = None, *, thinking: Optional[int] = None, category: Optional[str] = None
) -> SimpleNamespace:
    block = SimpleNamespace(type="tool_use", input=out) if isinstance(out, dict) else SimpleNamespace(type="text", text=out)
    return SimpleNamespace(
        content=[block],
        stop_reason=stop or ("tool_use" if isinstance(out, dict) else "end_turn"),
        stop_details=SimpleNamespace(category=category) if category else None,
        model="claude-returned-1",
        _request_id="req_1",
        usage=SimpleNamespace(
            input_tokens=10, output_tokens=7, cache_read_input_tokens=0, cache_creation_input_tokens=0,
            output_tokens_details=SimpleNamespace(thinking_tokens=thinking) if thinking is not None else None,
        ),
    )


@pytest.fixture
def sdk(monkeypatch):
    """Install a fake SDK answering from a script (the last entry repeats;
    an exception entry is raised)."""

    def install(*script: Any) -> list[dict[str, Any]]:
        requests: list[dict[str, Any]] = []

        class _Messages:
            def create(self, **kw):
                requests.append(kw)
                out = script[min(len(requests), len(script)) - 1]
                if isinstance(out, Exception):
                    raise out
                return out

        monkeypatch.setitem(
            sys.modules, "anthropic", SimpleNamespace(Anthropic=lambda api_key: SimpleNamespace(messages=_Messages()))
        )
        monkeypatch.setattr("alienbio.config.get_api_key", lambda name: "k")
        monkeypatch.setattr("alienbio.suite.llm_agent._sleep", lambda s: None)
        return requests

    return install


def _spec(**extra: Any) -> ExperimentSpec:
    base: dict[str, Any] = dict(
        name="s", axes=(("pathway_length", (3,)),), drafter="identify_pathway", agent="llm", model="claude-sonnet-5",
        temperature="provider-fixed", trials_per_condition=1, base_seed=1, fixed_dials={"max_turns": 4},
    )
    return ExperimentSpec(**{**base, **extra})


def _trial(**dials: Any):
    spec = _spec(**{k: dials.pop(k) for k in ("effort", "max_tokens") if k in dials})
    dials = {"pathway_length": 3, "max_turns": 4, **dials}
    world, task = DRAFTERS["identify_pathway"](Seed(1), dials)
    return run(world, task, AGENTS["llm"](spec)(Seed(2), dials), dials, Seed(3))


# ── the per-call entry ──────────────────────────────────────────────────────


def test_every_call_is_on_the_record_with_what_the_provider_reported(sdk):
    sdk(message(WAIT, thinking=5), message("hm"), message(COMMIT))
    record = _trial(effort="high", max_tokens=2048)
    assert record.usage is not None
    calls = record.usage["per_call"]
    assert [(c["turn"], c["ask"], c["reply"], c["stop_reason"], c["raw_stop_reason"]) for c in calls] == [
        (0, 1, "tool", "complete", "tool_use"),
        (1, 1, "text", "complete", "end_turn"),
        (1, 2, "tool", "complete", "tool_use"),
    ]
    first = calls[0]
    assert (first["thinking_tokens"], first["output_tokens"]) == (5, 7) and "thinking_tokens" not in calls[1]
    assert (first["model"], first["returned_model"]) == ("claude-sonnet-5", "claude-returned-1")
    assert (first["effort"], first["max_tokens"], first["request_id"], first["channel"]) == ("high", 2048, "req_1", "main")
    assert "refusal_category" not in first
    line = json.loads(json.dumps(record_to_json(record, "c", 0)))
    assert line["usage"]["per_call"] == calls
    assert record_from_json(line).usage == record.usage


def test_a_resent_call_shows_its_attempt(sdk):
    sdk(fault_exception("rate_limit"), message(COMMIT))
    record = _trial()
    assert record.usage is not None
    assert record.usage["per_call"][0]["attempt"] == 2 and len(record.usage["events"]) == 1


def test_a_provider_fn_that_reports_no_stop_reason_leaves_the_record_unchanged():
    agent = LLMAgent(lambda d, c, s: WAIT, Seed(1))
    agent.act(())
    assert "per_call" not in agent.usage


@pytest.mark.parametrize(
    "raw,normal",
    [
        ("end_turn", "complete"), ("tool_use", "complete"), ("stop_sequence", "complete"), ("max_tokens", "truncated"),
        ("model_context_window_exceeded", "context_full"), ("refusal", "refusal"), ("pause_turn", "other"),
    ],
)
def test_anthropic_stop_reasons_normalise(raw, normal):
    reply = anthropic_reply(message("x", raw))
    assert (reply.stop_reason, reply.raw_stop_reason) == (normal, raw)


# ── cut-short replies ───────────────────────────────────────────────────────


def test_a_cut_short_reply_is_never_an_action_even_when_its_input_parses():
    for stop in ("max_tokens", "model_context_window_exceeded", "refusal"):
        assert isinstance(anthropic_reply(message(COMMIT, stop)).value(free_text=False), UnusableReply)
        text = 'I could {"type": "wait", "duration": 1.0} but'
        assert isinstance(anthropic_reply(message(text, stop)).value(free_text=False), UnusableReply)
    assert anthropic_reply(message("half an ans", "max_tokens")).value(free_text=True) == "half an ans"


@pytest.mark.parametrize(
    "reply,tag",
    [
        (message("so far", "max_tokens"), "truncated"),
        (message("so far", "model_context_window_exceeded"), "truncated"),
        (message("", "refusal", category="cyber"), "refusal"),
        (message("no action here"), "parse_exhausted"),
    ],
)
def test_a_turn_that_never_yields_an_action_is_tagged_by_its_last_reply(sdk, reply, tag):
    requests = sdk(reply)
    record = _trial()
    assert record.aborted == tag and classify_trial(record) == tag and tag in MODES
    assert record.usage is not None
    # Every re-ask at the same cap is a counted call, never a silent one.
    assert len(requests) == len(record.usage["per_call"]) == record.parse_failures == 3
    assert record.usage["per_call"][-1].get("refusal_category") == ("cyber" if tag == "refusal" else None)
    assert record_from_json(record_to_json(record, "c", 0)).aborted == tag


def test_a_truncation_a_retry_recovered_from_is_still_counted(sdk, tmp_path):
    sdk(message("so far", "max_tokens"), message(COMMIT))
    rmap = run_experiment(_spec(), out_dir=str(tmp_path / "run"))
    record = rmap.records[0]
    assert record.aborted is None and record.parse_failures == 1
    manifest = json.loads((tmp_path / "run" / "manifest.json").read_text())
    assert "  calls stopped 'truncated': 1\n" in render_report(rmap, manifest)


# ── the text of what failed ─────────────────────────────────────────────────


def test_invalid_replies_keep_their_text_bounded(sdk):
    long = "a" * 5_000 + "z" * 5_000
    sdk(message(long), message({"type": "intervene", "lever": 7}), message(COMMIT))
    record = _trial()
    kept = record.invalid_replies
    assert [(r["turn"], r["attempt"], r["chars"]) for r in kept][0] == (0, 1, 10_000)
    assert len(kept[0]["text"]) == MAX_INVALID_REPLY_CHARS and kept[0]["text"][0] == "a" and kept[0]["text"][-1] == "z"
    assert json.loads(kept[1]["text"]) == {"type": "intervene", "lever": 7}
    assert record_from_json(json.loads(json.dumps(record_to_json(record, "c", 0)))).invalid_replies == kept


def test_the_number_of_kept_replies_is_bounded_and_the_count_is_not():
    agent = LLMAgent(lambda d, c, s: "no", Seed(1), max_retries=MAX_INVALID_REPLIES + 5)
    agent.act(())
    assert agent.parse_failures == MAX_INVALID_REPLIES + 5 and len(agent.invalid_replies) == MAX_INVALID_REPLIES


def test_a_clean_record_carries_no_new_key(sdk):
    sdk(message(COMMIT))
    assert "invalid_replies" not in record_to_json(_trial(), "c", 0)


# ── provider error or harness crash ─────────────────────────────────────────


def test_an_api_error_and_a_crash_of_ours_are_two_modes(sdk, tmp_path):
    modes = []
    for i, exc in enumerate((fault_exception("server_error"), fault_exception("timeout"), KeyError("ours"))):
        sdk(exc)
        record = run_experiment(_spec(), out_dir=str(tmp_path / str(i))).records[0]
        assert record.is_error
        modes.append(classify_trial(record))
    assert modes == ["provider_error", "provider_error", "harness_error"]


# ── cassettes ───────────────────────────────────────────────────────────────


def test_a_cassette_keeps_what_the_record_reads_and_an_older_entry_is_unchanged():
    full = message("x", "refusal", thinking=4, category="bio")
    assert anthropic_reply(response_from_dict(response_to_dict(full))) == anthropic_reply(full)
    old = SimpleNamespace(
        content=[], stop_reason="end_turn", model="m", usage=SimpleNamespace(input_tokens=1, output_tokens=1)
    )
    assert set(response_to_dict(old)) == {"content", "usage", "stop_reason", "model"}
    assert anthropic_reply(response_from_dict(response_to_dict(old))) == anthropic_reply(old)


# ── the episode limits ──────────────────────────────────────────────────────


def test_the_rejected_action_limit_is_a_dial_with_the_old_default(sdk):
    sdk(message({"type": "measure", "probe": "nope"}))
    assert _trial(max_turns=20).illegal_actions == 10
    record = _trial(max_turns=20, illegal_action_limit=15)
    assert (record.illegal_actions, record.terminal_reason) == (15, "illegal_limit")
    # A rejected action keeps the id it named, in order.
    assert {(a.kind, a.target, a.accepted) for a in record.action_log} == {("measure", "nope", False)}
    with pytest.raises(ValueError, match="illegal_action_limit"):
        _trial(illegal_action_limit=0)
    assert "illegal_action_limit" in WORLD_INVARIANT_DIALS and "illegal_action_limit" not in guarded_dials()


def test_a_214_turn_relay_episode_with_a_scaled_limit_passes_preflight(tmp_path):
    from pathlib import Path

    from alienbio.suite.expr_experiment import load_experiment
    from alienbio.suite.guards import preflight

    path = Path(__file__).resolve().parents[2] / "catalog" / "examples" / "relay" / "relay.yaml"
    text = path.read_text()
    assert "episode(max_turns=100, sim_steps=50)" in text
    text = text.replace("max_turns=100, sim_steps=50", "max_turns=214, sim_steps=50, illegal_action_limit=21")
    spec = load_experiment(path, text=text, trusted=True)
    assert (spec.fixed_dials["max_turns"], spec.fixed_dials["illegal_action_limit"]) == (214, 21)
    assert preflight(spec, out_dir=str(tmp_path / "run")).refusal is None


def test_the_meter_entry_is_unchanged_without_detail():
    meter = UsageMeter()
    meter.record(model="m", input_tokens=1, output_tokens=1, latency_s=0.0)
    assert set(meter.per_call[0]) == {
        "model", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "latency_s", "attempt"
    }
    assert default_anthropic_llm_fn is not None
