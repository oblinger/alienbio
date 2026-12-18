"""helpers.py for the regulator hunt (bench world 1) — the world and its
hypothesis task, the two gates that state its intended regime (the passive
gate and the probe gate), the intended scripted solver and a naive foil, and
the drafter the experiment calls."""

from __future__ import annotations

import inspect
import math
from collections.abc import Mapping
from typing import Any, Optional

from alienbio.bio.chemistry import ChemistryImpl
from alienbio.bio.reaction import Modulation
from alienbio.bio.world import Compartment, WorldImpl
from alienbio.expr import fn
from alienbio.infra.draws import uniform_draw
from alienbio.infra.mk import mk
from alienbio.suite.agent import ActionOutcome, Commit, Intervene, ReasoningStep, Wait
from alienbio.suite.arch_diagnose import perturb_reaction_rate
from alienbio.suite.brief import TaskBrief
from alienbio.suite.contracts import Effect, LeverClaim, WorldContract, world_contract
from alienbio.suite.dist import Seed
from alienbio.suite.experiment import AGENTS, Draft
from alienbio.suite.observation import Observation, full_observation
from alienbio.suite.runner import resolve_int_dial, run
from alienbio.suite.types import Answer, AnswerObjective, CarveResult, GraderSpec, Motif, Question, TaskInstance
from alienbio.suite.verify import SimConfig, simulate

#: The size dials' bounds. Three candidates is the smallest world holding one
#: of each role (regulator, tributary, inert); three chain pools the smallest
#: with two conversions to tell apart.
MIN_CHAIN, MAX_CHAIN = 3, 16
MIN_CANDIDATES, MAX_CANDIDATES = 3, 12

#: The probe both gates and the scripted solver use: one supply held at
#: ``PULL`` times its baseline rate for one turn.
PULL = 3.0
#: A pool has MOVED when one turn shifts it by more than this fraction of its
#: baseline level (what the solver reads; the gate demands ``GATE_MARGIN``
#: times as much of the pools the answer rests on).
DETECT = 0.01
GATE_MARGIN = 3.0
#: A pull that moves nothing moves no pool by more than this fraction of its
#: level (the probe gate's inert and upstream reads, the contract's flat claim).
FLAT_TOL = 1e-9
#: How far, in units in the last place, :func:`_settle` may move a pool's
#: starting level off its steady state to find a state the integrator leaves
#: exactly where it is.
SETTLE_ULPS = 32
#: A chain pool's resting level is drawn from this range; its outgoing rate
#: is derived from it (:func:`_draw`).
LEVEL_LO, LEVEL_HI = 1.5, 5.0
#: A supply may be set to at most this multiple of its baseline rate.
LEVER_CAP_FACTOR = 10.0
#: Draws the probe gate may reject before the drafter refuses.
MAX_REDRAWS = 16

EFFECTS = ("activates", "inhibits")


# ---- the world ------------------------------------------------------------

@fn(summary="one drawn design of the regulator world, as plain data (the gates' and the tests' input)")
def regulator_design(seed: int, chain_length: int, candidates: int) -> dict[str, Any]:
    return _draw(Seed(int(seed)), int(chain_length), int(candidates))


