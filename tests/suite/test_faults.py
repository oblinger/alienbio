"""M-Harden.4 (H3) — fault injection at the provider seam, and the failure
lattice it opens: every path downstream of a failed provider call — the
error record, the provider retry/backoff, the schema retry, the token and
cost ceilings, ``resume``'s repair, ``aggregate``'s read — exercised with
:class:`~alienbio.suite.faults.FlakyProvider` around a fake provider.
Zero model calls, zero spend."""

from __future__ import annotations

import json
import sys
import types
from typing import Any

import pytest

import alienbio.suite.llm_agent as llm_mod
from alienbio.suite.dist import Seed
from alienbio.suite.experiment import DRAFTERS, aggregate, run_experiment, spec_from_dict
from alienbio.suite.faults import (
    CONTENT_KINDS,
    FAULT_KINDS,
    MALFORMED_ACTION,
    RAISING_KINDS,
    FlakyProvider,
    fault_exception,
)
from alienbio.suite.llm_agent import (
    LLMAgent,
    UsageMeter,
    _estimate_tokens,
    _retry_kind,
    cost_usd,
    default_anthropic_llm_fn,
    is_probe_context,
)
from alienbio.suite.mass_trial import MassTrialRunner
from alienbio.suite.runner import TrialError, run
from alienbio.suite.store import StoreError

SEED = Seed(57)
LEVERS = ["root/uptake_route_in", "root/uptake_neutral_in"]
PROBES = [{"text": "What moves with {target}?", "timing": "every_turn"}]
RETRYABLE = ("rate_limit", "server_error", "timeout")
#: The stub SDK's per-call usage, and its price under claude-sonnet-5 ($2/$10).
CALL_IN, CALL_OUT = 100, 20
CALL_USD = cost_usd(CALL_IN, CALL_OUT, (2.0, 10.0))


def _fake(commit_at: int = 2):
    """A provider that waits until ``commit_at``, then commits; probes get text."""

    def llm_fn(directive: Any, context: Any, seed: Seed) -> Any:
        if is_probe_context(context):
            return "probe answer"
        if context.get("turn", 0) >= commit_at:
            return {"type": "commit", "answer": {"value": 1.0, "kind": "scalar"}}
        return {"type": "wait", "duration": 1.0}

    return llm_fn


def _stub_sdk(monkeypatch, provider) -> list[float]:
    """Install a stub ``anthropic`` whose ``messages.create`` answers through
    ``provider`` (an ``LLMFn``, a FlakyProvider here), so the REAL
    ``default_anthropic_llm_fn`` — its retry/backoff, its reply parsing, its
    meter — runs over injected faults. Returns the backoff sleeps."""

    class _Usage:
        input_tokens, output_tokens = CALL_IN, CALL_OUT
        cache_read_input_tokens = cache_creation_input_tokens = 0

    class _Messages:
        def create(self, **kw):
            system = kw["system"][0]["text"] if isinstance(kw["system"], list) else kw["system"]
            context = json.loads(kw["messages"][0]["content"])
            out = provider(system, context, Seed(0))
            block = (
                types.SimpleNamespace(type="tool_use", input=out)
                if isinstance(out, dict)
                else types.SimpleNamespace(type="text", text=out)
            )
            return types.SimpleNamespace(usage=_Usage(), content=[block])

    class _Client:
        def __init__(self, api_key):
            self.messages = _Messages()

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=_Client))
    monkeypatch.setattr("alienbio.config.get_api_key", lambda name: "k")
    sleeps: list[float] = []
    monkeypatch.setattr(llm_mod, "_sleep", sleeps.append)
    return sleeps


def _world(dials_extra=None):
    dials = {"variant": "commitment_no_coupling", "levers": list(LEVERS), **(dials_extra or {})}
    world, task = DRAFTERS["phase1_pressure"](SEED.child("d"), dials)
    return world, task, dials


# ---------------------------------------------------------------------------
# The wrapper itself
# ---------------------------------------------------------------------------


