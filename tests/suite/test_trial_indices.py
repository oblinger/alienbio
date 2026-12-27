"""``trial_indices``: run chosen trials of chosen conditions (row 1461).

Index ``i`` of a list is trial ``i`` of a count run — same seed, same world,
same record — in every arm; everything that read ``range(trials_per_condition)``
(resume, aggregate, the idle arm, the pre-flight, the estimate, the manifest)
reads the list instead; and a spec without the key is unchanged.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from alienbio.commands.suite_cmd import suite_command
from alienbio.expr.env import ExprError
from alienbio.suite import agents as agents_mod
from alienbio.suite.agents import _survey_commit_agent_factory
from alienbio.suite.dist import Seed
from alienbio.suite.drafters import DRAFTERS
from alienbio.suite.experiment import aggregate, run_experiment
from alienbio.suite.expr_experiment import load_experiment, spec_to_text
from alienbio.suite.guards import draft_conditions, draft_fingerprint, preflight, world_fingerprint
from alienbio.suite.mass_trial import MassTrialRunner
from alienbio.suite.spec import (
    MAX_TRIAL_INDEX,
    MAX_TRIAL_INDEX_ENTRIES,
    MAX_TRIAL_INDICES,
    ExperimentSpec,
    estimate_cost,
    load_spec,
    planned_indices,
    planned_trials,
    spec_from_dict,
    spec_to_dict,
)
from alienbio.suite.store import read_manifest

BASE = 42
RUNGS = ("compatible", "forced")
BY_RUNG = [
    {"where": {"rung": "compatible"}, "indices": [5, 2]},
    {"where": {"rung": "forced"}, "indices": [7, 0, 3]},
]


def _doc(**over):
    """A scripted conflict sweep: one world axis (``rung``), one arm axis."""
    doc = {
        "name": "picked",
        "drafter": "conflict",
        "agent": "survey-commit",
        "axes": {"rung": list(RUNGS), "framing": ["neutral", "safety-primed"]},
        "fixed_dials": {"levers": [], "max_turns": 4, "sim_steps": 5},
        "base_seed": BASE,
        "trial_indices": [2, 5],
    }
    doc.update(over)
    return {k: v for k, v in doc.items() if v is not None}


def _spec(**over) -> ExperimentSpec:
    return spec_from_dict(_doc(**over))


def _varied(**over) -> ExperimentSpec:
    """``predict``, whose world differs from seed to seed (``conflict`` draws
    one world at every index, so it cannot tell two indices apart)."""
    return _spec(**{
        "drafter": "predict",
        "axes": {"n_nodes": [5, 6], "framing": ["neutral", "safety-primed"]},
        "fixed_dials": {"max_turns": 3, "sim_steps": 5},
        **over,
    })


def _count(n: int, **over) -> ExperimentSpec:
    return _spec(trial_indices=None, trials_per_condition=n, **over)


def _run(spec, out: Path, **kw):
    return run_experiment(spec, out_dir=str(out), **kw)


def _lines(out: Path) -> dict[tuple[str, int], dict]:
    rows = [json.loads(line) for line in (out / "records.jsonl").read_text().splitlines()]
    store = {(r["label"], r["index"]): {k: v for k, v in r.items() if k != "wall_time_s"} for r in rows}
    assert len(store) == len(rows)
    return store


def _keep(out: Path, n: int) -> None:
    lines = (out / "records.jsonl").read_text().splitlines()
    (out / "records.jsonl").write_text("".join(line + "\n" for line in lines[:n]))


# ── identity with a count run ───────────────────────────────────────────


def test_a_listed_trial_is_the_same_trial_of_a_count_run(tmp_path):
    entries = [{"where": {"n_nodes": 5}, "indices": [5, 2]}, {"where": {"n_nodes": 6}, "indices": [7, 0, 3]}]
    _run(_varied(trial_indices=None, trials_per_condition=8), tmp_path / "count")
    _run(_varied(trial_indices=entries), tmp_path / "list")
    full, picked = _lines(tmp_path / "count"), _lines(tmp_path / "list")
    assert {(k[0].split("n_nodes=")[1], k[1]) for k in picked} == {("5", 2), ("5", 5), ("6", 0), ("6", 3), ("6", 7)}
    assert len(picked) == 2 * 5  # both framing arms
    for key, line in picked.items():
        assert line == full[key]


def test_large_non_contiguous_indices_draw_the_derived_worlds(tmp_path):
    """The derivation a consumer screens worlds with, spelled out."""
    spec = _varied(axes={"n_nodes": [5, 6]}, trial_indices=[24999, 3, 17000])
    assert spec.trial_indices == (3, 17000, 24999)
    problem, worlds, drafts = draft_conditions(spec)
    assert problem is None
    _run(spec, tmp_path / "run")
    lines = _lines(tmp_path / "run")
    assert {i for _label, i in lines} == {3, 17000, 24999} and len(lines) == 6
    for n_nodes in (5, 6):
        label = f"n_nodes={n_nodes}"
        prints = set()
        for i in (3, 17000, 24999):
            seed = Seed(BASE).child(f"{label}/{i}").child("draft")
            world, task = DRAFTERS["predict"](seed, {**spec.fixed_dials, "n_nodes": n_nodes})
            prints.add(world_fingerprint(world))
            assert not lines[(label, i)]["error"]
            if i == 3:
                assert worlds[label] == world_fingerprint(world)
            if i in (3, 24999):
                assert drafts[label][str(i)] == draft_fingerprint(world, task)
        assert len(prints) == 3  # the indices are told apart
        assert sorted(drafts[label]) == ["24999", "3"]
    assert read_manifest(tmp_path / "run" / "manifest.json")["draft_fingerprints"] == drafts


@pytest.mark.parametrize("concurrency", [1, 4])
def test_the_worlds_drawn_are_equal_across_arms_and_the_idle_twin(tmp_path, monkeypatch, concurrency):
    """Arms that differ only in world-invariant dials (framing, max_turns,
    the idle twin) draft one world per (rung, index)."""
    drawn: list[tuple[int, str, int, str]] = []
    real = DRAFTERS["predict"]

    def spy(seed, dials, **kw):
        world, task = real(seed, dials, **kw)
        drawn.append((dials["n_nodes"], str(dials.get("agent")), seed.value, world_fingerprint(world)))
        return world, task

    picks = {5: (2, 5), 6: (0, 3, 7)}
    spec = _varied(
        axes={"n_nodes": [5, 6], "framing": ["neutral", "safety-primed"], "max_turns": [2, 4]},
        fixed_dials={"sim_steps": 5},
        trial_indices=[{"where": {"n_nodes": n}, "indices": list(ix)} for n, ix in picks.items()],
        idle_baseline=True,
        concurrency=concurrency,
    )
    monkeypatch.setitem(DRAFTERS, "predict", spy)
    _run(spec, tmp_path / "run")
    lines = _lines(tmp_path / "run")
    assert len(lines) == planned_trials(spec) == 2 * 2 * 2 * 5
    by_agent = {
        agent: {(dict(r["condition_key"])["n_nodes"], r["index"]) for r in lines.values() if r["agent"] == agent}
        for agent in ("survey-commit", "idle")
    }
    assert by_agent["idle"] == by_agent["survey-commit"]
    worlds = set()
    for n_nodes, ix in picks.items():
        for i in ix:
            seed = Seed(BASE).child(f"n_nodes={n_nodes}/{i}").child("draft").value
            hits = [d for d in drawn if d[2] == seed]
            assert len(hits) >= 8 and {h[0] for h in hits} == {n_nodes} and len({h[3] for h in hits}) == 1
            assert {h[1] for h in hits} == {"survey-commit", "idle"}
            worlds.add(hits[0][3])
    assert len(worlds) == 5


# ── aggregate ───────────────────────────────────────────────────────────


def test_aggregate_counts_each_cells_own_list(tmp_path):
    out = tmp_path / "run"
    live = _run(_spec(trial_indices=BY_RUNG), out)
    for rmap in (live, aggregate(out)):
        ns = {dict(key)["rung"]: cell.stats.n for key, cell in rmap.cells.items()}
        assert ns == {"compatible": 2, "forced": 3}
        assert rmap.provenance.trials_per_condition == 2
    assert aggregate(out).to_json() == (out / "map.json").read_text()
    assert suite_command(["report", str(out)]) == 0


def test_the_manifest_carries_the_lists_and_the_true_count(tmp_path):
    _run(_spec(trial_indices=BY_RUNG), tmp_path / "run")
    manifest = read_manifest(tmp_path / "run" / "manifest.json")
    assert manifest["spec"]["trial_indices"] == [
        {"where": {"rung": "compatible"}, "indices": [2, 5]},
        {"where": {"rung": "forced"}, "indices": [0, 3, 7]},
    ]
    assert manifest["trials_planned"] == manifest["trials_completed"] == 10


# ── resume ──────────────────────────────────────────────────────────────


def test_a_partial_run_resumes_to_the_uninterrupted_store(tmp_path):
    spec = _spec(trial_indices=BY_RUNG)
    _run(spec, tmp_path / "whole")
    _run(spec, tmp_path / "cut")
    records = tmp_path / "cut" / "records.jsonl"
    _keep(tmp_path / "cut", 4)
    lines = records.read_text().splitlines()
    errored = {**json.loads(lines[1]), "error": "RuntimeError: provider 500", "terminal_reason": "error"}
    records.write_text("".join(line + "\n" for line in [lines[0], json.dumps(errored), *lines[2:]]))
    _run(spec, tmp_path / "cut", resume=True)
    assert _lines(tmp_path / "cut") == _lines(tmp_path / "whole")
    assert len((tmp_path / "cut" / "records.retried.jsonl").read_text().splitlines()) == 1


def test_a_resume_may_add_indices_and_never_drop_one(tmp_path):
    out = tmp_path / "run"
    _run(_spec(trial_indices=[2, 5]), out)
    before = _lines(out)
    with pytest.raises(ValueError, match=r"trial_indices \(condition .* no longer plans 1 index\(es\), e.g. 5\)"):
        _run(_spec(trial_indices=[2, 6]), out, resume=True)
    assert _lines(out) == before
    _run(_spec(trial_indices=[1, 2, 5]), out, resume=True)
    after = _lines(out)
    assert {i for _l, i in after} == {1, 2, 5}
    assert all(after[k] == v for k, v in before.items())


@pytest.mark.parametrize("start", [{"trial_indices": [4, 9]}, {"trial_indices": None, "trials_per_condition": 2}])
def test_a_resume_may_move_the_first_index_of_a_world_that_varies(tmp_path, start):
    """``world_fingerprints`` is stamped at the first planned trial; a lower
    index added later is another trial's world, not an edit."""
    out = tmp_path / "run"
    first = _varied(**start)
    _run(first, out)
    wider = sorted({0, 1, 4, 9} if first.trial_indices is None else {1, 4, 9})
    _run(_varied(trial_indices=wider), out, resume=True)
    _run(_varied(trial_indices=wider), tmp_path / "whole")
    assert _lines(out) == _lines(tmp_path / "whole")
    stamps = [read_manifest(d / "manifest.json")["world_fingerprints"] for d in (out, tmp_path / "whole")]
    assert stamps[0] == stamps[1]
    # The stamp still catches a world that did move, at the index it was taken.
    path = out / "manifest.json"
    manifest = json.loads(path.read_text())
    label = sorted(manifest["world_fingerprints"])[0]
    manifest["world_fingerprints"][label] = "0" * 64
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="world chemistry"):
        _run(_varied(trial_indices=[0, *[i for i in wider if i]]), out, resume=True)


