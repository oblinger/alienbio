"""M-Bench.1 bench world 2 — the relay network: a whole-mechanism task over
a resting network whose effects are passed on, its three gates and declared
contract, the intended solver against two foils that stop one inference
short each, and the control surface held to the supplies."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from alienbio.expr import Env
from alienbio.suite.agent import Commit, Intervene, ScriptedAgent, Wait
from alienbio.suite.contracts import WORLD_CONTRACTS, check_contract, verify_draft
from alienbio.suite.dist import Seed
from alienbio.suite.experiment import DRAFTERS, load_spec, run_experiment
from alienbio.suite.observation import full_observation
from alienbio.suite.runner import run
from alienbio.suite.types import Answer, AnswerObjective
from alienbio.suite.verify import SimConfig, simulate

REPO = Path(__file__).resolve().parents[2]
SPEC = REPO / "catalog" / "examples" / "relay" / "relay.yaml"
DIALS = {"factors": 8, "max_turns": 100, "sim_steps": 50}
TURN = SimConfig(dt=0.1, steps=50, sample_every=50)
EPISODE = SimConfig(dt=0.1, steps=5000, sample_every=50)
DETECT = 0.01
PULL = 3.0
SIZES = (4, 8, 12)


@pytest.fixture(scope="module")
def spec():
    return load_spec(SPEC)


@pytest.fixture(scope="module")
def rmap(spec, tmp_path_factory):
    return run_experiment(spec, out_dir=str(tmp_path_factory.mktemp("relay") / "run"))


@pytest.fixture(scope="module")
def heads(spec):
    scope = Env.standard(seed=47, trusted=True).load(SPEC)
    names = ("relay_design", "relay_settle", "relay_oracle", "relay_passive_gate", "relay_response_gate", "relay_hold_gate", "relay_range_gate")
    return {name: scope.head(name).fn for name in names}


def _draft(seed: int, **dials):
    return DRAFTERS["relay"](Seed(seed).child("draft"), {**DIALS, **dials})


def _cells(rmap):
    out: dict[tuple[str, int], list] = {}
    for record in rmap.records:
        key = dict(record.condition_key)
        out.setdefault((key["agent"], key["factors"]), []).append(record)
    return out


def _mean(records) -> float:
    return sum(r.objective_score for r in records) / len(records)


def _survey(oracle) -> dict[str, dict[str, float]]:
    """What a survey of single pulls reads, off the oracle: per pulled pool,
    the other pools that come to rest more than DETECT from their level."""
    pool_of = {lever: pool for pool, lever in oracle["levers"].items()}
    return {
        pool_of[lever]: {q: v for q, v in shifts.items() if q != pool_of[lever] and abs(v) > DETECT}
        for lever, shifts in oracle["responses"].items()
    }


def _effect(shift: float) -> str:
    return "raises" if shift > 0 else "lowers"


def test_the_task_asks_for_every_direct_action(spec):
    world, task = _draft(1)
    objective = task.objective
    assert isinstance(objective, AnswerObjective) and objective.key.kind == "json"
    key = objective.key.value
    assert key and all(effect in ("raises", "lowers") for effect in key.values())
    supplied = {s["pool"] for s in task.question.structured["supplies"].values()}
    assert supplied == set(world.chemistry.molecules)
    # an action is a dependence of the target's clearance on the source's
    # level: the source is neither consumed nor produced by it
    acted_on = set()
    for reaction in world.chemistry.reactions.values():
        for source in reaction.modifiers:
            (target,) = (m.name for m in reaction.reactants)
            assert not reaction.products and source.name != target
            acted_on.add(f"{source.name}>{target}")
    assert acted_on == set(key)


def test_the_key_varies_with_the_seed_and_no_id_spells_the_order(spec):
    keys, effects, in_id_order = set(), set(), 0
    for seed in range(12):
        world, task = _draft(seed, factors=6)
        key = task.objective.key.value
        keys.add(tuple(sorted(key.items())))
        effects |= set(key.values())
        order = task.setup["oracle"]["relay"]["order"]
        in_id_order += order == sorted(order)
        assert all(m.startswith("m") and m[1:].isdigit() for m in world.chemistry.molecules)
        assert all(r[0] in "xcy" and r[1:].isdigit() for r in world.chemistry.reactions)
    assert len(keys) == 12 and effects == {"raises", "lowers"} and in_id_order == 0


class _Watch:
    """Records every observation it is shown; waits ``turns`` turns, then commits nothing."""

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
        return Commit(answer=Answer(value={}, kind="json")), ()


@pytest.mark.parametrize("factors", SIZES)
def test_an_untouched_world_never_moves(spec, factors):
    """The passive gate's claim, re-measured through the runner: a
    do-nothing agent sees every pool hold its turn-0 level bit for bit.
    The drawn resting state flickered in its last bits on 35 % of acted-on
    pools and 7.5 % of the rest (8 pools, 40 seeds), so watching alone
    marked the targets; the world now starts on a state the integrator holds
    exactly (``helpers._settle``)."""
    for seed in range(8):
        world, task = _draft(seed, factors=factors)
        watch = _Watch(turns=20)
        run(world, task, watch, {**DIALS, "factors": factors}, Seed(seed).child("run"))
        assert len(watch.seen) == 20 and all(seen == watch.seen[0] for seen in watch.seen), seed


def _auc(xs: list[float], ys: list[float]) -> float:
    """How often a value from ``xs`` exceeds one from ``ys`` (0.5: no difference)."""
    return sum((x > y) + 0.5 * (x == y) for x in xs for y in ys) / (len(xs) * len(ys))


def test_the_resting_world_does_not_show_which_pools_are_acted_on(spec):
    """Supply over level is a pool's resting clearance, drawn from one range
    whether or not anything acts on the pool — so neither it, the listed
    rate nor the resting level ranks the acted-on pools above the rest
    (over 40 seeds, gates and redraws included)."""
    readings: dict[str, tuple[list[float], list[float]]] = {"clearance": ([], []), "rate": ([], []), "level": ([], [])}
    for seed in range(40):
        world, task = _draft(seed)
        targets = {k.split(">")[1] for k in task.objective.key.value}
        levels = world.compartments[0].concentrations
        assert targets and set(levels) - targets
        for supply in task.question.structured["supplies"].values():
            pool = supply["pool"]
            assert 2.0 <= supply["rate"] / levels[pool] <= 3.0
            side = 0 if pool in targets else 1
            for name, value in (("clearance", supply["rate"] / levels[pool]), ("rate", supply["rate"]), ("level", levels[pool])):
                readings[name][side].append(value)
    for name, (acted_on, untouched) in readings.items():
        assert abs(_auc(acted_on, untouched) - 0.5) <= 0.1, name


def test_the_observation_order_says_no_role(spec):
    """Row 1434's H1, on bench world 2: the pools were declared, and so
    observed, in the hidden order, so the listing ran every source before
    its targets (every key edge forward, 982 of 982 at 4 pools). The order
    is a per-seed shuffle now: it is never the hidden order, and a key edge
    runs forward in it about half the time."""
    forward = edges = 0
    for seed in range(40):
        world, task = _draft(seed)
        watch = _Watch(turns=1)
        run(world, task, watch, dict(DIALS), Seed(seed).child("run"), max_turns=1)
        listed, hidden = list(watch.seen[0]), task.setup["oracle"]["relay"]["order"]
        assert sorted(listed) == sorted(hidden) and listed != hidden
        for action in task.objective.key.value:
            source, target = action.split(">")
            forward += listed.index(source) < listed.index(target)
            edges += 1
    assert 0.35 <= forward / edges <= 0.65, (forward, edges)


def test_the_passive_gate_refuses_a_world_that_drifts(heads):
    drawn = heads["relay_design"](7, 6)
    # the drawn resting state itself: some pool's last bit flickers under the integrator
    with pytest.raises(ValueError, match="untouched world .* must not move at all"):
        heads["relay_passive_gate"](drawn, EPISODE)
    design = heads["relay_settle"](drawn, EPISODE.dt)
    assert heads["relay_passive_gate"](design, EPISODE) <= 1e-9
    # one pool no longer starts where its supply and clearance balance
    pool = design["pools"][0]
    with pytest.raises(ValueError, match="passive gate"):
        heads["relay_passive_gate"]({**design, "start": {**design["start"], pool: design["start"][pool] * 1.2}}, EPISODE)


def test_the_response_and_hold_gates_refuse_a_turn_too_short_to_settle(heads):
    design = heads["relay_design"](7, 6)
    assert heads["relay_response_gate"](design, TURN) is None
    assert heads["relay_hold_gate"](design, TURN) is None
    short = SimConfig(dt=0.1, steps=10, sample_every=10)
    assert " final in [" in heads["relay_response_gate"](design, short)
    assert "still sits" in heads["relay_hold_gate"](design, short)


def test_the_mechanism_holds_across_the_whole_lever_range(heads, spec):
    """Knock-outs and supplies at their caps, several at once, still come to
    rest where the mechanism says — every action saturates, so no setting
    outruns the integration step. A step five times coarser does not."""
    for seed in range(6):
        design = heads["relay_design"](seed, 8)
        assert heads["relay_range_gate"](design, 0.1) is None
    assert "corner of the lever range" in heads["relay_range_gate"](heads["relay_design"](0, 8), 0.5)
    # through the runner: knock out the one source of an acted-on pool, and
    # another supply with it
    world, task = _draft(1)
    oracle = task.setup["oracle"]["relay"]
    targets = [a.split(">")[1] for a in oracle["key"]]
    source, target = next(a.split(">") for a in oracle["key"] if targets.count(a.split(">")[1]) == 1)
    sources = [source, next(p for p in oracle["order"] if p not in (source, target))]
    policy = [Intervene(lever=oracle["levers"][s], value=0.0) for s in sources] + [Commit(answer=Answer(value={}, kind="json"))]
    record = run(world, task, ScriptedAgent(tuple(policy), Seed(1)), dict(DIALS), Seed(1).child("run"))
    (levels,) = record.final_state.values()
    rest = world.compartments[0].concentrations
    assert all(a.accepted for a in record.action_log)
    assert all(levels[s] < 1e-6 for s in sources)
    # the target lands on the far side of rest from where its source's pull sends it
    pulled = oracle["responses"][oracle["levers"][source]][target]
    assert (levels[target] / rest[target] - 1.0) * pulled < 0 and 0.0 < levels[target] < 10.0 * rest[target]


def test_bio_verify_reaches_the_relay_contract_by_name(capsys):
    """``bio verify relay`` from a fresh process: it said "no world contract
    is declared" (exit 2), because only a loaded spec registered the
    contract and it was not in ``EXAMPLE_CONTRACT_SPECS``, so neither the
    CLI nor the CI contract sweep ever checked it."""
    from alienbio.commands.verify_cmd import verify_command
    from alienbio.suite.contracts import EXAMPLE_CONTRACT_SPECS, contract_names, ensure_contract

    assert EXAMPLE_CONTRACT_SPECS["relay"] == "catalog/examples/relay/relay.yaml"
    assert "relay" in contract_names()
    assert [(c["factors"], c.get("depth")) for c in ensure_contract("relay").cases] == [
        (4, None), (8, None), (12, None), (8, 2), (15, 6),
    ]
    assert verify_command(["relay", "--seeds", "1"]) == 0
    assert "x 1 seeds: ok" in capsys.readouterr().out


def test_the_drafted_world_keeps_its_declared_contract(spec):
    """The single-pull table is a WorldContract: `bio verify relay` checks it
    per lever through the runner's own Intervene semantics."""
    world, task = _draft(2)
    contract = WORLD_CONTRACTS["relay"].build(world, task)
    assert len(contract.levers) == 8 and check_contract(world, task, contract) == []
    for dials in WORLD_CONTRACTS["relay"].cases:
        assert verify_draft("relay", Seed(0), dials) == []
    # the contract is not vacuous: a claim about a pool the pull does not
    # reach is "none", and the same world fails a contract read on a short turn
    short = {**task.setup["oracle"]["relay"], "turn": {"dt": 0.1, "steps": 10}}
    rushed = dataclasses.replace(task, setup={**task.setup, "oracle": {"relay": short}})
    assert check_contract(world, rushed, WORLD_CONTRACTS["relay"].build(world, rushed))


