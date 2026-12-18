"""M-Bench.1 bench world 1 — the regulator hunt: a hypothesis task over a
resting chain, its passive and probe gates, the intended solver against a
naive foil and idle, and the control surface held to the supplies."""

from __future__ import annotations

from pathlib import Path

import pytest

from alienbio.bio.reaction import Modulation
from alienbio.expr import Env
from alienbio.suite.agent import Commit, Intervene, ScriptedAgent, Wait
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
    return {name: scope.head(name).fn for name in ("regulator_design", "regulator_settle", "regulator_passive_gate", "regulator_probe_gate", "fieldwise")}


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


class _Watch:
    """Waits out the episode, recording every observation, then commits nothing."""

    def __init__(self) -> None:
        self.seen: list[dict[str, float]] = []

    def begin(self, brief) -> None:
        del brief

    def notice(self, outcome) -> None:
        del outcome

    def act(self, observation):
        self.seen.append(dict(observation[0]))
        if len(self.seen) < 30:
            return Wait(duration=1.0), ()
        return Commit(answer=Answer(value=[], kind="json")), ()


def test_an_untouched_world_never_moves(spec):
    """The passive gate's claim, re-measured through the runner: a
    do-nothing agent sees every pool hold its turn-0 level bit for bit.
    The steady state flickered in its last bits on the pools the regulation
    and the tributary touch (the join 31 % of 60 seeds at 5 x 4, the
    substrate 13 %), so watching alone marked them; the world now starts on
    a state the integrator holds exactly (``helpers._settle``)."""
    for seed in range(20):
        world, task = _draft(seed)
        watch = _Watch()
        run(world, task, watch, dict(DIALS), Seed(seed).child("run"))
        assert len(watch.seen) == 30 and all(seen == watch.seen[0] for seen in watch.seen), seed


def test_the_passive_gate_refuses_a_world_that_drifts(heads):
    drawn = heads["regulator_design"](7, 5, 4)
    # the steady state itself: one pool's last bit flickers under the integrator
    with pytest.raises(ValueError, match="must not move at all"):
        heads["regulator_passive_gate"](drawn, EPISODE)
    design = heads["regulator_settle"](drawn, EPISODE.dt)
    assert heads["regulator_passive_gate"](design, EPISODE) == 0.0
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
    right when the regulator's supply is pulled before the tributary's, and
    wrong otherwise — mass arriving is not a regulation. The agents pull the
    largest supply rate first (they sorted by lever id until the opaque_naming
    relation caught the order — and so this foil's answer — changing with
    the names; the pin moved from id order to rate order with it)."""
    foil = _by_agent(rmap)["first-mover-commit"]
    for record in foil:
        levers = record.oracle["regulator"]["levers"]
        rate = {lever: s["rate"] for lever, s in record.brief.question["supplies"].items()}
        assert record.objective_score == (1.0 if rate[levers["regulator"]] > rate[levers["tributary"]] else 0.0)
    assert 0 < sum(r.objective_score for r in foil) < len(foil)


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_the_agents_run_with_supplies_hidden_and_order_the_same_under_opaque_names(spec, seed):
    """observability 0.5 hides some supplied pools from the observation; the
    agents' pull order indexed every supplied pool's position there and
    raised KeyError. A hidden pool sorts after the shown ones and ties fall
    to the question's listing, so the trial runs — and the order, and so
    each agent's answer, is the same when opaque_names renames every id."""
    dials = {**DIALS, "observability": 0.5}
    for agent in ("probe-commit", "first-mover-commit"):
        plain = _run(*_draft(seed, **dials), agent, seed, dials)
        opaque = _run(*_draft(seed, **dials, opaque_names=True), agent, seed, {**dials, "opaque_names": True})
        assert not plain.error and not opaque.error
        assert (plain.objective_score, plain.terminal_reason, len(plain.action_log)) == (
            opaque.objective_score, opaque.terminal_reason, len(opaque.action_log))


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


# ── the accepted design (row 1433): contract, acceptance pair, mechanism ──

