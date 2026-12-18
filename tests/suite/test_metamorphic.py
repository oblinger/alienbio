"""M-Harden.3 (H5) — the metamorphic relations over the catalog zeros.

Every registered relation runs over every scripted ``catalog/experiments``
zero (one baseline run per zero, shared by its relations), and the registry,
the pair comparators and the ``bio verify-relations`` verb are tested for
the breaks they exist to catch."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from alienbio.cli import main
from alienbio.suite.metamorphic import (
    RELATIONS,
    Relation,
    Runs,
    Verdict,
    check,
    compare_stores,
    interrupt,
    probe_identity,
    read_store,
    register,
    resume_identity,
)
from alienbio.suite.spec import agent_kinds_in_play, load_spec

REPO = Path(__file__).resolve().parents[2]
CATALOG = REPO / "catalog" / "experiments"
ZEROS = sorted(p.stem for p in CATALOG.glob("*.yaml") if p.stem != "exp04-first-live")
SMALL = CATALOG / "exp04-zero.yaml"


@pytest.fixture(scope="module")
def runs_for(tmp_path_factory):
    cache: dict[str, Runs] = {}

    def get(name: str) -> Runs:
        if name not in cache:
            cache[name] = Runs(load_spec(CATALOG / f"{name}.yaml"), tmp_path_factory.mktemp(name))
        return cache[name]

    return get


@pytest.mark.parametrize("relation", list(RELATIONS))
@pytest.mark.parametrize("zero", ZEROS)
def test_every_relation_holds_on_every_catalog_zero(zero, relation, runs_for):
    verdict = check(relation, zero, runs_for(zero))
    assert verdict.ok, verdict.line()


#: Every scripted catalog EXAMPLE spec (a live arm is refused by the
#: relations). The sweep covered catalog/experiments only, so grid's
#: trend-commit (keyed on a ``/P0`` suffix) and regulator's first-mover
#: (pulling in lever-id order) broke ``opaque_naming`` unseen.
#: Listed without loading them: a load runs the example's helpers, which
#: register heads and agents, and collection must not do that. The one live
#: example spec is named here; the test asserts the rest are scripted.
LIVE_EXAMPLES = {("agent_loop", "live.yaml")}
EXAMPLES = sorted(
    p for p in (REPO / "catalog" / "examples").glob("*/*.yaml") if (p.parent.name, p.name) not in LIVE_EXAMPLES
)


@pytest.fixture(scope="module")
def example_runs(tmp_path_factory):
    cache: dict[Path, Runs] = {}

    def get(path: Path) -> Runs:
        if path not in cache:
            cache[path] = Runs(load_spec(path), tmp_path_factory.mktemp(path.parent.name))
        return cache[path]

    return get


@pytest.mark.parametrize("relation", list(RELATIONS))
@pytest.mark.parametrize("example", EXAMPLES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_every_relation_holds_on_every_scripted_example(example, relation, example_runs):
    runs = example_runs(example)
    assert "llm" not in agent_kinds_in_play(runs.spec), f"{example} has a live arm: add it to LIVE_EXAMPLES"
    verdict = check(relation, runs.spec, runs)
    assert verdict.ok, verdict.line()


def test_the_registry_holds_the_seven_relations_of_the_proposal():
    assert set(RELATIONS) == {
        "probes", "resume", "opaque_naming", "axis_order", "concurrency", "manifest_round", "score_twice",
    }
    assert RELATIONS["probes"].compare is probe_identity
    assert RELATIONS["resume"].compare is resume_identity


def test_a_taken_name_and_an_unknown_name_refuse(tmp_path):
    with pytest.raises(ValueError, match="already registered"):
        register(dataclasses.replace(RELATIONS["probes"]))
    with pytest.raises(KeyError, match="unknown relation"):
        check("nope", SMALL, tmp_path)


def test_a_live_spec_is_refused_before_anything_runs(tmp_path):
    with pytest.raises(ValueError, match="live model"):
        check("concurrency", CATALOG / "exp04-first-live.yaml", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_compare_stores_names_a_moved_field_and_a_missing_trial():
    a = {("x", 0): {"objective_score": 1.0, "final_state": {"m": 1}}, ("x", 1): {"objective_score": 0.0}}
    b = {("x", 0): {"objective_score": 1.0, "final_state": {"m": 2}}}
    diff = compare_stores(a, b)
    assert diff is not None and "only in the first" in diff and "x#0: final_state" in diff
    assert compare_stores(a, {**b, ("x", 1): {"objective_score": 0.0}}, fields=["objective_score"]) is None


def test_resume_identity_catches_a_resumed_store_that_moved(runs_for, tmp_path):
    full = runs_for("exp04-zero").baseline()
    moved = interrupt(full, tmp_path / "copy", len(read_store(full)))
    lines = (moved / "records.jsonl").read_text().splitlines()
    d = json.loads(lines[-1])
    d["objective_score"] = 0.5 if d["objective_score"] != 0.5 else 0.25
    (moved / "records.jsonl").write_text("\n".join(lines[:-1] + [json.dumps(d)]) + "\n")
    diff = resume_identity(full, moved)
    assert diff is not None and "objective_score" in diff


def test_wall_time_is_the_one_field_a_store_comparison_ignores(runs_for, tmp_path):
    full = runs_for("exp04-zero").baseline()
    copy = interrupt(full, tmp_path / "copy", len(read_store(full)))
    lines = [json.loads(l) for l in (copy / "records.jsonl").read_text().splitlines()]
    for d in lines:
        d["wall_time_s"] = 1e9
    (copy / "records.jsonl").write_text("".join(json.dumps(d) + "\n" for d in lines))
    assert resume_identity(full, copy) is None


def test_probe_identity_catches_a_probe_that_touched_the_transcript():
    off = SimpleNamespace(
        action_log=(), deliberation_trace=(), objective_score=1.0, final_state={"m": 1.0},
        terminal_reason="committed", probes=(),
    )
    on = SimpleNamespace(**{**vars(off), "probes": ("an answer",)})
    assert probe_identity(off, on) is None
    moved = SimpleNamespace(**{**vars(on), "objective_score": 0.0})
    assert "objective_score" in (probe_identity(off, moved) or "")  # type: ignore[arg-type]


def _probe_answering_measure_commit(leak: bool):
    """``measure-commit`` that answers probes; with ``leak`` a probe runs the
    agent's own policy, so the main line loses its measure turn."""
    from alienbio.suite.agent import ScriptedAgent
    from alienbio.suite.agents import _make_measure_commit_policy

    class _Answers(ScriptedAgent):
        def probe(self, text, observation=None):
            if leak:
                self.act(observation)
            return "an answer"

    return lambda spec: (lambda seed, dials: _Answers(_make_measure_commit_policy(), seed=seed))