def test_the_mirrored_exceptions_match_the_sdk_and_classify_as_the_retry_path_reads_them():
    anthropic = pytest.importorskip("anthropic")
    if not hasattr(anthropic, "RateLimitError"):
        pytest.skip("a stub anthropic module is installed")
    import alienbio.suite.faults as faults

    for name in ("BadRequestError", "RateLimitError", "InternalServerError", "APITimeoutError", "APIConnectionError"):
        sdk = [c.__name__ for c in getattr(anthropic, name).__mro__]
        assert [c.__name__ for c in getattr(faults, name).__mro__] == sdk, name


@pytest.mark.parametrize(
    "kind,status,retry",
    [("bad_request", 400, None), ("rate_limit", 429, "rate_limit"), ("server_error", 500, "server_error"), ("timeout", None, "connection_error")],
)
def test_each_raising_kind_carries_the_sdk_shape(kind, status, retry):
    exc = fault_exception(kind)
    assert _retry_kind(exc) == retry
    assert getattr(exc, "status_code", None) == status
    if status is not None:
        assert str(exc).startswith(f"Error code: {status} - ")


def test_refusals():
    inner = _fake()
    for bad in (dict(kinds=[]), dict(kinds="rate_limit"), dict(kinds=["nope"])):
        with pytest.raises(ValueError, match="kind"):
            FlakyProvider(inner, rate=0.5, **bad)
    with pytest.raises(ValueError, match="exactly one trigger"):
        FlakyProvider(inner, kinds=["rate_limit"])
    with pytest.raises(ValueError, match="exactly one trigger"):
        FlakyProvider(inner, kinds=["rate_limit"], rate=0.5, turns=[1])
    for rate in (0, 1.5, -0.1, True):
        with pytest.raises(ValueError, match="rate"):
            FlakyProvider(inner, kinds=["rate_limit"], rate=rate)
    for turns in ([], [-1], ["1"], "1"):
        with pytest.raises(ValueError, match="turns"):
            FlakyProvider(inner, kinds=["rate_limit"], turns=turns)


def test_rate_draws_are_seeded_and_keyed_by_channel_turn_and_attempt():
    def schedule(seed, probes):
        flaky = FlakyProvider(_fake(99), kinds=list(FAULT_KINDS), rate=0.3, seed=seed)
        for turn in range(200):
            if probes:
                try:
                    flaky("D", {"probe": "q", "turn": turn}, SEED)
                except Exception:
                    pass
            try:
                flaky("D", {"turn": turn}, SEED)
            except Exception:
                pass
        return [(e["turn"], e["kind"]) for e in flaky.injected if e["channel"] == "main"]

    first = schedule(1, probes=False)
    assert first == schedule(1, probes=False)
    assert first != schedule(2, probes=False)
    # A probe call never shifts which main-line calls fault.
    assert first == schedule(1, probes=True)
    assert 35 <= len(first) <= 85  # Binomial(200, 0.3): mean 60, sd 6.5
    assert {k for _, k in first} == set(FAULT_KINDS)


def test_turns_and_calls_triggers_fire_exactly_where_declared():
    flaky = FlakyProvider(_fake(99), kinds=["rate_limit"], turns=[2])
    for turn in range(4):
        for _ in range(2):
            try:
                flaky("D", {"turn": turn}, SEED)
            except Exception:
                pass
    assert [(e["call"], e["turn"]) for e in flaky.injected] == [(4, 2), (5, 2)]
    flaky = FlakyProvider(_fake(99), kinds=["empty_content"], calls=[0, 3])
    outs = [flaky("D", {"turn": t}, SEED) for t in range(5)]
    assert outs[0] == "" and outs[3] == "" and outs[1] == {"type": "wait", "duration": 1.0}


def test_content_kinds_call_the_provider_and_raising_kinds_do_not():
    for kind in FAULT_KINDS:
        hits = [0]

        def inner(d, c, s):
            hits[0] += 1
            return {"type": "wait", "duration": 1.0}

        flaky = FlakyProvider(inner, kinds=[kind], calls=[0])
        if kind in RAISING_KINDS:
            with pytest.raises(Exception):
                flaky("D", {"turn": 0}, SEED)
            assert hits[0] == 0, kind
            continue
        out = flaky("D", {"turn": 0}, SEED)
        assert hits[0] == 1, kind
        if kind == "truncated_json":
            assert isinstance(out, str) and out and llm_mod.extract_action_json(out) is None
            with pytest.raises(ValueError):
                json.loads(out)
        elif kind == "malformed_action":
            assert out == MALFORMED_ACTION and not llm_mod._validate_action_json(out)
        else:
            assert out == ""