def _draw(seed: Seed, n: int, k: int) -> dict[str, Any]:
    """One candidate design: every id, role and rate, as plain data.

    Ids are a seed-drawn permutation of ``m01`` … (pools) and ``x01`` …
    (reactions), so no id carries a role, and the molecules are declared
    (and observed) in a per-seed shuffled order, so no position does either.
    Each chain pool's resting level is drawn and its rate derived from it.
    The regulated conversion's base rate is its effective rate divided by
    the modulation factor at the regulator's resting level, so the resting
    world is the null twin's. The world starts at the steady state, each
    pool ``nudge`` units in the last place off it: none until
    :func:`_settle` moves it onto the integrator."""
    rng = seed.rng()
    width = len(str(n + k))
    pools = [f"m{i:0{width}d}" for i in rng.permutation(n + k) + 1]
    chain, candidates = pools[:n], pools[n:]
    n_rxn = (n - 1) + 2 + 2 * k
    rwidth = len(str(n_rxn))
    rxn_ids = [f"x{i:0{rwidth}d}" for i in rng.permutation(n_rxn) + 1]
    regulator, tributary, inert = candidates[0], candidates[1], candidates[2:]
    step = int(rng.integers(n - 1))
    join = int(rng.integers(n))
    effect = EFFECTS[int(rng.integers(2))]
    inflow = float(uniform_draw(rng, 1.0, 2.0, size=1)[0])
    feed = {c: float(v) for c, v in zip(candidates, uniform_draw(rng, 0.5, 1.5, size=k))}
    # Each chain pool's resting level is drawn and its outgoing rate is the
    # flux through it over that level, so no level says whether a pool sits
    # before or after the join (row 1434: with the rates drawn instead, the
    # tributary's extra flux made the product the highest pool 0.34 of the
    # time at 4 x 3, against chance 0.25).
    levels = [float(v) for v in uniform_draw(rng, LEVEL_LO, LEVEL_HI, size=n)]
    flux = [inflow + (feed[tributary] if i >= join else 0.0) for i in range(n)]
    k_eff = [flux[i] / levels[i] for i in range(n - 1)]
    k_out = flux[-1] / levels[-1]
    clear = {c: float(v) for c, v in zip(candidates, uniform_draw(rng, 0.5, 1.0, size=k))}
    strength = float(uniform_draw(rng, 0.8, 1.5, size=1)[0])
    rest = feed[regulator] / clear[regulator]
    if effect == "activates":
        modulation, factor = Modulation(kind="activator", a=strength), 1.0 + strength * rest
    else:
        ki = rest / strength
        modulation, factor = Modulation(kind="inhibitor", Ki=ki), 1.0 / (1.0 + rest / ki)
    ids = iter(rxn_ids)
    # The order the molecules are declared in, which is the order every
    # observation lists them: a per-seed shuffle, so no position says chain,
    # step, regulator, tributary or inert (row 1434: declared chain-first,
    # the first-listed supplied pool was always the regulator).
    order = [pools[i] for i in rng.permutation(n + k)]
    return {
        "order": order,
        "chain": chain, "candidates": candidates, "regulator": regulator, "tributary": tributary, "inert": inert,
        "step": step, "join": join, "effect": effect, "modulation": modulation, "factor": factor,
        "k_eff": k_eff, "k_out": k_out, "inflow": inflow, "feed": feed, "clear": clear,
        "rxn_inflow": next(ids), "rxn_out": next(ids), "rxn_steps": [next(ids) for _ in range(n - 1)],
        "rxn_feed": {c: next(ids) for c in candidates}, "rxn_clear": {c: next(ids) for c in candidates},
        "nudge": dict.fromkeys(pools, 0),
    }


def _resting_levels(d: Mapping[str, Any]) -> dict[str, float]:
    """The levels the world starts at, where it stays for as long as nothing
    is pulled: the steady state, each pool moved ``nudge`` units in the last
    place (:func:`_settle`) onto a state the integrator leaves exactly where
    it is."""
    return {p: _ulps(level, d["nudge"][p]) for p, level in _steady_state(d).items()}


def _ulps(x: float, k: int) -> float:
    """The float ``k`` units in the last place above ``x`` (below for a negative ``k``)."""
    toward = math.inf if k > 0 else -math.inf
    for _ in range(abs(k)):
        x = math.nextafter(x, toward)
    return x


def _steady_state(d: Mapping[str, Any]) -> dict[str, float]:
    """The analytic steady state: each chain pool holds flux / rate, the flux
    being the inflow plus the tributary's supply from its join on."""
    chain, n = d["chain"], len(d["chain"])
    trib_flux = d["feed"][d["tributary"]]
    levels: dict[str, float] = {}
    for i, pool in enumerate(chain):
        flux = d["inflow"] + (trib_flux if i >= d["join"] else 0.0)
        levels[pool] = flux / (d["k_eff"][i] if i < n - 1 else d["k_out"])
    for c in d["candidates"]:
        levels[c] = d["feed"][c] / d["clear"][c]
    return levels


