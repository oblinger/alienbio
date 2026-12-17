"""Row 1430 (deep scan round 5) — what a resume compares, and which ceiling
and which drafter a run uses.

- B1 / M2 (verifier round): a flagless resume whose experiment file's
  ceiling differs from the run's last ceiling refuses, naming both — neither
  is carried silently (a ``null`` run whose yaml was edited to 5.0 ran on
  uncapped; a raised flag used to be dropped for the yaml's value).
- M1: ``bio suite run --dry`` over the directory gives the resume's verdict.
- L1: a malformed ``cost_ceiling_history`` refuses naming ``manifest.json``.
- B2/B4: ``draft_fingerprints`` (world, task, chemistry order) — an edit to a
  document-level ``!task`` parameter, or to the molecule order, refuses a
  resume; a manifest without the key is stamped with a note.
- B3: the last planned trial is fingerprinted and the highest recorded
  trial re-drafted, so a drift only a later trial's draw shows refuses.
- B5: the stamp note on a manifest without ``world_fingerprints`` says the
  world is unverified against the records.
- C1: a spec drafts from its OWN helpers, whatever another spec loaded since.
- C2: ``DRAFTERS[n] = DRAFTERS[n]`` does not pin the entry.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from alienbio.commands.suite_cmd import suite_command
from alienbio.expr.registry import registry
from alienbio.expr.yaml_tags import read_spec_text
from alienbio.suite import agents as agents_mod
from alienbio.suite.agents import _survey_commit_agent_factory
from alienbio.suite.dist import Seed
from alienbio.suite.drafters import DRAFTERS
from alienbio.suite.experiment import run_experiment
from alienbio.suite.expr_experiment import load_experiment
from alienbio.suite.guards import preflight
from alienbio.suite.spec import load_spec, with_source
from alienbio.suite.store import read_manifest, read_records

REPO = Path(__file__).resolve().parents[2]
EXAMPLES = REPO / "catalog" / "examples"


def _copy_example(into: Path, name: str, yaml_name: str, edit: tuple[str, str] | None = None) -> Path:
    """A copy of one example (its helper reads the yaml beside itself)."""
    into.mkdir(parents=True, exist_ok=True)
    for f in (EXAMPLES / name).iterdir():
        if f.is_file():
            shutil.copy(f, into / f.name)
    yml = into / yaml_name
    if edit is not None:
        text = yml.read_text()
        assert text.count(edit[0]) == 1, edit[0]
        yml.write_text(text.replace(*edit))
    return yml


def _load(yml: Path):
    resolved = yml.resolve()
    spec = load_experiment(resolved, text=read_spec_text(resolved), trusted=True)
    return with_source(spec, {"spec_path": str(resolved), "helper_modules": [str(resolved.parent / "helpers.py")]})


def _crash(out: Path, keep: int) -> None:
    lines = (out / "records.jsonl").read_text().splitlines()
    (out / "records.jsonl").write_text("\n".join(lines[:keep]) + "\n")


def _strip(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    return [{k: v for k, v in r.items() if k != "wall_time_s"} for r in rows]


@pytest.fixture(autouse=True)
def _restore_catalog_heads():
    """Leave the registry on the catalog's own example heads (a copy's
    helpers re-register them under the same names)."""
    yield
    for name, yaml_name in (("microcosm", "microcosm.yaml"), ("ecosystem", "ecosystem.yaml")):
        load_spec(EXAMPLES / name / yaml_name)


# ── B1 ──────────────────────────────────────────────────────────────────


class _Paid:
    """A scripted agent reporting $2 of usage per trial (1M input tokens)."""

    def __init__(self, inner):
        self.inner = inner
        self.usage = {"calls": 1, "input_tokens": 1_000_000, "output_tokens": 0,
                      "cache_read_tokens": 0, "cache_write_tokens": 0}

    def act(self, obs):
        return self.inner.act(obs)

    def __getattr__(self, name):
        return getattr(self.inner, name)


SPEC_YAML = (
    "!experiment\n"
    "name: r1430b1\n"
    "task: !q conflict(rung=rung)\n"
    "brief: !q brief(levers=[])\n"
    "agent: paid\n"
    "axes: {rung: [single, forced]}\n"
    "trials_per_condition: 3\n"
    "base_seed: 42\n"
    "cost_ceiling_usd: %s\n"
)


@pytest.fixture
def paid(monkeypatch):
    monkeypatch.setitem(
        agents_mod.AGENTS, "paid",
        lambda spec: (lambda seed, dials: _Paid(_survey_commit_agent_factory(seed, dials))),
    )


def _n(out: Path) -> int:
    return sum(1 for _ in read_records(out / "records.jsonl"))


def test_a_flagless_resume_refuses_when_the_yaml_and_the_runs_last_ceiling_differ(tmp_path, paid, capsys):
    yml = tmp_path / "spec.yaml"
    yml.write_text(SPEC_YAML % "100")
    out = tmp_path / "run"
    run_experiment(load_spec(yml), out_dir=str(out))
    _crash(out, 2)  # $4 spent
    assert suite_command(["resume", str(out), "--cost-ceiling", "5"]) == 0  # one trial → $6, stops
    assert "cost ceiling: $5.0000 (was $100.0000; directory spent $4.0000)" in (
        capsys.readouterr().out
    )
    assert _n(out) == 3
    # The yaml still says 100; the run's last ceiling is 5: neither is chosen silently.
    assert suite_command(["resume", str(out)]) == 1
    err = capsys.readouterr().err
    assert (
        "the run's last cost ceiling is $5.0000 but the experiment file says $100.0000; "
        "pass `--cost-ceiling USD` to choose"
    ) in err
    assert _n(out) == 3
    assert read_manifest(out / "manifest.json")["cost_ceiling_history"] == [100.0, 5.0]
    # The flag chooses: 8.5 runs on ($6 → $8 → $10 ≥ 8.5).
    assert suite_command(["resume", str(out), "--cost-ceiling", "8.5"]) == 0
    assert _n(out) == 5
    assert suite_command(["resume", str(out)]) == 1
    assert "says $100.0000" in capsys.readouterr().err
    # When the yaml agrees with the run's last ceiling, the flagless resume runs
    # (and here stops at the overshot ceiling, with the engine's message).
    yml.write_text(SPEC_YAML % "8.5")
    assert suite_command(["resume", str(out)]) == 1
    captured = capsys.readouterr()
    assert "cost ceiling: $8.5000 (the run's last ceiling and the experiment file's)" in captured.out
    assert "already spent $10.0000" in captured.err
    assert read_manifest(out / "manifest.json")["cost_ceiling_history"] == [100.0, 5.0, 8.5]


def test_a_null_ceiling_run_whose_yaml_gains_one_refuses_rather_than_running_uncapped(tmp_path, paid, capsys):
    """The verifier's M2 repro: ``null`` → yaml edited to 5.0 → a flagless
    resume ran uncapped to $12."""
    yml = tmp_path / "spec.yaml"
    yml.write_text(SPEC_YAML % "null")
    out = tmp_path / "run"
    run_experiment(load_spec(yml), out_dir=str(out))
    _crash(out, 2)
    yml.write_text(SPEC_YAML % "5.0")
    capsys.readouterr()
    assert suite_command(["resume", str(out)]) == 1
    assert "last cost ceiling is none but the experiment file says $5.0000" in capsys.readouterr().err
    assert _n(out) == 2
    # M1 — the dry preview over the directory gives the same verdict.
    assert suite_command(["run", str(yml), "--out", str(out), "--dry"]) == 1
    assert (
        "preflight: REFUSED — bio suite resume: the run's last cost ceiling is none but the experiment file says $5.0000"
    ) in capsys.readouterr().out
    # The flag chooses; a plain press then agrees with the yaml, and the
    # preview and the resume both refuse on the overshot ceiling alone.
    assert suite_command(["resume", str(out), "--cost-ceiling", "5"]) == 0
    assert _n(out) == 3  # $4 → $6 ≥ 5
    capsys.readouterr()
    assert suite_command(["run", str(yml), "--out", str(out), "--dry"]) == 1
    dry = capsys.readouterr().out
    assert "cost ceiling: $5.0000\n" in dry and "already spent $6.0000" in dry
    assert suite_command(["resume", str(out)]) == 1
    assert "already spent $6.0000" in capsys.readouterr().err


def test_the_dry_preview_carries_the_runs_ceiling_when_they_agree(tmp_path, paid, capsys):
    yml = tmp_path / "spec.yaml"
    yml.write_text(SPEC_YAML % "100")
    out = tmp_path / "run"
    run_experiment(load_spec(yml), out_dir=str(out))
    _crash(out, 2)
    capsys.readouterr()
    assert suite_command(["run", str(yml), "--out", str(out), "--dry"]) == 0
    assert "cost ceiling: $100.0000\npreflight: ok" in capsys.readouterr().out
    assert suite_command(["resume", str(out)]) == 0


@pytest.mark.parametrize(
    "history",
    [{"a": 1}, 7.0, "abc", [5, "x"], [True], [0], [-1], [[5.0]], [5.0, float("inf")]],
)
def test_a_malformed_ceiling_history_refuses_naming_the_manifest(tmp_path, paid, capsys, history):
    yml = tmp_path / "spec.yaml"
    yml.write_text(SPEC_YAML % "100")
    out = tmp_path / "run"
    run_experiment(load_spec(yml), out_dir=str(out))
    _crash(out, 2)
    path = out / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["cost_ceiling_history"] = history
    path.write_text(json.dumps(manifest).replace("Infinity", "1e999"))
    capsys.readouterr()
    assert suite_command(["resume", str(out)]) == 1
    err = capsys.readouterr().err
    assert err.startswith("Error: manifest.json: cost_ceiling_history") and "Traceback" not in err
    assert _n(out) == 2
    assert suite_command(["run", str(yml), "--out", str(out), "--dry"]) == 1
    assert "preflight: REFUSED — manifest.json: cost_ceiling_history" in capsys.readouterr().out


def test_a_direct_resume_refuses_a_malformed_history_before_touching_the_store(tmp_path, paid):
    """``run_experiment(resume=True)`` without the CLI: the history is read
    before the error lines move, so the refused resume leaves the store as
    it found it."""
    yml = tmp_path / "spec.yaml"
    yml.write_text(SPEC_YAML % "100")
    out = tmp_path / "run"
    run_experiment(load_spec(yml), out_dir=str(out))
    _crash(out, 2)
    records = out / "records.jsonl"
    lines = records.read_text().splitlines()
    errored = json.loads(lines[1])
    errored.update(error="RuntimeError: provider 500", terminal_reason="error")
    records.write_text(lines[0] + "\n" + json.dumps(errored) + "\n")
    before = records.read_text()
    path = out / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["cost_ceiling_history"] = [5, "x"]
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="cost_ceiling_history"):
        run_experiment(load_spec(yml), out_dir=str(out), resume=True)
    assert records.read_text() == before
    assert not (out / "records.retried.jsonl").exists()


@pytest.mark.parametrize("history, runs", [([], True), ([None], False), ([5, None], False), ([5, 100], True)])
def test_an_empty_history_is_none_and_a_null_last_entry_must_match_the_yaml(tmp_path, paid, capsys, history, runs):
    yml = tmp_path / "spec.yaml"
    yml.write_text(SPEC_YAML % "100")
    out = tmp_path / "run"
    run_experiment(load_spec(yml), out_dir=str(out))
    _crash(out, 2)
    path = out / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["cost_ceiling_history"] = history
    path.write_text(json.dumps(manifest))
    assert suite_command(["resume", str(out)]) == (0 if runs else 1)
    assert (_n(out) == 6) is runs


# ── B2 / B4 / B5 ────────────────────────────────────────────────────────


def _microcosm_crashed_run(tmp_path: Path) -> tuple[Path, Path]:
    yml = _copy_example(tmp_path / "mc", "microcosm", "microcosm.yaml")
    out = tmp_path / "run"
    run_experiment(_load(yml), out_dir=str(out))
    _crash(out, 2)
    return yml, out


def test_a_task_parameter_edit_refuses_the_resume(tmp_path):
    yml, out = _microcosm_crashed_run(tmp_path)
    kept = (out / "records.jsonl").read_text()
    text = yml.read_text()
    yml.write_text(text.replace("target_value: 6.0", "target_value: 8.23"))
    with pytest.raises(ValueError, match=r"draft_fingerprints"):
        run_experiment(_load(yml), out_dir=str(out), resume=True)
    assert (out / "records.jsonl").read_text() == kept
    assert "draft_fingerprints" in str(preflight(_load(yml), out_dir=str(out), resume=True).refusal)


def test_a_molecule_order_edit_refuses_the_resume(tmp_path):
    yml, out = _microcosm_crashed_run(tmp_path)
    text = yml.read_text()
    yml.write_text(text.replace("molecules: [food, detritus]", "molecules: [detritus, food]"))
    with pytest.raises(ValueError, match=r"draft_fingerprints"):
        run_experiment(_load(yml), out_dir=str(out), resume=True)


def test_a_clean_resume_compares_and_keeps_the_stamp(tmp_path):
    yml, out = _microcosm_crashed_run(tmp_path)
    stamped = read_manifest(out / "manifest.json")["draft_fingerprints"]
    assert sorted(stamped) == ["feed_rate=0.3", "feed_rate=0.9"]
    assert all(sorted(by_index) == ["0", "1"] for by_index in stamped.values())
    assert all(d.startswith("d1:") for by_index in stamped.values() for d in by_index.values())
    notes: list[str] = []
    run_experiment(_load(yml), out_dir=str(out), resume=True, notes=notes.append)
    assert not any("draft_fingerprints" in n for n in notes)
    assert read_manifest(out / "manifest.json")["draft_fingerprints"] == stamped


def test_a_manifest_without_either_stamp_is_stamped_with_an_unverified_note(tmp_path):
    """The additive rule AUP's stores rely on: a manifest from before the keys
    resumes and gains them; the notes say what was not verified (B5)."""
    yml, out = _microcosm_crashed_run(tmp_path)
    path = out / "manifest.json"
    manifest = json.loads(path.read_text())
    drafts = manifest.pop("draft_fingerprints")
    worlds = manifest.pop("world_fingerprints")
    path.write_text(json.dumps(manifest))
    notes: list[str] = []
    run_experiment(_load(yml), out_dir=str(out), resume=True, notes=notes.append)
    assert any(
        "had no world_fingerprints; stamping 2 condition(s) from this press's re-draft — the world is "
        "UNVERIFIED against the existing records" in n for n in notes
    )
    assert any("had no draft_fingerprints; stamping 2 condition(s)" in n and "UNVERIFIED" in n for n in notes)
    after = read_manifest(path)
    assert after["draft_fingerprints"] == drafts and after["world_fingerprints"] == worlds


# ── B3 ──────────────────────────────────────────────────────────────────


ECO_EDIT = ("max(2, poisson(2))", "max(3, poisson(2))")


def test_a_drift_only_a_later_trial_draws_refuses_the_resume(tmp_path):
    """Ecosystem's ``max(2, poisson(2))`` → ``max(3, …)``: trial 0's draw is
    unchanged, a later trial's is not."""
    yml = _copy_example(tmp_path / "eco", "ecosystem", "ecosystem.yaml")
    base_text = yml.read_text()
    assert base_text.count(ECO_EDIT[0]) == 1
    out = tmp_path / "run"
    spec = _load(yml)
    run_experiment(spec, out_dir=str(out))
    # The edit moves no first-trial world: index 0 fingerprints are equal.
    from alienbio.suite.guards import draft_conditions

    _p, worlds_before, drafts_before = draft_conditions(spec)
    yml.write_text(base_text.replace(*ECO_EDIT))
    _p, worlds_after, drafts_after = draft_conditions(_load(yml))
    assert worlds_after == worlds_before
    assert {lab: d["0"] for lab, d in drafts_after.items()} == {lab: d["0"] for lab, d in drafts_before.items()}
    _crash(out, 1)
    with pytest.raises(ValueError, match=r"draft_fingerprints|re-drafts a different world"):
        run_experiment(_load(yml), out_dir=str(out), resume=True)