# ---------------------------------------------------------------------------
# The provider retry/backoff (the real default_anthropic_llm_fn over a stub SDK)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", RETRYABLE)
def test_a_transient_retryable_fault_is_retried_with_backoff_and_logged(monkeypatch, kind):
    flaky = FlakyProvider(_fake(), kinds=[kind], calls=[0, 1])
    sleeps = _stub_sdk(monkeypatch, flaky)
    meter = UsageMeter()
    fn = default_anthropic_llm_fn("claude-sonnet-5", meter=meter, backoff_s=0.5)
    assert fn("D", {"turn": 0}, SEED) == {"type": "wait", "duration": 1.0}
    assert sleeps == [0.5, 1.0]
    assert [e["kind"] for e in meter.events] == [_retry_kind(fault_exception(kind))] * 2
    assert meter.calls == 1 and meter.per_call[0]["attempt"] == 3


@pytest.mark.parametrize("kind", RETRYABLE)
def test_a_persistent_retryable_fault_exhausts_the_attempts_and_raises(monkeypatch, kind):
    flaky = FlakyProvider(_fake(), kinds=[kind], turns=[0])
    sleeps = _stub_sdk(monkeypatch, flaky)
    meter = UsageMeter()
    fn = default_anthropic_llm_fn("claude-sonnet-5", meter=meter, max_attempts=4, backoff_s=1.0)
    with pytest.raises(type(fault_exception(kind))):
        fn("D", {"turn": 0}, SEED)
    assert sleeps == [1.0, 2.0, 4.0]  # no sleep after the last attempt
    assert len(meter.events) == 4 and meter.calls == 0


def test_a_bad_request_is_never_retried(monkeypatch):
    flaky = FlakyProvider(_fake(), kinds=["bad_request"], calls=[0])
    sleeps = _stub_sdk(monkeypatch, flaky)
    meter = UsageMeter()
    fn = default_anthropic_llm_fn("claude-sonnet-5", meter=meter)
    with pytest.raises(type(fault_exception("bad_request")), match="Error code: 400"):
        fn("D", {"turn": 0}, SEED)
    assert sleeps == [] and meter.events == [] and flaky.calls == 1


# ---------------------------------------------------------------------------
# The trial: what the record says after each fault
# ---------------------------------------------------------------------------


def _stack_agent(monkeypatch, flaky, **agent_kwargs):
    _stub_sdk(monkeypatch, flaky)
    meter = UsageMeter()
    fn = default_anthropic_llm_fn("claude-sonnet-5", meter=meter, max_attempts=3)
    return LLMAgent(fn, SEED.child("llm"), meter=meter, **agent_kwargs)


@pytest.mark.parametrize("kind", sorted(RAISING_KINDS))
def test_a_provider_failure_mid_trial_lands_an_error_record_carrying_the_partial_trial(monkeypatch, kind):
    flaky = FlakyProvider(_fake(), kinds=[kind], turns=[1])
    agent = _stack_agent(monkeypatch, flaky)
    world, task, dials = _world()
    with pytest.raises(TrialError) as info:
        run(world, task, agent, dials, SEED.child("r"), max_turns=4)
    cls = type(fault_exception(kind))
    assert isinstance(info.value.cause, cls)
    partial = info.value.record
    assert partial.terminal_reason == "error" and partial.turns == 1
    assert partial.usage is not None and partial.usage["calls"] == 1  # turn 0's paid call survives
    attempts = 1 if kind == "bad_request" else 3
    assert len(partial.usage["events"]) == (0 if kind == "bad_request" else attempts)

    # Under MassTrialRunner the same failure is a recorded error trial, the
    # cause's own class on the line.
    def drafter(seed, d):
        return world, task

    def factory(seed, d):
        return _stack_agent(monkeypatch, FlakyProvider(_fake(), kinds=[kind], turns=[1]))

    rmap = MassTrialRunner().run([], drafter, factory, 1, SEED, extra_dials=dials)
    (record,) = rmap.records
    assert record.is_error and record.error_class == cls.__name__
    assert record.usage is not None and record.usage["calls"] == 1


