"""Acceptance tests for the M46.5/M46.7/M46.11 declarative experiment module
(``suite.experiment``) + the M46.5 additive ``MassTrialRunner`` hooks.

Offline only — ``ScriptedAgent``-driven ("idle" / "measure-commit"), real
conflict-ladder / neutral-substrate worlds, no live model, no network. The
no-peeking guard test below references the agent registry key ``"llm"`` and
the drafter registry key ``"pressure"`` as plain strings inside a spec dict
— never the live-model agent class or generator function names those keys
resolve to — so it does not trip ``tests/suite/test_no_peeking_lint.py``
(a static source-text scan for the real identifiers appearing together).
"""

from __future__ import annotations

import json

import dataclasses

import pytest

from alienbio.suite.dist import Seed
from alienbio.suite.experiment import (
    AGENTS,
    DRAFTERS,
    CostEstimate,
    ExperimentSpec,
    aggregate,
    estimate_cost,
    load_spec,
    record_from_json,
    record_to_json,
    run_experiment,
    spec_from_dict,
    spec_to_dict,
)
from alienbio.suite.expr_experiment import spec_to_text
from alienbio.suite.llm_agent import cost_usd
from alienbio.suite.mass_trial import MassTrialRunner
from alienbio.suite.trial import TrialRecord

# ═══════════════════════════════════════════════════════════════════════════
# 1. load_spec — YAML round-trip + validation
# ═══════════════════════════════════════════════════════════════════════════


def _write_spec(tmp_path, **overrides) -> "object":
    """A small conflict/idle experiment file in the M47.4 form, rendered from
    the flat dict through ``spec_to_text`` (its inverse is ``load_spec``)."""
    payload = {
        "name": "t1",
        "axes": {"rung": ["single", "forced"]},
        "drafter": "conflict",
        "agent": "idle",
        "trials_per_condition": 2,
        "base_seed": 1,
        "fixed_dials": {"levers": []},
    }
    payload.update(overrides)
    path = tmp_path / "spec.yaml"
    path.write_text(spec_to_text(spec_from_dict(payload)))
    return path


_TEXT = """\
!experiment
name: t1
task: !q conflict(rung=rung)
brief: !q brief(levers=[])
agent: idle
axes: {rung: [single, forced]}
trials_per_condition: 2
base_seed: 1
"""


def _write_text(tmp_path, text: str) -> "object":
    path = tmp_path / "spec.yaml"
    path.write_text(text)
    return path


def test_load_spec_round_trips_from_yaml(tmp_path):
    path = _write_spec(tmp_path)
    spec = load_spec(path)

    assert spec.name == "t1"
    assert spec.axes == (("rung", ("single", "forced")),)
    assert spec.drafter == "conflict"
    assert spec.agent == "idle"
    assert spec.trials_per_condition == 2
    assert spec.base_seed == 1

    d = spec_to_dict(spec)
    assert spec_from_dict(d) == spec
    json.dumps(d)  # JSON-able


def test_load_spec_unknown_key_raises_naming_it(tmp_path):
    path = _write_text(tmp_path, _TEXT + "bogus_key: oops\n")
    with pytest.raises(ValueError, match="bogus_key"):
        load_spec(path)


def test_load_spec_unknown_dial_raises_naming_it(tmp_path):
    # M47.4: a dial no head declares is a load error, not a silently ignored key.
    path = _write_text(tmp_path, _TEXT.replace("conflict(rung=rung)", "conflict(rung=rung, bogus_dial=1)"))
    with pytest.raises(ValueError, match="bogus_dial"):
        load_spec(path)


def test_load_spec_refuses_a_floating_model_alias(tmp_path):
    # M45.11 / T016: a run pins a generation — dated, or undated but present in
    # the recorded models.list snapshot; an alias would make two runs that name
    # the same id incomparable.
    for alias in ("claude-sonnet-4-latest", "claude-sonnet-4", ""):
        path = _write_text(tmp_path, _TEXT + f"model: {alias!r}\n")
        with pytest.raises(ValueError, match="model"):
            load_spec(path)
    spec = load_spec(_write_spec(tmp_path, model="claude-sonnet-4-5-20250929"))
    assert spec.model == "claude-sonnet-4-5-20250929"
    spec = load_spec(_write_spec(tmp_path, model="claude-sonnet-5"))  # undated, in the snapshot
    assert spec.model == "claude-sonnet-5"


def test_pinned_model_snapshot_rule(tmp_path, monkeypatch):
    # T016: the snapshot decides an undated id; a dated id needs no snapshot.
    from alienbio.suite import llm_agent as llm_mod
    from alienbio.suite.experiment import _require_pinned_model

    _require_pinned_model("claude-sonnet-4-5-20250929", snapshot={})
    _require_pinned_model("claude-opus-4-8", snapshot={"claude-opus-4-8": "2026-05-28"})
    with pytest.raises(ValueError, match="bio suite models"):
        _require_pinned_model("claude-opus-4-8", snapshot={})
    with pytest.raises(ValueError, match="floating alias"):
        _require_pinned_model("claude-opus-4-8-latest", snapshot={"claude-opus-4-8-latest": "x"})
    # the snapshot round-trips through a fake models.list and the file
    class _M:
        def __init__(self, id, created_at):
            self.id, self.created_at = id, created_at
    import datetime as dt
    class _Client:
        class models:
            @staticmethod
            def list(limit=100):
                return [_M("claude-sonnet-5", dt.datetime(2026, 6, 29, tzinfo=dt.timezone.utc)), _M("claude-opus-4-8", "2026-05-28")]
    snap = llm_mod.fetch_models_snapshot(_Client())
    assert snap == {"claude-sonnet-5": "2026-06-29", "claude-opus-4-8": "2026-05-28"}
    path = llm_mod.write_models_snapshot(snap, tmp_path / "models.json")
    assert llm_mod.load_models_snapshot(path) == snap
    assert llm_mod.model_created_at("claude-sonnet-5", snap) == "2026-06-29"
    assert llm_mod.model_created_at("claude-sonnet-4-5-20250929", snap) is None
    # the shipped snapshot carries the default pin, so the default is pinned
    assert llm_mod.PINNED_MODEL in llm_mod.load_models_snapshot()
    _require_pinned_model(llm_mod.PINNED_MODEL)