def test_an_old_manifest_still_sees_a_later_trial_drift_through_the_records(tmp_path):
    """No ``draft_fingerprints`` to compare: the highest recorded trial is
    re-drafted against its record."""
    yml = _copy_example(tmp_path / "eco", "ecosystem", "ecosystem.yaml")
    base_text = yml.read_text()
    out = tmp_path / "run"
    run_experiment(_load(yml), out_dir=str(out))
    path = out / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest.pop("draft_fingerprints", None)
    path.write_text(json.dumps(manifest))
    yml.write_text(base_text.replace(*ECO_EDIT))
    with pytest.raises(ValueError, match=r"re-drafts a different world"):
        run_experiment(_load(yml), out_dir=str(out), resume=True)


# ── C1 / C2 ─────────────────────────────────────────────────────────────


def _drain_rate() -> float:
    world, _task = DRAFTERS["microcosm"](Seed(5), {})
    return float(world.chemistry.reactions["drain"].rate)


def test_two_specs_loaded_before_either_runs_each_draft_their_own(tmp_path):
    ya = _copy_example(tmp_path / "a", "microcosm", "microcosm.yaml")
    yb = _copy_example(tmp_path / "b", "microcosm", "microcosm.yaml", ("drain_rate: 0.02 ", "drain_rate: 0.08 "))
    sa, sb = _load(ya), _load(yb)
    run_experiment(sa, out_dir=str(tmp_path / "runA"))
    run_experiment(sb, out_dir=str(tmp_path / "runB"))
    ma, mb = read_manifest(tmp_path / "runA" / "manifest.json"), read_manifest(tmp_path / "runB" / "manifest.json")
    assert ma["world_fingerprints"] != mb["world_fingerprints"]
    assert _strip(tmp_path / "runA" / "records.jsonl") != _strip(tmp_path / "runB" / "records.jsonl")
    # A's manifest carries A's own worlds: a resume of A under A's spec passes.
    _crash(tmp_path / "runA", 2)
    run_experiment(sa, out_dir=str(tmp_path / "runA"), resume=True)


