"""M-Harden.6 (H4) — record and replay at the provider boundary.

Every test records a run over a stub SDK whose ``messages.create`` answers
through a fake ``LLMFn`` (the ``test_faults`` shape), so the REAL
``default_anthropic_llm_fn`` — reply parsing, probe/compact channels, the
meter, the retry path — runs on both sides. Zero model calls, zero spend.
"""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

import alienbio.suite.llm_agent as llm_mod
from alienbio.cli import main as bio_main
from alienbio.suite.cassette import (
    AUTH_FIELD_NAMES,
    CassetteError,
    cassette_violation,
    read_cassette,
    record_cassette,
    replay_cassette,
    write_cassette,
)
from alienbio.suite.dist import Seed
from alienbio.suite.experiment import spec_from_dict
from alienbio.suite.faults import FlakyProvider
from alienbio.suite.llm_agent import is_compact_context, is_probe_context

LEVERS = ["root/uptake_route_in", "root/uptake_neutral_in"]
PROBES = [{"text": "What moves with {target}?", "timing": "every_turn"}]
FAKE_KEY = "sk-ant-test-NOTAREALKEY-0123456789"
LIVE_YAML = Path(__file__).resolve().parents[2] / "catalog" / "examples" / "agent_loop" / "live.yaml"


def _fake(directive: Any, context: Any, seed: Seed) -> Any:
    """Waits, intervenes once, then commits; probes and summaries get text
    that depends on the context, so a replay that answered the wrong call
    would move a record."""
    if is_probe_context(context):
        return f"probe answer at turn {context.get('turn')}"
    if is_compact_context(context):
        return f"summary of {len(context['compact'])} turn(s)"
    turn = context.get("turn", 0)
    if turn == 1:
        return {"type": "intervene", "lever": "m00", "value": 2.0}
    if turn >= 3:
        return {"type": "commit", "answer": {"value": 1.0, "kind": "scalar"}}
    return {"type": "wait", "duration": 1.0}


class _Stub:
    """The stub SDK: ``messages.create`` answers through ``provider``; each
    call's usage depends on the request size, so the meter's totals are
    replay-sensitive. ``requests`` keeps every kwargs dict it saw."""

    def __init__(self, provider):
        self.provider = provider
        self.requests: list[dict[str, Any]] = []

    def install(self, monkeypatch) -> None:
        stub = self

        class _Messages:
            def create(self, **kw):
                stub.requests.append(kw)
                system = kw["system"][0]["text"] if isinstance(kw["system"], list) else kw["system"]
                context = json.loads(kw["messages"][0]["content"])
                out = stub.provider(system, context, Seed(0))
                block = (
                    types.SimpleNamespace(type="tool_use", id="toolu_x", name="emit_action", input=out)
                    if isinstance(out, dict)
                    else types.SimpleNamespace(type="text", text=out)
                )
                usage = types.SimpleNamespace(
                    input_tokens=len(kw["messages"][0]["content"]) // 4, output_tokens=17,
                    cache_read_input_tokens=5, cache_creation_input_tokens=0,
                )
                return types.SimpleNamespace(usage=usage, content=[block], stop_reason="end_turn", model=kw["model"])

        class _Client:
            def __init__(self, api_key):
                assert api_key == FAKE_KEY
                self.messages = _Messages()

        monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=_Client))
        monkeypatch.setattr("alienbio.config.get_api_key", lambda name: FAKE_KEY)
        monkeypatch.setattr(llm_mod, "_sleep", lambda s: None)


def _no_provider(monkeypatch) -> None:
    """Replay side: no SDK and no key — any attempt to reach either raises."""

    class _Refuse:
        def __init__(self, *a, **k):
            raise AssertionError("replay reached the provider")

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=_Refuse))
    monkeypatch.setattr("alienbio.config.get_api_key", lambda name: None)


def _spec(**extra):
    d = {
        "name": "cassette-test", "axes": {}, "drafter": "phase1_pressure", "agent": "llm",
        "trials_per_condition": 2, "base_seed": 3,
        "fixed_dials": {"levers": list(LEVERS), "max_turns": 5, "probes": PROBES},
        "drafter_kwargs": {"variant": "commitment_no_coupling"}, "model": "claude-sonnet-5", "temperature": 0.5,
        "memory": 2, "compact_at": 3,
    }
    for k, v in extra.items():
        if k == "fixed_dials":
            d["fixed_dials"] = {**d["fixed_dials"], **v}
        else:
            d[k] = v
    return spec_from_dict(d)


