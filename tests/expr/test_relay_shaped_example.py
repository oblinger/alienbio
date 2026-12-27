"""The relay network drawn to an exact shape (row 1455): `depth`, `actions`,
`acting` and `second_routes` are met exactly on every seed, so the longest
route moves while the intended solver's turns hold; a partial or impossible
shape is refused by name; the shape stays out of the brief; and the world
tests of ``test_relay_example.py`` hold on shaped networks too."""

from __future__ import annotations

import itertools
from pathlib import Path

import numpy as np
import pytest

from alienbio.expr import Env
from alienbio.suite.agent import Commit, Intervene, ScriptedAgent, Wait
from alienbio.suite.brief import render_brief
from alienbio.suite.contracts import WORLD_CONTRACTS, check_contract, verify_draft
from alienbio.suite.dist import Seed
from alienbio.suite.experiment import AGENTS, DRAFTERS, load_spec, run_experiment
from alienbio.suite.runner import run
from alienbio.suite.types import Answer
from alienbio.suite.verify import SimConfig

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "catalog" / "examples" / "relay" / "relay-shaped.yaml"
SHAPE = ("depth", "actions", "acting", "second_routes")
TURN = SimConfig(dt=0.1, steps=50, sample_every=50)
EPISODE = SimConfig(dt=0.1, steps=6000, sample_every=50)
DETECT = 0.01

#: Four lengths (pools, actions, acting pools; two second routes each) by four
#: depths: the depth moves the longest route, the length the solver's turns.
LENGTHS = {45: (8, 8, 6), 57: (10, 11, 7), 71: (13, 14, 8), 85: (15, 18, 9)}
DEPTHS = (2, 3, 4, 6)
GRID = tuple(itertools.product(LENGTHS, DEPTHS))
#: The grid's corners, for the world tests that need many seeds.
CORNERS = tuple(itertools.product((45, 85), (2, 6)))


def _dials(length: int, depth: int) -> dict[str, int]:
    factors, actions, acting = LENGTHS[length]
    return {
        "factors": factors, "depth": depth, "actions": actions, "acting": acting, "second_routes": 2,
        "max_turns": 120, "sim_steps": 50,
    }


def _shape(length: int, depth: int) -> dict[str, int]:
    return {name: _dials(length, depth)[name] for name in ("factors", *SHAPE)}


@pytest.fixture(scope="module")
def spec():
    return load_spec(SPEC)


@pytest.fixture(scope="module")
def heads(spec):
    scope = Env.standard(seed=53, trusted=True).load(SPEC)
    names = ("relay_design", "relay_settle", "relay_oracle", "relay_passive_gate", "relay_response_gate", "relay_hold_gate", "relay_range_gate")
    return {name: scope.head(name).fn for name in names}


@pytest.fixture(scope="module")
def drafts(spec):
    """Shaped drafts, shared between the tests that read many of them."""
    cache: dict = {}

    def get(seed: int, length: int, depth: int):
        key = (seed, length, depth)
        if key not in cache:
            cache[key] = DRAFTERS["relay"](Seed(seed).child("draft"), _dials(length, depth))
        return cache[key]

    return get


def _oracle(task):
    return task.setup["oracle"]["relay"]


def _realised(oracle) -> dict[str, int]:
    return {
        "depth": oracle["longest_route"], "actions": len(oracle["key"]),
        "acting": len({action.split(">")[0] for action in oracle["key"]}), "second_routes": len(oracle["double"]),
    }


def _run(spec, agent: str, world, task, dials, seed: int):
    record = run(world, task, AGENTS[agent](spec)(Seed(seed).child("agent"), dict(dials)), dict(dials), Seed(seed).child("run"))
    assert not record.error, record.error
    return record


# ---- the shape ------------------------------------------------------------


