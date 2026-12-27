"""Per-item credit for set-valued json answers, the json shape check, and the
report's compounding read."""

from __future__ import annotations

import dataclasses
import json
import random

import pytest

from alienbio.expr import Env, ExprError, evaluate
from alienbio.expr.yaml_tags import load_text
from alienbio.suite.agent import Commit, ScriptedAgent, Wait
from alienbio.suite.archetypes import identify_pathway
from alienbio.suite.deliberation import DeliberationTrace
from alienbio.suite.dist import Constant, Seed
from alienbio.suite.failure_modes import classify_trial
from alienbio.suite.grade import MalformedAnswer, check_items, grade_answer, score_items
from alienbio.suite.item_score import item_score_lines, item_score_summary
from alienbio.suite.pipeline import build_suite
from alienbio.suite.runner import run
from alienbio.suite.store import record_from_json, record_to_json
from alienbio.suite.trial import TrialRecord
from alienbio.suite.types import (
    Answer,
    AnswerObjective,
    GraderSpec,
    Question,
    SuiteSpec,
    Timeline,
)

ITEMS = {"fields": ["source", "target", "effect"], "label": "effect", "sep": ">"}
KEY = {"a>b": "raises", "b>c": "lowers", "a>d": "raises", "d>c": "raises"}


def _objective(key=KEY, items=ITEMS):
    config = {} if items is None else {"items": items}
    return AnswerObjective(grader=GraderSpec(kind="json", config=config), key=Answer(value=key, kind="json"))


def _score(value, key=KEY, items=ITEMS):
    out = score_items(_objective(key, items), Answer(value=value, kind="json"))
    assert out is not None
    return out


def _grade(value, key=KEY, items=ITEMS):
    objective = _objective(key, items)
    return grade_answer(Answer(value=value, kind="json"), objective.key, objective.grader)


# ---- F1 ---------------------------------------------------------------------


def test_an_item_counts_only_when_every_field_matches():
    # one right, one with the effect wrong, one that is not in the key
    out = _score({"a>b": "raises", "b>c": "raises", "c>d": "raises"})
    assert (out["hits"], out["named"], out["key"]) == (1, 3, 4)
    assert out["f1"] == pytest.approx(2 / 7)
    assert out["precision"] == pytest.approx(1 / 3) and out["recall"] == pytest.approx(1 / 4)
    loose = out["unlabelled"]
    assert out["ignoring"] == "effect" and loose["hits"] == 2
    assert loose["f1"] == pytest.approx(4 / 7)
    assert "malformed" not in out


def test_a_reversed_pair_is_not_the_pair_even_with_the_effect_ignored():
    out = _score({"b>a": "raises"})
    assert out["f1"] == 0.0 and out["unlabelled"]["f1"] == 0.0


def test_the_right_answer_scores_one_and_every_effect_wrong_scores_one_loosely():
    assert _score(dict(KEY))["f1"] == 1.0
    flipped = _score({k: "lowers" if v == "raises" else "raises" for k, v in KEY.items()})
    assert flipped["f1"] == 0.0 and flipped["unlabelled"]["f1"] == 1.0


@pytest.mark.parametrize("value", [{}, [], None, ""])
def test_an_empty_answer_scores_zero(value):
    out = _score(value)
    assert (out["f1"], out["precision"], out["recall"], out["named"]) == (0.0, 0.0, 0.0, 0)


def test_no_commit_scores_zero_even_against_an_empty_key():
    assert score_items(_objective(), None)["f1"] == 0.0
    assert score_items(_objective(key={}), None)["f1"] == 0.0
    assert _score({}, key={})["f1"] == 1.0  # nothing to name, and nothing named


def test_list_items_in_each_spelling_and_duplicates_count_once():
    key = [["a", "b", "raises"], ["b", "c", "lowers"]]
    for item in (["a", "b", "raises"], {"source": "a", "target": "b", "effect": "raises"}, "a>b>raises"):
        out = _score([item, item], key=key)
        assert (out["hits"], out["named"], out["key"]) == (1, 1, 2)
        assert out["f1"] == pytest.approx(2 / 3)
    # one pair under both labels: two items, one loose item
    both = _score([["a", "b", "raises"], ["a", "b", "lowers"]], key=key)
    assert (both["hits"], both["named"]) == (1, 2)
    assert (both["unlabelled"]["hits"], both["unlabelled"]["named"]) == (1, 1)


def test_without_a_label_there_is_no_second_read():
    out = _score([["a", "b"]], key=[["a", "b"], ["b", "c"]], items={"fields": ["source", "target"]})
    assert out["f1"] == pytest.approx(2 / 3) and "unlabelled" not in out and "ignoring" not in out


def test_an_undeclared_grader_has_no_item_score():
    assert score_items(_objective(items=None), Answer(value=KEY, kind="json")) is None


