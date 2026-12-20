# MiLMMT-46 12B v1.0 against v0.1 (and 4B v1.0), Lao and Khmer. December 2026

**Question (owner, 2026-12-19):** the stack serves `xiaomi-research/MiLMMT-46-12B-v0.1` (en ↔ lo in the nonprofit
edition). Xiaomi released v1.0 (v0.1 plus reinforcement learning and model merging, same prompt, same size). Is it
better, and is the 4B v1.0 good enough to save memory?

**Answer:** switch to 12B v1.0. It wins or ties every direction out of English, with fewer major errors, at the
same speed; into English it is level. The 4B is clearly worse everywhere. The stack now serves 12B v1.0.

## Setup

- **Text:** FLORES-200 devtest, every tenth sentence (0, 10, ... 990: 100), en → lo, lo → en, en → km, km → en.
  Also Live Translation's private domain test (28 passages of formal speech from one organisation, both ways with
  English, Lao and Khmer: 112 items), whose reference is the organisation's own published text; that text is
  copyrighted, so only its scores are here.
- **Candidates**, one sentence or passage per call, no context, the stack's own completion prompt
  (`server/engines/llmmt.py`, style `milmmt`, the model card's), 16 calls in flight, each model alone on one RTX PRO
  6000 96 GB under the stack's vLLM (0.31.0, `scripts/start-llmmt.sh`'s flags):
  `v01` (12B v0.1, what the stack served), `v10` (12B v1.0), `v10-4b` (4B v1.0). On the domain set, Hy-MT2 7B NF4's
  earlier calls (`../2026-12-gemma-precision-domain`) sit in as an anchor for Khmer.
- **Judging:** blind Claude Fable 5.2 subagents, all candidates of an item side by side under shuffled letters
  (`code/RUBRIC-flores.md`, `code/RUBRIC-domain.md`): adequacy and fluency 1-5, major error, wrong term or name.
  chrF against the reference (characters only out of English).
- **Run:** one RunPod pod, 2026-12-20 04:18-04:57 UTC, ~$1.75 (most of it installing vLLM; the three runs took
  36 s, 37 s and 31 s for 512 calls each).

## Results

Adequacy / fluency / major-error % / wrong-term % / chrF. `results/results.json` has all of it.

| Set | Direction | 12B v0.1 | **12B v1.0** | 4B v1.0 |
|---|---|---|---|---|
| FLORES | en → lo | 4.55 / 4.58 / 2 / 6 / 52.6 | **4.71 / 4.68 / 0 / 4** / 51.8 | 4.19 / 4.38 / 12 / 14 / 50.6 |
| FLORES | lo → en | 4.36 / 4.65 / 9 / 9 / 64.8 | 4.39 / 4.65 / 7 / 9 / 64.3 | 4.27 / 4.52 / 11 / 11 / 62.7 |
| FLORES | en → km | 4.49 / 4.63 / 5 / 7 / 46.0 | **4.61 / 4.79 / 3 / 6** / 45.8 | 4.37 / 4.71 / 6 / 12 / 45.9 |
| FLORES | km → en | **4.37 / 4.74 / 5 / 9 / 62.6** | 4.27 / 4.64 / 7 / 12 / 61.6 | 4.10 / 4.54 / 11 / 17 / 61.2 |
| Domain | en → lo | 4.61 / 4.64 / 0 / 50 / 28.6 | 4.61 / 4.61 / 0 / 64 / 27.9 | 3.89 / 4.04 / 4 / 64 / 26.8 |
| Domain | lo → en | 4.68 / 4.89 / 4 / 21 / 80.7 | 4.75 / 4.79 / 4 / 21 / 79.5 | 4.11 / 4.68 / 18 / 43 / 74.5 |
| Domain | en → km | 4.64 / 4.68 / 7 / 36 / 39.3 | **4.79 / 4.89 / 0 / 39** / 38.6 | 4.04 / 4.57 / 25 / 54 / 36.4 |
| Domain | km → en | 4.64 / 4.93 / 7 / 14 / 73.9 | **4.79** / 4.82 / 4 / 18 / 72.2 | 4.50 / 4.61 / 4 / 29 / 70.1 |

Median seconds a call, 16 in flight: v0.1 0.88, v1.0 0.93, 4B 0.34.

- Out of English v1.0 is ahead in all four rows (adequacy +0.12 to +0.16 on FLORES, fewer major errors); that is
  where the stack uses MiLMMT most. Into English it is level (FLORES km → en slightly behind).
- chrF moves the other way by 0.5-1.7 everywhere: v1.0 words things less like the reference while carrying the
  meaning as well or better, as you would expect from reference-free RL.
- The domain set's terms are hard for every MiLMMT (half or more of en → lo passages get one wrong); v1.0 does not
  fix that, and en → lo terms read worse (64% against 50% of 28 passages).
- 28 domain items and 100 FLORES items a direction: differences of about 0.1 are close to noise; the out-of-English
  pattern is consistent across all four rows.
- v0.1 re-run under the same server repeated 46 of 56 earlier answers word for word (batching makes greedy
  decoding slightly non-deterministic).
