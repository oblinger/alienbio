"""the metamorphic relations: transformations that must not change a run (exit 1 on a break).

    bio verify-relations                         every relation over every scripted catalog zero
    bio verify-relations SPEC...                 every relation over the named spec files
    bio verify-relations --relation NAME [...]   one relation (repeatable)
    bio verify-relations --list                  the registered relations

Each relation runs the spec twice (or more) under a transformation believed
not to matter — probes on/off, an interrupted-and-resumed run, opaque vs
transparent names, the axes reversed, concurrency 1 vs 8, the spec through
its manifest, the store aggregated twice — and compares what must not
change. Scripted agents only; nothing is spent.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bio verify-relations", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("specs", nargs="*", metavar="SPEC", help="experiment spec files (default: the catalog zeros)")
    parser.add_argument("--relation", action="append", metavar="NAME", help="run only this relation (repeatable)")
    parser.add_argument("--list", action="store_true", help="list the registered relations and exit")
    return parser


def catalog_zeros() -> list[Path]:
    """Every ``catalog/experiments/*.yaml`` whose agents are all scripted."""
    from alienbio.suite.spec import REPO_ROOT, agent_kinds_in_play, load_spec

    root = REPO_ROOT / "catalog" / "experiments"
    if not root.is_dir():
        raise FileNotFoundError(f"no catalog at {root} (run from a checkout, or name the spec files)")
    return [p for p in sorted(root.glob("*.yaml")) if "llm" not in agent_kinds_in_play(load_spec(p))]


def verify_relations_command(args: list[str], verbose: bool = False) -> int:
    from alienbio.suite.metamorphic import RELATIONS, check_all

    try:
        ns = _parser().parse_args(args)
    except SystemExit as exc:  # argparse already printed usage (or help)
        return int(exc.code or 0)
    if ns.list:
        for rel in RELATIONS.values():
            print(f"{rel.name:<15} {rel.transform}  ->  must not change: {rel.invariant}")
        return 0
    unknown = [n for n in ns.relation or () if n not in RELATIONS]
    if unknown:
        print(f"bio verify-relations: unknown relation(s) {unknown}; one of {sorted(RELATIONS)}", file=sys.stderr)
        return 2
    try:
        specs = [Path(s) for s in ns.specs] or catalog_zeros()
    except FileNotFoundError as exc:
        print(f"bio verify-relations: {exc}", file=sys.stderr)
        return 2
    failed = 0
    for path in specs:
        if verbose:
            print(f"# {path}", file=sys.stderr)
        try:
            verdicts = check_all(path, names=ns.relation)
        except (ValueError, OSError, KeyError) as exc:
            # OSError covers FileNotFoundError and any filesystem refusal in a
            # relation's work directory: a clear exit 2, never a traceback.
            print(f"bio verify-relations: {path}: {exc}", file=sys.stderr)
            return 2
        for verdict in verdicts:
            print(verdict.line())
            failed += not verdict.ok
    total = len(specs) * len(dict.fromkeys(ns.relation or RELATIONS))
    print(f"{total - failed} of {total} held", file=sys.stderr)
    return 1 if failed else 0
