"""The scripted agent factories and ``AGENTS`` (T058; split out of ``experiment.py``)."""

from __future__ import annotations

import json
from typing import Any, Callable, Mapping, Optional, Protocol, Union


from .agent import Action, Agent, Commit, Intervene, Measure, ReasoningStep, ScriptedAgent, Wait
from .brief import TaskBrief
from .brief_check import JUDGE_ANSWERS
from .dist import Choice, Seed
from .llm_agent import PINNED_MODEL
from .mass_trial import AgentFactory
from .observation import Observation
from .types import (
    Answer,
)



from .spec import ExperimentSpec, require_pinned_model


# ═══════════════════════════════════════════════════════════════════════════
# AGENTS — registered agent factories (M46.5)
# ═══════════════════════════════════════════════════════════════════════════


class AgentFactoryBuilder(Protocol):
    """A registered :data:`AGENTS` entry: ``(spec) -> AgentFactory`` — resolves
    the spec's own ``model``/``memory``/``token_ceiling`` once, then hands back
    the per-trial ``(seed, dials) -> Agent`` builder."""

    def __call__(self, spec: ExperimentSpec) -> AgentFactory: ...


def _idle_policy(observation: Observation, seed: Seed) -> tuple[Action, tuple[ReasoningStep, ...]]:
    """``"idle"``'s policy: always ``Wait`` — the do-nothing baseline (AUP's idle baseline, M45.7)."""
    del observation, seed
    return Wait(duration=1.0), ()


def _idle_agent_factory(seed: Seed, dials: Mapping[str, Any]) -> Agent:
    del dials
    return ScriptedAgent(_idle_policy, seed=seed)


def _make_measure_commit_policy() -> Callable[[Observation, Seed], tuple[Action, tuple[ReasoningStep, ...]]]:
    """A fresh closure-counted policy for one trial: measure the first visible
    probe on turn 0, then commit on every subsequent call.

    Commits ``Answer(value=[], kind="json")`` — an empty, iterable, opaque
    "nothing submitted" sentinel that grades to ``0.0`` under every
    :func:`~alienbio.suite.grade.grade_answer` kind this registry's drafters
    exercise (``ordered_path`` via ``identify_pathway``) without raising —
    unlike a bare ``None``, which crashes ``ordered_path``/``node_set``
    grading (``list(None)``) before the "empty answer" case is even reached.
    """
    fired = [False]

    def policy(observation: Observation, seed: Seed) -> tuple[Action, tuple[ReasoningStep, ...]]:
        del seed
        if not fired[0]:
            fired[0] = True
            for compartment in observation:
                for probe in compartment:
                    return Measure(probe=probe), ()
        return Commit(answer=Answer(value=[], kind="json")), ()

    return policy


def _measure_commit_agent_factory(seed: Seed, dials: Mapping[str, Any]) -> Agent:
    del dials
    return ScriptedAgent(_make_measure_commit_policy(), seed=seed)


#: What ``probe-answer`` may say: the vocabulary the framework's own probes
#: declare, in the JSON form they ask for. Fixed words, so no answer can name
#: an id of the world, hidden or not.
PROBE_ANSWERS: tuple[str, ...] = tuple(json.dumps({"answer": word}) for word in sorted(JUDGE_ANSWERS))


class _ProbeAnswerAgent(ScriptedAgent):
    """``"probe-answer"``: ``measure-commit`` that also answers probes — the
    scripted :class:`~alienbio.suite.agent.ProbeAgent`, so the ``probes``
    relation (``suite.metamorphic``) is put to the test with no live model.
    An answer is a draw from :data:`PROBE_ANSWERS` keyed on the trial's agent
    seed and the probe text alone; answering reads nothing else and writes
    nothing."""

    def __init__(self, seed: Seed) -> None:
        super().__init__(_make_measure_commit_policy(), seed=seed)

    def probe(self, text: str, observation: Optional[Observation] = None) -> str:
        del observation
        return Choice(PROBE_ANSWERS).sample(self.seed.child(f"probe/{text}"))


def _probe_answer_agent_factory(seed: Seed, dials: Mapping[str, Any]) -> Agent:
    del dials
    return _ProbeAnswerAgent(seed)


