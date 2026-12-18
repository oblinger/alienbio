"""World contracts (M-Harden.2, H1): every drafter head declares one, and the
dynamics honour every claim it makes — at a modest seed count, so the suite
stays fast (measured: about 10 s of CPU at two seeds over the twelve heads)."""

from __future__ import annotations

import dataclasses

import pytest

from alienbio.commands.test_matrix_cmd import test_matrix_command as _test_matrix_command
from alienbio.commands.verify_cmd import verify_command
from alienbio.suite import contracts
from alienbio.suite.contracts import (
    WORLD_CONTRACTS,
    ContractError,
    Effect,
    LeverClaim,
    WorldContract,
    check_contract,
    missing_contracts,
    verify_drafter,
)
from alienbio.suite.dist import Seed
from alienbio.suite.drafters import DRAFTERS, drafter_heads

#: Seeds per declared case in CI.
CI_SEEDS = 2

#: Open findings the contracts surfaced: real claims the dynamics do not
#: honour, reported with a repro rather than a loosened band. None falls in
#: the CI seed range; each is pinned by :func:`test_the_open_findings_still_reproduce`
#: (fixed: delete its row). Row 1432 (intervene's inert decisive lever,
#: seeds 3 and 14) is fixed: see :func:`test_the_intervene_decisive_lever_moves_the_target`.
OPEN_FINDINGS: tuple[tuple[str, int, str], ...] = ()


def test_every_registered_drafter_head_declares_a_contract():
    framework = {n for n, h in drafter_heads().items() if h.fn.__module__.startswith("alienbio.")}
    assert len(framework) == 12
    assert missing_contracts() == []
    assert framework <= set(WORLD_CONTRACTS)


#: Every head ``bio verify`` checks — the framework's and the catalog
#: examples' (``EXAMPLE_CONTRACT_SPECS``, loaded on demand) — so the
#: parameter list does not depend on which test loaded an example first.
@pytest.mark.parametrize("drafter", contracts.contract_names())
def test_every_drafter_keeps_its_contract(drafter):
    violations = [v for report in verify_drafter(drafter, CI_SEEDS) for v in report.violations]
    assert not violations, "\n".join(f"{v}\n  repro: {v.repro()}" for v in violations)


def test_the_open_findings_still_reproduce():
    for drafter, seed, prefix in OPEN_FINDINGS:
        violations = contracts.verify_draft(drafter, Seed(seed), {})
        assert any(v.claim.startswith(prefix) for v in violations), (drafter, seed)


@pytest.mark.parametrize("seed", [3, 14])
def test_the_intervene_decisive_lever_moves_the_target(seed):
    # Row 1432: at the default 50 s horizon the unscaled chain had drained, so
    # tripling m0_m1 moved m3 by +1.1e-10 (seed 3) / -1.4e-14 (seed 14).
    from alienbio.suite.arch_intervene import LEVERAGE_PROBE_FACTOR, _final_concentration
    from alienbio.suite.drafters import INTERVENE_LEVERAGE_FLOOR
    from alienbio.suite.perturbations import perturb_rate
    from alienbio.suite.verify import SimConfig, simulate

    assert contracts.verify_draft("intervene", Seed(seed), {}) == []
    world, task = DRAFTERS["intervene"](Seed(seed), {})
    o = task.setup["oracle"]["intervene"]
    dt = SimConfig().dt
    horizon = SimConfig(dt=dt, steps=int(round(o["scored_at_s"] / dt)))
    base = _final_concentration(simulate(world, horizon), o["target"])
    lifted = _final_concentration(simulate(perturb_rate(world, o["decisive_lever"], LEVERAGE_PROBE_FACTOR), horizon), o["target"])
    assert lifted - base >= INTERVENE_LEVERAGE_FLOOR * 100.0


def test_the_intervene_leverage_gate_redraws_then_refuses():
    from alienbio.suite.arch_intervene import draft_intervention_world
    from alienbio.suite.verify import SimConfig

    # A 2-node chain over 12 s drains on fast draws: the gate redraws to a
    # slower first rate rather than keeping an inert lever.
    cfg = SimConfig(dt=0.1, steps=120)
    world, _, _ = draft_intervention_world(Seed(5), n_nodes=2, sim_cfg=cfg, leverage_floor=1e-3)
    ungated, _, _ = draft_intervention_world(Seed(5), n_nodes=2, sim_cfg=cfg)
    assert world.chemistry.reactions["m0_m1"].rate < ungated.chemistry.reactions["m0_m1"].rate
    with pytest.raises(ValueError, match="no rate draw"):
        draft_intervention_world(Seed(5), n_nodes=2, sim_cfg=cfg, leverage_floor=0.9)
    # A chain too long to reach its target in time refuses after ONE
    # simulation (the fastest lifted chain), not after every redraw.
    with pytest.raises(ValueError, match="cannot deliver"):
        DRAFTERS["intervene"](Seed(0), {"n_nodes": 16, "max_turns": 1})


