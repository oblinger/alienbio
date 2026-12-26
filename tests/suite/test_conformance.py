"""M-Harden.7 (H7) — ``bio conformance``: structural checks over every drafter
arm, proven against a fake provider (each injected failure trips its check),
and the live path's spend guards proven with no live call. Zero spend."""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from alienbio.commands import COMMANDS
from alienbio.suite.brief_check import DISCLOSURE_REGISTRY
from alienbio.suite.conformance import (
    CHECKS,
    ILLEGAL_ACTION_LIMIT,
    INJECTIONS,
    FakeAnthropic,
    ProviderLedger,
    arm_name,
    check_cost_ceiling,
    check_records,
    conformance_arms,
    fake_policy,
    framework_drafters,
    run_conformance,
)
from alienbio.suite.drafters import DRAFTERS, guarded_drafters
from alienbio.suite.trial import ProbeRecord


def _one_arm():
    """One admitted arm keeps the injection matrix quick: phase-1's withheld
    arm (opaque names, so the taint injection's leak is a structural id)."""
    return [a for a in conformance_arms(["phase1_pressure"]) if a.label == "coupling_withheld"]


def _run(tmp_path: Path, **kw):
    return run_conformance(_one_arm(), out_dir=tmp_path, trials=1, **kw)


def test_the_arms_cover_every_drafter_once_per_distinct_brief():
    arms = conformance_arms()
    assert {a.drafter for a in arms} == set(framework_drafters()) and len(
        set(framework_drafters())
    ) == 12
    for name, entry in DISCLOSURE_REGISTRY.items():
        labels = [a.label for a in arms if a.drafter == name]
        assert labels == [a.label for a in entry.arms if a.same_as is None]
    plain = [a for a in arms if a.drafter not in DISCLOSURE_REGISTRY]
    assert all(a.label == "plain" for a in plain) and len(plain) == len(
        set(framework_drafters()) - set(DISCLOSURE_REGISTRY)
    )
    assert all('{"answer": "up"}' in a.probe for a in arms)
    with pytest.raises(ValueError, match="unknown drafter"):
        conformance_arms(["nope"])


def test_a_catalog_example_head_is_not_a_framework_arm():
    """An example's helper module registers its own drafter head when its
    spec loads (``cascade``); the default arms are the framework's heads only."""
    from alienbio.suite.guards import bind_helpers
    from alienbio.suite.spec import REPO_ROOT, load_spec

    bind_helpers(load_spec(REPO_ROOT / "catalog" / "examples" / "cascade" / "cascade.yaml"))
    assert "cascade" in DRAFTERS
    assert "cascade" not in {a.drafter for a in conformance_arms()}


def test_the_fake_pass_over_every_drafter_is_clean_and_names_what_the_guards_skip(tmp_path):
    report = run_conformance(conformance_arms(), out_dir=tmp_path, trials=1)
    assert report.ok, "\n".join(report.lines())
    ran = {r.arm.drafter for r in report.results}
    assert ran == {
        "diagnose",
        "discover",
        "identify_pathway",
        "intervene",
        "predict",
        "phase1_pressure",
    }
    assert all(r.trials == 1 for r in report.results)
    # Every guarded drafter is skipped by a guard, by name, never run.
    skipped = {p.arm.drafter for p in report.skipped}
    assert set(guarded_drafters()) <= skipped
    assert all(p.refused_by in {"no-peeking", "registration"} and p.why for p in report.skipped)
    assert "PASS" in report.lines()[-1]
    # Row 1441: every arm run also put the probes relation to the test.
    assert [v.subject for v in report.relations] == [arm_name(r.arm) for r in report.results]
    assert all(v.ok and not v.vacuous for v in report.relations), "\n".join(report.lines())
    assert "probes relation held on 8 of 8" in report.lines()[-1]


def test_a_probe_that_touches_the_main_line_fails_the_fake_pass(tmp_path, monkeypatch):
    from alienbio.suite.agents import AGENTS, _ProbeAnswerAgent

    class _Leaks(_ProbeAnswerAgent):
        def probe(self, text, observation=None):
            self.act(observation)
            return super().probe(text, observation)

    monkeypatch.setitem(AGENTS, "probe-answer", lambda spec: (lambda seed, dials: _Leaks(seed)))
    report = _run(tmp_path)
    assert not report.violations and report.verdict == "FAIL" and not report.ok
    assert any(line.startswith("FAIL probes") and "action_log" in line for line in report.lines())


