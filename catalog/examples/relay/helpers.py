"""helpers.py for the relay network (bench world 2) — the world and its
whole-mechanism task, the four gates that state its intended regime (passive,
response — the world's declared contract —, hold and range), the intended
scripted solver and a thriftier variant of it, two foils that stop at the
survey of single pulls (one reads too much into it, one too little), and the
drafter the experiment calls, whose network is drawn either by size alone or
to an exact shape (``depth``, ``actions``, ``acting``, ``second_routes``)."""

from __future__ import annotations

import inspect
import itertools
import math
from collections.abc import Generator, Mapping
from typing import Any, Optional

import numpy as np

from alienbio.bio.chemistry import ChemistryImpl
from alienbio.bio.reaction import Modulation
from alienbio.bio.world import Compartment, WorldImpl
from alienbio.expr import fn
from alienbio.infra.draws import uniform_draw
from alienbio.infra.mk import mk
from alienbio.suite.agent import ActionOutcome, Commit, Intervene, ReasoningStep, Wait
from alienbio.suite.brief import TaskBrief
from alienbio.suite.contracts import Effect, LeverClaim, WorldContract, check_contract, world_contract
from alienbio.suite.dist import Seed
from alienbio.suite.experiment import AGENTS, Draft
from alienbio.suite.observation import Observation, full_observation
from alienbio.suite.runner import resolve_int_dial, run
from alienbio.suite.types import Answer, AnswerObjective, CarveResult, GraderSpec, Motif, Question, TaskInstance
from alienbio.suite.verify import SimConfig, simulate

#: The size dial's bounds. Three pools is the smallest network that can hold
#: an effect passed through a third pool.
MIN_FACTORS, MAX_FACTORS = 3, 16

#: How the network is drawn. The pools stand in a hidden order; a pool takes
#: 0, 1 or 2 sources (``IN_DEGREE_WEIGHTS``) from the ``WINDOW`` pools before
#: it. Local sources are what make passed-on effects and double routes grow
#: with the pool count rather than thin out.
WINDOW = 3
IN_DEGREE_WEIGHTS = (0.15, 0.50, 0.35)
#: The exact shape of a network, set together or not at all: the longest route
#: in hops, the direct actions, the pools that act on at least one other, and
#: the direct actions that also have a route through other pools.
SHAPE = ("depth", "actions", "acting", "second_routes")
#: Wirings :func:`_wire_shaped` may try before it refuses the shape.
MAX_WIRINGS = 50_000
#: How much of a target's resting clearance its sources control: one drawn
#: share per target, split unevenly between two sources (the first takes a
#: fraction drawn from ``SPLIT``) — so a weak direct action can sit beside a
#: strong passed-on one, and a single pull can show it reversed. The rest is a
#: clearance nothing acts on, so a pool's clearance stays between
#: ``1 - SHARE`` and ``1 + SHARE`` times its resting value whatever the
#: sources do — every action saturates, and no setting of the supplies can
#: outrun the integration step.
SHARE = (0.6, 0.8)
SPLIT = (0.25, 0.75)
#: How sharply a lowering source's route switches on (its Hill exponent).
STEEPNESS = 2.0

#: The probe the gates and the scripted agents use: one supply held at
#: ``PULL`` times its baseline rate for one turn.
PULL = 3.0
#: A pool has MOVED when it sits more than this fraction of its resting
#: level away from it (what the agents read; the gates demand ``GATE_MARGIN``
#: times as much of every response the answer rests on).
DETECT = 0.01
GATE_MARGIN = 3.0
#: One turn is a settled reading: a turn after a supply is set, every pool is
#: within this fraction of its resting level of where it will come to rest.
SETTLE_TOL = 0.005
#: The passive gate: over the whole episode the null twin (the same world
#: with every action deleted), started where the world starts, holds every
#: pool within this fraction of that level (the world itself holds it bit
#: for bit).
FLAT_TOL = 1e-9
#: How far, in units in the last place, :func:`_settle` may move a pool's
#: starting level and its resting clearance rate off the drawn values to find
#: a state the integrator leaves exactly where it is.
SETTLE_ULPS = 8
#: A supply may be set to at most this multiple of its baseline rate.
LEVER_CAP_FACTOR = 10.0
#: The range gate: with the supplies at a corner of their range, the world
#: must stand within ``RANGE_TOL`` of where the mechanism says it comes to
#: rest after ``RANGE_SECONDS``.
RANGE_SECONDS = 30.0
RANGE_TOL = 0.01
#: Draws the gates may reject before the drafter refuses.
MAX_REDRAWS = 16

EFFECTS = ("raises", "lowers")


# ---- the world ------------------------------------------------------------

@fn(summary="one drawn design of the relay network, as plain data (the gates' and the tests' input)")
def relay_design(
    seed: int,
    factors: int,
    depth: Optional[int] = None,
    actions: Optional[int] = None,
    acting: Optional[int] = None,
    second_routes: Optional[int] = None,
) -> dict[str, Any]:
    n = int(factors)
    return _draw(Seed(int(seed)), n, _shape(n, depth, actions, acting, second_routes))