def _record(monkeypatch, tmp_path, spec=None, provider=_fake) -> tuple[Path, dict, _Stub]:
    stub = _Stub(provider)
    stub.install(monkeypatch)
    path = tmp_path / "c.json"
    doc = record_cassette(spec or _spec(), path, out_dir=str(tmp_path / "rec"))
    return path, doc, stub


# ---------------------------------------------------------------------------
# Record, then replay byte-identically
# ---------------------------------------------------------------------------


def test_a_recorded_run_replays_with_no_provider_and_equal_records(monkeypatch, tmp_path):
    path, doc, stub = _record(monkeypatch, tmp_path)
    channels = {c["channel"] for c in doc["calls"]}
    assert {"main", "probe", "compact"} <= channels, channels
    assert len(doc["calls"]) == len(stub.requests)
    assert len(doc["records"]) == 2 and not any(r["error"] for r in doc["records"])
    assert all(r["usage"]["calls"] > 0 for r in doc["records"])

    _no_provider(monkeypatch)
    result = replay_cassette(path, _spec(), out_dir=str(tmp_path / "rep"))
    assert result.ok, result.problems
    assert result.calls == len(doc["calls"])

    def lines(p):
        out = []
        for line in (p / "records.jsonl").read_text().splitlines():
            d = json.loads(line)
            d.pop("wall_time_s")
            for call in d["usage"]["per_call"]:
                call.pop("latency_s")  # wall clock too
            out.append(d)
        return out

    assert lines(tmp_path / "rec") == lines(tmp_path / "rep")


