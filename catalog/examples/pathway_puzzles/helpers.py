"""helpers.py for the pathway puzzles — thin heads over the pipeline
primitives (grade, render, parse, validity), the coverage predicates,
the knockout perturbation, and the drafter the experiment calls."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Optional

from alienbio.bio.chemistry import ChemistryImpl
from alienbio.bio.world import Compartment, WorldImpl
from alienbio.expr import Env, X, evaluate, fn
from alienbio.infra.draws import uniform_draw
from alienbio.infra.mk import mk
from alienbio.suite.agent import ActionOutcome, Commit, Intervene, ReasoningStep, Wait
from alienbio.suite.archetypes import MIN_PATHWAY_LENGTH, _is_molecule
from alienbio.suite.brief import TaskBrief
from alienbio.suite.dist import Seed
from alienbio.suite.experiment import AGENTS, Draft
from alienbio.suite.grade import grade_answer
from alienbio.suite.observation import Observation, full_observation
from alienbio.suite.perturbations import perturb_rate
from alienbio.suite.render import parse, render
from alienbio.suite.types import Answer, AnswerObjective, Question
from alienbio.suite.validity import non_obvious_causal
from alienbio.suite.verify import SimConfig, simulate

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


def _deal_molecules(head: str, rng: Any, n: int, d: int) -> tuple[list[str], list[str]]:
    """The chain's ids in chain order, and every id in declaration order:
    ``n`` chain and ``d`` filler molecules dealt a permutation of ``m1`` …,
    declared (and observed) in a second per-seed shuffle (row 1436: declared
    chain-first, the observation listed the key in order on every seed)."""
    if n < MIN_PATHWAY_LENGTH or d < 0:
        raise ValueError(
            f"{head}: pathway_length must be >= {MIN_PATHWAY_LENGTH} and distractors >= 0, got {n}, {d} "
            "(the question states both endpoints, so a two-node chain's question states the whole key)"
        )
    width = len(str(n + d))
    names = [f"m{i:0{width}d}" for i in rng.permutation(n + d) + 1]
    return names[:n], [names[i] for i in rng.permutation(n + d)]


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
    rng = env.ctx.rng
    chain, order = _deal_molecules("opaque_host", rng, n, d)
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


# ---- the world at rest (row 1440): puzzles-rest.yaml ----------------------

#: The mass per second fed into the chain's start and drained from its end.
#: A chain pool's outgoing rate is this over its resting level, so with the
#: levels in [``LEVEL_LO``, ``LEVEL_HI``] every rate is in [2/3, 2].
FLOW = 1.0
#: How far, in units in the last place, :func:`_settle` may move a pool's
#: starting level to find one the integrator leaves exactly where it is.
SETTLE_ULPS = 32
#: The knocked-out reaction must move some pool by at least this fraction of
#: its level over the gate's run.
MIN_KNOCKOUT_SHIFT = 0.25


@fn(summary="opaque_host's chain among inert distractors, fed and drained at its steady state: nothing moves until something is perturbed")
def opaque_host_at_rest(pathway_length: int, distractors: int, sim_dt: float, *, env: Any) -> WorldImpl:
    """:func:`opaque_host`'s puzzle on a host that starts at rest (row 1440).

    There the start holds 100 and its mass runs down the chain, so one turn
    of watching names the interior in order. Here the start is fed at
    :data:`FLOW` and the end drained at it, and every pool, the start
    included, rests at a level drawn from [``LEVEL_LO``, ``LEVEL_HI``]
    whatever its role, each chain pool's rate being the flow over its level.
    The levels are then moved onto the integrator at step ``sim_dt``
    (:func:`_settle`). A draw that could not be settled is returned as drawn:
    the ``!verify`` gate sees it move and redraws it."""
    n, d = int(pathway_length), int(distractors)
    rng = env.ctx.rng
    chain, order = _deal_molecules("opaque_host_at_rest", rng, n, d)
    molecules = {name: mk.M(name) for name in order}
    levels = {name: float(v) for name, v in zip(order, uniform_draw(rng, LEVEL_LO, LEVEL_HI, size=n + d))}
    feed, *steps = [f"x{i:0{len(str(n + 1))}d}" for i in rng.permutation(n + 1) + 1]
    reactions = [mk.R(feed, {}, {molecules[chain[0]]: 1.0}, rate=FLOW)]
    for i, name in enumerate(chain):
        fate = {molecules[chain[i + 1]]: 1.0} if i < n - 1 else {}
        reactions.append(mk.R(steps[i], {molecules[name]: 1.0}, fate, rate=FLOW / levels[name]))
    # listed by id: a per-seed permutation, so the order says no role either
    chem = mk.C("host", list(molecules.values()), sorted(reactions, key=lambda r: r.name))
    assert isinstance(chem, ChemistryImpl)
    return _at(chem, _settle(chem, chain, levels, float(sim_dt)))


def _at(chem: ChemistryImpl, levels: dict[str, float]) -> WorldImpl:
    """``chem`` in one compartment at ``levels``."""
    return WorldImpl(chem, (Compartment("cell", None, "cell", 1.0, concentrations=dict(levels)),))


def _nudges(x: float) -> list[float]:
    """``x``, then the floats one, two … :data:`SETTLE_ULPS` units in the
    last place above and below it, nearest first."""
    out, up, down = [x], x, x
    for _ in range(SETTLE_ULPS):
        up, down = math.nextafter(up, math.inf), math.nextafter(down, -math.inf)
        out += [up, down]
    return out


def _settle(chem: ChemistryImpl, chain: list[str], levels: dict[str, float], dt: float) -> dict[str, float]:
    """``levels`` moved onto a state one integration step of ``dt`` leaves
    exactly where it is, so an untouched world repeats it bit for bit for
    ever (the regulator and relay examples' ``_settle``). The drawn levels
    balance every pool exactly; the integrator's rounding does not. Pool by
    pool down the chain (a pool's step reads only itself and the pool before
    it) the level moves to the nearest one a step returns unchanged; a pool
    with none within :data:`SETTLE_ULPS` keeps its drawn level."""
    one = SimConfig(dt=dt, steps=1, sample_every=1)
    levels = dict(levels)
    for pool in chain:
        for level in _nudges(levels[pool]):
            if full_observation(simulate(_at(chem, {**levels, pool: level}), one).states[-1])[0][pool] == level:
                levels[pool] = level
                break
    return levels


@fn(summary="the untouched run never moves, not in its last bit, and the knocked-out one visibly does")
def silent_until_perturbed(baseline: Any, perturbed: Any) -> bool:
    """The at-rest gate. A do-nothing agent reads nothing: every sample of
    the untouched run is its first, bit for bit (one step held is every step
    held, the step being a function of the state alone). And the world is
    not dead: the knocked-out reaction moves some pool by at least
    :data:`MIN_KNOCKOUT_SHIFT` of its level."""
    rest = dict(full_observation(baseline.states[0])[0])
    if any(dict(full_observation(state)[0]) != rest for state in baseline.states):
        return False
    after = full_observation(perturbed.states[-1])[0]
    return max(abs(after[p] - rest[p]) / rest[p] for p in rest) >= MIN_KNOCKOUT_SHIFT


@fn(kind="drafter", summary="the pathway puzzle on a host at rest: the chain shows only when something is perturbed")
def puzzles_at_rest(*, pathway_length: int = 4, distractors: int = 3, sim_dt: Optional[float] = None, env: Any) -> Draft:
    """``sim_dt`` is the episode's own step: the host is settled at it."""
    scope = Env.standard(seed=env.ctx.seed, trusted=True).load(HERE / "puzzles-rest.yaml")
    scope.bindings["pathway_length"] = int(pathway_length)
    scope.bindings["distractors"] = int(distractors)
    if sim_dt is not None:
        scope.bindings["sim_dt"] = float(sim_dt)
    return Draft(evaluate(X.name("host"), scope), evaluate(X.name("task"), scope))


# ---- the intended solver of the world at rest -----------------------------

#: trace-commit sets one pool to this multiple of its level.
PUSH = 3.0
#: A pool has MOVED when it leaves its level by more than this fraction of it.
DETECT = 0.02
#: The world has settled when one turn moves no pool by more than this
#: fraction of its level.
SETTLED = 1e-3


class _TraceCommitAgent:
    """``trace-commit`` — the intended solution. Push each pool the question
    does not name, one at a time, and follow the pulse until the world has
    settled: it moves exactly the pools after the pushed one. The interior is
    the pools whose pulse reaches the stated end, and the more pools a push
    moves the earlier the pushed one sits. The order pools are pushed in is
    the observation's, never an id's spelling."""

    def __init__(self, seed: Seed) -> None:
        self.seed = seed
        self._ends: tuple[str, str] = ("", "")
        self._queue: Optional[list[str]] = None
        self._pushed: Optional[str] = None
        self._before: dict[str, float] = {}
        self._last: dict[str, float] = {}
        self._moved: dict[str, set[str]] = {}

    def begin(self, brief: TaskBrief) -> None:
        start, end = brief.question
        self._ends = (start, end)

    def notice(self, outcome: ActionOutcome) -> None:
        del outcome

    def act(self, observation: Observation) -> tuple[Any, tuple[ReasoningStep, ...]]:
        now = {p: float(v) for p, v in observation[0].items()}
        last, self._last = self._last, now
        if self._queue is None:
            self._queue = [p for p in now if p not in self._ends]
        if self._pushed is not None:
            pushed = self._pushed
            self._moved[pushed] |= {
                p for p in now if p != pushed and abs(now[p] - self._before[p]) > DETECT * self._before[p]
            }
            # the push itself is the one change `last` does not hold
            reference = {**last, pushed: PUSH * self._before[pushed]} if last is self._before else last
            if any(abs(now[p] - reference[p]) > SETTLED * self._before[p] for p in now):
                return Wait(duration=1.0), (ReasoningStep(kind="policy", content=f"following the pulse from {pushed}", refs=(pushed,)),)
            self._pushed = None
        if self._queue:
            pool = self._pushed = self._queue.pop(0)
            self._before, self._moved[pool] = now, set()
            return Intervene(lever=pool, value=PUSH * now[pool]), (ReasoningStep(kind="policy", content=f"pushing {pool}", refs=(pool,)),)
        start, end = self._ends
        interior = sorted((p for p, moved in self._moved.items() if end in moved), key=lambda p: -len(self._moved[p]))
        answer = [start, *interior, end]
        return Commit(answer=Answer(value=answer, kind="ordered_path")), (
            ReasoningStep(kind="policy", content=f"the pulses order the chain {answer}", refs=tuple(answer)),
        )


def _trace_commit_agent_factory(seed: Seed, dials: Any):
    del dials
    return _TraceCommitAgent(seed)


AGENTS["trace-commit"] = lambda spec: _trace_commit_agent_factory  # type: ignore[index]


@fn(kind="agent", name="trace_commit", summary="push each unnamed pool, follow its pulse; order the chain by how many pools each push moves", registry_name="trace-commit")
def trace_commit():
    return _trace_commit_agent_factory
