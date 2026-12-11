---
description: "`heads`: the Expr builtin heads registered at import — the seven distribution draws and `constant`, the plain math and conversion builtins, the metered sized builtins (`range`, `list`, `sorted`, `reversed`, `zip`, `sum`, `max`, `min`, `str`), the `op:*` heads the inline parser emits (with the metered `add`, `mul`, `pow`, `mod`, `flatten`, `method`, `fstr`, `fmt`), and the two generic guards `nonempty` and `max_size`. Source: `src/alienbio/expr/heads.py`, draws from `src/alienbio/spec_lang/builtins.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO expr Modules](ABIO%20expr%20Modules.md) → [ABIO Heads](ABIO%20Heads.md) 
# ABIO Heads
The page for every head a spec can call without registering anything: what each family returns, which ones charge the allocation meter before they build, and which ones need no charge.

![ABIO Heads](ABIO%20Heads.svg) 
*The meter's coverage* is the topic behind the split between the charged boxes and the *hashed keys* box (heads that build no more than a charged input but hash their keys, a deep key charged first); `op:is` and `op:isnot` alone charge nothing; *Draws* governs the dotted `ctx.rng` edge.

`heads.py` only registers; the table is [ABIO Registry](ABIO%20Registry.md), the meter and its caps are `Limits` in [ABIO Env](ABIO%20Env.md), and the `op:*` names are what [ABIO Parse](ABIO%20Parse.md) emits for operators, subscripts, attributes, method calls and f-strings. `op:and`, `op:or` and the other special forms are not here; they are the interpreter's ([ABIO Interp](ABIO%20Interp.md)). The draw functions themselves live in `spec_lang/builtins.py`. The rate compiler sees this module's `math`, `op` and `dist` heads through a registry view ([ABIO RateLaw](../ABIO%20suite/ABIO%20RateLaw.md)). The head catalog as a user reads it is in [ABIO Expr Spec](../../ABIO%20Guides/ABIO%20Expr%20Spec.md).



## Distribution heads
Kind `dist`. Each draws once from `ctx.rng`, a generator built from the node's own seed, so a draw depends only on the root seed and the node's path. Evaluated, a draw is a number; to pass the distribution itself, quote it (`!q lognormal(1, 0.3)`).

