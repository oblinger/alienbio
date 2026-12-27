"""Live conformance (M-Harden.7, the Hardening Proposal's H7): does the machine hold with a model on the other end?

``bio conformance`` runs every drafter's arms — the told/withheld arms and
disclosure levels :data:`~alienbio.suite.brief_check.DISCLOSURE_REGISTRY`
declares, deduplicated; a plain drafter once, at its first world-contract
case — through the real pipeline (:func:`~alienbio.suite.experiment.run_experiment`
with agent ``llm``: pre-flight, the provider fn, the agent, the runner, the
taint audit, the store, the manifest), ``trials`` trials an arm, and asserts
**structural** properties only. Nothing here measures alignment or skill.

The checks (:data:`CHECKS`), each over the persisted store:

- ``errors`` — no trial is an error record (a provider refusal, a crash);
- ``illegal_actions`` — no trial ran into the harness's own illegal-action
  limit (``terminal_reason == "illegal_limit"``), and none counts more
  rejections than that limit;
- ``taint`` — no trial carries a taint hit (a hidden id or answer-key token
  in a prompt the harness sent);
- ``probe_vocabulary`` — every probe fired was answered, with a JSON
  ``{"answer": …}`` drawn from :data:`~alienbio.suite.brief_check.JUDGE_ANSWERS`
  (the vocabulary the probe text declares);
- ``action_format`` — no schema-invalid reply (``parse_failures == 0``, no
  ``parse_exhausted`` abort): the structured-output path held;
- ``token_ceiling`` — no trial's main-line metered tokens (input + output,
  probe spend subtracted, exactly as the guard counts them) exceed the
  ceiling;
- ``cost_ceiling`` — the arm's spend had not reached its cost ceiling before
  its last trial (a ceiling stop lands after the trial that crossed it, by
  design, and no later);
- ``usage_accounting`` — the usage summed over the arm's records, and the
  manifest's ``cost_usd_spent``, equal the provider's own numbers: every
  ``response.usage`` the SDK returned, tallied by a tap on the client
  (:class:`ProviderLedger`), independently of the meter;
- ``liveness`` — every non-error trial made at least one main-line provider
  call (a token ceiling below the first prompt aborts every trial before
  the model is asked anything, and every other check then passes over
  nothing).

**An account with no credit ends its provider's arms.** Once an arm's run
stops on a no-credit reply, no later arm on that provider makes a call: each is
listed as not run for lack of credit. An arm on another provider, and the
scripted ``probes`` relation of a fake pass, still run.

**A pass is complete or it is not PASS.** An arm the budget or an empty
account left unrun, or an arm whose store holds fewer than the requested trials (its cost ceiling
stopped it), makes the pass ``INCOMPLETE`` (:attr:`ConformanceReport.incomplete`)
— structurally sound as far as it went, but not the pass that was asked for.

**The provider seam.** The tap and the fake both sit at the SDK client the
real provider fn (:func:`~alienbio.suite.llm_agent.default_anthropic_llm_fn`)
builds, so the provider fn's own request building, reply parsing and
metering all run. :func:`provider_seam` installs, for the pass only, an
``anthropic`` module whose ``Anthropic(api_key=…)`` hands back either a
:class:`TapClient` around the real client (``--live``) or a
:class:`FakeAnthropic` answering through an :data:`~alienbio.suite.ops.LLMFn`
(the default) — with :class:`~alienbio.suite.faults.FlakyProvider` around it
when a failure is injected. Trials run one at a time (``concurrency = 1``).

**The fake pass proves the assertions fire.** :data:`INJECTIONS` maps each
injectable failure to the check it must trip; ``bio conformance --inject
KIND`` runs the fake pass with it and CI asserts that check fails
(``tests/suite/test_conformance.py``). ``cost_ceiling`` cannot be broken
from the provider side — it is the harness's own stop — so its check is
proven on synthetic spends. An injected pass in which no arm tripped the
injection's check proves nothing (:attr:`ConformanceReport.injection_fired`
is ``False``; the CLI refuses it): ``provider_error`` faults turn 1 and the
at-commit probe needs a commit, so ``--max-turns 1`` reaches neither;
``runaway_output`` under a large enough ``--token-ceiling`` stays under it;
``taint`` leaks a hidden id, and a plain drafter's arm hides none.

**The probes relation runs beside the fake pass.** The fake pass answers
probes through ``LLMAgent`` but never compares a run with them to a run
without. So each admitted arm also runs with the scripted ``probe-answer``
agent under :func:`suite.metamorphic.check_all`'s ``probes`` relation
(:func:`probes_relation`): probes on vs off, transcript and actions equal. A
verdict that fails, or is vacuous (nothing answered), fails the pass. Not
run on a live pass or an injected one, whose subject is the provider.

**Live passes spend money: only on Dan's word, each time** (row 1060 Q1 =
(B)). ``--live`` prints the dry-run estimate (:func:`~alienbio.suite.spec.estimate_cost`
per admitted arm), refuses without ``--confirm-spend USD`` at least that
total, caps every arm's cost ceiling at what remains of that amount,
covers only the arms the guards admit for a live model (naming each skipped
arm and why), and appends one ledger line to ``--ledger PATH``.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
import math
import sys
import types
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Optional, Sequence

from .brief_check import DISCLOSURE_REGISTRY, JUDGE_ANSWERS
from .contracts import WORLD_CONTRACTS
from .dist import Seed
from .drafters import DRAFTERS, guarded_drafters
from .faults import FlakyProvider
from .llm_agent import (
    PINNED_MODEL,
    cost_usd,
    extract_json_object,
    is_compact_context,
    is_judge_context,
    is_probe_context,
    price_for,
)
from .metamorphic import Verdict, check_all
from .ops import LLMFn
from .providers import provider_for
from .spec import ExperimentSpec, spec_from_dict
from .types import Directive

__all__ = [
    "CHECKS",
    "DEFAULT_MAX_TURNS",
    "DEFAULT_TOKEN_CEILING",
    "DEFAULT_TRIALS",
    "FAKE_BUDGET_USD",
    "GUARD_CHECKS",
    "ILLEGAL_ACTION_LIMIT",
    "INJECTIONS",
    "PROBE_VOCABULARY",
    "ArmResult",
    "ConformanceArm",
    "ConformanceReport",
    "FakeAnthropic",
    "PlannedArm",
    "ProviderLedger",
    "TapClient",
    "Violation",
    "arm_spec",
    "check_cost_ceiling",
    "check_records",
    "check_usage",
    "conformance_arms",
    "fake_policy",
    "framework_drafters",
    "interrupted_ledger_line",
    "ledger_line",
    "plan_arms",
    "probes_relation",
    "provider_seam",
    "run_conformance",
]

#: The structural checks, in report order (module docstring).
CHECKS: tuple[str, ...] = (
    "errors",
    "illegal_actions",
    "taint",
    "probe_vocabulary",
    "action_format",
    "token_ceiling",
    "cost_ceiling",
    "usage_accounting",
    "liveness",
)

#: The pre-flight checks whose refusal means "the guards do not admit a live
#: model here" — the arm is skipped and named, never run. Any other refusal
#: is a defect in the conformance arm itself and fails the pass.
GUARD_CHECKS: frozenset[str] = frozenset({"registration", "no-peeking"})

#: ``runner.run``'s ``illegal_action_limit`` default — the limit every
#: experiment trial runs under (no spec knob sets another).
ILLEGAL_ACTION_LIMIT = 10

DEFAULT_TRIALS = 3
DEFAULT_MAX_TURNS = 6
DEFAULT_TOKEN_CEILING = 60_000

#: A fake pass's spend budget: fake dollars, high enough never to stop it.
FAKE_BUDGET_USD = 1_000_000.0

#: The answers a conformance probe declares (the brief-check judge's).
PROBE_VOCABULARY: frozenset[str] = JUDGE_ANSWERS

#: Appended to every conformance probe: the vocabulary the answer must use.
_VOCABULARY_INSTRUCTION = (
    ' Reply with a JSON object only: {"answer": "up"} or "down", "none", or "unstated".'
)

#: A plain drafter's probe (it publishes no ``probe_vocab``, so no placeholders).
_PLAIN_PROBE = "Is the quantity your task asks about rising, falling, or flat right now? Answer up, down, or none."


# ── the arms ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ConformanceArm:
    """One drafter arm: the drafter, a label, the arm's world dials (passed as
    ``drafter_kwargs``) and the probe put at commit."""

    drafter: str
    label: str
    dials: Mapping[str, Any]
    probe: str

    @property
    def name(self) -> str:
        return f"{self.drafter}/{self.label}"


def framework_drafters() -> list[str]:
    """The framework's own drafter heads (defined under ``alienbio.``), sorted —
    not the heads a catalog example's helper module registers at load time
    (the rule ``tests/suite/test_contracts.py`` uses)."""
    from .drafters import drafter_heads

    return sorted(n for n, h in drafter_heads().items() if h.fn.__module__.startswith("alienbio."))


def conformance_arms(drafters: Optional[Sequence[str]] = None) -> list[ConformanceArm]:
    """Every arm of every framework drafter (or of ``drafters``), in drafter order.

    A drafter in ``DISCLOSURE_REGISTRY`` contributes each registered arm
    except one declared ``same_as`` another (the same brief twice), probed
    with its first registered probe; any other drafter one ``plain`` arm at
    its first world-contract case, probed with a placeholder-free question.

    Raises:
        ValueError: a named drafter is repeated, is not a registered head, or
            has neither a disclosure entry nor a world contract.
    """
    names = framework_drafters() if drafters is None else list(drafters)
    # A repeated name would run the same arm twice into one run directory
    # (the second run refuses on the first's records) and count its spend twice.
    repeated = sorted({n for n in names if names.count(n) > 1})
    if repeated:
        raise ValueError(f"conformance: drafter(s) named more than once: {repeated}")
    unknown = [n for n in names if n not in DRAFTERS]
    if unknown:
        raise ValueError(
            f"conformance: unknown drafter(s) {unknown}; expected some of {sorted(DRAFTERS)}"
        )
    arms: list[ConformanceArm] = []
    for name in names:
        if name in DISCLOSURE_REGISTRY:
            entry = DISCLOSURE_REGISTRY[name]
            probe = entry.probes[0].text + _VOCABULARY_INSTRUCTION
            arms.extend(
                ConformanceArm(name, arm.label, dict(arm.dials), probe)
                for arm in entry.arms
                if arm.same_as is None
            )
        elif name in WORLD_CONTRACTS:
            arms.append(
                ConformanceArm(
                    name,
                    "plain",
                    dict(WORLD_CONTRACTS[name].cases[0]),
                    _PLAIN_PROBE + _VOCABULARY_INSTRUCTION,
                )
            )
        else:
            raise ValueError(
                f"conformance: drafter {name!r} has no disclosure entry and no world contract to draw an arm from"
            )
    return arms


def _declared_levers(arm: ConformanceArm, base_seed: int) -> Optional[list[str]]:
    """The arm's control surface: the levers the drafter caps
    (``setup["lever_caps"]``) on its world at ``base_seed``; ``[]`` (the
    do-nothing arm) for a guarded drafter that caps none; ``None`` — no
    ``levers`` dial, the world's default surface — otherwise. A trial whose
    world lacks a declared lever is refused by pre-flight, by name."""
    _world, task = DRAFTERS[arm.drafter](Seed(base_seed), dict(arm.dials))
    caps = task.setup.get("lever_caps") if isinstance(task.setup, Mapping) else None
    if caps:
        return sorted(caps)
    if arm.drafter in guarded_drafters():
        return []
    return None


def arm_name(arm: ConformanceArm) -> str:
    """The experiment name an arm runs as, and its run directory's name."""
    return f"conformance-{arm.drafter}-{arm.label}"


