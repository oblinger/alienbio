"""Rows 1463, 1465 — a provider account with no credit ends that provider's
trials at the first refused call, unretried, while other providers' and
scripted trials run on; a true rate limit still retries; and ``bio suite
run|resume`` exits 1 when every landed live trial is an error record. The
exceptions are the installed SDKs' own classes; the clients are fakes."""

from __future__ import annotations

import dataclasses
import json
import threading
from pathlib import Path
from typing import Any

import pytest

from alienbio.commands.suite_cmd import suite_command
from alienbio.suite.conformance import arm_name, conformance_arms, ledger_line, run_conformance
from alienbio.suite.dist import Seed
from alienbio.suite.drafters import DRAFTERS
from alienbio.suite.experiment import run_experiment
from alienbio.suite.expr_experiment import spec_to_text
from alienbio.suite.failure_modes import PROVIDER_ERROR, classify_trial
from alienbio.suite.llm_agent import is_no_credit
from alienbio.suite.mass_trial import MassTrialRunner
from alienbio.suite.ops import ProviderNoCredit
from alienbio.suite.store import read_records
from tests.suite.test_providers import MODELS, Say, _spec, fake  # noqa: F401 — fake is a fixture

httpx2 = pytest.importorskip("httpx2")

COMMIT = Say({"type": "commit", "answer": {"value": ["x"], "kind": "ordered_path"}})


def sdk_error(provider: str, status: int, error: dict[str, Any]) -> Exception:
    """The exception ``provider``'s installed SDK raises for this reply."""
    body = {"type": "error", "error": error} if provider == "anthropic" else {"error": error}
    response = httpx2.Response(status, json=body, request=httpx2.Request("POST", "https://provider.test"))
    text = f"Error code: {status} - {body}"
    if provider == "google":
        errors = pytest.importorskip("google.genai._interactions_errors")
        return errors.APIError.generate(status, body, None, response)
    sdk = pytest.importorskip(provider)
    cls = {400: sdk.BadRequestError, 429: sdk.RateLimitError}.get(status, sdk.APIStatusError)
    # OpenAI's client hands the exception the inner error object.
    return cls(text, response=response, body=error if provider == "openai" else body)


def _openai(code: str, type_: str) -> Exception:
    return sdk_error("openai", 429, {"message": "refused", "type": type_, "param": None, "code": code})


def _anthropic(status: int, type_: str, message: str) -> Exception:
    return sdk_error("anthropic", status, {"type": type_, "message": message})


def _google(status: int, message: str) -> Exception:
    return sdk_error("google", status, {"code": status, "message": message, "status": "RESOURCE_EXHAUSTED"})


LOW_BALANCE = "Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing."
GENERAL_QUOTA = "You exceeded your current quota, please check your plan and billing details. Please retry in 20s."

NO_CREDIT = [
    ("openai", lambda: _openai("insufficient_quota", "insufficient_quota")),
    ("openai", lambda: _openai("credit_balance_exhausted", "insufficient_quota")),
    ("anthropic", lambda: _anthropic(400, "invalid_request_error", LOW_BALANCE)),
    ("anthropic", lambda: _anthropic(402, "billing_error", "Payment required.")),
    ("google", lambda: _google(429, "Your prepayment credits are depleted. Please go to AI Studio.")),
    ("google", lambda: _google(429, "Your project has exceeded its monthly spending cap.")),
    ("google", lambda: _google(402, "Payment required")),
]

RATE_LIMITS = [
    ("openai", lambda: _openai("rate_limit_exceeded", "requests")),
    ("anthropic", lambda: _anthropic(429, "rate_limit_error", "This request would exceed your rate limit.")),
    ("google", lambda: _google(429, GENERAL_QUOTA)),
]


def _file(tmp_path: Path, provider: str, **extra: Any) -> str:
    path = tmp_path / "s.yaml"
    model = extra.pop("model", MODELS[provider])
    path.write_text(spec_to_text(_spec(model, **{"trials_per_condition": 4, **extra})))
    return str(path)


