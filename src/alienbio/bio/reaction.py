"""Reaction: entities representing chemical transformations."""

from __future__ import annotations

import numbers
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, TYPE_CHECKING, Self, Tuple, Union, cast

from ..infra.entity import DatLike, Entity

if TYPE_CHECKING:
    from dvc_dat import Dat
    from .molecule import MoleculeImpl


#: A reaction's rate constant. (A callable rate was the M1 single-compartment
#: simulator's; the world simulator compiles ``rate_law`` trees — T056.)
RateValue = float


@dataclass(frozen=True)
class Modulation:
    """A modifier's effect on its reaction's rate (F015 S2 bidirectional modulation).

    Ship-now form is LINEAR (F015 Q1): an ``"activator"`` (param ``a``) scales the rate
    up via ``(1 + a * [modifier])``; an ``"inhibitor"`` (param ``Ki``) scales it down via
    dividing by ``(1 + [modifier] / Ki)``. Two saturable kinds (M38.3): ``"michaelis"``
    (params ``Vmax``/``K``) and ``"hill"`` (additionally ``n``) — see the field docs
    below and ``WorldSimulatorImpl._modulation_factor``. Any other ``kind`` (including
    the label-only default ``""``) is rate-inert — a pure documentation tag,
    contributing a factor of exactly ``1.0``.

    Frozen + a pure function of the frozen start-of-step state elsewhere (F015 Q4): this
    dataclass only carries the parameters, it has no simulation behavior of its own.
    """

    kind: str = ""
    a: Optional[float] = None
    Ki: Optional[float] = None
    #: Saturable-kind params (F015 M38.3): ``"michaelis"`` uses ``Vmax``/``K``
    #: (``Vmax * [modifier] / (K + [modifier])``); ``"hill"`` additionally uses
    #: the cooperativity exponent ``n`` (``Vmax * [modifier]**n / (K**n +
    #: [modifier]**n)``). Both are keyed off the MODIFIER's own concentration,
    #: same as the linear ``a``/``Ki`` kinds — see
    #: ``WorldSimulatorImpl._modulation_factor``.
    Vmax: Optional[float] = None
    K: Optional[float] = None
    n: Optional[float] = None

    def __post_init__(self) -> None:
        # ``Ki`` is the modifier concentration that halves the rate: zero is
        # the perfect-inhibitor limit (``rate_expr.inhibitor_ratio``), a
        # negative or NaN one has no reading (``m = -Ki`` divides by zero).
        if self.Ki is not None and not (self.Ki >= 0.0):
            raise ValueError(f"Modulation: Ki must be >= 0, got {self.Ki!r}")
        # T091 F5 — the typed record (``CooperativeBindingBlock``) runs the
        # same hill K/n check the rate-law path runs; it accepted K < 0 with a
        # fractional n and contributed 0 silently on both backends.
        from .rate_expr import _check_modulation_params

        _check_modulation_params(
            self.kind, {k: v for k, v in (("K", self.K), ("n", self.n)) if v is not None}
        )

    @classmethod
    def from_value(cls, value: "Union[Modulation, str]") -> "Modulation":
        """Coerce a bare ``str`` role tag into a label-only, rate-inert ``Modulation``.

        Backward-compat (F015 Q2): every existing call site passes a bare ``str`` role
        (e.g. ``"catalyst"``); that role becomes ``Modulation(kind=<the string>)``, whose
        factor is exactly ``1.0`` — matching today, where the role never reached the
        simulator.
        """
        if isinstance(value, Modulation):
            return value
        return cls(kind=value)

    def to_dict(self) -> Dict[str, Any]:
        """Serialize non-default fields (for ``attributes()``/``hydrate()`` round-trips)."""
        result: Dict[str, Any] = {"kind": self.kind}
        if self.a is not None:
            result["a"] = self.a
        if self.Ki is not None:
            result["Ki"] = self.Ki
        if self.Vmax is not None:
            result["Vmax"] = self.Vmax
        if self.K is not None:
            result["K"] = self.K
        if self.n is not None:
            result["n"] = self.n
        return result


# A modifier's value: either the new first-class Modulation, or (for backward compat)
# a bare opaque role-tag string, which is inert (factor 1.0) — see Modulation.from_value.
ModifierValue = Union[Modulation, str]


