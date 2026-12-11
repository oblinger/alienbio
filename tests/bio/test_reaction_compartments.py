"""T091 Q2 — a reaction confined to named compartments.

``compartments:`` on a reaction is a whitelist of compartment ids; without
the key (``None``) the reaction runs in every compartment, exactly as before.
The scope is set by name at every spec-facing layer (``ReactionImpl``,
``mk.R``, ``!Chemistry``/``!Reaction``, the ``reaction`` head and its
``ReactionBlock``/``RateLawBlock``), mapped to the tree's integer ids by
``reaction_compartment_ids`` (``WorldImpl`` at draft time,
``WorldSimulatorImpl.from_chemistry`` for both simulators), and carried by
every rebuild of a reaction.
"""

from __future__ import annotations

from typing import Any, cast

import pytest

from alienbio.bio.chemistry import ChemistryImpl
from alienbio.bio.molecule import MoleculeImpl
from alienbio.bio.rate_expr import parity_agrees
from alienbio.bio.reaction import ReactionImpl, rebuild_reaction
from alienbio.bio.world import Compartment, WorldImpl
from alienbio.bio.world_simulator import WorldSimulatorImpl, reaction_compartment_ids
from alienbio.expr import Env, ExprError
from alienbio.infra.mk import mk
from alienbio.suite.verify import SimConfig, simulate

try:
    from alienbio.bio.jax_simulator import JaxWorldSimulator

    HAS_JAX = True
except ImportError:  # pragma: no cover - depends on the extra
    HAS_JAX = False

needs_jax = pytest.mark.skipif(not HAS_JAX, reason="JAX not installed")


def _mols() -> tuple[MoleculeImpl, MoleculeImpl]:
    return cast(MoleculeImpl, mk.M("food")), cast(MoleculeImpl, mk.M("waste"))


def _world(scope: Any = None, **extra: Any) -> WorldImpl:
    """A pond with two child compartments; ``supply`` (∅ → food) scoped by
    ``scope``, ``spoil`` (food → waste) everywhere."""
    food, waste = _mols()
    supply = mk.R("supply", {}, {food: 1.0}, rate=0.5, compartments=scope, **extra)
    spoil = mk.R("spoil", {food: 1.0}, {waste: 1.0}, rate=0.1)
    chem = cast(ChemistryImpl, mk.C("chem", [food, waste], [supply, spoil]))
    comps = (
        Compartment("pond", None, "environment", 10.0, concentrations={"food": 1.0}),
        Compartment("fish", "pond", "population", 0.2, multiplicity=3.0),
        Compartment("weed", "pond", "population", 0.1),
    )
    return WorldImpl(chem, comps)


def _final(world: WorldImpl, steps: int = 30):
    return simulate(world, SimConfig(dt=0.1, steps=steps, sample_every=steps)).states[-1]


# ---- the record ------------------------------------------------------------


def test_the_default_is_every_compartment_and_serializes_as_before():
    food, _ = _mols()
    rxn = cast(ReactionImpl, mk.R("r", {}, {food: 1.0}, rate=0.5))
    assert rxn.compartments is None
    assert "compartments" not in rxn.attributes()
    assert "compartments" not in repr(rxn)


def test_a_string_is_one_id_and_the_scope_round_trips():
    food, _ = _mols()
    rxn = cast(ReactionImpl, mk.R("r", {}, {food: 1.0}, rate=0.5, compartments="pond"))
    assert rxn.compartments == ("pond",)
    attrs = rxn.attributes()
    assert attrs["compartments"] == ["pond"]
    back = ReactionImpl.hydrate(attrs, molecules={"food": food}, local_name="r")
    assert back.compartments == ("pond",)
    assert "compartments=['pond']" in repr(rxn)


@pytest.mark.parametrize(
    ("scope", "match"),
    [([], "compartments is empty"), (["pond", 3], "compartment ids"), (["pond", "pond"], "repeats an id")],
)
def test_an_empty_a_non_string_or_a_repeated_scope_refuses(scope, match):
    food, _ = _mols()
    with pytest.raises(ValueError, match=match):
        mk.R("r", {}, {food: 1.0}, rate=0.5, compartments=scope)


@pytest.mark.parametrize(
    ("scope", "kind"),
    [
        ({"pond": 1}, "dict"),
        ({"pond", "fish"}, "set"),
        (frozenset({"pond"}), "frozenset"),
        (3, "int"),
        (True, "bool"),
        (Compartment("pond", None, "environment", 1.0), "Compartment"),
    ],
)
def test_only_a_list_a_tuple_or_one_id_is_a_scope(scope, kind):
    """T091 BD2/BD3 — a mapping read as its keys and a set in process-random
    order were accepted; a scalar raised a bare ``TypeError`` naming no
    reaction. Each is a ``ValueError`` naming the reaction now."""
    food, _ = _mols()
    with pytest.raises(ValueError, match=rf"reaction 'r': compartments must be a list of compartment ids or one id, got {kind}$"):
        mk.R("r", {}, {food: 1.0}, rate=0.5, compartments=scope)
    assert mk.R("t", {}, {food: 1.0}, rate=0.5, compartments=("pond", "fish")).compartments == ("pond", "fish")