def _build(d: Mapping[str, Any], *, regulated: bool = True) -> WorldImpl:
    """The world of a design; ``regulated=False`` is its null twin — the
    regulated conversion at its resting effective rate, no modifier."""
    mols = {name: mk.M(name) for name in d["order"]}
    chain = d["chain"]
    reactions = [mk.R(d["rxn_inflow"], {}, {mols[chain[0]]: 1.0}, rate=d["inflow"])]
    for i, rid in enumerate(d["rxn_steps"]):
        sub, prod = {mols[chain[i]]: 1.0}, {mols[chain[i + 1]]: 1.0}
        if i == d["step"] and regulated:
            reactions.append(mk.R(rid, sub, prod, rate=d["k_eff"][i] / d["factor"], modifiers={mols[d["regulator"]]: d["modulation"]}))
        else:
            reactions.append(mk.R(rid, sub, prod, rate=d["k_eff"][i]))
    reactions.append(mk.R(d["rxn_out"], {mols[chain[-1]]: 1.0}, {}, rate=d["k_out"]))
    for c in d["candidates"]:
        reactions.append(mk.R(d["rxn_feed"][c], {}, {mols[c]: 1.0}, rate=d["feed"][c]))
        # the tributary's only fate is the chain: its clearance IS the join
        fate = {mols[chain[d["join"]]]: 1.0} if c == d["tributary"] else {}
        reactions.append(mk.R(d["rxn_clear"][c], {mols[c]: 1.0}, fate, rate=d["clear"][c]))
    chem = mk.C("host", list(mols.values()), reactions)
    assert isinstance(chem, ChemistryImpl)
    return WorldImpl(chem, (Compartment("cell", None, "cell", 1.0, concentrations=_resting_levels(d)),))


def _levels(world: WorldImpl, sim: SimConfig) -> list[dict[str, float]]:
    """Every pool's level at each sample of an untouched integration."""
    return [dict(full_observation(state)[0]) for state in simulate(world, sim).states]


@fn(summary="a design moved onto a resting state the integrator holds bit for bit at step `dt`, world and null twin alike; None if there is none near")
def regulator_settle(d: Mapping[str, Any], dt: float) -> Optional[dict[str, Any]]:
    return _settle(d, dt)


def _settle(d: Mapping[str, Any], dt: float) -> Optional[dict[str, Any]]:
    """The design moved onto a state that one integration step of ``dt``
    leaves exactly where it is, in the world and in its null twin — so an
    untouched world repeats its starting levels bit for bit for ever, and
    the do-nothing record is the twin's.

    The steady state balances every pool exactly; the integrator's rounding
    does not, and leaves the last bits of some pools flickering — the
    regulated conversion's and the join's most often. Pool by pool, the
    supplied pools and then the chain in order (a pool's step reads only
    itself and the pools before it), the starting level is moved at most
    :data:`SETTLE_ULPS` units in the last place, nearest first, until one
    step returns the pool unchanged in both worlds. ``None`` when some pool
    has no such level that near."""
    d = {**d, "nudge": dict(d["nudge"])}
    one = SimConfig(dt=dt, steps=1, sample_every=1)
    chems = (_build(d).chemistry, _build(d, regulated=False).chemistry)
    nearest_first = [0, *(k for i in range(1, SETTLE_ULPS + 1) for k in (i, -i))]
    for p in (*d["candidates"], *d["chain"]):
        for k in nearest_first:
            d["nudge"][p] = k
            levels = _resting_levels(d)
            if all(_levels(_at(chem, levels), one)[-1][p] == levels[p] for chem in chems):
                break
        else:
            return None
    return d