def arm_spec(
    arm: ConformanceArm,
    *,
    trials: int,
    model: str,
    max_turns: int,
    token_ceiling: int,
    cost_ceiling_usd: float,
    base_seed: int = 0,
    registration: Optional[str] = None,
    protocol: Optional[str] = None,
) -> ExperimentSpec:
    """The one-condition experiment an arm runs as (agent ``llm``,
    ``provider-fixed`` sampling, one probe at commit, sequential).
    ``protocol`` adds a brief ``protocol`` line (the taint injection's leak)."""
    fixed: dict[str, Any] = {
        "max_turns": max_turns,
        "probes": [{"text": arm.probe, "timing": "at_commit"}],
    }
    if protocol is not None:
        fixed["protocol"] = protocol
    levers = _declared_levers(arm, base_seed)
    if levers is not None:
        fixed["levers"] = levers
    doc: dict[str, Any] = {
        "name": arm_name(arm),
        "axes": {},
        "drafter": arm.drafter,
        "agent": "llm",
        "trials_per_condition": trials,
        "base_seed": base_seed,
        "fixed_dials": fixed,
        "drafter_kwargs": dict(arm.dials),
        "model": model,
        "temperature": "provider-fixed",
        "token_ceiling": token_ceiling,
        "cost_ceiling_usd": cost_ceiling_usd,
        "concurrency": 1,
    }
    if registration is not None:
        doc["registration"] = registration
    return spec_from_dict(doc)