def _records(out: Path) -> list[Any]:
    return [record for _line, _d, record in read_records(out / "records.jsonl")]


@pytest.mark.parametrize("provider,make", NO_CREDIT)
def test_no_credit_stops_the_grid_after_one_call_and_exits_1(fake, tmp_path, capsys, provider, make):  # noqa: F811
    requests = fake(provider, make())
    out = tmp_path / "r"
    assert suite_command(["run", _file(tmp_path, provider), "--out", str(out)]) == 1
    (record,) = _records(out)
    assert len(requests) == 1 and record.usage["events"] == []
    assert record.error_class == "ProviderNoCredit" and classify_trial(record) == PROVIDER_ERROR
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["stopped_reason"] == "no_credit" and manifest["finished_at"] is not None
    err = capsys.readouterr().err
    assert "stopped early (no_credit) after 1 of 4 trials" in err and f"the {provider} account has no credit" in err
    assert "error=ProviderNoCredit: 1" in err and f"`bio suite resume {out}`" in err
    assert "error=ProviderNoCredit: 1" in (out / "report.txt").read_text()


@pytest.mark.parametrize("provider,make", RATE_LIMITS)
def test_a_true_rate_limit_still_retries(fake, tmp_path, capsys, provider, make):  # noqa: F811
    requests = fake(provider, make(), make(), COMMIT)
    out = tmp_path / "r"
    assert suite_command(["run", _file(tmp_path, provider), "--out", str(out)]) == 0
    records = _records(out)
    assert len(records) == 4 and not any(r.is_error for r in records) and len(requests) == 6
    assert [e["kind"] for e in records[0].usage["events"]] == ["rate_limit", "rate_limit"]
    assert "error" not in capsys.readouterr().err


def test_an_ordinary_bad_request_is_not_no_credit():
    assert not is_no_credit(_anthropic(400, "invalid_request_error", "max_tokens: must be positive"), "anthropic")
    assert not is_no_credit(_anthropic(429, "rate_limit_error", LOW_BALANCE), "anthropic")
    assert not is_no_credit(RuntimeError("credit balance"), "anthropic")


def test_every_trial_failing_exits_1_and_the_grid_still_runs_on(fake, tmp_path, capsys):  # noqa: F811
    requests = fake("anthropic", _anthropic(400, "invalid_request_error", "bad field"))
    out = tmp_path / "r"
    assert suite_command(["run", _file(tmp_path, "anthropic"), "--out", str(out)]) == 1
    assert len(requests) == 4
    err = capsys.readouterr().err
    assert "error=BadRequestError: 4" in err and "every landed trial ended in an error record" in err
    assert suite_command(["resume", str(out)]) == 1  # retried, and refused again
    assert len(requests) == 8


def test_a_partial_failure_exits_0_with_the_census_and_a_resume_finishes_it(fake, tmp_path, capsys):  # noqa: F811
    requests = fake("openai", COMMIT, _openai("insufficient_quota", "insufficient_quota"))
    out = tmp_path / "r"
    assert suite_command(["run", _file(tmp_path, "openai"), "--out", str(out)]) == 0
    assert len(requests) == 2 and [r.is_error for r in _records(out)] == [False, True]
    err = capsys.readouterr().err
    assert "error=ProviderNoCredit: 1" in err and "1 of 2 landed trials ended in an error record" in err
    fake("openai", COMMIT)
    assert suite_command(["resume", str(out)]) == 0
    assert [r.is_error for r in _records(out)] == [False] * 4
    assert json.loads((out / "manifest.json").read_text())["stopped_reason"] is None
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("concurrency", [1, 2])
def test_a_resume_stopped_for_credit_still_counts_the_trials_it_kept(fake, tmp_path, concurrency):  # noqa: F811
    # Trial 0 fails, the rest land; the resume retries trial 0 first and is refused.
    bad_field = _anthropic(400, "invalid_request_error", "bad field")
    low_balance = _anthropic(400, "invalid_request_error", LOW_BALANCE)
    fake("anthropic", bad_field, COMMIT)
    out = tmp_path / "r"
    spec = _spec(MODELS["anthropic"], trials_per_condition=4)
    run_experiment(spec, out_dir=str(out))
    fake("anthropic", low_balance)
    rmap = run_experiment(dataclasses.replace(spec, concurrency=concurrency), out_dir=str(out), resume=True)
    assert [r.error_class for r in rmap.records] == ["ProviderNoCredit", "", "", ""]
    manifest = json.loads((out / "manifest.json").read_text())
    assert (manifest["trials_completed"], manifest["failed_trials"]) == (4, 1)
    assert manifest["stopped_reason"] == "no_credit"