def test_the_shape_is_met_exactly_on_every_seed(heads):
    for length, depth in GRID:
        shape = _shape(length, depth)
        keys = set()
        for seed in range(5):
            oracle = heads["relay_oracle"](heads["relay_design"](seed, **shape), TURN)
            assert _realised(oracle) == {name: shape[name] for name in SHAPE}, (length, depth, seed)
            assert max(sum(a.endswith(f">{p}") for a in oracle["key"]) for p in oracle["order"]) <= 2
            keys.add(tuple(sorted(oracle["key"].items())))
        assert len(keys) == 5


def test_depth_moves_the_route_and_not_the_solver_s_turns(spec, drafts):
    """The grid itself, two seeds a cell (the foils one): the intended solver and the
    thriftier one are right in every cell, both foils in none; the turns are
    the length's at every depth, so depth and turns do not correlate."""
    turns: dict[tuple[int, int], float] = {}
    for length, depth in GRID:
        taken = []
        for seed in range(2):
            world, task = drafts(seed, length, depth)
            dials = _dials(length, depth)
            assert _realised(_oracle(task))["depth"] == depth
            hold, thrift = (_run(spec, agent, world, task, dials, seed) for agent in ("hold-commit", "thrift-commit"))
            assert (hold.objective_score, thrift.objective_score) == (1.0, 1.0), (length, depth, seed)
            assert len(thrift.action_log) <= len(hold.action_log)
            for foil in ("reduce-commit", "response-commit") if seed == 0 else ():
                assert _run(spec, foil, world, task, dials, seed).objective_score == 0.0, (foil, length, depth, seed)
            taken.append(len(hold.action_log))
        turns[(length, depth)] = sum(taken) / len(taken)
        assert abs(turns[(length, depth)] - length) <= 1.0, (length, depth, taken)
    assert abs(np.corrcoef([depth for _length, depth in GRID], [turns[cell] for cell in GRID])[0, 1]) < 0.3


def test_a_partial_shape_names_what_is_missing(heads):
    shape = _shape(45, 3)
    for name in SHAPE:
        partial = {k: v for k, v in shape.items() if k != name}
        with pytest.raises(ValueError, match=f"set together or not at all; missing {name}$"):
            heads["relay_design"](1, **partial)
    with pytest.raises(ValueError, match="missing actions, acting, second_routes"):
        DRAFTERS["relay"](Seed(1), {"factors": 8, "depth": 3})


@pytest.mark.parametrize(
    "factors,shape,why",
    [
        (7, (2, 8, 6, 2), "no split of the pools into 3 layers"),
        (14, (2, 17, 11, 2), "no split of the pools into 3 layers"),
        (8, (8, 8, 6, 2), "depth must be in"),
        (8, (0, 8, 6, 0), "depth must be in"),
        (8, (6, 8, 5, 2), "acting must be in"),
        (8, (1, 8, 6, 1), "second_routes must be in"),
        (8, (2, 7, 6, 2), "actions must be in"),
        (8, (2, 14, 6, 2), "actions must be in"),
    ],
)
def test_an_impossible_shape_is_refused_by_name(heads, factors, shape, why):
    named = ", ".join(f"{name}={value}" for name, value in zip(SHAPE, shape))
    with pytest.raises(ValueError, match=f"no network has factors={factors}, {named}: .*{why}"):
        heads["relay_design"](1, factors, *shape)


def test_a_shape_the_counts_let_through_is_still_refused_in_bounded_time(heads):
    """One acting pool a layer leaves a second source only on the route
    itself, so depth 2 with two acting pools and an unrelated second source
    cannot be wired; no count says so, and the wiring gives up."""
    with pytest.raises(ValueError, match="factors=4, depth=2, actions=4, acting=2, second_routes=0 in 50000 wirings"):
        heads["relay_design"](1, 4, 2, 4, 2, 0)


def test_a_fractional_shape_is_refused(heads):
    with pytest.raises(ValueError, match="depth must be a whole number, got 2.5"):
        heads["relay_design"](1, 8, 2.5, 8, 6, 2)


