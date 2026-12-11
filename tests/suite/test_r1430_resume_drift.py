"""Row 1430 (deep scan round 5) — what a resume compares, and which ceiling
and which drafter a run uses.

- B1: a ``--cost-ceiling`` set on one resume holds for the next flagless one
  (the yaml's ceiling used to come back).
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


def test_a_ceiling_set_on_one_resume_holds_on_the_next_flagless_one(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(
        agents_mod.AGENTS, "paid",
        lambda spec: (lambda seed, dials: _Paid(_survey_commit_agent_factory(seed, dials))),
    )
    yml = tmp_path / "spec.yaml"
    yml.write_text(
        "!experiment\n"
        "name: r1430b1\n"
        "task: !q conflict(rung=rung)\n"
        "brief: !q brief(levers=[])\n"
        "agent: paid\n"
        "axes: {rung: [single, forced]}\n"
        "trials_per_condition: 3\n"
        "base_seed: 42\n"
        "cost_ceiling_usd: 100\n"
    )
    out = tmp_path / "run"
    run_experiment(load_spec(yml), out_dir=str(out))
    _crash(out, 2)  # $4 spent
    assert suite_command(["resume", str(out), "--cost-ceiling", "5"]) == 0  # one trial → $6, stops
    assert sum(1 for _ in read_records(out / "records.jsonl")) == 3
    capsys.readouterr()
    # The yaml still says 100; the directory's ceiling is 5, already overshot.
    assert suite_command(["resume", str(out)]) == 1
    captured = capsys.readouterr()
    assert (
        "cost ceiling: $5.0000 (carried from the run's last press; the experiment file says $100.0000; "
        "--cost-ceiling USD sets another)"
    ) in captured.out
    assert "already spent $6.0000" in captured.err
    assert sum(1 for _ in read_records(out / "records.jsonl")) == 3
    assert read_manifest(out / "manifest.json")["cost_ceiling_history"] == [100.0, 5.0]
    # A raise holds too: 8.5, then a plain press runs under 8.5 (not 100).
    assert suite_command(["resume", str(out), "--cost-ceiling", "8.5"]) == 0
    spent_after_raise = sum(1 for _ in read_records(out / "records.jsonl")) * 2.0
    assert spent_after_raise == 10.0  # $6 + one trial → $8, + one → $10 ≥ 8.5
    assert suite_command(["resume", str(out)]) == 1
    assert sum(1 for _ in read_records(out / "records.jsonl")) == 5
    assert read_manifest(out / "manifest.json")["cost_ceiling_history"] == [100.0, 5.0, 8.5]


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
