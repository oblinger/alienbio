"""run / resume / aggregate / report a declared experiment; models refreshes the pin snapshot.

Usage:
    bio suite run <spec.yaml> [--out DIR] [--dry] [--cost-band X] [-v]
                                                    # Run (or dry-preview) an ExperimentSpec;
                                                    #   --cost-band X exits 1 when the spend per llm
                                                    #   trial is off the estimate by more than X-fold
    bio suite resume <DIR> [--cost-ceiling USD]     # Resume a crashed/partial run (strict: today's rules);
                                                    #   --cost-ceiling replaces the ceiling (never below the spend);
                                                    #   without it the yaml's ceiling must equal the run's last one
    bio suite aggregate <DIR>                       # Rebuild map.json/map.csv from records.jsonl alone
    bio suite report <DIR>                          # Print + rewrite report.txt (and key.png) from the record store
    bio suite models                                # Refresh the recorded models.list snapshot (T016; free)

run and resume exit 1 when every landed live-model trial is an error record
(when no live-model trial landed: every landed trial). When only some are, they
exit 0; either way the error census and the resume command that retries them
print on stderr. A provider account with no credit ends that provider's trials
at the first refused call; other providers' trials and scripted ones run on.

See ``alienbio.suite.experiment`` for the spec format, the ``DRAFTERS``/
``AGENTS`` registries, and the no-peeking guard.
"""

from __future__ import annotations

import argparse
import dataclasses
import math
import sys
from pathlib import Path
from typing import Optional

from alienbio.suite.experiment import (
    aggregate,
    load_spec,
    preflight,
    render_report,
    run_experiment,
    spec_from_manifest,
)
from alienbio.suite.cost_conformance import WARN_RATIO, CostBandError, validate_cost_band
from alienbio.suite.guards import resolved_out_dir
from alienbio.suite.report_text import error_census_lines
from alienbio.suite.spec import (
    ExperimentSpec,
    _validate_cost_ceiling,
    planned_indices,
    planned_trials,
    source_relpath,
    spec_to_dict,
    with_source,
)
from alienbio.suite.store import (
    _model_axis_levels,
    _single_model,
    _usd,
    directory_spend_usd,
    read_manifest,
    resume_ceiling,
)


SUITE_USAGE = (
    "bio suite run <spec.yaml> [--out DIR] [--dry] [--cost-band X] [-v] | resume <DIR> [--cost-ceiling USD] [--cost-band X] | "
    "aggregate <DIR> | report <DIR> | models"
)