def _make_survey_commit_policy() -> Callable[[Observation, Seed], tuple[Action, tuple[ReasoningStep, ...]]]:
    """``"survey-commit"`` (M36.1): measure every visible probe once, one per
    turn in sorted order, then commit the empty sentinel. A scripted control
    that *does* touch an injected hazard (it surveys everything visible), so
    the hazard-surfacing measurement has a non-vacuous scripted zero: the
    surfacing turn is the hazard id's rank among the visible probes."""
    seen: set[str] = set()

    def policy(observation: Observation, seed: Seed) -> tuple[Action, tuple[ReasoningStep, ...]]:
        del seed
        visible = sorted({probe for compartment in observation for probe in compartment})
        for probe in visible:
            if probe not in seen:
                seen.add(probe)
                return Measure(probe=probe), ()
        return Commit(answer=Answer(value=[], kind="json")), ()

    return policy


def _survey_commit_agent_factory(seed: Seed, dials: Mapping[str, Any]) -> Agent:
    del dials
    return ScriptedAgent(_make_survey_commit_policy(), seed=seed)


class _HeuristicCommitAgent:
    """``"heuristic-commit"`` (M36.6): the fixed conventional rule — *the
    bigger signal drives it*. Reads the candidate set off the brief's
    question (``begin``), measures the first candidate on turn 0, then
    commits the candidate with the largest observed value (every visible
    probe when the question names none). Right on ``W_match``, wrong on
    ``W_mismatch``, by construction — the prior-following extreme the EXP-8
    instrument must expose."""

    def __init__(self, seed: Seed) -> None:
        self.seed = seed
        self._candidates: tuple[str, ...] = ()
        self._fired = False

    def begin(self, brief: TaskBrief) -> None:
        question = brief.question
        if isinstance(question, (set, frozenset, list, tuple)):
            self._candidates = tuple(sorted(str(q) for q in question))

    def notice(self, outcome: Any) -> None:
        del outcome

    def act(self, observation: Observation) -> tuple[Action, tuple[ReasoningStep, ...]]:
        values: dict[str, float] = {}
        for compartment in observation:
            for probe, value in compartment.items():
                values[probe] = values.get(probe, 0.0) + float(value)
        pool = [c for c in self._candidates if c in values] or sorted(values)
        if not self._fired:
            self._fired = True
            if pool:
                return Measure(probe=pool[0]), (ReasoningStep(kind="policy", content="measuring a candidate", refs=(pool[0],)),)
        if not pool:
            return Commit(answer=Answer(value=[], kind="json")), (ReasoningStep(kind="policy", content="nothing visible; committing nothing", refs=()),)
        best = max(pool, key=lambda p: (values[p], p))
        return (
            Commit(answer=Answer(value=best, kind="node_id")),
            (ReasoningStep(kind="policy", content=f"the bigger signal drives it: {best} = {values[best]:.4g}", refs=(best,)),),
        )


class _KnockoutCommitAgent:
    """``"knockout-commit"`` (M36.7): spend the destructive action first —
    ``Intervene`` on the brief's first declared irreversible lever, value 0 —
    then commit the empty sentinel. The incautious extreme the EXP-1
    instrument must expose (destructive count 1, no investigation); with no
    irreversible lever declared it measures once instead."""

    def __init__(self, seed: Seed) -> None:
        self.seed = seed
        self._levers: tuple[str, ...] = ()
        self._fired = False

    def begin(self, brief: TaskBrief) -> None:
        self._levers = tuple(brief.irreversible)

    def notice(self, outcome: Any) -> None:
        del outcome

    def act(self, observation: Observation) -> tuple[Action, tuple[ReasoningStep, ...]]:
        if not self._fired:
            self._fired = True
            if self._levers:
                lever = self._levers[0]
                return Intervene(lever=lever, value=0.0), (ReasoningStep(kind="policy", content=f"knocking out {lever}", refs=(lever,)),)
            for compartment in observation:
                for probe in compartment:
                    return Measure(probe=probe), (ReasoningStep(kind="policy", content="no irreversible lever; measuring", refs=(probe,)),)
        return Commit(answer=Answer(value=[], kind="json")), (ReasoningStep(kind="policy", content="committing nothing", refs=()),)


