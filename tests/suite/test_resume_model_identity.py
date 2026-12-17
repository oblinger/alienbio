"""A resume refuses when the model identity in force is not the one the store
was run under: ``model``, ``model_created_at`` or ``directive_sha256`` on the
prior manifest (bio-2 finding 1). Offline: the live arm runs on conformance's
``FakeAnthropic``; no network, no key."""

from __future__ import annotations

import dataclasses
import json
import pkgutil
import sys

import pytest

import alienbio.suite as suite_pkg
from alienbio.suite import llm_agent, store
from alienbio.suite.conformance import ProviderLedger, _fake_client_factory, provider_seam
from alienbio.suite.experiment import run_experiment
from alienbio.suite.guards import preflight
from alienbio.suite.spec import REPO_ROOT, load_spec, with_source


def _live_run(tmp_path):
    """exp04-first-live (no ``model:`` line, so the pin decides) for one trial."""
    spec = load_spec(REPO_ROOT / "catalog/experiments/exp04-first-live.yaml")
    run = tmp_path / "run"
    with provider_seam(_fake_client_factory(ProviderLedger(), None), fake_key=True):
        run_experiment(spec, out_dir=str(run))
    return spec, run


def _move_pin(monkeypatch, new):
    old = llm_agent.PINNED_MODEL
    for info in pkgutil.iter_modules(suite_pkg.__path__):
        mod = sys.modules.get(f"alienbio.suite.{info.name}")
        if mod is not None and getattr(mod, "PINNED_MODEL", None) == old:
            monkeypatch.setattr(mod, "PINNED_MODEL", new)


def test_a_resume_after_the_pin_moved_refuses_and_leaves_the_store_alone(tmp_path, monkeypatch):
    spec, run = _live_run(tmp_path)
    before = (run / "manifest.json").read_text()
    lines_before = (run / "records.jsonl").read_text()
    old = llm_agent.PINNED_MODEL
    other = next(m for m in llm_agent.MODEL_PRICES_USD_PER_MTOK if m != old)
    _move_pin(monkeypatch, other)
    wider = with_source(dataclasses.replace(spec, trials_per_condition=2), spec.source)
    with provider_seam(_fake_client_factory(ProviderLedger(), None), fake_key=True):
        with pytest.raises(ValueError) as exc:
            run_experiment(wider, out_dir=str(run), resume=True)
    message = str(exc.value)
    assert "model" in message and repr(old) in message and repr(other) in message
    assert (run / "manifest.json").read_text() == before
    assert (run / "records.jsonl").read_text() == lines_before


@pytest.mark.parametrize("field", ["model_created_at", "directive_sha256"])
def test_a_resume_refuses_a_moved_generation_or_system_prompt(tmp_path, field):
    spec, run = _live_run(tmp_path)
    manifest = json.loads((run / "manifest.json").read_text())
    assert manifest[field] is not None
    manifest[field] = "stamped-by-another-press"
    (run / "manifest.json").write_text(json.dumps(manifest))
    refusal = preflight(spec, out_dir=str(run), resume=True).refusal
    assert refusal is not None and field in str(refusal) and "stamped-by-another-press" in str(refusal)


def test_an_unchanged_identity_resumes(tmp_path):
    spec, run = _live_run(tmp_path)
    assert preflight(spec, out_dir=str(run), resume=True).refusal is None


def test_a_manifest_from_before_a_field_is_not_refused(tmp_path):
    spec, run = _live_run(tmp_path)
    manifest = json.loads((run / "manifest.json").read_text())
    del manifest["directive_sha256"], manifest["model_created_at"]
    (run / "manifest.json").write_text(json.dumps(manifest))
    assert preflight(spec, out_dir=str(run), resume=True).refusal is None


def test_the_manifest_stamps_the_identity_the_resume_compares():
    spec = load_spec(REPO_ROOT / "catalog/experiments/exp04-first-live.yaml")
    manifest = store._build_manifest(spec, 1, "t")
    assert {k: manifest[k] for k in store.model_identity(spec)} == store.model_identity(spec)


def test_a_scripted_store_resumes_after_the_directive_changes(tmp_path, monkeypatch):
    from alienbio.suite.spec import ExperimentSpec

    spec = ExperimentSpec(name="scripted", axes=(("rung", ("single",)),), drafter="conflict", agent="idle",
                          trials_per_condition=1, base_seed=1, fixed_dials={"levers": []})
    run_experiment(spec, out_dir=str(tmp_path / "run"))
    monkeypatch.setattr(store, "DEFAULT_DIRECTIVE", "another system prompt")
    assert preflight(spec, out_dir=str(tmp_path / "run"), resume=True).refusal is None