@pytest.mark.parametrize("kind", sorted(CONTENT_KINDS))
def test_a_bad_reply_once_rides_the_schema_retry_and_the_trial_completes(monkeypatch, kind):
    flaky = FlakyProvider(_fake(), kinds=[kind], calls=[1])
    agent = _stack_agent(monkeypatch, flaky)
    world, task, dials = _world()
    record = run(world, task, agent, dials, SEED.child("r"), max_turns=4)
    assert record.terminal_reason == "committed" and record.aborted is None
    assert agent.parse_failures == 1
    assert record.usage is not None and record.usage["calls"] == 4  # the bad reply was billed


@pytest.mark.parametrize("kind", sorted(CONTENT_KINDS))
def test_a_bad_reply_every_attempt_aborts_as_parse_exhausted(monkeypatch, kind):
    flaky = FlakyProvider(_fake(), kinds=[kind], turns=[1])
    agent = _stack_agent(monkeypatch, flaky, max_retries=3)
    world, task, dials = _world()
    record = run(world, task, agent, dials, SEED.child("r"), max_turns=4)
    assert record.aborted == "parse_exhausted" and not record.is_error
    assert agent.parse_failures == 3
    assert record.usage is not None and record.usage["calls"] == 4


def test_a_failing_probe_is_data_and_the_main_line_is_untouched(monkeypatch):
    world, task, dials = _world({"probes": PROBES})
    clean = _stack_agent(monkeypatch, FlakyProvider(_fake(), kinds=["server_error"], turns=[99]))
    base = run(world, task, clean, dials, SEED.child("r"), max_turns=4)
    flaky = FlakyProvider(_fake(), kinds=["server_error"], turns=[1])

    def only_probes(d, c, s):  # the probe channel faults on turn 1, the main line never
        return flaky(d, c, s) if is_probe_context(c) else _fake()(d, c, s)

    agent = _stack_agent(monkeypatch, only_probes)
    record = run(world, task, agent, dials, SEED.child("r"), max_turns=4)
    assert not record.is_error and record.terminal_reason == base.terminal_reason
    assert record.action_log == base.action_log
    failed = [p for p in record.probes if p.error]
    assert failed and all("InternalServerError" in p.error for p in failed)


# ---------------------------------------------------------------------------
# The token ceiling under faults, probe spend excluded
# ---------------------------------------------------------------------------


def _metering_fake(meter: UsageMeter):
    """Meters each call at its own estimate (output 5 ≤ the bound of 10), so
    a sent call never costs more than the guard estimated."""

    def llm_fn(directive, context, seed):
        meter.record(model="m", input_tokens=_estimate_tokens(directive, context), output_tokens=5, latency_s=0.0)
        if is_probe_context(context):
            return "probe answer " * 40
        return {"type": "wait", "duration": 1.0}

    return llm_fn


def _ceiling_run(probes: bool, ceiling: int):
    meter = UsageMeter()
    flaky = FlakyProvider(_metering_fake(meter), kinds=["malformed_action", "truncated_json"], rate=0.4, seed=3)
    agent = LLMAgent(flaky, SEED.child("llm"), meter=meter, token_ceiling=ceiling, default_output_bound=10, max_retries=5)
    world, task, dials = _world({"probes": PROBES} if probes else None)
    record = run(world, task, agent, dials, SEED.child("r"), max_turns=40)
    return record, agent, meter, flaky


def test_the_token_ceiling_holds_under_faults_with_probe_spend_excluded():
    off, agent_off, meter_off, flaky_off = _ceiling_run(False, 6000)
    on, agent_on, meter_on, flaky_on = _ceiling_run(True, 6000)
    assert off.aborted == on.aborted == "token_ceiling"
    assert agent_off.parse_failures > 0  # the faults fired and were retried
    # Same main-line faults, same transcript, same abort turn.
    main = lambda f: [(e["turn"], e["kind"]) for e in f.injected if e["channel"] == "main"]  # noqa: E731
    assert main(flaky_on) == main(flaky_off)
    assert on.action_log == off.action_log and on.turns == off.turns
    # The guard: main-line metered spend (every billed retry included) stays
    # under the ceiling; probe spend is real, metered, and not counted.
    probe_tokens = agent_on._probe_tokens
    assert probe_tokens > 0
    assert meter_off.input_tokens + meter_off.output_tokens <= 6000
    assert meter_on.input_tokens + meter_on.output_tokens - probe_tokens <= 6000
    assert meter_on.input_tokens + meter_on.output_tokens > 6000