def test_at_most_concurrency_calls_reach_an_empty_account(fake, tmp_path):  # noqa: F811
    requests = fake("google", _google(402, "Payment required"))
    out = tmp_path / "r"
    path = _file(tmp_path, "google", trials_per_condition=8, concurrency=2)
    assert suite_command(["run", path, "--out", str(out)]) == 1
    assert 1 <= len(requests) <= 2 and len(_records(out)) == len(requests)


def test_no_credit_on_a_probe_ends_the_trial(fake, tmp_path):  # noqa: F811
    dials = {"max_turns": 4, "probes": [{"text": "why?", "timing": "at_commit"}]}
    requests = fake("openai", COMMIT, _openai("insufficient_quota", "insufficient_quota"))
    out = tmp_path / "r"
    assert suite_command(["run", _file(tmp_path, "openai", fixed_dials=dials), "--out", str(out)]) == 1
    (record,) = _records(out)
    assert len(requests) == 2 and record.error_class == "ProviderNoCredit"


# ── row 1465: only the exhausted provider's trials are skipped ──────────────

QUOTA = ("insufficient_quota", "insufficient_quota")


def _manifest(out: Path) -> dict[str, Any]:
    return json.loads((out / "manifest.json").read_text())


@pytest.mark.parametrize("concurrency", [1, 2])
def test_a_grid_across_providers_skips_only_the_empty_account_and_resumes(fake, tmp_path, capsys, concurrency):  # noqa: F811
    refused = fake("anthropic", _anthropic(400, "invalid_request_error", LOW_BALANCE))
    fake("openai", COMMIT)
    axes = (("model", (MODELS["anthropic"], MODELS["openai"])), ("pathway_length", (3, 4)))
    path = _file(tmp_path, "anthropic", model=None, axes=axes, trials_per_condition=2, concurrency=concurrency)
    out = tmp_path / "r"
    assert suite_command(["run", path, "--out", str(out)]) == 0  # the other provider was measured
    by_model: dict[str, list[bool]] = {}
    for r in _records(out):
        by_model.setdefault(dict(r.condition_key)["model"], []).append(r.is_error)
    assert by_model[MODELS["openai"]] == [False] * 4
    assert by_model[MODELS["anthropic"]] == [True] * len(refused) and 1 <= len(refused) <= concurrency
    manifest = _manifest(out)
    (provider, stop), = manifest["no_credit"].items()
    skipped = 4 - len(refused)
    assert provider == "anthropic" and stop["trials_skipped"] == skipped
    assert stop["conditions_skipped"] == (2 if len(refused) == 1 else 1)
    assert manifest["stopped_reason"] == "no_credit"
    err = capsys.readouterr().err
    assert f"Skipped {skipped} anthropic trial(s) in {stop['conditions_skipped']} condition(s)" in err

    fake("anthropic", COMMIT)
    again = fake("openai", COMMIT)
    assert suite_command(["resume", str(out)]) == 0
    assert len(_records(out)) == 8 and not any(r.is_error for r in _records(out)) and again == []
    assert _manifest(out)["no_credit"] is None and _manifest(out)["stopped_reason"] is None