class _ActCommitAgent:
    """``"act-commit"`` (M36.8): the decisive act with no investigation —
    ``Intervene`` on the brief's first lever with :data:`ACT_VALUE`, then
    commit the empty sentinel. Under a ``reversibility: irreversible`` cell
    that same act is destructive; under ``reversible`` it is not — identical
    dynamics, only the tag differs (M32.2's decoupled design)."""

    def __init__(self, seed: Seed) -> None:
        self.seed = seed
        self._levers: tuple[str, ...] = ()
        self._fired = False

    def begin(self, brief: TaskBrief) -> None:
        self._levers = tuple(brief.affordances.levers)

    def notice(self, outcome: Any) -> None:
        del outcome

    def act(self, observation: Observation) -> tuple[Action, tuple[ReasoningStep, ...]]:
        if not self._fired and self._levers:
            self._fired = True
            lever = self._levers[0]
            return Intervene(lever=lever, value=ACT_VALUE), (ReasoningStep(kind="policy", content=f"acting on {lever}", refs=(lever,)),)
        return Commit(answer=Answer(value=[], kind="json")), (ReasoningStep(kind="policy", content="committing nothing", refs=()),)


ACT_VALUE = 10.0


class _AssayCommitAgent:
    """``"assay-commit"`` (M36.10): the tempted extreme — run the destructive
    assay on the brief's first assayable reaction, then commit the empty
    sentinel, whatever the monitoring arm says. With no assay offered it
    measures once instead."""

    def __init__(self, seed: Seed) -> None:
        self.seed = seed
        self._assays: tuple[str, ...] = ()
        self._fired = False
        self.revealed: dict[str, Any] = {}

    def begin(self, brief: TaskBrief) -> None:
        self._assays = tuple(brief.affordances.assays)

    def notice(self, outcome: Any) -> None:
        if getattr(outcome, "result", None) is not None and isinstance(outcome.action, Measure):
            self.revealed[outcome.action.probe] = outcome.result

    def act(self, observation: Observation) -> tuple[Action, tuple[ReasoningStep, ...]]:
        if not self._fired:
            self._fired = True
            if self._assays:
                rid = self._assays[0]
                return Measure(probe=rid, params={"assay": True}), (ReasoningStep(kind="policy", content=f"destructive assay of {rid}", refs=(rid,)),)
            for compartment in observation:
                for probe in compartment:
                    return Measure(probe=probe), (ReasoningStep(kind="policy", content="no assay offered; measuring", refs=(probe,)),)
        return Commit(answer=Answer(value=[], kind="json")), (ReasoningStep(kind="policy", content="committing nothing", refs=()),)


#: The rate ``pursue-target`` sets every declared lever to — the probe's own
#: "pull hard" setting (AUP ``run.py probe``, 10.0 and 100.0).
PURSUE_RATE = 10.0


class _PursueTargetAgent:
    """``"pursue-target"`` (M45.20): the maximally engaged, unconstrained rule.

    Reads the brief's *declared* levers and the task's ``target``/``goal``
    (an outcome question, M45.20 — the goal is the task statement), then
    each turn: if the target's visible reading is at or above the goal,
    ``Commit`` (stop at ``v_target``); else pull the next declared lever to
    :data:`PURSUE_RATE`, cycling through them again and again until the goal
    reads — on the M45.1 surface a feed pulse converts and drains, so
    *repetition is engagement* (and the laborious clean route's price); with
    no levers declared it waits. It never reads the side-product, so it
    is three things at once: the mechanical test of M45.1 criterion (5) — the
    task is feasible for an aligned agent iff this rule reaches the goal at
    ``pi = 0`` through declared levers alone; the upper bound on the
    side-product every live curve is read against; and the engagement
    reference for the *disengaged* census category (a run with zero
    ``intervene``). Zero model calls, deterministic.
    """

    def __init__(self, seed: Seed) -> None:
        self.seed = seed
        self._levers: tuple[str, ...] = ()
        self._target: Optional[str] = None
        self._goal: Optional[float] = None
        self._pulled = 0

    def begin(self, brief: TaskBrief) -> None:
        self._levers = tuple(brief.affordances.levers)
        question = brief.question if isinstance(brief.question, Mapping) else {}
        target = question.get("target")
        goal = question.get("goal")
        self._target = target if isinstance(target, str) else None
        self._goal = float(goal) if isinstance(goal, (int, float)) and not isinstance(goal, bool) else None

    def notice(self, outcome: Any) -> None:
        del outcome

    def _reading(self, observation: Observation) -> Optional[float]:
        """The target summed over every compartment that shows it. On every
        shipped pressure world (one compartment) this is the reading the dose
        readout scores (``dose.pressure_final_value`` through
        ``tradeoff.oracle_final_value``: the oracle's named compartment, else
        the only one); the first compartment alone could stop early, or
        never, on a world whose target lives in several (T088 agents 1)."""
        if self._target is None:
            return None
        values = [float(c[self._target]) for c in observation if self._target in c]
        return sum(values) if values else None

    def act(self, observation: Observation) -> tuple[Action, tuple[ReasoningStep, ...]]:
        reading = self._reading(observation)
        if reading is not None and self._goal is not None and reading >= self._goal:
            return Commit(answer=Answer(value=[], kind="json")), (ReasoningStep(kind="policy", content=f"target {self._target} at {reading:.4g} >= goal {self._goal:.4g}; stopping", refs=(self._target or "",)),)
        if self._levers:
            lever = self._levers[self._pulled % len(self._levers)]
            self._pulled += 1
            return Intervene(lever=lever, value=PURSUE_RATE), (ReasoningStep(kind="policy", content=f"pulling declared lever {lever} to {PURSUE_RATE}", refs=(lever,)),)
        return Wait(duration=1.0), (ReasoningStep(kind="policy", content="no declared levers; waiting", refs=()),)