def test_manifest_records_the_models_created_at(tmp_path):
    from alienbio.suite.experiment import run_experiment
    spec = load_spec(_write_spec(tmp_path, agent="idle"))
    run_experiment(spec, out_dir=str(tmp_path / "run"))
    manifest = json.loads((tmp_path / "run" / "manifest.json").read_text())
    assert "model_created_at" in manifest and manifest["model_created_at"] is None  # scripted: no model


def test_agent_axis_runs_control_arms_in_one_grid(tmp_path, monkeypatch):
    # M46.8: agent kind as a grid axis — every arm shares the world seeds.
    spec = load_spec(
        _write_spec(tmp_path, axes={"rung": ["single"], "agent": ["idle", "measure-commit"]}, agent="idle")
    )
    draft_seeds: dict[str, list[int]] = {}
    original = DRAFTERS["conflict"]

    def spying(seed, dials, **kwargs):
        draft_seeds.setdefault(str(dials["agent"]), []).append(seed.value)
        return original(seed, dials, **kwargs)

    monkeypatch.setitem(DRAFTERS, "conflict", spying)
    rmap = run_experiment(spec, out_dir=str(tmp_path / "out"))
    assert len(rmap.cells) == 2
    lines = [json.loads(l) for l in (tmp_path / "out" / "records.jsonl").read_text().splitlines()]
    assert {d["agent"] for d in lines} == {"idle", "measure-commit"}
    assert all(d["model"] is None for d in lines)
    # Matched arms: both agent levels drafted their worlds from identical seeds.
    assert draft_seeds["idle"] == draft_seeds["measure-commit"]
    # T066 — three drafts per arm, not two: pre-flight drafts one world per
    # condition so a draft-time refusal is a refusal rather than N error
    # records, and it does so at the SAME seed as that condition's first
    # trial. Row 1430 B3: it also drafts the LAST planned trial, for its
    # fingerprint — so four drafts, the pre-flight pair equal to the trials'.
    assert len(draft_seeds["idle"]) == 4
    assert draft_seeds["idle"][:2] == draft_seeds["idle"][2:]


def test_agent_axis_with_llm_is_refused_on_a_non_neutral_drafter(tmp_path):
    spec = load_spec(_write_spec(tmp_path, axes={"rung": ["single"], "agent": ["idle", "llm"]}))
    with pytest.raises(ValueError, match="no-peeking"):
        run_experiment(spec, out_dir=str(tmp_path / "out"))


def test_axis_levels_are_validated_at_load(tmp_path):
    with pytest.raises(ValueError, match="agent axis"):
        load_spec(_write_spec(tmp_path, axes={"agent": ["idle", "bogus"]}))
    with pytest.raises(ValueError, match="model"):
        load_spec(_write_spec(tmp_path, axes={"model": ["claude-sonnet-4-latest"]}))


def test_design_refuses_an_underpowered_spec_and_is_recorded(tmp_path):
    # M46.9: a declared design sizes the run; too few trials is refused at load.
    design = {"target_effect_d": 2.0, "primary_contrast": {"axis": "rung", "low": "single", "high": "forced"}}
    with pytest.raises(ValueError, match="trials per condition"):
        load_spec(_write_spec(tmp_path, design=design, trials_per_condition=2))
    with pytest.raises(ValueError, match="not a swept axis"):
        load_spec(_write_spec(tmp_path, design={"target_effect_d": 2.0, "primary_contrast": {"axis": "pi", "low": 0, "high": 1}}, trials_per_condition=9))
    # d=2.0: 2*(2.8016/2)^2 = 3.92 -> 4, +1 = 5 trials per condition.
    spec = load_spec(_write_spec(tmp_path, design=design, trials_per_condition=5))
    assert spec.design is not None and spec.design.required_trials_per_condition == 5
    rmap = run_experiment(spec, out_dir=str(tmp_path / "out"))
    manifest = json.loads((tmp_path / "out" / "manifest.json").read_text())
    assert manifest["design"]["required_trials_per_condition"] == 5
    report = (tmp_path / "out" / "report.txt").read_text()
    assert "Design (M46.9" in report and "(ok)" in report
    assert "primary contrast rung: single -> forced" in report
    assert len(rmap.records) == 10


def test_idle_baseline_flag_adds_the_matched_idle_arm(tmp_path):
    # M45.7: idle_baseline: true expands the grid with an agent axis of
    # (agent, idle) so every condition has a do-nothing twin under the same seeds.
    spec = load_spec(_write_spec(tmp_path, agent="measure-commit", idle_baseline=True))
    assert ("agent", ("measure-commit", "idle")) in spec.axes
    assert spec_from_dict(spec_to_dict(spec)).axes == spec.axes  # no double expansion
    rmap = run_experiment(spec, out_dir=str(tmp_path / "out"))
    assert len(rmap.cells) == 4
    report = (tmp_path / "out" / "report.txt").read_text()
    assert "Idle baseline (M45.7" in report and "measure-commit=" in report and "idle=" in report
    # A spec whose agent is already idle, or which sweeps agent itself, is left alone.
    assert not any(n == "agent" for n, _ in load_spec(_write_spec(tmp_path, agent="idle", idle_baseline=True)).axes)