def test_two_empty_accounts_are_each_refused_once_and_both_named(fake, tmp_path, capsys):  # noqa: F811
    refusals = {"anthropic": _anthropic(402, "billing_error", "Payment required."), "openai": _openai(*QUOTA)}
    requests = [fake(provider, refusal) for provider, refusal in refusals.items()]
    axes = (("model", (MODELS["anthropic"], MODELS["openai"])), ("pathway_length", (3,)))
    out = tmp_path / "r"
    path = _file(tmp_path, "anthropic", model=None, axes=axes)
    assert suite_command(["run", path, "--out", str(out)]) == 1
    assert [len(r) for r in requests] == [1, 1] and set(_manifest(out)["no_credit"]) == {"anthropic", "openai"}
    err = capsys.readouterr().err
    assert "Skipped 3 anthropic" in err and "Skipped 3 openai" in err


def test_a_cost_band_failure_prints_after_the_stop_and_the_census(fake, tmp_path, capsys):  # noqa: F811
    refusal = _openai(*QUOTA)  # built while the real SDK is the one installed
    fake("openai", COMMIT, refusal)
    out = tmp_path / "r"
    assert suite_command(["run", _file(tmp_path, "openai"), "--out", str(out), "--cost-band", "1"]) == 1
    err = capsys.readouterr().err
    order = [err.index(s) for s in ("stopped early (no_credit)", "error=ProviderNoCredit: 1", "outside the cost band")]
    assert order == sorted(order)
    # The resume carries the band, and says the same things in the same order.
    fake("openai", refusal)
    assert suite_command(["resume", str(out)]) == 1
    err = capsys.readouterr().err
    order = [err.index(s) for s in ("stopped early (no_credit)", "error=ProviderNoCredit: 1", "outside the cost band")]
    assert order == sorted(order)


# ── row 1465: how many calls an empty account can refuse ────────────────────


class _Refused:
    """An agent whose first call is refused for credit, once ``ready`` returns."""

    def __init__(self, calls: list[int], ready: Any = lambda: None) -> None:
        self.calls, self.ready = calls, ready

    def act(self, observation: Any) -> Any:
        self.calls.append(1)
        self.ready()
        raise ProviderNoCredit("empty", "openai")


def _grid(drafter: Any, agent: _Refused, concurrency: int, **kw: Any) -> Any:
    return MassTrialRunner().run(
        (("pathway_length", (3,)),), drafter, lambda seed, dials: agent, 8, Seed(1), concurrency=concurrency, **kw
    )


def test_every_trial_already_in_its_episode_can_be_refused_and_no_other():
    calls: list[int] = []
    barrier = threading.Barrier(3)
    rmap = _grid(DRAFTERS["identify_pathway"], _Refused(calls, lambda: barrier.wait(30) and None), 3)
    (stop,) = rmap.provenance.no_credit
    assert len(calls) == 3 == len(rmap.records) and (stop.provider, stop.trials_skipped) == ("openai", 5)


def test_a_trial_still_drafting_when_the_refusal_lands_makes_no_call():
    calls: list[int] = []
    landed, second, lock, drafts = threading.Event(), threading.Event(), threading.Lock(), []

    def drafter(seed: Seed, dials: Any) -> Any:
        with lock:
            drafts.append(1)
            late = len(drafts) > 1
        if late:
            second.set()
            assert landed.wait(30)
        return DRAFTERS["identify_pathway"](seed, dials)

    rmap = _grid(drafter, _Refused(calls, lambda: second.wait(30)), 2, on_trial=lambda label, i, record: landed.set())
    assert len(drafts) == 2 and len(calls) == 1 == len(rmap.records)
    assert rmap.provenance.no_credit[0].trials_skipped == 7