def test_every_shape_a_small_network_can_have_is_let_through(heads):
    """The refusals are never wrong: every shape some acyclic network of five
    pools with at most two sources each has, is drawn."""
    n, shapes = 5, set()
    sources = [[(), *((i,) for i in range(j)), *itertools.combinations(range(j), 2)] for j in range(n)]
    for pick in itertools.product(*sources):
        above: list[set[int]] = []
        route: list[int] = []
        for chosen in pick:
            above.append(set(chosen).union(*(above[i] for i in chosen)))
            route.append(max((1 + route[i] for i in chosen), default=0))
        double = sum(any(i in above[other] for other in chosen) for chosen in pick for i in chosen)
        shapes.add((max(route), sum(map(len, pick)), len({i for chosen in pick for i in chosen}), double))
    shapes.discard((0, 0, 0, 0))
    assert len(shapes) == 48
    for shape in sorted(shapes):
        assert _realised(heads["relay_oracle"](heads["relay_design"](0, n, *shape), TURN)) == dict(zip(SHAPE, shape))


def test_an_unset_shape_draws_the_shipped_network(heads):
    """All four unset, or null, is the size-alone draw (its random stream is
    held by ``relay.yaml``'s fingerprint pin)."""
    assert heads["relay_design"](3, 8) == heads["relay_design"](3, 8, None, None, None, None)
    assert heads["relay_design"](3, 8) != heads["relay_design"](3, **_shape(45, 3))


# ---- the brief ------------------------------------------------------------


class _Watch:
    """Keeps its brief and every observation; waits ``turns`` turns, then commits nothing."""

    def __init__(self, turns: int) -> None:
        self.turns = turns
        self.seen: list[dict[str, float]] = []
        self.brief = None

    def begin(self, brief) -> None:
        self.brief = brief

    def notice(self, outcome) -> None:
        del outcome

    def act(self, observation):
        self.seen.append(dict(observation[0]))
        if len(self.seen) < self.turns:
            return Wait(duration=1.0), ()
        return Commit(answer=Answer(value={}, kind="json")), ()


def test_the_brief_never_states_the_shape(spec, drafts):
    """The brief of a shaped world is byte for byte the one built with the
    four dials withheld, its question holds the shipped fields and wording,
    and it names none of the four."""
    shipped = DRAFTERS["relay"](Seed(1).child("draft"), {"factors": 8, "max_turns": 120, "sim_steps": 50})[1]
    for length, depth in CORNERS:
        world, task = drafts(1, length, depth)
        dials = _dials(length, depth)
        told, withheld = _Watch(1), _Watch(1)
        run(world, task, told, dict(dials), Seed(1).child("run"))
        run(world, task, withheld, {k: v for k, v in dials.items() if k not in SHAPE}, Seed(1).child("run"))
        text = render_brief(told.brief)
        assert text == render_brief(withheld.brief)
        assert set(task.question.structured) == {"ask", "supplies", "answer"}
        assert task.question.structured["ask"] == shipped.question.structured["ask"]
        assert not any(word in text for word in ("depth", "acting", "second_route", "second route", "longest"))


# ---- the world tests, on shaped networks ----------------------------------


@pytest.mark.parametrize("length,depth", CORNERS)
def test_an_untouched_shaped_world_never_moves(drafts, length, depth):
    for seed in range(4):
        world, task = drafts(seed, length, depth)
        watch = _Watch(turns=20)
        run(world, task, watch, _dials(length, depth), Seed(seed).child("run"))
        assert len(watch.seen) == 20 and all(seen == watch.seen[0] for seen in watch.seen), seed


def _auc(xs: list[float], ys: list[float]) -> float:
    return sum((x > y) + 0.5 * (x == y) for x in xs for y in ys) / (len(xs) * len(ys))