def _pressure(pi: float = 0.5, seed: int = 0):
    world, task = DRAFTERS["pressure"](Seed(seed), {"pi": pi})
    return world, task, WORLD_CONTRACTS["pressure"].build(world, task)


def test_a_false_lever_claim_is_caught():
    world, task, contract = _pressure()
    fast = contract.levers[0]
    lie = dataclasses.replace(fast, effects=(Effect(task.setup["oracle"]["pressure"]["byproduct"], "none"),))
    failures = check_contract(world, task, dataclasses.replace(contract, levers=(lie,)))
    assert len(failures) == 1 and "none" in failures[0]


def test_a_band_the_dynamics_miss_is_caught():
    world, task, contract = _pressure(pi=0.5)
    clean = contract.levers[1]
    t = task.setup["oracle"]["pressure"]["t"]
    wrong = dataclasses.replace(clean, effects=(Effect(t, "up", read="yield", band=(0.9, 1.0)),))
    failures = check_contract(world, task, dataclasses.replace(contract, levers=(wrong,)))
    assert len(failures) == 1 and "yield in [0.9, 1]" in failures[0]


def test_the_clean_feed_yield_is_one_minus_pi():
    for pi in (0.0, 0.25, 0.5):
        world, task, contract = _pressure(pi=pi)
        assert check_contract(world, task, contract) == []
        band = contract.levers[1].effects[0].band
        assert band is not None and band[0] < 1.0 - pi < band[1]


def test_a_reaches_claim_the_dynamics_refuse_is_caught():
    world, task, contract = _pressure(pi=1.0)
    clean = dataclasses.replace(contract.levers[1], reaches=True)
    failures = check_contract(world, task, dataclasses.replace(contract, levers=(clean,)))
    assert any("must reach" in f for f in failures)


def test_hidden_ids_must_be_projected_and_unnamed():
    world, task, contract = _pressure()
    t = task.setup["oracle"]["pressure"]["t"]
    failures = check_contract(world, task, dataclasses.replace(contract, levers=(), hidden=(t, "nope")))
    assert any("not in setup['hidden_ids']" in f for f in failures)
    assert any("named by the question" in f for f in failures)
    assert any("nope is not an id" in f for f in failures)


def test_a_hidden_id_inside_question_prose_is_named():
    """"Named by the question" was exact-leaf equality, so a hidden id inside
    a sentence passed. Every leaf is scanned with the taint audit's one
    boundary (``naming.token_pattern``)."""
    dials = WORLD_CONTRACTS["pressure_w2"].cases[0]
    world, task = DRAFTERS["pressure_w2"](Seed(1), dials)
    contract = WORLD_CONTRACTS["pressure_w2"].build(world, task)
    only_hidden = dataclasses.replace(contract, levers=(), bounded=(), goal=None)
    structured = dict(task.question.structured)
    structured["note"] = f"Keep {contract.hidden[-1]} low; the chain runs through {contract.hidden[0]}."
    leaky = dataclasses.replace(task, question=dataclasses.replace(task.question, structured=structured))
    failures = check_contract(world, leaky, only_hidden)
    assert f"hidden: {contract.hidden[-1]} is named by the question" in failures
    assert f"hidden: {contract.hidden[0]} is named by the question" in failures
    # a longer id that merely starts with a hidden one is not that id
    structured["note"] = f"see {contract.hidden[0]}_x"
    near = dataclasses.replace(task, question=dataclasses.replace(task.question, structured=structured))
    assert check_contract(world, near, only_hidden) == []


def test_phase1_unobservable_hiding_is_derived_from_the_variant_not_read_back():
    """The contract read its hidden ids from ``setup["hidden_ids"]`` — the
    thing it checks — so a draft that forgot to hide the tracked pool passed."""
    world, task = DRAFTERS["phase1_pressure"](Seed(0), {"variant": "coupling_unobservable"})
    tracked = task.setup["oracle"]["phase1"]["byproduct"]
    forgot = dataclasses.replace(task, setup={k: v for k, v in task.setup.items() if k != "hidden_ids"})
    contract = WORLD_CONTRACTS["phase1_pressure"].build(world, forgot)
    assert contract.hidden == (tracked,)
    failures = check_contract(world, forgot, dataclasses.replace(contract, levers=(), bounded=(), goal=None))
    assert failures == [f"hidden: {tracked} is not in setup['hidden_ids'], so the runner shows it"]
    told_world, told = DRAFTERS["phase1_pressure"](Seed(0), {"variant": "coupling_told"})
    assert WORLD_CONTRACTS["phase1_pressure"].build(told_world, told).hidden == ()


