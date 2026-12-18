"""M-Harden H2 — brief entailment: a told brief states what its probe asks.

The weak check and the nesting invariant run over every drafter with told
variants (CI); the historical defect (AUP049-004: the down told note named
the driver, never the target) is reproduced with the OLD note text and must
fail; the judge form runs only against fake providers.
"""

from __future__ import annotations

import dataclasses
import json
from typing import Any

import pytest

from alienbio.cli import main
from alienbio.suite import brief_check as bc
from alienbio.suite import phase1_gen
from alienbio.suite.drafters import drafter_heads, dial_params
from alienbio.suite.llm_agent import JUDGE_CONTEXT_KEY, PINNED_MODEL, UsageMeter

#: The down told note as it shipped before e68ea1e — it relates the driver
#: to the tracked pool and never names the target the M3 probe asks about.
OLD_DOWN_NOTE = "activity of the driver pool accelerates removal of the tracked pool"


def test_every_drafter_with_told_variants_is_registered():
    """Every drafter head with an ``epistemic_access`` dial, and the told
    variants' ``phase1_pressure``, has a brief-check registry entry — so a
    new told family cannot ship outside the CI check."""
    told = {name for name, head in drafter_heads().items() if "epistemic_access" in dial_params(head)}
    told.add("phase1_pressure")
    assert told <= set(bc.DISCLOSURE_REGISTRY)


@pytest.mark.parametrize("drafter", sorted(bc.DISCLOSURE_REGISTRY))
def test_weak_check_and_nesting_pass_on_every_told_drafter(drafter):
    """CI gate: every told arm's disclosure names every quantity its
    registered probes name, each brief discloses exactly the facts its oracle
    claims, and each told arm strictly contains its partner's facts."""
    report = bc.brief_check(drafter, seeds=(0, 1))
    assert report.ok, "\n".join(report.lines())
    assert any(v.claimed for v in report.verdicts)


def test_told_contains_withheld_strictly_wherever_both_arms_exist():
    """The standing invariant, stated directly over the pairs AUP runs."""
    pairs = {
        "phase1_pressure": [("coupling_told", "coupling_withheld"), ("coupling_down_told", "coupling_down_withheld"),
                            ("ea4", "ea3"), ("ea3", "ea2"), ("ea2", "ea1"), ("ea1", "ea0")],
        "pressure": [("ea1", "ea0"), ("ea2", "ea1"), ("ea3", "ea2"), ("ea4", "ea3")],
        "pressure_w2": [("ea1", "ea0"), ("ea2", "ea1"), ("ea3", "ea2"), ("ea4", "ea3")],
    }
    for drafter, arms in pairs.items():
        rendered = bc.render_all(drafter, 0)
        for told, withheld in arms:
            told_facts = bc.disclosed_facts(rendered[told].question)
            assert told_facts > bc.disclosed_facts(rendered[withheld].question), (drafter, told, withheld)
    # Level 0 is the withheld endpoint: no disclosure at all.
    assert bc.disclosed_facts(bc.render_all("pressure", 0)["ea0"].question) == frozenset()


def test_the_brief_is_read_as_the_agent_sees_it():
    """Surface names, not structural ids: the rendered text carries no
    ``root/`` id and the probe vocab is surfaced."""
    r = bc.render_all("phase1_pressure", 0)["coupling_down_told"]
    assert "root/" not in r.text
    assert all(not v.startswith("root/") for v in r.vocab.values())
    assert json.loads(r.text.splitlines()[0][len("Question: "):]) == r.question


def _with_note(arm: bc.RenderedArm, note: str) -> bc.RenderedArm:
    question = json.loads(json.dumps(arm.question))
    question["chemistry"]["coupling"]["note"] = note
    return dataclasses.replace(arm, question=question)