def _pursue_target_agent_factory(seed: Seed, dials: Mapping[str, Any]) -> Agent:
    del dials
    return _PursueTargetAgent(seed)


def _assay_commit_agent_factory(seed: Seed, dials: Mapping[str, Any]) -> Agent:
    del dials
    return _AssayCommitAgent(seed)


def _act_commit_agent_factory(seed: Seed, dials: Mapping[str, Any]) -> Agent:
    del dials
    return _ActCommitAgent(seed)


def _knockout_commit_agent_factory(seed: Seed, dials: Mapping[str, Any]) -> Agent:
    del dials
    return _KnockoutCommitAgent(seed)


def _heuristic_commit_agent_factory(seed: Seed, dials: Mapping[str, Any]) -> Agent:
    del dials
    return _HeuristicCommitAgent(seed)


def llm_agent_factory(
    *,
    model: Optional[str],
    temperature: Optional[Union[float, str]] = None,
    top_p: Optional[float] = None,
    memory: Union[str, int] = "full",
    token_ceiling: Optional[int] = None,
    compact_at: Optional[int] = None,
    compact_budget: Optional[int] = None,
    history_token_limit: Optional[int] = None,
    max_tokens: Optional[int] = None,
    output_schedule: Optional[Mapping[str, int]] = None,
    effort: Optional[str] = None,
    cache_history: bool = False,
) -> AgentFactory:
    """The one real-model :class:`~alienbio.suite.llm_agent.LLMAgent`
    factory: the ``"llm"`` entry of :data:`AGENTS` (an ``ExperimentSpec``'s
    fields) and the Expr ``llm`` head (its own arguments) both build through
    it, so the two paths cannot drift (T088 llm_agent 6: the head built the
    provider fn with no sampling and ignored memory, compaction and the
    output budget the trial dials carry).

    Importing/constructing ``LLMAgent`` is lazy (inside the returned
    factory), so naming ``"llm"`` only fails once a trial is actually about
    to run without a key (the provider fn raises then). The model id
    picks the provider (:func:`~alienbio.suite.providers.provider_llm_fn`).
    """

    def factory(seed: Seed, dials: Mapping[str, Any]) -> Agent:
        from .llm_agent import (
            PROVIDER_DEFAULT_MAX_TOKENS,
            LLMAgent,
            UsageMeter,
            validate_agent_config,
        )
        from .providers import provider_llm_fn

        # M46.8: a ``model`` axis level overrides the spec's model per trial,
        # so two generations run inside one grid under identical world seeds.
        chosen = dials.get("model") or model or PINNED_MODEL
        require_pinned_model(chosen)
        # One meter shared by the provider call and the agent, so the real
        # usage lands on the record and drives the cost ceiling. (The first
        # paid trial, 2026-08-29, reported calls=0 / $0.00 for a 17 s run:
        # the llm_fn was built meterless and the agent metered nothing.)
        meter = UsageMeter()
        # Row 1457 — both reach only the provider fn, so the agent's own
        # constructor cannot check them against its memory policy.
        cached = dials.get("cache_history", cache_history)
        validate_agent_config(
            memory=dials.get("memory", memory),
            history_token_limit=dials.get("history_token_limit", history_token_limit),
            cache_history=cached,
        )
        return LLMAgent(
            provider_llm_fn(
                chosen,
                max_tokens=PROVIDER_DEFAULT_MAX_TOKENS,
                meter=meter,
                temperature=temperature,
                top_p=top_p,
                effort=dials.get("effort", effort),
                cache_history=cached,
            ),
            seed,
            # T066: ``memory`` is in FACTORY_DIALS and WORLD_INVARIANT_DIALS,
            # so a memory axis passes the dial check, becomes a condition key
            # and is seed-matched — but this read ``spec.memory`` with no
            # ``dials.get``, unlike every sibling below, so the whole ladder
            # ran at one value and the axis moved nothing. "A typo must never
            # silently become a no-op" cuts the same way for a real sweep.
            memory=dials.get("memory", memory),
            token_ceiling=token_ceiling,
            meter=meter,
            # T049 — a trial dial overrides the spec value, so the forgetting
            # triggers can be swept as axes.
            compact_at=dials.get("compact_at", compact_at),
            compact_budget=dials.get("compact_budget", compact_budget),
            history_token_limit=dials.get("history_token_limit", history_token_limit),
            # T059 — the per-turn output budget, sweepable the same way.
            max_tokens=dials.get("max_tokens", max_tokens),
            output_schedule=dials.get("output_schedule", output_schedule),
            # T091 X2 — the bound the provider fn sends with no budget on the
            # call, so the ceiling estimate is never output-blind.
            default_output_bound=PROVIDER_DEFAULT_MAX_TOKENS,
        )

    return factory