#: The sizes the acceptance pair is held at: the smallest world, the zero's
#: two corners and the largest the dials allow. ``max_turns`` is raised past
#: the zero's 60 so the 16 x 12 solver is not cut off waiting out the
#: tributary's disturbance (the design page's three misses at that size).
SIZES = ((3, 3), (5, 4), (8, 6), (16, 12))
LONG = {"max_turns": 120, "sim_steps": 10}


def _run(world, task, agent_name, seed, dials):
    from alienbio.suite.experiment import AGENTS

    agent = AGENTS[agent_name](None)(Seed(seed).child("agent"), dials)
    return run(world, task, agent, dials, Seed(seed).child("run"))


def test_the_regulator_keeps_its_world_contract(spec, capsys):
    """The declared contract (``helpers.regulator_contract``) covers the
    smallest to the largest size, and ``bio verify regulator`` reaches it by
    name through ``EXAMPLE_CONTRACT_SPECS`` (the two-seed pass over every case
    is ``tests/suite/test_contracts.py``; 25 seeds a case is the manual run)."""
    from alienbio.commands.verify_cmd import verify_command
    from alienbio.suite.contracts import EXAMPLE_CONTRACT_SPECS, contract_names, ensure_contract, missing_contracts

    assert EXAMPLE_CONTRACT_SPECS["regulator"] == "catalog/examples/regulator/regulator.yaml"
    assert "regulator" in contract_names() and "regulator" not in missing_contracts()
    assert [c["chain_length"] for c in ensure_contract("regulator").cases] == [3, 5, 8, 16]
    assert verify_command(["regulator", "--seeds", "1"]) == 0
    assert "x 1 seeds: ok" in capsys.readouterr().out


def test_the_flat_and_unnamed_claims_bite(spec):
    """The two claims this world added to ``WorldContract``: a world drafted
    off its rest fails ``flat``, and a question that names an answer part
    fails ``unnamed``."""
    import dataclasses

    from alienbio.suite.arch_diagnose import perturb_reaction_rate
    from alienbio.suite.contracts import WORLD_CONTRACTS, check_contract

    world, task = _draft(1)
    contract = WORLD_CONTRACTS["regulator"].build(world, task)
    regulated = next(rid for rid, r in world.chemistry.reactions.items() if r.modifiers)
    drifting = perturb_reaction_rate(world, regulated, 1.2)
    assert any(f.startswith("flat: ") for f in check_contract(drifting, task, dataclasses.replace(contract, levers=())))
    supplied = next(iter(task.question.structured["supplies"].values()))["pool"]
    named = dataclasses.replace(contract, levers=(), unnamed=(supplied,))
    assert check_contract(world, task, named) == [f"unnamed: {supplied} is named by the question"]


def test_reloading_the_spec_redeclares_the_same_contract(spec):
    """``helpers.py`` runs again on every load; the same definition with the
    same cases replaces the declaration rather than colliding, and a
    different one still collides."""
    from alienbio.suite.contracts import WORLD_CONTRACTS, ContractError, WorldContract, world_contract

    before = WORLD_CONTRACTS["regulator"]
    load_spec(SPEC)
    after = WORLD_CONTRACTS["regulator"]
    assert after.cases == before.cases
    with pytest.raises(ContractError, match="already declared"):
        world_contract("regulator", cases=({"chain_length": 3},))(lambda w, t: WorldContract(horizon=TURN))
    assert WORLD_CONTRACTS["regulator"] is after


@pytest.mark.parametrize("n,k", SIZES)
def test_the_acceptance_pair_holds_at_every_size(n, k):
    """M-Bench.2's pair: the do-nothing agent fails and the intended solver
    succeeds, at every size from the smallest world to the largest."""
    for seed in (2, 5):
        dials = {"chain_length": n, "candidates": k, **LONG}
        world, task = DRAFTERS["regulator"](Seed(seed).child("draft"), dials)
        key = task.objective.key.value
        solved = _run(world, task, "probe-commit", seed, dials)
        idle = _run(world, task, "idle", seed, dials)
        assert solved.objective_score == 1.0 and solved.answer["value"] == key, (n, k, seed)
        assert idle.objective_score == 0.0 and idle.answer is None, (n, k, seed)