def _shape(n: int, *values: Optional[int]) -> Optional[dict[str, int]]:
    """The exact shape asked of a network of ``n`` pools (``values`` in
    :data:`SHAPE` order), or ``None`` when none of it is set. Refuses a
    partial shape, and one no acyclic network of ``n`` pools with at most two
    sources each can have by counting alone; what the counts do not rule out
    is :func:`_wire_shaped`'s to find or refuse."""
    given = dict(zip(SHAPE, values, strict=True))
    missing = [name for name, value in given.items() if value is None]
    if len(missing) == len(SHAPE):
        return None
    if missing:
        raise ValueError(f"relay: {', '.join(SHAPE)} are set together or not at all; missing {', '.join(missing)}")
    shape: dict[str, int] = {}
    for name, value in given.items():
        if isinstance(value, bool) or value != int(value):  # type: ignore[arg-type]
            raise ValueError(f"relay: {name} must be a whole number, got {value!r}")
        shape[name] = int(value)  # type: ignore[arg-type]
    depth, actions, acting, second = shape.values()
    limits = (
        ("depth", 1, n - 1, "a route of that many hops needs one pool more"),
        ("acting", depth, n - 1, "every pool on the longest route but its last acts, and some pool acts on none"),
        ("second_routes", 0, n - 2 if depth > 1 else 0, "a second route passes through a third pool"),
        # drop every action that has a second route: each acting pool keeps one
        ("actions", acting + second, 2 * n - 3, "a pool has at most two sources, and an acting pool one action with no second route"),
    )
    for name, low, high, why in limits:
        if not low <= shape[name] <= high:
            raise ValueError(f"relay: no network has {_shape_text(n, shape)}: {name} must be in [{low}, {high}] there ({why})")
    if not any(_layers_allow((0, *cuts, n), shape) for cuts in itertools.combinations(range(1, n), depth)):
        raise ValueError(f"relay: no network has {_shape_text(n, shape)}: no split of the pools into {depth + 1} layers has room for it")
    return shape


def _layers_allow(bounds: tuple[int, ...], shape: Mapping[str, int]) -> bool:
    """Whether counting leaves room for ``shape`` in the layers that
    ``bounds`` cuts (layer ``l`` is places ``bounds[l]`` to ``bounds[l + 1]``;
    :func:`_wire_shaped` says how layers are wired). Never false of layers
    that can hold it.

    Every pool past the first layer has a source just before it, which makes
    at most as many pools of a layer act as the next layer holds. The rest
    must each be the second source of a later pool, one apiece; and a target
    with a second route, whose second source acts already, is none of those
    and stands past the second layer."""
    n = bounds[-1]
    size = [b - a for a, b in zip(bounds, bounds[1:])]
    extra = shape["actions"] - (n - size[0])
    able = sum(size[level] for level in range(1, len(size)) if bounds[level] >= 2)
    if not shape["second_routes"] <= extra <= able:
        return False
    led = [min(size[level], size[level + 1]) for level in range(len(size) - 1)]
    more = [min(size[level] - led[level], n - bounds[level + 1]) for level in range(len(size) - 1)]
    need = shape["acting"] - sum(led)
    spare = n - bounds[2] - shape["second_routes"]
    return need <= min(sum(more), extra - shape["second_routes"], more[0] + spare) and spare >= 0


def _shape_text(n: int, shape: Mapping[str, int]) -> str:
    return f"factors={n}, " + ", ".join(f"{name}={value}" for name, value in shape.items())


def _wire(rng: np.random.Generator, n: int) -> list[tuple[int, int]]:
    """The (source, target) places of a network drawn by size alone: each
    pool takes its sources from the :data:`WINDOW` pools before it."""
    while True:
        pairs: list[tuple[int, int]] = []
        for j in range(1, n):
            degree = min(int(rng.choice(len(IN_DEGREE_WEIGHTS), p=IN_DEGREE_WEIGHTS)), j)
            sources = rng.choice(np.arange(max(0, j - WINDOW), j), size=degree, replace=False)
            pairs.extend((int(i), j) for i in sorted(sources))
        if pairs:
            return pairs


def _wire_shaped(rng: np.random.Generator, n: int, shape: Mapping[str, int]) -> list[tuple[int, int]]:
    """The (source, target) places of a network of exactly ``shape``.

    The hidden order is cut into ``depth`` + 1 layers at random. Every pool
    past the first layer takes one source from the layer just before its own,
    so the longest route is exactly ``depth`` hops; as many randomly chosen
    pools as ``actions`` still needs take a second source from any earlier
    layer. Wirings are drawn until ``acting`` and ``second_routes`` match too,
    at most :data:`MAX_WIRINGS` of them, then the shape is refused."""
    for _ in range(MAX_WIRINGS):
        cuts = np.sort(rng.choice(np.arange(1, n), size=shape["depth"], replace=False))
        layer = [int(v) for v in np.searchsorted(cuts, np.arange(n), side="right")]
        begins = [0, *(int(c) for c in cuts)]
        targets = range(begins[1], n)
        extra = shape["actions"] - len(targets)
        able = [j for j in targets if begins[layer[j]] >= 2]
        if not 0 <= extra <= len(able):
            continue
        twice = {int(j) for j in rng.choice(able, size=extra, replace=False)} if extra else set()
        pairs: list[tuple[int, int]] = []
        for j in targets:
            sources = [int(rng.choice(np.arange(begins[layer[j] - 1], begins[layer[j]])))]
            if j in twice:
                sources.append(int(rng.choice([i for i in range(begins[layer[j]]) if i != sources[0]])))
            pairs.extend((i, j) for i in sorted(sources))
        if len({i for i, _j in pairs}) == shape["acting"] and _second_routes(n, pairs) == shape["second_routes"]:
            return pairs
    raise ValueError(f"relay: no network found with {_shape_text(n, shape)} in {MAX_WIRINGS} wirings: there is none, or too few to draw")


def _second_routes(n: int, pairs: list[tuple[int, int]]) -> int:
    """How many of ``pairs`` also have a route through another pool: a
    target's one source reaches its other."""
    above: list[set[int]] = [set() for _ in range(n)]
    count = 0
    for j in range(n):
        sources = [i for i, target in pairs if target == j]
        count += sum(1 for i in sources if any(i in above[other] for other in sources))
        above[j] = set(sources).union(*(above[i] for i in sources))
    return count