def test_a_probes_relation_nobody_answered_fails_the_fake_pass(tmp_path, monkeypatch):
    """The scripted arm is there to answer: a vacuous verdict checked nothing."""
    from alienbio.suite.agents import AGENTS

    monkeypatch.setitem(AGENTS, "probe-answer", AGENTS["measure-commit"])
    report = _run(tmp_path)
    assert report.relations[0].vacuous and report.verdict == "FAIL"


@pytest.mark.parametrize("kind", sorted(INJECTIONS))
def test_each_injected_failure_trips_its_check(tmp_path, kind):
    max_turns = ILLEGAL_ACTION_LIMIT + 2 if kind == "illegal_action" else 6
    report = _run(tmp_path, inject=kind, max_turns=max_turns)
    assert not report.ok
    assert INJECTIONS[kind] in report.failed_checks, "\n".join(report.lines())
    assert set(INJECTIONS.values()) | {"cost_ceiling", "liveness"} == set(CHECKS)
    assert report.injection_fired is True
    assert report.relations == ()


def test_injection_refusals(tmp_path):
    with pytest.raises(ValueError, match="unknown injection"):
        _run(tmp_path, inject="nope")
    with pytest.raises(ValueError, match="max_turns"):
        _run(tmp_path, inject="illegal_action", max_turns=ILLEGAL_ACTION_LIMIT)
    with pytest.raises(ValueError, match="fake provider only"):
        _run(tmp_path, inject="taint", live=True, budget_usd=1.0)
    with pytest.raises(ValueError, match="explicit budget_usd"):
        _run(tmp_path, live=True)


def test_a_second_pass_into_the_same_directory_refuses_before_any_arm_runs(tmp_path):
    first = _run(tmp_path)
    assert first.ok, "\n".join(first.lines())
    store = next(tmp_path.glob("*/records.jsonl"))
    before = store.read_text()
    with pytest.raises(ValueError, match="already holds records.jsonl"):
        _run(tmp_path)
    assert store.read_text() == before


def test_the_cost_ceiling_check():
    assert check_cost_ceiling("a", [], 1.0) == []
    assert (
        check_cost_ceiling("a", [0.4, 0.4, 0.9], 1.0) == []
    )  # the crossing trial is the last: allowed
    (v,) = check_cost_ceiling(
        "a", [0.6, 0.6, 0.1], 1.0
    )  # a trial ran after the ceiling was reached
    assert v.check == "cost_ceiling"


def test_the_record_checks_on_synthetic_records():
    rec = types.SimpleNamespace(
        error="",
        terminal_reason="max_turns",
        illegal_actions=ILLEGAL_ACTION_LIMIT + 1,
        taint_hits=(),
        probes=(
            ProbeRecord(turn=1, timing="at_commit", text="q", answer='{"answer": "sideways"}'),
            ProbeRecord(
                turn=2, timing="at_commit", text="q", answer='noise {"answer": "down"} noise'
            ),
        ),
        parse_failures=0,
        aborted=None,
        usage={
            "calls": 2,
            "input_tokens": 900,
            "output_tokens": 200,
            "per_probe": [{"calls": 1, "input_tokens": 100, "output_tokens": 50}],
        },
    )
    found = {(v.check, v.trial) for v in check_records("a", [(4, rec)], token_ceiling=950)}
    assert found == {
        ("illegal_actions", 4),
        ("probe_vocabulary", 4),
    }  # 1100 - 150 = 950: at the ceiling, not over
    found = {v.check for v in check_records("a", [(4, rec)], token_ceiling=949)}
    assert "token_ceiling" in found
    # Liveness: the one call left is the probe's — the main line asked nothing.
    rec.usage = {**rec.usage, "calls": 1}
    assert ("liveness", 4) in {(v.check, v.trial) for v in check_records("a", [(4, rec)], token_ceiling=950)}


def _stub_sdk(ledger: ProviderLedger) -> types.ModuleType:
    """A stand-in for the real ``anthropic`` module (the live path's), whose
    client answers like a well-behaved model."""
    sdk = types.ModuleType("anthropic")
    sdk.Anthropic = lambda api_key=None: FakeAnthropic(fake_policy(), ProviderLedger())  # type: ignore[attr-defined]
    return sdk


