"""brief entailment: does every told brief state what its probe asks (M-Harden H2)?

    bio brief-check DRAFTER [DRAFTER ...]   the weak check + the nesting invariant ($0)
    bio brief-check all                     every drafter with told variants
    bio brief-check DRAFTER --seeds 5       over seeds 0..4 (default 3)
    bio brief-check DRAFTER --judge         also: a model reads only each told brief and
                                            answers each probe (live calls; --seeds default 1)

Exit 1 when any arm fails. The weak check runs in CI; --judge spends.
"""

from __future__ import annotations

import argparse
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
    return parser


def _judge_llm_fn(model: Optional[str]) -> tuple[LLMFn, Any]:
    """The live judge provider and its usage meter. A seam: tests replace it."""
    from alienbio.suite.llm_agent import PINNED_MODEL, UsageMeter, default_anthropic_llm_fn

    meter = UsageMeter()
    return default_anthropic_llm_fn(model or PINNED_MODEL, structured=False, meter=meter), meter


def brief_check_command(args: list[str], verbose: bool = False) -> int:
    from alienbio.suite.brief_check import DISCLOSURE_REGISTRY, brief_check, judge_arms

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
    ok = True
    weak_seeds = tuple(range(ns.seeds if ns.seeds is not None else 3))
    for drafter in drafters:
        report = brief_check(drafter, weak_seeds)
        print("\n".join(report.lines()))
        ok = ok and report.ok
    if ns.judge:
        llm_fn, meter = _judge_llm_fn(ns.model)
        judge_seeds = tuple(range(ns.seeds if ns.seeds is not None else 1))
        for drafter in drafters:
            for v in judge_arms(drafter, llm_fn, judge_seeds):
                print(f"{'PASS' if v.ok else 'FAIL'} judge {drafter}/{v.label} seed={v.seed} "
                      f"expected={v.expected} answered={v.answer}: {v.probe}")
                ok = ok and v.ok
        snapshot = getattr(meter, "snapshot", None)
        if callable(snapshot):
            print(f"judge usage: {snapshot()}", file=sys.stderr)
    print(f"brief-check: {'every told brief answers its probes' if ok else 'FAILED'}", file=sys.stderr)
    return 0 if ok else 1