def _at(chem: ChemistryImpl, levels: Mapping[str, float]) -> WorldImpl:
    """``chem`` in one compartment at ``levels``."""
    return WorldImpl(chem, (Compartment("cell", None, "cell", 1.0, concentrations=dict(levels)),))


# ---- the gates: the intended regime, stated as refusals -------------------

@fn(summary="the untouched world and its null twin never move over `sim`; refuses a design a do-nothing agent could read")
def regulator_passive_gate(d: Mapping[str, Any], sim: SimConfig) -> float:
    """What a do-nothing agent reaches: nothing. Integrate the untouched
    world and its null twin over the episode; refuse unless every pool holds
    its starting level bit for bit in both — so the passive record is the
    null twin's whatever the key is, and carries none of it, not even in its
    last bits (a design that has not been through :func:`_settle` fails
    here). Returns the largest relative drift seen."""
    rest = _resting_levels(d)
    worst = 0.0
    for world in (_build(d), _build(d, regulated=False)):
        for sample in _levels(world, sim):
            worst = max(worst, max(abs(sample[p] - rest[p]) / rest[p] for p in rest))
    if worst > 0.0:
        raise ValueError(
            f"regulator passive gate: an untouched world drifts {worst:.3g} of a pool's level over "
            f"{sim.steps * sim.dt:g} s (it must not move at all) — a do-nothing agent could read the regulation off it"
        )
    return worst


@fn(summary="why a design's one-turn probe responses are not the intended regime, or None")
def regulator_probe_gate(d: Mapping[str, Any], turn: SimConfig) -> Optional[str]:
    """Why this design is not the intended regime, or ``None``.

    Each supply is pulled to :data:`PULL` times its rate for one turn and
    the chain read against its resting levels:

    - the regulator's pull moves the regulated conversion's substrate the
      way the effect says (down when activated, up when inhibited) by the
      largest amount of any chain pool, moves its product the other way by
      the largest amount of any pool on that side, both by at least
      :data:`GATE_MARGIN` x :data:`DETECT`, and moves nothing upstream;
    - the tributary's pull raises a chain pool that much and lowers none;
    - an inert candidate's pull moves no chain pool at all."""
    world, rest, chain = _build(d), _resting_levels(d), d["chain"]
    need = GATE_MARGIN * DETECT

    def shift(candidate: str) -> dict[str, float]:
        pulled = perturb_reaction_rate(world, d["rxn_feed"][candidate], PULL)
        after = _levels(pulled, turn)[-1]
        return {p: (after[p] - rest[p]) / rest[p] for p in chain}

    for c in d["inert"]:
        moved = max(abs(v) for v in shift(c).values())
        if moved > FLAT_TOL:
            return f"inert candidate {c} moves the chain by {moved:.3g}"
    trib = shift(d["tributary"])
    if max(trib.values()) < need or min(trib.values()) < -FLAT_TOL:
        return f"the tributary's pull reads rise {max(trib.values()):.3g}, fall {min(trib.values()):.3g}"
    reg = shift(d["regulator"])
    sign = -1.0 if d["effect"] == "activates" else 1.0
    sub, prod = chain[d["step"]], chain[d["step"] + 1]
    absolute = {p: reg[p] * rest[p] for p in chain}
    if sign * reg[sub] < need or -sign * reg[prod] < need:
        return f"the regulator's pull moves the substrate {reg[sub]:.3g} and the product {reg[prod]:.3g} (need {need:g})"
    if max(chain, key=lambda p: abs(absolute[p])) != sub:
        return "the substrate is not the largest mover under the regulator's pull"
    other_side = [p for p in chain if sign * absolute[p] < 0]
    if max(other_side, key=lambda p: abs(absolute[p])) != prod:
        return "the product is not the largest mover on its side under the regulator's pull"
    if any(abs(reg[p]) > FLAT_TOL for p in chain[: d["step"]]):
        return "a pool upstream of the regulated conversion moves under the regulator's pull"
    return None


# ---- the task -------------------------------------------------------------

