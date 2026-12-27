"""Row 1463 — a provider account with no credit stops the grid at the first
refused call, unretried; a true rate limit still retries; and ``bio suite
run|resume`` exits 1 when every landed trial is an error record. The
exceptions are the installed SDKs' own classes; the clients are fakes."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from alienbio.commands.suite_cmd import suite_command
from alienbio.suite.experiment import run_experiment
from alienbio.suite.expr_experiment import spec_to_text
from alienbio.suite.failure_modes import PROVIDER_ERROR, classify_trial
from alienbio.suite.llm_agent import is_no_credit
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
    path.write_text(spec_to_text(_spec(MODELS[provider], **{"trials_per_condition": 4, **extra})))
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