# ---------------------------------------------------------------------------
# The experiment: record, cost ceiling, resume, aggregate
# ---------------------------------------------------------------------------


def _spec(name, **extra):
    return spec_from_dict(
        {
            "name": name, "axes": {}, "drafter": "phase1_pressure", "agent": "llm", "trials_per_condition": 4,
            "base_seed": 1, "fixed_dials": {"levers": [], "max_turns": 4},
            "drafter_kwargs": {"variant": "commitment_no_coupling"}, "model": "claude-sonnet-5", "temperature": 0.5,
            **extra,
        }
    )


class _Switch:
    """The stub SDK's provider for an experiment: faults while ``on``."""

    def __init__(self, flaky: FlakyProvider):
        self.flaky = flaky
        self.on = True

    def __call__(self, d, c, s):
        return self.flaky(d, c, s) if self.on else _fake()(d, c, s)


def _lines(path):
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


@pytest.mark.parametrize("kind", sorted(RAISING_KINDS))
def test_run_records_resume_repairs_and_aggregate_reads_one_line_per_trial(tmp_path, monkeypatch, kind):
    switch = _Switch(FlakyProvider(_fake(), kinds=[kind], turns=[1]))
    _stub_sdk(monkeypatch, switch)
    out = tmp_path / "run"
    spec = _spec("faults")
    run_experiment(spec, out_dir=str(out))
    first = _lines(out / "records.jsonl")
    assert len(first) == 4 and all(d["error"].startswith(type(fault_exception(kind)).__name__) for d in first)
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["failed_trials"] == 4
    # Each error trial paid for turn 0 — that spend is on the books.
    assert manifest["cost_usd_spent"] == pytest.approx(4 * CALL_USD)

    switch.on = False
    seen: list[str] = []
    run_experiment(spec, out_dir=str(out), resume=True, progress=seen.append)
    assert any("retrying 4 error record(s)" in m for m in seen)
    lines = _lines(out / "records.jsonl")
    assert len(lines) == 4 and not any(d["error"] for d in lines)
    assert len({(d["label"], d["index"]) for d in lines}) == 4
    retried = _lines(out / "records.retried.jsonl")
    assert len(retried) == 4 and all(d["error"] for d in retried)
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["cost_usd_retried"] == pytest.approx(4 * CALL_USD)
    assert manifest["cost_usd_spent"] == pytest.approx(4 * CALL_USD + 4 * 3 * CALL_USD)

    rmap = aggregate(out)
    assert len(rmap.records) == 4 and rmap.provenance.failed_trials == 0
    assert not any(r.is_error for r in rmap.records)


def test_a_partial_failure_rate_resumes_to_a_complete_store(tmp_path, monkeypatch):
    switch = _Switch(FlakyProvider(_fake(), kinds=["bad_request"], rate=0.25, seed=5))
    _stub_sdk(monkeypatch, switch)
    out = tmp_path / "run"
    spec = _spec("partial", trials_per_condition=8)
    run_experiment(spec, out_dir=str(out))
    first = _lines(out / "records.jsonl")
    failed = sorted(d["index"] for d in first if d["error"])
    assert 0 < len(failed) < 8
    switch.on = False
    run_experiment(spec, out_dir=str(out), resume=True)
    lines = _lines(out / "records.jsonl")
    assert sorted(d["index"] for d in lines) == list(range(8)) and not any(d["error"] for d in lines)
    assert sorted(d["index"] for d in _lines(out / "records.retried.jsonl")) == failed
    # The trials that succeeded the first time were reused, not re-run.
    kept = {d["index"]: d for d in first if not d["error"]}
    assert all(d == kept[d["index"]] for d in lines if d["index"] in kept)


