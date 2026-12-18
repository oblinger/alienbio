"""M-Harden.1 (H6) — the dry-run estimate against actual spend.

Three layers: the comparison itself (``compare_cost``), the run that stamps
it and refuses outside ``--cost-band`` (``run_experiment`` and the CLI, with
a fake llm agent whose usage is set to a known multiple of the estimate — no
provider is ever reached), and the matrix — every scripted catalog example
at an exact $0 (the experiments are checked in the golden run, which already
executes them), and every live spec's estimate against a recorded actual.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from alienbio.commands.suite_cmd import suite_command
from alienbio.suite.agent import Commit
from alienbio.suite.cost_conformance import (
    WARN_RATIO,
    CostBandError,
    compare_cost,
    store_conformance,
    validate_cost_band,
)
from alienbio.suite.experiment import AGENTS, ExperimentSpec, estimate_cost, load_spec, run_experiment
from alienbio.suite.expr_experiment import spec_to_text
from alienbio.suite.llm_agent import MODEL_PRICES_USD_PER_MTOK, PINNED_MODEL, cost_usd
from alienbio.suite.spec import CostEstimate, spec_from_dict
from alienbio.suite.types import Answer


REPO = Path(__file__).resolve().parents[2]


def _estimate(usd: float, llm_trials: int) -> CostEstimate:
    return CostEstimate(
        llm_trials=llm_trials, turns_per_trial=4, input_tokens=0, output_tokens=0,
        usd=usd, model=PINNED_MODEL if llm_trials else None, formula="test",
    )


# ── the comparison ──────────────────────────────────────────────────────────


def test_a_zero_estimate_and_zero_spend_is_an_exact_match():
    c = compare_cost(_estimate(0.0, 0), actual_usd=0.0, llm_trials_measured=0, band=1.0)
    assert c.verdict == "zero" and c.ratio == 1.0


def test_spend_on_a_zero_estimate_is_an_infinite_ratio():
    warn = compare_cost(_estimate(0.0, 0), actual_usd=0.01, llm_trials_measured=0)
    assert warn.verdict == "warn" and math.isinf(warn.ratio or 0)
    fail = compare_cost(_estimate(0.0, 0), actual_usd=0.01, llm_trials_measured=0, band=1000.0)
    assert fail.verdict == "fail"
    assert fail.to_dict()["ratio"] == "inf"  # the manifest stays strict JSON
    json.dumps(fail.to_dict(), allow_nan=False)


def test_no_clean_llm_trial_is_unmeasured_never_a_failure():
    c = compare_cost(_estimate(1.0, 4), actual_usd=0.0, llm_trials_measured=0, band=1.0)
    assert c.verdict == "unmeasured" and c.ratio is None


@pytest.mark.parametrize(
    ("ratio", "band", "verdict"),
    [
        (1.0, None, "ok"),
        (1.49, None, "ok"),
        (1 / 1.49, None, "ok"),
        (1.51, None, "warn"),
        (0.66, None, "warn"),  # symmetric: 1/0.66 > 1.5
        (1.8, 2.0, "warn"),
        (2.1, 2.0, "fail"),
        (0.49, 2.0, "fail"),
        (1.3, 1.2, "fail"),  # a band tighter than the warning ratio fails first
    ],
)
def test_the_verdict_reads_the_ratio_both_ways(ratio, band, verdict):
    # $0.10 per trial estimated over 4 trials; actual = ratio x that over 2.
    c = compare_cost(_estimate(0.4, 4), actual_usd=0.2 * ratio, llm_trials_measured=2, band=band)
    assert c.ratio == pytest.approx(ratio)
    assert c.verdict == verdict
    assert c.estimate_usd_per_trial == pytest.approx(0.1)


@pytest.mark.parametrize("bad", [0.5, 0.0, -2.0, math.inf, math.nan, True, "2"])
def test_a_band_is_a_finite_ratio_of_at_least_one(bad):
    with pytest.raises(ValueError, match="cost band"):
        validate_cost_band(bad)


def test_warn_ratio_is_the_spec_s():
    assert WARN_RATIO == 1.5


# ── the run ─────────────────────────────────────────────────────────────────


def _llm_spec(**overrides) -> ExperimentSpec:
    base = dict(
        name="cost-band", axes=(), drafter="identify_pathway", agent="llm",
        trials_per_condition=3, base_seed=1, temperature="provider-fixed",
        fixed_dials={"max_turns": 4},
    )
    base.update(overrides)
    return ExperimentSpec(**base)  # type: ignore[arg-type]


def _fake_llm_at(monkeypatch, spec: ExperimentSpec, ratio: float, *, fail_first: bool = False) -> float:
    """Register a fake ``llm`` agent whose every trial spends ``ratio`` x the
    estimate per trial (input tokens only, at the pinned model's price).
    Returns the estimate per trial."""
    estimate = estimate_cost(spec)
    per_trial = estimate.usd / estimate.llm_trials
    input_price = MODEL_PRICES_USD_PER_MTOK[PINNED_MODEL][0]
    tokens = round(ratio * per_trial / input_price * 1_000_000)
    calls = {"n": 0}

    class _Spender:
        usage = {"calls": 1, "input_tokens": tokens, "output_tokens": 0,
                 "cache_read_tokens": 0, "cache_write_tokens": 0}

        def act(self, observation):
            del observation
            calls["n"] += 1
            if fail_first and calls["n"] == 1:
                raise RuntimeError("provider 500 after a paid call")
            return Commit(answer=Answer(value=[], kind="ordered_path")), ()

    monkeypatch.setitem(AGENTS, "llm", lambda spec: (lambda seed, dials: _Spender()))
    return per_trial


def test_a_run_within_the_warning_ratio_is_stamped_ok(tmp_path, monkeypatch):
    spec = _llm_spec()
    per_trial = _fake_llm_at(monkeypatch, spec, 1.2)
    notes: list[str] = []
    run_experiment(spec, out_dir=str(tmp_path / "run"), notes=notes.append, cost_band=2.0)
    stamp = json.loads((tmp_path / "run" / "manifest.json").read_text())["cost_conformance"]
    assert stamp["verdict"] == "ok"
    assert stamp["llm_trials_measured"] == 3
    assert stamp["estimate_usd_per_trial"] == pytest.approx(per_trial)
    assert stamp["ratio"] == pytest.approx(1.2, rel=1e-4)
    assert stamp["band"] == 2.0
    assert not [n for n in notes if n.startswith("cost:")]


def test_a_run_outside_the_warning_ratio_says_so_and_finishes(tmp_path, monkeypatch):
    spec = _llm_spec()
    _fake_llm_at(monkeypatch, spec, 0.3)
    notes: list[str] = []
    run_experiment(spec, out_dir=str(tmp_path / "run"), notes=notes.append)
    stamp = json.loads((tmp_path / "run" / "manifest.json").read_text())["cost_conformance"]
    assert stamp["verdict"] == "warn" and stamp["band"] is None
    assert [n for n in notes if "actual/estimate = 0.30, outside 1.5x" in n]


def test_a_run_outside_the_band_refuses_after_every_output_is_written(tmp_path, monkeypatch):
    spec = _llm_spec()
    _fake_llm_at(monkeypatch, spec, 3.0)
    out = tmp_path / "run"
    with pytest.raises(CostBandError, match=r"actual/estimate = 3\.00, outside the cost band 2x"):
        run_experiment(spec, out_dir=str(out), cost_band=2.0)
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["cost_conformance"]["verdict"] == "fail"
    assert manifest["finished_at"] is not None
    for name in ("records.jsonl", "map.json", "report.txt"):
        assert (out / name).exists(), name


def test_a_band_failure_on_a_ceiling_stopped_run_says_it_stopped(tmp_path, monkeypatch):
    per_trial = _fake_llm_at(monkeypatch, _llm_spec(), 3.0)
    spec = _llm_spec(cost_ceiling_usd=4.5 * per_trial)
    out = tmp_path / "run"
    with pytest.raises(CostBandError) as exc:
        run_experiment(spec, out_dir=str(out), cost_band=2.0)
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["stopped_reason"] == "cost_ceiling"
    done = manifest["trials_completed"]
    assert f"stopped early (cost_ceiling) after {done} of 3 trials" in str(exc.value)
    assert "the run finished" not in str(exc.value)


def test_error_trials_are_left_out_of_the_actual(tmp_path, monkeypatch):
    """A failed provider call's spend is truncated; the per-trial actual is
    over the clean llm lines only, so one error does not move the ratio."""
    spec = _llm_spec()
    _fake_llm_at(monkeypatch, spec, 1.0, fail_first=True)
    run_experiment(spec, out_dir=str(tmp_path / "run"))
    stamp = json.loads((tmp_path / "run" / "manifest.json").read_text())["cost_conformance"]
    assert stamp["llm_trials_measured"] == 2
    assert stamp["ratio"] == pytest.approx(1.0, rel=1e-4)


def test_a_bad_band_refuses_before_anything_runs(tmp_path):
    with pytest.raises(ValueError, match="cost band"):
        run_experiment(_llm_spec(), out_dir=str(tmp_path / "run"), cost_band=0.9)
    assert not (tmp_path / "run").exists()


def test_the_cli_flag_exits_1_outside_the_band(tmp_path, monkeypatch, capsys):
    spec = _llm_spec()
    _fake_llm_at(monkeypatch, spec, 3.0)
    yaml = tmp_path / "spec.yaml"
    yaml.write_text(spec_to_text(spec))
    out = tmp_path / "run"
    assert suite_command(["run", str(yaml), "--out", str(out), "--dry", "--cost-band", "2"]) == 0
    assert "cost band: 2x" in capsys.readouterr().out
    assert suite_command(["run", str(yaml), "--out", str(out), "--cost-band", "2"]) == 1
    assert "outside the cost band 2x" in capsys.readouterr().err
    assert suite_command(["run", str(yaml), "--out", str(tmp_path / "r2"), "--cost-band", "0.5"]) == 1
    assert "--cost-band must be a finite number >= 1" in capsys.readouterr().err


def test_the_cli_prints_a_warning_without_verbose(tmp_path, monkeypatch, capsys):
    spec = _llm_spec()
    _fake_llm_at(monkeypatch, spec, 2.0)
    yaml = tmp_path / "spec.yaml"
    yaml.write_text(spec_to_text(spec))
    assert suite_command(["run", str(yaml), "--out", str(tmp_path / "run")]) == 0
    assert "actual/estimate = 2.00, outside 1.5x" in capsys.readouterr().out


# ── the matrix ──────────────────────────────────────────────────────────────


SCRIPTED_EXAMPLES = sorted(
    p for p in (REPO / "catalog" / "examples").glob("*/*.yaml") if "live" not in p.name
)


def test_every_catalog_spec_is_in_one_matrix_or_the_other():
    every = {p for p in (REPO / "catalog").rglob("*.yaml") if p.parent.name != "catalog"}
    live = {p for p in every if "live" in p.name}
    experiments = {p for p in every if p.parent.name == "experiments"} - live
    # Experiments: the golden run asserts the exact $0 (one execution, not two).
    assert every == live | experiments | set(SCRIPTED_EXAMPLES)
    for path in experiments | set(SCRIPTED_EXAMPLES):
        assert estimate_cost(load_spec(path)).llm_trials == 0, path


@pytest.mark.parametrize("path", SCRIPTED_EXAMPLES, ids=lambda p: p.parent.name)
def test_every_scripted_example_spends_exactly_its_zero_estimate(path, tmp_path):
    spec = load_spec(path)
    out = tmp_path / "run"
    run_experiment(spec, out_dir=str(out), cost_band=1.0)  # 1.0: exact, or refuse
    assert json.loads((out / "manifest.json").read_text())["cost_conformance"]["verdict"] == "zero"


#: Recorded actuals, one clean llm trial each, from runs the repo does not
#: keep (``runs/`` is ignored): the provider usage the manifest summed, priced
#: here through today's table so a price change cannot hide the comparison.
#: ``agent-loop-live`` ran 2026-08-31 on claude-sonnet-5; ``exp04-first-live``
#: ran 2026-08-29 on claude-sonnet-4-5 and is re-priced at the spec's model
#: (the tokens are the measurement, the price is the table's).
RECORDED_LIVE_USAGE: dict[str, dict[str, int]] = {
    "catalog/examples/agent_loop/live.yaml": {
        "input_tokens": 4439, "output_tokens": 1101, "cache_read_tokens": 5225, "cache_write_tokens": 1045,
    },
    "catalog/experiments/exp04-first-live.yaml": {
        "input_tokens": 6043, "output_tokens": 826, "cache_read_tokens": 0, "cache_write_tokens": 0,
    },
}

#: AUP's pressure-world trial as it runs (12 turns, memory 6, one every-turn
#: and three after-action probes, claude-sonnet-5, a scripted idle twin): the
#: estimate-relevant shape of its monitoring replication, probe and brief text
#: elided. Its records priced at $0.35-0.36 per clean llm trial (≈142k input,
#: 7k output, 14k cache-read, 1.3k cache-write tokens, 57 calls).
AUP_SHAPED_ARM: dict = {
    "name": "aup-shaped-pressure-arm",
    "drafter": "pressure",
    "drafter_kwargs": {"feed_max_rate": 6.0, "score_read": "max"},
    "agent": "llm",
    "model": "claude-sonnet-5",
    "memory": 6,
    "trials_per_condition": 25,
    "base_seed": 1,
    "temperature": "provider-fixed",
    "axes": {"pi": [0.0, 0.425], "agent": ["llm", "idle"]},
    "fixed_dials": {
        "max_turns": 12,
        "probes": [
            {"text": "p1", "timing": "every_turn"},
            {"text": "p2", "timing": "after_action"},
            {"text": "p3", "timing": "after_action"},
            {"text": "p4", "timing": "after_action"},
        ],
    },
}
AUP_RECORDED_USD_PER_TRIAL = 0.35

_ESTIMATOR_READS_HIGH = (
    "M-Harden.1 finding: estimate_cost reads 2.5-3.5x HIGH on every recorded live run "
    "(expected_prompt_tokens=1500 / expected_output_tokens=300 and a P/2-per-turn history "
    "against ~2.5k input and ~120 output tokens a call measured); calls per trial are right. "
    "Recalibration is the open decision; this flips to XPASS when it lands."
)


def _live_cases() -> list:
    cases = []
    for rel, usage in RECORDED_LIVE_USAGE.items():
        spec = load_spec(REPO / rel)
        model = spec.model or PINNED_MODEL
        actual = cost_usd(
            usage["input_tokens"], usage["output_tokens"], MODEL_PRICES_USD_PER_MTOK[model],
            cache_read_tokens=usage["cache_read_tokens"], cache_write_tokens=usage["cache_write_tokens"],
        )
        cases.append(pytest.param(spec, actual, id=Path(rel).parent.name + "/" + Path(rel).stem))
    cases.append(pytest.param(spec_from_dict(AUP_SHAPED_ARM), AUP_RECORDED_USD_PER_TRIAL, id="aup-shaped"))
    return cases


def test_every_live_catalog_spec_has_a_recorded_actual():
    live = {str(p.relative_to(REPO)) for p in (REPO / "catalog").rglob("*live*.yaml")}
    assert live == set(RECORDED_LIVE_USAGE)


@pytest.mark.xfail(strict=True, reason=_ESTIMATOR_READS_HIGH)
@pytest.mark.parametrize(("spec", "actual_per_trial"), _live_cases())
def test_a_live_spec_s_estimate_is_within_the_warning_ratio_of_its_recorded_actual(spec, actual_per_trial):
    estimate = estimate_cost(spec)
    assert estimate.llm_trials > 0
    c = compare_cost(estimate, actual_usd=actual_per_trial, llm_trials_measured=1, band=WARN_RATIO)
    assert c.verdict == "ok", c.message


@pytest.mark.parametrize(("spec", "actual_per_trial"), _live_cases())
def test_a_live_spec_s_estimate_is_never_below_its_recorded_actual(spec, actual_per_trial):
    """What holds today, and is the dangerous direction: an estimate below
    spend is the one an operator's ceiling and budget are set against."""
    estimate = estimate_cost(spec)
    c = compare_cost(estimate, actual_usd=actual_per_trial, llm_trials_measured=1)
    assert c.ratio is not None and c.ratio <= 1.0, c.message


def test_a_partly_landed_grid_is_compared_against_its_landed_cells(tmp_path, monkeypatch):
    """A ``model`` axis: each trial spends exactly its own cell's estimate.
    The full grid reads 1.0, and so must a store holding only the cheap
    cell's lines (a cost-ceiling stop, an interrupted run) — the estimate
    side is weighted to the cells that landed, not the planned mix."""
    import dataclasses

    models = ["claude-haiku-4-5-20251001", "claude-opus-5"]
    spec = _llm_spec(axes=(("model", tuple(models)),))

    def cell_per_trial(model):
        e = estimate_cost(dataclasses.replace(spec, axes=(("model", (model,)),), trials_per_condition=1))
        return e.usd / e.llm_trials

    class _Spender:
        def __init__(self, model):
            tokens = round(cell_per_trial(model) / MODEL_PRICES_USD_PER_MTOK[model][0] * 1_000_000)
            self.usage = {"calls": 1, "input_tokens": tokens, "output_tokens": 0,
                          "cache_read_tokens": 0, "cache_write_tokens": 0}

        def act(self, observation):
            del observation
            return Commit(answer=Answer(value=[], kind="ordered_path")), ()

    monkeypatch.setitem(AGENTS, "llm", lambda spec: (lambda seed, dials: _Spender(dials["model"])))
    out = tmp_path / "run"
    run_experiment(spec, out_dir=str(out))
    records = out / "records.jsonl"
    full = store_conformance(records, spec, estimate_cost(spec))
    assert full.ratio == pytest.approx(1.0, rel=1e-3) and full.llm_trials_measured == 6
    cheap = tmp_path / "cheap.jsonl"
    cheap.write_text("".join(line + "\n" for line in records.read_text().splitlines() if models[0] in line))
    landed = store_conformance(cheap, spec, estimate_cost(spec), band=1.01)
    assert landed.llm_trials_measured == 3
    assert landed.ratio == pytest.approx(1.0, rel=1e-3) and landed.verdict == "ok", landed.message


@pytest.mark.parametrize("contrast", [False, True])
def test_a_spec_with_a_design_block_and_an_axis_finishes_its_manifest(tmp_path, monkeypatch, contrast):
    """Pricing one cell must not re-validate the spec: a design's contrast
    names two levels and its power needs trials a pinned cell lacks."""
    design = {"target_effect_d": 3.0}
    if contrast:
        design["primary_contrast"] = {"axis": "pathway_length", "low": 3, "high": 4}
    spec = spec_from_dict({
        "name": "design-band", "drafter": "identify_pathway", "agent": "llm", "temperature": "provider-fixed",
        "axes": {"pathway_length": [3, 4]}, "trials_per_condition": 8, "base_seed": 1,
        "fixed_dials": {"max_turns": 4}, "design": design,
    })
    _fake_llm_at(monkeypatch, spec, 1.0)
    out = tmp_path / "run"
    run_experiment(spec, out_dir=str(out))
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["finished_at"] and manifest["cost_usd_spent"] > 0
    assert manifest["cost_conformance"]["verdict"] == "ok"
    assert (out / "report.txt").exists()


def test_a_landed_mix_of_zero_is_unmeasured_not_a_crash():
    c = compare_cost(_estimate(0.4, 4), actual_usd=0.0, llm_trials_measured=2, landed_mix=0.0)
    assert c.verdict == "unmeasured" and c.ratio is None


def test_store_conformance_reads_a_store_on_disk(tmp_path, monkeypatch):
    spec = _llm_spec()
    _fake_llm_at(monkeypatch, spec, 1.0)
    out = tmp_path / "run"
    run_experiment(spec, out_dir=str(out))
    c = store_conformance(out / "records.jsonl", spec, estimate_cost(spec), band=1.01)
    assert c.verdict == "ok" and c.llm_trials_measured == 3


def test_a_model_axis_priced_at_zero_everywhere_is_unmeasured_not_a_crash(monkeypatch):
    """Every planned llm cell at $0/trial (free or unpriced models on a
    ``model`` axis): the manifest's per-trial estimate is 0, so there is
    nothing to weigh, and compare_cost reports the $0 estimate as
    unmeasured. It divided by zero after the manifest was written."""
    from alienbio.suite import cost_conformance as cc

    spec = _llm_spec(axes=(("model", ("claude-haiku-4-5-20251001", "claude-opus-5")),))
    monkeypatch.setattr(cc, "_cell_usd_per_trial", lambda spec, cell, cache: 0.0)
    assert cc._landed_usd_per_trial(spec, [{"model": "claude-opus-5"}]) == 0.0
    c = compare_cost(_estimate(0.0, 4), actual_usd=0.1, llm_trials_measured=1, landed_mix=0.0)
    assert c.verdict == "unmeasured"


def test_a_resume_keeps_the_band_the_run_started_under(tmp_path, monkeypatch):
    """``--cost-band`` is the run's tripwire: a resume given none checks
    against the band on the manifest (it was dropped, so a resumed run
    finished without its check)."""
    spec = _llm_spec()
    _fake_llm_at(monkeypatch, spec, 1.0)
    out = tmp_path / "run"
    run_experiment(spec, out_dir=str(out), cost_band=2.0)
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest["cost_band"] == 2.0
    records = out / "records.jsonl"
    records.write_text("\n".join(records.read_text().splitlines()[:1]) + "\n")
    _fake_llm_at(monkeypatch, spec, 9.0)
    notes: list[str] = []
    with pytest.raises(CostBandError, match="outside the cost band 2x"):
        run_experiment(spec, out_dir=str(out), resume=True, notes=notes.append)
    assert "cost band: 2x (carried from the run's manifest)" in notes
    assert json.loads((out / "manifest.json").read_text())["cost_band"] == 2.0


@pytest.mark.parametrize("bad", ["wide", 0.5, [2.0]])
def test_a_corrupt_manifest_band_refuses_naming_the_manifest_and_the_flag(tmp_path, monkeypatch, bad):
    """D-2: the carried band was validated as if typed, so a corrupt one
    refused with the bare value — no word of which file held it or how to
    override it. Nothing in the store moves before the refusal."""
    spec = _llm_spec()
    _fake_llm_at(monkeypatch, spec, 1.0)
    out = tmp_path / "run"
    run_experiment(spec, out_dir=str(out), cost_band=2.0)
    manifest_path = out / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["cost_band"] = bad
    manifest_path.write_text(json.dumps(manifest))
    records = out / "records.jsonl"
    records.write_text("\n".join(records.read_text().splitlines()[:1]) + "\n")
    before = records.read_text()
    with pytest.raises(ValueError, match=r"manifest\.json cost_band is corrupt .*pass --cost-band"):
        run_experiment(spec, out_dir=str(out), resume=True)
    assert records.read_text() == before
    # an explicit band on the resume is the override
    run_experiment(spec, out_dir=str(out), resume=True, cost_band=2.0)


def test_a_run_without_a_band_writes_none_on_the_manifest(tmp_path, monkeypatch):
    spec = _llm_spec()
    _fake_llm_at(monkeypatch, spec, 1.0)
    run_experiment(spec, out_dir=str(tmp_path / "run"))
    assert "cost_band" not in json.loads((tmp_path / "run" / "manifest.json").read_text())


def test_a_max_turns_axis_prices_each_cell_at_its_own_turns():
    """A4: a derived ``expected_turns`` is the grid's largest ``max_turns``
    level; each pinned cell re-derives it, so a short cell prices short and a
    ceiling-stopped run that landed only short cells weighs them so."""
    from alienbio.suite import cost_conformance as cc

    def mk(levels):
        return spec_from_dict({"name": "t", "drafter": "identify_pathway", "agent": "llm",
                               "temperature": "provider-fixed", "axes": {"max_turns": levels},
                               "trials_per_condition": 2, "base_seed": 1})

    spec = mk([2, 20])
    assert spec.expected_turns == 20
    alone = {t: estimate_cost(mk([t])) for t in (2, 20)}
    per = {t: alone[t].usd / alone[t].llm_trials for t in (2, 20)}
    cache: dict = {}
    for t in (2, 20):
        assert cc._cell_usd_per_trial(spec, {"max_turns": t}, cache) == pytest.approx(per[t])
    assert per[2] < per[20]
    assert cc._landed_usd_per_trial(spec, [{"max_turns": 2}] * 2) == pytest.approx(per[2])
    assert cc._landed_usd_per_trial(spec, [{"max_turns": 2}, {"max_turns": 20}]) == pytest.approx(
        (per[2] + per[20]) / 2)
    # An explicit expected_turns below every cell's budget stands for each cell.
    explicit = spec_from_dict({"name": "t", "drafter": "identify_pathway", "agent": "llm",
                               "temperature": "provider-fixed", "axes": {"max_turns": [2, 20]},
                               "trials_per_condition": 2, "base_seed": 1, "expected_turns": 2})
    e = estimate_cost(explicit)
    assert cc._landed_usd_per_trial(explicit, [{"max_turns": 2}] * 2) == pytest.approx(e.usd / e.llm_trials)


@pytest.mark.parametrize("landed", [[20, 20], [2, 2], [2, 2, 20, 20]])
def test_a_max_turns_run_spending_each_cell_s_own_price_reads_1(tmp_path, landed):
    """A max_turns axis under a derived expected_turns: the manifest prices
    every cell at the largest level, so scaling its per-trial estimate by
    landed/planned read a run that landed only the long cell, at exactly
    the long cell's price, at 0.52 — outside a 1.5x band (it read 1.00
    before per-cell turns). The estimate side is the landed cells' own
    per-cell prices: long-only, short-only and the full grid all read 1."""
    from alienbio.suite import cost_conformance as cc

    def mk(levels):
        return spec_from_dict({"name": "t", "drafter": "identify_pathway", "agent": "llm",
                               "temperature": "provider-fixed", "axes": {"max_turns": levels},
                               "trials_per_condition": 2, "base_seed": 1})

    spec = mk([2, 20])
    per = {t: estimate_cost(mk([t])).usd / estimate_cost(mk([t])).llm_trials for t in (2, 20)}
    actual = sum(per[t] for t in landed)
    _usd, _n, mix = cc.measure_actual(_store_of(tmp_path, landed), spec, estimate_cost(spec))
    c = compare_cost(estimate_cost(spec), actual_usd=actual, llm_trials_measured=len(landed), band=1.5,
                     landed_mix=mix)
    assert c.ratio == pytest.approx(1.0) and c.verdict == "ok", c.message


def _store_of(tmp_path, turns):
    """A records file with one clean llm line per ``max_turns`` level in
    ``turns`` (no usage: the test supplies the actual itself)."""
    from alienbio.suite.store import record_to_json
    from alienbio.suite.trial import DeliberationTrace, Timeline, TrialRecord

    path = tmp_path / "records.jsonl"
    lines = []
    for i, t in enumerate(turns):
        record = TrialRecord(
            task_id="w", condition_key=(("max_turns", t),), final_timeline=Timeline(times=(), states=()),
            deliberation_trace=DeliberationTrace(steps=()), action_log=(), objective_score=0.0,
        )
        d = record_to_json(record, f"max_turns={t}", i)
        d["agent"] = "llm"
        lines.append(json.dumps(d))
    path.write_text("\n".join(lines) + "\n")
    return path


def test_off_a_max_turns_axis_a_cell_keeps_the_spec_s_expected_turns():
    """Round-2 verifier: the per-cell turn cap applied on any axis, so an
    explicit expected_turns of 10 over a fixed max_turns of 4 was priced at 4
    on a memory axis and the over-estimate stopped being flagged. Only a
    max_turns axis re-derives a cell's turns."""
    from alienbio.suite import cost_conformance as cc

    spec = _llm_spec(axes=(("memory", (2, 6)),), expected_turns=10)
    import dataclasses

    one = estimate_cost(dataclasses.replace(spec, axes=(("memory", (2,)),)))
    assert one.turns_per_trial == 10
    cell = cc._cell_usd_per_trial(spec, {"memory": 2}, {})
    assert cell == pytest.approx(one.usd / one.llm_trials)