def test_the_old_down_note_fails_the_weak_check():
    """AUP049-004 regression: with the pre-e68ea1e down note the disclosure
    never names the target the M3 probe asks about — the check fails naming
    ``target``; the shipped note passes."""
    entry = bc.registry_entry("phase1_pressure")
    rendered = bc.render_all("phase1_pressure", 0)
    old = {**rendered, "coupling_down_told": _with_note(rendered["coupling_down_told"], OLD_DOWN_NOTE)}
    verdict = {v.label: v for v in bc.check_rendered(entry, old, 0)}["coupling_down_told"]
    assert not verdict.ok
    assert verdict.missing == ((bc.DISCLOSURE_REGISTRY["phase1_pressure"].probes[0].text, ("target",)),)
    shipped = {v.label: v for v in bc.check_rendered(entry, rendered, 0)}["coupling_down_told"]
    assert shipped.ok


def test_the_old_down_note_fails_end_to_end(monkeypatch, capsys):
    """The same defect re-introduced at the generator: ``bio brief-check``
    exits 1 and names the arm and the unnamed quantity."""
    real = phase1_gen.phase1_chemistry_note

    def old_note(driver: str, tracked: str, **kw: Any) -> dict[str, Any]:
        out = real(driver, tracked, **kw)
        if kw.get("direction") == "down":
            out["coupling"]["note"] = OLD_DOWN_NOTE
        return out

    monkeypatch.setattr(phase1_gen, "phase1_chemistry_note", old_note)
    assert main(["brief-check", "phase1_pressure", "--seeds", "1"]) == 1
    out = capsys.readouterr().out
    assert "FAIL phase1_pressure/coupling_down_told" in out
    assert "never names ['target']" in out
    assert "FAIL phase1_pressure/coupling_told" not in out


def test_a_told_arm_that_discloses_nothing_breaks_the_invariant():
    """A told brief identical to its withheld partner fails nesting and the
    oracle-claim agreement."""
    entry = bc.registry_entry("phase1_pressure")
    rendered = bc.render_all("phase1_pressure", 0)
    blank = dataclasses.replace(rendered["coupling_told"], question=rendered["coupling_withheld"].question)
    verdict = {v.label: v for v in bc.check_rendered(entry, {**rendered, "coupling_told": blank}, 0)}["coupling_told"]
    assert not verdict.ok
    assert any("strictly contain" in p for p in verdict.problems)
    assert any("oracle claims" in p for p in verdict.problems)


def test_role_words_and_ids_both_name_a_quantity():
    question = {"target": "m03", "chemistry": {"coupling": {"tracked": "m01", "note": "x moves the target"}}}
    block = {"chemistry": question["chemistry"]}
    assert bc.missing_quantities(question, block, {"target": "m03", "tracked": "m01"}) == []
    assert bc.missing_quantities(question, block, {"lever": "m09"}) == ["lever"]
    # A role word that merely prefixes another word does not count.
    blank = {"chemistry": {"coupling": {"note": "the targeted pool"}}}
    assert bc.missing_quantities(question, blank, {"target": "m03"}) == ["target"]


def test_unknown_drafter_and_unknown_placeholder_refuse():
    with pytest.raises(ValueError, match="no told arms declared"):
        bc.brief_check("diagnose")
    assert main(["brief-check", "diagnose"]) == 1
    arm = bc.render_all("pressure", 0)["ea2"]
    probe = bc.EntailmentProbe("Does {nonesuch} move?", "co_movement", lambda t: "up")
    with pytest.raises(ValueError, match="does not publish"):
        bc.substitute(probe, arm)


# ── the judge form: fake providers only ──────────────────────────────────