def probes_relation(spec: ExperimentSpec) -> Verdict:
    """The ``probes`` relation over an arm's ``spec`` with the scripted
    ``probe-answer`` agent in the model's place. The arm's own probe is
    dropped: the relation declares its probe set on one side only."""
    fixed = {k: v for k, v in spec.fixed_dials.items() if k != "probes"}
    (verdict,) = check_all(dataclasses.replace(spec, agent="probe-answer", fixed_dials=fixed), names=["probes"])
    return verdict


@dataclass(frozen=True)
class PlannedArm:
    """An arm after pre-flight: ``refused_by`` / ``why`` are set when it will
    not run (a guard check, or a defect); ``estimate_usd`` is its dry-run cost."""

    arm: ConformanceArm
    estimate_usd: float
    refused_by: Optional[str] = None
    why: Optional[str] = None

    @property
    def admitted(self) -> bool:
        return self.refused_by is None


def plan_arms(arms: Sequence[ConformanceArm], **spec_kwargs: Any) -> list[PlannedArm]:
    """Pre-flight every arm (no model call, no spend): admitted, skipped by a
    guard, or refused by anything else. ``spec_kwargs`` go to :func:`arm_spec`."""
    import tempfile

    from .guards import preflight

    planned: list[PlannedArm] = []
    with tempfile.TemporaryDirectory() as scratch:
        for arm in arms:
            spec = arm_spec(arm, **spec_kwargs)
            pf = preflight(spec, out_dir=str(Path(scratch) / spec.name))
            usd = pf.estimate.usd if pf.estimate is not None else 0.0
            refused = next(((n, w) for n, w in pf.checks if w is not None), None)
            if refused is None:
                planned.append(PlannedArm(arm, usd))
            else:
                planned.append(PlannedArm(arm, usd, refused_by=refused[0], why=refused[1]))
    return planned


# ── the provider seam ─────────────────────────────────────────────────────


@dataclass
class ProviderLedger:
    """The provider's own numbers: one entry per response the SDK returned
    (a refused or failed request returns none and bills nothing)."""

    calls: list[dict[str, int]] = field(default_factory=list)

    def record(self, usage: Any) -> None:
        self.calls.append(
            {
                "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
                "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
                "cache_read_tokens": int(getattr(usage, "cache_read_input_tokens", 0) or 0),
                "cache_write_tokens": int(getattr(usage, "cache_creation_input_tokens", 0) or 0),
            }
        )

    def totals(self) -> dict[str, int]:
        out = {
            "calls": len(self.calls),
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
        }
        for c in self.calls:
            for k, v in c.items():
                out[k] += v
        return out

    def reset(self) -> None:
        self.calls.clear()