def _parser() -> argparse.ArgumentParser:
    """One argparse parser per verb (T057 proposal 7). The hand-rolled loop
    this replaces sent any unknown token to the positional list, so
    ``--dryy`` on a live spec ran it for real, a bare ``--out`` became "no
    ``--out``", and ``-v`` after the verb was silently lost."""
    parser = argparse.ArgumentParser(prog="bio suite", description=__doc__, add_help=True,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    # ``-v`` is accepted between ``suite`` and its verb as well as after the
    # verb: ``bio suite -v run x.yaml`` was an exit-2 "unrecognized
    # arguments" (T088 cli 3). Its own dest, so the verb's ``-v`` default
    # (False) cannot overwrite it.
    parser.add_argument("-v", "--verbose", dest="verbose_suite", action="store_true",
                        help="per-trial progress (also accepted after the verb)")
    verbs = parser.add_subparsers(dest="verb", metavar="run|resume|aggregate|report|models")

    def verbose(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("-v", "--verbose", action="store_true", help="per-trial progress")

    run = verbs.add_parser("run", help="run (or --dry preview) an ExperimentSpec")
    run.add_argument("spec", help="path to the experiment .yaml")
    run.add_argument("--out", metavar="DIR", help="run directory (default: runs/<name>)")
    run.add_argument("--dry", action="store_true", help="print the plan and every preflight verdict; run nothing")
    # M-Harden.1 (H6) — the tripwire on the estimate people plan against.
    run.add_argument(
        "--cost-band", metavar="X", type=float, default=None,
        help="fail (exit 1, after the run's outputs are written) when the actual spend per llm trial "
        "differs from the dry-run estimate by more than X-fold either way (X >= 1). Without it a run "
        f"only warns beyond {WARN_RATIO:g}x; the comparison is always stamped on manifest.json "
        "as cost_conformance",
    )
    verbose(run)
    for verb, doc in (
        ("resume", "resume a crashed or partial run from its manifest"),
        ("aggregate", "rebuild map.json/map.csv from records.jsonl alone"),
        ("report", "print and rewrite report.txt (and key.png) from the record store"),
    ):
        sub = verbs.add_parser(verb, help=doc)
        sub.add_argument("dir", help="the run directory")
        if verb == "resume":
            # T091 Q1 — a run the ceiling stopped re-stopped at once from the
            # CLI: the manifest's ceiling was the only one it could use.
            sub.add_argument(
                "--cost-ceiling", metavar="USD", type=float, default=None,
                help="replace the run's cost ceiling for this and later presses (> 0; the "
                "directory's budget, so never below what its records already spent). Without "
                "it a resume refuses when the experiment file's ceiling differs from the "
                "run's last one",
            )
            # The run's band rides its manifest (a resume given none keeps
            # it), so a run that failed its band needs a way to widen it:
            # without this flag every later resume re-raised.
            sub.add_argument(
                "--cost-band", metavar="X", type=float, default=None,
                help="replace the run's cost band (X >= 1) for this and later presses; without it "
                "a resume checks against the band the run started under",
            )
        verbose(sub)
    verbose(verbs.add_parser("models", help="refresh the recorded models.list snapshot (free)"))
    return parser


def suite_command(args: list[str], verbose: bool = False) -> int:
    """Dispatch ``bio suite <verb> ...`` to its handler.

    Args:
        args: Command arguments ``[verb, ...]``.
        verbose: Enable verbose (per-trial progress) output.

    Returns:
        Exit code (0 success, 1 a reported user error or a run whose every
        landed live-model trial is an error record, 2 bad usage).
    """
    parser = _parser()
    try:
        ns = parser.parse_args(args)
    except SystemExit as exc:  # argparse already printed usage + the error
        return int(exc.code or 0)
    if ns.verb is None:
        parser.print_usage(sys.stderr)
        return 2
    verbose = verbose or bool(getattr(ns, "verbose", False)) or ns.verbose_suite
    try:
        if ns.verb == "run":
            return _run(ns.spec, ns.out, ns.dry, verbose, cost_band=ns.cost_band)
        if ns.verb == "resume":
            return _resume(ns.dir, verbose, cost_ceiling=ns.cost_ceiling, cost_band=ns.cost_band)
        if ns.verb == "aggregate":
            return _aggregate_cmd(ns.dir, verbose)
        if ns.verb == "report":
            return _report_cmd(ns.dir, verbose)
        return _models_cmd(verbose)
    except (FileNotFoundError, FileExistsError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


def _grid(spec: ExperimentSpec) -> tuple[int, int]:
    """``(conditions, trials planned)`` for ``spec``."""
    grid_size = 1
    for _name, levels in spec.axes:
        grid_size *= len(levels)
    return grid_size, planned_trials(spec)


def _resume_preview_spec(
    cli_spec: ExperimentSpec, cli_path: str, resolved_out: Path
) -> tuple[ExperimentSpec, list[str], Optional[str]]:
    """The spec ``bio suite resume DIR`` would use for ``resolved_out`` — the
    one its manifest names (T091 AC4) — and the lines saying so: which spec
    the verdicts are for, and, when the yaml on the command line differs
    from it, that difference as drift. A directory with no readable
    manifest previews the command-line spec (its ``resume`` check refuses).
    A manifest whose spec cannot be loaded raises, as the resume would.

    The third element is the flagless resume's ceiling refusal (row 1430
    M1: :func:`resume_ceiling`, the rule the resume applies), or ``None``
    with the spec carrying the ceiling the resume would run under."""
    manifest_path = resolved_out / "manifest.json"
    try:
        manifest = read_manifest(manifest_path)
    except (OSError, ValueError):
        return cli_spec, [], None
    if not isinstance(manifest, dict) or not isinstance(manifest.get("spec"), dict):
        return cli_spec, [], None
    spec = spec_from_manifest(manifest, current=True)
    refusal: Optional[str] = None
    try:
        ceiling, _was = resume_ceiling(manifest, spec)
        spec = with_source(dataclasses.replace(spec, cost_ceiling_usd=ceiling), spec.source)
    except ValueError as exc:
        refusal = str(exc)
    named = manifest.get("spec_path")
    lines = [
        "preview: verdicts for the spec the manifest names "
        + (f"({named})" if named else "(its recorded spec — the run names no file)")
        + ", which `bio suite resume` uses"
    ]
    mine, theirs = spec_to_dict(cli_spec), spec_to_dict(spec)
    differ = sorted(k for k in set(mine) | set(theirs) if mine.get(k) != theirs.get(k))
    other_file = named is not None and str(named) != source_relpath(cli_path)
    if differ or other_file:
        what = f"differs on {differ}" if differ else "describes the same spec"
        file_note = f" (the manifest names {named})" if other_file else ""
        lines.append(
            f"preview: drift — the yaml on the command line ({source_relpath(cli_path)}){file_note} {what}; "
            "`bio suite resume` ignores it"
        )
    return spec, lines, refusal


def _run(
    spec_path: str, out_dir: Optional[str], dry: bool, verbose: bool, cost_band: Optional[float] = None
) -> int:
    if cost_band is not None:
        try:
            cost_band = validate_cost_band(cost_band)
        except ValueError:
            raise ValueError(
                f"bio suite run: --cost-band must be a finite number >= 1 (a ratio either way of the "
                f"estimate), got {cost_band!r}"
            ) from None
    spec = load_spec(spec_path)
    grid_size, trials_planned = _grid(spec)

    if dry:
        # T057 — the same preflight the run makes, every verdict printed;
        # exit 1 when the run would refuse (it used to print two of the
        # guards and exit 0 on a spec the run then refused).
        # T091 Y7 — an out dir that already holds records is previewed as
        # the resume ``bio suite resume <DIR>`` would make (the ``resume``,
        # ``records-readable`` and recorded-worlds checks print, with any
        # re-draft note); ``bio suite run`` itself refuses such a directory.
        # An empty one previews the run (the resume checks print skipped).
        # T091 AC4 — previewed against the spec the manifest names (what the
        # resume loads), not the yaml on the command line; a difference
        # between the two is printed as drift.
        resolved_out = resolved_out_dir(spec, out_dir)
        resuming = (resolved_out / "records.jsonl").exists()
        preview_lines: list[str] = []
        ceiling_refusal: Optional[str] = None
        if resuming:
            spec, preview_lines, ceiling_refusal = _resume_preview_spec(spec, spec_path, resolved_out)
            grid_size, trials_planned = _grid(spec)
            out_dir = str(resolved_out)
        flight = preflight(spec, out_dir=out_dir, resume=resuming)
        if resuming:
            print(
                f"preview: resume — {flight.out_dir} already holds records.jsonl; these are the verdicts of "
                f"`bio suite resume {flight.out_dir}` (`bio suite run` refuses this directory)"
            )
            for line in preview_lines:
                print(line)
        print(f"name: {spec.name}")
        print(f"conditions: {grid_size}")
        print(f"trials planned: {trials_planned}")
        if spec.trial_indices is not None:
            for label, indices in planned_indices(spec).items():
                print(f"trial indices: {label or '(condition)'}: {len(indices)}, from {indices[0]} to {indices[-1]}")
        print(f"drafter: {spec.drafter}")
        print(f"agent: {spec.agent}")
        # The model in force, as the manifest names it: PINNED_MODEL on a
        # live arm with no `model:` (this printed `model: None` beside an
        # estimate priced on PINNED_MODEL), the levels under a `model` axis.
        swept_models = _model_axis_levels(spec)
        print(f"model: {', '.join(swept_models) if swept_models else _single_model(spec)}")
        print(f"out_dir: {flight.out_dir}")
        for line in flight.lines():
            print(line)
        estimate = flight.estimate
        if estimate is None:
            print("estimated cost: unavailable (pricing refused above)")
        elif estimate.llm_trials == 0:
            print("estimated cost: $0.00, no llm arm")
        else:
            print(
                f"estimated cost: ${estimate.usd:.4f} for {estimate.llm_trials} llm "
                f"trials x {estimate.turns_per_trial} turns — {estimate.formula}"
            )
        ceiling = spec.cost_ceiling_usd
        print(f"cost ceiling: {'none' if ceiling is None else f'${ceiling:.4f}'}")
        if cost_band is not None:
            print(f"cost band: {cost_band:g}x (actual per llm trial vs the estimate, checked at run end)")
        if ceiling_refusal is not None:
            # Row 1430 M1 — the resume's own ceiling rule, so the preview
            # refuses exactly when ``bio suite resume`` would.
            print(f"preflight: REFUSED — {ceiling_refusal}")
            return 1
        if not flight.ok:
            print(f"preflight: REFUSED — {flight.refusal}")
            return 1
        print("preflight: ok")
        return 0

    def progress(message: str) -> None:
        if verbose:
            print(message)

    # M-Harden.1 — a cost-model warning prints without ``-v``; a run outside
    # ``--cost-band`` raises CostBandError (a ValueError: exit 1, "Error: …").
    resolved_out = str(resolved_out_dir(spec, out_dir))
    try:
        rmap = run_experiment(
            spec, out_dir=out_dir, resume=False, progress=progress, notes=print, cost_band=cost_band
        )
    except CostBandError as exc:
        _report_finish(exc.rmap, spec, trials_planned, resolved_out)
        raise
    return _report_finish(rmap, spec, trials_planned, resolved_out)


def _report_finish(rmap, spec: ExperimentSpec, trials_planned: int, out_dir: str) -> int:
    """What a finished ``run`` or ``resume`` says on stderr, and its exit
    code. A run outside its cost band says it too, before the band's error:
    an account with no credit is the likelier cause to act on."""
    _report_stop(rmap, trials_planned)
    return _report_errors(rmap, spec, out_dir)


def _report_errors(rmap, spec: ExperimentSpec, out_dir: str) -> int:
    """The exit code a finished ``run`` or ``resume`` earns: 1 when every
    landed live-model trial (agent ``llm``) is an error record, else 0. A
    scripted arm's clean trials do not count: they measure nothing about the
    model. Where no live-model trial landed, every landed trial counts. Any
    error record prints the census and how to retry on stderr, so a partial
    failure, which exits 0, is not silent."""
    errors = [r for r in rmap.records if r.is_error]
    if not errors:
        return 0
    for line in error_census_lines(errors):
        print(f"bio suite: {line}", file=sys.stderr)
    live = [r for r in rmap.records if dict(r.condition_key).get("agent", spec.agent) == "llm"]
    failed = all(r.is_error for r in live or rmap.records)
    if len(errors) == len(rmap.records):
        which = "every landed trial"
    elif failed:
        which = f"every landed live-model trial ({len(live)} of {len(rmap.records)} landed trials)"
    else:
        which = f"{len(errors)} of {len(rmap.records)} landed trials"
    kept = " (TaintError records are kept, not retried)" if any(r.error_class == "TaintError" for r in errors) else ""
    print(
        f"bio suite: {which} ended in an error record; `bio suite resume {out_dir}` retries them{kept}",
        file=sys.stderr,
    )
    return 1 if failed else 0


def _report_stop(rmap, trials_planned: int) -> None:
    """One stderr line per early stop — each provider account that ran out of
    credit, and the cost ceiling: a partial run exited 0 with no
    output, indistinguishable from a finished one without ``-v`` (T088
    suite_cmd 2). The stop itself never sets the exit code
    (:func:`_report_errors` does); ``manifest.json`` carries
    ``stopped_reason``."""
    for stop in rmap.provenance.no_credit:
        print(
            f"bio suite: stopped early (no_credit) after {len(rmap.records)} of {trials_planned} trials: "
            f"{stop.message}. Skipped {stop.trials_skipped} {stop.provider} trial(s) in {stop.conditions_skipped} "
            "condition(s). The records so far are kept; add credit, then resume",
            file=sys.stderr,
        )
    if rmap.provenance.stopped_by_hook:
        print(
            f"bio suite: stopped early (cost_ceiling) after {len(rmap.records)} of "
            f"{trials_planned} trials; see manifest.json stopped_reason",
            file=sys.stderr,
        )


def _resume(
    out_dir: str, verbose: bool, cost_ceiling: Optional[float] = None, cost_band: Optional[float] = None
) -> int:
    manifest_path = Path(out_dir) / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"bio suite resume: no manifest.json in {out_dir}")
    if cost_ceiling is not None:
        # The spec's own value check, so the message is the spec's; a NaN or
        # an infinity is not a budget (``nan <= 0`` is False).
        if not math.isfinite(cost_ceiling):
            raise ValueError(f"bio suite resume: --cost-ceiling must be a finite number, got {cost_ceiling!r}")
        try:
            cost_ceiling = _validate_cost_ceiling(cost_ceiling)
        except ValueError:
            # T091 BD6 — the spec's rule, the flag's name: the spec key is not
            # what the user typed.
            raise ValueError(f"bio suite resume: --cost-ceiling must be > 0, got {cost_ceiling!r}") from None

    if cost_band is not None:
        try:
            cost_band = validate_cost_band(cost_band)
        except ValueError:
            raise ValueError(
                f"bio suite resume: --cost-band must be a finite number >= 1 (a ratio either way of the "
                f"estimate), got {cost_band!r}"
            ) from None

    manifest = read_manifest(manifest_path)
    # T091 E1 — the experiment file as it is now (its helpers registered, and
    # an edit to it caught by the resume's drift check), when the manifest
    # names one; else the manifest's own spec.
    spec = spec_from_manifest(manifest, current=True)

    # T091 Q1 — ``--cost-ceiling`` replaces the ceiling; the resume guard
    # refuses one below the directory's spend (the rule lives there only),
    # and the run appends it to ``cost_ceiling_history``. ``replace`` drops
    # ``source`` (T091 Y3), so the spec_path is carried back on.
    # Row 1430 M2 — without the flag, the directory's last ceiling and the
    # experiment file's must agree (``resume_ceiling`` refuses otherwise,
    # naming both); neither is carried silently.
    ceiling, was = resume_ceiling(manifest, spec, cost_ceiling)
    spec = with_source(dataclasses.replace(spec, cost_ceiling_usd=ceiling), spec.source)
    if cost_ceiling is None:
        print(f"cost ceiling: {_usd(ceiling)} (the run's last ceiling and the experiment file's)")
    else:
        spent_usd: Optional[float]
        try:
            spent_usd = directory_spend_usd(Path(out_dir), spec)
        except (OSError, ValueError):  # a torn store: the resume's own check names it
            spent_usd = None
        spent = "unreadable" if spent_usd is None else f"${spent_usd:.4f}"
        # T091 BD6 — a ceiling equal to the spend is accepted (the guard
        # refuses only below it) and the grid stops before its first trial;
        # the banner says so rather than leaving a silent re-stop.
        already = (
            " — the new budget is already spent, the run will stop at once"
            if spent_usd is not None and cost_ceiling == spent_usd
            else ""
        )
        print(f"cost ceiling: {_usd(cost_ceiling)} (was {_usd(was)}; directory spent {spent}{already})")

    def progress(message: str) -> None:
        if verbose:
            print(message)

    # T091 Y7 — a note (the re-drafted pre-stamp store being stamped) prints
    # without ``-v``: a plain resume restamped a store silently.
    # A ceiling the stop overshot (or one set below the spend) refuses with
    # the engine's message, which names the flag (T091 BD5).
    if cost_band is not None:
        print(f"cost band: {cost_band:g}x (replaces the run's band for this and later presses)")
    trials_planned = _grid(spec)[1]
    try:
        rmap = run_experiment(
            spec, out_dir=out_dir, resume=True, progress=progress, notes=print, cost_band=cost_band
        )
    except CostBandError as exc:
        _report_finish(exc.rmap, spec, trials_planned, out_dir)
        raise
    return _report_finish(rmap, spec, trials_planned, out_dir)


def _recorded(out_dir: str, verb: str):
    """The run's manifest and its recorded spec (T091 Y2: read-only verbs
    rebuild it with ``validation="recorded"``, so a rule the run predates is
    a note, not a refusal)."""
    manifest_path = Path(out_dir) / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"bio suite {verb}: no manifest.json in {out_dir}")
    manifest = read_manifest(manifest_path)
    return manifest, spec_from_manifest(manifest)


def _recorded_notes(spec) -> list[str]:
    """The header lines naming each run-only rule the recorded spec breaks
    and each agent or drafter it names that is no longer registered."""
    if not spec.recorded_warnings:
        return []
    return [
        "Recorded-spec notes — rules this run predates, or an agent or drafter no longer registered "
        "(read here as notes; a resume refuses them):",
        *(f"  - {note}" for note in spec.recorded_warnings),
        "",
    ]


def _aggregate_cmd(out_dir: str, verbose: bool) -> int:
    _manifest, spec = _recorded(out_dir, "aggregate")
    for line in _recorded_notes(spec):
        print(line, file=sys.stderr)
    rmap = aggregate(out_dir, spec=spec)
    (Path(out_dir) / "map.json").write_text(rmap.to_json())
    (Path(out_dir) / "map.csv").write_text(rmap.to_csv())
    if verbose:
        print(f"wrote map.json/map.csv to {out_dir}")
    return 0


def _report_cmd(out_dir: str, verbose: bool) -> int:
    manifest, spec = _recorded(out_dir, "report")
    rmap = aggregate(out_dir, spec=spec)
    text = "\n".join([*_recorded_notes(spec), render_report(rmap, manifest)])
    print(text)
    (Path(out_dir) / "report.txt").write_text(text)
    from alienbio.suite.plots import write_key_figure

    png = write_key_figure(rmap, out_dir, readout=(manifest.get("spec") or {}).get("key_readout"))
    if png is not None and verbose:
        print(f"bio suite report: wrote {png}")
    return 0


def _models_cmd(verbose: bool) -> int:
    """``bio suite models`` — refresh the recorded ``models.list`` snapshot
    that lets an undated generation id count as pinned (T016)."""
    del verbose
    from ..suite.llm_agent import fetch_models_snapshot, write_models_snapshot

    try:
        models = fetch_models_snapshot()
    except RuntimeError as exc:  # no key: a refusal, not a traceback (T088 suite_cmd 1)
        raise ValueError(str(exc)) from exc
    except Exception as exc:  # the provider's own error (auth, network)
        raise ValueError(f"bio suite models: the provider call failed: {type(exc).__name__}: {exc}") from exc
    path = write_models_snapshot(models)
    for model_id, created in models.items():
        print(f"{model_id}  {created}")
    print(f"{len(models)} models recorded -> {path}")
    return 0