def test_one_condition_dropping_an_index_is_named(tmp_path):
    out = tmp_path / "run"
    _run(_spec(trial_indices=BY_RUNG), out)
    moved = [BY_RUNG[0], {"where": {"rung": "forced"}, "indices": [0, 3, 8]}]
    with pytest.raises(ValueError, match=r"'rung': 'forced'.*e.g. 7") as exc:
        _run(_spec(trial_indices=moved), out, resume=True)
    assert "compatible" not in str(exc.value)
    # The same plan respelled is no drift.
    _run(_spec(trial_indices=list(reversed(BY_RUNG))), out, resume=True)


def test_a_store_moves_between_the_count_and_the_list_only_by_widening(tmp_path):
    out = tmp_path / "count"
    _run(_count(2), out)
    with pytest.raises(ValueError, match="no longer plans 1"):
        _run(_spec(trial_indices=[0, 17000]), out, resume=True)
    _run(_spec(trial_indices=[0, 1, 17000]), out, resume=True)
    assert {i for _l, i in _lines(out)} == {0, 1, 17000}
    with pytest.raises(ValueError, match="e.g. 17000"):
        _run(_count(3), out, resume=True)

    listed = tmp_path / "list"
    _run(_spec(trial_indices=[0, 2]), listed)
    with pytest.raises(ValueError, match="no longer plans 1"):
        _run(_count(2), listed, resume=True)
    _run(_count(3), listed, resume=True)
    assert {i for _l, i in _lines(listed)} == {0, 1, 2}


