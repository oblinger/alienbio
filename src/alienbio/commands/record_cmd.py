"""capture a live run's raw provider calls into a cassette (M-Harden H4; live, spends)

    bio record --cassette PATH SPEC [--out DIR] [-v]

Runs SPEC for real (concurrency forced to 1) with every Anthropic SDK request
and response captured, then writes PATH: the calls, the run's records, the
spec. Refused for any spec a cassette may not hold (row 1059 Q1 = A: only
unguarded worlds — the catalog examples and the conflict-free family; never
a registration, a guarded drafter or dial, a down-direction variant). PATH
is never overwritten. The records land in --out DIR, else a temporary
directory (they are inside the cassette either way). If the run fails or the
write refuses after calls were captured, the calls are kept in a rescue file
under the temporary directory, and the error names it.

    bio record --cassette tests/cassettes/agent-loop-live.json catalog/examples/agent_loop/live.yaml

``bio replay PATH`` then re-runs it with no network.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bio record", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("spec", help="path to the experiment .yaml")
    parser.add_argument("--cassette", required=True, metavar="PATH", help="the cassette file to write (must not exist)")
    parser.add_argument("--out", metavar="DIR", default=None, help="run directory (default: a temporary one)")
    parser.add_argument("-v", "--verbose", action="store_true", help="per-trial progress")
    return parser


def record_command(args: list[str], verbose: bool = False) -> int:
    from alienbio.suite.cassette import record_cassette
    from alienbio.suite.experiment import load_spec

    try:
        ns = _parser().parse_args(args)
    except SystemExit as exc:
        return int(exc.code or 0)
    verbose = verbose or ns.verbose

    def progress(message: str) -> None:
        if verbose:
            print(message)

    try:
        spec = load_spec(ns.spec)
        doc = record_cassette(spec, Path(ns.cassette), out_dir=ns.out, progress=progress, notes=print)
    except (FileNotFoundError, FileExistsError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    errors = sum(1 for r in doc["records"] if r.get("error"))
    print(f"cassette: {ns.cassette} — {len(doc['calls'])} provider call(s), {len(doc['records'])} record(s)")
    if errors:
        print(f"warning: {errors} of {len(doc['records'])} record(s) are error trials", file=sys.stderr)
    return 0
