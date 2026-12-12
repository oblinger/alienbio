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
#: (fixed: delete its row).
#:
#: intervene — the oracle's ``decisive_lever`` (the chain's first reaction)
#: has no leverage at the scored horizon on about a third of seeds (8 of
#: seeds 0-24): by 50 s the closed chain has drained into the target (the
#: passive reach ~ the held mass), so tripling that rate moves the target by
#: < 1e-7 on a 100-unit pool (seed 3: +1.1e-10; seed 14: -1.4e-14). With
#: ``target_margin > 0`` the goal also sits above the held mass, so no rate
#: act can reach it — only a molecule setpoint can.
OPEN_FINDINGS: tuple[tuple[str, int, str], ...] = (
    ("intervene", 3, "lever m0_m1="),
    ("intervene", 14, "lever m0_m1="),
)


def test_every_registered_drafter_head_declares_a_contract():
    framework = {n for n, h in drafter_heads().items() if h.fn.__module__.startswith("alienbio.")}
    assert len(framework) == 12
    assert missing_contracts() == []
    assert framework <= set(WORLD_CONTRACTS)


@pytest.mark.parametrize("drafter", sorted(WORLD_CONTRACTS))
def test_every_drafter_keeps_its_contract(drafter):
    violations = [v for report in verify_drafter(drafter, CI_SEEDS) for v in report.violations]
    assert not violations, "\n".join(f"{v}\n  repro: {v.repro()}" for v in violations)


def test_the_open_findings_still_reproduce():
    for drafter, seed, prefix in OPEN_FINDINGS:
        violations = contracts.verify_draft(drafter, Seed(seed), {})
        assert any(v.claim.startswith(prefix) for v in violations), (drafter, seed)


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


def test_bio_verify_exits_one_on_a_violation(capsys):
    assert verify_command(["intervene", "--seeds", "1", "--first-seed", "3"], verbose=True) == 1
    out = capsys.readouterr().out
    assert "FAIL seed=3" in out and "repro: " in out