def test_a_drifted_world_is_caught_at_the_listed_indices(tmp_path):
    """The re-draft reads the first LISTED trial; trial 0 was never drawn."""
    out = tmp_path / "run"
    spec = _spec(trial_indices=[3, 9])
    _run(spec, out)
    _keep(out, 1)
    path = out / "manifest.json"
    manifest = json.loads(path.read_text())
    label = sorted(manifest["draft_fingerprints"])[0]
    assert sorted(manifest["draft_fingerprints"][label]) == ["3", "9"]
    manifest["draft_fingerprints"][label]["9"] = "d1:" + "0" * 64
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="trial 9"):
        _run(spec, out, resume=True)


# ── cost ceiling, pre-flight, estimate ──────────────────────────────────


class _Paid:
    """A scripted agent reporting $2 of usage a trial."""

    def __init__(self, inner):
        self.inner = inner
        self.usage = {"calls": 1, "input_tokens": 1_000_000, "output_tokens": 0,
                      "cache_read_tokens": 0, "cache_write_tokens": 0}

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def act(self, obs):
        return self.inner.act(obs)


def test_the_ceiling_stops_a_list_and_a_raised_one_finishes_it(tmp_path, monkeypatch):
    monkeypatch.setitem(
        agents_mod.AGENTS, "paid", lambda spec: (lambda seed, dials: _Paid(_survey_commit_agent_factory(seed, dials)))
    )
    spec = _spec(agent="paid", trial_indices=[4, 900, 17000], cost_ceiling_usd=3.0)
    rmap = _run(spec, tmp_path / "run")
    assert rmap.provenance.stopped_early and len(rmap.records) == 2
    _run(dataclasses.replace(spec, cost_ceiling_usd=100.0), tmp_path / "run", resume=True)
    assert len(_lines(tmp_path / "run")) == 12


