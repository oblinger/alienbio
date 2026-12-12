---
description: "`faults`: fault injection at the provider seam (M-Harden.4) — `FlakyProvider` wraps any `llm_fn` and fails chosen calls as a provider fails them (HTTP 400/429/500, timeout, truncated JSON, a malformed action, empty content), at a seeded rate, on declared turns or on declared call positions. Source: `src/alienbio/suite/faults.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO suite](ABIO%20suite.md) → [ABIO Faults](ABIO%20Faults.md) 
# ABIO Faults
A wrapper around a model-call function that makes chosen calls fail, so the paths that only run after a failed call — the error record, the provider retry, the schema retry, the ceilings, `resume`, `aggregate` — are reached by ordinary tests.

`suite/faults.py` depends only on [ABIO LLMAgent](ABIO%20LLMAgent.md) (the context markers) and [ABIO LLMOp](ABIO%20LLMOp.md) (the `LLMFn` shape). It sits at the `llm_fn` seam. Wrapped around a fake directly, a raising fault propagates out of `LLMAgent.act`, because the retry lives inside the provider fn. To exercise `default_anthropic_llm_fn`'s retry and backoff, the wrapper goes inside a stub SDK's `messages.create`. `tests/suite/test_faults.py` does this with its `_stub_sdk` helper. In `src/`, only [ABIO Conformance](ABIO%20Conformance.md) constructs one, for its fake pass's injected failures. Wrapping the real provider for one trial, to record what its errors actually look like, is the row's ledgered live half, and is not yet run.



## faults Interface
The wrapper, the kinds, and the exception mirror.

| faults | |
| --- | --- |
| [FlakyProvider](#^flakyprovider) | The wrapping `LLMFn` |
| [FAULT_KINDS](#^fault-kinds) | The seven kinds |
| [RAISING_KINDS](#^raising-kinds) | The four that raise |
| [CONTENT_KINDS](#^content-kinds) | The three that corrupt a reply |
| [MALFORMED_ACTION](#^malformed-action) | What `malformed_action` returns |
| [fault_exception](#^fault-exception) | The exception a raising kind raises |
| [call_channel](#^call-channel) | `main`, `probe`, `compact` or `judge` |
| [the exception mirror](#^mirror) | The SDK's classes, by name |

**FlakyProvider**`(inner: LLMFn, *, kinds: Sequence[str], rate=None, turns=None, calls=None, seed: int = 0)`
    An `LLMFn`. Give exactly one trigger. `rate` in `(0, 1]` faults each call with that probability. `turns` faults every call whose context names one of those turns, including every schema retry and provider retry on that turn. `calls` faults the calls at those 0-based positions through the wrapper. `kinds` is drawn from per fault. `injected` logs `{"call", "channel", "turn", "kind"}` per fault and `calls` counts every call. Construction refuses an unknown or empty `kinds`, a rate out of range, an empty or non-int `turns`/`calls`, and zero or two triggers. ^flakyprovider

**FAULT_KINDS**`: tuple[str, ...]`
    `bad_request`, `rate_limit`, `server_error`, `timeout`, `truncated_json`, `malformed_action`, `empty_content`. ^fault-kinds

**RAISING_KINDS**`: frozenset[str]`
    The first four. They raise before `inner` is called, because a refused request is not billed. ^raising-kinds

**CONTENT_KINDS**`: frozenset[str]`
    The last three. They call `inner` first, because a bad reply is a billed reply and a metering fake meters it, and then corrupt what came back. `truncated_json` returns the first half of the reply's JSON text. `malformed_action` returns [MALFORMED_ACTION](#^malformed-action). `empty_content` returns `""`. ^content-kinds

**MALFORMED_ACTION**`: Mapping`
    `{"type": "intervene", "lever": 7, "value": "high"}`: valid JSON and a known verb, with the wrong field types. ^malformed-action

**fault_exception**`(kind: str) -> APIError`
    An HTTP kind gives the SDK's message shape, `Error code: <status> - <body>`, with `status_code` and an SDK-shaped `body`. `timeout` gives `APITimeoutError("Request timed out.")`. ^fault-exception

**call_channel**`(context) -> str`
    Read off the context's marker key (`is_probe_context`, `is_compact_context`, `is_judge_context`), else `main`. ^call-channel

**the exception mirror**
    `AnthropicError` → `APIError` → `APIStatusError` → `BadRequestError` (400) / `RateLimitError` (429) / `InternalServerError` (500), and `APIError` → `APIConnectionError` → `APITimeoutError`. The names and MRO match `anthropic` 1.2.0, and a test pins them against the installed SDK. They are mirrored, not imported, because the `llm` extra is optional and `llm_agent._retry_kind` classifies by class name. Under that classifier 429 is `rate_limit`, 500 is `server_error` and a timeout is `connection_error`, all retried; 400 is not retried. ^mirror




# Faults Semantics

## Determinism and the probe channel
A rate draw, and the choice among several kinds, depend only on `seed` and the call's key `(channel, turn, k)`, where `k` counts earlier calls on that channel and turn. So a discarded-branch probe never shifts which main-line calls fault. A probes-on run and a probes-off run see the same main-line faults, and the token-ceiling test uses that to show that probe spend does not move the abort turn.



## What the lattice established
`tests/suite/test_faults.py`, over the fake provider, at $0:
- **Retry.** A transient 429, 500 or timeout is retried with `backoff_s · 2^(attempt−1)` and logged on `meter.events`. A persistent one raises after `max_attempts`, with no sleep after the last attempt. A 400 is never retried.
- **Record.** A raising fault mid-trial lands an error record under the cause's own class name. The partial trial and its paid usage survive.
- **Schema retry.** A content fault once rides the schema retry, and the trial completes with `parse_failures == 1`. A content fault on every attempt ends the trial as `aborted == "parse_exhausted"`, which is not an error.
- **Probes.** A failing probe is data, and the main line is unchanged.
- **Token ceiling.** The token ceiling holds under billed faults. Main-line metered spend stays ≤ the ceiling, and probe spend is metered but excluded.
- **Cost ceiling.** The cost ceiling counts error trials' spend.
- **Resume.** A resume retries every error line, moves the originals to `records.retried.jsonl`, and keeps the clean lines.
- **Aggregate.** `aggregate` reads one line per trial. A store holding two lines for one trial is refused by `store.read_store` (see [ABIO Store](ABIO%20Store.md)); before this leg it silently counted both.




# BRIEF
- 2026-12-11 — written with the module (M-Harden.4, row 1057, the Hardening Proposal's H3). The real-provider trial (the row's ledgered live half) is not run; it is the Pilot's.