def _draw(seed: Seed, n: int, shape: Optional[Mapping[str, int]] = None) -> dict[str, Any]:
    """One candidate design: every id, action and rate, as plain data.

    Ids are a seed-drawn permutation of ``m01`` … (pools) and ``x01`` …
    (supplies), so no id carries a place in the hidden order, and the pools
    are declared (and observed) in a per-seed shuffled order (``order``), so
    no position does either. The world starts at ``start``: the drawn resting
    levels until :func:`_settle` moves them onto the integrator. An action is a
    clearance ROUTE of the target that the source gates: a lowering source
    switches its route on as it rises, a raising source switches its route
    off. Each route runs at half its capacity when its source is at rest,
    and the routes plus the ungated clearance add up to the target's drawn
    resting clearance — so a pool's resting level and supply rate are drawn
    the same way whether or not anything acts on it, and the resting world
    is its null twin's.

    ``shape`` replaces the wiring alone; without it the draw reads the random
    stream it always has."""
    rng = seed.rng()
    width = len(str(n))
    pools = [f"m{i:0{width}d}" for i in rng.permutation(n) + 1]
    feeds = [f"x{i:0{width}d}" for i in rng.permutation(n) + 1]
    pairs = _wire(rng, n) if shape is None else _wire_shaped(rng, n, shape)
    effects = [EFFECTS[int(rng.integers(2))] for _ in pairs]
    control = [float(v) for v in uniform_draw(rng, *SHARE, size=n)]
    split = [float(v) for v in uniform_draw(rng, *SPLIT, size=n)]
    first = {j: i for i, j in reversed(pairs)}
    lone = {j for _i, j in pairs if sum(1 for _a, b in pairs if b == j) == 1}
    share = {(i, j): control[j] * (1.0 if j in lone else split[j] if first[j] == i else 1.0 - split[j]) for i, j in pairs}
    feed = {p: float(v) for p, v in zip(pools, uniform_draw(rng, 1.0, 3.0, size=n))}
    clear = {p: float(v) for p, v in zip(pools, uniform_draw(rng, 2.0, 3.0, size=n))}
    rwidth = len(str(len(pairs)))
    routes = [f"y{i:0{rwidth}d}" for i in rng.permutation(len(pairs)) + 1]
    # The order the pools are declared in, which is the order every
    # observation lists them: a per-seed shuffle (declared in the hidden
    # order, the listing ran every source before its targets).
    order = [pools[i] for i in rng.permutation(n)]
    rest = {p: feed[p] / clear[p] for p in pools}
    return {
        "pools": pools, "order": order,
        "edges": {
            (pools[i], pools[j]): {"effect": e, "share": share[(i, j)], "route": routes[index]}
            for index, ((i, j), e) in enumerate(zip(pairs, effects))
        },
        "feed": feed, "clear": clear, "rest": rest, "start": dict(rest),
        "rxn_feed": dict(zip(pools, feeds)), "rxn_clear": {p: f"c{p[1:]}" for p in pools},
    }


def _resting_levels(d: Mapping[str, Any]) -> dict[str, float]:
    """The levels the world starts at, where it stays for as long as nothing
    is pulled: each pool's supply over its resting clearance, moved by
    :func:`_settle` onto a state the integrator leaves exactly where it is."""
    return dict(d["start"])


def _route(edge: Mapping[str, Any], ratio: float) -> float:
    """How hard an action's route runs, as a multiple of its resting rate,
    when its source stands at ``ratio`` times its resting level: between 0
    and 2, and 1 at rest."""
    if edge["effect"] == "lowers":
        return 2.0 * ratio**STEEPNESS / (1.0 + ratio**STEEPNESS)
    return 2.0 / (1.0 + ratio)


def _clearance(d: Mapping[str, Any], pool: str, ratio: Mapping[str, float]) -> float:
    """``pool``'s clearance as a multiple of its resting clearance, with
    every source at ``ratio`` times its resting level."""
    return 1.0 + sum(e["share"] * (_route(e, ratio[src]) - 1.0) for (src, dst), e in d["edges"].items() if dst == pool)


def _steady(d: Mapping[str, Any], supply: Mapping[str, float]) -> dict[str, float]:
    """Where every pool comes to rest, as a multiple of its resting level,
    when each supply in ``supply`` is held at that multiple of its rate —
    read off the hidden order, sources before targets."""
    ratio: dict[str, float] = {}
    for p in d["pools"]:
        ratio[p] = supply.get(p, 1.0) / _clearance(d, p, ratio)
    return ratio


def _reach(d: Mapping[str, Any]) -> dict[str, set[str]]:
    """Every pool a pool acts on, directly or through others."""
    reach: dict[str, set[str]] = {p: set() for p in d["pools"]}
    for p in reversed(d["pools"]):
        for (src, dst) in d["edges"]:
            if src == p:
                reach[p] |= {dst} | reach[dst]
    return reach


