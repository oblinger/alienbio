"""brief entailment: does every told brief state what its probe asks (M-Harden H2)?

    bio brief-check DRAFTER [DRAFTER ...]   the weak check + the nesting invariant ($0)
    bio brief-check all                     every drafter with told variants
    bio brief-check DRAFTER --seeds 5       over seeds 0..4 (default 3)
    bio brief-check DRAFTER --judge         print the judge's call count and dry-run estimate
                                            and refuse: the judge spends, so it also needs
        --confirm-spend USD                 at least the estimate; a model then reads only each
                                            told brief and answers each probe (live calls;
                                            --seeds default 1), no call made past USD

Exit 1 when any arm fails (a judge reply never in schema is a FAIL,
answered=unparseable), the confirmed spend runs out or a provider error
stops the judge, 2 a refusal. The
weak check runs in CI; --judge spends.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from typing import Any, Optional

from alienbio.suite.ops import LLMFn


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bio brief-check", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("drafters", nargs="+", help="drafter name(s), or 'all'")
    parser.add_argument("--seeds", type=int, default=None, help="check seeds 0..N-1 (default 3; 1 with --judge)")
    parser.add_argument("--judge", action="store_true",
                        help="also put each probe to a model that reads only the brief (live, spends)")
    parser.add_argument("--model", default=None, help="the judge model (default: the pinned model)")
    parser.add_argument("--confirm-spend", type=float, metavar="USD",
                        help="--judge only: the most the judge may spend, at least the estimate")
    return parser


def _judge_llm_fn(model: Optional[str]) -> tuple[LLMFn, Any]:
    """The live judge provider and its usage meter. A seam: tests replace it."""
    from alienbio.suite.llm_agent import PINNED_MODEL, UsageMeter
    from alienbio.suite.providers import provider_llm_fn

    meter = UsageMeter()
    return provider_llm_fn(model or PINNED_MODEL, structured=False, meter=meter), meter


class _SpendExhausted(Exception):
    """The next judge call would cross ``--confirm-spend``."""


def _spent(meter: Any, model: str) -> float:
    from alienbio.suite.llm_agent import cost_usd, price_for

    return cost_usd(meter.input_tokens, meter.output_tokens, price_for(model),
                    meter.cache_read_tokens, meter.cache_write_tokens)


def _capped(llm_fn: LLMFn, meter: Any, model: str, budget_usd: float) -> LLMFn:
    """``llm_fn`` that makes no call when the metered spend plus this call's
    estimate (prompt chars / 4, the provider's default output bound) would
    cross ``budget_usd`` — the token ceiling's rule, in dollars."""
    from alienbio.suite.llm_agent import PROVIDER_DEFAULT_MAX_TOKENS, cost_usd, price_for
    from alienbio.suite.ops import estimate_tokens

    price = price_for(model)

    def call(directive: str, context: Any, seed: Any) -> Any:
        prompt = directive + json.dumps(context, default=str, sort_keys=True)
        next_usd = cost_usd(estimate_tokens(prompt), PROVIDER_DEFAULT_MAX_TOKENS, price)
        spent = _spent(meter, model)
        if spent + next_usd > budget_usd:
            raise _SpendExhausted(
                f"stopped: ${spent:.4f} spent and the next call may cost ${next_usd:.4f}, "
                f"past --confirm-spend ${budget_usd:.2f}"
            )
        return llm_fn(directive, context, seed)

    return call


def brief_check_command(args: list[str], verbose: bool = False) -> int:
    from alienbio.suite.brief_check import DISCLOSURE_REGISTRY, brief_check, iter_judge_arms, judge_estimate
    from alienbio.suite.llm_agent import PINNED_MODEL
    from alienbio.suite.spec import require_pinned_model

    del verbose
    try:
        ns = _parser().parse_args(args)
    except SystemExit as exc:
        return int(exc.code or 0)
    drafters = sorted(DISCLOSURE_REGISTRY) if ns.drafters == ["all"] else list(ns.drafters)
    unknown = [d for d in drafters if d not in DISCLOSURE_REGISTRY]
    if unknown:
        print(f"bio brief-check: no told arms declared for {unknown}; declared: {sorted(DISCLOSURE_REGISTRY)}",
              file=sys.stderr)
        return 1
    if ns.seeds is not None and ns.seeds < 1:
        print(f"bio brief-check: --seeds must be >= 1, got {ns.seeds}", file=sys.stderr)
        return 1

    def refuse(message: str) -> int:
        print(f"bio brief-check: {message}", file=sys.stderr)
        return 2

    if not ns.judge and ns.confirm_spend is not None:
        return refuse("--confirm-spend belongs to --judge")
    model = ns.model or PINNED_MODEL
    judge_seeds = tuple(range(ns.seeds if ns.seeds is not None else 1))
    if ns.judge:
        try:
            require_pinned_model(model)
            calls, estimate = judge_estimate(drafters, judge_seeds, model)
        except ValueError as exc:
            return refuse(str(exc))
        print(f"brief-check: judge {calls} call(s) on {model}; dry-run estimate ${estimate:.4f}")
        if ns.confirm_spend is None or not math.isfinite(ns.confirm_spend) or ns.confirm_spend < estimate:
            got = "none" if ns.confirm_spend is None else f"${ns.confirm_spend:.2f}"
            return refuse(f"the judge spends money: pass --confirm-spend USD of at least ${estimate:.4f} (got {got})")
    ok = True
    weak_seeds = tuple(range(ns.seeds if ns.seeds is not None else 3))
    for drafter in drafters:
        report = brief_check(drafter, weak_seeds)
        print("\n".join(report.lines()))
        ok = ok and report.ok
    if ns.judge:
        llm_fn, meter = _judge_llm_fn(model)
        capped = _capped(llm_fn, meter, model, ns.confirm_spend)
        try:
            for drafter in drafters:
                for v in iter_judge_arms(drafter, capped, judge_seeds):
                    print(f"{'PASS' if v.ok else 'FAIL'} judge {drafter}/{v.label} seed={v.seed} "
                          f"expected={v.expected} answered={v.answer}: {v.probe}")
                    ok = ok and v.ok
        except _SpendExhausted as exc:
            print(f"bio brief-check: {exc}", file=sys.stderr)
            ok = False
        except Exception as exc:
            # A provider error (auth, a retried-out 5xx, a network failure):
            # stop cleanly — the verdicts so far are printed, the usage below
            # says what was spent — rather than a traceback after spending.
            print(f"bio brief-check: the judge stopped — {type(exc).__name__}: {exc}", file=sys.stderr)
            ok = False
        finally:
            print(f"judge usage: {meter.snapshot()}, ${_spent(meter, model):.4f}", file=sys.stderr)
    print(f"brief-check: {'every told brief answers its probes' if ok else 'FAILED'}", file=sys.stderr)
    return 0 if ok else 1
