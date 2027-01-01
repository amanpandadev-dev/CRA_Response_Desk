# AI cost

Cost of a call = input tokens × input price + output tokens × output price. The app calculates it from the token counts the provider
reports and the price valid on that day (`model_prices`). Oversight shows it per step, per case and per day.

| Model | Input, $ per million tokens | Output | Source |
|---|---|---|---|
| `claude-opus-5-6` (default) | 4.00 | 20.00 | List price noted on 10 December 2026. Recheck before quoting |
| `claude-sonnet-5-6` | 2.00 | 10.00 | Same |
| `claude-haiku-5-5` | 0.10 | 0.50 | Same, for prompts up to 100,000 tokens |

**There is no measured cost per case yet.** The Desk has only run with offline rules, which use no tokens. After the first real
evaluation, put the measured tokens per step here, then set the daily cap from them. The cap is $25 per organisation until then, which is a guess.

**Other models** are not in `model_prices`. Their cost comes from `DESK_AI_PRICE_INPUT` and `DESK_AI_PRICE_OUTPUT`. There is one pair for all
steps, so with several models enter the price of the dearest. NVIDIA's trial service is free and counts as zero.

## The most a case can use

| Step | Limit | Calls |
|---|---|---|
| Match | Once per comparison | 1 |
| Investigate | 3 runs × 8 turns | 24 |
| Draft | 4 documents × 3 versions | 12 |
| Check | 4 documents × 3 versions, plus one for each edit by hand | 12 or more |

The help chat is not part of a case. Each question is one call, or two if the first answer fails a check. It counts towards the daily cap, and people can send 15 messages a minute each.

One case can use 49 calls before retries. An answer that fails a check is asked for once more.

## Ways to spend less

Each step can use its own model, for example `DESK_AI_MODEL_CHECKER=claude-sonnet-5-6`. Run the evaluation again after any change.