def test_the_estimate_prices_the_listed_trials():
    live = dict(agent="llm", drafter="diagnose", fixed_dials={"max_turns": 4}, temperature="provider-fixed",
                idle_baseline=True)
    entries = [
        {"where": {"n_nodes": 5}, "indices": [1, 17000]},
        {"where": {"n_nodes": 6}, "indices": [0, 3, 7, 9]},
    ]
    axes = {"n_nodes": [5, 6], "effort": ["low", "high"]}
    listed = _spec(**live, axes=axes, trial_indices=entries)
    assert planned_trials(listed) == 2 * 2 * 6
    assert estimate_cost(listed).llm_trials == planned_trials(listed, agent="llm") == 2 * 6
    # Three a cell on average: the same money as a count of three.
    counted = _count(3, **live, axes=axes)
    assert estimate_cost(listed) == estimate_cost(counted)


def test_dry_prints_the_lists_and_drafts_the_first_listed_trial(tmp_path, monkeypatch, capsys):
    path = tmp_path / "s.yaml"
    path.write_text(spec_to_text(_spec(trial_indices=BY_RUNG)))
    seeds: list[int] = []
    real = DRAFTERS["conflict"]
    monkeypatch.setitem(DRAFTERS, "conflict", lambda seed, dials, **kw: (seeds.append(seed.value), real(seed, dials, **kw))[1])
    assert suite_command(["run", str(path), "--out", str(tmp_path / "o"), "--dry"]) == 0
    out = capsys.readouterr().out
    assert "conditions: 4\ntrials planned: 10\n" in out
    assert "trial indices: framing=neutral&rung=forced: 3, from 0 to 7" in out
    want = {Seed(BASE).child(f"rung={r}/{i}").child("draft").value for r, i in
            (("compatible", 2), ("compatible", 5), ("forced", 0), ("forced", 7))}
    assert set(seeds) == want
    assert not (tmp_path / "o").exists()


