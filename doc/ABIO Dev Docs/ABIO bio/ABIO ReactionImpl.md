---
description: "`ReactionImpl` and `Modulation`: one reaction's stoichiometry, its non-consumed modifiers, its numeric rate and its optional compiled rate law. Source: `src/alienbio/bio/reaction.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO bio](ABIO%20bio.md) → [ABIO ReactionImpl](ABIO%20ReactionImpl.md) 
# ABIO ReactionImpl
One reaction of a chemistry: reactant and product molecules with their coefficients, non-consumed modifiers each carrying a `Modulation`, a numeric rate constant, and optionally a compiled `rate_expr` tree that replaces it.

![ABIO ReactionImpl](ABIO%20ReactionImpl.svg) 
*The numeric rate and the rate law* is the topic that governs the hub's dashed box: when a `rate_law` is set the numeric `rate` is unused, while `Modulation` modifiers still multiply in.

This page covers the reaction entity, the `Modulation` record its modifiers carry, and how both serialize. The container that holds reactions by id is [ABIO ChemistryImpl](ABIO%20ChemistryImpl.md); the tree a `rate_law` is, and its evaluation, is [ABIO RateExpr](ABIO%20RateExpr.md); how a reaction becomes a `ReactionSpec` and an extent per step is [ABIO WorldSimulatorImpl](ABIO%20WorldSimulatorImpl.md) (`from_chemistry`, `_desired_extent`, `_modulation_factor`) and, vectorised, [ABIO JaxWorldSimulator](ABIO%20JaxWorldSimulator.md); where it sits in the substrate is [ABIO-Bio-Engine](../../ABIO%20Architecture/ABIO-Bio-Engine.md).



## ReactionImpl Interface
The `Reaction` Protocol's implementation (`protocols/bio.py`, held to it by `protocols/_conformance.py` under `pyright src/`), registered as Entity head `"Reaction"`. It owns six slots — `_reactants`, `_products`, `_modifiers`, `_rate`, `_rate_law`, `_compartments` — and exposes them as properties that return copies of the dicts, so a caller cannot mutate a reaction through what it reads; the four `set_`/`add_` methods are the only writers. Molecules are dict keys by identity (`MoleculeImpl` defines no equality), shared by reference with the chemistry, never Entity children of the reaction. From `Entity` it inherits `local_name`, `head`, `dat()`, `full_name`, `to_dict()` and the rest, and requires a `parent` or a `dat`.