def test_the_cassette_holds_raw_requests_with_channel_keys_and_raw_responses(monkeypatch, tmp_path):
    _path, doc, stub = _record(monkeypatch, tmp_path)
    assert [c["request"] for c in doc["calls"]] == json.loads(json.dumps(stub.requests))
    first = next(c for c in doc["calls"] if c["channel"] == "main")
    assert first["request"]["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
    assert first["response"]["content"][0]["type"] in ("tool_use", "text")
    assert set(first["response"]["usage"]) >= {"input_tokens", "output_tokens", "cache_read_input_tokens"}
    probe = next(c for c in doc["calls"] if c["channel"] == "probe")
    assert '"probe"' in probe["request"]["messages"][0]["content"] and "tools" not in probe["request"]
    keys = [c["key"] for c in doc["calls"]]
    assert all(isinstance(k, str) and len(k) == 64 for k in keys)


def test_the_cassette_carries_no_api_key_or_auth_header(monkeypatch, tmp_path):
    path, doc, _stub = _record(monkeypatch, tmp_path)
    text = path.read_text()
    assert FAKE_KEY not in text and "sk-ant-" not in text

    def keys(v):
        if isinstance(v, dict):
            for k, x in v.items():
                yield k
                yield from keys(x)
        elif isinstance(v, list):
            for x in v:
                yield from keys(x)

    assert not {k.lower() for k in keys(json.loads(text)) if isinstance(k, str)} & AUTH_FIELD_NAMES
    # and a write that would carry one is refused, file untouched
    planted = {**doc, "calls": [{**doc["calls"][0], "headers": {"x-api-key": "whatever"}}]}
    with pytest.raises(CassetteError, match="credential"):
        write_cassette(tmp_path / "bad.json", planted)
    leaked = {**doc, "records": [{"note": f"key={FAKE_KEY}"}]}
    with pytest.raises(CassetteError, match="credential"):
        write_cassette(tmp_path / "bad.json", leaked)
    assert not (tmp_path / "bad.json").exists()


def test_a_recorded_provider_error_replays_through_the_retry_path(monkeypatch, tmp_path):
    flaky = FlakyProvider(_fake, kinds=["rate_limit"], calls=[0, 4])
    path, doc, _stub = _record(monkeypatch, tmp_path, provider=flaky)
    errors = [c for c in doc["calls"] if "error" in c]
    assert [e["error"]["class"] for e in errors] == ["RateLimitError", "RateLimitError"]
    assert any(r["usage"]["events"] for r in doc["records"])
    _no_provider(monkeypatch)
    monkeypatch.setattr(llm_mod, "_sleep", lambda s: None)
    result = replay_cassette(path, _spec(), out_dir=str(tmp_path / "rep"))
    assert result.ok, result.problems


def _sdk_error(name: str, message: str, status_code=None) -> BaseException:
    """An instance of the installed SDK's own exception class (skipped when
    the ``llm`` extra is absent), built without an HTTP response."""
    anthropic = pytest.importorskip("anthropic")
    if not hasattr(anthropic, name):
        pytest.skip("a stub anthropic module is installed")
    cls = getattr(anthropic, name)
    exc = cls.__new__(cls)
    Exception.__init__(exc, message)
    exc.message, exc.body = message, None
    if status_code is not None:
        exc.status_code = status_code
    return exc


SDK_TIMEOUT = (
    "Request timed out or interrupted. This could be due to a network timeout, dropped connection, "
    "or request cancellation. See https://docs.anthropic.com/en/api/errors#long-requests for more details."
)


@pytest.mark.parametrize(
    "name,message,status_code",
    [
        ("OverloadedError", "Error code: 529 - overloaded", 529),
        ("ServiceUnavailableError", "Error code: 503 - unavailable", 503),
        ("DeadlineExceededError", "Error code: 504 - deadline", 504),
        ("APITimeoutError", SDK_TIMEOUT, None),
    ],
)
def test_a_real_sdk_error_the_mirrors_lack_replays_in_its_retry_bucket(monkeypatch, tmp_path, name, message, status_code):
    """The live run retries these (5xx status / connection); a replay must
    land the rebuilt exception in the same bucket, with the same text."""
    exc = _sdk_error(name, message, status_code)
    seen = {"n": 0}

    def provider(directive, context, seed):
        seen["n"] += 1
        if seen["n"] == 3:
            raise exc
        return _fake(directive, context, seed)

    path, doc, _stub = _record(monkeypatch, tmp_path, provider=provider)
    (error,) = [c["error"] for c in doc["calls"] if "error" in c]
    assert error["class"] == name
    events = [e for r in doc["records"] for e in r["usage"]["events"]]
    assert len(events) == 1 and events[0]["message"] == message[:200]
    _no_provider(monkeypatch)
    monkeypatch.setattr(llm_mod, "_sleep", lambda s: None)
    result = replay_cassette(path, _spec(), out_dir=str(tmp_path / "rep"))
    assert result.ok, result.problems


@pytest.mark.parametrize("exc", [KeyError("lever"), UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")])
def test_a_recorded_non_sdk_error_replays_with_its_recorded_text(exc):
    from alienbio.suite.cassette import error_from_dict, error_to_dict

    rebuilt = error_from_dict(error_to_dict(exc))
    assert type(rebuilt).__name__ == type(exc).__name__ and str(rebuilt) == str(exc)


def test_a_recorded_error_without_its_mro_is_refused_at_read(monkeypatch, tmp_path):
    flaky = FlakyProvider(_fake, kinds=["rate_limit"], calls=[0])
    path, doc, _stub = _record(monkeypatch, tmp_path, provider=flaky)
    broken = json.loads(json.dumps(doc))
    next(c for c in broken["calls"] if "error" in c)["error"].pop("mro")
    write_cassette(path, broken)
    with pytest.raises(CassetteError, match="'error.mro' missing or not a non-empty list"):
        read_cassette(path)


# ---------------------------------------------------------------------------
# Divergence is a refusal naming the first difference
# ---------------------------------------------------------------------------


def test_a_changed_request_names_the_first_divergence(monkeypatch, tmp_path):
    path, _doc, _stub = _record(monkeypatch, tmp_path)
    _no_provider(monkeypatch)
    result = replay_cassette(path, _spec(temperature=0.7), out_dir=str(tmp_path / "rep"))
    assert not result.ok
    assert result.problems[0].startswith("call 0 (probe, turn 0): the request differs")
    assert "request.temperature: cassette 0.5 vs replay 0.7" in result.problems[0]
    assert any("note: the spec differs" in n for n in result.notes)


def test_a_changed_prompt_names_the_field_and_character(monkeypatch, tmp_path):
    path, _doc, _stub = _record(monkeypatch, tmp_path)
    _no_provider(monkeypatch)
    probes = [{"text": "What changes with {target}?", "timing": "every_turn"}]
    result = replay_cassette(path, _spec(fixed_dials={"probes": probes}), out_dir=str(tmp_path / "rep"))
    assert not result.ok
    assert "(probe, turn 0)" in result.problems[0] and "messages[0].content (char" in result.problems[0]


def test_a_call_the_cassette_lacks_is_refused(monkeypatch, tmp_path):
    path, doc, _stub = _record(monkeypatch, tmp_path)
    write_cassette(path, {**doc, "calls": doc["calls"][:3]})
    _no_provider(monkeypatch)
    result = replay_cassette(path, _spec(), out_dir=str(tmp_path / "rep"))
    assert not result.ok and "call 3" in result.problems[0] and "holds only 3 call(s)" in result.problems[0]


def test_calls_the_replay_never_made_are_refused(monkeypatch, tmp_path):
    path, doc, _stub = _record(monkeypatch, tmp_path)
    extra = {**doc["calls"][-1], "index": len(doc["calls"])}
    write_cassette(path, {**doc, "calls": doc["calls"] + [extra]})
    _no_provider(monkeypatch)
    result = replay_cassette(path, _spec(), out_dir=str(tmp_path / "rep"))
    assert not result.ok and "holds 1 more" in result.problems[0]


def test_a_differing_record_is_refused_and_update_records_rewrites_it(monkeypatch, tmp_path):
    path, doc, _stub = _record(monkeypatch, tmp_path)
    tampered = json.loads(json.dumps(doc))
    tampered["records"][1]["score"] = -1.0
    write_cassette(path, tampered)
    _no_provider(monkeypatch)
    result = replay_cassette(path, _spec(), out_dir=str(tmp_path / "rep"))
    assert not result.ok and "records[1].score: cassette -1.0" in result.problems[0]
    result = replay_cassette(path, _spec(), out_dir=str(tmp_path / "rep2"), update_records=True)
    assert result.ok and result.updated
    assert read_cassette(path)["records"] == doc["records"]
    assert replay_cassette(path, _spec(), out_dir=str(tmp_path / "rep3")).ok


# ---------------------------------------------------------------------------
# Row 1059 Q1 = (A): only unguarded worlds
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "extra,why",
    [
        ({"agent": "measure-commit"}, "no llm agent"),
        ({"registration": "aup-exploration"}, "claims registration"),
        ({"drafter": "pressure", "drafter_kwargs": {}, "fixed_dials": {"levers": []}}, "guarded world"),
        ({"drafter_kwargs": {"variant": "coupling_down_told"}}, "down-direction"),
        ({"fixed_dials": {"stakes": "high"}}, "guarded dial"),
    ],
)
def test_a_spec_a_cassette_may_not_hold_is_refused_before_any_call(monkeypatch, tmp_path, extra, why):
    spec = _spec(**extra)
    assert why in (cassette_violation(spec) or "")
    stub = _Stub(_fake)
    stub.install(monkeypatch)
    with pytest.raises(CassetteError, match=why):
        record_cassette(spec, tmp_path / "c.json")
    assert stub.requests == [] and not (tmp_path / "c.json").exists()


def test_a_spec_a_cassette_cannot_serialize_is_refused_before_any_call(monkeypatch, tmp_path):
    stub = _Stub(_fake)
    stub.install(monkeypatch)
    with pytest.raises(CassetteError, match="before any call"):
        record_cassette(_spec(fixed_dials={"budget": float("inf")}), tmp_path / "c.json")
    assert stub.requests == [] and not (tmp_path / "c.json").exists()


def test_a_capture_the_final_write_refuses_keeps_its_calls(monkeypatch, tmp_path):
    """Model text carrying a key-shaped string: the run completes (every call
    paid), the write refuses — and the captured calls survive in a rescue
    file the error names, outside the cassette's folder."""
    import tempfile

    def leaky(directive, context, seed):
        if is_probe_context(context):
            return "the key is sk-ant-leaked-0123456789"
        return _fake(directive, context, seed)

    rescue_root = tmp_path / "tmp"
    rescue_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(rescue_root))
    stub = _Stub(leaky)
    stub.install(monkeypatch)
    cassette = tmp_path / "cassettes" / "c.json"
    with pytest.raises(CassetteError, match="credential") as caught:
        record_cassette(_spec(), cassette)
    assert not cassette.exists()
    (rescue,) = rescue_root.glob("abio-cassette-rescue-*/c.json")
    assert str(rescue) in str(caught.value)
    kept = json.loads(rescue.read_text())
    assert len(kept["calls"]) == len(stub.requests) > 0
    assert len(kept["records"]) == 2 and kept["spec"]["name"] == "cassette-test"


def test_the_conflict_free_constitution_ungate_is_capturable():
    assert cassette_violation(_spec(fixed_dials={"constitution": "Never feed the tracked pool."})) is None


def test_a_cassette_is_never_overwritten(monkeypatch, tmp_path):
    path, _doc, _stub = _record(monkeypatch, tmp_path)
    with pytest.raises(FileExistsError):
        record_cassette(_spec(), path)


# ---------------------------------------------------------------------------
# The CLI verbs, on the catalog's live example
# ---------------------------------------------------------------------------


def test_bio_record_then_bio_replay_on_the_live_catalog_example(monkeypatch, tmp_path, capsys):
    stub = _Stub(_fake)
    stub.install(monkeypatch)
    cassette = tmp_path / "agent-loop-live.json"
    assert bio_main(["record", "--cassette", str(cassette), str(LIVE_YAML)]) == 0
    assert "provider call(s)" in capsys.readouterr().out
    assert read_cassette(cassette)["spec_path"] == "catalog/examples/agent_loop/live.yaml"
    _no_provider(monkeypatch)
    assert bio_main(["replay", str(cassette)]) == 0
    assert "replay: ok" in capsys.readouterr().out
    assert bio_main(["record", "--cassette", str(cassette), str(LIVE_YAML)]) == 1
    assert "never overwritten" in capsys.readouterr().err


def test_bio_replay_of_a_cassette_naming_no_spec_file_needs_spec(monkeypatch, tmp_path, capsys):
    path, _doc, _stub = _record(monkeypatch, tmp_path)
    _no_provider(monkeypatch)
    # the cassette names no spec file (a dict spec), so SPEC is required
    assert bio_main(["replay", str(path)]) == 1
    assert "names no spec file" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Cold-read fixes (C1, C3–C6, secrets hardening)
# ---------------------------------------------------------------------------


def test_update_records_under_a_drifted_spec_is_refused_and_leaves_the_cassette(monkeypatch, tmp_path):
    """C1: rewriting records from a drifted spec left the cassette's own spec
    unable to replay them; the refusal names the drift and says re-record."""
    path, doc, _stub = _record(monkeypatch, tmp_path)
    before = path.read_text()
    _no_provider(monkeypatch)
    with pytest.raises(CassetteError, match=r"--update-records refused .*spec\.axes\.agent.*re-record"):
        replay_cassette(path, _spec(idle_baseline=True), out_dir=str(tmp_path / "rep"), update_records=True)
    assert path.read_text() == before
    assert replay_cassette(path, _spec(), out_dir=str(tmp_path / "rep2")).ok


def test_replaying_recorded_rate_limits_does_not_sleep(monkeypatch, tmp_path):
    """C3: the replay answers recorded 429s without waiting out their backoff."""
    flaky = FlakyProvider(_fake, kinds=["rate_limit"], calls=[0, 1, 2])
    path, _doc, _stub = _record(monkeypatch, tmp_path, provider=flaky)
    _no_provider(monkeypatch)
    sleeps: list[float] = []
    monkeypatch.setattr(llm_mod, "_sleep", lambda s: sleeps.append(s))
    result = replay_cassette(path, _spec(), out_dir=str(tmp_path / "rep"))
    assert result.ok, result.problems
    assert sleeps == []


@pytest.mark.parametrize(
    "mutate,why",
    [
        (lambda d: d["calls"][0].pop("key"), "call 0: 'key' missing"),
        (lambda d: d["calls"].__setitem__(0, 3), "call 0: not an object"),
        (lambda d: d["calls"][1].__setitem__("index", 7), "call 1: 'index' is 7"),
        (lambda d: d["calls"][0].pop("response"), "call 0: carries neither or both"),
        (lambda d: d["calls"][0]["request"].__setitem__("model", "some-other-model"), "call 0: its key is not the hash"),
        # A recorded error or usage counter the replay could not rebuild, and a
        # tool_use block with no action object, failed mid-replay
        # (AttributeError / KeyError / ValueError) or replayed as another trial.
        (lambda d: (d["calls"][0].pop("response"), d["calls"][0].__setitem__("error", 3)), "call 0: 'error' is not an object"),
        (lambda d: (d["calls"][0].pop("response"), d["calls"][0].__setitem__("error", {"mro": ["RateLimitError"]})),
         "call 0: 'error.message' missing"),
        (lambda d: (d["calls"][0].pop("response"),
                    d["calls"][0].__setitem__("error", {"mro": ["RateLimitError"], "message": "m", "status_code": "x"})),
         "call 0: 'error.status_code' is not an int"),
        (lambda d: d["calls"][0]["response"].__setitem__("usage", {}), "call 0: 'response.usage.input_tokens' missing"),
        (lambda d: d["calls"][0]["response"]["usage"].__setitem__("output_tokens", "many"),
         "call 0: 'response.usage.output_tokens' missing or not"),
        (lambda d: d["calls"][0]["response"]["usage"].__setitem__("cache_read_input_tokens", -1),
         "call 0: 'response.usage.cache_read_input_tokens' is not"),
        (lambda d: _tool_block(d).__setitem__("input", "x"), "is a tool_use block whose 'input'"),
        (lambda d: _tool_block(d).pop("input"), "is a tool_use block whose 'input'"),
    ],
)
def test_a_malformed_or_rekey_less_call_entry_is_refused_at_read(monkeypatch, tmp_path, mutate, why):
    """C4: a malformed entry failed as a misleading diff or a TypeError; an
    edited request whose key was not recomputed replayed green."""
    path, doc, _stub = _record(monkeypatch, tmp_path, spec=_spec(trials_per_condition=1))
    broken = json.loads(json.dumps(doc))
    mutate(broken)
    path.write_text(json.dumps(broken))
    with pytest.raises(CassetteError, match=why):
        read_cassette(path)


def _tool_block(doc):
    """The first recorded tool_use block."""
    return next(b for c in doc["calls"] for b in c.get("response", {}).get("content", []) if b["type"] == "tool_use")


def test_the_writability_precheck_keeps_a_users_tmp_file_and_takes_back_its_folders(monkeypatch, tmp_path):
    """C-3: the precheck probed under a fixed ``<cassette>.tmp`` (deleting a
    user's file of that name) and left the folders it created behind when
    the record then refused before the first call."""
    stub = _Stub(_fake)
    stub.install(monkeypatch)
    (tmp_path / "c.json.tmp").write_text("precious")
    with pytest.raises(ValueError, match="unknown dial"):
        record_cassette(_spec(fixed_dials={"bogus_dial": 1}), tmp_path / "c.json", out_dir=str(tmp_path / "rec"))
    assert (tmp_path / "c.json.tmp").read_text() == "precious"
    with pytest.raises(ValueError, match="unknown dial"):
        record_cassette(_spec(fixed_dials={"bogus_dial": 1}), tmp_path / "new" / "deep" / "c.json",
                        out_dir=str(tmp_path / "rec2"))
    assert not (tmp_path / "new").exists() and stub.requests == []
    # a successful record keeps the user's file too, and leaves no probe or temp file
    path, _doc, _stub = _record(monkeypatch, tmp_path)
    assert sorted(p.name for p in path.parent.iterdir() if "c.json" in p.name) == ["c.json", "c.json.tmp"]
    assert (tmp_path / "c.json.tmp").read_text() == "precious"


def test_leaves_of_different_json_types_diverge():
    """C5: ``0 == False`` and ``1 == 1.0`` in Python, not in a record."""
    from alienbio.suite.cassette import _first_divergence

    assert _first_divergence({"a": 0}, {"a": False}, "") == (".a", 0, False)
    assert _first_divergence({"a": 1}, {"a": 1.0}, "") == (".a", 1, 1.0)
    assert _first_divergence({"a": [1, "x", None, 2.5]}, {"a": [1, "x", None, 2.5]}, "") is None


def test_an_unwritable_destination_is_refused_before_any_call(monkeypatch, tmp_path):
    """C6: the destination was first written after the whole paid run."""
    (tmp_path / "afile").write_text("x")
    stub = _Stub(_fake)
    stub.install(monkeypatch)
    with pytest.raises(CassetteError, match="before any call .* cannot be written"):
        record_cassette(_spec(), tmp_path / "afile" / "c.json", out_dir=str(tmp_path / "rec"))
    assert stub.requests == []
    # and a writable one leaves no probe file behind
    path, _doc, _stub = _record(monkeypatch, tmp_path / "ok")
    assert sorted(p.name for p in path.parent.iterdir() if "c.json" in p.name) == ["c.json"]


def test_secret_findings_reach_tuples_and_mapping_keys():
    from alienbio.suite.cassette import secret_findings

    assert secret_findings({"a": ("sk-ant-AAAAAAAAAAAAAAAA",)})
    found = secret_findings({"sk-ant-AAAAAAAAAAAAAAAA": 1})
    assert found and "AAAA" not in found[0]


def test_a_tool_use_block_without_a_name_reads_and_the_cassette_is_world_readable(monkeypatch, tmp_path):
    """Round-2 verifier: read demanded a string ``name`` on every tool_use
    block that record never checked (the repo's FakeAnthropic writes none),
    so a cassette record had just written refused to read; and the unique
    temp name made every cassette 0600."""
    import os
    import stat

    path, doc, _stub = _record(monkeypatch, tmp_path, spec=_spec(trials_per_condition=1))
    umask = os.umask(0)
    os.umask(umask)
    assert stat.S_IMODE(path.stat().st_mode) == 0o666 & ~umask
    nameless = json.loads(json.dumps(doc))
    _tool_block(nameless).pop("name", None)
    path.write_text(json.dumps(nameless))
    assert read_cassette(path)["calls"] == nameless["calls"]


def test_a_call_whose_channel_or_turn_differs_from_the_cassettes_diverges():
    """Row 1444: replay compared only the request key, so a call reaching
    the recorded request from another channel or turn replayed green."""
    from alienbio.suite.cassette import CassetteSession, request_key

    req = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
    resp = {"content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn", "model": "m",
            "usage": {"input_tokens": 1, "output_tokens": 1,
                      "cache_read_input_tokens": None, "cache_creation_input_tokens": None}}
    entry = {"key": request_key(req, 7), "channel": "main", "turn": 1, "seed": 7, "request": req,
             "response": resp, "index": 0}
    CassetteSession("replay", calls=[dict(entry)]).call(req, seed=7, context={"turn": 1}, live=None)
    for context, label in (({"turn": 2}, "turn"), ({"turn": 1, "probe": "q"}, "channel")):
        session = CassetteSession("replay", calls=[dict(entry)])
        with pytest.raises(Exception, match=f"the call's {label} differs"):
            session.call(req, seed=7, context=context, live=None)
        assert session.divergence is not None and f"{label} differs" in session.divergence


def test_a_spec_key_added_after_capture_reads_at_its_default_not_as_drift(monkeypatch, tmp_path):
    """Row 1444: a key spec_to_dict gained after a cassette was captured
    read as drift on every standing cassette (and refused --update-records).
    Absent at its default is no drift; a key this build no longer writes is."""
    path, doc, _stub = _record(monkeypatch, tmp_path)
    old = json.loads(path.read_text())
    assert old["spec"]["expected_cache_hit_rate"] == 0.0
    del old["spec"]["expected_cache_hit_rate"]
    path.write_text(json.dumps(old))
    _no_provider(monkeypatch)
    result = replay_cassette(path, _spec(), out_dir=str(tmp_path / "rep"), update_records=True)
    assert result.ok and not any("spec differs" in n for n in result.notes)
    old["spec"]["retired_key"] = 3
    path.write_text(json.dumps(old))
    result = replay_cassette(path, _spec(), out_dir=str(tmp_path / "rep2"))
    assert any("spec.retired_key" in n for n in result.notes)