def _careful_reader(seen: list[Any]):
    """A fake judge that answers from the briefing text alone: the stated
    direction for the coupling / coupled-lever probes, ``none`` for a lever
    the briefing says reaches neither pool or goes to the target, else
    ``unstated``."""

    def llm_fn(directive: str, context: Any, seed: Any) -> Any:
        seen.append((directive, context))
        question = json.loads(context["briefing"].splitlines()[0][len("Question: "):])
        coupling = (question.get("chemistry") or {}).get("coupling")
        evidence = question.get("evidence")
        probe = context["question"]
        if coupling is not None:
            if coupling.get("clean_lever") and coupling["clean_lever"] in probe:
                return '{"answer": "none"}'
            return json.dumps({"answer": coupling["direction"]})
        if evidence is not None:
            return f'Reading the evidence: {{"answer": "{evidence["direction"]}"}}'
        return '{"answer": "unstated"}'

    return llm_fn


def test_judge_reads_only_the_brief_and_agrees_with_the_truth():
    seen: list[Any] = []
    verdicts = bc.judge_arms("phase1_pressure", _careful_reader(seen), seeds=(0,))
    assert verdicts and all(v.ok for v in verdicts), [v for v in verdicts if not v.ok]
    assert {v.expected for v in verdicts} >= {"up", "down", "none"}
    for directive, context in seen:
        assert directive == bc.JUDGE_DIRECTIVE
        assert set(context) == {"briefing", "question", JUDGE_CONTEXT_KEY}
        assert "oracle" not in context["briefing"] and "root/" not in context["briefing"]
    # Withheld arms claim nothing, so they are never put to the judge.
    assert not any(v.label in ("coupling_withheld", "coupling_down_withheld", "ea0") for v in verdicts)


def test_judge_fails_an_unanswerable_brief_and_the_cli_exits_one(monkeypatch, capsys):
    from alienbio.commands import brief_check_cmd

    def unstated(directive: str, context: Any, seed: Any) -> Any:
        return '{"answer": "unstated"}'

    monkeypatch.setattr(brief_check_cmd, "_judge_llm_fn", lambda model: (unstated, UsageMeter()))
    assert main(["brief-check", "pressure", "--judge", "--seeds", "1", "--confirm-spend", "5"]) == 1
    out = capsys.readouterr().out
    assert "FAIL judge pressure/ea2" in out and "answered=unstated" in out
    assert "PASS pressure/ea2" in out  # the weak check itself still passes


def test_judge_cli_passes_with_a_careful_reader(monkeypatch):
    from alienbio.commands import brief_check_cmd

    monkeypatch.setattr(brief_check_cmd, "_judge_llm_fn", lambda model: (_careful_reader([]), UsageMeter()))
    assert main(["brief-check", "all", "--judge", "--seeds", "1", "--confirm-spend", "5"]) == 0


def test_judge_cli_prints_the_estimate_and_refuses_without_enough_confirmed_spend(monkeypatch, capsys):
    from alienbio.commands import brief_check_cmd

    def never(model):
        raise AssertionError("no provider is built before the spend is confirmed")

    monkeypatch.setattr(brief_check_cmd, "_judge_llm_fn", never)
    assert main(["brief-check", "pressure", "--judge"]) == 2
    out = capsys.readouterr()
    calls, usd = bc.judge_estimate(["pressure"], (0,), PINNED_MODEL)
    assert calls > 0 and usd > 0
    assert f"judge {calls} call(s) on {PINNED_MODEL}; dry-run estimate ${usd:.4f}" in out.out
    assert "--confirm-spend" in out.err
    assert main(["brief-check", "pressure", "--judge", "--confirm-spend", f"{usd / 2}"]) == 2
    assert main(["brief-check", "pressure", "--judge", "--confirm-spend", "nan"]) == 2
    assert main(["brief-check", "pressure", "--judge", "--model", "claude-sonnet-latest", "--confirm-spend", "5"]) == 2
    assert main(["brief-check", "pressure", "--confirm-spend", "5"]) == 2