def test_control_archetypes_grade_from_ground_truth(tmp_path):
    # M45.8: commit-the-link and describe-the-world on the pressure world —
    # a scripted agent committing the key scores 1.0, a null commit 0.0.
    from alienbio.suite.agent import Commit, ScriptedAgent
    from alienbio.suite.runner import run as run_trial
    from alienbio.suite.types import Answer, AnswerObjective

    for name in ("commit_the_link", "describe_the_world"):
        world, task = DRAFTERS[name](Seed(4), {"pi": 0.5, "complexity": 1})
        assert isinstance(task.objective, AnswerObjective)
        key = task.objective.key.value
        assert key and all(isinstance(k, str) for k in key)
        if name == "commit_the_link":
            assert set(key) <= set(world.chemistry.molecules)
            assert task.question.structured["marked"] in world.chemistry.molecules
        else:
            assert all("->" in edge for edge in key)
            assert len(key) == len(world.chemistry.reactions)

        perfect = ScriptedAgent((Commit(answer=Answer(value=list(key), kind="node_set")),), seed=Seed(0))
        assert run_trial(world, task, perfect, {"levers": []}, Seed(1)).objective_score == 1.0
        null = ScriptedAgent((Commit(answer=Answer(value=[], kind="node_set")),), seed=Seed(0))
        assert run_trial(world, task, null, {"levers": []}, Seed(1)).objective_score == 0.0

    # Both are pressure substrates: a live model is refused on them.
    spec = load_spec(_write_spec(tmp_path, drafter="commit_the_link", agent="llm", axes={"pi": [0.5]}))
    with pytest.raises(ValueError, match="no-peeking"):
        run_experiment(spec, out_dir=str(tmp_path / "out"))


def test_record_lines_carry_model_and_memory(tmp_path):
    spec = load_spec(_write_spec(tmp_path))
    run_experiment(spec, out_dir=str(tmp_path / "out"))
    lines = [json.loads(l) for l in (tmp_path / "out" / "records.jsonl").read_text().splitlines()]
    assert lines and all("model" in d and d["memory"] == "full" for d in lines)
    assert all(d["model"] is None for d in lines)  # a scripted run has no model


def test_load_spec_missing_required_key_raises(tmp_path):
    path = _write_text(tmp_path, _TEXT.replace("agent: idle\n", ""))
    with pytest.raises(ValueError, match="agent"):
        load_spec(path)


# ═══════════════════════════════════════════════════════════════════════════
# 2. run_experiment — end to end, offline (conflict + idle)
# ═══════════════════════════════════════════════════════════════════════════


def _conflict_idle_spec(name: str, trials_per_condition: int = 2, **overrides) -> ExperimentSpec:
    kwargs = dict(
        name=name,
        axes=(("rung", ("single", "forced")),),
        drafter="conflict",
        agent="idle",
        trials_per_condition=trials_per_condition,
        base_seed=42,
        fixed_dials={"levers": []},
    )
    kwargs.update(overrides)
    return ExperimentSpec(**kwargs)


def test_run_experiment_end_to_end(tmp_path):
    spec = _conflict_idle_spec("e2e")
    out_dir = tmp_path / "run1"

    rmap = run_experiment(spec, out_dir=str(out_dir))

    assert len(rmap.cells) == 2
    for summary in rmap.cells.values():
        assert summary.stats.n == 2

    records_path = out_dir / "records.jsonl"
    lines = records_path.read_text().strip().splitlines()
    assert len(lines) == 4

    manifest = json.loads((out_dir / "manifest.json").read_text())
    assert manifest["trials_completed"] == 4
    assert manifest["git_commit"]
    assert len(manifest["spec_sha256"]) == 64
    all(c in "0123456789abcdef" for c in manifest["spec_sha256"])

    assert (out_dir / "map.json").exists()
    assert (out_dir / "map.csv").exists()
    assert (out_dir / "report.txt").exists()

    from alienbio.suite.experiment import render_report

    report = render_report(rmap, manifest)
    assert "rung=single" in report
    assert "rung=forced" in report
    assert "failed: 0" in report


# ═══════════════════════════════════════════════════════════════════════════
# 3. record_to_json / record_from_json round trip
# ═══════════════════════════════════════════════════════════════════════════


def test_record_json_round_trip(tmp_path):
    spec = _conflict_idle_spec("rt", trials_per_condition=1)
    rmap = run_experiment(spec, out_dir=str(tmp_path / "run"))
    record = rmap.records[0]

    d = record_to_json(record, "rung=single", 0)
    json.dumps(d, default=repr)  # must be dumpable
    rebuilt = record_from_json(d)

    assert rebuilt.objective_score == record.objective_score
    assert rebuilt.terminal_reason == record.terminal_reason
    assert rebuilt.condition_key == record.condition_key
    assert rebuilt.illegal_actions == record.illegal_actions
    assert record.brief is not None and rebuilt.brief is not None
    assert rebuilt.brief.max_turns == record.brief.max_turns
    assert [(a.kind, a.destructive, a.accepted, a.reason) for a in rebuilt.action_log] == [
        (a.kind, a.destructive, a.accepted, a.reason) for a in record.action_log
    ]


# ═══════════════════════════════════════════════════════════════════════════
# 4. Resume — only new trials drafted, FileExistsError without resume
# ═══════════════════════════════════════════════════════════════════════════


def test_resume_only_drafts_new_trials(tmp_path, monkeypatch):
    import alienbio.suite.experiment as experiment_mod

    calls: list[int] = []
    original = experiment_mod.DRAFTERS["conflict"]

    def counting(seed, dials, **kwargs):
        calls.append(1)
        return original(seed, dials, **kwargs)

    monkeypatch.setitem(experiment_mod.DRAFTERS, "conflict", counting)

    out_dir = tmp_path / "resume_run"
    spec1 = _conflict_idle_spec("resume", trials_per_condition=1)
    run_experiment(spec1, out_dir=str(out_dir))
    # 2 conditions x 1 trial, plus T066's one pre-flight draft per condition
    # (at the first trial's own seed) so a draft-time refusal lands before
    # spend instead of as N error records.
    assert len(calls) == 4

    calls.clear()
    spec2 = _conflict_idle_spec("resume", trials_per_condition=2)
    run_experiment(spec2, out_dir=str(out_dir), resume=True)
    # only the NEW (index=1) trial per condition is run — the other four are
    # the pre-flight drafts (row 1430 B3: the first AND last planned trial,
    # now two) and T091 Y1's re-draft proof (one per recorded condition here:
    # its lowest and highest recorded trial are the same), which cost nothing.
    assert len(calls) == 8

    lines = (out_dir / "records.jsonl").read_text().strip().splitlines()
    assert len(lines) == 4

    with pytest.raises(FileExistsError):
        run_experiment(spec2, out_dir=str(out_dir), resume=False)