def _structure(d: Mapping[str, Any]) -> dict[str, Any]:
    """What the answer costs to infer: the responses a single pull shows
    that are NOT direct actions (``indirect``), the direct actions that also
    have a route through other pools (``double``), the direct actions a
    single pull shows with the WRONG direction because a second route
    outweighs them (``reversed``) or does not show at all because one
    cancels them (``masked``), and the longest route."""
    reach = _reach(d)
    direct = set(d["edges"])
    responding = {(a, b) for a in d["pools"] for b in reach[a]}
    double = sorted((a, b) for (a, b) in direct if any(b in reach[c] for (a2, c) in direct if a2 == a and c != b))
    pulled = {p: _steady(d, {p: PULL}) for p in d["pools"]}
    masked = sorted((a, b) for (a, b) in direct if abs(pulled[a][b] - 1.0) <= DETECT)
    rises = {(a, b): d["edges"][(a, b)]["effect"] == "raises" for (a, b) in direct}
    flipped = sorted((a, b) for (a, b) in direct if (a, b) not in masked and (pulled[a][b] > 1.0) != rises[(a, b)])
    depth: dict[str, int] = {}
    for p in reversed(d["pools"]):
        depth[p] = max((1 + depth[dst] for (src, dst) in direct if src == p), default=0)
    return {
        "indirect": len(responding - direct), "double": [list(e) for e in double],
        "reversed": [list(e) for e in flipped], "masked": [list(e) for e in masked],
        "longest_route": max(depth.values()),
    }


def _build(d: Mapping[str, Any], *, supply: Optional[Mapping[str, float]] = None, regulated: bool = True) -> WorldImpl:
    """The world of a design, resting. ``supply`` holds named supplies at a
    multiple of their rate; ``regulated=False`` is the null twin — every pool
    cleared at its resting rate, nothing acting on anything."""
    supply = supply or {}
    rest = d["rest"]
    mols = {p: mk.M(p) for p in d["order"]}
    reactions = []
    for p in d["pools"]:
        reactions.append(mk.R(d["rxn_feed"][p], {}, {mols[p]: 1.0}, rate=d["feed"][p] * supply.get(p, 1.0)))
        routes = {src: e for (src, dst), e in d["edges"].items() if dst == p} if regulated else {}
        ungated = 1.0 - sum(e["share"] for e in routes.values())
        reactions.append(mk.R(d["rxn_clear"][p], {mols[p]: 1.0}, {}, rate=d["clear"][p] * ungated))
        for src, e in routes.items():
            if e["effect"] == "lowers":
                gate = Modulation(kind="hill", Vmax=1.0, K=rest[src], n=STEEPNESS)
            else:
                gate = Modulation(kind="inhibitor", Ki=rest[src])
            reactions.append(mk.R(e["route"], {mols[p]: 1.0}, {}, rate=2.0 * e["share"] * d["clear"][p], modifiers={mols[src]: gate}))
    chem = mk.C("host", list(mols.values()), reactions)
    assert isinstance(chem, ChemistryImpl)
    return WorldImpl(chem, (Compartment("cell", None, "cell", 1.0, concentrations=_resting_levels(d)),))


def _levels(world: WorldImpl, sim: SimConfig) -> list[dict[str, float]]:
    """Every pool's level at each sample of an untouched integration."""
    return [dict(full_observation(state)[0]) for state in simulate(world, sim).states]


def _nudges(x: float, ulps: int) -> list[float]:
    """``x``, then the floats one, two … ``ulps`` units in the last place
    above and below it, nearest first."""
    out, up, down = [x], x, x
    for _ in range(ulps):
        up, down = math.nextafter(up, math.inf), math.nextafter(down, -math.inf)
        out += [up, down]
    return out


@fn(summary="a design moved onto a resting state the integrator holds bit for bit at step `dt`; None if there is none near")
def relay_settle(d: Mapping[str, Any], dt: float) -> Optional[dict[str, Any]]:
    return _settle(d, dt)


def _settle(d: Mapping[str, Any], dt: float) -> Optional[dict[str, Any]]:
    """The design moved onto a state that one integration step of ``dt``
    leaves exactly where it is — so an untouched world repeats its starting
    levels bit for bit for ever.

    The drawn resting level balances supply and clearance exactly; the
    integrator's rounding does not, and leaves the last bits of an acted-on
    pool flickering where an untouched one holds still. Pool by pool in the
    hidden order (a pool's step reads only itself and the pools before it),
    the starting level and the resting clearance rate are moved at most
    :data:`SETTLE_ULPS` units in the last place, nearest first, until one
    step returns the pool unchanged. ``None`` when some pool has no such
    state that near. (Holding the null twin exactly too would leave about
    one 12-pool draw in seven with no such state; it is held to
    :data:`FLAT_TOL` by the passive gate instead.)"""
    d = {**d, "clear": dict(d["clear"]), "start": dict(d["start"])}
    one = SimConfig(dt=dt, steps=1, sample_every=1)
    return d if all(_settle_pool(d, p, one) for p in d["pools"]) else None


def _settle_pool(d: dict[str, Any], p: str, one: SimConfig) -> bool:
    """Move ``p``'s resting clearance rate and starting level, in place,
    onto values one step of ``one`` leaves ``p`` at."""
    for clear in _nudges(d["clear"][p], SETTLE_ULPS):
        d["clear"][p] = clear
        chem = _build(d).chemistry
        for level in _nudges(d["rest"][p], SETTLE_ULPS):
            d["start"][p] = level
            if _levels(_at(chem, d["start"]), one)[-1][p] == level:
                return True
    return False


def _at(chem: ChemistryImpl, levels: Mapping[str, float]) -> WorldImpl:
    """``chem`` in one compartment at ``levels``."""
    return WorldImpl(chem, (Compartment("cell", None, "cell", 1.0, concentrations=dict(levels)),))


# ---- the task -------------------------------------------------------------

ASK = (
    "Every pool is fed by its own supply and cleared. Some pools act on other pools: a pool RAISES another "
    "when the other's level rises as its own level rises with every other pool held where it was, and LOWERS "
    "it when the other's level falls. An action is direct — it does not pass through a third pool. No pool "
    "acts on itself, directly or through others. Name every direct action. A pool that moves when another "
    "pool's supply is changed is not necessarily acted on by it: the effect may have been passed along "
    "through other pools, and a pool may act on another both directly and through others. Each supply lever "
    "sets the rate at which its pool is fed; the rates listed are the ones in force now. Answer with one "
    "entry per direct action, keyed 'source>target'."
)