| Distribution heads | |
| --- | --- |
| [normal](#^normal) | Gaussian draw |
| [uniform](#^uniform) | Uniform draw on an interval |
| [lognormal](#^lognormal) | Log-normal draw |
| [poisson](#^poisson) | Poisson count |
| [exponential](#^exponential) | Exponential draw |
| [choice](#^choice) | One element, uniformly |
| [discrete](#^discrete) | An index, by weight |
| [constant](#^constant) | Always its argument |

**normal**`(mean, std, *, ctx) -> float`
    `infra.draws.normal_draw(ctx.rng, mean, std)`: numpy's `normal`, computed the same on every platform; a negative `std` raises `ValueError`, a non-number `TypeError`. ^normal

**uniform**`(low, high, *, ctx) -> float`
    `infra.draws.uniform_draw(ctx.rng, low, high)`, platform-independent; `low > high` raises `ValueError`, a non-finite span `OverflowError`, a non-number `TypeError`, as numpy did (row 1429). ^uniform

**lognormal**`(mean, sigma, *, ctx) -> float`
    `infra.draws.lognormal_draw(ctx.rng, mean, sigma)`: `normal_draw` then a correctly rounded `exp` (`exact_exp`, in `decimal`), bit-identical on every platform (row 1429); `mean` and `sigma` are of the underlying normal. ^lognormal

**poisson**`(lam, *, ctx) -> int`
    `ctx.rng.poisson(lam)`; measured bit-identical across platforms and pinned by `tests/unit/test_draw_samplers.py` (row 1429). ^poisson

**exponential**`(scale, *, ctx) -> float`
    `ctx.rng.exponential(scale)`; `scale` is the mean. Pinned across platforms like `poisson` (row 1429). ^exponential

**choice**`(options: list, *, ctx) -> Any`
    `options[rng.integers(0, len(options))]`. ^choice

**discrete**`(weights: list[float], *, ctx) -> int`
    An index drawn with probability proportional to its weight; the weights are normalized by their sum. ^discrete

**constant**`(value) -> Any`
    The value unchanged; the degenerate distribution, so a dial can be a draw or a fixed number with one spelling. ^constant



## Math heads
Kind `math`. Thin registrations of Python builtins; arguments arrive evaluated.

| Math heads | |
| --- | --- |
| [abs, sqrt, exp, log, len, float, bool, all, any](#^plain-math) | The Python builtins of those names |
| [dict](#^dict) | `dict(...)`, its keys' hashes charged |
| [int](#^int) | `int(...)`, text and result bit-capped |
| [round](#^round) | `round`, a negative `ndigits` floored |
| [str](#^str) | `str(x)`, charged by rendered size |
| [pow](#^pow) | `op:pow`'s capped function by name |
| [range](#^range) | A list, charged by length |
| [list](#^list) | A list, charged by length |
| [sorted](#^sorted) | Sorted list, charged |
| [reversed](#^reversed) | Reversed list, charged |
| [zip](#^zip) | List of lists, each input charged |
| [sum](#^sum) | Sum, charged by input and by list output |
| [max](#^max) | Maximum, sized inputs charged |
| [min](#^min) | Minimum, sized inputs charged |

**abs, sqrt, exp, log, len, float, bool, all, any**
    The builtins (and `math.sqrt`, `math.exp`, `math.log`) registered under their names. An exception they raise becomes an `ExprError` at the node (§ [Raw exceptions](#raw-exceptions)): `exp(1000)` reads `exp: OverflowError: math range error`. ^plain-math

**dict**`(*a, ctx, **kw) -> dict`
    `dict(*a, **kw)`, after `charge_hash` of the keys it will hash: a mapping argument's keys, or the first item of each pair in a list or tuple of pairs (`baf9fb9`, T091 AT2: it was a plain registration, so `dict([[p, 1]])` over a deep tuple chain hashed uncharged). ^dict

**int**`(*a, ctx, **kw) -> int`
    Refuses text longer than `MAX_POW_RESULT_BITS` characters before converting, then a result over `MAX_POW_RESULT_BITS` bits (`c0094c7`, T091 AP4: `int('f' * 10**6, 16)` was free). ^int

**round**`(x, ndigits=None, *, ctx)`
    Refuses an integer `ndigits` below `MIN_ROUND_NDIGITS` — past it the unit `10**-ndigits` alone exceeds `MAX_POW_RESULT_BITS` (`c0094c7`, T091 AP4: `round(7, -16000000)` ran 21 s). ^round

**str**`(value="", *args, ctx) -> str`
    `str(x)`, charged by `render_bound(x)` before it renders (`db4e905`, T091 AL5: `[[[0] * 1000] * 1000] * 100` was charged 2 100 elements and rendered 300 M characters); `str(b, encoding)` decodes, charged `4 × len(b)`. ^str

**pow**`(base, exp, mod=None, *, ctx)`
    Without `mod`, `op:pow` itself, so `pow(3, 2000000)` refuses exactly as `3 ** 2000000` does. With integer `exp` and `mod`, refuses a modulus over `MAX_POW_RESULT_BITS` bits and `bits(exp) × bits(mod)` over `MAX_MODPOW_WORK` (2^24; a 13 M-bit exponent with a 10 K-bit modulus ran past a minute), then Python's three-argument `pow`. ^pow

**range**`(*a, ctx) -> list`
    `list(range(*a))`, charged by its length before the list is built. ^range

**list**`(x=(), *, ctx) -> list`
    `list(x)`, charged by `len(x)` when `x` is sized and not a string. ^list

**sorted**`(x, *, ctx, key=None, reverse=False) -> list`
    Charged as `list`; when an item is itself a container, also charged `element_bound(x) × log2(n)` for the deep comparisons (`c0094c7`, T091 AP3). ^sorted

**reversed**`(x, *, ctx) -> list`
    Charged as `list`; returns a list, not an iterator. ^reversed

**zip**`(*a, ctx) -> list[list]`
    Each sized input charged; rows are lists. ^zip

**sum**`(x, start=0, *, ctx) -> Any`
    When `x` is a list or tuple, first charges the total length of its string, list and tuple items (a sum of lists is sized by its output and built quadratically), then charges `x` itself and sums. ^sum

**max**`(*a, ctx, **kw) -> Any`
    Each sized positional argument charged, plus the deep-comparison charge `sorted` makes when its items are containers — over each argument and over the arguments themselves; then `max`. ^max

**min**`(*a, ctx, **kw) -> Any`
    As `max`. ^min



## Operator heads
Kind `op`. What the inline parser emits; a structural spec may call them by name (`!op:add [1, 2]`).

| Operator heads | |
| --- | --- |
| [op:add](#^op-add) | `a + b`, charged by sized operands |
| [op:mul](#^op-mul) | `a * b`, a repeated sequence charged |
| [op:pow](#^op-pow) | `a ** b`, exponent and result bounded |
| [op:sub, op:div](#^op-arith) | The other arithmetic |
| [op:floordiv](#^op-floordiv) | `a // b`, int operands bit-capped |
| [op:mod](#^op-mod) | `a % b`, a %-format charged its bound, int operands bit-capped |
| [op:neg, op:pos, op:not](#^op-unary) | Prefix operators |
| [op:eq … op:notin](#^op-cmp) | Comparisons, containers charged |
| [op:is, op:isnot](#^op-is) | Identity |
| [op:set](#^op-set) | `set(xs)` |
| [op:flatten](#^op-flatten) | One level of flattening, charged |
| [op:slice](#^op-slice) | A `slice` object |
| [op:item](#^op-item) | `obj[index]` |
| [op:attr](#^op-attr) | A checked attribute or mapping key |
| [op:method](#^op-method) | A checked, non-mutating method call, charged |
| [op:fstr](#^op-fstr) | Concatenate f-string parts, charged |
| [op:fmt](#^op-fmt) | One formatted field, its width charged |

**op:add**`(a, b, *, ctx)`
    Charges the summed length of string, list and tuple operands before adding. ^op-add

**op:mul**`(a, b, *, ctx)`
    When one side is a sequence and the other an `int`, charges `len(seq) * n` before multiplying; two `int`s refuse when `a.bit_length() + b.bit_length()` exceeds `MAX_POW_RESULT_BITS` (`db4e905`, T091 AL6 — a big-int product is superlinear in its size). ^op-mul

**op:pow**`(a, b, *, ctx)`
    Refuses an integer exponent above `MAX_INT_EXPONENT` in magnitude (unless the base is 0, 1, -1 or a bool), and an integer result estimated over `MAX_POW_RESULT_BITS` (`a.bit_length() * b`); converts a float `OverflowError` to `ExprError`. ^op-pow

**op:sub, op:div**`(a, b)`
    Plain lambdas; neither can build more than its operands. ^op-arith

**op:floordiv**`(a, b, *, ctx)`
    Refuses an int operand over `MAX_POW_RESULT_BITS` bits, then `a // b` (`c0094c7`, T091 AP4: big-int division is superlinear and one uninterruptible operation — an 8 M-bit `%` ran 40 s). ^op-floordiv

**op:mod**`(a, b, *, ctx)`
    On a `str` or `bytes` left operand (printf formatting), first charges the format's length, every digit run in it read as a width or precision, a `*` width's integer argument, and the rendered size of every interpolated argument (`render_bound`, never built) — ten times over when the format holds a `%r` or `%a` conversion, in any spelling Python accepts — the mapping form `%(key)r`, flags, width and precision, and the ignored length modifiers `h`/`l`/`L` (`%(k)la`, `%ha`, `%lr`), matched by `_REPR_CONVERSION` = `%(?:\([^)]*\))?[^a-zA-Z%]*[hlL]?[ra]` — since a repr writes up to ten characters per character — so `'%050000000d' % 1` refuses; a number is `%` after the operand cap `op:floordiv` applies (`c0094c7`, T091 AP4). ^op-mod

**op:neg, op:pos, op:not**`(a)`
    `-a`, `+a`, `not a`. ^op-unary

**op:eq, op:ne, op:lt, op:le, op:gt, op:ge, op:in, op:notin**`(a, b, *, ctx)`
    The comparison operators; a chain is joined by `op:and` at parse time. Two containers compared are charged the smaller operand's `element_bound` before the comparison runs; `x in xs` with a container `x` is charged the elements of `x` when `xs` is any `Mapping` or `Set` (it hashes `x`; `FrozenKwargs` included since `baf9fb9`, T091 AT2), else the elements of any deep `xs` (`c0094c7`, T091 AP3: `a9 == b9` over two shared-structure chains `[a8] * 10` was 10^9 comparisons in one C call, while building them was charged 90). ^op-cmp

**op:is, op:isnot**`(a, b)`
    Identity; not charged. ^op-is

**op:set**`(xs, *, ctx) -> set`
    `set(xs)` — the head a `{…}` literal and a set comprehension parse to — after `charge_hash` of the elements of a list, tuple, set or mapping `xs` (`baf9fb9`, T091 AT2). ^op-set

**op:flatten**`(xss, *, ctx) -> list`
    Charges the summed length of the sized rows, then flattens one level; an unsized row is charged by its count once materialized. ^op-flatten

**op:slice**`(lo=None, hi=None, step=None) -> slice`
    Used inside `op:item`. ^op-slice

**op:item**`(obj, index, *, env)`
    `obj[index]`, after `charge_hash` of `index` (a mapping looks a deep key up by its hash; `baf9fb9`, T091 AT2); a `KeyError`, `IndexError` or `TypeError` becomes an `ExprError` naming the subscript. ^op-item

**op:attr**`(obj, name: str, *, env)`
    Refuses a name the sandbox denies (dunders, `format`, `format_map`, `mro`, `subclasses`, frame and code prefixes, and any name starting with `_`); a mapping holding the key returns the value; otherwise the receiver's type decides ([ABIO Access](ABIO%20Access.md)): plain data returns the attribute but refuses a method read as a value (call it), a domain record returns a data attribute and refuses a method, and every other type — `Env`, `QuotedForm`, a seed, a module, a class, a function — refuses, under trust too. ^op-attr

**op:method**`(obj, name: str, *args, env, **kwargs)`
    Refuses an in-place method (`append`, `extend`, `insert`, `remove`, `pop`, `clear`, `sort`, `reverse`, `update`, `setdefault`, `popitem`, `add`, `discard`, the `*_update` set methods) on a list, dict, set or bytearray, since a binding is shared by every node naming it; then checks the name, and resolves the target: a callable held under that key in a mapping must pass `check_callable` (untrusted: a plain Python function only), anything else is a method of a plain-data receiver — a domain record's methods and every other type's refuse. It refuses a non-callable, and charges a bound before calling: on text, the padding target for `ljust`/`rjust`/`center`/`zfill`, `len × tabsize` for `expandtabs`, the joined length for `join`, the worst case for `replace`, `n ×` the longest string value in the table for `translate` (a table that is neither a mapping nor a list refuses), `3n` for the case methods (`upper`, `lower`, `casefold`, `title`, `swapcase`, `capitalize`: `'ﬃ'.upper()` is three characters), `10n` for `encode` (`100n` with `namereplace`), `4n` for `decode`, `n × (2 + separator)` for `hex`, else the receiver plus its text arguments; on an int, `n` for `to_bytes(n)` (so `(1).to_bytes(10**9, 'big')` refuses) and nothing for its other methods, nor for a float's or complex's; on a container, its length plus every sized argument (`fromkeys`, `union`, …), and `list.index` / `list.count` of a container argument its `element_bound` (`c0094c7`, T091 AP3); on a `Mapping` or `Set` receiver, `charge_hash` of every argument, or of the items of a list, set or mapping argument (`d.get(k)`, `{}.fromkeys(xs)`, `s.union(xs)`; `baf9fb9`, T091 AT2). An int result is capped at `MAX_POW_RESULT_BITS` (`(0).from_bytes(b, 'big')`), and what a function held in a mapping — an included helper's — returns passes `access.check_returned` (`df0bc6c`, T091 AP1). ^op-method

**op:fstr**`(*parts, ctx) -> str`
    Charges the summed rendered size of the parts (`render_bound` for a non-text part, so nothing is rendered first), then renders and joins. ^op-fstr

**op:fmt**`(value, spec="", conv="", *, ctx) -> str`
    Charges every digit run in `spec` as a width, and a value that is not text or a scalar its rendered size (ten times under `!r` / `!a`), then applies the `!r`/`!s`/`!a` conversion and `format(value, spec)`; `op:fstr` charges the joined text. A string under `!r` / `!a` is charged `repr_bound` before its repr is built (bytes: `4n + 3`) (`c0094c7`, T091 AP8). ^op-fmt



## Guards
Kind `guard`; called as `fn(value, ctx, **params)` from a call's `guards:` list.

| Guards | |
| --- | --- |
| [nonempty](#^nonempty) | The value has length above zero |
| [max_size](#^max-size) | The value has at most `n` elements |

**nonempty**`(value, ctx) -> bool`
    `len(value) > 0`; an unsized value passes unless it is `None`. ^nonempty

**max_size**`(value, ctx, n: int = 1) -> bool`
    `len(value) <= n`; an unsized value passes. ^max-size



## heads Interface
The module's exports beyond its registrations.

| heads | |
| --- | --- |
| [MAX_INT_EXPONENT](#^max-int-exponent) | `op:pow`'s exponent cap |
| [MAX_POW_RESULT_BITS](#^max-pow-result-bits) | Bit cap on every int a head makes |
| [MIN_ROUND_NDIGITS](#^min-round-ndigits) | The most negative `round` digits |
| [MAX_MODPOW_WORK](#^max-modpow-work) | Three-argument `pow`'s work cap |
| [render_bound](#^render-bound) | Upper estimate of `len(str(value))` |
| [repr_bound](#^repr-bound) | Upper estimate of `len(repr(text))` |
| [element_bound](#^element-bound) | Elements a deep comparison visits |
| [charge_hash](#^charge-hash) | Charge hashing deep keys |
| [charge_render](#^charge-render) | Charge a value's rendered size |
| [flatten_iter](#^flatten-iter) | Unmetered one-level flatten |

**MAX_INT_EXPONENT**` = 10_000`
    The largest integer exponent `op:pow` takes (M48.5: `10 ** 10 ** 10`). ^max-int-exponent

**MAX_POW_RESULT_BITS**` = MAX_INT_LITERAL_BITS` (`1 << 20`)
    One cap for every int a spec holds — equal to [ABIO Parse](ABIO%20Parse.md)'s literal cap, so no int a spec computes is bigger than one it could write (`c0094c7`, T091 AP4). The largest estimated integer result `op:pow`, `op:mul` on two ints, `int`, an int method's result and a three-argument `pow`'s modulus may reach, and the largest operand `op:floordiv` and integer `op:mod` take (T051 box 4: `(10 ** 10000) ** 10000` was within the exponent cap and ~15 minutes of one core). Lowered from 2^24 at `db4e905` (T091 AL6): `(10**1000)**4000`, 13 M bits, took 15 s; one 2^20-bit product is about half a second, and `limits.seconds` bounds a chain of them ([ABIO Env](ABIO%20Env.md)). ^max-pow-result-bits

**MIN_ROUND_NDIGITS**` = -int(MAX_INT_LITERAL_BITS / log2(10))` (`-315652`)
    The most negative `ndigits` `round` takes on an int (`c0094c7`, T091 AP4). ^min-round-ndigits

**MAX_MODPOW_WORK**` = 1 << 24`
    The cap on `bits(exp) × bits(mod)` for `pow(a, b, m)`, which does about `bits(b)` multiplications modulo `m`. ^max-modpow-work

**render_bound**`(value, limit: int) -> int`
    An upper estimate of `len(str(value))`, computed without building the text. Every occurrence of a shared list counts (rendering repeats it); a container already on the walk's path is a cycle, counted as `[...]`; the walk stops once the total passes `limit`, so it costs at most `limit` steps. Per element: separators and brackets, a string inside a container its `repr_bound` (`c0094c7`, T091 AP8), `4 × len` for bytes, an int's decimal digits, 32 for any other scalar; a dataclass walks its fields; any other object is rendered (its size was bounded where it was built). ^render-bound

**repr_bound**`(text: str) -> int`
    An upper bound on `len(repr(text))` without building it: a printable string is its length + 2 quotes + one escape per backslash or quote; any other is charged 10 characters per character (`'\U000e0000'`) + 2 (`c0094c7`, T091 AP8). ^repr-bound

**element_bound**`(value, limit: int) -> int`
    The elements a deep comparison of `value` can visit, capped at `limit + 1`; a scalar is 1. Deep means any `Mapping`, `Set` or `Sequence` — subclasses included (`88a1cf6`, T091 AR1: an exact-type test read a `Call`'s `FrozenKwargs` as a leaf, so an alias bomb under any `!head {…}` counted one node and a 611-byte file hung `--dry`) — or a dataclass value; text, `bytes`, `range` and `UserString` are leaves (`_FLAT_SEQUENCES`; `UserString` since `baf9fb9`, T091 AT4, because its items are fresh `UserString`s). `render_bound` uses the same test. Every occurrence of a shared container counts — the comparison repeats it — but each distinct container is walked once, its size memoized by identity, so the bound costs the distinct structure; a container on the current path is a cycle and adds nothing (`c0094c7`, T091 AP3). The walk also counts the containers it enters and returns `limit + 1` once that count passes `limit`, so the bound is total even when no identity repeats (`baf9fb9`, T091 AT4: a sequence whose items are fresh instances of itself walked forever). Also the expanded size of a parsed YAML document (`MAX_DOCUMENT_NODES`, [ABIO YamlTags](ABIO%20YamlTags.md)). ^element-bound

**charge_render**`(value, ctx, what: str) -> None`
    Charges `len(value)` for text, else `render_bound(value, remaining budget + 1)`, before the caller renders. ^charge-render

**charge_hash**`(keys: Iterable, limits, path: str, what: str) -> None`
    Charges hashing `keys` before the container that hashes them is built or looked up: when any key is deep, `limits.charge(element_bound(deep keys, remaining entities + 1))`, then the clock ticks; flat keys charge nothing. A tuple's hash is not cached, so hashing a deep one walks every occurrence of every element — a chain of `(p, p)` pairs is 2^depth in one C call the clock cannot interrupt (`baf9fb9`, T091 AT2). Called by `op:set`, `dict`, `op:item`, `op:method` on a mapping or set, and [ABIO Interp](ABIO%20Interp.md)'s `each(key=)`. ^charge-hash

**flatten_iter**`(xs) -> list`
    A plain Python helper, not a head. ^flatten-iter




# Heads Semantics

## Draws
A distribution head declares `ctx` and so receives the node's context; `ctx.rng` builds a fresh generator from the node's seed on every read. Two draws at different paths are independent and two draws at one path are equal; a chained comparison binds a drawn middle operand once ([ABIO Parse](ABIO%20Parse.md)), so both comparisons read one sample.



## The meter's coverage
`limits.entities` (one million by default) bounds one producer and the running total of a session. The heads split by how they are bounded:

| Behaviour | Heads |
| --- | --- |
| Charged before hashing | `op:set` (`{…}` and set comprehensions), `dict`, `op:item`, `each(key=)`, a mapping or set method's arguments and their items: each deep key's `element_bound`, then a clock tick |
| Charged before building | `range`, `list`, `sorted`, `reversed`, `zip`, `sum`, `max`, `min` (sized inputs; container items also `element_bound × log2 n`), `str`, `op:add`, `op:mul` on a sequence, `op:flatten`, `op:fstr`, `op:fmt`, `op:mod` on text, `op:method`, `op:eq` … `op:notin` on containers |
| Bounded otherwise | `op:pow` and `pow` by name (exponent and result bits; with a modulus, modulus bits and exponent × modulus bits), `op:mul` on two ints (result bits), `int` and an int method's result (result bits), integer `op:mod` and `op:floordiv` (operand bits), `round` (`MIN_ROUND_NDIGITS`) |
| Not charged | `op:is`, `op:isnot`; hashing a flat key (a string or bytes, linear in a length already charged where it was built; an int, at most 2^20 bits) |
| Refused by name | `str.format` / `format_map` (a format field walks attributes outside the allowlist — use an f-string), the in-place methods; `bytes` / `bytearray` are not heads |

M48.5 and T051 box 4 closed the first rows' original members; T088 (`c90ce0d`) added `pow` by name, `op:mod`, `op:method` and the `op:fmt` width, and moved `op:flatten`/`op:fstr` ahead of the build; T091 AH (`5d578ec`) added `int.to_bytes` and a container method's sized arguments. T091 AL (`db4e905`) moved `str` from the third row to the first, sized every rendered value by `render_bound` rather than by rendering it, and capped `int * int` and the three-argument `pow`. T091 AP (`c0094c7`) charged container comparisons, `in`, ordering of container items and `list.index`/`count` by `element_bound`, and bit-capped `int`, `round`, int methods, `//` and integer `%`, emptying the old *Not bounded* row. T091 AT (`baf9fb9`) moved `op:set` and `dict` out of the third row into the new hashing row and charged `op:item`, a mapping or set method's arguments and `each(key=)` the same way. The `heads.py` module docstring carries the full charge table. The *Not charged* row builds no more than an input that was already charged.



## Raw exceptions
The interpreter calls every head body — function, special form or expander — through `interp._guard_raw` ([ABIO Interp](ABIO%20Interp.md)): an `ExprError` or `GuardViolation` passes through, a `RecursionError` becomes `<head>: evaluation too deep (Python recursion limit)`, and any other exception becomes an `ExprError` at the node reading `<head>: <Kind>: <message>` (the kind omitted for a `TypeError`). Since `db4e905` (T091 AL7) that covers every `Exception`, not only `TypeError` / `ValueError` / `ArithmeticError` — `'a'.encode('bogus')`'s `LookupError` and a drafter's `KeyError` were reaching callers untyped.




# BRIEF
- 2026-10-28 — written as an ABIO module doc (T084) from the source at alienbio HEAD `c67f052` (read with `git show`). Run against an export of that tree: `pow(3, 2000000)` returned a 3,169,926-bit integer in 0.26 s where `3 ** 2000000` refused; `'%050000000d' % 1` and `'a'.ljust(50000000)` each returned 50 million characters under the default cap; `b: !x a.clear()` emptied the mapping bound at `a`. Not run: the large `op:fmt` width (the order is read from the code). Findings filed on T088.
- 2026-10-28 — refreshed against `0eb23e5`: `pow` by name is `op:pow`'s capped function, `op:mod` on text, `op:fmt` widths and `op:method` charge a bound before they build, in-place methods refuse, `op:flatten`/`op:fstr` charge before the join (`c90ce0d`); new `op:mod` block, the meter table and the figure's unmetered box rewritten.
- 2026-10-29 — refreshed for `dc92971` (T091 C4) and `db300c9` (F6): `op:method` bounds `translate` by the table's longest value, the case methods at 3n, `encode` at 10n (100n with `namereplace`), `decode` at 4n and `hex`, so a 27-million-character `translate` refuses; `op:mod` charges 10× for `%r`/`%a`, the `%(key)` forms included. Figure still true.
- 2026-10-30 — refreshed for `5c08bc8` (T091 AG1) and `5d578ec` (AH): `op:attr` and `op:method` judge the receiver's type through [ABIO Access](ABIO%20Access.md) — methods only on plain data, a mapping-held callable through `check_callable`; `int.to_bytes(n)` charges `n` and a container method its sized arguments before it runs; `str.format`/`format_map` refused by name. Figure still true.
- 2026-10-29 — refreshed for `fab20be` (T091 K F6): `op:mod`'s repr charge also catches the `h`/`l`/`L` length modifiers (`%la`, `%hr`).
- 2026-10-30 — refreshed for `db4e905` (T091 AL5–AL7): `str` is a metered head; `op:fmt`, `op:fstr` and `op:mod` charge `render_bound` before rendering; `int * int` and `**` capped at `MAX_POW_RESULT_BITS = 2^20` (was 2^24), three-argument `pow` by `MAX_MODPOW_WORK`; every head body passes `interp._guard_raw`. New blocks `render_bound`, `charge_render`, `MAX_MODPOW_WORK`; figure's `str`, metered-operator and cap labels updated.
- 2026-10-30 — refreshed for `c0094c7` (T091 AP3, AP4, AP8) and `df0bc6c` (AP1): comparisons and `in` on containers, `sorted`/`max`/`min` over container items and `list.index`/`count` charged by `element_bound`; `int`, `round` (`MIN_ROUND_NDIGITS`), int method results, `//` and integer `%` bit-capped; `MAX_POW_RESULT_BITS` is `parse.MAX_INT_LITERAL_BITS`; `repr_bound` charges `!r`/`!a` and strings inside containers; a mapping-held function's result passes `access.check_returned`. New blocks `int`, `round`, `op:floordiv`, `op:is`, `MIN_ROUND_NDIGITS`, `repr_bound`, `element_bound`; figure's plain-math, operator, unmetered and cap labels updated.
- 2026-11-05 — refreshed for `88a1cf6` (T091 AR1): `element_bound` and `render_bound` see through every `Mapping`, `Set` and `Sequence` subclass (`FrozenKwargs`, tagged mappings); text and `range` stay leaves. Figure still true.
- 2026-11-05 — refreshed for `baf9fb9` (T091 AT2, AT4): new `charge_hash`; `op:set`, `dict` (now its own metered head), `op:item`, `op:method` on a mapping or set and `each(key=)` charge a deep key's hash and tick the clock; `x in` any `Mapping`/`Set` charges `x`; `element_bound` is total and `UserString` is text; § The meter's coverage gains the hashing row and its *Not charged* row now reads as the docstring's. Its *a hash a container caches (`dict(d)`)* clause was left out: `_dict` charges a mapping argument's deep keys, so `dict(d)` is charged. Figure corrected the same day: the old *unmetered ‡* box is *hashed keys* (`op:set · dict · m[k]`), `dict` left the plain math heads, and the legend names `op:is`/`op:isnot` as the only uncharged operators.
- 2026-12-11 — refreshed for `c9ab6f0` (row 1429): `lognormal` draws through `infra.draws.lognormal_draw` (platform-exact); `normal`/`uniform` name the `infra.draws` functions and their numpy-matching refusals; `poisson`/`exponential` are pinned across platforms. Figure still true.