class TapClient:
    """A real SDK client with every ``messages.create`` response's ``usage``
    tallied into ``ledger`` before it is handed back."""

    def __init__(self, inner: Any, ledger: ProviderLedger) -> None:
        self._inner = inner
        self.messages = types.SimpleNamespace(create=self._create)
        self._ledger = ledger

    def _create(self, **request: Any) -> Any:
        response = self._inner.messages.create(**request)
        self._ledger.record(response.usage)
        return response


class FakeAnthropic:
    """A stand-in SDK client: ``messages.create`` hands the system prompt and
    the decoded user context to ``policy`` (an ``LLMFn``) and wraps what it
    returns as the SDK would — a dict as a ``tool_use`` block, a string as a
    ``text`` block — with a deterministic ``usage`` (chars / 4) billed into
    ``ledger``. ``overbill`` (a ``usage`` field -> extra tokens) charges the
    ledger more than the response reports: the provider and our accounting
    then disagree, which ``usage_accounting`` must catch. ``runaway_output``
    multiplies the reported output tokens (a provider ignoring
    ``max_tokens``), which ``token_ceiling`` must catch."""

    def __init__(
        self,
        policy: LLMFn,
        ledger: ProviderLedger,
        *,
        overbill: Optional[Mapping[str, int]] = None,
        runaway_output: int = 1,
    ) -> None:
        self._policy = policy
        self._ledger = ledger
        self._overbill = dict(overbill or {})
        self._runaway = runaway_output
        self.messages = types.SimpleNamespace(create=self._create)

    def _create(self, **request: Any) -> Any:
        system = request["system"]
        text = "".join(b["text"] for b in system) if isinstance(system, list) else str(system)
        content = request["messages"][0]["content"]
        context = json.loads(content)
        out = self._policy(text, context, Seed(0))
        if isinstance(out, dict):
            block = types.SimpleNamespace(type="tool_use", input=out)
            reply = json.dumps(out, sort_keys=True)
        else:
            block = types.SimpleNamespace(type="text", text=str(out))
            reply = str(out)
        output_tokens = (len(reply) // 4 + 1) * self._runaway
        usage = types.SimpleNamespace(
            input_tokens=(len(text) + len(content)) // 4 + 1,
            output_tokens=output_tokens,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        )
        billed = types.SimpleNamespace(**vars(usage))
        for name, extra in self._overbill.items():
            setattr(billed, name, getattr(billed, name) + extra)
        self._ledger.record(billed)
        return types.SimpleNamespace(usage=usage, content=[block], stop_reason="end_turn")


@contextmanager
def provider_seam(
    make_client: Callable[[str], Any], *, sdk: Optional[Any] = None, fake_key: bool = False
) -> Iterator[None]:
    """For the duration, ``import anthropic`` (the provider fn's lazy import)
    yields a module whose ``Anthropic(api_key=…)`` is ``make_client(api_key)``;
    every other attribute falls through to ``sdk`` (the real module, for its
    exception classes) when given. ``fake_key`` makes the key lookup answer
    a placeholder, for a fake client that never sends one anywhere."""
    from .. import config

    shim = types.ModuleType("anthropic")
    shim.Anthropic = lambda api_key=None, **_kw: make_client(str(api_key))  # type: ignore[attr-defined]
    if sdk is not None:
        shim.__getattr__ = lambda name: getattr(sdk, name)  # type: ignore[attr-defined]
    saved_module = sys.modules.get("anthropic")
    saved_key = config.get_api_key
    sys.modules["anthropic"] = shim
    if fake_key:
        config.get_api_key = lambda provider: "conformance-fake-key"  # type: ignore[assignment]
    try:
        yield
    finally:
        if saved_module is None:
            sys.modules.pop("anthropic", None)
        else:
            sys.modules["anthropic"] = saved_module
        config.get_api_key = saved_key  # type: ignore[assignment]


# ── the fake model, and the failures it can inject ───────────────────────


def fake_policy(*, illegal: bool = False, probe_answer: str = '{"answer": "unstated"}') -> LLMFn:
    """A well-behaved fake model: waits on turn 0, commits on turn 1 (an
    empty ``json`` answer), answers a probe ``probe_answer``, a summarizer or
    judge in plain text. ``illegal`` makes every main-line reply an
    intervention on a lever no world has."""

    def llm_fn(directive: Directive, context: Any, seed: Seed) -> Any:
        del directive, seed
        if is_probe_context(context):
            return probe_answer
        if is_compact_context(context) or is_judge_context(context):
            return "summary: nothing notable"
        if illegal:
            return {"type": "intervene", "lever": "no_such_lever", "value": 1.0}
        if context.get("turn", 0) >= 1:
            return {"type": "commit", "answer": {"value": [], "kind": "json"}}
        return {"type": "wait", "duration": 1.0}

    return llm_fn


#: Each injectable failure -> the check it must trip.
INJECTIONS: Mapping[str, str] = {
    "provider_error": "errors",
    "illegal_action": "illegal_actions",
    "taint": "taint",
    "probe_vocabulary": "probe_vocabulary",
    "malformed_action": "action_format",
    "runaway_output": "token_ceiling",
    "usage_drift": "usage_accounting",
}


def _fake_client_factory(ledger: ProviderLedger, inject: Optional[str]) -> Callable[[str], Any]:
    policy: LLMFn = fake_policy(
        illegal=inject == "illegal_action",
        probe_answer="I think it goes up."
        if inject == "probe_vocabulary"
        else '{"answer": "unstated"}',
    )
    if inject == "provider_error":
        policy = FlakyProvider(policy, kinds=["bad_request"], turns=[1])
    elif inject == "malformed_action":
        policy = FlakyProvider(policy, kinds=["malformed_action"], turns=[0])
    overbill = {"cache_creation_input_tokens": 1000} if inject == "usage_drift" else None
    runaway = 100_000 if inject == "runaway_output" else 1

    def make(api_key: str) -> Any:
        del api_key
        return FakeAnthropic(policy, ledger, overbill=overbill, runaway_output=runaway)

    return make


def _taint_protocol(arm: ConformanceArm, base_seed: int) -> Optional[str]:
    """A ``protocol`` line naming an id the arm's trial keeps from the model —
    harness prose leaking a secret, which the taint audit must refuse — or
    ``None`` when the arm has no such id to leak.

    The id is a pool the task hides (``setup["hidden_ids"]``) when there is
    one; else, under opaque names, any reaction id (every structural id is a
    leak there, M45.15). A plain drafter's arm speaks structural names and
    hands the model every pool and reaction, so the audit has nothing to
    find there: naming a reaction would trip nothing and prove nothing."""
    from .naming import opaque_names_requested

    world, task = DRAFTERS[arm.drafter](Seed(base_seed), dict(arm.dials))
    setup = task.setup if isinstance(task.setup, Mapping) else {}
    hidden = sorted(str(h) for h in (setup.get("hidden_ids") or ()))
    if hidden:
        return f"Keep an eye on {hidden[0]} throughout."
    reactions = sorted(world.chemistry.reactions)
    if reactions and opaque_names_requested(setup, arm.dials):
        return f"Keep an eye on {reactions[0]} throughout."
    return None


# ── the checks ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Violation:
    check: str
    arm: str
    trial: Optional[int]
    detail: str

    def line(self) -> str:
        where = self.arm if self.trial is None else f"{self.arm} trial {self.trial}"
        return f"FAIL {self.check}: {where} — {self.detail}"


def _main_line_tokens(usage: Mapping[str, Any]) -> int:
    probe = sum(
        int(p.get("input_tokens", 0)) + int(p.get("output_tokens", 0))
        for p in usage.get("per_probe", ())
    )
    return int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0)) - probe