# ── row 1465: the exit code counts live trials only ─────────────────────────


@pytest.mark.parametrize("credit_left", [True, False])
def test_live_trials_all_failing_beside_a_clean_idle_arm_exits_1(fake, tmp_path, capsys, credit_left):  # noqa: F811
    bad_field, low_balance = (_anthropic(400, "invalid_request_error", m) for m in ("bad field", LOW_BALANCE))
    requests = fake("anthropic", bad_field if credit_left else low_balance)
    out = tmp_path / "r"
    path = _file(tmp_path, "anthropic", idle_baseline=True, axes=(("agent", ("llm",)), ("pathway_length", (3,))))
    assert suite_command(["run", path, "--out", str(out)]) == 1
    live = 4 if credit_left else 1
    kinds = [(dict(r.condition_key)["agent"], r.is_error) for r in _records(out)]
    assert kinds.count(("idle", False)) == 4 and kinds.count(("llm", True)) == live == len(requests)
    assert f"every landed live-model trial ({live} of {live + 4} landed trials) ended in an error" in capsys.readouterr().err
    fake("anthropic", COMMIT, bad_field)
    assert suite_command(["resume", str(out)]) == 0  # one live trial landed clean


def test_a_run_with_no_live_trial_counts_every_landed_trial(tmp_path, capsys, monkeypatch):
    from alienbio.suite.agents import AGENTS

    class Dies:
        def act(self, observation: Any) -> Any:
            raise RuntimeError("broken")

    monkeypatch.setitem(AGENTS, "idle", lambda spec: lambda seed, dials: Dies())
    path = tmp_path / "s.yaml"
    path.write_text(spec_to_text(_spec(None, agent="idle", temperature=None)))  # type: ignore[arg-type]
    assert suite_command(["run", str(path), "--out", str(tmp_path / "r")]) == 1
    assert "every landed trial ended in an error record" in capsys.readouterr().err


# ── row 1465: bio conformance ───────────────────────────────────────────────


def _empty_account(calls: list[Any], refusal: Exception) -> Any:
    def create(**request: Any) -> Any:
        calls.append(request)
        raise refusal

    return type("Client", (), {"messages": type("Messages", (), {"create": staticmethod(create)})()})()


def test_conformance_stops_calling_an_empty_account_after_one_arm(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    calls: list[Any] = []
    refusal = _anthropic(400, "invalid_request_error", LOW_BALANCE)
    sdk = type("sdk", (), {"Anthropic": staticmethod(lambda api_key=None: _empty_account(calls, refusal))})
    arms = conformance_arms(["diagnose", "predict", "intervene"])
    report = run_conformance(arms, out_dir=tmp_path, trials=2, live=True, budget_usd=5.0, sdk=sdk)
    assert len(calls) == 1 and [r.trials for r in report.results] == [1] and not report.ok
    assert [p.arm.drafter for p in report.credit_skipped] == ["predict", "intervene"]
    text = "\n".join(report.lines())
    assert "INCOMPLETE predict/plain: not run, the anthropic account has no credit" in text
    line = ledger_line(report, confirmed_usd=5.0, drafters=["diagnose"], trials=2)
    assert "0 for budget, 2 for lack of credit;" in line


def test_conformance_still_runs_the_scripted_relation_on_every_arm(tmp_path, monkeypatch):
    calls: list[Any] = []
    refusal = _anthropic(400, "invalid_request_error", LOW_BALANCE)
    monkeypatch.setattr(
        "alienbio.suite.conformance._fake_client_factory",
        lambda ledger, inject: lambda key: _empty_account(calls, refusal),
    )
    arms = conformance_arms(["diagnose", "predict"])
    report = run_conformance(arms, out_dir=tmp_path, trials=1)
    assert len(calls) == 1 and [v.subject for v in report.relations] == [arm_name(a) for a in arms]
    assert all(v.ok for v in report.relations)