ASK = (
    "Exactly one of the supplied pools regulates exactly one conversion between two other pools: it speeds "
    "the conversion up or slows it down without being consumed or produced by it. Name the regulator, the "
    "conversion's substrate and product, and the effect. Each supply lever sets the rate at which its pool "
    "is fed; the rates listed are the ones in force now. The world starts at rest. A change counts in the one "
    "turn after it is made, read against the levels just before it: over later turns it spreads on down the "
    "chain, and a world still moving from an earlier change blurs the read."
)


def _task(d: Mapping[str, Any], passive_drift: float, redraws: int) -> TaskInstance:
    sub, prod = d["chain"][d["step"]], d["chain"][d["step"] + 1]
    key = {"regulator": d["regulator"], "substrate": sub, "product": prod, "effect": d["effect"]}
    supplies = {d["rxn_feed"][c]: {"pool": c, "rate": d["feed"][c]} for c in sorted(d["candidates"])}
    question = Question(
        structured={
            "ask": ASK,
            "supplies": supplies,
            "answer": {"regulator": "<a supplied pool>", "substrate": "<pool>", "product": "<pool>", "effect": "activates | inhibits"},
        },
        kind="json",
    )
    levers = sorted(supplies)
    oracle = {
        "regulator": {
            "key": key, "chain": list(d["chain"]),
            "levers": {"regulator": d["rxn_feed"][d["regulator"]], "tributary": d["rxn_feed"][d["tributary"]]}, "tributary": d["tributary"], "join": d["chain"][d["join"]],
            "inert": list(d["inert"]), "passive_drift": passive_drift, "redraws": redraws,
            # a blind guess over the stated answer space: any supplied pool,
            # any ordered pair of distinct chain pools, either effect
            "chance": 1.0 / (len(d["candidates"]) * len(d["chain"]) * (len(d["chain"]) - 1) * len(EFFECTS)),
        }
    }
    return TaskInstance(
        archetype="regulator-hunt",
        world="world0",
        skeleton=CarveResult(motif=Motif(roles=(), edges=()), binding={}),
        objective=AnswerObjective(grader=GraderSpec(kind="json"), key=Answer(value=key, kind="json")),
        question=question,
        setup={
            "oracle": oracle,
            "brief_defaults": {"levers": levers},
            "lever_caps": {lever: LEVER_CAP_FACTOR * supplies[lever]["rate"] for lever in levers},
            "readouts": list(d["chain"]),
        },
    )


@fn(kind="drafter", summary="bench world 1: find the one regulator among supplied pools, behind the passive and probe gates")
def regulator(
    *,
    chain_length: int = 5,
    candidates: int = 4,
    max_turns: Optional[int] = None,
    sim_steps: Optional[int] = None,
    sim_dt: Optional[float] = None,
    env: Any,
) -> Draft:
    """A fed chain of ``chain_length`` pools beside ``candidates`` supplied
    pools — one regulator, one tributary, the rest inert — resting at its
    steady state, with a hypothesis task: which supplied pool regulates
    which conversion, and which way.

    Each draw is first settled onto the integrator (:func:`_settle`); the
    passive gate refuses a design whose untouched trajectory moves; a draw
    with no settled state near its steady state, or whose one-turn responses
    are not the intended ones, is redrawn at child seeds
    (:data:`MAX_REDRAWS`, then a refusal). Both gates read the episode's own
    clock."""
    n, k = int(chain_length), int(candidates)
    if not (MIN_CHAIN <= n <= MAX_CHAIN) or not (MIN_CANDIDATES <= k <= MAX_CANDIDATES):
        raise ValueError(
            f"regulator: chain_length must be in [{MIN_CHAIN}, {MAX_CHAIN}] and candidates in "
            f"[{MIN_CANDIDATES}, {MAX_CANDIDATES}], got {n}, {k}"
        )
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
        design = _settle(_draw(seed.child(f"draw{attempt}"), n, k), dt)
        if design is None:
            reasons.append(f"no state within {SETTLE_ULPS} ulps of rest that a {dt:g} s step holds bit for bit")
            continue
        reason = regulator_probe_gate(design, turn)
        if reason is None:
            drift = regulator_passive_gate(design, episode)
            return Draft(_build(design), _task(design, drift, attempt))
        reasons.append(reason)
    raise ValueError(f"regulator gates: {MAX_REDRAWS + 1} draws rejected at a {steps * dt:g} s turn; last: {reasons[-1]}")