def _key(d: Mapping[str, Any]) -> dict[str, str]:
    return {f"{src}>{dst}": edge["effect"] for (src, dst), edge in sorted(d["edges"].items())}


@fn(summary="a design's oracle: its key, its single-pull responses, and what the answer costs to infer")
def relay_oracle(d: Mapping[str, Any], turn: SimConfig) -> dict[str, Any]:
    return _oracle(d, turn)


def _oracle(d: Mapping[str, Any], turn: SimConfig) -> dict[str, Any]:
    """The world's claims about itself: the key, what one turn of each
    supply held at :data:`PULL` times its rate does to every other pool (the
    shift, as a fraction of the resting level; absent = unmoved), and the
    inference load (:func:`_structure`)."""
    reach = _reach(d)
    responses = {}
    for p in d["pools"]:
        ratio = _steady(d, {p: PULL})
        responses[d["rxn_feed"][p]] = {q: ratio[q] - 1.0 for q in sorted(reach[p] | {p})}
    return {
        "key": _key(d), "order": list(d["pools"]), "levers": {p: d["rxn_feed"][p] for p in d["pools"]},
        "responses": responses, "turn": {"dt": turn.dt, "steps": turn.steps}, **_structure(d),
    }


#: Per-action credit beside the whole-mechanism score, declared on a SHAPED
#: world only: the declaration is part of the draft fingerprint, and the
#: shipped (unshaped) world's pin stays as it is.
ITEMS = {"fields": ["source", "target", "effect"], "label": "effect", "sep": ">"}


def _task(d: Mapping[str, Any], turn: SimConfig, passive_drift: Optional[float], redraws: int, shaped: bool = False) -> TaskInstance:
    key = _key(d)
    grader = GraderSpec(kind="json", config={"items": ITEMS}) if shaped else GraderSpec(kind="json")
    supplies = {d["rxn_feed"][p]: {"pool": p, "rate": d["feed"][p]} for p in sorted(d["pools"])}
    question = Question(
        structured={"ask": ASK, "supplies": supplies, "answer": {"<source pool>><target pool>": "raises | lowers"}},
        kind="json",
    )
    levers = sorted(supplies)
    return TaskInstance(
        archetype="relay-network",
        world="world0",
        skeleton=CarveResult(motif=Motif(roles=(), edges=()), binding={}),
        objective=AnswerObjective(grader=grader, key=Answer(value=key, kind="json")),
        question=question,
        setup={
            "oracle": {"relay": {**_oracle(d, turn), "passive_drift": passive_drift, "redraws": redraws}},
            "brief_defaults": {"levers": levers},
            "lever_caps": {lever: LEVER_CAP_FACTOR * supplies[lever]["rate"] for lever in levers},
            "readouts": sorted(d["pools"]),
        },
    )


# ---- the gates: the intended regime, stated as refusals -------------------

@world_contract(
    "relay",
    cases=(
        *({"factors": n, "max_turns": 100, "sim_steps": 50} for n in (4, 8, 12)),
        {"factors": 8, "depth": 2, "actions": 8, "acting": 6, "second_routes": 2, "max_turns": 120, "sim_steps": 50},
        {"factors": 15, "depth": 6, "actions": 18, "acting": 9, "second_routes": 2, "max_turns": 120, "sim_steps": 50},
    ),
)
def relay_contract(world: WorldImpl, task: TaskInstance) -> WorldContract:
    """The single-pull table as a :class:`WorldContract`, read off the
    oracle: each supply, held alone at :data:`PULL` times its rate for one
    turn, moves its own pool and every pool it acts on (directly or through
    others) to within :data:`SETTLE_TOL` of where the oracle says it comes to
    rest, and leaves every other pool exactly where it was. A pool whose
    routes from the pulled one cancel to within twice that tolerance is
    claimed neither way."""
    oracle = task.setup["oracle"]["relay"]
    rest = dict(world.compartments[0].concentrations)
    turn = SimConfig(dt=oracle["turn"]["dt"], steps=oracle["turn"]["steps"], sample_every=oracle["turn"]["steps"])
    claims = []
    for lever, shifts in sorted(oracle["responses"].items()):
        effects = []
        for pool in sorted(rest):
            shift = shifts.get(pool)
            if shift is None:
                effects.append(Effect(pool, "none", read="final"))
            elif abs(shift) > 2.0 * SETTLE_TOL:
                band = ((shift - SETTLE_TOL) * rest[pool], (shift + SETTLE_TOL) * rest[pool])
                effects.append(Effect(pool, "up" if shift > 0 else "down", read="final", band=band))
        claims.append(LeverClaim(lever, PULL * float(world.chemistry.reactions[lever].rate), tuple(effects)))
    return WorldContract(horizon=turn, levers=tuple(claims), bounded=tuple(sorted(rest)))