def _numeric_rate(reaction: str, rate: Any) -> RateValue:
    """``rate`` itself when it is a real number; ``ValueError`` otherwise.

    A non-numeric rate (``"abc"``, ``None``, a callable — the M1 simulator's,
    refused since T056) used to be accepted here and fail only when a
    simulator was built from the reaction (module-doc finding, 2026-10).
    """
    if isinstance(rate, numbers.Real) and not isinstance(rate, bool):
        return rate  # type: ignore[return-value]
    raise ValueError(
        f"reaction {reaction!r}: rate must be a number (got {type(rate).__name__}: "
        f"{rate!r}); a rate law is `rate_law`, compiled by rate_expr"
    )


def compartment_scope(reaction: str, raw: Any) -> Optional[Tuple[str, ...]]:
    """A reaction's compartment scope as a tuple of compartment ids, or
    ``None`` (every compartment — the default).

    A bare string is a one-element list. Only a list, a tuple or a bare
    string is accepted (T091 BD2/BD3): a mapping (whose keys a ``tuple()``
    read silently), a set (whose order is process-random, so a saved world
    and any hash over ``attributes()`` were too), a number, a bool or a
    compartment object each raise ``ValueError`` naming the reaction. An
    empty list is refused — a reaction that runs nowhere is a spec error,
    not a way to switch one off — and so is a non-string entry or a
    repeated id. Whether each id names a compartment of the world is
    checked where the world is known
    (``world_simulator.reaction_compartment_ids``, T091 Q2).
    """
    if raw is None:
        return None
    if isinstance(raw, str):
        items: Tuple[Any, ...] = (raw,)
    elif isinstance(raw, (list, tuple)):
        items = tuple(raw)
    else:
        raise ValueError(
            f"reaction {reaction!r}: compartments must be a list of compartment ids "
            f"or one id, got {type(raw).__name__}"
        )
    if not items:
        raise ValueError(
            f"reaction {reaction!r}: compartments is empty — a reaction must run "
            f"somewhere; omit the key to run it in every compartment"
        )
    for item in items:
        if not isinstance(item, str):
            raise ValueError(
                f"reaction {reaction!r}: compartments entries are compartment ids "
                f"(strings), got {type(item).__name__}: {item!r}"
            )
    if len(set(items)) != len(items):
        raise ValueError(f"reaction {reaction!r}: compartments repeats an id: {list(items)}")
    return items


def _side_items(
    reaction: str, role: str, raw: Any, default: Any
) -> List[Tuple[str, Any]]:
    """The ``(molecule name, value)`` pairs of one side of a serialized reaction.

    Two forms: the ``{name: value}`` mapping ``attributes()`` writes, and the
    list ``!Reaction`` builds, whose entries are bare names (value
    ``default``) or ``{name: value}`` dicts (every key kept). Iterating the
    mapping form as a list read its keys alone, so every coefficient
    reloaded as 1 (module-doc finding, 2026-10).
    """
    if isinstance(raw, Mapping):
        return [(str(k), v) for k, v in raw.items()]
    items: List[Tuple[str, Any]] = []
    for entry in raw or ():
        if isinstance(entry, str):
            items.append((entry, default))
        elif isinstance(entry, Mapping):
            items.extend((str(k), v) for k, v in entry.items())
        else:
            raise TypeError(
                f"Reaction {reaction!r}: a {role} entry must be a molecule name or a "
                f"{{name: value}} mapping, got {type(entry).__name__}: {entry!r}"
            )
    return items


def _hydrate_side(
    reaction: str, role: str, raw: Any, molecules: Mapping[str, "MoleculeImpl"]
) -> Dict["MoleculeImpl", float]:
    """``{MoleculeImpl: coefficient}`` for one side; an unknown name refuses."""
    side: Dict[MoleculeImpl, float] = {}
    for mol_name, coef in _side_items(reaction, role, raw, 1):
        if mol_name not in molecules:
            raise KeyError(
                f"Reaction {reaction!r}: unknown {role} molecule {mol_name!r} "
                f"(not in chemistry molecules)"
            )
        side[molecules[mol_name]] = coef
    return side


# Every key ``ReactionImpl.hydrate`` reads — what ``attributes()`` writes.
REACTION_KEYS = frozenset({
    "name", "description", "reactants", "products", "modifiers",
    "rate", "rate_law", "compartments",
})


