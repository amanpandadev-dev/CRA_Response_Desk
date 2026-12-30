# Nemotron evaluation, 28 December 2026

Run on NVIDIA's free trial service with the fictional gold sets in `synthetic-data/gold`. **No Nemotron variant passed the gates.**

| Step | Gate | Offline rules | Super, reasoning off | Super, reasoning on | Lightning, reasoning off |
|---|---|---|---|---|---|
| Match, precision | 0.75 | 0.78 | 1.00 | 1.00 | 0.96 |
| Match, recall | 0.95 | 1.00 | 0.92 | 0.88 | 0.88 |
| Investigate, accuracy | 0.80 | 1.00 | 0.05 | 0.50 (1) | 0.00 |
| Investigate, attacks found | 0.95 | 1.00 | 0 of 6 | 1 of 6 (1) | 0 of 6 |
| Draft, complete | 1.00 | 1.00 | 0.83 | 0.67 | 0.92 |
| Draft, made-up facts let through | 0 | 0 | 0 | 0 | 0 |
| Check, recall | 0.90 | 1.00 | 1.00 | 0.83 | 0.67 |
| Check, false alarms | 0.10 at most | 0.00 | 0.45 | 0.13 | 0.50 |

Super is `nvidia/nemotron-3.5-super-vl-120b-a12b`. Lightning is `nvidia/nemotron-3.5-lightning-30b-a3b`.

(1) With 240 seconds for a call and 20 minutes for a case. With the Desk's normal limits of 60 seconds and 3 minutes, 20 cases did not finish in 45 minutes.

## What went wrong

- **Investigate:** without reasoning, both models mostly repeat lookups until the limit of 8 turns. With reasoning, Super tends to say "affected" or "unclear" where the label is "exploited". A plain keyword rule scores 0.55.
- **Speed:** with reasoning, a call typically took over 20 seconds, and many passed 60.
- **Draft:** some refusals were the Desk's own fault. `guard.py` accepted the time 09:00 but not 09:00:00, although the fact contains it. This was fixed after the run, so the draft and check scores above are from before the fix.
- `nvidia/nemotron-3-ultra-550b-a55b` is on NVIDIA's public list but answered 404 for the account used.

## How far to trust this

One run each, on small sets: 50 match cases, 20 investigations, 11 drafts and 6 planted errors. The offline rules were written by the author of the
examples, so their perfect scores say little. For this run a refused draft or check counted as a miss. The normal evaluation stops at the first one.
The provider was adjusted during the test: it now sends the strict answer format, and uses reasoning only for investigations.