def test_the_foils_lines_on_synthetic_networks():
    """What the F1 of a partial reader looks like. On random signed acyclic
    networks: naming every pool a pull moves (the closure) recalls the whole
    key and is wrong only by excess; explaining every passed-on effect away
    (the reduction) is never wrong, only short. Both can score high while
    the whole answer is wrong — F1 means something only above those lines."""
    rng = random.Random(0)
    short = excess = 0
    for _ in range(40):
        nodes = [f"m{i}" for i in range(8)]
        edges = {(a, b) for i, a in enumerate(nodes) for b in nodes[i + 1:] if rng.random() < 0.3} or {("m0", "m1")}
        reach = set(edges)
        for _hop in nodes:
            reach |= {(a, d) for a, b in reach for c, d in reach if b == c}
        reduced = {(a, d) for a, d in edges if not any((a, b) in reach and (b, d) in reach for b in nodes)}
        key = {f"{a}>{b}": rng.choice(("raises", "lowers")) for a, b in edges}
        closure = _score({f"{a}>{b}": key.get(f"{a}>{b}", "raises") for a, b in reach}, key=key)
        reduction = _score({f"{a}>{b}": key[f"{a}>{b}"] for a, b in reduced}, key=key)
        assert closure["recall"] == 1.0
        assert closure["f1"] == pytest.approx(2 * len(edges) / (len(reach) + len(edges)))
        assert reduction["precision"] == 1.0
        assert reduction["f1"] == pytest.approx(2 * len(reduced) / (len(reduced) + len(edges)))
        assert (closure["f1"] == 1.0) == (reach == edges) and (reduction["f1"] == 1.0) == (reduced == edges)
        excess += closure["f1"] < 1.0
        short += 0.5 < reduction["f1"] < 1.0
    assert excess > 20 and short > 20


# ---- the shape check ----------------------------------------------------------


@pytest.mark.parametrize(
    "key,value,got",
    [
        ({"a": 1}, "a is 1", "string"),
        ({"a": 1}, ["a", 1], "list"),
        ([["a", "b"]], "a>b", "string"),
        ([["a", "b"]], {"a": "b"}, "mapping"),
        ("m0", 3, "number"),
        (3, "3", "string"),
        (3, False, "bool"),
        (True, "yes", "string"),
    ],
)
def test_a_json_answer_of_another_type_is_malformed_not_a_silent_zero(key, value, got):
    with pytest.raises(MalformedAnswer, match=f"got {got}"):
        _grade(value, key=key, items=None)


@pytest.mark.parametrize("value", [[], {}, "", None])
def test_an_empty_json_answer_is_an_abstention_not_malformed(value):
    assert _grade(value, items=None) == 0.0


def test_a_well_shaped_wrong_json_answer_stays_a_plain_zero():
    assert _grade({"a>b": "raises"}, items=None) == 0.0
    assert _grade({"nested": ["anything"]}, items=None) == 0.0
    assert _grade(1, key=True, items=None) == 1.0  # equality is read first, as before


def test_with_items_declared_an_entry_of_another_shape_is_malformed_and_scores_as_a_wrong_item():
    value = {"a>b": "raises", "b to c": "lowers"}
    with pytest.raises(MalformedAnswer, match="b to c"):
        _grade(value)
    out = _score(value)
    assert (out["hits"], out["named"], out["malformed"]) == (1, 2, 1)
    assert out["f1"] == pytest.approx(2 / 6) and out["unlabelled"]["named"] == 2
    # the container itself wrong: nothing is read out of it
    assert _score([["a", "b", "raises"]])["f1"] == 0.0 and _score("a>b")["f1"] == 0.0
    assert _score([["a", ["b"], "raises"]], key=[["a", "b", "raises"]])["malformed"] == 1


# ---- the declaration ------------------------------------------------------------


@pytest.mark.parametrize(
    "items,match",
    [
        ("edges", "mapping of fields"),
        ({"fields": ["a"], "colour": 1}, "mapping of fields"),
        ({"fields": []}, "distinct field names"),
        ({"fields": ["a", "a"]}, "distinct field names"),
        ({"fields": ["a", "b"], "label": "c"}, "items.label"),
        ({"fields": ["a"], "label": "a"}, "items.label"),
        ({"fields": ["a", "b"], "sep": ""}, "items.sep"),
    ],
)
def test_a_bad_declaration_refuses(items, match):
    with pytest.raises(ValueError, match=match):
        check_items(_objective(items=items))


def test_a_declaration_the_key_does_not_fit_refuses():
    with pytest.raises(ValueError, match="does not fit"):
        check_items(_objective(items={"fields": ["source", "target", "effect"]}))  # no sep: 'a>b' stays whole
    with pytest.raises(ValueError, match="mapping or list key"):
        check_items(_objective(key="m0"))
    with pytest.raises(ValueError, match="kind 'json' only"):
        check_items(AnswerObjective(grader=GraderSpec("node_set", {"items": ITEMS}), key=Answer(["a"], "node_set")))
    check_items(_objective())