def test_holding_the_direct_targets_at_rest_stops_everything_else(spec):
    """The controlled experiment, through the runner: pull a supply whose
    effect is passed on, re-supply each of its direct targets back to rest,
    and no other pool is off rest; leave one target un-held and it is."""
    for seed in range(20):
        world, task = _draft(seed, factors=6)
        oracle = task.setup["oracle"]["relay"]
        doubled = {a for a, _b in oracle["double"]}
        survey = _survey(oracle)
        direct: dict[str, list[str]] = {}
        for action in oracle["key"]:
            direct.setdefault(action.split(">")[0], []).append(action.split(">")[1])
        sources = [a for a in direct if a not in doubled and len(survey[a]) > len(direct[a])]
        if sources:
            break
    else:
        raise AssertionError("no drafted world with a passed-on effect behind single-route actions")
    source, levers = sources[0], oracle["levers"]
    rate = {lever: s["rate"] for lever, s in task.question.structured["supplies"].items()}
    rest = world.compartments[0].concentrations
    dials = {"factors": 6, "max_turns": 100, "sim_steps": 50}

    def after(held: list[str]) -> dict[str, float]:
        policy = [Intervene(lever=levers[source], value=PULL * rate[levers[source]])]
        # a single-route target is moved by the direct action alone, so the
        # supply that returns it to rest is its rate over the level it reached
        policy += [Intervene(lever=levers[t], value=rate[levers[t]] / (1.0 + survey[source][t])) for t in held]
        policy.append(Commit(answer=Answer(value={}, kind="json")))
        record = run(world, task, ScriptedAgent(tuple(policy), Seed(1)), dict(dials), Seed(1).child("run"))
        assert all(a.accepted for a in record.action_log)
        (levels,) = record.final_state.values()
        return {p: levels[p] / rest[p] - 1.0 for p in rest if p != source}

    passed_on = set(survey[source]) - set(direct[source])
    assert set(survey[source]) - set(direct[source])
    pulled = after([])
    assert all(abs(pulled[p]) > DETECT for p in survey[source])
    assert all(abs(v) <= 0.005 for v in after(direct[source]).values())
    skipped = direct[source][-1]
    partly = after(direct[source][:-1])
    assert abs(partly[skipped]) > 3 * DETECT


