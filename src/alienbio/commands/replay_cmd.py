"""re-run a cassette's pipeline against its recorded provider replies, no network (M-Harden H4; $0)

    bio replay CASSETTE [SPEC] [--out DIR] [--update-records] [-v]

Loads SPEC (default: the spec file the cassette names), runs it with every
provider call answered from CASSETTE in recorded order, and exits 1 on the
first problem: a request the cassette lacks or that differs (named by call
index, channel, turn and the first differing field), calls the replay never
made, or a record differing from the recorded one (``wall_time_s`` aside).
``--update-records`` rewrites the cassette's records from the replay when
every call matched — following a deliberate record change without a paid
re-capture; refused when SPEC differs from the spec the cassette records
(re-record instead). Refused for a spec a cassette may not hold (row 1059 Q1 = A).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bio replay", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cassette", help="the cassette file")
    parser.add_argument("spec", nargs="?", default=None, help="the experiment .yaml (default: the one the cassette names)")
    parser.add_argument("--out", metavar="DIR", default=None, help="run directory (default: a temporary one)")
    parser.add_argument("--update-records", action="store_true",
                        help="rewrite the cassette's records from the replay when every call matched "
                             "(refused under a spec that differs from the recorded one)")
    parser.add_argument("-v", "--verbose", action="store_true", help="per-trial progress")
    return parser


def replay_command(args: list[str], verbose: bool = False) -> int:
    from alienbio.suite.cassette import replay_cassette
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
        spec = load_spec(ns.spec) if ns.spec is not None else None
        result = replay_cassette(
            Path(ns.cassette), spec, out_dir=ns.out, update_records=ns.update_records, progress=progress
        )
    except (FileNotFoundError, FileExistsError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    for note in result.notes:
        print(note)
    if not result.ok:
        for problem in result.problems:
            print(f"replay: DIVERGED — {problem}", file=sys.stderr)
        return 1
    tail = " (records rewritten from the replay)" if result.updated else ""
    print(f"replay: ok — {result.calls} provider call(s), {result.records} record(s) matched{tail}")
    return 0