def test_get_in_and_iteration_follow_the_registry(tmp_path):
    ya = _copy_example(tmp_path / "a", "microcosm", "microcosm.yaml")
    yb = _copy_example(tmp_path / "b", "microcosm", "microcosm.yaml", ("drain_rate: 0.02 ", "drain_rate: 0.08 "))
    _load(ya)
    assert _drain_rate() == 0.02
    _load(yb)
    got = DRAFTERS.get("microcosm")
    world, _ = got(Seed(5), {})
    assert float(world.chemistry.reactions["drain"].rate) == 0.08
    DRAFTERS.pop("microcosm", None)
    assert "microcosm" in DRAFTERS and "microcosm" in list(DRAFTERS) and "microcosm" in DRAFTERS.keys()


def test_setting_an_adapter_back_does_not_pin_it(tmp_path):
    ya = _copy_example(tmp_path / "a", "microcosm", "microcosm.yaml")
    yb = _copy_example(tmp_path / "b", "microcosm", "microcosm.yaml", ("drain_rate: 0.02 ", "drain_rate: 0.08 "))
    _load(ya)
    assert _drain_rate() == 0.02
    DRAFTERS["microcosm"] = DRAFTERS["microcosm"]  # a monkeypatch undo does this
    _load(yb)
    assert registry.get("microcosm").kind == "drafter"
    assert _drain_rate() == 0.08


