# Gemma 4 at 4-bit, FP8 and full precision on church text, Lao and Khmer. December 2026

**Question (owner, 2026-12-19):** the stack's 4-bit Gemma made far more major errors into Khmer and Lao than Talk's
full-precision Gemma (`../2026-12-open-new-models`). Does a less-compressed Gemma fix that, on conference talks, into
and out of English?

## Setup

- **Text:** Live Translation's church test (`~/dev/eval-data/gemma-cheapest-20261216`, audit
  `~/dev/audits/2026-12-16-gemma-cheapest`), Lao and Khmer only: 20 passages of October 2026 General Conference talks,
  6 temple-recommend interview questions and the 2 sacrament prayers, each both ways with English (112 items). The
  reference is the Church's own published text. That text is Intellectual Reserve's, so it is not in this repository:
  only scores are (`results/results.json`). `code/items.py` builds the item file from LT's.
- **Candidates**, one paragraph per call, no context, the stack's own prompts (`server/engines/llmmt.py`,
  `engines/hymt.py`), 16 calls in flight, each vLLM model alone on one RTX PRO 6000 96 GB under the stack's vLLM
  (0.31.0, `scripts/start-llmmt.sh`'s flags):
  - `gemma-w4`: `google/gemma-4-31B-it-qat-w4a16-ct`, what the stack ships. 19.8 GiB of weights.
  - `gemma-fp8`: `RedHatAI/gemma-4-31B-it-FP8-dynamic`. 31.7 GiB.
  - `gemma-bf16`: `google/gemma-4-31B-it`. 59.0 GiB.
  - `milmmt`: `xiaomi-research/MiLMMT-46-12B-v0.1`, the stack's first Lao translator in the nonprofit edition (Gemma
    terms, so not in commercial). Lao only. 23.4 GiB.
  - `hymt`: Hy-MT2 7B NF4, the stack's Khmer translator out of English since #137. Khmer only (it has no Lao).
  - Anchors, LT's own calls on the same items: `lt-gemma` (Bedrock `google.gemma-4-31b`) and `lt-terra`
    (gpt-6.1-terra). These used the app's prompt, which names the gathering as a church meeting; the stack's does not.
- **Judging:** blind Claude Fable 5.2 subagents (`code/RUBRIC.md`, LT's church rubric: adequacy and fluency 1-5,
  major error, wrong Church term), all candidates of an item side by side under shuffled letters, 14 items a judge.
  chrF against the Church's text (characters only out of English: Lao and Khmer have no word spaces).
- **Run:** pod `y8yosx7q6mjgc7`, 2026-12-19 21:43-22:08 UTC, ~$1.12.

## Results

Adequacy and fluency are means out of 5 over 28 items; major and church are the share of items flagged.

| Direction | Candidate | Adequacy | Fluency | Major | Church term wrong | chrF |
|---|---|---:|---:|---:|---:|---:|
| en→km | lt-terra | 5.00 | 5.00 | 0% | 0% | 54.0 |
| | gemma-bf16 | 4.32 | 4.14 | 7% | 39% | 36.9 |
| | gemma-fp8 | 4.32 | 4.14 | 7% | 50% | 37.1 |
| | hymt (stack today) | 4.25 | **4.57** | 11% | 64% | 38.2 |
| | lt-gemma | 4.21 | 3.64 | 25% | 50% | 38.5 |
| | gemma-w4 | **3.79** | **2.93** | **43%** | 46% | 35.7 |
| km→en | lt-terra | 4.96 | 5.00 | 0% | 0% | 84.4 |
| | lt-gemma | 4.46 | 4.68 | 14% | 18% | 73.1 |
| | gemma-bf16 | 4.29 | 4.68 | 21% | 25% | 70.6 |
| | gemma-fp8 | 4.29 | 4.68 | 21% | 21% | 70.8 |
| | gemma-w4 (stack today) | 4.18 | 4.75 | 25% | 25% | 70.0 |
| | hymt | 3.75 | 4.32 | 29% | 39% | 64.1 |
| en→lo | lt-terra | 4.68 | 4.82 | 0% | 7% | 30.2 |
| | milmmt (stack today, nonprofit) | **4.61** | 4.50 | **4%** | 29% | 28.3 |
| | gemma-bf16 | 4.11 | 3.86 | 18% | 50% | 26.9 |
| | gemma-w4 (commercial) | 4.11 | 3.61 | 25% | 54% | 26.9 |
| | gemma-fp8 | 4.07 | 3.86 | 18% | 54% | 26.8 |
| | lt-gemma | 4.04 | 3.93 | 25% | 46% | 28.0 |
| lo→en | lt-terra | 4.93 | 4.93 | 0% | 0% | 87.1 |
| | milmmt (stack today, nonprofit) | **4.57** | 4.75 | **7%** | 18% | 80.7 |
| | gemma-fp8 | 4.25 | 4.68 | 18% | 29% | 75.3 |
| | gemma-bf16 | 4.18 | 4.64 | 14% | 32% | 74.3 |
| | gemma-w4 (commercial) | 4.18 | 4.64 | 29% | 29% | 74.6 |
| | lt-gemma | 4.18 | 4.64 | 21% | 25% | 76.7 |

Median seconds a call, 16 in flight, one model on the card: gemma-w4 1.6, gemma-fp8 2.0, gemma-bf16 3.2, milmmt 1.6.

## Findings

1. **The 4-bit compression is what breaks Gemma out of English into Khmer.** FP8 and full precision score the same
   (4.32, 7% major) and the 4-bit model far worse (3.79, 43% major, fluency 2.93). FP8 loses nothing to full precision
   anywhere here, at half its memory and nearly twice its speed.
2. **Elsewhere precision matters little.** Into English (both languages) and into Lao, the three Gemmas sit within
   0.1 of each other in adequacy; FP8 and bf16 make fewer major errors than 4-bit (18% against 25-29%), within what
   28 items can show.
3. **The stack's own Lao translator (MiLMMT, nonprofit) is the best open option both ways**, close to terra in
   adequacy (4.61 v 4.68 out of English, 4.57 v 4.93 into it), far ahead of any Gemma. Commercial falls back to the
   4-bit Gemma for Lao (4.11, 25% major).
4. **Self-hosted Gemma at full precision is no better than Bedrock's Gemma.** lt-gemma and gemma-bf16 are within
   about 0.15 in every direction (lt-gemma's different prompt included).
5. **Church terms are the open models' biggest gap.** Every open candidate gets a Church term wrong in 18-64% of
   items; terra in 0-7%. Hy-MT2 is the most fluent into Khmer but the worst on terms (64%).
6. **For Khmer out of English, FP8 Gemma and Hy-MT2 are close** on church text (adequacy 4.32 v 4.25, major 7% v 11%,
   terms 50% v 64%; Hy-MT2 more fluent, 4.57 v 4.14). On FLEURS (#137) Hy-MT2 led the 4-bit Gemma 4.52 to 4.04; FP8
   was not run there.

Limits: 28 items a direction, one judge per item (Claude Fable 5.2), typed text (no recogniser errors).