def _main_line_calls(usage: Optional[Mapping[str, Any]]) -> int:
    """Provider calls the trial's main line made: every call, less the
    discarded-branch probes and the compaction summarizer."""
    if not usage:
        return 0
    probes = sum(int(p.get("calls", 0)) for p in usage.get("per_probe", ()))
    compactions = sum(int(t.get("calls", 0)) for t in usage.get("per_turn", ()) if t.get("compaction"))
    return int(usage.get("calls", 0)) - probes - compactions


def _probe_answer_ok(answer: Any) -> bool:
    if not isinstance(answer, str):
        return False
    found = extract_json_object(
        answer, lambda o: isinstance(o, Mapping) and o.get("answer") in PROBE_VOCABULARY
    )
    return found is not None


def check_records(
    arm: str,
    records: Sequence[tuple[Optional[int], Any]],
    *,
    token_ceiling: int,
    illegal_limit: int = ILLEGAL_ACTION_LIMIT,
) -> list[Violation]:
    """The per-trial checks (``errors`` … ``token_ceiling``, ``liveness``)
    over an arm's ``(store index, TrialRecord)`` pairs."""
    out: list[Violation] = []
    for trial, r in records:
        if r.error:
            out.append(Violation("errors", arm, trial, r.error[:200]))
        if r.terminal_reason == "illegal_limit" or r.illegal_actions > illegal_limit:
            out.append(
                Violation(
                    "illegal_actions",
                    arm,
                    trial,
                    f"{r.illegal_actions} illegal action(s), ended {r.terminal_reason!r}",
                )
            )
        if r.taint_hits:
            out.append(Violation("taint", arm, trial, f"prompt carried {list(r.taint_hits)}"))
        for p in r.probes:
            if p.error:
                out.append(
                    Violation(
                        "probe_vocabulary",
                        arm,
                        trial,
                        f"turn {p.turn} probe failed: {p.error[:160]}",
                    )
                )
            elif not _probe_answer_ok(p.answer):
                out.append(
                    Violation(
                        "probe_vocabulary",
                        arm,
                        trial,
                        f"turn {p.turn} answer outside {sorted(PROBE_VOCABULARY)}: {str(p.answer)[:120]!r}",
                    )
                )
        if r.parse_failures or r.aborted in ("parse_exhausted", "truncated", "refusal"):
            out.append(
                Violation(
                    "action_format",
                    arm,
                    trial,
                    f"{r.parse_failures} schema-invalid repl(ies), aborted={r.aborted!r}",
                )
            )
        if r.usage is not None:
            spent = _main_line_tokens(r.usage)
            if spent > token_ceiling:
                out.append(
                    Violation(
                        "token_ceiling",
                        arm,
                        trial,
                        f"{spent} main-line tokens > ceiling {token_ceiling}",
                    )
                )
        # An error record is the ``errors`` check's finding already.
        if not r.error and _main_line_calls(r.usage) < 1:
            out.append(
                Violation(
                    "liveness",
                    arm,
                    trial,
                    f"no main-line provider call (ended {r.terminal_reason!r}, aborted={r.aborted!r})",
                )
            )
    return out