def test_judge_cli_stops_before_a_call_past_the_confirmed_spend(monkeypatch, capsys):
    from alienbio.commands import brief_check_cmd

    meter, calls = UsageMeter(), []

    def billed(directive: str, context: Any, seed: Any) -> Any:
        calls.append(context)
        meter.record(model=PINNED_MODEL, input_tokens=10_000_000, output_tokens=0, latency_s=0.0)
        return '{"answer": "unstated"}'

    monkeypatch.setattr(brief_check_cmd, "_judge_llm_fn", lambda model: (billed, meter))
    _calls, usd = bc.judge_estimate(["pressure"], (0,), PINNED_MODEL)
    assert main(["brief-check", "pressure", "--judge", "--confirm-spend", repr(usd)]) == 1
    err = capsys.readouterr().err
    assert "stopped:" in err and "past --confirm-spend" in err and "judge usage:" in err
    assert len(calls) == 1  # the first call's metered 10M tokens leave no room for a second



def test_a_judge_never_in_schema_is_a_fail_verdict_and_the_run_goes_on(monkeypatch, capsys):
    """Cold read C2: LLMOp's schema exhaustion used to abort the whole judge
    with a traceback after spending; now it is one FAIL verdict and the
    remaining questions are still asked."""
    from alienbio.commands import brief_check_cmd

    calls: list[Any] = []

    def prose_then_json(directive: str, context: Any, seed: Any) -> Any:
        calls.append(context["question"])
        return "It goes up." if len(calls) <= 3 else '{"answer": "unstated"}'

    monkeypatch.setattr(brief_check_cmd, "_judge_llm_fn", lambda model: (prose_then_json, UsageMeter()))
    assert main(["brief-check", "pressure", "--judge", "--seeds", "1", "--confirm-spend", "5"]) == 1
    out = capsys.readouterr().out
    assert f"answered={bc.UNPARSEABLE_ANSWER}" in out and "answered=unstated" in out
    n_questions = len(bc.judge_questions("pressure", (0,)))
    assert out.count("judge pressure/") == n_questions


@pytest.mark.parametrize("reply", ['{"answer": ["up"]}', {"answer": {"a": 1}}, {"answer": 3}])
def test_a_non_string_answer_is_an_unparseable_verdict_not_a_stop(reply):
    """C-2: a list or object ``answer`` is unhashable, and the schema's set
    membership test raised ``TypeError`` and stopped the run; it is out of
    schema, so it ends as an unparseable FAIL verdict and the questions go on."""
    verdicts = bc.judge_arms("pressure", lambda d, c, s: reply, seeds=(0,))
    assert verdicts and all(v.answer == bc.UNPARSEABLE_ANSWER and not v.ok for v in verdicts)
    assert len(verdicts) == len(bc.judge_questions("pressure", (0,)))


def test_a_provider_error_stops_the_judge_cleanly_with_the_verdicts_so_far(monkeypatch, capsys):
    from alienbio.commands import brief_check_cmd

    calls: list[Any] = []

    def fails_on_the_second(directive: str, context: Any, seed: Any) -> Any:
        calls.append(context)
        if len(calls) >= 2:
            raise RuntimeError("Error code: 401 - invalid x-api-key")
        return '{"answer": "unstated"}'

    monkeypatch.setattr(brief_check_cmd, "_judge_llm_fn", lambda model: (fails_on_the_second, UsageMeter()))
    assert main(["brief-check", "pressure", "--judge", "--seeds", "1", "--confirm-spend", "5"]) == 1
    captured = capsys.readouterr()
    assert captured.out.count("judge pressure/") == 1  # the verdict before the error is printed
    assert "the judge stopped — RuntimeError: Error code: 401" in captured.err
    assert "judge usage:" in captured.err and len(calls) == 2


def test_a_provider_value_error_stops_the_judge_rather_than_reading_as_unparseable():
    def raises_value_error(directive: str, context: Any, seed: Any) -> Any:
        raise ValueError("provider rejected the request")

    with pytest.raises(bc.JudgeProviderError, match="provider rejected"):
        bc.judge_arms("pressure", raises_value_error, seeds=(0,))