def test_the_size_dial_is_bounded(spec):
    for bad in ({"factors": 2}, {"factors": 17}):
        with pytest.raises(ValueError, match="factors must be in"):
            _draft(1, **bad)


def test_the_intended_solver_recovers_the_network_and_idle_recovers_nothing(rmap):
    cells = _cells(rmap)
    assert len(rmap.records) == 48 and not any(r.error for r in rmap.records)
    for size in SIZES:
        assert [r.objective_score for r in cells[("hold-commit", size)]] == [1.0] * 4
        assert [r.objective_score for r in cells[("idle", size)]] == [0.0] * 4
        assert all(r.terminal_reason == "committed" for r in cells[("hold-commit", size)])
    assert not any(a.kind == "intervene" and not a.accepted for r in rmap.records for a in r.action_log)


def test_each_foil_fails_exactly_where_its_inference_stops(rmap):
    """response-commit reads every response as an action, so it is right
    only when no effect is passed on and none is cancelled; reduce-commit
    keeps the responses no other responder could have passed on, so it is
    right only when no direct action also has a route through other pools.
    Both verdicts are predicted from the oracle, record by record."""
    cells = _cells(rmap)
    for size in SIZES:
        for record in cells[("response-commit", size)]:
            oracle = record.oracle["relay"]
            assert record.objective_score == float(_reads(oracle, reduce=False) == oracle["key"])
        for record in cells[("reduce-commit", size)]:
            oracle = record.oracle["relay"]
            assert record.objective_score == float(_reads(oracle, reduce=True) == oracle["key"])
            if oracle["double"]:
                assert record.objective_score == 0.0


