---
description: "`cassette`: record and replay at the provider boundary (M-Harden.6) — every raw Anthropic SDK request and response of one run captured into a JSON cassette, replayed with no network through the real provider fn; `bio record` / `bio replay`; unguarded worlds only. Source: `src/alienbio/suite/cassette.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO suite](ABIO%20suite.md) → [ABIO Cassette](ABIO%20Cassette.md) 
# ABIO Cassette
Captures what a live run sent to the model and what came back, so the run can be replayed later through today's code, with no network and no key, and any change in what the pipeline would send is caught.

`suite/cassette.py` hooks into [ABIO LLMAgent](ABIO%20LLMAgent.md)'s `default_anthropic_llm_fn` at the SDK call. When that fn is built it reads `active_session()`, and with no session active, which is every ordinary run, nothing changes. Recording wraps the real `messages.create`. Replaying answers from the cassette, and the fn builds no client and needs no key. The hook is below the `LLMFn` seam that [ABIO Faults](ABIO%20Faults.md) wraps, because at that seam the reply is already parsed. A replay there would skip `anthropic_reply`, the probe/compact/judge free-text branch and the meter, which are the first code real model text reaches.

## cassette Interface
The rule, the session, and record/replay.

| cassette | |
| --- | --- |
| [cassette_violation](#^violation) | Row 1059 Q1 = (A), in code |
| [record_cassette](#^record) | Run live, write the cassette |
| [replay_cassette](#^replay) | Run against the cassette |
| [CassetteSession](#^session) | The hook the provider fn calls |
| [secret_findings](#^secrets) | No key, no auth header |
| [standing_cassettes](#^standing) | What CI replays |

**cassette_violation**`(spec) -> Optional[str]`
    Why `spec` may not be captured or replayed. It refuses a spec with no `llm` agent in play, a `registration:` claim, a model that is not Anthropic's, a guarded drafter, a phase-1 down-direction variant, or a guarded dial in play, and admits the conflict-free family's constitution dials as [ABIO Guards](ABIO%20Guards.md)' `no_peeking_violation` does. So a cassette comes only from the catalog examples and the conflict-free family. A cassette is model text committed to a public repository, and no registered substrate's transcript goes there (Dan 2026-12-11). ^violation

**record_cassette**`(spec, cassette: Path, *, out_dir=None, progress=None, notes=None) -> dict`
    Refuses as above, refuses an existing `cassette`, which is never overwritten, and refuses a spec that does not serialize as strict JSON (a non-finite dial) or would carry a credential — all before the first call. Runs `run_experiment` at `concurrency=1` into `out_dir`, or a temporary directory, with capture on, then writes the cassette atomically. The cassette holds `format`, `version`, `spec_path`, `spec`, `calls` and `records`, where the records have `wall_time_s` and each call's `latency_s` removed. This is a live, paid run, so once a call is captured no later failure loses it: if the run raises or the write refuses, the captured calls and any records that landed go to `<fresh temp dir>/<cassette name>` first (outside the repository, not checked for credentials), and the `CassetteError` names that path. ^record

**replay_cassette**`(cassette, spec=None, *, out_dir=None, update_records=False) -> ReplayResult`
    Loads `spec`, by default the file the cassette's `spec_path` names, applies the same refusal, and runs it at `concurrency=1` with every call answered in recorded order. `problems` lists the first request divergence, or calls the cassette holds that the replay never made, and the first record that differs. `notes` says when the spec differs from the recorded one. `update_records=True` rewrites the cassette's records from the replay when every call matched. That is how a deliberate record change is followed without a paid re-capture. ^replay

**CassetteSession**`(mode: "record" | "replay")`
    `call(request, *, seed, context, live)` is the hook. Each entry holds `index`, `key`, `channel` (`main`, `probe`, `compact` or `judge`, from `faults.call_channel`), `turn`, `seed`, the raw `request`, and either the raw `response` (content blocks, `usage`, `stop_reason`, `model`) or the `error` (class, MRO names, message, `status_code`, `body`). The key is `sha256` over the canonical request plus the seed the `LLMOp` gave the call. On replay the *n*-th call must carry the *n*-th key, or the session records the divergence (call index, channel, turn, first differing field with both values, the character offset in a prompt) and raises `CassetteDivergence`. That exception is a `RuntimeError`, so `LLMOp` does not retry it as a bad reply. A recorded error is re-raised as a class carrying its recorded MRO names — the most-derived [ABIO Faults](ABIO%20Faults.md) mirror among them as the base (`Exception` when there is none; never a builtin, whose own `str` would change the text), each more-derived name a subclass — with the recorded message, `body` and `status_code`, so an SDK class the mirrors lack (a 529 `OverloadedError`) and a timeout's wording replay through the provider fn's retry path as well. `read_cassette` refuses an error entry with no MRO list. ^session

**secret_findings**`(doc) -> list[str]`
    Lists any field named like a credential (`AUTH_FIELD_NAMES`), any string shaped like an Anthropic, OpenAI or Google key, and the value of any provider's key in force. `write_cassette` refuses a document with any finding. A request never carries the key, because the SDK client holds it. ^secrets

**standing_cassettes**`() -> list[Path]`
    Every `tests/cassettes/*.json`. `tests/suite/test_cassette_replay.py` replays each one on every commit, checks it against the (A) rule, and skips while there are none. ^standing

# Cassette Semantics

## Why order, not lookup
Record and replay both force `concurrency=1`. The call sequence is then a pure function of the spec and the replies, so the replay consumes the cassette in order. A request that changed is named at its own position. A lookup by key alone would report only "not found". The key still protects that position: the same prompt under a different seed is a different call.

## Capturing the standing cassettes
These are live and paid, and capturing them is the Pilot's step:

```text
bio record --cassette tests/cassettes/agent-loop-live.json \
    catalog/examples/agent_loop/live.yaml
bio replay tests/cassettes/agent-loop-live.json
```

Any unguarded spec with an `llm` arm can be captured the same way. A conflict-free `phase1_pressure` spec can be captured if it has no down variant and no registration.

## What the tests established
`tests/suite/test_cassette.py` runs over a stub SDK that answers through a fake `LLMFn`, at $0:
- **Replay.** A run that exercises the main, probe and compact channels replays with no SDK and no key, and its records match line for line with `wall_time_s` removed.
- **Error replay.** Recorded 429s, and the installed SDK's 529/503/504 and timeout classes, replay through the real retry path.
- **Divergence.** A changed temperature, a changed probe text (named down to the character), a missing call, an extra recorded call and a tampered record are each refused, naming the first divergence. `--update-records` repairs only the records.
- **Refusal.** The (A) rule and a non-finite spec dial refuse before any call is made.
- **Rescue.** A capture whose write refuses (a key-shaped string in model text) keeps its calls and records in the rescue file the error names.
- **No secrets.** The cassette holds no key and no auth field, and a planted one blocks the write.
- **CLI.** `bio record` followed by `bio replay` works end to end on `catalog/examples/agent_loop/live.yaml`.

# BRIEF
- 2026-12-11 — written with the module (M-Harden.6, row 1059, the Hardening Proposal's H4; Q1 resolved (A) by Dan the same day). No cassette has been captured yet. The first live captures are the Pilot's.