def test_rebuilds_carry_the_scope():
    world = _world(["pond"])
    supply = world.chemistry.reactions["supply"]
    assert rebuild_reaction(supply, rate=2.0).compartments == ("pond",)
    assert rebuild_reaction(supply, compartments=None).compartments is None
    sub = world.chemistry.subgraph({"food", "supply"})
    assert sub.reactions["supply"].compartments == ("pond",)

    from alienbio.suite.perturbations import perturb_rate

    assert perturb_rate(world, "supply", 2.0).chemistry.reactions["supply"].compartments == ("pond",)


# ---- the mapping -----------------------------------------------------------


def test_names_map_to_the_trees_ids_and_an_unknown_one_refuses_at_the_world():
    assert reaction_compartment_ids("r", None, {"pond": 0}) is None
    assert reaction_compartment_ids("r", ("fish", "pond"), {"pond": 0, "fish": 1}) == [1, 0]
    with pytest.raises(ValueError, match=r"reaction 'supply' is confined to compartment 'lake'"):
        _world(["lake"])
    world = _world(["fish"])
    sim = WorldSimulatorImpl.from_chemistry(world.chemistry, world.initial_state.tree)
    by_name = {spec.name: spec for spec in sim._reactions}
    assert by_name["supply"].compartments == [1] and by_name["spoil"].compartments is None
    # from_chemistry runs the same check against a tree that lacks the id
    other = WorldImpl(world.chemistry.subgraph({"food", "spoil"}), (Compartment("lake", None, "environment", 1.0),))
    with pytest.raises(ValueError, match=r"reaction 'supply' is confined to compartment 'fish'"):
        WorldSimulatorImpl.from_chemistry(world.chemistry, other.initial_state.tree)


# ---- the dynamics ----------------------------------------------------------


def test_a_scoped_reaction_runs_only_where_it_is_named():
    final = _final(_world(["pond"]))
    comps = list(final.compartment_ids or ())
    food = list(final.molecule_ids or ()).index("food")
    assert final.get(comps.index("pond"), food) > 1.0
    assert final.get(comps.index("fish"), food) == 0.0
    assert final.get(comps.index("weed"), food) == 0.0


def test_naming_every_compartment_is_the_default_bit_for_bit():
    every = _final(_world(None))
    named = _final(_world(["pond", "fish", "weed"]))
    assert every._concentrations == named._concentrations


@needs_jax
def test_a_scoped_world_agrees_on_the_reference_and_jax():
    world = _world(["fish", "weed"])
    tree = world.initial_state.tree
    ref_sim = WorldSimulatorImpl.from_chemistry(world.chemistry, tree, dt=0.1)
    ref = ref_sim.run(world.initial_state.copy(), steps=40)[-1]
    jx = JaxWorldSimulator(tree, ref_sim._reactions, num_molecules=2, dt=0.1).run(world.initial_state.copy(), steps=40)[-1]
    for c in range(tree.num_compartments):
        for m in range(2):
            assert parity_agrees(jx.get(c, m), ref.get(c, m)), (c, m, jx.get(c, m), ref.get(c, m))
    assert ref.get(0, 0) < 1.0  # the pond only loses food: the supply runs in the children


# ---- the spec surface ------------------------------------------------------

DOC = """
chem: !Chemistry
  molecules: [food]
  reactions:
    supply: {reactants: [], products: [food], rate: 0.5, compartments: [pond]}
one: !Reaction {reactants: [], products: [food], rate: 0.5, compartments: pond}
world: !World
  chemistry: !x chem
  compartments:
    - !Compartment {id: pond, kind: environment}
    - !Compartment {id: fish, parent: pond, kind: population}
"""


def test_the_chemistry_mapping_form_and_the_reaction_constructor_take_the_key():
    values = Env.standard(seed=1).load("<scope>", text=DOC).force_all()
    assert values["chem"].reactions["supply"].compartments == ("pond",)
    assert values["one"].compartments == ("pond",)
    final = _final(values["world"], steps=10)
    assert final.get(1, 0) == 0.0 and final.get(0, 0) > 0.0


def test_an_unknown_compartment_in_a_spec_refuses_at_load():
    with pytest.raises((ExprError, ValueError), match="confined to compartment 'lake'"):
        Env.standard(seed=1).load("<scope>", text=DOC.replace("compartments: [pond]", "compartments: [lake]")).force_all()


