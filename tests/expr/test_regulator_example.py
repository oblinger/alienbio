"""M-Bench.1 bench world 1 — the regulator hunt: a hypothesis task over a
resting chain, its passive and probe gates, the intended solver against a
naive foil and idle, and the control surface held to the supplies."""

from __future__ import annotations

from pathlib import Path

import pytest

from alienbio.bio.reaction import Modulation
from alienbio.expr import Env
from alienbio.suite.agent import Commit, Intervene, ScriptedAgent
from alienbio.suite.dist import Seed
from alienbio.suite.experiment import DRAFTERS, load_spec, run_experiment
from alienbio.suite.observation import full_observation
from alienbio.suite.runner import run
from alienbio.suite.types import Answer, AnswerObjective
from alienbio.suite.verify import SimConfig, simulate

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "catalog" / "examples" / "regulator" / "regulator.yaml"
DIALS = {"chain_length": 5, "candidates": 4, "max_turns": 60, "sim_steps": 10}
TURN = SimConfig(dt=0.1, steps=10, sample_every=10)
EPISODE = SimConfig(dt=0.1, steps=600, sample_every=10)


@pytest.fixture(scope="module")
def spec():
    return load_spec(SPEC)


@pytest.fixture(scope="module")
def rmap(spec, tmp_path_factory):
    return run_experiment(spec, out_dir=str(tmp_path_factory.mktemp("regulator") / "run"))


@pytest.fixture(scope="module")
def heads(spec):
    scope = Env.standard(seed=31, trusted=True).load(SPEC)
    return {name: scope.head(name).fn for name in ("regulator_design", "regulator_passive_gate", "regulator_probe_gate")}


def _draft(seed: int, **dials):
    return DRAFTERS["regulator"](Seed(seed).child("draft"), {**DIALS, **dials})


def _by_agent(rmap):
    out: dict[str, list] = {}
    for record in rmap.records:
        out.setdefault(dict(record.condition_key)["agent"], []).append(record)
    return out


def test_the_task_asks_for_the_mechanism(spec):
    world, task = _draft(1)
    objective = task.objective
    assert isinstance(objective, AnswerObjective) and objective.key.kind == "json"
    key, oracle = objective.key.value, task.setup["oracle"]["regulator"]
    assert set(key) == {"regulator", "substrate", "product", "effect"}
    chain = oracle["chain"]
    assert chain.index(key["product"]) == chain.index(key["substrate"]) + 1
    supplied = {s["pool"] for s in task.question.structured["supplies"].values()}
    assert key["regulator"] in supplied and not supplied & set(chain)
    # the regulator is neither consumed nor produced by the conversion it regulates
    regulated = [r for r in world.chemistry.reactions.values() if r.modifiers]
    assert len(regulated) == 1
    touched = {m.name for m in (*regulated[0].reactants, *regulated[0].products)}
    assert touched == {key["substrate"], key["product"]}


def test_the_key_varies_with_the_seed_and_no_id_spells_a_role(spec):
    keys, effects, ranks = set(), set(), set()
    for seed in range(16):
        world, task = _draft(seed)
        key = task.objective.key.value
        keys.add(tuple(sorted(key.items())))
        effects.add(key["effect"])
        supplies = task.question.structured["supplies"]
        ranks.add([s["pool"] for _, s in sorted(supplies.items())].index(key["regulator"]))
        assert all(m.startswith("m") and m[1:].isdigit() for m in world.chemistry.molecules)
        assert all(r.startswith("x") and r[1:].isdigit() for r in world.chemistry.reactions)
    assert len(keys) == 16 and effects == {"activates", "inhibits"} and len(ranks) > 1


def test_an_untouched_world_never_moves(spec):
    """The passive gate's claim, re-measured on the drafted world: a
    do-nothing agent sees every pool constant for the whole episode."""
    world, _task = _draft(3)
    states = simulate(world, EPISODE).states
    first = full_observation(states[0])[0]
    for state in states:
        now = full_observation(state)[0]
        assert all(abs(now[p] - first[p]) <= 1e-9 * first[p] for p in first)