class ReactionImpl(Entity, head="Reaction"):
    """Implementation: A reaction transforming reactants into products.

    Reactions define transformations in the biological system.
    Each reaction has:
    - reactants: molecules consumed (with stoichiometric coefficients)
    - products: molecules produced (with stoichiometric coefficients)
    - modifiers: catalysts/regulators acting on the reaction WITHOUT being
      consumed (enzymes, inhibitors), each mapped to a ``Modulation`` (or a
      bare opaque role-tag ``str``, for backward compat — see ``Modulation``)
    - rate: a numeric rate constant (a state-dependent rate is a ``rate_law``)

    Example:
        # A + 2B -> C, catalyzed by enzyme E, with rate 0.1
        reaction = ReactionImpl(
            "r1",
            reactants={mol_a: 1, mol_b: 2},
            products={mol_c: 1},
            modifiers={enzyme_e: "catalyst"},
            rate=0.1,
            parent=chemistry,
        )
    """

    __slots__ = ("_reactants", "_products", "_modifiers", "_rate", "_rate_law", "_compartments")

    def __init__(
        self,
        name: str,
        *,
        reactants: Optional[Dict[MoleculeImpl, float]] = None,
        products: Optional[Dict[MoleculeImpl, float]] = None,
        modifiers: Optional[Mapping[MoleculeImpl, ModifierValue]] = None,
        rate: RateValue = 1.0,
        rate_law: Optional[Any] = None,
        compartments: Optional[Union[str, Sequence[str]]] = None,
        parent: Optional[Entity] = None,
        dat: Optional[DatLike] = None,
        description: str = "",
    ) -> None:
        """Initialize a reaction.

        Args:
            name: Local name within parent
            reactants: Dict mapping molecules to stoichiometric coefficients
            products: Dict mapping molecules to stoichiometric coefficients
            modifiers: Mapping catalyst/regulator molecules (not consumed) to a
                ``Modulation`` (kind + rate params) or a bare opaque role tag
                ``str`` (e.g. "catalyst") — a bare string is inert (factor 1.0)
            rate: Numeric rate constant (a non-numeric value is refused)
            rate_law: Optional compiled rate expression (``bio.rate_expr``, species
                by molecule name) — the whole rate when it names a reactant, else the
                factor multiplying mass action; ``rate`` is then unused (M47.10)
            compartments: The compartment ids this reaction runs in; ``None``
                (the default) runs it in every compartment. A bare string is a
                one-element list; an empty list is refused (T091 Q2)
            parent: Link to containing entity
            dat: DAT anchor for root reactions
            description: Human-readable description
        """
        super().__init__(name, parent=parent, dat=dat, description=description)
        self._reactants: Dict[MoleculeImpl, float] = reactants.copy() if reactants else {}
        self._products: Dict[MoleculeImpl, float] = products.copy() if products else {}
        self._modifiers: Dict[MoleculeImpl, ModifierValue] = dict(modifiers) if modifiers else {}
        self._rate: RateValue = _numeric_rate(name, rate)
        self._compartments: Optional[Tuple[str, ...]] = compartment_scope(name, compartments)
        from .rate_expr import from_json

        try:
            self._rate_law: Optional[Any] = from_json(rate_law) if rate_law is not None else None
        except ValueError as exc:
            # Name the reaction: a malformed or oversized law (T091 BA,
            # MAX_RATE_LAW_NODES) is otherwise reported without it.
            raise ValueError(f"reaction {name!r}: {exc}") from exc

    @classmethod
    def hydrate(  # type: ignore[override]
        cls,
        data: dict[str, Any],
        *,
        molecules: dict[str, "MoleculeImpl"],
        dat: Optional[DatLike] = None,
        parent: Optional[Entity] = None,
        local_name: Optional[str] = None,
    ) -> Self:
        """Create a Reaction from a dict.

        Args:
            data: Dict with keys: reactants, products, modifiers, rate,
                rate_law, compartments, name, description
            molecules: Dict mapping molecule names to MoleculeImpl instances
            dat: DAT anchor (if root entity)
            parent: Parent entity (if child)
            local_name: Override name (defaults to data key)

        Returns:
            New ReactionImpl instance
        """
        from ..infra.entity import MockDat

        name = local_name or data.get("name", "reaction")

        # An unknown key refuses, naming it: a silently dropped key is a spec
        # that runs as something other than what it says (``compartment:`` —
        # the GrowthLaw spelling — left the reaction unscoped; ``rat:`` kept
        # the default rate). Row 1430 A1.
        # ``to_dict()`` adds ``head`` (and ``args`` when recursive with
        # children): ``hydrate(r.to_dict())`` round-trips, a ``head`` naming
        # another entity refuses, and children a reaction cannot hold refuse
        # rather than vanish (row 1430 verifier L2).
        head = data.get("head", "Reaction")
        if head != "Reaction":
            raise ValueError(f"Reaction {name!r}: head {head!r} is not 'Reaction'")
        if data.get("args"):
            raise ValueError(f"Reaction {name!r}: a reaction holds no children, got args {data['args']!r}")
        unknown = sorted(str(k) for k in data if k not in REACTION_KEYS and k not in ("head", "args"))
        if unknown:
            raise ValueError(
                f"Reaction {name!r}: unknown key(s) {unknown!r} "
                f"(a reaction takes {sorted(REACTION_KEYS)!r})"
            )

        # Create mock dat if needed
        if dat is None and parent is None:
            dat = MockDat(f"rxn/{name}")

        reactants = _hydrate_side(name, "reactant", data.get("reactants", ()), molecules)
        products = _hydrate_side(name, "product", data.get("products", ()), molecules)

        # Build modifiers dict: {MoleculeImpl: role}.  Accepts the canonical
        # {name: role} mapping (attributes() output) or a list of names and
        # {name: role} dicts (a bare name's role defaults to "", mirroring the
        # reactant/product list form; a dict contributes every key). A role
        # that is itself a dict is a serialized Modulation (Modulation.to_dict());
        # everything else (a bare str) stays as-is, inert by default.
        modifiers: Dict[MoleculeImpl, ModifierValue] = {}
        for mol_name, role in _side_items(name, "modifier", data.get("modifiers", {}), ""):
            if mol_name not in molecules:
                raise KeyError(
                    f"Reaction {name!r}: unknown modifier molecule {mol_name!r} "
                    f"(not in chemistry molecules)"
                )
            modifiers[molecules[mol_name]] = Modulation(**role) if isinstance(role, dict) else role

        # The numeric rate constant
        rate = data.get("rate", 1.0)

        return cls(
            name,
            reactants=reactants,
            products=products,
            modifiers=modifiers,
            rate=rate,
            rate_law=data.get("rate_law"),
            compartments=data.get("compartments"),
            parent=parent,
            dat=dat,
            description=data.get("description", ""),
        )

    @property
    def reactants(self) -> Dict[MoleculeImpl, float]:
        """Reactant molecules and their stoichiometric coefficients."""
        return self._reactants.copy()

    @property
    def products(self) -> Dict[MoleculeImpl, float]:
        """Product molecules and their stoichiometric coefficients."""
        return self._products.copy()

    @property
    def modifiers(self) -> Dict[MoleculeImpl, ModifierValue]:
        """Catalyst/regulator molecules (not consumed) mapped to a ``Modulation``
        (or a bare opaque role-tag ``str``, for backward compat — see ``Modulation``)."""
        return self._modifiers.copy()

    @property
    def rate(self) -> RateValue:
        """The numeric rate constant (a state-dependent rate is a ``rate_law``,
        which, when set, the simulators read instead of this)."""
        return self._rate

    @property
    def compartments(self) -> Optional[Tuple[str, ...]]:
        """The compartment ids this reaction runs in, or ``None`` for every
        compartment (the default; T091 Q2)."""
        return self._compartments

    @property
    def name(self) -> str:
        """Human-readable name (same as local_name)."""
        return self._local_name

    @property
    def symbol(self) -> str:
        """Formula string: 'glucose + ATP -> G6P + ADP'."""
        reactant_str = " + ".join(
            f"{c}{m.name}" if c != 1 else m.name
            for m, c in self._reactants.items()
        )
        product_str = " + ".join(
            f"{c}{m.name}" if c != 1 else m.name
            for m, c in self._products.items()
        )
        return f"{reactant_str} -> {product_str}"

    @property
    def rate_law(self) -> Optional[Any]:
        """The compiled rate expression (``bio.rate_expr`` tree, species by
        name), or ``None`` for plain mass action (M47.10)."""
        return self._rate_law

    def set_rate(self, rate: RateValue) -> None:
        """Set the reaction rate (a number; anything else refuses)."""
        self._rate = _numeric_rate(self._local_name, rate)

    def add_reactant(self, molecule: MoleculeImpl, coefficient: float = 1.0) -> None:
        """Add a reactant to this reaction."""
        self._reactants[molecule] = coefficient

    def add_product(self, molecule: MoleculeImpl, coefficient: float = 1.0) -> None:
        """Add a product to this reaction."""
        self._products[molecule] = coefficient

    def add_modifier(self, molecule: MoleculeImpl, role: ModifierValue = "") -> None:
        """Add a catalyst/regulator (not stoichiometrically consumed)."""
        self._modifiers[molecule] = role

    def attributes(self) -> Dict[str, Any]:
        """Semantic content of this reaction."""
        result = super().attributes()

        # Serialize reactants as {molecule_name: coefficient}
        if self._reactants:
            result["reactants"] = {
                mol.local_name: coef for mol, coef in self._reactants.items()
            }
        if self._products:
            result["products"] = {
                mol.local_name: coef for mol, coef in self._products.items()
            }

        # Serialize modifiers as {molecule_name: role} (catalysts/regulators). A bare
        # str role round-trips as-is; a Modulation serializes via to_dict() so hydrate()
        # can reconstruct it.
        if self._modifiers:
            result["modifiers"] = {
                mol.local_name: (role.to_dict() if isinstance(role, Modulation) else role)
                for mol, role in self._modifiers.items()
            }

        result["rate"] = self._rate
        if self._rate_law is not None:
            from .rate_expr import to_json

            result["rate_law"] = to_json(self._rate_law)
        # Only when set, so every unscoped reaction serializes as before.
        if self._compartments is not None:
            result["compartments"] = list(self._compartments)

        return result

    def __repr__(self) -> str:
        """Full representation."""
        reactant_str = " + ".join(
            f"{c}{m.local_name}" if c != 1 else m.local_name
            for m, c in self._reactants.items()
        )
        product_str = " + ".join(
            f"{c}{m.local_name}" if c != 1 else m.local_name
            for m, c in self._products.items()
        )
        rate_str = str(self._rate)
        arrow = "->"
        if self._modifiers:
            mod_str = ", ".join(
                f"{m.local_name}:{role}" if role else m.local_name
                for m, role in self._modifiers.items()
            )
            arrow = f"-[{mod_str}]->"
        scope = f", compartments={list(self._compartments)}" if self._compartments is not None else ""
        return f"ReactionImpl({self._local_name}: {reactant_str} {arrow} {product_str}, rate={rate_str}{scope})"