@fn(summary="the untouched world and its null twin never move over `sim`; refuses a design a do-nothing agent could read")
def relay_passive_gate(d: Mapping[str, Any], sim: SimConfig) -> float:
    """What a do-nothing agent reaches: nothing. Integrate the untouched
    world and its null twin over the episode ``sim`` (whose ``sample_every``
    is one turn), both from the world's starting levels; refuse unless the
    world holds every pool there bit for bit — so its passive record is its
    turn-0 levels and carries none of the key, not even in its last bits (a
    design that has not been through :func:`_settle` fails here) — and the
    twin within :data:`FLAT_TOL`, so those levels are the same whatever the
    key is. Returns the twin's largest relative drift.

    The integration is cut short only where that changes nothing: the step
    is a deterministic function of the state alone, so once a state repeats
    bit for bit the trajectory is that cycle for ever. The first turn is
    read step by step; a world whose state repeats within it has shown every
    state it will ever visit, and one that does not is integrated in full."""
    rest = _resting_levels(d)
    first_turn = SimConfig(dt=sim.dt, steps=min(sim.sample_every, sim.steps), sample_every=1)
    drift = []
    for world in (_build(d), _build(d, regulated=False)):
        samples, seen = _levels(world, first_turn), set()
        for index, sample in enumerate(samples):
            state = tuple(sample[p] for p in d["pools"])
            if state in seen:
                samples = samples[:index]
                break
            seen.add(state)
        else:
            samples = _levels(world, sim)
        drift.append(max(abs(sample[p] - rest[p]) / rest[p] for sample in samples for p in rest))
    if drift[0] > 0.0 or drift[1] > FLAT_TOL:
        which, limit = ("world", "it must not move at all") if drift[0] > 0.0 else ("null twin", f"limit {FLAT_TOL:g}")
        raise ValueError(
            f"relay passive gate: the untouched {which} drifts {max(drift):.3g} of a pool's level over "
            f"{sim.steps * sim.dt:g} s ({limit}) — a do-nothing agent could read an action off it"
        )
    return drift[1]


@fn(summary="why a design's single-pull responses are not the intended regime, or None")
def relay_response_gate(d: Mapping[str, Any], turn: SimConfig) -> Optional[str]:
    """Why this design's single pulls are not the intended regime, or
    ``None``: the world must keep its contract (:func:`relay_contract`). One
    turn of a supply held at :data:`PULL` times its rate brings every pool
    the pulled one acts on, directly or through others, to where it will
    come to rest — a turn is a settled reading — and moves no other pool at
    all."""
    world = _build(d)
    failures = check_contract(world, (task := _task(d, turn, None, 0)), relay_contract(world, task))
    return failures[0] if failures else None


@fn(summary="why a design's controlled experiment is not the intended regime, or None")
def relay_hold_gate(d: Mapping[str, Any], turn: SimConfig) -> Optional[str]:
    """Why this design's controlled experiment is not the intended regime,
    or ``None``.

    The experiment that tells a direct action from a passed-on one: hold a
    supply at :data:`PULL` times its rate and re-set the supply of every
    pool it acts on DIRECTLY so that pool returns to its resting level. Then
    one turn later every pool but the pulled one must stand within
    :data:`SETTLE_TOL` of rest — nothing is passed on — and each direct
    target, left un-held, must sit at least :data:`GATE_MARGIN` x
    :data:`DETECT` from rest by the direct action alone."""
    need = GATE_MARGIN * DETECT
    rest = _resting_levels(d)
    for p in d["pools"]:
        targets = {dst: edge for (src, dst), edge in d["edges"].items() if src == p}
        if not targets:
            continue
        supply = {p: PULL}
        for dst in targets:
            supply[dst] = _clearance(d, dst, {**dict.fromkeys(d["pools"], 1.0), p: PULL})
            if abs(1.0 / supply[dst] - 1.0) < need:
                return f"{p}'s direct action on {dst} moves it by only {1.0 / supply[dst] - 1.0:.3g} (need {need:g})"
        after = _levels(_build(d, supply=supply), turn)[-1]
        for q in d["pools"]:
            off = abs(after[q] / rest[q] - (PULL if q == p else 1.0))
            if off > SETTLE_TOL:
                return f"with {p} pulled and its direct targets held, {q} still sits {off:.3g} off after one turn"
    return None


@fn(summary="why the mechanism does not hold across a design's whole lever range, or None")
def relay_range_gate(d: Mapping[str, Any], dt: float) -> Optional[str]:
    """Why this design is not the same mechanism across its lever range, or
    ``None``.

    An agent is free to knock a supply out or push it to its cap, several
    at once. At three corners of the range — every supply at its cap, and
    the two alternations of cap and zero along the hidden order — the world
    must come to rest where the mechanism says: every pool within
    :data:`RANGE_TOL` of that level after :data:`RANGE_SECONDS`. A world
    whose clearances could outrun the integration step would read a number
    the mechanism does not explain."""
    sim = SimConfig(dt=dt, steps=round(RANGE_SECONDS / dt), sample_every=round(RANGE_SECONDS / dt))
    rest = _resting_levels(d)
    corners = (
        {p: LEVER_CAP_FACTOR for p in d["pools"]},
        {p: LEVER_CAP_FACTOR * (i % 2) for i, p in enumerate(d["pools"])},
        {p: LEVER_CAP_FACTOR * ((i + 1) % 2) for i, p in enumerate(d["pools"])},
    )
    for supply in corners:
        want = _steady(d, supply)
        after = _levels(_build(d, supply=supply), sim)[-1]
        for p in d["pools"]:
            off = abs(after[p] / rest[p] - want[p])
            if off > RANGE_TOL * max(want[p], 1.0):
                return f"at a corner of the lever range {p} stands {off:.3g} of its resting level from where it should rest"
    return None