def test_the_grader_head_carries_the_declaration_and_refuses_a_bad_one_at_load():
    env = Env.standard(seed=0)
    text = "g: !grader {kind: json, items: {fields: [source, target, effect], label: effect, sep: '>'}}"
    spec = evaluate(load_text(text), env)["g"]
    assert spec == GraderSpec(kind="json", config={"items": ITEMS})
    with pytest.raises(ExprError, match="items.label"):
        evaluate(load_text("g: !grader {kind: json, items: {fields: [a, b], label: c}}"), env)


# ---- on the record ----------------------------------------------------------------


def _trial(value, *, items=ITEMS, commit=True):
    suite = build_suite(SuiteSpec(archetype_mix=Constant(identify_pathway(pathway_length=3))), Seed(1), n_tasks=1, distractor_count=1)
    world = suite.worlds[0]
    task = dataclasses.replace(
        suite.tasks[0], objective=_objective(items=items), question=Question(structured={"ask": "?"}, kind="json")
    )
    policy = (Commit(answer=Answer(value=value, kind="json")),) if commit else (Wait(duration=1.0), Wait(duration=1.0))
    return run(world, task, ScriptedAgent(policy, seed=Seed(0)), {}, Seed(1), max_turns=2)


def test_the_record_carries_the_item_score_beside_the_objective_and_round_trips():
    record = _trial({"a>b": "raises", "b>c": "lowers"})
    assert record.objective_score == 0.0 and record.grade_error is None
    assert record.item_score["f1"] == pytest.approx(2 / 3)
    line = json.loads(json.dumps(record_to_json(record, "all", 0)))
    assert record_from_json(line).item_score == record.item_score


def test_no_commit_and_a_wrong_shape_score_zero_on_the_record():
    waited = _trial(None, commit=False)
    assert waited.terminal_reason == "max_turns" and waited.item_score["f1"] == 0.0
    text = _trial("a>b raises")
    assert text.objective_score == 0.0 and "got string" in text.grade_error
    assert text.item_score["f1"] == 0.0 and classify_trial(text) == "malformed_answer"


def test_an_undeclared_record_line_has_no_item_score():
    record = _trial(dict(KEY), items=None)
    assert record.objective_score == 1.0 and record.item_score is None
    assert "item_score" not in record_to_json(record, "all", 0)


def test_a_bad_declaration_refuses_before_the_agent_acts():
    with pytest.raises(ValueError, match="does not fit"):
        _trial(dict(KEY), items={"fields": ["source", "target", "effect"]})


# ---- the bucket read ----------------------------------------------------------------


def _record(hits, named, key, *, error="", scored=True, **dials):
    def six(h):
        return {"f1": 2 * h / (named + key), "precision": h / named, "recall": h / key, "hits": h, "named": named, "key": key}

    return TrialRecord(
        task_id="w", condition_key=tuple(sorted(dials.items())), final_timeline=Timeline(times=(), states=()),
        deliberation_trace=DeliberationTrace(steps=()), action_log=(), error=error,
        objective_score=1.0 if hits == named == key else 0.0,
        item_score={**six(hits), "ignoring": "effect", "unlabelled": six(min(named, key))} if scored else None,
    )


def test_the_prediction_is_the_pooled_accuracy_raised_to_each_trials_size():
    records = [_record(2, 2, 2, n=1), _record(3, 4, 4, n=1), _record(0, 1, 4, n=1, error="X: boom")]
    (key, cell), = item_score_summary(records).items()
    assert key == (("n", 1),) and cell.n == 2  # the error record is left out
    assert cell.accuracy == pytest.approx(5 / 6) and cell.precision == pytest.approx(5 / 6)
    assert cell.predicted == pytest.approx(((5 / 6) ** 2 + (5 / 6) ** 4) / 2)
    assert cell.observed == 0.5 and cell.observed_ci[0] < 0.5 < cell.observed_ci[1]
    assert cell.mean_f1 == pytest.approx((1.0 + 0.75) / 2) and cell.mean_f1_unlabelled == 1.0


def test_constant_per_item_accuracy_is_recovered_and_predicts_the_whole_answer():
    rng = random.Random(1)
    records = []
    for size in (3, 18):
        for _ in range(600):
            records.append(_record(sum(rng.random() < 0.97 for _ in range(size)), size, size, size=size))
    cells = {dict(k)["size"]: c for k, c in item_score_summary(records).items()}
    for size, want in ((3, 0.97**3), (18, 0.97**18)):
        assert cells[size].predicted == pytest.approx(want, abs=0.06)
        assert cells[size].observed == pytest.approx(cells[size].predicted, abs=0.06)


def test_the_report_section_appears_only_for_runs_that_carry_the_score():
    def label(key):
        return "&".join(f"{k}={v}" for k, v in key)

    text = "\n".join(item_score_lines([_record(3, 4, 4, n=1)], label))
    assert "F1_loose ignores: effect" in text and "n=1" in text and "0.750" in text and "0.316" in text
    assert item_score_lines([_record(3, 4, 4, scored=False, n=1)], label) == []
