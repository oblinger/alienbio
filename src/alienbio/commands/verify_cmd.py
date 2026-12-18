"""verify a drafter's world contract against its simulated dynamics (M-Harden.2, H1).

    bio verify <drafter> [--seeds N]   draft every declared case at seeds 0..N-1, drive
                                       each declared lever alone, fail any claim the
                                       dynamics do not honour (exit 1, one repro per line)
    bio verify --all [--seeds N]       every drafter head that declares a contract
    bio verify --list                  the drafters and their declared cases

A contract is declared beside each drafter in ``alienbio.suite.contracts``; a
catalog example's (``regulator``, ``relay``) in its ``helpers.py``, loaded from its spec
(``contracts.EXAMPLE_CONTRACT_SPECS``).
"""

from __future__ import annotations

import argparse
import sys
from typing import Callable, Optional

#: Default seed count per declared case.
DEFAULT_SEEDS = 10


def _parser() -> argparse.ArgumentParser:
    """One argparse parser, as every ``bio`` verb has. Further checks over the
    same drafters attach as mode flags through :data:`MODE_FLAGS` (H5's
    ``--relations`` is meant to land there) rather than by editing this
    parser."""
    parser = argparse.ArgumentParser(prog="bio verify", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("drafter", nargs="?", help="the drafter head to verify (a DRAFTERS name)")
    parser.add_argument("--all", action="store_true", help="verify every drafter that declares a contract")
    parser.add_argument("--list", action="store_true", help="list the drafters with a contract and their cases")
    parser.add_argument("--seeds", type=int, default=DEFAULT_SEEDS, help=f"seeds per case (default {DEFAULT_SEEDS})")
    parser.add_argument("--first-seed", type=int, default=0, help="the first seed (default 0)")
    for add, _run in MODE_FLAGS.values():
        add(parser)
    return parser


#: Extra verification modes, by name: ``(add_arguments, run)``. ``add_arguments``
#: adds the mode's flag(s) to the parser; ``run(ns)`` returns ``None`` when the
#: mode's flag is absent, else the exit code — and the contract check is then
#: not run. H5 (metamorphic relations, ``alienbio.suite.metamorphic``) registers
#: ``"relations"`` here for ``bio verify <drafter> --relations``.
MODE_FLAGS: dict[str, tuple[Callable[[argparse.ArgumentParser], None], Callable[[argparse.Namespace], Optional[int]]]] = {}


def verify_command(args: list[str], verbose: bool = False) -> int:
    from alienbio.suite.contracts import ContractError, contract_names, ensure_contract, verify_drafter

    try:
        ns = _parser().parse_args(args)
    except SystemExit as exc:  # argparse already printed usage (or help)
        return int(exc.code or 0)
    for _add, run in MODE_FLAGS.values():
        code = run(ns)
        if code is not None:
            return code
    if ns.list:
        for name in contract_names():
            print(f"{name}: {[dict(c) for c in ensure_contract(name).cases]}")
        return 0
    if ns.all == (ns.drafter is not None):
        print("bio verify: name one drafter, or pass --all", file=sys.stderr)
        return 2
    if ns.seeds < 1:
        print(f"bio verify: --seeds must be >= 1, got {ns.seeds}", file=sys.stderr)
        return 2
    names = contract_names() if ns.all else [ns.drafter]
    failed = 0
    for name in names:
        try:
            reports = verify_drafter(name, ns.seeds, first_seed=ns.first_seed)
        except ContractError as exc:
            print(f"bio verify: {exc}", file=sys.stderr)
            return 2
        for report in reports:
            bad = report.violations
            status = "ok" if not bad else f"{len(bad)} violation(s)"
            print(f"{name} {dict(report.dials)!r} x {report.seeds} seeds: {status}")
            for v in bad:
                print(f"  FAIL seed={v.seed}: {v.claim} — {v.detail}")
                if verbose:
                    print(f"    repro: {v.repro()}")
            failed += len(bad)
    if failed:
        print(f"bio verify: {failed} contract violation(s)", file=sys.stderr)
        return 1
    print("bio verify: every contract holds", file=sys.stderr)
    return 0