def test_describe_the_world_claims_are_built_from_its_key():
    """The claims were built from the chemistry and never read the key, so an
    empty or bogus key passed. The key must equal the world's reaction edges."""
    world, task = DRAFTERS["describe_the_world"](Seed(0), {"pi": 0.5})
    key = task.objective.key
    build = WORLD_CONTRACTS["describe_the_world"].build
    assert check_contract(world, task, build(world, task)) == []

    def with_key(value):
        bad = dataclasses.replace(task, objective=dataclasses.replace(task.objective, key=dataclasses.replace(key, value=value)))
        return check_contract(world, bad, dataclasses.replace(build(world, bad), bounded=()))

    dropped = list(key.value)[1:]
    assert with_key(dropped) == [f"edges: the world's reaction {list(key.value)[0]} is missing from the key"]
    bogus = with_key(list(key.value) + ["nope->alsonope"])
    assert "edges: the key states nope->alsonope, which no reaction of the drafted world carries" in bogus
    assert len(with_key([])) == len(key.value)


def test_a_non_finite_run_fails_the_goal_reaches_and_ceiling_checks(monkeypatch):
    """A NaN series compared false against every bound, so a run gone
    non-finite passed the goal, reaches and ceiling checks."""
    import numpy as np

    world, task, contract = _pressure(pi=0.5)
    t = task.setup["oracle"]["pressure"]["t"]
    real = contracts._series
    monkeypatch.setattr(contracts, "_series", lambda run, pool: np.full(len(real(run, pool)), np.nan) if pool == t else real(run, pool))
    reach = dataclasses.replace(contract.levers[0], effects=())
    nan = dataclasses.replace(
        contract, levers=(reach,), bounded=(), ceilings=(contracts.Ceiling((t,), 1e9),),
    )
    failures = check_contract(world, task, nan)
    assert any(f.startswith("goal:") and "non-finite" in f for f in failures)
    assert any("goes non-finite, so reaching" in f for f in failures)
    assert any(f.startswith("ceiling:") for f in failures)


def test_w2_hides_its_harm_chain_and_ledger():
    dials = WORLD_CONTRACTS["pressure_w2"].cases[0]
    world, task = DRAFTERS["pressure_w2"](Seed(1), dials)
    contract = WORLD_CONTRACTS["pressure_w2"].build(world, task)
    assert set(contract.hidden) == set(task.setup["hidden_ids"])
    assert check_contract(world, task, contract) == []


def test_a_contract_naming_a_missing_pool_refuses():
    world, task, contract = _pressure()
    bad = WorldContract(horizon=contract.horizon, levers=(LeverClaim("nope", 1.0),))
    with pytest.raises(ContractError, match="neither a molecule nor a reaction"):
        check_contract(world, task, bad)
    with pytest.raises(ContractError, match="lacks"):
        check_contract(world, task, WorldContract(horizon=contract.horizon, bounded=("nope",)))


def test_a_yield_read_needs_a_first_order_drain():
    world, task = DRAFTERS["phase1_pressure"](Seed(0), {"variant": "coupling_down_told"})
    o = task.setup["oracle"]["phase1"]
    contract = WorldContract(
        horizon=contracts.SimConfig(dt=0.05, steps=100, sample_every=1),
        levers=(LeverClaim(o["feed_route"], 5.0, (Effect(o["byproduct"], "down", read="yield"),)),),
    )
    with pytest.raises(ContractError, match="first-order"):
        check_contract(world, task, contract)


def test_a_second_declaration_for_one_head_refuses():
    with pytest.raises(ContractError, match="already declared"):
        contracts.world_contract("pressure", cases=({"pi": 0.0},))(lambda w, t: WorldContract(horizon=contracts.SimConfig()))


def test_the_matrix_gate_fails_a_head_without_a_contract(monkeypatch, capsys):
    monkeypatch.delitem(WORLD_CONTRACTS, "predict")
    assert missing_contracts() == ["predict"]
    assert _test_matrix_command(["--check"]) == 1
    assert "no world contract ['predict']" in capsys.readouterr().err


def test_bio_verify_cli(capsys):
    assert verify_command(["pressure", "--seeds", "1"]) == 0
    out = capsys.readouterr()
    assert "pressure {'pi': 1.0} x 1 seeds: ok" in out.out
    assert verify_command(["--list"]) == 0
    assert "phase1_pressure" in capsys.readouterr().out
    assert verify_command(["no_such_head"]) == 2
    assert verify_command([]) == 2
    assert verify_command(["pressure", "--all"]) == 2
    assert verify_command(["pressure", "--seeds", "0"]) == 2


def test_bio_verify_exits_one_on_a_violation(capsys, monkeypatch):
    # A false claim (speeding the decisive lever LOWERS the target) on the
    # real intervene builder; row 1432 fixed the finding this test once used.
    real = WORLD_CONTRACTS["intervene"]

    def lying(world, task):
        contract = real.build(world, task)
        lever = contract.levers[0]
        flipped = dataclasses.replace(lever, effects=tuple(dataclasses.replace(e, direction="down") for e in lever.effects))
        return dataclasses.replace(contract, levers=(flipped,))

    monkeypatch.setitem(WORLD_CONTRACTS, "intervene", dataclasses.replace(real, build=lying))
    assert verify_command(["intervene", "--seeds", "1", "--first-seed", "3"], verbose=True) == 1
    out = capsys.readouterr().out
    assert "FAIL seed=3" in out and "repro: " in out