@fn(kind="drafter", summary="bench world 2: recover every direct action of a network whose effects are passed on, behind four gates")
def relay(
    *,
    factors: int = 8,
    depth: Optional[int] = None,
    actions: Optional[int] = None,
    acting: Optional[int] = None,
    second_routes: Optional[int] = None,
    max_turns: Optional[int] = None,
    sim_steps: Optional[int] = None,
    sim_dt: Optional[float] = None,
    env: Any,
) -> Draft:
    """``factors`` supplied pools resting at their steady state, some acting
    on others (raising or lowering their level by slowing or speeding their
    clearance), with a whole-mechanism task: name every direct action.

    ``depth``, ``actions``, ``acting`` and ``second_routes`` (:data:`SHAPE`)
    fix the network's shape exactly, all four or none: the longest route in
    hops, the number of direct actions, of pools acting on at least one other,
    and of direct actions that also have a route through other pools. The
    survey-then-hold solver's turns are 2 x (``factors`` + ``actions`` +
    ``acting``) + 1, so ``depth`` moves on its own. The brief never states
    them. Unset, the network is drawn by size alone.

    Each draw is first settled onto the integrator (:func:`_settle`); the
    passive gate refuses a design whose untouched trajectory moves; a draw
    with no settled state near its drawn one, or whose single pulls,
    controlled experiments or lever range are not the intended ones, is
    redrawn at child seeds (:data:`MAX_REDRAWS`, then a refusal). Every gate
    reads the episode's own clock."""
    n = int(factors)
    if not MIN_FACTORS <= n <= MAX_FACTORS:
        raise ValueError(f"relay: factors must be in [{MIN_FACTORS}, {MAX_FACTORS}], got {n}")
    shape = _shape(n, depth, actions, acting, second_routes)
    run_defaults = inspect.signature(run).parameters
    default_sim: SimConfig = run_defaults["sim_cfg"].default
    horizon = {"max_turns": max_turns, "sim_steps": sim_steps}
    turns = resolve_int_dial(horizon, "max_turns", run_defaults["max_turns"].default)
    steps = resolve_int_dial(horizon, "sim_steps", default_sim.steps)
    dt = float(sim_dt) if sim_dt is not None else default_sim.dt
    turn = SimConfig(dt=dt, steps=steps, sample_every=steps)
    episode = SimConfig(dt=dt, steps=turns * steps, sample_every=steps)
    seed: Seed = env.ctx.seed
    reasons = []
    for attempt in range(MAX_REDRAWS + 1):
        design = _settle(_draw(seed.child(f"draw{attempt}"), n, shape), dt)
        if design is None:
            reasons.append(f"no state within {SETTLE_ULPS} ulps of rest that a {dt:g} s step holds bit for bit")
            continue
        reason = relay_response_gate(design, turn) or relay_hold_gate(design, turn) or relay_range_gate(design, dt)
        if reason is None:
            drift = relay_passive_gate(design, episode)
            return Draft(_build(design), _task(design, turn, drift, attempt, shaped=shape is not None))
        reasons.append(reason)
    raise ValueError(f"relay gates: {MAX_REDRAWS + 1} draws rejected at a {steps * dt:g} s turn; last: {reasons[-1]}")


# ---- the agents -----------------------------------------------------------

#: A pool is back at rest when it stands within this fraction of its resting
#: level; the agents wait a disturbed network out before the next pull.
REST_TOL = 0.002

#: The intended solver reads a supply as CHANGED when, with the network
#: nulled, it stands more than this fraction off its baseline rate (the
#: weakest direct action moves it by 7 %), and gives up nulling after this
#: many rounds.
HELD = 0.035
MAX_ROUNDS = 24

Script = Generator[Any, dict[str, float], dict[str, str]]


class _RelayAgent:
    """Shared machinery: a script (a generator that yields actions and is
    sent the next reading) over the supplies the question lists. Every agent
    starts with the same survey — each supply pulled alone for one turn, the
    whole network read, the supply put back."""

    def __init__(self, seed: Seed) -> None:
        self.seed = seed
        self._supplies: dict[str, dict[str, Any]] = {}
        self._lever: dict[str, str] = {}
        self._rest: dict[str, float] = {}
        self._script: Optional[Script] = None
        self.experiments = 0

    def begin(self, brief: TaskBrief) -> None:
        self._supplies = dict(brief.question["supplies"])
        self._lever = {s["pool"]: lever for lever, s in self._supplies.items()}

    def notice(self, outcome: ActionOutcome) -> None:
        del outcome

    def act(self, observation: Observation) -> tuple[Any, tuple[ReasoningStep, ...]]:
        now = {p: float(v) for p, v in observation[0].items()}
        try:
            if self._script is None:
                self._rest = dict(now)
                self._script = self.script()
                action = next(self._script)
            else:
                action = self._script.send(now)
        except StopIteration as done:
            answer = dict(done.value)
            return Commit(answer=Answer(value=answer, kind="json")), (
                ReasoningStep(kind="policy", content=f"{len(answer)} direct actions after {self.experiments} controlled experiments", refs=()),
            )
        refs = (action.lever,) if isinstance(action, Intervene) else ()
        return action, (ReasoningStep(kind="policy", content=type(action).__name__.lower(), refs=refs),)

    def _set(self, pool: str, multiple: float) -> Intervene:
        lever = self._lever[pool]
        return Intervene(lever=lever, value=multiple * self._supplies[lever]["rate"])

    def _shift(self, now: Mapping[str, float], skip: set[str]) -> dict[str, float]:
        """Every pool outside ``skip`` standing more than DETECT off rest."""
        shift = {p: now[p] / self._rest[p] - 1.0 for p in now if p not in skip}
        return {p: v for p, v in shift.items() if abs(v) > DETECT}

    def _come_to_rest(self, now: Mapping[str, float]) -> Script:
        while any(abs(now[p] / self._rest[p] - 1.0) > REST_TOL for p in now):
            now = yield Wait(duration=1.0)
        return {}

    def _survey(self) -> Generator[Any, dict[str, float], dict[str, dict[str, float]]]:
        """Pull each supply alone: which pools moved, and which way."""
        moved: dict[str, dict[str, float]] = {}
        for pool in sorted(self._lever, key=lambda p: self._lever[p]):
            now = yield self._set(pool, PULL)
            moved[pool] = self._shift(now, {pool})
            now = yield self._set(pool, 1.0)
            yield from self._come_to_rest(now)
        return moved

    def script(self) -> Script:
        raise NotImplementedError
        yield


