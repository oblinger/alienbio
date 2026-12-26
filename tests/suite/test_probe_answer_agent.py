"""Row 1441 — ``probe-answer``, the scripted ProbeAgent: canned answers that are
deterministic and name nothing of the world, and T026's identity (transcript,
actions and score byte-identical with probes on and off)."""

from __future__ import annotations

import json

import pytest

from alienbio.suite.agent import ProbeAgent
from alienbio.suite.agents import AGENTS, PROBE_ANSWERS
from alienbio.suite.conformance import PROBE_VOCABULARY
from alienbio.suite.dist import Seed
from alienbio.suite.experiment import DRAFTERS, record_to_json
from alienbio.suite.metamorphic import PROBE_SET, probe_identity
from alienbio.suite.runner import run

SEED = Seed(41)
TEXTS = [f"Question {i}: is it rising?" for i in range(40)]


def _agent(seed: Seed = SEED):
    return AGENTS["probe-answer"](None)(seed, {})  # type: ignore[arg-type]


def test_answers_are_a_function_of_the_seed_and_the_text():
    agent = _agent()
    assert isinstance(agent, ProbeAgent)
    first = [agent.probe(t) for t in TEXTS]
    # Order, repetition and the observation do not matter.
    assert [agent.probe(t, ({"m": 1.0},)) for t in reversed(TEXTS)] == first[::-1]
    assert [_agent().probe(t) for t in TEXTS] == first
    assert len(set(first)) > 1
    assert [_agent(Seed(42)).probe(t) for t in TEXTS] != first


def test_answers_are_the_declared_probe_vocabulary_and_nothing_else():
    assert {json.loads(a)["answer"] for a in PROBE_ANSWERS} == PROBE_VOCABULARY
    assert all(list(json.loads(a)) == ["answer"] for a in PROBE_ANSWERS)
    assert {_agent().probe(t) for t in TEXTS} <= set(PROBE_ANSWERS)


@pytest.mark.parametrize("opaque", [True, False])
def test_transcript_actions_and_score_are_byte_identical_with_probes_on_and_off(opaque):
    records = {}
    for on in (False, True):
        dials = {"levers": [], "opaque_names": opaque, **({"probes": [dict(p) for p in PROBE_SET]} if on else {})}
        world, task = DRAFTERS["phase1_pressure"](SEED.child("draft"), {"variant": "coupling_withheld"})
        records[on] = run(world, task, _agent(SEED.child("agent")), dials, SEED.child("run"), max_turns=6)
    off, on = records[False], records[True]
    assert probe_identity(off, on) is None
    assert off.probes == () and len(on.probes) == 5  # 2 turns x 2 timings, and the commit
    assert all(p.answer in PROBE_ANSWERS and not p.error for p in on.probes)
    # The whole stored line, not only the relation's fields: what moves is the
    # clock, the probes themselves and the condition that declares them.
    a, b = (record_to_json(r, "c", 0) for r in (off, on))
    moved = {k for k in set(a) | set(b) if json.dumps(a.get(k), sort_keys=True) != json.dumps(b.get(k), sort_keys=True)}
    assert "probes" in moved and moved <= {"wall_time_s", "probes", "condition_key"}
    assert not on.taint_hits