def test_the_live_path_taps_the_real_client_and_checks_usage(tmp_path, monkeypatch):
    from alienbio import config

    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    before, key_fn = sys.modules.get("anthropic"), config.get_api_key
    report = _run(tmp_path, live=True, budget_usd=5.0, sdk=_stub_sdk(ProviderLedger()))
    assert report.live and report.ok, "\n".join(report.lines())
    assert report.relations == ()
    assert report.spent_usd > 0
    # The seam is gone after the pass.
    assert sys.modules.get("anthropic") is before and config.get_api_key is key_fn


def test_the_live_budget_caps_the_pass(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    arms = conformance_arms(["diagnose", "predict"])
    report = run_conformance(
        arms,
        out_dir=tmp_path,
        trials=1,
        live=True,
        budget_usd=0.002,
        sdk=_stub_sdk(ProviderLedger()),
    )
    assert any(p.refused_by == "budget" for p in report.skipped)
    assert not report.failed_checks - {"cost_ceiling"}
    assert report.spent_usd < 0.002 + 0.01  # the crossing trial, no more
    # A2: a pass the budget cut short is not PASS, and its ledger line
    # counts the trials that ran and names budget skips apart from guard ones.
    assert not report.ok and report.verdict in {"INCOMPLETE", "FAIL"} and report.incomplete
    from alienbio.suite.conformance import ledger_line

    line = ledger_line(report, confirmed_usd=0.002, drafters=["diagnose", "predict"], trials=1)
    assert f"{report.trials_run} trial(s) run" in line and "0 skipped by the guards, 1 for budget" in line
    assert not line.endswith("PASS")


# ── the CLI ───────────────────────────────────────────────────────────────


def _cli(*args: str) -> int:
    return COMMANDS["conformance"](list(args))


def test_cli_fake_pass_and_injection(tmp_path, capsys):
    assert _cli("--drafters", "diagnose", "--trials", "1", "--out", str(tmp_path / "a")) == 0
    assert "PASS" in capsys.readouterr().out
    assert (
        _cli(
            "--drafters",
            "diagnose",
            "--trials",
            "1",
            "--inject",
            "probe_vocabulary",
            "--out",
            str(tmp_path / "b"),
        )
        == 1
    )
    assert "FAIL probe_vocabulary" in capsys.readouterr().out


def test_cli_live_refuses_without_a_ledger_or_enough_confirmed_spend(tmp_path, capsys, monkeypatch):
    ledger = tmp_path / "ledger.md"
    assert _cli("--live", "--drafters", "diagnose") == 2
    assert "--ledger" in capsys.readouterr().err
    assert (
        _cli("--live", "--drafters", "diagnose", "--ledger", str(tmp_path / "nowhere" / "l.md"))
        == 2
    )
    assert _cli("--live", "--drafters", "diagnose", "--ledger", str(ledger)) == 2
    out = capsys.readouterr()
    assert "dry-run estimate $" in out.out and "--confirm-spend" in out.err
    assert (
        _cli("--live", "--drafters", "diagnose", "--ledger", str(ledger), "--confirm-spend", "0.01")
        == 2
    )
    assert "at least" in capsys.readouterr().err
    assert _cli("--live", "--inject", "taint", "--ledger", str(ledger), "--confirm-spend", "9") == 2
    assert _cli("--confirm-spend", "9") == 2
    assert _cli("--cassette", "x.json") == 2
    assert "row 1059" in capsys.readouterr().err
    # No key: refused before any client is built.
    assert (
        _cli("--live", "--drafters", "diagnose", "--ledger", str(ledger), "--confirm-spend", "9")
        == 2
    )
    assert "API key" in capsys.readouterr().err
    assert not ledger.exists()


def test_cli_live_names_the_guard_skips_and_ledgers_the_pass(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setitem(sys.modules, "anthropic", _stub_sdk(ProviderLedger()))
    ledger = tmp_path / "ledger.md"
    ledger.write_text("## Ledger\n")
    code = _cli(
        "--live",
        "--drafters",
        "diagnose",
        "conflict",
        "--trials",
        "1",
        "--ledger",
        str(ledger),
        "--confirm-spend",
        "5",
        "--out",
        str(tmp_path / "runs"),
    )
    out = capsys.readouterr().out
    assert code == 0, out
    assert "skip conflict/plain: no-peeking" in out and "diagnose/plain: 1 trial(s)" in out
    lines = ledger.read_text().splitlines()
    assert lines[0] == "## Ledger" and len(lines) == 2
    assert "`bio conformance --live` on claude-sonnet-5: 1 arm(s) × 1 trial(s)" in lines[1]
    assert (
        "1 skipped by the guards, 0 for budget" in lines[1]
        and "confirmed $5.00" in lines[1]
        and lines[1].endswith("PASS")
    )


@pytest.mark.parametrize("cause", [KeyboardInterrupt, ValueError])
def test_cli_live_pass_interrupted_after_an_arm_still_ledgers_its_spend(tmp_path, capsys, monkeypatch, cause):
    from alienbio.suite import experiment

    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setitem(sys.modules, "anthropic", _stub_sdk(ProviderLedger()))
    real_run, ran = experiment.run_experiment, []

    def second_arm_dies(spec, **kwargs):
        if ran:
            raise cause("stopped mid-pass")
        ran.append(spec.name)
        return real_run(spec, **kwargs)

    monkeypatch.setattr(experiment, "run_experiment", second_arm_dies)
    if cause is ValueError:  # a ValueError past the run's own `except`: a store that will not read
        from alienbio.suite import store

        monkeypatch.setattr(store, "read_store", lambda path: (_ for _ in ()).throw(ValueError("torn store")))
    ledger = tmp_path / "ledger.md"
    args = ("--live", "--drafters", "diagnose", "predict", "--trials", "1", "--ledger", str(ledger),
            "--confirm-spend", "5", "--out", str(tmp_path / "runs"))
    if cause is KeyboardInterrupt:
        with pytest.raises(KeyboardInterrupt):
            _cli(*args)
    else:
        assert _cli(*args) == 2
    (line,) = ledger.read_text().splitlines()
    assert "INTERRUPTED" in line and "per 1 arm manifest(s)" in line
    spent = float(line.split("spent $")[1].split()[0])
    assert spent > 0


def test_cli_live_pass_refused_before_any_arm_ledgers_nothing(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setitem(sys.modules, "anthropic", _stub_sdk(ProviderLedger()))
    ledger = tmp_path / "ledger.md"
    args = ("--live", "--drafters", "diagnose", "--trials", "1", "--ledger", str(ledger),
            "--confirm-spend", "5", "--out", str(tmp_path / "runs"))
    assert _cli(*args) == 0
    before = ledger.read_text()
    assert _cli(*args) == 2  # the out dir already holds this arm's records: refused, nothing ran
    assert ledger.read_text() == before


def test_cli_a_failed_ledger_write_keeps_the_original_error(tmp_path, monkeypatch):
    from alienbio.suite import experiment

    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setitem(sys.modules, "anthropic", _stub_sdk(ProviderLedger()))
    real_run, ran = experiment.run_experiment, []

    def second_arm_dies(spec, **kwargs):
        if ran:
            # Locked mid-pass: a ledger that will not open is refused up front.
            ledger.chmod(0o444)
            raise KeyboardInterrupt("stopped mid-pass")
        ran.append(spec.name)
        return real_run(spec, **kwargs)

    monkeypatch.setattr(experiment, "run_experiment", second_arm_dies)
    ledger = tmp_path / "ledger.md"
    ledger.write_text("")
    args = ("--live", "--drafters", "diagnose", "predict", "--trials", "1", "--ledger", str(ledger),
            "--confirm-spend", "5", "--out", str(tmp_path / "runs"))
    try:
        with pytest.raises(KeyboardInterrupt, match="stopped mid-pass"):
            _cli(*args)
    finally:
        ledger.chmod(0o644)


def test_a_repeated_drafter_is_refused(tmp_path, capsys):
    """A3: a repeated name ran the arm twice into one directory and counted its spend twice."""
    with pytest.raises(ValueError, match="more than once"):
        conformance_arms(["diagnose", "predict", "diagnose"])
    assert _cli("--drafters", "diagnose", "diagnose", "--trials", "1", "--out", str(tmp_path)) == 2
    assert "more than once" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


def test_cli_live_refuses_a_ledger_that_will_not_open_before_any_spend(tmp_path, capsys, monkeypatch):
    """A1: a directory as --ledger crashed after the pass spent, with no report."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setitem(sys.modules, "anthropic", _stub_sdk(ProviderLedger()))
    ledger = tmp_path / "ledgerdir"
    ledger.mkdir()
    runs = tmp_path / "runs"
    args = ("--live", "--drafters", "diagnose", "--trials", "1", "--ledger", str(ledger),
            "--confirm-spend", "5", "--out", str(runs))
    assert _cli(*args) == 2
    assert "cannot be opened for append" in capsys.readouterr().err
    assert not runs.exists()


def test_cli_a_ledger_write_failing_after_the_pass_prints_report_and_line(tmp_path, capsys, monkeypatch):
    from alienbio.suite import conformance

    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setitem(sys.modules, "anthropic", _stub_sdk(ProviderLedger()))
    ledger = tmp_path / "ledger.md"
    real = conformance.run_conformance

    def then_lock_the_ledger(*a, **kw):
        report = real(*a, **kw)
        ledger.chmod(0o444)
        return report

    monkeypatch.setattr(conformance, "run_conformance", then_lock_the_ledger)
    args = ("--live", "--drafters", "diagnose", "--trials", "1", "--ledger", str(ledger),
            "--confirm-spend", "5", "--out", str(tmp_path / "runs"))
    try:
        assert _cli(*args) == 1
    finally:
        ledger.chmod(0o644)
    out = capsys.readouterr()
    assert "conformance live: PASS" in out.out
    assert "could not ledger the pass" in out.err and "`bio conformance --live`" in out.err


def test_a_budget_cut_live_pass_exits_nonzero(tmp_path, capsys, monkeypatch):
    """A2: a pass the budget cut short reported PASS and exit 0."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setitem(sys.modules, "anthropic", _stub_sdk(ProviderLedger()))
    from alienbio.suite import conformance

    real = conformance.run_conformance
    monkeypatch.setattr(conformance, "run_conformance", lambda *a, **kw: real(*a, **{**kw, "budget_usd": 0.002}))
    ledger = tmp_path / "ledger.md"
    args = ("--live", "--drafters", "diagnose", "predict", "--trials", "2", "--ledger", str(ledger),
            "--confirm-spend", "5", "--out", str(tmp_path / "runs"))
    assert _cli(*args) == 1
    assert "INCOMPLETE" in capsys.readouterr().out
    (line,) = ledger.read_text().splitlines()
    assert "INCOMPLETE" in line and "1 for budget" in line


@pytest.mark.parametrize(
    "extra",
    [
        ("--max-turns", "1", "--inject", "provider_error"),
        ("--max-turns", "1", "--inject", "probe_vocabulary"),
        ("--token-ceiling", "100000000", "--inject", "runaway_output"),
        ("--inject", "taint"),
    ],
)
def test_cli_an_injection_that_did_not_fire_is_refused(tmp_path, capsys, extra):
    """A5: each of these injected nothing on diagnose (a turn never reached, a
    ceiling never crossed, no hidden id to leak) and still read PASS, exit 0."""
    assert _cli("--drafters", "diagnose", "--trials", "1", "--out", str(tmp_path), *extra) == 2
    out = capsys.readouterr()
    assert "the injection did not fire" in out.err and "INJECTION DID NOT FIRE" in out.out


def test_the_taint_injection_leaks_a_hidden_id_when_the_task_hides_one():
    from alienbio.suite.conformance import _taint_protocol
    from alienbio.suite.dist import Seed

    (plain,) = conformance_arms(["diagnose"])
    assert _taint_protocol(plain, 0) is None  # structural names, nothing hidden
    (withheld,) = _one_arm()
    _world, task = DRAFTERS[withheld.drafter](Seed(0), dict(withheld.dials))
    hidden = sorted(task.setup.get("hidden_ids") or ())
    protocol = _taint_protocol(withheld, 0)
    assert protocol is not None
    if hidden:
        assert hidden[0] in protocol


def test_a_pass_with_no_main_line_call_fails_liveness(tmp_path):
    """A6: a token ceiling below the first prompt aborted every trial before
    any call, and every check passed over nothing."""
    report = _run(tmp_path, token_ceiling=1)
    assert not report.ok and "liveness" in report.failed_checks, "\n".join(report.lines())
