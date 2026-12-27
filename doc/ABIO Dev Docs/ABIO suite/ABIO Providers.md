---
description: "`providers`: the OpenAI and Google provider fns beside Anthropic's, and the one that picks a provider by model id — request shapes, effort and caching per provider, normalised replies, what refuses before spend. Source: `src/alienbio/suite/providers.py`."
---
:>> [ABIO](../../ABIO.md) → [ABIO Dev Docs](../ABIO%20Dev%20Docs.md) → [ABIO suite](ABIO%20suite.md) → [ABIO Providers](ABIO%20Providers.md) 
# ABIO Providers
Runs the live-model agent on an OpenAI or Google model as well as an Anthropic one, with the same prompt text, the same action tool and the same record fields.

`suite/providers.py` sits at the `LLMFn` seam of [ABIO LLMOp](ABIO%20LLMOp.md). The `llm` factory ([ABIO Agents](ABIO%20Agents.md)) and the `bio brief-check` judge build their provider fn through `provider_llm_fn`; the Anthropic fn, `ProviderReply`, `record_reply`, the counted retry and the prices are [ABIO LLMAgent](ABIO%20LLMAgent.md)'s. No SDK is imported until a provider fn is built or a run is about to start.

## providers Interface

| providers | |
| --- | --- |
| [provider_for](#^provider-for) | Which provider a model id names |
| [provider_llm_fn](#^provider-llm-fn) | The provider fn for a model |
| [openai_llm_fn](#^openai-llm-fn) | OpenAI, Responses API |
| [google_llm_fn](#^google-llm-fn) | Google, Interactions API |
| [openai_reply](#^openai-reply) | An OpenAI response, normalised |
| [google_reply](#^google-reply) | A Google interaction, normalised |
| [validate_provider_request](#^validate-provider-request) | Settings a model does not take |
| [provider_access_violation](#^provider-access-violation) | No key, or no SDK |
| [ProviderResponseFailed](#^provider-response-failed) | A failed response, not an HTTP error |

**provider_for**`(model: str) -> str`
    `openai` for an id starting `gpt-`, `google` for `gemini-`, else `anthropic`. There is no provider field on the spec, so a `model` axis may cross providers. ^provider-for

**provider_llm_fn**`(model, max_tokens=1024, **options) -> LLMFn`
    Builds that provider's fn. `options` are the keyword arguments the three share: `structured`, `meter`, `max_attempts`, `backoff_s`, `temperature`, `top_p`, `effort`, `cache_history`. ^provider-llm-fn

**openai_llm_fn**`(model, max_tokens=1024, *, …) -> LLMFn`
    Raises `RuntimeError` without an OpenAI key in the environment, `ValueError` for a setting the model does not take, `CassetteError` under a cassette session. ^openai-llm-fn

**google_llm_fn**`(model, max_tokens=1024, *, …) -> LLMFn`
    The same for a Google key. ^google-llm-fn

**openai_reply**`(response) -> ProviderReply`
    Pure over duck-typed objects ([Normalising](#Normalising)). ^openai-reply

**google_reply**`(interaction) -> ProviderReply`
    Pure over duck-typed objects ([Normalising](#Normalising)). ^google-reply

**validate_provider_request**`(model, *, effort=None, temperature=None, top_p=None) -> None`
    Refuses an effort level the model does not accept, and a numeric `temperature` or any `top_p` for an OpenAI or Google model: declare `temperature: provider-fixed`. The `agent` preflight check calls it; it needs no key. ^validate-provider-request

**provider_access_violation**`(models) -> Optional[str]`
    Why an OpenAI or Google model cannot be called from this process. `run_experiment` asks once, after preflight and before the run directory is made; `--dry` does not ask. An Anthropic model is not checked here: without a key its trials land as error records. ^provider-access-violation

**ProviderResponseFailed**
    The provider answered with status `failed` or `cancelled`. The call is metered first, is not sent again, and the trial classifies as `provider_error`. ^provider-response-failed

# Providers Semantics

## What each request sends

| | Anthropic | OpenAI | Google |
| --- | --- | --- | --- |
| Directive | `system` | developer message | `system_instruction` |
| Context | user message | user message | `input` |
| Cap | `max_tokens` | `max_output_tokens` | `max_output_tokens` |
| `effort` | `output_config.effort` + adaptive thinking | `reasoning.effort` | `thinking_level` |
| Effort levels | low … max (by model) | low, medium, high, max | low, medium, high |
| One call at most | `disable_parallel_tool_use` | `parallel_tool_calls: false` | no switch; the first is read |
| Not stored | nothing sent | `store: false` | `store: false` |

Every provider counts thinking toward the cap. Unset `effort` sends nothing, and the provider's default applies (medium on `gpt-6-luna`, `gpt-6.1-terra` and `gemini-4-carbon`, high on the other two Gemini models). The effort labels are not a common scale. The seed is sent to none of them.

## Caching
Anthropic and OpenAI cache up to marked breakpoints; Google caches a repeated prefix by itself.

- **OpenAI** runs in explicit mode, so the changing tail of the message is never written at the 1.25× rate. The directive always ends one breakpoint. `cache_history` marks the two newest history entries: a request reads only the breakpoints it carries itself, and the older of the two is where the previous turn's prefix ended.
- **Google** needs no marks. `cache_history` puts the history first, so that the prefix repeats. It reports cached tokens but no writes.

## Normalising

| Field | OpenAI | Google |
| --- | --- | --- |
| `input_tokens` | `input_tokens` − cached − written | `total_input_tokens` − cached |
| `output_tokens` | `output_tokens` | `total_output_tokens` + `total_thought_tokens` |
| `thinking_tokens` | `reasoning_tokens` | `total_thought_tokens` |
| `complete` | `completed` | `completed`, `requires_action` |
| `truncated` | `max_output_tokens` | `incomplete`, `requires_continuation` |
| `refusal` | a refusal part, `content_filter` | never |
| `request_id` | the request id | the interaction id |

- OpenAI reports a full context window as `max_output_tokens` too, so `context_full` never appears for it.
- Google documents no status for a refused or blocked reply. One would land as `other` or as a failed response.
- OpenAI sends the tool arguments as a JSON string. A string that is not an object is kept as text, so the reply counts as invalid and its text is on the record.
- The SDKs' own silent retries are off for all three providers. Every resend is counted in `usage.events` and `attempt`.

## No credit
`llm_agent.is_no_credit` reads the HTTP status and the error body. A match raises `ProviderNoCredit` without a retry and ends that provider's trials in the grid ([ABIO MassTrialRunner](ABIO%20MassTrialRunner.md) § An account with no credit).

| Provider | Counts as no credit |
| --- | --- |
| Anthropic | error type `billing_error`; or a 400 whose message names the credit balance |
| OpenAI | a 429 whose `code` or `type` is in `OPENAI_NO_CREDIT_CODES` (`insufficient_quota`, inactive billing, a spend limit) |
| Google | a 402; or a 429 saying the prepayment credits are depleted or the monthly spending cap is exceeded |

Every other 429 is a rate limit and is retried. That includes Google's "You exceeded your current quota, please check your plan and billing details", which it also sends for a per-minute limit.

## Keys
Environment only: `OPENAI_API_KEY` or `ALIENBIO_OPENAI_API_KEY`; `GOOGLE_API_KEY`, `GEMINI_API_KEY` or `ALIENBIO_GOOGLE_API_KEY`, in that order. The config file is not read for these two ([ABIO Config](../ABIO%20alienbio/ABIO%20Config.md)).

## What is not covered
- Cassettes hold Anthropic calls only ([ABIO Cassette](ABIO%20Cassette.md)); `bio record` refuses the other two.
- `bio suite models` lists Anthropic models only. The OpenAI and Google ids a run may name are in `DOCUMENTED_MODEL_IDS`. Google's pages do not say whether an undated id can change; the model string each reply returns is on the record.
- Nothing here has been run against a live API. The request shapes were checked by the real SDK clients over an in-process transport.