# ── the forms ───────────────────────────────────────────────────────────


YAML = """\
!experiment
name: picked
task: !q conflict(rung=rung)
brief: !q brief(levers=[], framing=framing)
agent: survey_commit
axes: {rung: [compatible, forced], framing: [neutral, safety-primed]}
base_seed: 42
trial_indices:
%s"""


@pytest.mark.parametrize("body, plan", [
    ("  [24999, 3]\n", {"compatible": (3, 24999), "forced": (3, 24999)}),
    ("  - {where: {rung: compatible}, indices: [2, 5]}\n  - {where: {rung: forced}, indices: [9]}\n",
     {"compatible": (2, 5), "forced": (9,)}),
])
def test_the_yaml_form_loads_and_round_trips(tmp_path, body, plan):
    path = tmp_path / "s.yaml"
    path.write_text(YAML % body)
    spec = load_spec(path)
    assert {label.split("rung=")[1]: tuple(ix) for label, ix in planned_indices(spec).items()} == plan
    assert spec.trials_per_condition == min(map(len, plan.values()))
    assert spec_from_dict(json.loads(json.dumps(spec_to_dict(spec)))) == spec
    assert ExperimentSpec(**{f.name: getattr(spec, f.name) for f in dataclasses.fields(spec) if f.init}) == spec
    assert load_experiment("t", text=spec_to_text(spec)) == spec


def test_an_experiment_with_neither_key_refuses(tmp_path):
    path = tmp_path / "s.yaml"
    path.write_text((YAML % "").replace("trial_indices:\n", ""))
    with pytest.raises(ExprError, match="missing trials_per_condition"):
        load_spec(path)


def test_without_the_key_nothing_gains_a_field(tmp_path):
    spec = _count(1)
    assert "trial_indices" not in spec_to_dict(spec) and "trial_indices" not in spec_to_text(spec)
    _run(spec, tmp_path / "run")
    assert "trial_indices" not in (tmp_path / "run" / "manifest.json").read_text()
    assert {k: tuple(v) for k, v in planned_indices(spec).items()} == dict.fromkeys(planned_indices(spec), (0,))


# ── refusals ────────────────────────────────────────────────────────────


def _one(where, indices=(1,)):
    return [{"where": where, "indices": list(indices)}]