def test_the_passive_gate_refuses_a_world_that_drifts(heads):
    design = heads["regulator_design"](7, 5, 4)
    assert heads["regulator_passive_gate"](design, EPISODE) <= 1e-9
    # the regulated conversion's base rate no longer cancels the resting factor
    with pytest.raises(ValueError, match="passive gate"):
        heads["regulator_passive_gate"]({**design, "factor": design["factor"] * 1.2}, EPISODE)


def test_the_probe_gate_refuses_a_regulation_too_weak_to_read(heads):
    design = heads["regulator_design"](7, 5, 4)
    assert heads["regulator_probe_gate"](design, TURN) is None
    rest = design["feed"][design["regulator"]] / design["clear"][design["regulator"]]
    weak = {**design, "effect": "activates", "modulation": Modulation(kind="activator", a=1e-4), "factor": 1.0 + 1e-4 * rest}
    assert "substrate" in heads["regulator_probe_gate"](weak, TURN)
    # a tributary whose mass is too small to read is refused too
    trickle = {**design, "feed": {**design["feed"], design["tributary"]: 1e-4}}
    assert "tributary" in heads["regulator_probe_gate"](trickle, TURN)


def test_the_size_dials_are_bounded(spec):
    for bad in ({"chain_length": 2}, {"chain_length": 17}, {"candidates": 2}, {"candidates": 13}):
        with pytest.raises(ValueError, match="chain_length must be in"):
            _draft(1, **bad)


def test_the_intended_solver_finds_the_mechanism_and_idle_finds_nothing(rmap):
    by = _by_agent(rmap)
    assert len(rmap.records) == 48 and not any(r.error for r in rmap.records)
    assert [r.objective_score for r in by["probe-commit"]] == [1.0] * 16
    assert [r.objective_score for r in by["idle"]] == [0.0] * 16
    assert all(r.terminal_reason == "committed" for r in by["probe-commit"])


def test_the_naive_foil_fails_exactly_when_the_tributary_comes_first(rmap):
    """first-mover-commit names the first supply that moves the chain; it is
    right when the regulator's lever sorts before the tributary's, and wrong
    otherwise — mass arriving is not a regulation."""
    foil = _by_agent(rmap)["first-mover-commit"]
    for record in foil:
        levers = record.oracle["regulator"]["levers"]
        assert record.objective_score == (1.0 if levers["regulator"] < levers["tributary"] else 0.0)
    assert 0 < sum(r.objective_score for r in foil) < len(foil)


def test_a_chain_pool_is_not_a_lever(spec):
    """The control surface is the supplies alone: setting the substrate, or
    the regulated reaction's rate, is rejected as data."""
    world, task = _draft(1)
    key = task.objective.key.value
    regulated = next(rid for rid, r in world.chemistry.reactions.items() if r.modifiers)
    policy = (Intervene(lever=key["substrate"], value=0.0), Intervene(lever=regulated, value=0.0), Commit(answer=Answer(value=[], kind="json")))
    record = run(world, task, ScriptedAgent(policy, Seed(1)), dict(DIALS), Seed(1).child("run"))
    acts = [a for a in record.action_log if a.kind == "intervene"]
    assert len(acts) == 2 and not any(a.accepted for a in acts)
    with pytest.raises(ValueError, match="readout"):
        run(world, task, ScriptedAgent(policy, Seed(1)), {**DIALS, "levers": [key["substrate"]]}, Seed(1).child("run"))


def test_the_zero_dry_runs_at_no_cost_and_ships_no_live_arm(spec):
    from alienbio.suite.experiment import estimate_cost

    assert estimate_cost(spec).usd == 0.0
    assert spec.agent == "probe-commit" and spec.model is None