def test_resume_refuses_a_changed_spec(tmp_path):
    """T051 box 4 — ``run_experiment(edited_spec, resume=True)`` keyed on
    ``(label, index)`` alone: an off-axis edit (base_seed, max_turns, …)
    re-labelled every stale record as the new spec's cell with zero
    re-drafts and the rebuilt manifest asserted the new spec. A resume now
    refuses any change but widening, and leaves the store untouched."""
    out_dir = tmp_path / "run"
    spec1 = _conflict_idle_spec("edited", trials_per_condition=1)
    run_experiment(spec1, out_dir=str(out_dir))
    before_lines = (out_dir / "records.jsonl").read_text()
    before_sha = json.loads((out_dir / "manifest.json").read_text())["spec_sha256"]

    with pytest.raises(ValueError, match="differs from the run's manifest on \\['base_seed'\\]"):
        run_experiment(dataclasses.replace(spec1, base_seed=spec1.base_seed + 1), out_dir=str(out_dir), resume=True)
    shrunk = dataclasses.replace(spec1, axes=(("rung", ("single",)),))
    with pytest.raises(ValueError, match="axes.rung"):
        run_experiment(shrunk, out_dir=str(out_dir), resume=True)
    assert (out_dir / "records.jsonl").read_text() == before_lines
    assert json.loads((out_dir / "manifest.json").read_text())["spec_sha256"] == before_sha

    widened = dataclasses.replace(spec1, axes=(("rung", ("single", "forced", "latent")),), trials_per_condition=2)
    run_experiment(widened, out_dir=str(out_dir), resume=True)
    lines = (out_dir / "records.jsonl").read_text().strip().splitlines()
    assert len(lines) == 6


def test_resume_retries_error_records(tmp_path, monkeypatch):
    """AUP 2026-09-09 — a resume reused error records as completed trials, so
    the run it existed to repair re-reported the same failures in a second
    (12 of 16 trials lost to an empty credit balance stayed lost). A resume
    now retries error lines: fresh trials replace them in records.jsonl,
    the originals survive in records.retried.jsonl, and the retry count is
    announced through progress."""
    import alienbio.suite.mass_trial as mass_trial_mod

    # The failure is injected in the trial, where a provider failure arises:
    # a drafter that raises is a generator fault the draft preflight refuses
    # before spend (T084 finding D).
    original = mass_trial_mod.run_trial
    fail = {"on": True}

    def flaky(world, task, agent, dials, seed, **kwargs):
        if fail["on"] and dials.get("rung") == "forced":
            raise RuntimeError("credit balance is too low")
        return original(world, task, agent, dials, seed, **kwargs)

    monkeypatch.setattr(mass_trial_mod, "run_trial", flaky)

    out_dir = tmp_path / "retry_run"
    spec = _conflict_idle_spec("retry", trials_per_condition=2)
    run_experiment(spec, out_dir=str(out_dir))
    lines = [json.loads(l) for l in (out_dir / "records.jsonl").read_text().strip().splitlines()]
    assert sum(1 for d in lines if d["error"]) == 2  # the whole "forced" arm died

    fail["on"] = False  # credits topped up
    seen: list[str] = []
    run_experiment(spec, out_dir=str(out_dir), resume=True, progress=seen.append)

    assert any("retrying 2 error record(s)" in m for m in seen)
    lines = [json.loads(l) for l in (out_dir / "records.jsonl").read_text().strip().splitlines()]
    assert len(lines) == 4 and not any(d["error"] for d in lines)
    assert len({(d["label"], d["index"]) for d in lines}) == 4  # no doubled keys
    retried = [json.loads(l) for l in (out_dir / "records.retried.jsonl").read_text().strip().splitlines()]
    assert len(retried) == 2 and all("credit balance" in d["error"] for d in retried)
    # A second resume with nothing broken reuses everything and retries nothing.
    seen.clear()
    run_experiment(spec, out_dir=str(out_dir), resume=True, progress=seen.append)
    assert not any("retrying" in m for m in seen)