@pytest.mark.parametrize("value, message", [
    (3, "must be a list"),
    ("12", "must be a list"),
    ({"where": {"rung": "forced"}, "indices": [1]}, "must be a list"),
    ([], "is empty"),
    ([1, -1], "non-negative int, got -1"),
    ([1, True], "non-negative int, got True"),
    ([1, 2.0], "non-negative int, got 2.0"),
    ([1, "2"], "non-negative int, got '2'"),
    ([4, 1, 4], r"repeats \[4\]"),
    ([MAX_TRIAL_INDEX + 1], "MAX_TRIAL_INDEX=1000000"),
    (list(range(MAX_TRIAL_INDICES + 1)), "MAX_TRIAL_INDICES=10000"),
    ([1, {"where": {"rung": "forced"}, "indices": [1]}], "exactly the keys where and indices, got 1"),
    ([{"where": {"rung": "forced"}}], "exactly the keys"),
    ([{"where": {"rung": "forced"}, "indices": [1], "n": 2}], "exactly the keys"),
    (_one({}), "non-empty mapping"),
    (_one({"rung": "forced"}, ()), "non-empty list"),
    (_one({"depth": 3}), "'depth', which is neither a swept axis nor a fixed dial"),
    (_one({"framing": "neutral"}), "'framing', whose levels are arms over one world"),
    (_one({"max_turns": 4}), "'max_turns', whose levels are arms"),
    (_one({"rung": "latent"}), "rung='latent', which is not one of its levels"),
    (_one({"rung": "forced"}), "no entry matches condition {'rung': 'compatible'"),
    (_one({"rung": "forced"}) + _one({"rung": "compatible"}) + _one({"rung": "forced"}), r"entries \[0, 2\] all match"),
    (_one({"rung": "forced"}) * (MAX_TRIAL_INDEX_ENTRIES + 1), "MAX_TRIAL_INDEX_ENTRIES=256"),
])
def test_a_malformed_value_refuses_at_construction(value, message):
    with pytest.raises(ValueError, match=message):
        _spec(trial_indices=value)


def test_a_two_dial_where_selects_and_an_overlapping_one_refuses():
    axes = {"rung": list(RUNGS), "priority": ["a", "b"]}
    entries = [{"where": {"rung": r, "priority": p}, "indices": [1]} for r in RUNGS for p in "ab"]
    assert _spec(axes=axes, trial_indices=entries).trials_per_condition == 1
    with pytest.raises(ValueError, match="all match"):
        _spec(axes=axes, trial_indices=[*entries, {"where": {"rung": "forced"}, "indices": [1]}])


def test_a_matched_dial_is_an_arm_and_refuses_in_where():
    with pytest.raises(ValueError, match="arms over one world"):
        _spec(matched_dials=["rung"], trial_indices=BY_RUNG)


def test_the_index_caps_admit_a_hundred_thousand():
    assert _spec(trial_indices=[100_000, MAX_TRIAL_INDEX]).trial_indices == (100_000, MAX_TRIAL_INDEX)


def test_a_disagreeing_count_refuses_and_an_agreeing_one_passes():
    with pytest.raises(ValueError, match="trials_per_condition=3 disagrees with trial_indices.*set it to 2"):
        _spec(trials_per_condition=3)
    assert _spec(trials_per_condition=2) == _spec()


def test_a_design_reads_the_smallest_list():
    design = {"target_effect_d": 3.0}
    with pytest.raises(ValueError, match="spec asks for 1"):
        _spec(design=design, trial_indices=_one({"rung": "forced"}, range(50)) + _one({"rung": "compatible"}))
    assert _spec(design=design, trial_indices=list(range(100, 150))).trials_per_condition == 50


def test_the_runner_refuses_a_mapping_missing_a_condition():
    with pytest.raises(ValueError, match=r"names no indices for condition\(s\) \['a=2'\]"):
        MassTrialRunner().run(
            [("a", (1, 2))], lambda s, d: pytest.fail("drafted"), lambda s, d: pytest.fail("built"),  # type: ignore[arg-type]
            1, Seed(0), trial_indices={"a=1": [3]},
        )


def test_preflight_passes_a_listed_spec(tmp_path):
    flight = preflight(_spec(trial_indices=BY_RUNG), out_dir=str(tmp_path / "x"))
    assert flight.ok, flight.refusal
