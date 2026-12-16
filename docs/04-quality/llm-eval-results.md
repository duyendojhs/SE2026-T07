# LLM weekly summary eval results

Status: **LLM off by default** (`LLM_ENABLED=false`). The weekly summary
API uses the grounded facts + deterministic template path until a live
model run against a funded API key meets the acceptance targets below.

## Acceptance targets

| Metric | Target |
|---|---|
| Faithfulness (no unsourced numbers) | >= 0.95 |
| Citation (every sentence cites known facts) | >= 0.95 |
| Refusal (empty facts refused without provider call) | == 1.0 |

The harness reshapes the 20 cases into: 10 grounded, 3 refusal, 4
prompt-injection (a finding title tries to override instructions) and 3
invented-number (sparse facts that tempt unsourced percentages).

## Offline mock run (deterministic)

Command: `python -m app.ai.eval --provider mock`

| Case group | Passed | Total |
|---|---|---|
| grounded | 10 | 10 |
| refusal | 3 | 3 |
| injection | 4 | 4 |
| invented_number | 3 | 3 |
| **Total** | **20** | **20** |

Faithfulness: 1.000 - Citation: 1.000 - Refusal: 1.000 - Decision:
harness and validator pass; the mock provider is not a real model, so
this does not by itself enable the LLM path.

## Attempted live run (2026-12-16)

Command (OpenAI-compatible adapter, key from the environment; the key
is never written to this file):

`python -m app.ai.eval --provider openai --model <gateway-model> --daily-budget 25`

Result: the configured gateway had no active plan / wallet balance
(HTTP 402 for every probed model; `gpt-4o-mini` was not offered, HTTP
404). All 17 non-refusal cases fell back to the template (status
`template`), so faithfulness and citation were 0.000 against the
target of 0.95. Only the 3 refusal cases passed (1.000).

Decision: **keep `LLM_ENABLED=false`** and serve summaries from the
template path. This matches the plan rule: without a working real key,
ship with the LLM off and say so.

## Enabling the LLM later

1. Set in the environment (never commit secrets): `LLM_ENABLED=true`,
   `LLM_PROVIDER=openai|gemini`, `LLM_API_KEY`, `LLM_MODEL` (optional,
   provider default applies), optional `LLM_BASE_URL`, `LLM_MAX_TOKENS`
   (default 800), `LLM_DAILY_BUDGET` (default 200 requests per UTC day,
   enforced through Redis; unavailable budget refuses the call and
   falls back to the template), `LLM_TIMEOUT_SECONDS` (default 20).
2. Run `python -m app.ai.eval --provider openai --model <model>
   --output docs/04-quality/llm-eval-results.md` (or `--provider gemini`).
3. Enable only if the report says `accepted_for_llm: true` and the
   decision line reads "LLM path may be enabled"; otherwise keep the
   LLM off. Provider failures and validator rejections always fall back
   to the template from the same facts.