| ReactionImpl | |
| --- | --- |
| [ReactionImpl](#^reactionimpl) | Build from molecule dicts, a rate and an optional rate law |
| [hydrate](#^hydrate) | Build from a dict, resolving molecule names |
| [reactants](#^reactants) | Consumed molecules and their coefficients |
| [products](#^products) | Produced molecules and their coefficients |
| [modifiers](#^modifiers) | Non-consumed molecules and their Modulation or role tag |
| [rate](#^rate) | The numeric rate constant |
| [rate_law](#^rate-law) | The compiled rate tree, or None for mass action |
| [compartments](#^compartments) | The compartment ids it runs in, or None for all |
| [name](#^name) | The reaction's id, equal to its local name |
| [symbol](#^symbol) | Formula string, reactants -> products |
| [set_rate](#^set-rate) | Replace the rate constant |
| [add_reactant](#^add-reactant) | Set one reactant's coefficient |
| [add_product](#^add-product) | Set one product's coefficient |
| [add_modifier](#^add-modifier) | Set one modifier's Modulation or role tag |
| [attributes](#^attributes) | The reaction as a plain dict |

**ReactionImpl**`(name: str, *, reactants: Optional[Dict[MoleculeImpl, float]] = None, products: Optional[Dict[MoleculeImpl, float]] = None, modifiers: Optional[Mapping[MoleculeImpl, ModifierValue]] = None, rate: RateValue = 1.0, rate_law: Optional[Any] = None, compartments: Optional[Union[str, Sequence[str]]] = None, parent: Optional[Entity] = None, dat: Optional[DatLike] = None, description: str = "") -> None`
    Initialize the `Entity` (`ValueError` without a `parent` or `dat`, or with a space in `name`), then store a shallow copy of each molecule dict (an absent one is `{}`) and `rate`, which must be a real number (`ValueError` for anything else — a string, `None`, a `bool`, a callable; accepted unchecked until 2026-10). `rate_law` passes through `rate_expr.from_json`: a nested-list tree becomes tuples, a tuple tree passes through once its tags and arities are checked, and anything else — including rate-grammar text such as `"k * A"` — raises `ValueError`; the text form must be compiled first ([The numeric rate and the rate law](#the-numeric-rate-and-the-rate-law)). Any `ValueError` from `from_json`, a law past `MAX_RATE_LAW_NODES` (10 000) among them, is re-raised prefixed `reaction '<name>': ` (`9fce196`, T091 BA). `compartments` goes through `compartment_scope` ([Compartment scope](#compartment-scope)). Nothing checks the coefficients, or that the tree's species are molecules of this reaction. ^reactionimpl

**hydrate**`(data: dict[str, Any], *, molecules: dict[str, MoleculeImpl], dat: Optional[DatLike] = None, parent: Optional[Entity] = None, local_name: Optional[str] = None) -> Self` (classmethod)
    Build from a dict, resolving every molecule name through `molecules`. A key outside the module constant `REACTION_KEYS` (`name`, `description`, `reactants`, `products`, `modifiers`, `rate`, `rate_law`, `compartments`: what `attributes` writes) raises `ValueError` naming the reaction, the unknown keys and the accepted set (row 1430 A1: a dropped key ran a spec as something other than it said — `compartment:`, the `GrowthLaw` spelling, left the reaction unscoped; `rat:` kept the default rate). The two keys `Entity.to_dict()` adds are tolerated, so `hydrate(r.to_dict())` round-trips: `head` when it is `"Reaction"` (another head raises `ValueError`), and `args` when empty (a reaction holds no children, so a non-empty `args` raises rather than vanishing) — row 1430 verifier L2: `A1` refused `head`. An unknown reactant, product or modifier raises `KeyError` naming the reaction and the molecule. `reactants`/`products` are a `{name: coef}` mapping (what `attributes` writes) or a list whose entries are a bare name (coefficient 1) or a `{name: coef}` dict; `modifiers` is a `{name: role}` dict or a list of names (role `""`) and `{name: role}` dicts, every key kept; any other entry type is `TypeError`; and a role that is itself a dict becomes `Modulation(**role)` (an unknown key raises `TypeError`). `rate` defaults to `1.0`, `rate_law` and `compartments` are passed to the constructor, the name is `local_name`, else `data["name"]`, else `"reaction"`, and with neither `dat` nor `parent` it mints `MockDat("rxn/<name>")`. It is the inverse of `attributes`: see [Serialization](#serialization). ^hydrate

**reactants**`: Dict[MoleculeImpl, float]` (property)
    A copy of the consumed molecules mapped to their stoichiometric coefficients — the exponents of mass action and the amounts each extent removes. An empty dict makes the reaction a boundary source; see [Stoichiometry and modifiers](#stoichiometry-and-modifiers). ^reactants

**products**`: Dict[MoleculeImpl, float]` (property)
    A copy of the produced molecules mapped to their coefficients. An empty dict makes the reaction a boundary sink. ^products

**modifiers**`: Dict[MoleculeImpl, ModifierValue]` (property)
    A copy of the molecules that act on the rate without being consumed, each mapped to a `Modulation` or a bare role-tag `str` (`"catalyst"`). A bare string is rate-inert; `from_chemistry` coerces it with `Modulation.from_value` ([Modulation kinds and defaults](#modulation-kinds-and-defaults)). ^modifiers

**rate**`: RateValue` (property)
    The rate constant `k` of mass action, `rate · Π [reactant]^coef`. A real number, checked at construction and by `set_rate` (`ValueError` otherwise); `from_chemistry` keeps its own check. Unused whenever `rate_law` is set. ^rate

**rate_law**`: Optional[Any]` (property)
    The compiled `rate_expr` tree with species named by molecule `name`, or `None` for plain mass action. Read by `from_chemistry`, which re-keys its species to molecule ids with `map_species` (a name outside the chemistry raises `KeyError`). ^rate-law

**compartments**`: Optional[Tuple[str, ...]]` (property)
    The compartment ids the reaction runs in, or `None` — the default — for every compartment (T091 Q2). Read by `from_chemistry`, which maps the names to the tree's integer ids ([Compartment scope](#compartment-scope)). ^compartments

**name**`: str` (property)
    The reaction's `local_name`, returned as is. A chemistry keys reactions by this value, so it shares the molecules' id namespace ([Reaction ids](#reaction-ids)). ^name

**symbol**`: str` (property)
    The formula `"A + 2B -> C"`: molecules by `name` in dict order, a coefficient prefixed only when it is not `1` (written as Python prints it, so `2.0B` for a float). Modifiers and the rate are not shown. ^symbol

**set_rate**`(rate: RateValue) -> None`
    Replace the rate constant in place; a non-number refuses with `ValueError` and leaves the old rate. Does not touch `rate_law`, so it has no effect on a reaction that has one. ^set-rate

**add_reactant**`(molecule: MoleculeImpl, coefficient: float = 1.0) -> None`
    Set `molecule`'s reactant coefficient, overwriting any earlier one. Does not check that the molecule is in the chemistry or absent from the products. ^add-reactant

**add_product**`(molecule: MoleculeImpl, coefficient: float = 1.0) -> None`
    Set `molecule`'s product coefficient, overwriting any earlier one. ^add-product

**add_modifier**`(molecule: MoleculeImpl, role: ModifierValue = "") -> None`
    Map `molecule` to `role` (a `Modulation` or a string), overwriting any earlier entry. The default `""` is a rate-inert label. ^add-modifier

**attributes**`() -> Dict[str, Any]`
    The Entity attributes (`name`, `description` when set) plus `reactants` and `products` as `{local_name: coef}` and `modifiers` as `{local_name: role}` — each only when non-empty, a `Modulation` written through `to_dict()` and a string as is — then `rate` always, `rate_law` (via `rate_expr.to_json`) when set, and `compartments` as a list when set — an unscoped reaction writes exactly what it wrote before the key existed. `to_dict()` and `ChemistryImpl.attributes()` serialize through this. ^attributes



## Modulation Interface
A frozen dataclass carrying one modifier's effect on its reaction's rate: a `kind` and the parameters that kind reads. Its one behaviour is a construction check: `__post_init__` refuses a negative or NaN `Ki` with `ValueError` (since `40c5c09`), and runs `rate_expr._check_modulation_params` over its `K` and `n`, so a `hill` with `K < 0`, or `K = 0` and an `n` that is negative or not an integer, refuses with the message the rate-law path gives (since `db300c9`, T091 F5 — `CooperativeBindingBlock` built one that contributed 0 on both backends); the arithmetic lives in `WorldSimulatorImpl._modulation_factor` and `jax_core.modulation_factors`, evaluated from the frozen start-of-step state. Every parameter defaults to `None`, and a kind whose required parameters are not all set contributes a factor of exactly `1.0`, as does any kind outside the four ([Modulation kinds and defaults](#modulation-kinds-and-defaults)). Built by `ModulationSpec.sample` in `suite/rate_law.py`, by `w2_gen` and the drafters directly, and by `ReactionImpl.hydrate` from a dict.

| Modulation | |
| --- | --- |
| [kind](#^kind) | activator, inhibitor, michaelis, hill — or an inert label |
| [a](#^a) | Activator gain |
| [Ki](#^ki) | Inhibitor constant |
| [Vmax](#^vmax) | Saturable ceiling |
| [K](#^k) | Saturable half-point |
| [n](#^n) | Hill exponent |
| [from_value](#^from-value) | Coerce a role-tag string into an inert Modulation |
| [to_dict](#^to-dict) | The set fields as a dict |

**kind**`: str = ""`
    Which formula applies: `"activator"`, `"inhibitor"`, `"michaelis"` or `"hill"`. Any other value, including the default `""` and role tags such as `"catalyst"`, is a documentation label. Not validated. ^kind

**a**`: Optional[float] = None`
    The activator gain: the factor is `1 + a·[modifier]`. ^a

**Ki**`: Optional[float] = None`
    The inhibitor constant: the factor is `1 / (1 + [modifier]/Ki)`. Must be `≥ 0`; a negative or NaN value raises `ValueError` at construction. `Ki = 0` is the perfect-inhibitor limit — factor 0 at `[modifier] > 0`, factor 1 at 0 — on both simulators (`rate_expr.inhibitor_ratio`, since `40c5c09`; before, `0/0` was NaN and stopped the reaction with no inhibitor present). ^ki

**Vmax**`: Optional[float] = None`
    The ceiling of the two saturable kinds. Required by both in the simulators — no default is applied here ([Modulation kinds and defaults](#modulation-kinds-and-defaults)). ^vmax

**K**`: Optional[float] = None`
    The half-saturation point of `"michaelis"` (`Vmax·m / (K + m)`) and `"hill"` (`Vmax·mⁿ / (Kⁿ + mⁿ)`), where `m` is the modifier's own concentration. On a `"hill"`, `K < 0` raises `ValueError` at construction, and so does `K = 0` unless `n` (default 2 for the check) is a non-negative integer. ^k

**n**`: Optional[float] = None`
    The Hill cooperativity exponent; read only by `"hill"`, which is inert without it. ^n

**from_value**`(value: Union[Modulation, str]) -> Modulation` (classmethod)
    Return a `Modulation` unchanged, or wrap a string as `Modulation(kind=value)` with every parameter `None` — rate-inert unless the string happens to be one of the four kinds, which with no parameters is still inert. Called by `from_chemistry` on every modifier value. ^from-value

**to_dict**`() -> Dict[str, Any]`
    `{"kind": kind}` plus each parameter that is not `None`, under its field name; `Modulation(**d)` rebuilds an equal record. ^to-dict



## reaction Interface
The module exports `ReactionImpl` and `Modulation`, both re-exported from `alienbio.bio` (and `ReactionImpl` from `alienbio`), plus two type aliases used in the signatures above and nowhere else in `src/`, and `rebuild_reaction`, imported from `alienbio.bio.reaction` by the suite derivers (not re-exported).

| reaction | |
| --- | --- |
| [RateValue](#^ratevalue) | The type of a reaction's rate |
| [ModifierValue](#^modifiervalue) | The type of a modifier's value |
| [rebuild_reaction](#^rebuild-reaction) | A copy with only the named parts changed |

**RateValue**` = float`
    A rate constant. The alias once admitted a callable for the M1 single-compartment simulator; since T056 it is `float` alone. ^ratevalue

**ModifierValue**` = Union[Modulation, str]`
    What a modifier maps to: a `Modulation`, or a bare role-tag string kept for backward compatibility (F015 Q2). ^modifiervalue

**rebuild_reaction**`(rxn: ReactionImpl, *, reactants: Optional[Dict[MoleculeImpl, float]] = None, products: Optional[Dict[MoleculeImpl, float]] = None, modifiers: Optional[Mapping[MoleculeImpl, ModifierValue]] = None, rate: Optional[RateValue] = None, rate_law: Any = <keep>, compartments: Any = <keep>, dat: Optional[DatLike] = None) -> ReactionImpl`
    A fresh `ReactionImpl` under `rxn`'s local name carrying every part not passed — sides, modifiers, `rate`, `rate_law`, the `compartments` scope, `description`; `rate_law=None` drops the law deliberately, `dat` defaults to `MockDat("rxn/<name>")`. The one way a suite edit rebuilds a reaction (T088: the derivers passed sides and `rate` only, so a reaction with a `rate_law` came back as mass action). ^rebuild-reaction




# ReactionImpl Semantics

## Stoichiometry and modifiers
Reactants and products are `{MoleculeImpl: coefficient}` dicts; modifiers are `{MoleculeImpl: Modulation | str}`. What each reader takes from them:

| Reader | Reads | Ignores |
| --- | --- | --- |
| `WorldSimulatorImpl.from_chemistry` | all three, each molecule looked up by `name` in `chemistry.molecules` (`KeyError` if absent); `rate`, `rate_law` | `description` |
| `_desired_extent` | reactant coefficients as mass-action exponents, modulators as factors | products (applied after rationing) |
| `conservation.reaction_imbalance` | reactants, products, each molecule's `atoms` | modifiers, rate |
| `energy.reaction_delta_g` | reactants, products, each molecule's `formation_energy` | modifiers, rate |
| `conservation.is_boundary_reaction` | whether reactants or products is empty | — |
| `ChemistryImpl` graph queries | all three, as bipartite edges | rate, rate law |

The reaction stores no ΔG, reversibility or direction: `delta_g` is computed on demand by `energy.py`, and a reverse reaction is a second reaction. A boundary reaction (`∅ → X` or `X → ∅`) is exempt from both the conservation and the spontaneity check. A molecule may appear on both sides or as both reactant and modifier; nothing here forbids it.



## The numeric rate and the rate law
Since M47 there is one rate grammar. A `rate:` slot in Expr is a number, a `Dist`, or quoted rate-grammar text; `compile_rate` (`suite/rate_law.py`) turns it into a `RateLaw`, and `RateLawBlock.realize` (`suite/expr_heads.py`) draws it onto a reaction in one of two shapes:

- **Product form** — `k * hill(M, K) * inhibitor(I, Ki)`: `rate = k`, each modulation becomes a `Modulation` modifier on its pool, and `rate_law` is `None`.
- **Expression form** — anything else the grammar admits (a sum, a quotient, saturation over a reactant): `rate_law` is the drawn `rate_expr` tree over molecule names, every pool it reads that is not a reactant or product rides as an inert `Modulation(kind="")` modifier so the chemistry records the dependency, and `rate` is still set to the drawn `k`.

When `rate_law` is set, `_desired_extent` evaluates it and ignores `rate`: the tree is the whole rate if it names a reactant, else a factor on mass action. Modifier `Modulation`s multiply in either way, so a reaction that carries both a tree with `mod` nodes and parameterised `Modulation` modifiers is modulated twice; the compiler never produces that, but a hand-built reaction can. The `rate` itself is a number: before T056 a callable rate was silently downgraded to mass action 1.0; since 2026-10 this class refuses any non-number with `ValueError` at construction and in `set_rate`, the one guard left — the downstream ones in `from_chemistry`, `suite/verify.simulate` and `perturb_rate` were unreachable and are gone.



## Modulation kinds and defaults

| kind | Needs | Factor | Missing parameter here | In a `rate_expr` `mod` node |
| --- | --- | --- | --- | --- |
| `activator` | `a` | `1 + a·m` | inert, 1.0 | `KeyError` |
| `inhibitor` | `Ki` (`≥ 0`) | `1 / (1 + m/Ki)`; with `Ki = 0`, 1 at `m = 0` and 0 otherwise | inert, 1.0 | `KeyError` |
| `michaelis` | `Vmax`, `K` | `Vmax·m / (K + m)`; 0 when `K + m ≤ 0` | inert, 1.0 | `Vmax = 1.0` |
| `hill` | `Vmax`, `K`, `n` | `Vmax·mⁿ / (Kⁿ + mⁿ)`; 0 when the denominator ≤ 0 | inert, 1.0 | `Vmax = 1.0`, `n = 2.0` |
| anything else | — | 1.0 | — | refused by `rate_expr.modulation` |

This module stores only what it is given: every parameter defaults to `None`, and both simulators (`WorldSimulatorImpl._modulation_factor`, `jax_core.build_modulation_tensors`) skip a modulator whose required fields are not all set. The same incomplete modulation written as a `mod` node in a rate tree is not inert — `rate_expr.modulation_factor` defaults `Vmax` and `n`. Compiled worlds never meet the difference, because `rate_law._MODULATION_DEFAULTS` fills `Vmax = 1.0` (and `n = 2.0` for `hill`) before `ModulationSpec.sample` builds the `Modulation`; a hand-built `Modulation(kind="hill", K=0.5)` is inert. Factors from several modulators multiply: activators into a numerator, inhibitors into a denominator, saturable kinds as a separate product.



## Serialization
`attributes()` writes reactants and products as `{name: coef}` dicts, and `hydrate` reads that mapping form as well as the list form `!Reaction` builds, so `ReactionImpl.hydrate(r.attributes(), molecules=…)` for `A + 2B -> 3C` returns `A + 2B -> 3C`. Until 2026-10 `hydrate` iterated the mapping as a list, reading only its keys, so every coefficient came back as `1` and `ChemistryImpl.hydrate` inherited the loss. Modifiers round-trip — `hydrate` handles the dict form and rebuilds each `Modulation` from `to_dict()` output — and so do `rate_law` (`to_json` / `from_json`) and `compartments`. A list-form modifier entry that is a dict with several keys contributes every key (it used to keep only its first). Pinned by `tests/bio/test_moddoc_findings_chemistry.py`.



## Construction paths

| Path | Calls | Rate law |
| --- | --- | --- |
| `mk.R(id, reactants, products, **kw)` (`bio/makers.py`) | the constructor, on `MockDat("rxn/<id>")` | whatever `kw` passes |
| `RateLawBlock.realize` (`suite/expr_heads.py`) | `mk.R` with sampled `Modulation`s | the drawn tree, expression form only |
| `!Reaction {…}` (`suite/expr_heads.py`) | `hydrate`, minting unknown molecules | a JSON tree in `rate_law:` |
| `ChemistryImpl.hydrate` | `hydrate` per entry | as given |
| Suite derivers — `carve`, `perturbations` | `rebuild_reaction`, sharing molecules | carried unless the caller passes one |
| The runner's `_chemistry_with_rate`, `ChemistryImpl.subgraph` | the constructor directly, sharing molecules | as each passes it |

`subgraph`, `rebuild_reaction`, the runner's `_chemistry_with_rate`, `arch_diagnose.perturb_reaction_rate` and the discover drafter's step variants (via `mk.R`) all carry `compartments` (T091 Q2; the last three closed by the Pilot the same night).

## Compartment scope
`compartments` is a whitelist of compartment ids; `None`, the default, runs the reaction in every compartment of the world (T091 Q2). `compartment_scope` normalizes it at construction. Accepted: a list or a tuple of ids, or a bare string (a one-element list). Any other value — a mapping, a set or frozenset, a number, a bool, a Compartment object — raises `ValueError`: `reaction 'supply': compartments must be a list of compartment ids or one id, got dict` (T091 BD2/BD3: a mapping was read as its keys, a set in process-random order, so a saved world and any hash over `attributes()` varied by process, and a scalar raised a bare `TypeError` naming no reaction). An empty list, a non-string entry or a repeated id raises `ValueError` naming the reaction too — a reaction that runs nowhere is a spec error, not a switch. The order of a list is kept on the reaction, but it is not content: the simulator maps the scope to a set of tree ids, and `guards.world_fingerprint` hashes it sorted, so `[pond, fish]` and `[fish, pond]` are one world (row 1430 A2). Whether each id is a compartment of the world is checked where the world is known: `world_simulator.reaction_compartment_ids`, called by `WorldImpl` at construction and by `from_chemistry`, refuses an id the world lacks with `ValueError` naming the reaction and the id. The spec spellings are `compartments: [pond]` on a `!Chemistry` reaction mapping or a `!Reaction`, and `compartments=` on the `reaction` head ([ABIO ExprHeads](../ABIO%20suite/ABIO%20ExprHeads.md)).



## Reaction ids
A reaction's `name` is its `local_name`, and `ChemistryImpl` keys reactions by it in the same namespace as molecules: the chemistry's constructor refuses an id that names both, and `suite/naming.build_name_map` repeats the check, because the runner resolves an `Intervene` lever against reactions before molecules and the name map would otherwise give one surface token to two entities. Nothing in this module checks the id beyond `Entity`'s no-space rule. `symbol` reads molecules by `name`, `attributes()` and `__repr__` by `local_name`; they agree whenever a molecule's display name was not set apart from its local name.




# BRIEF
- 2026-10-18 — written as an ABIO module doc (T084, deep-scan box 3), from the source at alienbio HEAD 84f8190; every member traced to `bio/reaction.py`, readers to `world_simulator.py`, `jax_core.py`, `conservation.py`, `energy.py`, `suite/rate_law.py` and `suite/expr_heads.py`. The coefficient loss in § Serialization, the multi-key modifier drop, the unchecked `rate` and the pass-through of a malformed tuple `rate_law` were reproduced against the venv, not fixed. Left out: `__repr__` (a debug string; it prints a `Modulation` as its full dataclass repr), the members inherited unchanged from `Entity`, and the published page `ABIO Reaction`, a separate older page this doc does not link. Drift noted, not fixed: the docstrings at `reaction.py:93`, `131`, `242` and `275` and the `Reaction` Protocol's `rate: Union[float, Callable]` (`protocols/bio.py:154`) still describe a callable rate; the Protocol has no `rate_law`; `Callable` is imported and unused. The constructor block id is `^reactionimpl`, matching [ABIO ChemistryImpl](ABIO%20ChemistryImpl.md).
- 2026-10-28 — refreshed against 0eb23e5: `Modulation` refuses a negative or NaN `Ki` and `Ki = 0` is the perfect-inhibitor limit (`40c5c09`), in the class intro, the `Ki` block and the kinds table; the simulator line references named by function. The `rate` docstrings now say numeric (`2e9cd6a`), as the page already did. Figure: the hub note says a non-number rate is refused at construction, not downstream.
- 2026-10-28 — refreshed against `b32d46b`: new module function `rebuild_reaction` (carries every unpassed part, `rate_law` included) given a block and index row; `carve`/`augment`/`perturbations` build through it.
- 2026-10-29 — refreshed for `db300c9` (T091 F5): `Modulation.__post_init__` runs the hill `K`/`n` check the rate-law path runs. Figure still true.
- 2026-11-06 — refreshed for `9fce196` (T091 BA): `__init__` re-raises a `from_json` `ValueError` prefixed with the reaction's name (a law past `MAX_RATE_LAW_NODES` was otherwise reported without it); the constructor block amended. Figure still true.
- 2026-11-06 — T091 Q2: the `compartments` scope (slot, constructor keyword, property, `attributes`/`hydrate` only when set, `rebuild_reaction`, `subgraph`) and § Compartment scope; two rebuild paths outside `bio/` that drop it are named under § Construction paths. Figure not updated: it does not show the scope.
- 2026-11-06 — T091 Q2 follow-up: the two rebuild paths outside `bio/` (and the discover drafter's variants) carry the scope; § Construction paths says so.
- 2026-11-06 — T091 BF (BD2/BD3): § Compartment scope lists the accepted forms (list, tuple, one id); every other value is `ValueError` naming the reaction. Figure not updated: it does not show the scope.
- 2026-12-11 — refreshed for `746802b` and `d2da4ae` (row 1430 A1, A2): `hydrate` refuses a key outside the new `REACTION_KEYS`, naming it; § Compartment scope: the world fingerprint hashes a scope sorted, so its order is no longer content. Figure still true.
- 2026-12-11 — row 1430 verifier round (L2): `hydrate` tolerates the `head: "Reaction"` and empty `args` that `to_dict()` adds, so `hydrate(r.to_dict())` round-trips; another head or real children refuse. Every wiki-link on the page converted to a markdown link. Figure still true.