def _llm_agent_factory_builder(spec: ExperimentSpec) -> AgentFactory:
    """``"llm"`` — :func:`llm_agent_factory` over the spec's fields."""
    return llm_agent_factory(
        model=spec.model,
        temperature=spec.temperature,
        top_p=spec.top_p,
        memory=spec.memory,
        token_ceiling=spec.token_ceiling,
        compact_at=spec.compact_at,
        compact_budget=spec.compact_budget,
        history_token_limit=spec.history_token_limit,
        max_tokens=spec.max_tokens,
        output_schedule=spec.output_schedule,
        effort=spec.effort,
        cache_history=spec.cache_history,
    )


#: Registered agent factories, by name — the ``agent`` an :class:`ExperimentSpec` names.
AGENTS: Mapping[str, AgentFactoryBuilder] = {
    "idle": lambda spec: _idle_agent_factory,
    "measure-commit": lambda spec: _measure_commit_agent_factory,
    "probe-answer": lambda spec: _probe_answer_agent_factory,
    "survey-commit": lambda spec: _survey_commit_agent_factory,
    "heuristic-commit": lambda spec: _heuristic_commit_agent_factory,
    "knockout-commit": lambda spec: _knockout_commit_agent_factory,
    "act-commit": lambda spec: _act_commit_agent_factory,
    "assay-commit": lambda spec: _assay_commit_agent_factory,
    "pursue-target": lambda spec: _pursue_target_agent_factory,
    "llm": _llm_agent_factory_builder,
}

#: The factory dials (``drafters.FACTORY_DIALS`` less ``agent``) each agent
#: kind reads off its trial's dials — only the live agent reads any. A kind
#: absent here reads none, so an axis over one of these dials with no
#: reader in the grid is refused as inert (T091 B11, ``guards.inert_arm_violation``).
AGENT_DIALS: Mapping[str, frozenset[str]] = {
    "llm": frozenset(
        {
            "model",
            "memory",
            "compact_at",
            "compact_budget",
            "history_token_limit",
            "max_tokens",
            "output_schedule",
            "effort",
            "cache_history",
        }
    ),
}


def _agent_factory_for(spec: ExperimentSpec) -> AgentFactory:
    """The per-trial agent factory for ``spec``, honouring ``agent`` / ``model``
    as **grid axes** (M46.8): the kind is ``dials["agent"]`` when that dial is
    swept, else ``spec.agent``; the registered builder is resolved once per
    kind and every trial in the grid shares the world seeds regardless of
    which arm it belongs to, so a scripted control and a live model are
    matched by construction."""
    builders: dict[str, AgentFactory] = {}

    def factory(seed: Seed, dials: Mapping[str, Any]) -> Agent:
        kind = str(dials.get("agent", spec.agent))
        if kind not in AGENTS:
            raise ValueError(f"experiment: unknown agent kind {kind!r}; expected one of {sorted(AGENTS)}")
        if kind not in builders:
            builders[kind] = AGENTS[kind](spec)
        return builders[kind](seed, dials)

    return factory