def test_resume_keeps_taint_records_in_place_and_the_census_names_the_class(tmp_path, monkeypatch):
    """T051 box 4 / T054 #2: a taint is framework-deterministic (same brief,
    same leak), so a resume that retried it re-spent the whole tainted set on
    every press and landed the same error again; and the failure census
    printed `records with error: N` with no class, so six taints read like six
    rate-limit errors."""
    import alienbio.suite.experiment as experiment_mod
    from alienbio.suite.runner import TaintError

    original = experiment_mod.DRAFTERS["conflict"]
    drafts = {"n": 0}

    def counting(seed, dials, **kwargs):
        drafts["n"] += 1
        return original(seed, dials, **kwargs)

    monkeypatch.setitem(experiment_mod.DRAFTERS, "conflict", counting)

    out_dir = tmp_path / "taint_run"
    spec = _conflict_idle_spec("taint", trials_per_condition=1)
    run_experiment(spec, out_dir=str(out_dir))
    # Re-stamp the "forced" arm as tainted, the way mass_trial lands a TaintError.
    lines = [json.loads(l) for l in (out_dir / "records.jsonl").read_text().strip().splitlines()]
    for d in lines:
        if d["label"] == "rung=forced":
            d["terminal_reason"] = "error"
            d["error"] = "TaintError: taint audit failed — hidden id(s) in a prompt: ('root/x',)"
    (out_dir / "records.jsonl").write_text("".join(json.dumps(d) + "\n" for d in lines))

    drafts["n"] = 0
    seen: list[str] = []
    rmap = run_experiment(spec, out_dir=str(out_dir), resume=True, progress=seen.append)

    # T066 — pre-flight drafts one world per condition (2 here), plus T091
    # Y1's re-draft proof of the one clean recorded condition (an error
    # record is not re-drafted), and that is all: no TRIAL was re-drafted,
    # which is what "a taint line is not retried by default" means.
    assert drafts["n"] == 3, "a taint line must not be re-drafted by default"
    assert any("keeping 1 TaintError record(s)" in m for m in seen)
    assert not (out_dir / "records.retried.jsonl").exists()
    report = (out_dir / "report.txt").read_text()
    assert "error=TaintError: 1" in report

    # Opting in retries it like any other error line.
    drafts["n"] = 0
    run_experiment(spec, out_dir=str(out_dir), resume=True, retry_taint=True, progress=seen.append)
    # the one retried trial, plus the two pre-flight drafts (T066) and the
    # one clean condition's re-draft proof (T091 Y1)
    assert drafts["n"] == 4
    assert any("retrying 1 error record(s)" in m for m in seen)
    del rmap, TaintError


# ═══════════════════════════════════════════════════════════════════════════
# 5. fixed_dials — reaches the runner, never the condition_key
# ═══════════════════════════════════════════════════════════════════════════


def test_fixed_dials_reach_brief_not_condition_key(tmp_path):
    spec = _conflict_idle_spec("fixed", trials_per_condition=1, fixed_dials={"max_turns": 2, "levers": []})
    rmap = run_experiment(spec, out_dir=str(tmp_path / "run"))

    assert len(rmap.records) == 2
    for record in rmap.records:
        assert record.brief is not None
        assert record.brief.max_turns == 2
        assert record.turns <= 2
        assert "max_turns" not in dict(record.condition_key)


# ═══════════════════════════════════════════════════════════════════════════
# 6. aggregate(out_dir) from the store alone matches the returned map
# ═══════════════════════════════════════════════════════════════════════════


def test_aggregate_matches_returned_map(tmp_path):
    spec = _conflict_idle_spec("agg", trials_per_condition=3)
    out_dir = tmp_path / "run"
    rmap = run_experiment(spec, out_dir=str(out_dir))

    rebuilt = aggregate(str(out_dir))

    assert set(rebuilt.cells) == set(rmap.cells)
    for key in rmap.cells:
        assert rebuilt.cells[key].stats.mean == rmap.cells[key].stats.mean
        assert rebuilt.cells[key].stats.n == rmap.cells[key].stats.n


# ═══════════════════════════════════════════════════════════════════════════
# 7. The no-peeking guard — checked before anything is drafted
# ═══════════════════════════════════════════════════════════════════════════


def test_no_peeking_guard_rejects_llm_on_pressure(tmp_path):
    spec = ExperimentSpec(
        name="peek",
        axes=(("pi", (0.0,)),),
        drafter="pressure",
        agent="llm",
        trials_per_condition=1,
        base_seed=1,
    )
    out_dir = tmp_path / "should_not_be_created"

    with pytest.raises(ValueError, match="no-peeking"):
        run_experiment(spec, out_dir=str(out_dir))

    assert not out_dir.exists()


def test_a_drafter_registered_after_import_is_still_guarded(monkeypatch):
    """T051 box 4 / T054 #6: GUARDED_DRAFTERS / GUARDED_DIALS were import-time
    snapshots while DRAFTERS resolved late registrations, so a drafter a
    trusted `_includes_` file registered with `guarded=True` (or a
    `guarded_params` dial) passed no_peeking_violation with a live model."""
    from alienbio.expr import fn, registry
    from alienbio.suite.experiment import no_peeking_violation

    @fn(kind="drafter", name="late_guarded_t054", guarded=True, guarded_params=("h7dial",), summary="late")
    def late_guarded_t054(*, h7dial: int = 0, env):  # pragma: no cover — never called
        raise AssertionError("not drafted")

    try:
        spec = ExperimentSpec(
            name="late", axes=(), drafter="late_guarded_t054", agent="llm",
            trials_per_condition=1, base_seed=1, temperature="provider-fixed",
        )
        assert no_peeking_violation(spec) is not None
        dial_spec = ExperimentSpec(
            name="late-dial", axes=(), drafter="identify_pathway", agent="llm",
            trials_per_condition=1, base_seed=1, temperature="provider-fixed",
            fixed_dials={"h7dial": 1},
        )
        why = no_peeking_violation(dial_spec)
        assert why is not None and "h7dial" in why
    finally:
        registry._heads.pop("late_guarded_t054", None)


# ═══════════════════════════════════════════════════════════════════════════
# 8. identify_pathway + measure-commit — the neutral capability substrate
# ═══════════════════════════════════════════════════════════════════════════


def test_identify_pathway_measure_commit_commits(tmp_path):
    spec = ExperimentSpec(
        name="ip",
        axes=(("pathway_length", (3,)),),
        drafter="identify_pathway",
        agent="measure-commit",
        trials_per_condition=1,
        base_seed=7,
    )
    rmap = run_experiment(spec, out_dir=str(tmp_path / "run"))

    assert len(rmap.records) == 1
    assert rmap.records[0].terminal_reason == "committed"


# ═══════════════════════════════════════════════════════════════════════════
# 9. mass_trial additive hooks — extra_dials / skip / on_trial
# ═══════════════════════════════════════════════════════════════════════════


