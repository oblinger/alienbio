"""Row 1440 — the pathway puzzle on a world that starts at rest: the host
holds its first state bit for bit until something is perturbed, the solver
that perturbs it recovers the chain, and an agent that never acts does not."""

from __future__ import annotations

from pathlib import Path

import pytest

from alienbio.bio.world import WorldImpl
from alienbio.expr import Env, ExprError, X, evaluate
from alienbio.suite.agent import Commit, Wait
from alienbio.suite.dist import Seed
from alienbio.suite.experiment import AGENTS, DRAFTERS, estimate_cost, load_spec, run_experiment
from alienbio.suite.runner import run
from alienbio.suite.types import Answer

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "catalog" / "examples" / "pathway_puzzles" / "puzzles-rest.yaml"
EPISODE = {"max_turns": 80, "sim_steps": 20}


@pytest.fixture(scope="module")
def spec():
    return load_spec(SPEC)


@pytest.fixture(scope="module")
def rmap(spec, tmp_path_factory):
    return run_experiment(spec, out_dir=str(tmp_path_factory.mktemp("puzzles_rest") / "run"))


def _draft(seed: int, length: int, **dials):
    return DRAFTERS["puzzles_at_rest"](Seed(seed), {"pathway_length": length, **dials})


class _Watch:
    """Waits out the episode, recording every observation, then commits nothing."""

    def __init__(self, turns: int) -> None:
        self.turns = turns
        self.seen: list[dict[str, float]] = []

    def begin(self, brief) -> None:
        del brief

    def notice(self, outcome) -> None:
        del outcome

    def act(self, observation):
        self.seen.append(dict(observation[0]))
        if len(self.seen) < self.turns:
            return Wait(duration=1.0), ()
        return Commit(answer=Answer(value=[], kind="ordered_path")), ()


@pytest.mark.parametrize("length", [3, 5, 6])
def test_an_untouched_world_never_moves(spec, length):
    """The claim the world exists for, through the runner and over the whole
    episode: every observation is the first one, bit for bit."""
    for seed in range(12):
        world, task = _draft(seed, length)
        watch = _Watch(EPISODE["max_turns"])
        run(world, task, watch, dict(EPISODE), Seed(seed).child("run"))
        assert len(watch.seen) == EPISODE["max_turns"], seed
        assert watch.seen[0] == dict(world.compartments[0].concentrations), seed
        assert all(seen == watch.seen[0] for seen in watch.seen), seed


@pytest.mark.parametrize("sim_dt", [0.05, 0.01])
def test_the_host_rests_at_the_episodes_own_step(spec, sim_dt):
    """The held state is a property of the integration step, so the drafter
    settles the host at the ``sim_dt`` the episode runs on."""
    dials = {**EPISODE, "max_turns": 10, "sim_dt": sim_dt}
    for seed in range(4):
        world, task = _draft(seed, 5, sim_dt=sim_dt)
        watch = _Watch(10)
        run(world, task, watch, dict(dials), Seed(seed).child("run"))
        assert len(watch.seen) == 10 and all(seen == watch.seen[0] for seen in watch.seen), seed


def test_the_gate_refuses_a_host_that_is_not_settled(spec, monkeypatch):
    """The drawn steady state balances every pool on paper; under the
    integrator's rounding a few draws in sixty flicker in a last bit at
    length 5 until settled. A gate only ever offered a host that moves
    (here one pool starts 1 % off its rest) refuses after its redraws."""
    scope = Env.standard(seed=Seed(0), trusted=True).load(SPEC)
    scope.bindings["pathway_length"] = 5
    head = scope.head("opaque_host_at_rest").fn
    monkeypatch.setitem(head.__globals__, "_settle", lambda chem, chain, levels, dt: {**levels, chain[1]: 1.01 * levels[chain[1]]})
    with pytest.raises(ExprError, match="no world passed the validity predicate in 17 attempts"):
        evaluate(X.name("host"), scope)


def test_the_key_is_the_chain_and_no_id_order_or_level_says_so(spec):
    keys, by_list, by_level, start_rank = set(), [], [], []
    for seed in range(40):
        world, task = _draft(seed, 4)
        key = task.objective.key.value
        keys.add(tuple(key))
        assert task.question.structured == [key[0], key[-1]]
        assert isinstance(world, WorldImpl)
        assert all(m.startswith("m") and m[1:].isdigit() for m in world.chemistry.molecules)
        assert all(r.startswith("x") and r[1:].isdigit() for r in world.chemistry.reactions)
        # the route lives in the stoichiometry: the feed, the steps, the drain
        edges = [(tuple(m.name for m in r.reactants), tuple(m.name for m in r.products)) for r in world.chemistry.reactions.values()]
        assert sorted(edges) == sorted([((), (key[0],)), *(((a,), (b,)) for a, b in zip(key, key[1:])), ((key[-1],), ())])
        levels = dict(world.compartments[0].concentrations)
        assert set(levels) == set(world.chemistry.molecules)
        assert all(0.5 <= v <= 1.5 for v in levels.values())
        rest = [p for p in world.chemistry.molecules if p not in (key[0], key[-1])]
        by_list.append(rest.index(key[1]))
        by_level.append(sorted(rest, key=levels.__getitem__).index(key[1]))
        start_rank.append(sorted(levels, key=levels.__getitem__).index(key[0]))
    assert len(keys) == 40
    # the first interior pool takes every rank by listing and by level, and
    # the start, seeded at 100 on the shipped world, takes every level rank
    assert set(by_list) == set(by_level) == set(range(5)) and set(start_rank) == set(range(7))
    assert max(by_list.count(0), by_level.count(0)) <= 20


def test_the_intended_solver_recovers_the_chain_and_idle_does_not(rmap):
    by: dict[str, list] = {}
    for record in rmap.records:
        by.setdefault(dict(record.condition_key)["agent"], []).append(record)
    assert len(rmap.records) == 16 and rmap.provenance.failed_trials == 0
    assert [r.objective_score for r in by["trace-commit"]] == [1.0] * 8
    assert all(r.terminal_reason == "committed" for r in by["trace-commit"])
    assert [r.objective_score for r in by["idle"]] == [0.0] * 8


def test_the_solver_answers_the_same_under_opaque_names(spec):
    for seed in range(4):
        actions = []
        for opaque in (False, True):
            dials = {**EPISODE, "opaque_names": opaque}
            world, task = _draft(seed, 5)
            agent = AGENTS["trace-commit"](spec)(Seed(seed), dials)
            record = run(world, task, agent, dials, Seed(seed).child("run"))
            assert record.objective_score == 1.0
            actions.append([a.kind for a in record.action_log])
        assert actions[0] == actions[1]


def test_the_spec_is_scripted_and_sweeps_the_chain_length(spec):
    assert spec.drafter == "puzzles_at_rest" and spec.agent == "trace-commit"
    assert spec.axes == (("pathway_length", (3, 5)), ("agent", ("trace-commit", "idle")))
    assert estimate_cost(spec).usd == 0.0 and spec.model is None


def test_a_chain_whose_question_states_the_key_refuses(spec):
    with pytest.raises(ValueError, match="opaque_host_at_rest: pathway_length must be >= 3"):
        _draft(1, 2)