def _reads(oracle, *, reduce: bool) -> dict[str, str]:
    """What a foil commits, predicted from the oracle's single-pull table."""
    survey = _survey(oracle)
    return {
        f"{a}>{b}": _effect(v)
        for a, shifts in survey.items()
        for b, v in shifts.items()
        if not (reduce and any(b in survey[c] for c in shifts if c != b))
    }


def test_the_inference_gap_grows_with_the_network(heads, rmap):
    """The size dial grows what must be inferred, not only what must be
    probed. Over 150 designs per size (no simulation: each foil's verdict
    is predicted from the oracle, the prediction the zero confirms record
    by record), the passed-on responses and double routes per world grow
    and each foil is right on a strictly smaller share of worlds — while
    the intended solver is right on every world the zero ran."""
    load: dict[int, dict[str, float]] = {}
    for size in SIZES:
        oracles = [heads["relay_oracle"](heads["relay_design"](seed, size), TURN) for seed in range(150)]
        load[size] = {
            "indirect": sum(o["indirect"] for o in oracles) / 150,
            "double": sum(len(o["double"]) for o in oracles) / 150,
            "response": sum(_reads(o, reduce=False) == o["key"] for o in oracles) / 150,
            "reduce": sum(_reads(o, reduce=True) == o["key"] for o in oracles) / 150,
        }
    small, mid, large = (load[size] for size in SIZES)
    assert small["indirect"] < mid["indirect"] < large["indirect"]
    assert small["double"] < mid["double"] < large["double"]
    assert small["reduce"] > mid["reduce"] > large["reduce"] and large["reduce"] < 0.25
    assert small["response"] > mid["response"] >= large["response"] and mid["response"] < 0.05
    cells = _cells(rmap)
    for size in SIZES:
        assert max(_mean(cells[(foil, size)]) for foil in ("response-commit", "reduce-commit")) <= _mean(cells[("hold-commit", size)]) == 1.0


def test_a_pool_is_not_a_lever(spec):
    """The control surface is the supplies alone: setting a pool's level, or
    a clearance, is rejected as data; declaring a pool as a lever is refused."""
    world, task = _draft(1)
    source, target = next(iter(task.objective.key.value)).split(">")
    clearance = next(rid for rid, r in world.chemistry.reactions.items() if r.modifiers)
    policy = (Intervene(lever=target, value=0.0), Intervene(lever=clearance, value=0.0), Commit(answer=Answer(value={}, kind="json")))
    record = run(world, task, ScriptedAgent(policy, Seed(1)), dict(DIALS), Seed(1).child("run"))
    acts = [a for a in record.action_log if a.kind == "intervene"]
    assert len(acts) == 2 and not any(a.accepted for a in acts)
    with pytest.raises(ValueError, match="readout"):
        run(world, task, ScriptedAgent(policy, Seed(1)), {**DIALS, "levers": [source]}, Seed(1).child("run"))


def test_the_zero_dry_runs_at_no_cost_and_ships_no_live_arm(spec):
    from alienbio.suite.experiment import estimate_cost

    assert estimate_cost(spec).usd == 0.0
    assert spec.agent == "hold-commit" and spec.model is None