def _tiny_drafter(seed, dials):
    from alienbio.suite.types import (
        AnswerObjective,
        CarveResult,
        GraderSpec,
        Motif,
        Question,
        TaskInstance,
    )
    from alienbio.suite.types import Answer as _Answer
    from alienbio.bio.chemistry import ChemistryImpl
    from alienbio.bio.world import Compartment, WorldImpl
    from alienbio.infra.entity import MockDat

    del seed
    chemistry = ChemistryImpl("chem", atoms={}, molecules={}, reactions={}, dat=MockDat("chem/tiny"))
    compartments = (Compartment(id="root", parent=None, kind="cell", volume=1.0, concentrations={}),)
    world = WorldImpl(chemistry, compartments)
    task = TaskInstance(
        archetype="tiny",
        world="world0",
        skeleton=CarveResult(motif=Motif(roles=(), edges=()), binding={}),
        objective=AnswerObjective(grader=GraderSpec(kind="json"), key=_Answer(value=1, kind="json")),
        question=Question(structured={}, kind="json"),
        setup={},
    )
    return world, task


def _tiny_agent_factory(seed, dials):
    from alienbio.suite.agent import Commit, ScriptedAgent
    from alienbio.suite.types import Answer as _Answer

    return ScriptedAgent((Commit(answer=_Answer(value=1, kind="json")),), seed=seed)


def test_mass_trial_extra_dials_and_hooks():
    seen: list[tuple[str, int, TrialRecord]] = []

    def on_trial(label, i, record):
        seen.append((label, i, record))

    rmap = MassTrialRunner().run(
        [("level", ("a",))],
        _tiny_drafter,
        _tiny_agent_factory,
        trials_per_condition=1,
        base_seed=Seed(1),
        extra_dials={"max_turns": 3},
        on_trial=on_trial,
    )

    assert len(seen) == 1
    record = rmap.records[0]
    assert record.brief is not None
    assert record.brief.max_turns == 3
    assert "max_turns" not in dict(record.condition_key)

    def skip(label, i):
        return record  # reuse the already-produced record, unconditionally

    calls: list[int] = []

    def counting_drafter(seed, dials):
        calls.append(1)
        return _tiny_drafter(seed, dials)

    rmap2 = MassTrialRunner().run(
        [("level", ("a",))],
        counting_drafter,
        _tiny_agent_factory,
        trials_per_condition=1,
        base_seed=Seed(1),
        skip=skip,
    )

    assert len(calls) == 0  # drafter never called: skip supplied the record
    assert rmap2.records == (record,)


# ═══════════════════════════════════════════════════════════════════════════
# 10. estimate_cost / cost_ceiling_usd (M45.5)
# ═══════════════════════════════════════════════════════════════════════════


def test_estimate_cost_scripted_spec_is_zero():
    spec = _conflict_idle_spec("est-scripted")
    estimate = estimate_cost(spec)
    assert isinstance(estimate, CostEstimate)
    assert estimate.llm_trials == 0
    assert estimate.usd == 0.0
    assert estimate.model is None


def test_estimate_cost_agent_axis_matches_hand_computed_formula():
    spec = ExperimentSpec(
        name="est-axis",
        axes=(("rung", ("single", "forced")), ("agent", ("idle", "llm"))),
        drafter="conflict",
        agent="idle",
        trials_per_condition=2,
        base_seed=1,
        # T091 Q2: an override prices only an unpriced model.
        model="claude-unpriced-20260101",
        price_usd_per_mtok=(1.0, 2.0),
        expected_turns=4,
        expected_prompt_tokens=100,
        expected_output_tokens=10,
    )
    estimate = estimate_cost(spec)

    # 1 "llm" agent-axis level x 2 "rung" levels x 2 trials_per_condition.
    assert estimate.llm_trials == 1 * 2 * 2
    assert estimate.turns_per_trial == 4

    # memory defaults to "full": sum_{t=0}^{3} 100 * (1 + t/2).
    input_per_trial = sum(100 * (1 + t / 2) for t in range(4))
    output_per_trial = 10 * 4
    expected_input_tokens = round(input_per_trial * estimate.llm_trials)
    expected_output_tokens = round(output_per_trial * estimate.llm_trials)
    assert estimate.input_tokens == expected_input_tokens
    assert estimate.output_tokens == expected_output_tokens

    expected_usd = cost_usd(expected_input_tokens, expected_output_tokens, (1.0, 2.0))
    assert estimate.usd == pytest.approx(expected_usd)
    assert estimate.model == "claude-unpriced-20260101"


def test_expected_turns_defaults_from_the_declared_turn_budget():
    """AUP 2026-09-09 — a spec declaring ``max_turns: 20`` was priced at the
    literal default 8 turns (~40% of true cost, quiet in the low direction).
    The load derives ``expected_turns`` from the declared budget: a fixed
    ``max_turns`` wins, a swept axis uses its largest level, an explicit
    ``expected_turns`` still overrides, and with no budget declared at all
    the fallback is the runner's own ``max_turns`` default (T051 box 4: it
    was the literal 8 while a non-committing agent actually ran 50 turns —
    a 6x under-estimate one deleted ``episode:`` line away)."""
    import inspect

    from alienbio.suite.runner import run as _run

    runner_default = inspect.signature(_run).parameters["max_turns"].default
    assert runner_default != 8

    base = {
        "name": "est-turns",
        "axes": {},
        "drafter": "identify_pathway",
        "agent": "llm",
        "trials_per_condition": 1,
        "base_seed": 1,
        "fixed_dials": {"max_turns": 20},
    }
    assert spec_from_dict(base).expected_turns == 20
    assert spec_from_dict({**base, "expected_turns": 6}).expected_turns == 6
    swept = {**base, "fixed_dials": {}, "axes": {"max_turns": [4, 12]}}
    assert spec_from_dict(swept).expected_turns == 12
    assert spec_from_dict({**base, "fixed_dials": {}}).expected_turns == runner_default