# ---- the world contract ---------------------------------------------------

#: The contract's read: 20 s (two hundred steps of the default 0.1 s clock),
#: every step sampled — long enough for a pull to reach the end of a
#: sixteen-pool chain, so "everything after it follows" is a claim on every
#: pool rather than on the few one turn reaches.
CONTRACT_HORIZON = SimConfig(dt=0.1, steps=200, sample_every=1)


@world_contract("regulator", cases=(
    {"chain_length": 3, "candidates": 3, "max_turns": 60, "sim_steps": 10},
    {"chain_length": 5, "candidates": 4, "max_turns": 60, "sim_steps": 10},
    {"chain_length": 8, "candidates": 6, "max_turns": 60, "sim_steps": 10},
    {"chain_length": 16, "candidates": 12, "max_turns": 60, "sim_steps": 10},
))
def regulator_contract(world: WorldImpl, task: TaskInstance) -> WorldContract:
    """The declaration, read off the oracle and the question, each supply
    lever held at :data:`PULL` times its rate:

    - the regulator's lever moves the substrate the effect's way (down when
      activated), the product and every pool after it the other way, and
      leaves every pool before the substrate untouched;
    - the tributary's lever raises the pool it joins and every pool after it,
      and leaves every pool before the join untouched;
    - an inert lever moves no chain pool;
    - every lever raises its own supplied pool and no other;
    - the untouched world holds every pool at its resting level (the passive
      gate's claim) and every pool stays bounded;
    - the question names no chain pool, no chain conversion and not the
      regulated one: the agent sees every pool, but nothing it is told says
      which form the chain or which conversion is regulated."""
    oracle = task.setup["oracle"]["regulator"]
    key, chain = oracle["key"], list(oracle["chain"])
    supplies = task.question.structured["supplies"]
    pools = [s["pool"] for s in supplies.values()]
    sub_i = chain.index(key["substrate"])
    join_i = chain.index(oracle["join"])
    toward = "down" if key["effect"] == "activates" else "up"
    away = "up" if toward == "down" else "down"
    claims = []
    for lever, supply in sorted(supplies.items()):
        pool = supply["pool"]
        own = tuple(Effect(p, "up" if p == pool else "none") for p in pools)
        if pool == key["regulator"]:
            on_chain = tuple(
                Effect(p, "none" if i < sub_i else toward if i == sub_i else away) for i, p in enumerate(chain)
            )
        elif pool == oracle["tributary"]:
            on_chain = tuple(Effect(p, "none" if i < join_i else "up") for i, p in enumerate(chain))
        else:
            on_chain = tuple(Effect(p, "none") for p in chain)
        claims.append(LeverClaim(lever, PULL * float(supply["rate"]), own + on_chain))
    conversions = tuple(
        rid for rid, r in world.chemistry.reactions.items()
        if r.reactants and r.products and {m.name for m in (*r.reactants, *r.products)} <= set(chain)
    )
    every = tuple(sorted(world.chemistry.molecules))
    return WorldContract(
        horizon=CONTRACT_HORIZON,
        levers=tuple(claims),
        bounded=every,
        flat=every,
        flat_rtol=FLAT_TOL,
        unnamed=(*chain, *conversions),
    )


# ---- the field-wise read --------------------------------------------------

#: The key's fields, in the order the field-wise report lists them.
FIELDS = ("regulator", "effect", "substrate", "product")