SKELETON_DOC = """
sk: !skeleton
  root: !block
    children:
      feed: !reaction {products: [S], rate: 1.0, compartments: cell}
      gate: !reaction {reactants: [S], products: [P], rate: !q '0.3 * hill(M, 0.5, n=2)', compartments: [cell]}
      plain: !reaction {reactants: [P], products: [Q], rate: 0.2}
w: !world {skeleton: !x sk}
"""


def test_the_reaction_head_scopes_both_its_blocks():
    world = Env.standard(seed=3).load("<blocks>", text=SKELETON_DOC).force_all()["w"]
    scopes = {rid.split("/")[1]: r.compartments for rid, r in world.chemistry.reactions.items()}
    assert scopes == {"feed": ("cell",), "gate": ("cell",), "plain": None}
    assert world.chemistry.reactions["root/gate/rxn"].modifiers  # the RateLawBlock path
    with pytest.raises(ExprError, match="compartments is empty"):
        Env.standard(seed=3).load("<blocks>", text=SKELETON_DOC.replace("compartments: cell", "compartments: []")).force_all()



@pytest.mark.parametrize(
    ("value", "match"),
    [
        ("{pond: 1}", "got dict"),
        ("3", "got int"),
        ("true", "got bool"),
        ("!!set {cell: null}", "got set"),
        ("[cell, cell]", "repeats an id"),
    ],
)
def test_the_reaction_head_refuses_a_bad_scope_by_the_blocks_key(value, match):
    """T091 BD3/BD4 — a scalar escaped the head as ``TypeError`` and an
    unnamed block was called ``'reaction'``; the refusal names the key."""
    doc = SKELETON_DOC.replace("compartments: cell", f"compartments: {value}")
    with pytest.raises(ExprError, match=rf"reaction 'feed': .*{match}"):
        Env.standard(seed=3).load("<blocks>", text=doc).force_all()

# --- T091 Q2 follow-up (Pilot): the suite's own rebuilds keep the scope ----


def test_an_intervene_rebuild_and_a_rate_perturbation_keep_the_scope():
    """``runner._chemistry_with_rate`` (an Intervene on a reaction's rate) and
    ``arch_diagnose.perturb_reaction_rate`` both rebuilt the reaction without
    its scope, so a scoped reaction ran everywhere again after the lever."""
    from alienbio.suite.arch_diagnose import perturb_reaction_rate
    from alienbio.suite.runner import _chemistry_with_rate

    world = _world(["fish"])
    chem = _chemistry_with_rate(world.chemistry, "supply", 2.0)
    assert chem.reactions["supply"].rate == 2.0
    assert chem.reactions["supply"].compartments == ("fish",)
    assert chem.reactions["spoil"].compartments is None
    perturbed = perturb_reaction_rate(world, "supply", 3.0)
    assert perturbed.chemistry.reactions["supply"].compartments == ("fish",)
    assert perturbed.chemistry.reactions["supply"].rate == pytest.approx(1.5)


def test_target_holders_respects_a_reactions_scope():
    """``arch_intervene.target_holders`` assumed every reaction runs in every
    compartment; a scoped supply makes its product only where it runs (its
    reactants, here none, are present everywhere)."""
    from alienbio.suite.arch_intervene import target_holders

    assert target_holders(_world(None), "food") == ["pond", "fish", "weed"]
    assert target_holders(_world(["fish"]), "food") == ["pond", "fish"]  # the pond starts with food
    # waste comes only from spoil (food -> waste), which runs everywhere but
    # needs food: the weed never has food, so never waste.
    assert target_holders(_world(["fish"]), "waste") == ["pond", "fish"]


def test_the_discover_variants_keep_the_scope():
    """``drafters`` builds the discover world's plain and catalysed step from
    a host step; both carry the step's scope (None for every generated host,
    so the default path is unchanged)."""
    from alienbio.suite.drafters import DRAFTERS

    world, _task = DRAFTERS["discover"](7, {"symbiosis": 0.5})
    chem = world.chemistry
    cats = [r for r in chem.reactions.values() if r.local_name.endswith("_cat")]
    assert cats and all(r.compartments is None for r in chem.reactions.values())


# --- Row 1430: an unknown reaction key refuses (A1); a numeric parent id coerces (A3)

_UNKNOWN_KEY_DOC = """
chem: !Chemistry
  molecules: [food]
  reactions:
    supply: {{reactants: [], products: [food], rate: 0.5, {extra}}}
world: !World
  chemistry: !x chem
  compartments:
    - !Compartment {{id: pond, kind: environment}}
    - !Compartment {{id: fish, parent: pond, kind: population}}
"""