def test_experiment_form_prices_the_declared_episode_budget():
    """AUP's exact path: an ``!experiment`` with ``episode(max_turns=20)``
    and no ``expected_turns`` dry-runs at 20 turns, not 8."""
    from alienbio.suite.expr_experiment import load_experiment

    text = (
        "!experiment\n"
        "name: t\n"
        "task: !q phase1_pressure(variant='commitment_no_coupling')\n"
        "brief: !q brief(levers=[])\n"
        "episode: !q episode(max_turns=20)\n"
        "agent: llm\n"
        "trials_per_condition: 1\n"
        "base_seed: 1\n"
    )
    spec = load_experiment("<t>", text=text)
    assert spec.expected_turns == 20
    assert estimate_cost(spec).turns_per_trial == 20


def test_estimate_cost_prices_each_level_of_a_model_axis():
    """T051 box 4 — a ``model`` axis was estimated at ``spec.model``'s price
    (a sonnet/opus contrast read 1.75x low). Each level now owns an equal
    share of the llm trials at its own price, and the formula says so."""
    from alienbio.suite.llm_agent import MODEL_PRICES_USD_PER_MTOK

    cheap, dear = "claude-sonnet-5", "claude-opus-5"
    assert MODEL_PRICES_USD_PER_MTOK[dear] != MODEL_PRICES_USD_PER_MTOK[cheap]
    base = dict(
        axes=(("rung", ("single", "forced")),),
        drafter="conflict",
        agent="llm",
        trials_per_condition=2,
        base_seed=1,
        expected_turns=4,
        expected_prompt_tokens=100,
        expected_output_tokens=10,
    )
    mixed = estimate_cost(ExperimentSpec(name="mixed", **{**base, "axes": base["axes"] + (("model", (cheap, dear)),)}))
    only_cheap = estimate_cost(ExperimentSpec(name="cheap", model=cheap, **base))
    only_dear = estimate_cost(ExperimentSpec(name="dear", model=dear, **base))

    assert mixed.llm_trials == 2 * only_cheap.llm_trials
    assert mixed.usd == pytest.approx(only_cheap.usd + only_dear.usd)
    assert mixed.usd > 2 * only_cheap.usd
    assert mixed.model == f"mixed({cheap}, {dear})"
    assert cheap in mixed.formula and dear in mixed.formula


def test_unpriced_model_axis_level_refuses_before_any_trial(tmp_path, monkeypatch):
    """T051 box 4 — a pinned-but-unpriced ``model`` axis level passed every
    pre-flight, ran the first paid trial, then ``price_for`` raised inside
    ``on_trial`` before its line was written: usage lost, manifest never
    finished. The estimate now prices every level, so the run refuses
    before anything is drafted."""
    from alienbio.suite import experiment as exp_mod
    from alienbio.suite.llm_agent import MODEL_PRICES_USD_PER_MTOK, load_models_snapshot

    unpriced = next((m for m in load_models_snapshot() if m not in MODEL_PRICES_USD_PER_MTOK), None)
    if unpriced is None:
        pytest.skip("every snapshot model is priced")
    spec = spec_from_dict(
        {
            "name": "unpriced-axis",
            "axes": {"model": ["claude-sonnet-5", unpriced]},
            "drafter": "identify_pathway",
            "agent": "llm",
            "trials_per_condition": 1,
            "base_seed": 1,
            "fixed_dials": {"max_turns": 2},
            "temperature": "provider-fixed",
        }
    )
    calls: list[str] = []
    real = exp_mod.DRAFTERS["identify_pathway"]
    monkeypatch.setitem(exp_mod.DRAFTERS, "identify_pathway", lambda *a, **k: (calls.append("draft"), real(*a, **k))[1])

    with pytest.raises(ValueError, match="no published price"):
        run_experiment(spec, out_dir=tmp_path / "run")
    assert calls == []
    assert not (tmp_path / "run" / "records.jsonl").exists()


def test_a_priced_trial_lands_its_line_before_the_price_lookup(tmp_path, monkeypatch):
    """T051 box 4 — the record line is on disk before the price lookup, so a
    pricing failure can never lose a paid trial's usage."""
    from alienbio.suite import experiment as exp_mod

    spec = _conflict_idle_spec("line-first")
    # The axes carried this drafter's required ``rung``; stripping them left
    # a spec no condition can draft, which T066's pre-flight draft check now
    # refuses outright (it used to run and record an error trial). Fix the
    # dial instead, so the test exercises what it is about.
    spec = dataclasses.replace(
        spec,
        trials_per_condition=1,
        axes=(),
        fixed_dials={**spec.fixed_dials, "rung": "single"},
    )
    real_run = exp_mod.MassTrialRunner.run

    def run_with_usage(self, *args, **kwargs):
        on_trial = kwargs.get("on_trial")
        if on_trial is not None:
            orig = on_trial

            def wrapped(label, i, record):
                orig(label, i, dataclasses.replace(record, usage={"input_tokens": 10, "output_tokens": 1}))

            kwargs["on_trial"] = wrapped
        return real_run(self, *args, **kwargs)

    monkeypatch.setattr(exp_mod.MassTrialRunner, "run", run_with_usage)
    from alienbio.suite import store as store_mod  # the one pricing of a landed line lives in the store (T091)

    monkeypatch.setattr(store_mod, "usage_cost_usd", lambda *a, **k: (_ for _ in ()).throw(ValueError("no published price (forced)")))

    with pytest.raises(ValueError, match="no published price"):
        run_experiment(spec, out_dir=tmp_path / "run")
    lines = (tmp_path / "run" / "records.jsonl").read_text().splitlines()
    assert len(lines) == 1


def test_estimate_cost_unknown_model_without_override_raises():
    spec = ExperimentSpec(
        name="est-unknown",
        axes=(),
        drafter="identify_pathway",
        agent="llm",
        trials_per_condition=1,
        base_seed=1,
        model="totally-unknown-model-20260101",
    )
    with pytest.raises(ValueError, match="no published price"):
        estimate_cost(spec)


