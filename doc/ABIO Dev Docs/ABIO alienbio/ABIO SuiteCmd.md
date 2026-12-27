---
description: "`commands/suite_cmd`: the `bio suite` verb — `run` (and its `--dry` preflight printout), `resume`, `aggregate`, `report` and `models`, each a thin call into the experiment pipeline, with the parser, the printed plan and the exit codes. Source: `src/alienbio/commands/suite_cmd.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO SuiteCmd](ABIO%20SuiteCmd.md) 
# ABIO SuiteCmd
The page for the `bio suite` verb: what each of its five subverbs calls in the experiment pipeline, what `--dry` prints and when it refuses, and what reaches the terminal and the exit code.

![ABIO SuiteCmd](ABIO%20SuiteCmd.svg) 
*The dry run* is the topic behind the `--dry` branch: it runs the same `preflight` the real run raises from, prints every verdict, and creates nothing; *What reaches the terminal* governs the ‡ on `run`, which without `-v` prints only a stop line when the cost ceiling ended the grid, and returns 0 either way.

`suite_cmd.py` is the only verb module with logic of its own, so it has a page; it is reached from the front door ([ABIO CLI](ABIO%20CLI.md)). Everything it runs lives in `alienbio.suite`: the spec and its loader on [ABIO ExperimentSpec](../ABIO%20suite/ABIO%20ExperimentSpec.md), the guards and `preflight` on [ABIO Guards](../ABIO%20suite/ABIO%20Guards.md), the record store and manifest on [ABIO Store](../ABIO%20suite/ABIO%20Store.md), the grid on [ABIO MassTrialRunner](../ABIO%20suite/ABIO%20MassTrialRunner.md), the model snapshot on [ABIO LLMAgent](../ABIO%20suite/ABIO%20LLMAgent.md). It imports through the `suite.experiment` facade plus two private helpers of `suite/store.py` and `resolved_out_dir` from `suite/guards.py`. The run directory's files are described on [ABIO Suite Runtime](../../ABIO%20Architecture/ABIO%20Suite%20Runtime.md).



## suite_cmd Interface
One public function, the five handlers it dispatches to, the two helpers the read-only handlers share, and the two `run` uses for its plan. Every handler takes plain values from the parsed namespace and returns an exit code.