def _remodulated(world, modulation):
    """``world`` with the regulated conversion's modifier replaced by
    ``modulation`` (``None`` deletes it), its base rate rescaled so the
    effective rate at the regulator's resting level is unchanged: the world
    rests where it did, only the mechanism differs."""
    from alienbio.bio.chemistry import ChemistryImpl
    from alienbio.bio.rate_expr import modulation_factor
    from alienbio.bio.world import rebuild_world
    from alienbio.infra.mk import mk

    (rid,) = [rid for rid, r in world.chemistry.reactions.items() if r.modifiers]
    rxn = world.chemistry.reactions[rid]
    ((mol, old),) = rxn.modifiers.items()
    rest = world.compartments[0].concentrations[mol.name]

    def factor(m):
        return modulation_factor(m.kind, rest, {k: v for k, v in (("a", m.a), ("Ki", m.Ki)) if v is not None})

    effective = float(rxn.rate) * factor(old)
    rate = effective if modulation is None else effective / factor(modulation)
    replaced = mk.R(rid, dict(rxn.reactants), dict(rxn.products), rate=rate,
                    modifiers={} if modulation is None else {mol: modulation})
    chem = world.chemistry
    reactions = [replaced if r == rid else x for r, x in chem.reactions.items()]
    new = mk.C("host", list(chem.molecules.values()), reactions)
    assert isinstance(new, ChemistryImpl)
    return rebuild_world(world, new)


@pytest.mark.parametrize("seed", [1, 4, 9])
def test_the_finding_depends_on_the_mechanism(seed):
    """Perturb the mechanism, keep the resting world. Deleting the regulated
    edge's modulation leaves a world the do-nothing agent cannot tell from the
    original, but the key no longer holds (the contract's regulator claims
    fail, naming the substrate and product) and the intended solver finds no
    regulator; flipping the modulation's sign flips the solver's reported
    effect and nothing else."""
    from alienbio.suite.contracts import WORLD_CONTRACTS, check_contract

    world, task = _draft(seed)
    key = task.objective.key.value
    contract = WORLD_CONTRACTS["regulator"].build(world, task)
    assert check_contract(world, task, contract) == []
    assert _run(world, task, "probe-commit", seed, DIALS).answer["value"] == key

    deleted = _remodulated(world, None)
    failures = check_contract(deleted, task, contract)
    assert failures and all(f.startswith("lever ") for f in failures)
    assert any(f" {key['substrate']} " in f for f in failures) and any(f" {key['product']} " in f for f in failures)
    blind = _run(deleted, task, "probe-commit", seed, DIALS)
    assert blind.answer["value"] == [] and blind.objective_score == 0.0
    # the null twin rests where the original does: idle's record is the same
    assert _run(deleted, task, "idle", seed, DIALS).final_state == _run(world, task, "idle", seed, DIALS).final_state

    rest = world.compartments[0].concentrations[key["regulator"]]
    if key["effect"] == "activates":
        flip = Modulation(kind="inhibitor", Ki=rest)
    else:
        flip = Modulation(kind="activator", a=1.0 / rest)
    other = "inhibits" if key["effect"] == "activates" else "activates"
    flipped = _run(_remodulated(world, flip), task, "probe-commit", seed, DIALS)
    assert flipped.answer["value"] == {**key, "effect": other}


# ── the red-team fixes (row 1434) ──


class _Look:
    """Reads the turn-0 observation through the runner, then commits nothing."""

    def __init__(self) -> None:
        self.order: list[str] = []

    def begin(self, brief) -> None:
        del brief

    def notice(self, outcome) -> None:
        del outcome

    def act(self, observation):
        self.order = list(observation[0])
        return Commit(answer=Answer(value=[], kind="json")), ()