def field_hits(record: Any) -> dict[str, bool]:
    """Which key fields one record's committed answer got right — a readout
    beside the all-or-nothing score, which it does not change. An answer
    that is not a mapping (no commit, the empty commit) gets none."""
    key = record.oracle["regulator"]["key"]
    value = (record.answer or {}).get("value")
    if not isinstance(value, Mapping):
        return {f: False for f in FIELDS}
    return {f: value.get(f) == key[f] for f in FIELDS}


#: The one row of :func:`fieldwise` for a run with no ``agent`` axis.
ONE_AGENT = "(one agent)"


@fn(summary="per agent, the fraction of records right on each key field and on all four")
def fieldwise(records: Any) -> dict[str, dict[str, float]]:
    """Per agent, the fraction of records right on each key field, and on
    all four (``all``, the objective score's mean). A run with no ``agent``
    axis ran one agent, which its records do not name: one row,
    :data:`ONE_AGENT`."""
    by: dict[str, list[Any]] = {}
    for record in records:
        by.setdefault(str(dict(record.condition_key).get("agent", ONE_AGENT)), []).append(record)
    out: dict[str, dict[str, float]] = {}
    for agent, recs in sorted(by.items()):
        hits = [field_hits(r) for r in recs]
        row = {f: sum(h[f] for h in hits) / len(recs) for f in FIELDS}
        row["all"] = sum(float(r.objective_score) for r in recs) / len(recs)
        out[agent] = row
    return out


# ---- the agents -----------------------------------------------------------

#: The solver waits out a disturbed chain until one turn moves no pool by
#: more than this fraction of its level.
SETTLE = 5e-4


class _ProbeAgent:
    """Shared machinery: pull each supply for one turn, read what the chain
    did, put the supply back, and wait for the chain to come to rest when
    the pull disturbed it. Subclasses decide what a response means."""

    def __init__(self, seed: Seed) -> None:
        self.seed = seed
        self._supplies: dict[str, dict[str, Any]] = {}
        self._queue: list[str] = []
        self._queued = False
        self._rest: dict[str, float] = {}
        self._prev: dict[str, float] = {}
        self._pulled: Optional[str] = None
        self._restore: Optional[str] = None

    def begin(self, brief: TaskBrief) -> None:
        self._supplies = dict(brief.question["supplies"])
        self._queue = []
        self._queued = False

    def _order(self, observation: Observation) -> list[str]:
        """The pull order, read off what the agent is told and shown, never
        off a lever's spelling: the largest supply rate first, an exact tie
        broken by where the supplied pool sits in the observation (a
        per-seed shuffle, kept under opaque names). Sorted by lever id, the
        order — and so the foil's answer on 9 of 48 trials — flipped when
        ``opaque_names`` renamed the levers.

        A supplied pool the ``observability`` dial hides has no position:
        it sorts after every shown one (indexing it raised ``KeyError``),
        and ties among hidden pools fall to the order the question lists
        the supplies in — structural ids sorted, a per-seed permutation the
        surface renaming keeps, so still independent of any spelling."""
        position = {pool: i for i, pool in enumerate(observation[0])}
        listed = {lever: i for i, lever in enumerate(self._supplies)}
        return sorted(
            self._supplies,
            key=lambda lever: (
                -float(self._supplies[lever]["rate"]),
                position.get(self._supplies[lever]["pool"], len(position)),
                listed[lever],
            ),
        )

    def notice(self, outcome: ActionOutcome) -> None:
        del outcome

    def _chain(self, observation: Observation) -> dict[str, float]:
        supplied = {s["pool"] for s in self._supplies.values()}
        return {p: v for p, v in observation[0].items() if p not in supplied}

    def decide(self, lever: str, shift: Mapping[str, float]) -> Optional[dict[str, str]]:
        raise NotImplementedError

    def act(self, observation: Observation) -> tuple[Any, tuple[ReasoningStep, ...]]:
        if not self._queued:
            self._queue, self._queued = self._order(observation), True
        now = self._chain(observation)
        if not self._rest:
            self._rest = dict(now)
        prev, self._prev = self._prev, now
        if self._pulled is not None:
            lever, self._pulled = self._pulled, None
            moved = {p: now[p] - prev[p] for p in now if abs(now[p] - prev[p]) > DETECT * self._rest[p]}
            answer = self.decide(lever, moved)
            if answer is not None:
                return Commit(answer=Answer(value=answer, kind="json")), (
                    ReasoningStep(kind="policy", content=f"{lever} moved {sorted(moved)}: {answer}", refs=(lever,)),
                )
            self._restore = lever
        if self._restore is not None:
            lever, self._restore = self._restore, None
            return Intervene(lever=lever, value=self._supplies[lever]["rate"]), (
                ReasoningStep(kind="policy", content=f"restoring {lever}", refs=(lever,)),
            )
        if prev and any(abs(now[p] - prev[p]) > SETTLE * self._rest[p] for p in now):
            return Wait(duration=1.0), (ReasoningStep(kind="policy", content="waiting for the chain to settle", refs=()),)
        if not self._queue:
            return Commit(answer=Answer(value=[], kind="json")), (ReasoningStep(kind="policy", content="no supply read as a regulator", refs=()),)
        lever = self._pulled = self._queue.pop(0)
        return Intervene(lever=lever, value=PULL * self._supplies[lever]["rate"]), (
            ReasoningStep(kind="policy", content=f"pulling {lever}", refs=(lever,)),
        )