| suite_cmd | |
| --- | --- |
| [suite_command](#^suite-command) | Parse and dispatch one subverb |
| [SUITE_USAGE](#^suite-usage) | The one-line usage string |
| [_parser](#^parser) | One argparse subparser per subverb |
| [_run](#^run) | `run`, or the `--dry` printout |
| [_resume](#^resume) | Resume from the experiment file as it is now |
| [_aggregate_cmd](#^aggregate-cmd) | Rebuild `map.json` / `map.csv` |
| [_report_cmd](#^report-cmd) | Print and rewrite `report.txt`, draw `key.png` |
| [_models_cmd](#^models-cmd) | Refresh the model-id snapshot |
| [_recorded](#^recorded) | Manifest and recorded spec for a read |
| [_recorded_notes](#^recorded-notes) | Header lines naming broken rules and vanished names |
| [_report_stop](#^report-stop) | One stderr line for an early stop |
| [_report_errors](#^report-errors) | The error census and the exit code |
| [_grid](#^grid) | Conditions and trials planned |
| [_resume_preview_spec](#^resume-preview-spec) | The spec a resume preview checks, and its drift |

**suite_command**`(args: list[str], verbose: bool = False) -> int`
    Parses `args`; an argparse error or `--help` returns argparse's code (2 or 0) after argparse printed. No subverb prints the usage to stderr and returns 2. `verbose` is the front door's flag ORed with a `-v` placed between `suite` and the subverb (the suite parser's own `verbose_suite`) and the subverb's `-v`. A `FileNotFoundError`, `FileExistsError` or `ValueError` from a handler prints `Error: …` to stderr and returns 1; any other exception propagates as a traceback. ^suite-command

**SUITE_USAGE**`: str`
    `"bio suite run <spec.yaml> [--out DIR] [--dry] [--cost-band X] [-v] | resume <DIR> [--cost-ceiling USD] | aggregate <DIR> | report <DIR> | models"`. Kept for callers; the parser builds its own usage. ^suite-usage

**_parser**`() -> argparse.ArgumentParser`
    `prog="bio suite"`, the module docstring as description, a suite-level `-v/--verbose` (dest `verbose_suite`, so `bio suite -v run x.yaml` works), and a subparser each for `run` (`spec`, `--out DIR`, `--dry`, `--cost-band X`, a float; M-Harden.1), `resume` (`dir`, `--cost-ceiling USD`, a float; T091 Q1), `aggregate` and `report` (`dir`), and `models`, every one with `-v/--verbose`. An unknown flag is an error (T057: the hand loop it replaced ran `--dryy` on a live spec). ^parser

**_run**`(spec_path, out_dir, dry, verbose) -> int`
    `load_spec(spec_path)`. With `--dry`, runs `preflight(spec, out_dir=out_dir, resume=R)`, `R` true when `guards.resolved_out_dir(spec, out_dir)` already holds `records.jsonl` (a resume preview, T091 Y7), and prints the plan (§ [The dry run](#the-dry-run)); on a resume preview the checks run against the spec the manifest names ([_resume_preview_spec](#^resume-preview-spec), T091 AC4), not the command-line yaml. Returns 1 when a check refused and 0 otherwise. Without it, calls `run_experiment(spec, out_dir=out_dir, resume=False, progress=…, notes=print, cost_band=…)`, printing progress lines only under `-v` (a `cost:` line beyond 1.5x prints without it), hands the returned map to `_report_stop` and returns `_report_errors`' exit code. `--cost-band X` is checked first by [ABIO CostConformance](../ABIO%20suite/ABIO%20CostConformance.md)'s `validate_cost_band`, rewrapped to name the flag (`bio suite run: --cost-band must be a finite number >= 1 …`, exit 1, nothing loaded); `--dry` prints `cost band: Xx …` under `cost ceiling:`; a run outside the band raises `CostBandError`, a `ValueError`, whose `rmap` gives the stop lines and the census first, so exit 1 with `Error: cost: … outside the cost band Xx — the run finished …` (`— the grid stopped early (cost_ceiling) after N of M trials …` when the ceiling stopped it, beside `_report_stop`'s own line). A run directory that already holds records raises `FileExistsError` (exit 1); `bio suite run` never resumes. ^run

**_resume**`(out_dir, verbose, cost_ceiling=None) -> int`
    Reads `<DIR>/manifest.json` through `store.read_manifest`, rebuilds the spec with `spec_from_manifest(manifest, current=True)` and calls `run_experiment(..., resume=True, notes=print)`, then `_report_stop` against the spec's planned trials, and returns `_report_errors`' exit code. When the manifest names a `spec_path`, that file is re-loaded as it is now (its `_includes_` helpers registered), so an edit to it is caught by the resume's drift check; a resume always reloads it, and a recorded path that no longer exists refuses, naming it. A Python-built or replaced spec (no `spec_path`) is read from the manifest's `spec` after its recorded `helper_modules` run, and keeps them (T091 AC2). The resume's `preflight` then refuses a store stamped with another `world_scheme`, or whose recorded worlds this code no longer re-drafts identically ([ABIO Guards](../ABIO%20suite/ABIO%20Guards.md) § Resume and the seed scheme); an unstamped store that passes is stamped, and the note saying so prints without `-v` through the `notes=` callback (T091 Y7; progress lines still need `-v`). The resume is strict: the spec is validated with `validation="run"`, so a rule the run predates refuses here though `aggregate` and `report` only note it. A missing manifest is `FileNotFoundError`. `--cost-ceiling USD` (T091 Q1) replaces `spec.cost_ceiling_usd` before the run (`dataclasses.replace`, the spec's `source` carried back with `with_source`): a NaN or infinity refuses first (`--cost-ceiling must be a finite number`), then the spec's own `_validate_cost_ceiling`, its message rewrapped to name the flag (`bio suite resume: --cost-ceiling must be > 0, got 0.0`; it named the spec key, T091 BD6), both before the manifest is read. The resume guard keeps the one rule: a ceiling below `directory_spend_usd` refuses ([ABIO Guards](../ABIO%20suite/ABIO%20Guards.md) § Resume), and `run_experiment` appends the new value to the manifest's `cost_ceiling_history`; lowering it to anything at or above the spend is allowed. That refusal's own text ends `` (`bio suite resume DIR --cost-ceiling USD` sets a new one)``, written by the resume guard, so `bio suite run --dry` on the directory prints it too (T091 BD5: the CLI added it in `_resume` only) — the hint matters because a ceiling stop lands after the trial that crossed it, so the directory has usually spent more than its own ceiling and a plain resume refuses. Without the flag, `store.resume_ceiling` decides: the directory's last ceiling (the manifest's `cost_ceiling_history[-1]`, validated by `store.manifest_ceiling_history`; its spec's ceiling on an older manifest or an empty history) and the experiment file's must agree, and when they differ the resume refuses before any check runs — `bio suite resume: the run's last cost ceiling is none but the experiment file says $5.0000; pass `--cost-ceiling USD` to choose the ceiling for this and later presses` (row 1430 verifier M2: `f1c42b1` carried `history[-1]` silently, so a `null` run whose yaml was edited to 5.0 ran on uncapped to $12; before it the yaml's value silently won, so a raised flag was dropped on the next press). A malformed history (not a list, an entry not `null` or a positive finite number) refuses naming `manifest.json` (verifier L1). Before the run, without `-v`, one banner line: with no flag, `cost ceiling: $8.5000 (the run's last ceiling and the experiment file's)` (`none` for no ceiling); with the flag, `cost ceiling: $12.0000 (was $6.0000; directory spent $5.9130)`, and when the new ceiling equals the spend exactly (accepted; the grid stops before its first trial) the line ends `— the new budget is already spent, the run will stop at once` (T091 BD6), "was" the manifest's last `cost_ceiling_history` entry (its spec's ceiling on an older manifest), the spend `unreadable` on a torn store (the resume's own check then names it). `bio suite run --dry` on a run directory applies the same flagless rule (the flag is not on `run`), so it refuses where the plain resume would ([_resume_preview_spec](#^resume-preview-spec)). ^resume

**_aggregate_cmd**`(out_dir, verbose) -> int`
    `_recorded(out_dir, "aggregate")`, prints `_recorded_notes(spec)` to stderr, then `aggregate(out_dir, spec=spec)` from the record store alone and writes `map.json` and `map.csv` beside it. The recorded spec runs the manifest's `helper_modules` directly and never re-reads the yaml, so a deleted, moved or edited experiment file still aggregates; a missing or out-of-catalog helper refuses, naming it. ^aggregate-cmd

**_report_cmd**`(out_dir, verbose) -> int`
    `_recorded(out_dir, "report")`, rebuilds the map with `aggregate(out_dir, spec=spec)`, renders it with `render_report(rmap, manifest)` below the `_recorded_notes(spec)` lines, prints the text, writes it to `report.txt`, and draws the run's key figure with `plots.write_key_figure`, honouring the spec's `key_readout`. ^report-cmd

**_models_cmd**`(verbose) -> int`
    `llm_agent.fetch_models_snapshot()` (the provider's model list, no tokens) and `write_models_snapshot`, which writes `suite/models_snapshot.json` inside the package; prints each id with its creation date. A missing key (`RuntimeError`) and any provider error (auth, network) are re-raised as `ValueError`, so the dispatcher prints `Error: …` and returns 1. ^models-cmd

**_recorded**`(out_dir: str, verb: str) -> tuple[dict, ExperimentSpec]`
    Reads `<DIR>/manifest.json` (`FileNotFoundError` naming the verb when absent) and returns it with `spec_from_manifest(manifest)`: `current=False`, so the spec is built with `validation="recorded"` and a run-only rule the run predates lands on `spec.recorded_warnings` rather than refusing (T091 Y2). ^recorded

**_recorded_notes**`(spec) -> list[str]`
    `[]` when `spec.recorded_warnings` is empty; else a heading line (`Recorded-spec notes — rules this run predates, or an agent or drafter no longer registered (read here as notes; a resume refuses them):`, since `3a363a1`), one `  - <message>` per warning, and a blank line. ^recorded-notes

**_report_stop**`(rmap, trials_planned: int) -> None`
    When `rmap.provenance.stopped_by_hook`, prints `bio suite: stopped early (cost_ceiling) after N of M trials; see manifest.json stopped_reason` to stderr. Each entry of `provenance.no_credit` prints its own line first: `stopped early (no_credit) after N of M trials: the <provider> account has no credit left …. Skipped T <provider> trial(s) in C condition(s). …`. A stop alone does not set the exit code. ^report-stop

**_report_errors**`(rmap, out_dir) -> int`
    Returns 1 when every landed record of agent `llm` is an error record, else 0; scripted records do not count. Where no `llm` record landed, every landed record counts. With any error record it prints to stderr the report's `error=<Class>: N` lines (`report_text.error_census_lines`), then how many landed trials failed and the `bio suite resume <DIR>` that retries them. `TaintError` records are kept by a resume, and the line says so when there are any. ^report-errors

**_grid**`(spec: ExperimentSpec) -> tuple[int, int]`
    `(conditions, trials planned)`: the product of the axis lengths, and `spec.planned_trials`: that times `trials_per_condition`, or the sum of the `trial_indices` lengths. ^grid

**_resume_preview_spec**`(cli_spec, cli_path: str, resolved_out: Path) -> tuple[ExperimentSpec, list[str], Optional[str]]`
    The spec `bio suite resume DIR` would use, `spec_from_manifest(manifest, current=True)`, and the lines saying so: `preview: verdicts for the spec the manifest names (<spec_path>), …` (or `(its recorded spec — the run names no file)`), plus `preview: drift — the yaml on the command line (<path>) … differs on [<fields>]; …` when `spec_to_dict` of the two differs or the manifest names another file. The third element is the flagless resume's ceiling refusal from `store.resume_ceiling` (the rule `_resume` applies, so the preview and the resume give one verdict; row 1430 verifier M1), else `None` with the spec carrying the ceiling the resume would run under; `_run` prints it as `preflight: REFUSED — …` before the preflight verdict and exits 1. A directory with no readable manifest, or a manifest without a `spec`, returns the command-line spec, no lines and no refusal (the `resume` check refuses it); a manifest whose spec cannot load raises, as the resume would (T091 AC4, since `3a363a1`). ^resume-preview-spec




# SuiteCmd Semantics

## The dry run
`--dry` loads the spec, runs every preflight check in `PREFLIGHT_CHECKS` order, and prints, in order: `name`, `conditions` (the product of the axis lengths), `trials planned` (conditions × `trials_per_condition`, or the listed trials, then one `trial indices:` line per condition with its count and range), `drafter`, `agent`, `model` (the swept levels, or the single model the manifest would record, `PINNED_MODEL` on a live arm with no `model:`), `out_dir`, one line per check (`ok`, `REFUSED — why`, `skipped (an earlier check refused)`, or `resume: skipped (not a resume)`) followed by any check's note, the cost estimate (unavailable when pricing refused, `$0.00, no llm arm`, or the dollar figure with its formula), the cost ceiling, and finally `preflight: ok` or `preflight: REFUSED — <first refusal>`. It creates nothing: `preflight` resolves the output directory exactly as the run would (`resolved_out_dir`) and only reads it. When that directory already holds `records.jsonl`, the spec previewed is the one its manifest names (what the resume loads, T091 AC4): the first line is `preview: resume — <dir> already holds records.jsonl; …`, then a line naming which spec the verdicts are for, then `preview: drift — …` when the command-line yaml differs from it, and the checks run as `bio suite resume <DIR>` would run them (`records-readable`, `resume`, the re-draft check with its note), though `bio suite run` itself refuses the directory (T091 Y7).



## What reaches the terminal
A run without `-v` prints nothing and exits 0 once a grid finishes with no error record; error records print a census and set the exit code ([_report_errors](#^report-errors)). One stopped at the cost ceiling (`manifest["stopped_reason"] == "cost_ceiling"`) also exits 0 but prints one stderr line naming the trials completed of those planned (`_report_stop`, on `run` and `resume`), so a partial grid is told from a finished one without `-v`. The run's account is on disk, in `report.txt`, `map.json` and the manifest. `bio suite report <DIR>` prints it afterwards. A resume prints its `cost ceiling:` banner line and any preflight note (the pre-stamp store being stamped) without `-v`; `aggregate` prints the recorded spec's notes to stderr, and `report` puts them at the top of the report and of `report.txt`.



## Errors and exit codes

| Exit | When |
| --- | --- |
| 0 | the subverb finished, with at least one clean trial on `run` and `resume` (or none landed); `--dry` found every check ok; `--help` |
| 1 | `--dry` refused; every landed live-model trial of a `run` or `resume` is an error record; a `FileNotFoundError`, `FileExistsError` or `ValueError` (a refused preflight, a spec that does not load, records already present, no manifest, no API key or a provider error on `models`) |
| 2 | no subverb; an argparse usage error |
| traceback | any other exception: a defect (a provider error inside a trial is an error record, not a traceback) |




# BRIEF
- 2026-10-28 — written as an ABIO module doc (T084) from the source at alienbio HEAD `038c399` (read from a `git archive` export, a concurrent worker editing `src/`), with `suite/guards.py`'s `Preflight` and `preflight`, `suite/experiment.py`'s `run_experiment` and `suite/llm_agent.py`'s snapshot functions read beside it. Checked locally against the export with no network and no key: a malformed YAML, a spec with no `!experiment`, a missing file and an `aggregate` on a directory with no manifest each exit 1 with `Error: …`; `models` with no key raises `RuntimeError` uncaught. No run was started. Findings filed on T088.
- 2026-10-28 — T088 bio and operator round: `-v` is accepted between `suite` and its verb; `bio suite models` without a key (or on a provider error) is `Error: …`, exit 1; a cost-ceiling stop prints one stderr line (exit stays 0); a spec load error names its path once.
- 2026-10-28 — refreshed against `0eb23e5`: the body states the round's outcome (`13298f0`) — suite-level `-v`, `models` refusals as `Error:` exit 1, the ceiling-stop stderr line (`_report_stop`, new member block); the figure's ‡ note updated.
- 2026-10-29 — refreshed against `661005d` (T091 E1): `_resume` reads `spec_from_manifest(manifest, current=True)` — the experiment file as it is now, so an edit is drift — while `aggregate`/`report` use the manifest's own spec; a missing spec file refuses naming the path. The figure's `_resume` box and side note were reworded to match.
- 2026-10-29 — refreshed for `fab20be` (T091 K E1): `aggregate` and `report` reload the yaml only when the manifest lists `helper_modules`; `resume` always reloads it and refuses when it is gone.
- 2026-10-29 — refreshed for `0ae30d6` and `b6d1607` (T091 R2, Y1): `_resume` names the seed-scheme and re-draft refusals and that the stamping note prints only under `-v`.
- 2026-10-29 — refreshed for `7fcdf33` (T091 Y2, Y7): `aggregate` and `report` read the recorded spec (`spec_from_manifest`, `validation="recorded"`) through the new `_recorded` and print its notes (`_recorded_notes`: stderr on aggregate, the report's head and `report.txt` on report); the resume stays strict and prints its re-draft note without `-v` (`notes=print`); `--dry` on a directory holding records previews the resume. Figure still true.
- 2026-10-29 — refreshed for `3a363a1` (T091 AC4, AC6): `--dry` on a directory holding records previews the manifest's spec and prints a differing command-line yaml as drift (`_grid`, `_resume_preview_spec`, new blocks); the recorded-notes heading names a vanished agent or drafter. Repaired a duplicated run of text (a second copy of the table tail and seven blocks, with the stale `_aggregate_cmd`/`_report_cmd` wording). Figure still true.
- 2026-11-06 — T091 Q1 (Dan, (A)): `bio suite resume DIR --cost-ceiling USD` replaces the ceiling, the resume guard still refusing one below the directory's spend (the CLI adds the flag as a hint to that refusal); a `cost ceiling:` banner line prints before every resume. Figure still true.
- 2026-11-06 — T091 BF (BD5/BD6): the below-the-spend hint lives in the guard's message, so `run --dry` shows it; `--cost-ceiling 0` names the flag; the banner says when the new ceiling is already spent. Figure still true.
- 2026-12-11 — refreshed for `f1c42b1` (row 1430 B1): a flagless resume carries the directory's last ceiling (`cost_ceiling_history[-1]`) onto the spec instead of the experiment file's; its banner says so and names the file's value when they differ. Figure still true.
- 2026-12-11 — row 1430 verifier round (M1, M2, L1): a flagless resume refuses when the experiment file's ceiling differs from the run's last one, naming both (`store.resume_ceiling`); `run --dry` over the directory applies the same rule; a malformed `cost_ceiling_history` refuses naming `manifest.json`. Figure still true.
