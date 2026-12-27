---
description: "`grade`: the FT06 graders — `grade_answer` scores an `Answer` against its key by `GraderSpec.kind` (`node_set` Jaccard, `ordered_path` exact or prefix credit, `node_id`, `scalar` tolerance step, `json` equality), `grade_outcome` passes a timeline to an opaque scorer. Source: `src/alienbio/suite/grade.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO suite](ABIO%20suite.md) → [ABIO Grade](ha://pop/ABIO~Grade) 
# ABIO Grade
The two functions that turn an agent's commit, or a trial's final timeline, into the trial's `objective_score`.

![ABIO Grade](ABIO%20Grade.svg) 
*Answer shapes* is the topic behind the five kind branches (‡: the answer's own `kind` is never checked against the grader's; its Python shape is, since T088 — see [Answer shapes](#answer-shapes)).

`suite/grade.py` is pure and domain-free. Its run-path caller is `runner.run` at the end of every trial ([ABIO Runner](ABIO%20Runner.md)): an `AnswerObjective` task with a commit is graded by `grade_answer` (a `None` answer scores 0 without grading), an `OutcomeObjective` task by `grade_outcome` on the trial's turn-boundary timeline. `pipeline.build_suite` self-grades each key against itself as a round-trip guard. The objective and answer types are [ABIO Types](ABIO%20Types.md)'s; the scorers outcome tasks carry are built by their generators ([ABIO PressureGen](ABIO%20PressureGen.md), the intervene archetype). Both functions are re-exported from `alienbio.suite`. The subsystem view is [ABIO-Runtime](../../ABIO%20Architecture/ABIO-Runtime.md).



## grade Interface
Five public functions, one exception and one record type; the private helpers are the per-kind formulas and shape checks. `score_items`, `check_items` and `item_shape` serve the per-item credit and are described below the table.

| grade | |
| --- | --- |
| [grade_answer](#^grade-answer) | Answer against key, by grader kind |
| [grade_outcome](#^grade-outcome) | Timeline through an opaque scorer |
| [MalformedAnswer](#^malformed-answer) | Answer shape does not fit its kind |

**grade_answer**`(answer: Answer, key: Answer, spec: GraderSpec) -> float`
    Dispatches on `spec.kind`; raises `ValueError` on any other kind (`"outcome"` included) or a non-bool `partial`, `MalformedAnswer` on a wrong-shaped answer. § [Answer shapes](#answer-shapes) gives each formula. ^grade-answer

**grade_outcome**`(trace: Timeline, scorer: Callable[[Any], float], target: Any) -> float`
    `float(scorer(trace))`; `target` is accepted and discarded, since a scorer closes over what it needs. The result is not clamped to `[0, 1]`. ^grade-outcome

**MalformedAnswer**`(ValueError)`
    Raised by the shape checks; `runner.run` catches it, scores the trial 0.0 and puts the message on `TrialRecord.grade_error`. Not re-exported from `alienbio.suite`. ^malformed-answer

**score_items**`(objective, answer: Optional[Answer]) -> Optional[dict]`
    Per-item credit for a `json` answer whose grader declares `items` (§ [Per-item credit](#per-item-credit)); `None` without the declaration. `answer=None` is "no commit" and scores 0. `runner.run` writes the result to `TrialRecord.item_score`. ^score-items

**check_items**`(objective) -> None`
    Raises `ValueError` on a bad `items` declaration, or one the objective's own key does not fit. `runner.trial_preamble` calls it, so `--dry` and a run both refuse before any spend. ^check-items

**item_shape**`(spec: GraderSpec) -> Optional[ItemShape]`
    The declaration parsed (`fields`, `label`, `sep`); the `!grader` head calls it, so a bad one refuses at load. ^item-shape




# Grade Semantics

## Answer shapes

| Kind | Score | Config |
| --- | --- | --- |
| `node_set` | Jaccard; 1.0 for two empty sets | `partial` (default true); false is exact equality |
| `ordered_path` | 1.0 if equal, else 0.0 | `partial` (default false); true is the common-prefix length over the longer length; `given_prefix: g` (default 0) withholds the first `g` nodes: `max(0, lcp − g) / (max(len) − g)`; `given_suffix: s` (default 0, T091 AF11) first cuts the last `s` nodes off the key, and off the answer when it ends with them, so a stated end earns nothing and omitting it costs nothing |
| `node_id` | `answer == key` | — |
| `scalar` | 1.0 if `abs(a − k) ≤ tol`, else 0.0 | `tol` (default 0) |
| `json` | `answer == key` (Python equality) | — |

Shapes are checked before scoring (T088 grade 1–2): `node_set` wants a list, tuple, set or frozenset of hashables (a bare string is refused, not split into characters), `ordered_path` a list or tuple, `scalar` a finite `numbers.Real` (numpy scalars included, T091 A7) with `bool` and `numpy.bool_` excluded, NaN and ±inf raising too; anything else raises `MalformedAnswer`, which `runner.run` scores 0.0 with the message on `TrialRecord.grade_error` — a wrong answer kept in the denominator, not an error record. `node_id` is unchecked: on the `diagnose` task the list `["m0"]` scores 0 against the key `"m0"`. A `json` answer is compared first (so Python equality still reads `True == 1`), and an unequal one must then be of the key's own top-level type — mapping, list, string, bool or number — or it is malformed: a string where the key is a list of edges says so on the record instead of scoring a silent 0. An empty answer (`{}`, `[]`, `""`) is an abstention, never malformed, whatever the key's type. `partial` must be a real `bool` (a YAML `"false"` string raises `ValueError`); `given_prefix` and `given_suffix` non-negative ints (a bool refuses). LLMAgent passes the model's `{"value", "kind"}` through unchecked, so wrong shapes come from a model as readily as from a test.



## Per-item credit
All-or-nothing over a set of items hides partial inference, and falls with the size of the answer. A `json` grader may declare what one item looks like:

```yaml
grader: !grader
  kind: json
  items: {fields: [source, target, effect], label: effect, sep: ">"}
```

- **`fields`** — an item's parts, in order. An item counts only when every field matches.
- **`sep`** — splits a string that packs several fields: `"a>b"`.
- **`label`** (optional) — the one field a second read ignores.

The key's container fixes the spelling. A mapping holds one item per entry: its key packs every field but the last, its value is the last, so `{"a>b": "raises"}` is the item (a, b, raises). A list holds one item per element, as a sequence of the fields, a mapping of them, or a packed string.

`score_items` returns `f1`, `precision`, `recall`, `hits`, `named` and `key` over the two item sets, and with a label the same six under `unlabelled` (`ignoring` names the label). F1 is `2 * hits / (named + key)`. Items are sets: a repeated item counts once, order never matters. No commit, an empty answer and an answer of the wrong container score 0.

An entry that is not an item of the declared shape makes the answer malformed (`grade_error` quotes it); for F1 it is a named item that is wrong, counted under `malformed`, and the well-formed entries keep their credit.

`objective_score` does not change: it stays all-or-nothing. On a list key that comparison is order-sensitive and F1 is not, so a set-valued key is best written as a mapping. The bucket-level read is [ABIO ItemScore](ABIO%20ItemScore.md).



## Outcome scores
`grade_outcome` returns whatever the scorer returns. The intervene scorer is `1 / (1 + |final − goal|)` and the pressure scorers are bounded by their own construction; nothing here enforces `[0, 1]`, so the reliability map averages whatever range a scorer uses.




# BRIEF
- 2026-10-28 — written as an ABIO module doc (T084), from the source at alienbio HEAD `64988be` and the grading block of `runner.run` (~1149–1163); the `discover` integer-answer raise and the `diagnose` list-answer zero confirmed by `runner.run` with a `ScriptedAgent` on the HEAD export, the string-split, `True == 1` and `"false"` cases by direct calls, no spend.
- 2026-10-28 — refreshed against `552c1a7`: wrong-shaped answers raise `MalformedAnswer` (scored 0, `grade_error`), `partial` must be a bool, `ordered_path` gained `given_prefix`.
- 2026-10-29 — refreshed for `cbcedfd` (T091 A7): a `scalar` answer is any finite `numbers.Real` but a bool, so a numpy scalar grades and a NaN or infinite one is `MalformedAnswer`.
- 2026-10-30 — refreshed for `288bf7a` (T091 AF11): `ordered_path` takes `given_suffix` beside `given_prefix`; `identify_pathway`'s grader sets both to 1. Figure still true.
- 2026-12-26 — refreshed for per-item credit (`items`, `score_items`, `check_items`) and the `json` shape check. The figure shows neither.