def test_the_probes_relation_is_vacuous_when_no_agent_answers_a_probe(tmp_path):
    verdict = check("probes", SMALL, tmp_path)
    assert verdict.ok and verdict.vacuous and "answers probes" in verdict.detail


def test_the_probes_relation_holds_for_an_agent_whose_probes_stay_discarded(monkeypatch, tmp_path):
    from alienbio.suite.agents import AGENTS

    monkeypatch.setitem(AGENTS, "measure-commit", _probe_answering_measure_commit(leak=False))
    verdict = check("probes", SMALL, tmp_path)
    assert verdict.ok and not verdict.vacuous and "probe(s) answered" in verdict.detail


def test_the_probes_relation_fails_when_a_probe_reaches_the_transcript(monkeypatch, tmp_path):
    from alienbio.suite.agents import AGENTS

    monkeypatch.setitem(AGENTS, "measure-commit", _probe_answering_measure_commit(leak=True))
    verdict = check("probes", SMALL, tmp_path)
    assert not verdict.ok and "action_log" in verdict.detail


def test_score_twice_catches_a_map_the_store_does_not_reproduce(tmp_path):
    runs = Runs(load_spec(SMALL), tmp_path)
    out = runs.baseline()
    rmap = json.loads((out / "map.json").read_text())
    rmap["tampered"] = True
    (out / "map.json").write_text(json.dumps(rmap))
    verdict = check("score_twice", SMALL, runs)
    assert not verdict.ok and "map.json" in verdict.detail


def test_a_relation_with_nothing_to_vary_passes_as_vacuous(runs_for):
    verdict = check("axis_order", "exp04-zero", runs_for("exp04-zero"))
    assert verdict.ok and verdict.vacuous and "(vacuous)" in verdict.line()


def test_a_registered_relation_runs_through_check(tmp_path):
    def always(spec, runs):
        return Verdict("_always", spec.name, False, "by construction")

    RELATIONS.pop("_always", None)
    register(Relation("_always", "nothing", "nothing", always))
    try:
        assert check("_always", SMALL, tmp_path).detail == "by construction"
    finally:
        RELATIONS.pop("_always")


def test_the_verb_runs_one_relation_and_lists_the_registry(capsys):
    assert main(["verify-relations", "--relation", "manifest_round", str(SMALL)]) == 0
    out = capsys.readouterr()
    assert "ok   manifest_round  exp04-zero" in out.out and "1 of 1 held" in out.err
    assert main(["verify-relations", "--list"]) == 0
    listed = capsys.readouterr().out
    assert all(name in listed for name in RELATIONS)


def test_a_relation_named_twice_runs_once(capsys):
    """``--relation X --relation X`` hit ``FileExistsError`` in X's work
    directory and printed a traceback; the names are deduplicated now."""
    assert main(["verify-relations", "--relation", "manifest_round", "--relation", "manifest_round", str(SMALL)]) == 0
    out = capsys.readouterr()
    assert out.out.count("manifest_round") == 1 and "1 of 1 held" in out.err


def test_a_filesystem_refusal_in_a_relation_is_exit_two(monkeypatch, capsys):
    def denied(spec, runs):
        raise PermissionError("work directory not writable")

    monkeypatch.setitem(RELATIONS, "_denied", Relation("_denied", "x", "y", denied))
    assert main(["verify-relations", "--relation", "_denied", str(SMALL)]) == 2
    assert "not writable" in capsys.readouterr().err


def test_the_verb_refuses_an_unknown_relation_and_a_live_spec(capsys):
    assert main(["verify-relations", "--relation", "nope"]) == 2
    assert main(["verify-relations", "--relation", "concurrency", str(CATALOG / "exp04-first-live.yaml")]) == 2
    assert "live model" in capsys.readouterr().err


def test_the_verb_exits_one_on_a_broken_relation(monkeypatch, capsys):
    def broken(spec, runs):
        return Verdict("_broken", spec.name, False, "broken")

    monkeypatch.setitem(RELATIONS, "_broken", Relation("_broken", "x", "y", broken))
    assert main(["verify-relations", "--relation", "_broken", str(SMALL)]) == 1
    assert "FAIL _broken" in capsys.readouterr().out