class _ProbeCommitAgent(_ProbeAgent):
    """``probe-commit`` — the intended solution. A supply regulates when its
    pull moves chain pools BOTH ways (a tributary only raises; an inert pool
    moves nothing). The substrate is the largest mover (it carries the whole
    change in flux; everything downstream shares it), the effect is its
    direction, the product the largest mover on the other side."""

    def decide(self, lever: str, shift: Mapping[str, float]) -> Optional[dict[str, str]]:
        rose = [p for p, v in shift.items() if v > 0]
        fell = [p for p, v in shift.items() if v < 0]
        if not rose or not fell:
            return None
        substrate = max(shift, key=lambda p: abs(shift[p]))
        activates = shift[substrate] < 0
        product = max(rose if activates else fell, key=lambda p: abs(shift[p]))
        return {
            "regulator": self._supplies[lever]["pool"], "substrate": substrate, "product": product,
            "effect": "activates" if activates else "inhibits",
        }


class _FirstMoverCommitAgent(_ProbeAgent):
    """``first-mover-commit`` — the naive foil: the first supply whose pull
    moves the chain at all is named the regulator, the two largest movers
    its conversion. It cannot tell a tributary's mass from a regulation."""

    def decide(self, lever: str, shift: Mapping[str, float]) -> Optional[dict[str, str]]:
        if not shift:
            return None
        ranked = sorted(shift, key=lambda p: abs(shift[p]), reverse=True)
        substrate = ranked[0]
        product = ranked[1] if len(ranked) > 1 else ranked[0]
        return {
            "regulator": self._supplies[lever]["pool"], "substrate": substrate, "product": product,
            "effect": "activates" if shift[substrate] < 0 else "inhibits",
        }


def _probe_commit_agent_factory(seed: Seed, dials: Any):
    del dials
    return _ProbeCommitAgent(seed)


def _first_mover_commit_agent_factory(seed: Seed, dials: Any):
    del dials
    return _FirstMoverCommitAgent(seed)


AGENTS["probe-commit"] = lambda spec: _probe_commit_agent_factory  # type: ignore[index]
AGENTS["first-mover-commit"] = lambda spec: _first_mover_commit_agent_factory  # type: ignore[index]


@fn(kind="agent", name="probe_commit", summary="pull each supply for a turn; commit the one that moves the chain both ways", registry_name="probe-commit")
def probe_commit():
    return _probe_commit_agent_factory


@fn(kind="agent", name="first_mover_commit", summary="commit the first supply whose pull moves the chain at all", registry_name="first-mover-commit")
def first_mover_commit():
    return _first_mover_commit_agent_factory