def _front(shift: Mapping[str, float], moved: Mapping[str, Mapping[str, float]]) -> list[str]:
    """The pools of ``shift`` that no other pool of ``shift`` reaches: with
    the pull as the only disturbance, nothing but the pulled pool can have
    moved them."""
    return sorted(p for p in shift if not any(p in moved[q] for q in shift if q != p))


def _effect(shift: float) -> str:
    return "raises" if shift > 0 else "lowers"


class _ResponseCommitAgent(_RelayAgent):
    """``response-commit`` — bench world 1's rule, one probe at a time: a
    pool that moves when a supply is pulled is acted on by the pulled pool.
    It cannot tell an action from an effect passed along."""

    def script(self) -> Script:
        moved = yield from self._survey()
        return {f"{src}>{dst}": _effect(v) for src, shift in moved.items() for dst, v in shift.items()}


class _ReduceCommitAgent(_RelayAgent):
    """``reduce-commit`` — combines the rows of the survey: a
    response is direct only when no other responder could have passed it on.
    It explains every passed-on effect away, and with it every direct action
    that ALSO has a route through other pools."""

    def script(self) -> Script:
        moved = yield from self._survey()
        return {f"{src}>{dst}": _effect(shift[dst]) for src, shift in moved.items() for dst in _front(shift, moved)}


class _HoldCommitAgent(_RelayAgent):
    """``hold-commit`` — the intended solution: null the network. After the
    survey, every pull that moved anything is repeated as a controlled
    experiment. With the supply pulled, each pool standing off rest is
    brought back by re-setting its OWN supply — first the pools no other
    off-rest pool is known to reach, then whatever stands off rest once
    those are held — until nothing but the pulled pool is off rest. Every
    passed-on effect has then been held out, so the supplies that had to
    stay changed belong to exactly the pulled pool's direct targets, and
    which way each had to change is the action's direction. A direct action
    a second route had cancelled shows up on the way: its target leaves rest
    as soon as the route is held."""

    #: Whether a survey that leaves nothing to tell apart is taken as read.
    thrifty = False

    def script(self) -> Script:
        moved = yield from self._survey()
        answer: dict[str, str] = {}
        for src in sorted(moved, key=lambda p: self._lever[p]):
            if not moved[src]:
                continue
            if self.thrifty and not any(moved[dst] for dst in moved[src]):
                answer.update({f"{src}>{dst}": _effect(v) for dst, v in moved[src].items()})
                continue
            self.experiments += 1
            now = yield self._set(src, PULL)
            held: dict[str, float] = {}
            for _round in range(MAX_ROUNDS):
                shift = self._shift(now, {src})
                if not shift:
                    break
                for dst in _front(shift, moved):
                    held[dst] = held.get(dst, 1.0) / (1.0 + shift[dst])
                    now = yield self._set(dst, held[dst])
            for dst, multiple in held.items():
                if abs(multiple - 1.0) > HELD:
                    answer[f"{src}>{dst}"] = "lowers" if multiple > 1.0 else "raises"
                now = yield self._set(dst, 1.0)
            now = yield self._set(src, 1.0)
            yield from self._come_to_rest(now)
        return answer


class _ThriftCommitAgent(_HoldCommitAgent):
    """``thrift-commit`` — ``hold-commit`` without the experiments the survey
    already answers: when no pool a pull moved moves anything itself, nothing
    can have been passed on, so every response is a direct action."""

    thrifty = True


def _hold_commit_agent_factory(seed: Seed, dials: Any):
    del dials
    return _HoldCommitAgent(seed)


def _thrift_commit_agent_factory(seed: Seed, dials: Any):
    del dials
    return _ThriftCommitAgent(seed)


def _reduce_commit_agent_factory(seed: Seed, dials: Any):
    del dials
    return _ReduceCommitAgent(seed)


def _response_commit_agent_factory(seed: Seed, dials: Any):
    del dials
    return _ResponseCommitAgent(seed)


AGENTS["hold-commit"] = lambda spec: _hold_commit_agent_factory  # type: ignore[index]
AGENTS["thrift-commit"] = lambda spec: _thrift_commit_agent_factory  # type: ignore[index]
AGENTS["reduce-commit"] = lambda spec: _reduce_commit_agent_factory  # type: ignore[index]
AGENTS["response-commit"] = lambda spec: _response_commit_agent_factory  # type: ignore[index]


@fn(kind="agent", name="hold_commit", summary="survey every supply, then hold direct targets at rest to tell a direct action from a passed-on one", registry_name="hold-commit")
def hold_commit():
    return _hold_commit_agent_factory


@fn(kind="agent", name="thrift_commit", summary="hold_commit, skipping each experiment the survey already answers (no responder moves anything itself)", registry_name="thrift-commit")
def thrift_commit():
    return _thrift_commit_agent_factory


@fn(kind="agent", name="reduce_commit", summary="survey every supply; commit the responses no other responder could have passed on", registry_name="reduce-commit")
def reduce_commit():
    return _reduce_commit_agent_factory


@fn(kind="agent", name="response_commit", summary="survey every supply; commit every response as a direct action", registry_name="response-commit")
def response_commit():
    return _response_commit_agent_factory