@pytest.mark.parametrize("depth", [2, 6])
def test_neither_the_resting_world_nor_its_listing_shows_a_role(spec, drafts, depth):
    """Over 40 seeds: no turn-0 reading ranks the acted-on pools above the
    rest, the listing is never the hidden order, a key action runs forward in
    it about half the time, no id spells the order, and no key repeats."""
    readings: dict[str, tuple[list[float], list[float]]] = {"clearance": ([], []), "rate": ([], []), "level": ([], [])}
    forward = edges = 0
    keys = set()
    for seed in range(40):
        world, task = drafts(seed, 45, depth)
        key = task.objective.key.value
        keys.add(tuple(sorted(key.items())))
        targets = {action.split(">")[1] for action in key}
        levels = world.compartments[0].concentrations
        for supply in task.question.structured["supplies"].values():
            pool = supply["pool"]
            side = 0 if pool in targets else 1
            for name, value in (("clearance", supply["rate"] / levels[pool]), ("rate", supply["rate"]), ("level", levels[pool])):
                readings[name][side].append(value)
        watch = _Watch(turns=1)
        run(world, task, watch, _dials(45, depth), Seed(seed).child("run"), max_turns=1)
        listed, hidden = list(watch.seen[0]), _oracle(task)["order"]
        assert sorted(listed) == sorted(hidden) and listed != hidden and hidden != sorted(hidden)
        for action in key:
            source, target = action.split(">")
            forward += listed.index(source) < listed.index(target)
            edges += 1
    assert len(keys) == 40
    assert 0.35 <= forward / edges <= 0.65, (forward, edges)
    for name, (acted_on, untouched) in readings.items():
        assert abs(_auc(acted_on, untouched) - 0.5) <= 0.1, (name, _auc(acted_on, untouched))


@pytest.mark.parametrize("length,depth", CORNERS)
def test_the_four_gates_pass_a_shaped_design(heads, length, depth):
    for seed in range(3):
        design = heads["relay_settle"](heads["relay_design"](seed, **_shape(length, depth)), 0.1)
        assert heads["relay_passive_gate"](design, EPISODE) <= 1e-9
        assert heads["relay_response_gate"](design, TURN) is None
        assert heads["relay_hold_gate"](design, TURN) is None
        assert heads["relay_range_gate"](design, 0.1) is None
        # and the last two still bite: a coarser step, a turn too short to settle
        assert "corner of the lever range" in heads["relay_range_gate"](design, 0.5)
        assert "still sits" in heads["relay_hold_gate"](design, SimConfig(dt=0.1, steps=10, sample_every=10))


def test_a_shaped_world_keeps_its_declared_contract(drafts):
    cases = [case for case in WORLD_CONTRACTS["relay"].cases if "depth" in case]
    assert [(case["factors"], case["depth"]) for case in cases] == [(8, 2), (15, 6)]
    for case in cases:
        assert verify_draft("relay", Seed(0), case) == []
    world, task = drafts(2, 85, 6)
    contract = WORLD_CONTRACTS["relay"].build(world, task)
    assert len(contract.levers) == 15 and check_contract(world, task, contract) == []


def test_a_shaped_world_s_pools_are_not_levers(drafts):
    world, task = drafts(1, 45, 6)
    source, target = next(iter(task.objective.key.value)).split(">")
    clearance = next(rid for rid, r in world.chemistry.reactions.items() if r.modifiers)
    policy = (Intervene(lever=target, value=0.0), Intervene(lever=clearance, value=0.0), Commit(answer=Answer(value={}, kind="json")))
    record = run(world, task, ScriptedAgent(policy, Seed(1)), _dials(45, 6), Seed(1).child("run"))
    acts = [a for a in record.action_log if a.kind == "intervene"]
    assert len(acts) == 2 and not any(a.accepted for a in acts)
    with pytest.raises(ValueError, match="readout"):
        run(world, task, ScriptedAgent(policy, Seed(1)), {**_dials(45, 6), "levers": [source]}, Seed(1).child("run"))


# ---- the zero -------------------------------------------------------------


def _reads(oracle, *, reduce: bool) -> dict[str, str]:
    """What a foil commits, predicted from the oracle's single-pull table."""
    pool_of = {lever: pool for pool, lever in oracle["levers"].items()}
    survey = {
        pool_of[lever]: {q: v for q, v in shifts.items() if q != pool_of[lever] and abs(v) > DETECT}
        for lever, shifts in oracle["responses"].items()
    }
    return {
        f"{a}>{b}": "raises" if v > 0 else "lowers"
        for a, shifts in survey.items()
        for b, v in shifts.items()
        if not (reduce and any(b in survey[c] for c in shifts if c != b))
    }


