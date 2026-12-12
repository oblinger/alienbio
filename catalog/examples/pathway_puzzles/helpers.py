"""helpers.py for the pathway puzzles — thin heads over the pipeline
primitives (grade, render, parse, validity), the coverage predicates,
the knockout perturbation, and the drafter the experiment calls."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from alienbio.bio.chemistry import ChemistryImpl
from alienbio.bio.world import Compartment, WorldImpl
from alienbio.expr import Env, X, evaluate, fn
from alienbio.infra.draws import uniform_draw
from alienbio.infra.mk import mk
from alienbio.suite.experiment import Draft
from alienbio.suite.archetypes import MIN_PATHWAY_LENGTH, _is_molecule
from alienbio.suite.grade import grade_answer
from alienbio.suite.perturbations import perturb_rate
from alienbio.suite.render import parse, render
from alienbio.suite.types import Answer, AnswerObjective, Question
from alienbio.suite.validity import non_obvious_causal

HERE = Path(__file__).resolve().parent


@fn(summary="score an answer value against an AnswerObjective's key with its grader")
def grade(value: Any, objective: AnswerObjective) -> float:
    return grade_answer(Answer(value=list(value), kind=objective.key.kind), objective.key, objective.grader)


@fn(summary="a Question rendered through a vocabulary (suite.render)")
def render_question(question: Question, vocab: Any) -> str:
    return render(question, vocab, verb="identify")


@fn(summary="the inverse: text back to the Question (suite.render.parse)")
def parse_question(text: str, vocab: Any, kind: str = "ordered_path") -> Question:
    node = parse(text, vocab, kind=kind, verb="identify")
    assert isinstance(node, Question)
    return node


@fn(summary="the chain's role names r0 … r{n-1}")
def chain_names(n: int) -> list[str]:
    return [f"r{i}" for i in range(int(n))]


@fn(summary="the chain's roles, every one a pathway_node")
def chain_roles(n: int) -> dict[str, str]:
    return {name: "pathway_node" for name in chain_names(n)}


@fn(summary="the chain's edges: one reacts_to per step")
def chain_edges(n: int) -> list[list[str]]:
    names = chain_names(n)
    return [[names[i], names[i + 1], "reacts_to"] for i in range(len(names) - 1)]


@fn(summary="every role gated to molecules")
def chain_constraints(n: int) -> dict[str, list[str]]:
    return {name: ["is_molecule"] for name in chain_names(n)}


@fn(summary="a role constraint: the node is a molecule (archetypes._is_molecule)")
def is_molecule(node: Any) -> bool:
    return _is_molecule(node)


# ---- the host: a hidden chain among distractors, under opaque per-seed ids --

#: Every pool but the start rests at a level drawn from this range (row 1436).
LEVEL_LO, LEVEL_HI = 0.5, 1.5
#: The chain's start is seeded at this level — the mass the chain carries.
START_LEVEL = 100.0

@fn(summary="a chain of `pathway_length` molecules among `distractors` inert ones, every id opaque and drawn from the seed")
def opaque_host(pathway_length: int, distractors: int, *, env: Any) -> WorldImpl:
    """The ``identify_pathway`` host (``pipeline.draft_world``'s shape: a
    linear chain seeded at 100 at its start, rates uniform in [0.1, 1.0],
    inert distractors at 1.0) under ids that do not spell the route (T096).

    ``draft_world`` names the chain's molecules after its roles (``r0`` …)
    and its reactions after their ends (``r0_r1``), so the visible ids state
    the answer and every seed shares one key. Here the chain and the
    distractors are dealt a seed-drawn permutation of ``m1`` … ``mN`` (zero-padded to one width) and
    the reactions one of ``x1`` … — the order is in the stoichiometry alone,
    and the key varies with the seed.

    No position or turn-0 level carries a role either (row 1436): the
    molecules are declared — and so observed — in a per-seed shuffled
    order, and every pool but the start rests at a level drawn from
    [``LEVEL_LO``, ``LEVEL_HI``] whatever its role. The start keeps its 100
    (the chain's mass); the question states it."""
    n, d = int(pathway_length), int(distractors)
    if n < MIN_PATHWAY_LENGTH or d < 0:
        raise ValueError(
            f"opaque_host: pathway_length must be >= {MIN_PATHWAY_LENGTH} and distractors >= 0, got {n}, {d} "
            "(the question states both endpoints, so a two-node chain's question states the whole key)"
        )
    rng = env.ctx.rng
    width = len(str(n + d))
    names = [f"m{i:0{width}d}" for i in rng.permutation(n + d) + 1]
    chain = names[:n]
    # Declared (and observed) in a per-seed shuffle (row 1436: declared
    # chain-first, the observation listed the key in order on every seed).
    order = [names[i] for i in rng.permutation(n + d)]
    molecules = {name: mk.M(name) for name in order}
    rxn_names = [f"x{i:0{len(str(n - 1))}d}" for i in rng.permutation(n - 1) + 1]
    rates = uniform_draw(rng, 0.1, 1.0, size=n - 1)
    reactions = [
        mk.R(rxn_names[i], {molecules[chain[i]]: 1.0}, {molecules[chain[i + 1]]: 1.0}, rate=float(rates[i]))
        for i in range(n - 1)
    ]
    chem = mk.C("host", list(molecules.values()), reactions)
    assert isinstance(chem, ChemistryImpl)
    # Every resting level drawn whatever the role (row 1436: the chain
    # rested at 0 and the filler at 1.0, so turn 0 named the interior).
    levels = uniform_draw(rng, LEVEL_LO, LEVEL_HI, size=n + d)
    concentrations = {name: float(v) for name, v in zip(order, levels)}
    concentrations[chain[0]] = START_LEVEL
    return WorldImpl(chem, (Compartment("cell", None, "cell", 1.0, concentrations=concentrations),))


# ---- coverage predicates: features of a puzzle world ----------------------

@fn(summary="a puzzle whose chain has at most three nodes")
def is_short(world: WorldImpl) -> bool:
    # the chain is the molecules some reaction touches; distractors are inert
    chain = {m.name for rxn in world.chemistry.reactions.values() for m in (*rxn.reactants, *rxn.products)}
    return len(chain) <= 3


@fn(summary="a puzzle whose chain has more than three nodes")
def is_long(world: WorldImpl) -> bool:
    return not is_short(world)


@fn(summary="a puzzle whose host has a molecule feeding two reactions")
def is_branched(world: WorldImpl) -> bool:
    seen: set[str] = set()
    for rxn in world.chemistry.reactions.values():
        for m in rxn.reactants:
            if m in seen:
                return True
            seen.add(m)
    return False


@fn(summary="an admissibility rule for cover: a container holds at most two features")
def at_most_two(features: frozenset[Any]) -> bool:
    return len({key for key, _ in features}) <= 2


# ---- reject-sampling: the perturbation and the validity predicate ---------

@fn(summary="the host with its lexically first reaction (a chain step) throttled to a tenth (suite.perturbations)")
def knockout_first(world: WorldImpl) -> WorldImpl:
    return perturb_rate(world, min(world.chemistry.reactions), 0.1)


#: The gate's floor (T091 AF10): the knocked-out step must move the 3 s
#: trajectory by more than this (L2 over every sample, concentration units).
#: At 1e-3 no world of this family could fail (minimum 10.6 over 30 seeds);
#: at 5.0 it rejects the draws whose throttled step sits too late and too
#: slow for a knockout to show inside the horizon — over seeds 0-59 the
#: host's first draw, 0 at length 3 or 4, 5 at length 5 (6 before row 1436) and 11 at length 6,
#: each redrawn (T091 AM5; puzzles.yaml § 1).
MIN_KNOCKOUT_DEVIATION = 5.0


@fn(summary="validity.non_obvious_causal: knocking out a chain step must move the trajectory visibly")
def non_obvious(baseline: Any, perturbed: Any) -> bool:
    return non_obvious_causal(min_deviation=MIN_KNOCKOUT_DEVIATION)(baseline, perturbed)


@fn(kind="drafter", summary="the pathway puzzles as a drafter: (world, task) with the dials bound")
def puzzles(*, pathway_length: int = 4, distractors: int = 3, env: Any) -> Draft:
    scope = Env.standard(seed=env.ctx.seed, trusted=True).load(HERE / "puzzles.yaml")
    scope.bindings["pathway_length"] = int(pathway_length)
    scope.bindings["distractors"] = int(distractors)
    # `host` is the validity gate's own draw (T091 AM5): a draw the gate
    # rejects is redrawn, so the host the task is carved from is the one gated
    return Draft(evaluate(X.name("host"), scope), evaluate(X.name("task"), scope))