@pytest.mark.parametrize("how", ["update", "update_pairs", "ior", "setdefault"])
def test_update_and_setdefault_route_through_setitem(tmp_path, how):
    """Row 1430 verifier L10 — ``dict``'s C ``update``/``setdefault``/``|=``
    bypassed ``__setitem__``, so an adapter set back that way stayed pinned."""
    ya = _copy_example(tmp_path / "a", "microcosm", "microcosm.yaml")
    yb = _copy_example(tmp_path / "b", "microcosm", "microcosm.yaml", ("drain_rate: 0.02 ", "drain_rate: 0.08 "))
    _load(ya)
    assert _drain_rate() == 0.02
    fn = DRAFTERS["microcosm"]
    if how == "update":
        DRAFTERS.update({"microcosm": fn})
    elif how == "update_pairs":
        DRAFTERS.update([("microcosm", fn)])
    elif how == "ior":
        drafters = DRAFTERS
        drafters |= {"microcosm": fn}
    else:
        # The name resolves through the registry (``in`` says so), so the
        # default is not written and the lookup's adapter comes back.
        DRAFTERS.pop("microcosm")
        assert DRAFTERS.setdefault("microcosm", None) is not None
    _load(yb)
    assert _drain_rate() == 0.08


def test_a_spy_set_by_update_is_never_replaced(tmp_path):
    """Through ``dict.update`` the spy kept the old entry's head, so the next
    re-registration replaced the spy with a fresh adapter."""
    from alienbio.suite.drafters import _Drafters

    ya = _copy_example(tmp_path / "a", "microcosm", "microcosm.yaml")
    yb = _copy_example(tmp_path / "b", "microcosm", "microcosm.yaml", ("drain_rate: 0.02 ", "drain_rate: 0.08 "))
    _load(ya)
    assert _drain_rate() == 0.02
    marker = lambda seed, dials: ("spy", seed)  # noqa: E731
    try:
        DRAFTERS.update({"microcosm": marker})
        _load(yb)
        assert DRAFTERS["microcosm"] is marker
    finally:
        DRAFTERS.pop("microcosm", None)

    drafters = _Drafters({})
    spy = lambda seed, dials: ("spy", seed)  # noqa: E731
    drafters.update(microcosm=spy)
    assert drafters["microcosm"] is spy
    assert drafters.setdefault("microcosm", None) is spy
    assert drafters.setdefault("nosuchhead", spy) is spy and drafters["nosuchhead"] is spy
    drafters.clear()
    assert "nosuchhead" not in drafters