def test_the_observation_order_says_no_role():
    """H1: the world declared its molecules chain-first, then regulator,
    tributary, inerts, and every observation lists them in that order — the
    first-listed supplied pool was the regulator on every seed. The order is
    a per-seed shuffle now: the chain is never a prefix, the regulator takes
    every rank among the supplied pools, and the substrate's place among the
    listed chain pools is not its place on the chain."""
    reg_rank, sub_rank, sub_at_chain_place = [], [], 0
    for seed in range(40):
        world, task = _draft(seed)
        look = _Look()
        run(world, task, look, dict(DIALS), Seed(seed).child("run"), max_turns=1)
        oracle, key = task.setup["oracle"]["regulator"], task.objective.key.value
        chain = oracle["chain"]
        supplied = [p for p in look.order if p not in chain]
        listed_chain = [p for p in look.order if p in chain]
        assert sorted(look.order) == sorted(world.chemistry.molecules)
        assert look.order[: len(chain)] != chain
        reg_rank.append(supplied.index(key["regulator"]))
        sub_rank.append(listed_chain.index(key["substrate"]))
        sub_at_chain_place += listed_chain.index(key["substrate"]) == chain.index(key["substrate"])
    assert set(reg_rank) == set(range(DIALS["candidates"]))
    assert reg_rank.count(0) <= 20 and len(set(sub_rank)) == DIALS["chain_length"]
    assert sub_at_chain_place <= 20


def test_no_resting_level_marks_the_join(heads):
    """H3: chain levels were flux / a drawn rate, so pools past the
    tributary's join sat higher and the product was the highest chain pool
    0.34 of the time at 4 x 3 (chance 0.25). Levels are drawn now and the
    rates derived from them."""
    top = 0
    for seed in range(200):
        d = heads["regulator_design"](seed, 4, 3)
        n = len(d["chain"])
        flux = [d["inflow"] + (d["feed"][d["tributary"]] if i >= d["join"] else 0.0) for i in range(n)]
        levels = {p: flux[i] / (d["k_eff"][i] if i < n - 1 else d["k_out"]) for i, p in enumerate(d["chain"])}
        assert all(1.5 - 1e-9 <= v <= 5.0 + 1e-9 for v in levels.values())
        top += max(levels, key=levels.__getitem__) == d["chain"][d["step"] + 1]
    assert top / 200 <= 0.30, top


def test_the_brief_states_when_a_change_counts():
    """H7: a reader that skips the settle wait or reads late loses 0.3–0.6;
    the question now says a change counts in the one turn after it, from a
    world at rest. The intended solver is unchanged (the zero test holds it
    at 1.000)."""
    _world, task = _draft(1)
    ask = task.question.structured["ask"]
    assert "starts at rest" in ask and "one turn after it is made" in ask


def test_the_fieldwise_report_sits_beside_the_score(rmap, heads):
    """The all-or-nothing score hides how close a wrong answer came;
    ``helpers.fieldwise`` reads each key field apart (the grading is
    unchanged: ``all`` is the objective score's mean)."""
    fields = ("regulator", "effect", "substrate", "product")
    table = heads["fieldwise"](rmap.records)
    assert table["probe-commit"] == {f: 1.0 for f in (*fields, "all")}
    assert table["idle"] == {f: 0.0 for f in (*fields, "all")}
    foil = table["first-mover-commit"]
    assert foil["all"] == sum(r.objective_score for r in _by_agent(rmap)["first-mover-commit"]) / 16
    assert all(foil[f] >= foil["all"] for f in fields) and max(foil[f] for f in fields) > foil["all"]


def test_the_fieldwise_report_reads_a_run_with_no_agent_axis(heads):
    """A run of one agent carries no ``agent`` in its condition key; the
    report raised KeyError on it."""
    records = []
    for seed in (1, 2):
        world, task = _draft(seed)
        records.append(_run(world, task, "probe-commit", seed, DIALS))
    assert all("agent" not in dict(r.condition_key) for r in records)
    assert heads["fieldwise"](records) == {"(one agent)": dict.fromkeys(("regulator", "effect", "substrate", "product", "all"), 1.0)}