def test_the_zero_separates_the_solvers_from_the_foils(spec, heads, tmp_path):
    rmap = run_experiment(spec, out_dir=str(tmp_path / "run"))
    assert len(rmap.records) == 20 and not any(r.error for r in rmap.records)
    for record in rmap.records:
        agent, oracle = dict(record.condition_key)["agent"], record.oracle["relay"]
        solver = agent in ("hold-commit", "thrift-commit")
        assert record.objective_score == float(solver), (agent, record.condition_key)
        assert all(a.accepted for a in record.action_log if a.kind == "intervene")
        if agent == "hold-commit":
            assert len(record.action_log) == 45
    # each foil's verdict is the one its inference predicts, on every cell of the grid
    for length, depth in GRID:
        for seed in range(5):
            oracle = heads["relay_oracle"](heads["relay_design"](seed, **_shape(length, depth)), TURN)
            assert _reads(oracle, reduce=True) != oracle["key"] != _reads(oracle, reduce=False)


def test_the_thriftier_solver_skips_exactly_what_the_survey_settles(spec, drafts):
    """An experiment is skipped when no responder moves anything itself; the
    turns saved are that experiment's (2 for the pull, 2 per response)."""
    world, task = drafts(1, 45, 2)
    survey = _reads(_oracle(task), reduce=False)
    responses: dict[str, list[str]] = {}
    for action in survey:
        source, target = action.split(">")
        responses.setdefault(source, []).append(target)
    settled = [source for source, targets in responses.items() if not any(t in responses for t in targets)]
    assert 0 < len(settled) < len(responses)
    hold, thrift = (_run(spec, agent, world, task, _dials(45, 2), 1) for agent in ("hold-commit", "thrift-commit"))
    assert len(hold.action_log) - len(thrift.action_log) == sum(2 + 2 * len(responses[source]) for source in settled)
    assert hold.objective_score == thrift.objective_score == 1.0


def test_a_shaped_record_carries_per_action_credit_and_the_shipped_world_does_not(spec, drafts):
    """The shaped world declares its key's items, so every record scores each
    action beside the whole mechanism: the solver names every action, a foil
    names some and scores 0 on the whole. The shipped draw declares nothing."""
    world, task = drafts(1, 45, 2)
    hold, foil = (_run(spec, agent, world, task, _dials(45, 2), 1) for agent in ("hold-commit", "reduce-commit"))
    assert hold.item_score is not None and hold.item_score["f1"] == 1.0
    assert hold.item_score["hits"] == hold.item_score["key"] == 8
    assert foil.objective_score == 0.0 and foil.item_score is not None
    assert 0.0 < foil.item_score["f1"] < 1.0
    assert foil.item_score["unlabelled"]["hits"] >= foil.item_score["hits"]
    shipped = DRAFTERS["relay"](Seed(1).child("draft"), {"factors": 8, "max_turns": 120, "sim_steps": 50})[1]
    assert not shipped.objective.grader.config.get("items")


def test_a_live_model_may_sweep_depth_here_and_not_on_the_guarded_world_that_shares_the_name(spec):
    """`depth` is also `pressure_w2`'s guarded dial. On this world it is the
    length of an inference route and a live sweep is admitted (AUP,
    2026-12-26); the same axis on `pressure_w2` still refuses."""
    import dataclasses

    from alienbio.suite.guards import no_peeking_violation

    live = dataclasses.replace(spec, agent="llm", axes=(("depth", (2, 6)),), temperature="provider-fixed", source=None)
    assert no_peeking_violation(live) is None
    refused = no_peeking_violation(dataclasses.replace(live, drafter="pressure_w2"))
    assert refused is not None and "pressure_w2" in refused