@pytest.mark.parametrize("extra", ["compartment: [pond]", "rat: 0.7"])
def test_chemistry_mapping_reaction_refuses_unknown_key(extra: str) -> None:
    """A misspelled reaction key (``compartment:``, the GrowthLaw spelling, or
    ``rat:``) refuses naming the reaction and the key instead of being dropped."""
    from alienbio.expr import Env

    key = extra.split(":")[0]
    with pytest.raises(Exception, match=rf"Reaction 'supply': unknown key\(s\) \['{key}'\]"):
        Env.standard(seed=1).load("<s>", text=_UNKNOWN_KEY_DOC.format(extra=extra)).force_all()


def test_reaction_head_refuses_unknown_key() -> None:
    """``!Reaction`` routes extra fields to hydrate, which refuses an unknown one."""
    from alienbio.expr import Env

    doc = "r: !Reaction {reactants: [a], products: [b], rate: 0.1, compartment: [pond]}\n"
    with pytest.raises(Exception, match=r"unknown key\(s\) \['compartment'\]"):
        Env.standard(seed=1).load("<s>", text=doc).force_all()


def test_reaction_hydrate_round_trips_every_attribute_key() -> None:
    """Every key ``attributes()`` writes is one ``hydrate`` accepts."""
    from alienbio.bio.reaction import REACTION_KEYS

    a, b = cast(MoleculeImpl, mk.M("a")), cast(MoleculeImpl, mk.M("b"))
    rxn = ReactionImpl.hydrate(
        {"reactants": {"a": 1}, "products": {"b": 2}, "modifiers": {"a": "catalyst"},
         "rate": 0.3, "compartments": ["pond"], "description": "d"},
        molecules={"a": a, "b": b}, local_name="r",
    )
    attrs = rxn.attributes()
    assert set(attrs) <= REACTION_KEYS
    again = ReactionImpl.hydrate(attrs, molecules={"a": a, "b": b}, local_name="r")
    assert again.attributes() == attrs


def test_reaction_hydrate_round_trips_to_dict() -> None:
    """``hydrate(r.to_dict())`` round-trips: ``head: Reaction`` and an empty
    ``args`` are what ``to_dict`` writes; another head or real children refuse
    (row 1430 verifier L2)."""
    a, b = cast(MoleculeImpl, mk.M("a")), cast(MoleculeImpl, mk.M("b"))
    mols = {"a": a, "b": b}
    rxn = ReactionImpl.hydrate(
        {"reactants": {"a": 1}, "products": {"b": 2}, "rate": 0.3, "compartments": ["pond"]},
        molecules=mols, local_name="r",
    )
    data = rxn.to_dict()
    assert data["head"] == "Reaction"
    again = ReactionImpl.hydrate(data, molecules=mols, local_name="r")
    assert again.attributes() == rxn.attributes()
    assert ReactionImpl.hydrate({**data, "args": {}}, molecules=mols, local_name="r").attributes() == rxn.attributes()
    with pytest.raises(ValueError, match=r"head 'Molecule' is not 'Reaction'"):
        ReactionImpl.hydrate({**data, "head": "Molecule"}, molecules=mols, local_name="r")
    with pytest.raises(ValueError, match=r"holds no children"):
        ReactionImpl.hydrate({**data, "args": {"x": {}}}, molecules=mols, local_name="r")
    with pytest.raises(ValueError, match=r"unknown key\(s\) \['rat'\]"):
        ReactionImpl.hydrate({**data, "rat": 1}, molecules=mols, local_name="r")


def test_compartment_numeric_parent_id_coerces_like_id() -> None:
    """``!Compartment {id: 2, parent: 1}`` forms a tree: ``parent`` is coerced
    to a string the same way ``id`` is."""
    from alienbio.expr import Env

    doc = """
chem: !Chemistry
  molecules: [food]
  reactions: {}
w: !World
  chemistry: !x chem
  compartments:
    - !Compartment {id: 1, kind: environment}
    - !Compartment {id: 2, parent: 1, kind: population}
"""
    w = Env.standard(seed=1).load("<s>", text=doc).force_all()["w"]
    assert [(c.id, c.parent) for c in w.compartments] == [("1", None), ("2", "1")]


def test_compartment_parent_takes_an_id_or_a_compartment_and_refuses_anything_else() -> None:
    """``parent:`` is a str or int id, or the parent ``Compartment`` (its
    ``.id``); a list or a bool refuses naming the type (row 1430 verifier L8)."""
    from alienbio.expr import Env

    doc = "a: !Compartment {id: pond}\nb: !Compartment {id: fish, parent: !x a}\n"
    assert Env.standard(seed=1).load("<s>", text=doc).force_all()["b"].parent == "pond"
    for bad, kind in (("[pond]", "list"), ("true", "bool"), ("{id: pond}", "dict"), ("1.5", "float")):
        with pytest.raises(Exception, match=rf"parent must be a compartment id \(str or int\) or a Compartment, got {kind}"):
            Env.standard(seed=1).load("<s>", text=f"b: !Compartment {{id: fish, parent: {bad}}}\n").force_all()