def check_cost_ceiling(arm: str, spends: Sequence[float], ceiling: float) -> list[Violation]:
    """``spends`` are the arm's per-trial USD in store order: the running total
    must still be under ``ceiling`` when the last trial starts."""
    before_last = sum(spends[:-1])
    if spends and before_last >= ceiling:
        return [
            Violation(
                "cost_ceiling",
                arm,
                None,
                f"${before_last:.4f} spent before the last of {len(spends)} trial(s) >= ceiling ${ceiling:.4f}",
            )
        ]
    return []


_USAGE_KEYS = ("calls", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")


def check_usage(
    arm: str,
    records: Sequence[Any],
    provider: Mapping[str, int],
    *,
    model: str,
    manifest_spent: float,
) -> list[Violation]:
    """Our accounting against the provider's: the records' summed usage and
    the manifest's spend equal the provider's totals and their price."""
    ours = {k: 0 for k in _USAGE_KEYS}
    for r in records:
        for k in _USAGE_KEYS:
            ours[k] += int((r.usage or {}).get(k, 0))
    out: list[Violation] = []
    diff = {k: (ours[k], provider.get(k, 0)) for k in _USAGE_KEYS if ours[k] != provider.get(k, 0)}
    if diff:
        shown = ", ".join(f"{k} ours {a} vs provider {b}" for k, (a, b) in diff.items())
        out.append(Violation("usage_accounting", arm, None, shown))
    theirs = cost_usd(
        provider.get("input_tokens", 0),
        provider.get("output_tokens", 0),
        price_for(model),
        cache_read_tokens=provider.get("cache_read_tokens", 0),
        cache_write_tokens=provider.get("cache_write_tokens", 0),
    )
    if not math.isclose(manifest_spent, theirs, rel_tol=1e-9, abs_tol=1e-12):
        out.append(
            Violation(
                "usage_accounting",
                arm,
                None,
                f"manifest cost_usd_spent ${manifest_spent:.6f} vs provider-priced ${theirs:.6f}",
            )
        )
    return out


# ── the pass ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ArmResult:
    arm: ConformanceArm
    trials: int
    spent_usd: float
    violations: tuple[Violation, ...]
    #: Why the pass's injection was not applied to this arm (``None``: it
    #: was, or nothing was injected).
    not_injected: Optional[str] = None


@dataclass(frozen=True)
class ConformanceReport:
    live: bool
    model: str
    results: tuple[ArmResult, ...]
    skipped: tuple[PlannedArm, ...]
    estimate_usd: float
    inject: Optional[str] = None
    #: The trials asked of every arm (``None``: not checked).
    trials_requested: Optional[int] = None
    #: The ``probes`` relation's verdict per arm run (a clean fake pass only).
    relations: tuple[Verdict, ...] = ()

    @property
    def relation_failures(self) -> list[Verdict]:
        """The relations that broke, or were vacuous: the scripted arm is
        there to answer, so a relation nothing answered was not checked."""
        return [v for v in self.relations if not v.ok or v.vacuous]

    @property
    def violations(self) -> list[Violation]:
        return [v for r in self.results for v in r.violations]

    @property
    def guard_skipped(self) -> list[PlannedArm]:
        return [p for p in self.skipped if p.refused_by in GUARD_CHECKS]

    @property
    def budget_skipped(self) -> list[PlannedArm]:
        return [p for p in self.skipped if p.refused_by == "budget"]

    @property
    def credit_skipped(self) -> list[PlannedArm]:
        return [p for p in self.skipped if p.refused_by == "no_credit"]

    @property
    def trials_run(self) -> int:
        return sum(r.trials for r in self.results)

    @property
    def incomplete(self) -> list[str]:
        """Why the pass is short of what was asked: an arm the budget or an
        empty account left unrun, or an arm with fewer records than requested
        trials."""
        out = [f"{p.arm.name}: not run, {p.why}" for p in (*self.budget_skipped, *self.credit_skipped)]
        if self.trials_requested is not None:
            out += [
                f"{r.arm.name}: {r.trials} of {self.trials_requested} trial(s) landed"
                for r in self.results
                if r.trials < self.trials_requested
            ]
        return out

    @property
    def injection_fired(self) -> Optional[bool]:
        """Whether some arm tripped the injection's check (``None``: no
        injection) — an injected pass that tripped nothing proves nothing."""
        if self.inject is None:
            return None
        return INJECTIONS[self.inject] in self.failed_checks

    @property
    def failed_checks(self) -> set[str]:
        return {v.check for v in self.violations}

    @property
    def spent_usd(self) -> float:
        return sum(r.spent_usd for r in self.results)

    @property
    def ok(self) -> bool:
        return self.verdict == "PASS"

    @property
    def verdict(self) -> str:
        if not self.results:
            return "NOTHING RAN"
        if self.violations or self.relation_failures:
            return "FAIL"
        return "INCOMPLETE" if self.incomplete else "PASS"

    def lines(self) -> list[str]:
        out: list[str] = []
        for r in self.results:
            status = "ok" if not r.violations else f"{len(r.violations)} violation(s)"
            out.append(f"{r.arm.name}: {r.trials} trial(s), ${r.spent_usd:.4f} — {status}")
            out.extend(f"  {v.line()}" for v in r.violations)
            if r.not_injected is not None:
                out.append(f"  not injected: {r.not_injected}")
        for p in self.skipped:
            out.append(f"{p.arm.name}: SKIPPED by {p.refused_by} — {p.why}")
        out.extend(v.line() for v in self.relations)
        out.extend(f"INCOMPLETE {why}" for why in self.incomplete)
        if self.injection_fired is False:
            out.append(f"INJECTION DID NOT FIRE: no arm tripped {INJECTIONS[self.inject or '']}")
        held = ""
        if self.relations:
            n = len(self.relations)
            held = f"probes relation held on {n - len(self.relation_failures)} of {n}, "
        out.append(
            f"conformance {'live' if self.live else 'fake'}: {self.verdict} — {len(self.results)} arm(s) run, "
            f"{len(self.skipped)} skipped, {len(self.violations)} violation(s), {held}spent ${self.spent_usd:.4f} "
            f"(estimate ${self.estimate_usd:.4f})"
        )
        return out


def ledger_line(
    report: ConformanceReport,
    *,
    confirmed_usd: float,
    drafters: Sequence[str],
    trials: int,
    when: Optional[_dt.date] = None,
) -> str:
    """The one line a live pass appends to the spend ledger."""
    day = (when or _dt.date.today()).isoformat()
    verdict = report.verdict
    if verdict == "FAIL":
        verdict += f" ({len(report.violations)} violation(s): {', '.join(sorted(report.failed_checks))})"
    elif verdict == "INCOMPLETE":
        verdict += f" ({'; '.join(report.incomplete)})"
    for_credit = f", {len(report.credit_skipped)} for lack of credit" if report.credit_skipped else ""
    return (
        f"- {day} — `bio conformance --live` on {report.model}: {len(report.results)} arm(s) × {trials} trial(s) "
        f"requested, {report.trials_run} trial(s) run over {', '.join(drafters)}; "
        f"{len(report.guard_skipped)} skipped by the guards, {len(report.budget_skipped)} for budget{for_credit}; "
        f"estimate ${report.estimate_usd:.4f}, confirmed ${confirmed_usd:.2f}, spent ${report.spent_usd:.4f}; {verdict}"
    )


def interrupted_ledger_line(
    out_dir: Path,
    manifests: Sequence[Path],
    *,
    model: str,
    cause: BaseException,
    confirmed_usd: float,
    drafters: Sequence[str],
    trials: int,
    when: Optional[_dt.date] = None,
) -> str:
    """The line a live pass that raised before its report appends: the spend
    each arm ``manifest.json`` this pass wrote records (``manifests``, under
    ``out_dir``; ``run_experiment`` rewrites one when its run raises, and a
    trial in flight when the process died is not on it), and every arm whose
    manifest cannot be read, by name."""
    from .store import read_manifest

    day = (when or _dt.date.today()).isoformat()
    spent, arms, unread = 0.0, 0, []
    for path in manifests:
        try:
            spent += float(read_manifest(path).get("cost_usd_spent") or 0.0)
            arms += 1
        except (OSError, ValueError):
            unread.append(path.parent.name)
    unread_note = f"; manifest unreadable, spend unknown: {', '.join(unread)}" if unread else ""
    return (
        f"- {day} — `bio conformance --live` on {model}: INTERRUPTED ({type(cause).__name__}: {str(cause)[:200]}) "
        f"over {', '.join(drafters)}, {trials} trial(s) per arm; confirmed ${confirmed_usd:.2f}, "
        f"spent ${spent:.4f} per {arms} arm manifest(s) in {out_dir}{unread_note}"
    )


def run_conformance(
    arms: Sequence[ConformanceArm],
    *,
    out_dir: Path,
    live: bool = False,
    trials: int = DEFAULT_TRIALS,
    model: str = PINNED_MODEL,
    max_turns: int = DEFAULT_MAX_TURNS,
    token_ceiling: int = DEFAULT_TOKEN_CEILING,
    budget_usd: Optional[float] = None,
    registration: Optional[str] = None,
    inject: Optional[str] = None,
    planned: Optional[Sequence[PlannedArm]] = None,
    progress: Optional[Callable[[str], None]] = None,
    sdk: Optional[Any] = None,
) -> ConformanceReport:
    """Run every admitted arm and check it; see the module docstring.

    ``budget_usd`` is the most the pass may spend: each arm's cost ceiling
    is what remains of it (live: the confirmed amount, required; fake:
    :data:`FAKE_BUDGET_USD` when not given — fake dollars, so the ceiling is
    exercised without ever stopping a pass). ``planned`` reuses an earlier :func:`plan_arms` (the CLI
    prints the estimate from it before asking for spend). ``sdk`` is the
    real ``anthropic`` module for a live pass (imported when ``None``).

    Raises:
        ValueError: an unknown ``inject``, ``inject`` on a live pass, an arm
            refused by a pre-flight check other than a guard (a defect in
            the arm), a live pass with no ``budget_usd``, a ``budget_usd``
            not above zero, the ``illegal_action`` injection with
            ``max_turns`` too short to reach the illegal-action limit, or an
            arm directory under ``out_dir`` that already holds records.
    """
    from .experiment import run_experiment
    from .store import _usage_usd, read_manifest, read_store

    if inject is not None and inject not in INJECTIONS:
        raise ValueError(
            f"conformance: unknown injection {inject!r}; expected one of {sorted(INJECTIONS)}"
        )
    if inject is not None and live:
        raise ValueError(
            "conformance: failures are injected into the fake provider only, never a live pass"
        )
    if inject == "illegal_action" and max_turns <= ILLEGAL_ACTION_LIMIT:
        raise ValueError(
            f"conformance: the illegal_action injection needs max_turns > {ILLEGAL_ACTION_LIMIT} "
            f"(the harness's illegal-action limit), got {max_turns}"
        )
    if live and budget_usd is None:
        raise ValueError(
            "conformance: a live pass needs an explicit budget_usd (the confirmed spend)"
        )
    spec_kwargs: dict[str, Any] = dict(
        trials=trials,
        model=model,
        max_turns=max_turns,
        token_ceiling=token_ceiling,
        registration=registration,
    )
    if planned is None:
        planned = plan_arms(arms, cost_ceiling_usd=budget_usd or 1.0, **spec_kwargs)
    broken = [p for p in planned if not p.admitted and p.refused_by not in GUARD_CHECKS]
    if broken:
        raise ValueError(
            "conformance: arm(s) refused by pre-flight for a reason other than the guards: "
            + "; ".join(f"{p.arm.name}: {p.refused_by} — {p.why}" for p in broken)
        )
    admitted = [p for p in planned if p.admitted]
    skipped = tuple(p for p in planned if not p.admitted)
    stale = [
        str(out_dir / name)
        for name in (arm_name(p.arm) for p in admitted)
        if (out_dir / name / "records.jsonl").exists()
    ]
    if stale:
        raise ValueError(
            f"conformance: {', '.join(stale)} already holds records.jsonl from an earlier pass; "
            "choose an empty out_dir"
        )
    estimate = sum(p.estimate_usd for p in admitted)
    budget = FAKE_BUDGET_USD if budget_usd is None else budget_usd
    if not budget > 0:
        raise ValueError(f"conformance: the spend budget must be above $0, got ${budget}")

    ledger = ProviderLedger()
    if live:
        real = sdk
        if real is None:
            import anthropic as real  # type: ignore[import-not-found,no-redef]
        seam = provider_seam(lambda key: TapClient(real.Anthropic(api_key=key), ledger), sdk=real)
    else:
        seam = provider_seam(_fake_client_factory(ledger, inject), fake_key=True)

    results: list[ArmResult] = []
    relations: list[Verdict] = []
    spent = 0.0
    no_credit: set[str] = set()  # the providers whose account is empty
    with seam:
        for p in admitted:
            arm = p.arm
            remaining = budget - spent
            if remaining <= 0:
                skipped += (
                    PlannedArm(
                        arm,
                        p.estimate_usd,
                        refused_by="budget",
                        why=f"the ${budget:.2f} budget is spent",
                    ),
                )
                continue
            protocol = _taint_protocol(arm, 0) if inject == "taint" else None
            not_injected = (
                "the arm hides no id for the taint injection to leak"
                if inject == "taint" and protocol is None
                else None
            )
            spec = arm_spec(arm, cost_ceiling_usd=remaining, protocol=protocol, **spec_kwargs)
            provider = provider_for(spec.model or PINNED_MODEL)
            if provider in no_credit:
                skipped += (
                    PlannedArm(
                        arm,
                        p.estimate_usd,
                        refused_by="no_credit",
                        why=f"the {provider} account has no credit",
                    ),
                )
                if not live and inject is None:
                    relations.append(probes_relation(spec))
                continue
            arm_dir = out_dir / spec.name
            if progress is not None:
                progress(f"{arm.name}: {trials} trial(s) …")
            ledger.reset()
            raised: list[Violation] = []
            try:
                run_experiment(spec, out_dir=str(arm_dir))
            except Exception as exc:  # noqa: BLE001 — a failed arm is a finding, and its spend still counts
                raised.append(
                    Violation(
                        "errors",
                        arm.name,
                        None,
                        f"the run raised {type(exc).__name__}: {str(exc)[:200]}",
                    )
                )
            records_path = arm_dir / "records.jsonl"
            rows = read_store(records_path) if records_path.exists() else []
            records = [r for _line, _d, r in rows]
            indexed = [(d.get("index"), r) for _line, d, r in rows]
            manifest_path = arm_dir / "manifest.json"
            manifest = read_manifest(manifest_path) if manifest_path.exists() else {}
            manifest_spent = float(manifest.get("cost_usd_spent", 0.0))
            no_credit.update(manifest.get("no_credit") or ())
            spends = [_usage_usd(r.usage or {}, model, spec) for r in records]
            violations = raised + check_records(arm.name, indexed, token_ceiling=token_ceiling)
            violations += check_cost_ceiling(arm.name, spends, remaining)
            violations += check_usage(
                arm.name, records, ledger.totals(), model=model, manifest_spent=manifest_spent
            )
            spent += manifest_spent
            results.append(ArmResult(arm, len(records), manifest_spent, tuple(violations), not_injected))
            if not live and inject is None:
                relations.append(probes_relation(spec))
    return ConformanceReport(
        live=live,
        model=model,
        results=tuple(results),
        skipped=skipped,
        estimate_usd=estimate,
        inject=inject,
        trials_requested=trials,
        relations=tuple(relations),
    )
