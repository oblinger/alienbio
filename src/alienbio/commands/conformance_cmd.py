"""structural conformance of the instrument with a model on the other end (M-Harden.7, H7).

    bio conformance                       every drafter arm against a fake provider (free)
    bio conformance --inject KIND         the fake pass with one failure injected — the
                                          matching check must FAIL (CI proves each fires)
    bio conformance --live --ledger PATH  print the dry-run estimate and refuse: a live
                                          pass spends money, so it also needs
        --confirm-spend USD               at least the estimate; every arm's cost ceiling
                                          is capped at what remains of USD
    --drafters D [D ...]  --trials N  --model M  --max-turns T  --token-ceiling K
    --registration ID     claim a filed licence; the guards admit exactly its scope
    --out DIR             keep the run directories (default: a temp dir; live:
                          runs/conformance-live-<UTC stamp>)

Asserts structure only — no error trials, no illegal-action limit hit, no
taint, probes answered in the declared vocabulary, no schema-invalid reply,
token and cost ceilings respected, our usage equal to the provider's. The
fake pass also runs each arm with the scripted probe-answer agent, probes on
and off, and fails unless transcript and actions are identical. A live
pass runs only the arms the guards admit for a live model and names every
skipped arm and why. The first reply saying the account has no credit ends
the arms on that provider; they are listed as not run. The pass appends one
line to --ledger, an INTERRUPTED one with the arms' recorded spend when it
raises after an arm ran. The ledger must open for append before any arm
runs; a write that still fails after the pass prints the line on stderr
instead. Exit 0 pass, 1 a violation, an INCOMPLETE pass (the budget, or an
account with no credit, left an arm or a trial unrun) or a failed ledger
write, 2 a refusal — including an --inject pass in which no arm tripped the
injected check (the injection did not fire, so it proved nothing).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import sys
import tempfile
from pathlib import Path


def _parser() -> argparse.ArgumentParser:
    from alienbio.suite.conformance import (
        DEFAULT_MAX_TURNS,
        DEFAULT_TOKEN_CEILING,
        DEFAULT_TRIALS,
        INJECTIONS,
    )
    from alienbio.suite.llm_agent import PINNED_MODEL

    parser = argparse.ArgumentParser(
        prog="bio conformance",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="a real model (spends money; needs --confirm-spend and --ledger)",
    )
    parser.add_argument(
        "--drafters",
        nargs="+",
        metavar="D",
        help="only these drafters (default: every registered one)",
    )
    parser.add_argument(
        "--trials",
        type=int,
        default=DEFAULT_TRIALS,
        help=f"trials per arm (default {DEFAULT_TRIALS})",
    )
    parser.add_argument("--model", default=PINNED_MODEL, help=f"the model (default {PINNED_MODEL})")
    parser.add_argument(
        "--max-turns",
        type=int,
        default=DEFAULT_MAX_TURNS,
        help=f"turns per trial (default {DEFAULT_MAX_TURNS})",
    )
    parser.add_argument(
        "--token-ceiling",
        type=int,
        default=DEFAULT_TOKEN_CEILING,
        help=f"per-trial main-line token ceiling (default {DEFAULT_TOKEN_CEILING})",
    )
    parser.add_argument(
        "--confirm-spend", type=float, metavar="USD", help="live only: the most this pass may spend"
    )
    parser.add_argument(
        "--ledger", metavar="PATH", help="live only, required: append the pass's spend line here"
    )
    parser.add_argument(
        "--registration",
        metavar="ID",
        help="claim this catalog/registrations.yaml licence on every arm",
    )
    parser.add_argument(
        "--inject", choices=sorted(INJECTIONS), help="fake only: inject one failure"
    )
    parser.add_argument("--out", metavar="DIR", help="where the arm run directories go")
    # TODO(row 1059, M-Harden.6): replay a recorded pass with `--cassette PATH`
    # once `alienbio.suite.cassette` lands on main — each arm under a replay
    # CassetteSession instead of the fake or the live client.
    parser.add_argument("--cassette", metavar="PATH", help=argparse.SUPPRESS)
    return parser


def conformance_command(args: list[str], verbose: bool = False) -> int:
    from alienbio.suite.conformance import (
        conformance_arms,
        interrupted_ledger_line,
        ledger_line,
        plan_arms,
        run_conformance,
    )

    try:
        ns = _parser().parse_args(args)
    except SystemExit as exc:  # argparse already printed usage (or help)
        return int(exc.code or 0)

    def refuse(message: str) -> int:
        print(f"bio conformance: {message}", file=sys.stderr)
        return 2

    if ns.cassette is not None:
        return refuse(
            "--cassette is not available yet: cassette replay (row 1059, alienbio.suite.cassette) has not landed"
        )
    if ns.trials < 1:
        return refuse(f"--trials must be >= 1, got {ns.trials}")
    if ns.live and ns.inject:
        return refuse("--inject runs against the fake provider only, never --live")
    if not ns.live and (ns.confirm_spend is not None or ns.ledger is not None):
        return refuse("--confirm-spend and --ledger belong to a --live pass")
    if ns.live and ns.ledger is None:
        return refuse("--live needs --ledger PATH (every live pass is ledgered)")
    if ns.live and not Path(ns.ledger).parent.is_dir():
        return refuse(f"--ledger {ns.ledger}: its folder does not exist")

    try:
        arms = conformance_arms(ns.drafters)
        spec_kwargs = dict(
            trials=ns.trials,
            model=ns.model,
            max_turns=ns.max_turns,
            token_ceiling=ns.token_ceiling,
            registration=ns.registration,
        )
        planned = plan_arms(arms, cost_ceiling_usd=ns.confirm_spend or 1.0, **spec_kwargs)
    except ValueError as exc:
        return refuse(str(exc))
    admitted = [p for p in planned if p.admitted]
    estimate = sum(p.estimate_usd for p in admitted)
    print(
        f"bio conformance: {len(admitted)} arm(s) admitted × {ns.trials} trial(s) on {ns.model}; "
        f"dry-run estimate ${estimate:.4f}"
    )

    if ns.live:
        from alienbio import config

        for p in planned:
            if not p.admitted:
                print(f"  skip {p.arm.name}: {p.refused_by} — {p.why}")
        if ns.confirm_spend is None or ns.confirm_spend < estimate:
            got = "none" if ns.confirm_spend is None else f"${ns.confirm_spend:.2f}"
            return refuse(
                f"a live pass spends money: pass --confirm-spend USD of at least ${estimate:.4f} (got {got})"
            )
        if not config.get_api_key("anthropic"):
            return refuse("no Anthropic API key is set (ANTHROPIC_API_KEY)")
        if not admitted:
            return refuse("the guards admit no arm for a live model; nothing to spend on")
        # The ledger is written after money is spent: a path that will not
        # open for append (a directory, no permission) is refused before.
        try:
            with open(ns.ledger, "a"):
                pass
        except OSError as exc:
            return refuse(f"--ledger {ns.ledger} cannot be opened for append: {exc}")
        stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_dir = Path(ns.out or f"runs/conformance-live-{stamp}")
    else:
        out_dir = Path(ns.out or tempfile.mkdtemp(prefix="conformance-"))

    def manifests() -> dict[Path, int]:
        return {m: m.stat().st_mtime_ns for m in out_dir.glob("*/manifest.json")}

    # An earlier pass's manifests in a reused --out are not this pass's spend.
    before = manifests() if ns.live else {}
    try:
        report = run_conformance(
            arms,
            out_dir=out_dir,
            live=ns.live,
            budget_usd=ns.confirm_spend if ns.live else None,
            inject=ns.inject,
            planned=planned,
            progress=(lambda m: print(m, file=sys.stderr)) if verbose else None,
            **spec_kwargs,
        )
    except BaseException as exc:
        # A refusal before any arm ran spent nothing; past the first arm (a
        # store that will not read, Ctrl-C) the arms' spend is on disk and
        # is ledgered before the error goes on. A failed ledger write leaves
        # the original error the one raised.
        written = sorted(m for m, mtime in (manifests() if ns.live else {}).items() if before.get(m) != mtime)
        if written:
            try:
                with open(ns.ledger, "a") as fh:
                    fh.write(
                        interrupted_ledger_line(
                            out_dir,
                            written,
                            model=ns.model,
                            cause=exc,
                            confirmed_usd=ns.confirm_spend,
                            drafters=sorted({a.drafter for a in arms}),
                            trials=ns.trials,
                        )
                        + "\n"
                    )
                print(f"bio conformance: interrupted pass ledgered to {ns.ledger}", file=sys.stderr)
            except Exception as ledger_exc:  # noqa: BLE001 — reported; the pass's own error wins
                print(
                    f"bio conformance: could not ledger the interrupted pass to {ns.ledger}: {ledger_exc}",
                    file=sys.stderr,
                )
        if isinstance(exc, ValueError):
            return refuse(str(exc))
        raise
    # The report first: a ledger write that fails must not hide what was spent.
    for line in report.lines():
        print(line)
    if ns.live:
        line = ledger_line(
            report,
            confirmed_usd=ns.confirm_spend,
            drafters=sorted({a.drafter for a in arms}),
            trials=ns.trials,
        )
        try:
            with open(ns.ledger, "a") as fh:
                fh.write(line + "\n")
        except OSError as exc:
            print(
                f"bio conformance: could not ledger the pass to {ns.ledger}: {exc}; "
                f"the line, for the ledger by hand:\n{line}",
                file=sys.stderr,
            )
            return 1
        print(
            f"bio conformance: ledgered to {ns.ledger}; run directories in {out_dir}",
            file=sys.stderr,
        )
    if report.injection_fired is False:
        from alienbio.suite.conformance import INJECTIONS

        return refuse(
            f"the injection did not fire: --inject {ns.inject} tripped {INJECTIONS[ns.inject]} on no arm "
            "(a turn the episode never reaches, a ceiling it never crosses, or no arm with a secret to leak)"
        )
    return 0 if report.ok else 1