_KEEP: Any = object()


def rebuild_reaction(
    rxn: "ReactionImpl",
    *,
    reactants: Optional[Dict[MoleculeImpl, float]] = None,
    products: Optional[Dict[MoleculeImpl, float]] = None,
    modifiers: Optional[Mapping[MoleculeImpl, ModifierValue]] = None,
    rate: Optional[RateValue] = None,
    rate_law: Any = _KEEP,
    compartments: Any = _KEEP,
    dat: Optional[DatLike] = None,
) -> "ReactionImpl":
    """A fresh :class:`ReactionImpl` under ``rxn``'s name with only the named
    parts changed: everything not passed — sides, modifiers, ``rate``, the
    compiled ``rate_law``, the ``compartments`` scope and ``description`` —
    is carried over (T088: the
    suite's rebuilds passed sides and ``rate`` only, so a reaction with a
    ``rate_law`` came back as mass action). ``rate_law=None`` drops the law
    deliberately. ``dat`` defaults to a fresh mock anchor."""
    from ..infra.entity import MockDat

    name = rxn.local_name
    return ReactionImpl(
        name,
        reactants=dict(rxn.reactants) if reactants is None else reactants,
        products=dict(rxn.products) if products is None else products,
        modifiers=dict(rxn.modifiers) if modifiers is None else modifiers,
        rate=rxn.rate if rate is None else rate,
        rate_law=rxn.rate_law if rate_law is _KEEP else rate_law,
        compartments=rxn.compartments if compartments is _KEEP else compartments,
        dat=dat if dat is not None else cast(Any, MockDat(f"rxn/{name}")),
        description=rxn.description,
    )