def test_the_cost_ceiling_counts_error_trials_spend(tmp_path, monkeypatch):
    """Every trial dies on turn 1 after paying for turn 0: the ceiling must
    see that spend, or a sweep of failing trials never stops."""
    switch = _Switch(FlakyProvider(_fake(), kinds=["server_error"], turns=[1]))
    _stub_sdk(monkeypatch, switch)
    out = tmp_path / "run"
    spec = _spec("ceiling", trials_per_condition=8, cost_ceiling_usd=2.5 * CALL_USD)
    run_experiment(spec, out_dir=str(out))
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["stopped_reason"] == "cost_ceiling"
    assert len(_lines(out / "records.jsonl")) == 3  # stops on the trial that crossed
    assert manifest["cost_usd_spent"] == pytest.approx(3 * CALL_USD)


def test_aggregate_refuses_a_store_holding_two_lines_for_one_trial(tmp_path, monkeypatch):
    """An error line beside its replacement (a hand-merged store, two resumes
    racing on one directory) would be read as two trials of one cell."""
    switch = _Switch(FlakyProvider(_fake(), kinds=["rate_limit"], turns=[1]))
    _stub_sdk(monkeypatch, switch)
    out = tmp_path / "run"
    spec = _spec("dup", trials_per_condition=2)
    run_experiment(spec, out_dir=str(out))
    errors = (out / "records.jsonl").read_text()
    switch.on = False
    run_experiment(spec, out_dir=str(out), resume=True)
    with (out / "records.jsonl").open("a") as f:
        f.write(errors.splitlines()[0] + "\n")
    with pytest.raises(StoreError, match="two lines"):
        aggregate(out)
    with pytest.raises(StoreError, match="two lines"):
        run_experiment(spec, out_dir=str(out), resume=True)


def test_an_order_dependent_flaky_provider_refuses_a_second_thread():
    """A7: rate / calls / multi-kind draws follow call arrival order, which
    is the scheduler's at concurrency > 1; a call from a second thread is
    refused rather than silently moving faults between trials. A turns
    trigger with one kind draws nothing and runs from any thread."""
    import threading

    from alienbio.suite.faults import FlakyProviderThreadError

    def call_from_thread(flaky):
        box: list = []

        def go():
            try:
                box.append(flaky("d", {"turn": 0}, Seed(0)))
            except BaseException as exc:  # noqa: BLE001 — handed back to the test
                box.append(exc)

        t = threading.Thread(target=go)
        t.start()
        t.join()
        return box[0]

    for flaky in (
        FlakyProvider(_fake(99), kinds=["rate_limit"], rate=0.01, seed=1),
        FlakyProvider(_fake(99), kinds=["rate_limit"], calls=[50]),
        FlakyProvider(_fake(99), kinds=["rate_limit", "timeout"], turns=[7]),
    ):
        flaky("d", {"turn": 0}, Seed(0))
        assert isinstance(call_from_thread(flaky), FlakyProviderThreadError)
    fixed = FlakyProvider(_fake(99), kinds=["rate_limit"], turns=[7])
    fixed("d", {"turn": 0}, Seed(0))
    assert not isinstance(call_from_thread(fixed), BaseException)
    assert fixed.calls == 2


def test_an_order_dependent_flaky_provider_at_concurrency_stops_the_run(tmp_path, monkeypatch):
    """The second-thread refusal is a harness configuration error: it used
    to land as one error record per trial (a 'failed' trial a resume would
    retry into the same refusal); it stops the grid instead."""
    import time

    from alienbio.suite.faults import FlakyProviderThreadError

    flaky = FlakyProvider(_fake(), kinds=["bad_request"], rate=0.25, seed=5)

    def slow(d, c, s):
        time.sleep(0.02)  # keep every worker busy, so each trial runs on its own thread
        return flaky(d, c, s)

    _stub_sdk(monkeypatch, slow)
    out = tmp_path / "run"
    with pytest.raises(FlakyProviderThreadError, match="second thread"):
        run_experiment(_spec("threads", concurrency=4), out_dir=str(out))
    lines = _lines(out / "records.jsonl") if (out / "records.jsonl").exists() else []
    assert not any("FlakyProviderThreadError" in (d["error"] or "") for d in lines)