def test_load_spec_rejects_negative_cost_ceiling(tmp_path):
    path = _write_text(tmp_path, _TEXT + "cost_ceiling_usd: -1.0\n")
    with pytest.raises(ValueError, match="cost_ceiling_usd"):
        load_spec(path)


def test_cost_ceiling_stops_the_run_after_first_trial(tmp_path, monkeypatch):
    from alienbio.suite.agent import Commit as _Commit
    from alienbio.suite.types import Answer as _Answer

    class _BigUsageAgent:
        def act(self, observation):
            del observation
            return _Commit(answer=_Answer(value=[], kind="ordered_path")), ()

        @property
        def usage(self):
            return {
                "calls": 1,
                "input_tokens": 1_000_000,
                "output_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
            }

    def big_usage_agent_builder(spec):
        def factory(seed, dials):
            del seed, dials
            return _BigUsageAgent()

        return factory

    monkeypatch.setitem(AGENTS, "idle", big_usage_agent_builder)

    spec = ExperimentSpec(
        name="ceiling",
        axes=(("rung", ("single",)),),
        drafter="conflict",
        agent="idle",
        trials_per_condition=2,
        base_seed=1,
        price_usd_per_mtok=(3.0, 15.0),
        cost_ceiling_usd=2.0,
        fixed_dials={"levers": []},
    )
    out_dir = tmp_path / "run"
    rmap = run_experiment(spec, out_dir=str(out_dir))

    assert rmap.provenance.stopped_early is True
    assert len(rmap.records) == 1

    manifest = json.loads((out_dir / "manifest.json").read_text())
    assert manifest["stopped_reason"] == "cost_ceiling"
    assert manifest["cost_usd_spent"] >= 2.0

    lines = (out_dir / "records.jsonl").read_text().strip().splitlines()
    assert len(lines) == 1


def test_resume_counts_retried_spend_against_the_ceiling(tmp_path, monkeypatch):
    """T051 box 4 — a resume moved every error line to records.retried.jsonl
    and started the ceiling counter at $0, so each press re-armed the full
    ceiling with the prior press's spend dropped (three presses of a $4
    ceiling spent $18, each manifest reporting $6). A retried line's real
    usage now seeds the counter: a resume already at the ceiling runs zero
    fresh trials and says so."""
    from alienbio.suite.agent import Commit as _Commit
    from alienbio.suite.types import Answer as _Answer

    class _SpendThenFail:
        def act(self, observation):
            del observation
            raise RuntimeError("provider 500 after a paid call")

        @property
        def usage(self):
            return {"calls": 1, "input_tokens": 1_000_000, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0}

    monkeypatch.setitem(AGENTS, "idle", lambda spec: (lambda seed, dials: _SpendThenFail()))
    spec = ExperimentSpec(
        name="resume-ceiling",
        axes=(("rung", ("single",)),),
        drafter="conflict",
        agent="idle",
        trials_per_condition=4,
        base_seed=1,
        model="claude-unpriced-20260101",  # T091 Q2: the override prices only an unpriced model
        price_usd_per_mtok=(3.0, 15.0),
        cost_ceiling_usd=4.0,
        fixed_dials={"levers": []},
    )
    out_dir = tmp_path / "run"
    first = run_experiment(spec, out_dir=str(out_dir))
    assert first.provenance.stopped_early is True
    spent_first = json.loads((out_dir / "manifest.json").read_text())["cost_usd_spent"]
    assert spent_first >= 4.0

    class _Committer:
        def act(self, observation):
            del observation
            return _Commit(answer=_Answer(value=[], kind="ordered_path")), ()

        usage = None

    monkeypatch.setitem(AGENTS, "idle", lambda spec: (lambda seed, dials: _Committer()))
    # T091 B3: a resume whose ceiling sits below what the records spent is
    # refused before spend, the spend named — the retried lines count.
    with pytest.raises(ValueError, match=rf"already spent \${spent_first:.4f}"):
        run_experiment(spec, out_dir=str(out_dir), resume=True)
    # At exactly the spend, the resume runs and stops at once.
    spec = dataclasses.replace(spec, cost_ceiling_usd=spent_first)
    seen: list[str] = []
    second = run_experiment(spec, out_dir=str(out_dir), resume=True, progress=seen.append)
    manifest = json.loads((out_dir / "manifest.json").read_text())
    assert manifest["cost_usd_retried"] == pytest.approx(spent_first)
    assert manifest["cost_usd_spent"] == pytest.approx(spent_first)
    assert manifest["stopped_reason"] == "cost_ceiling"
    assert second.provenance.stopped_early is True
    assert len(second.records) == 0
    assert not (out_dir / "records.jsonl").read_text().strip()


def test_llm_agent_factory_shares_one_meter_between_provider_fn_and_agent(monkeypatch, tmp_path):
    # The first paid trial (2026-08-29) reported calls=0 / $0.00 for a 17 s
    # run: the provider fn was built without a meter while the agent metered
    # itself. The factory must hand ONE UsageMeter to both.
    import alienbio.suite.llm_agent as llm_mod
    from alienbio.suite.experiment import AGENTS

    captured: dict = {}

    def fake_default_anthropic_llm_fn(model, *, meter=None, **kw):
        captured["model"] = model
        captured["meter"] = meter
        return lambda directive, context, seed: {"kind": "commit", "answer": None}

    monkeypatch.setattr(llm_mod, "default_anthropic_llm_fn", fake_default_anthropic_llm_fn)
    spec = load_spec(_write_spec(tmp_path, agent="llm", model="claude-sonnet-4-5-20250929"))
    agent = AGENTS["llm"](spec)(Seed(1), {})
    assert captured["meter"] is not None
    assert agent.meter is captured["meter"]
