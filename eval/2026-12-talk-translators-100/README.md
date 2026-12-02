# Talk's translators at 100 sentences, with two new contenders, December 2026

[#108](../2026-12-talk-translators/README.md) (25 FLEURS sentences per direction) taken to **up to 100 sentences per
direction** for the same 70 languages both ways with English, with two new contenders and adaptive early dropping
(owner-approved, 2026-12-01). No Gemini Flash this time.

- **Contenders:** Gemma 4 31B, gpt-6-sol and gpt-6.1-terra as in #108, plus **`openai/gpt-6.2-sol`** (released
  2026-11-17, never tested) and **`openai/gpt-6-luna`** (never tested).
- **Calls:** every translator is called exactly as in #108 (`../2026-12-talk-translators/code/prompts.ts`, `run.ts`,
  `grade.py`; Talk's prompt, no earlier context). The two new models are called exactly as terra is: Live
  Translation's `openRouterSolBody`, streamed, reasoning low, provider `{zdr: true, data_collection: "deny", only:
  ["azure/us"], allow_fallbacks: false}` (`code/run.ts`).
- **Grading:** `gemini-flash-latest` (it answered as `gemini-3.8-flash`), blind, five items a request, plus chrF.
  Adequacy 0-100, 95% bootstrap intervals, major-error rate, latency and $/h at 9,000 English words an hour.

## Step 0: zero retention

- **gpt-6.2-sol:** one short request with the exact sol body pinned to `azure/us` was accepted and answered by Azure.
  OpenRouter's zero-retention endpoint list (`/api/v1/endpoints/zdr`, 2026-12-01) has one host for it, Azure. It bills
  $2.20 / $11 per 1M tokens on azure/us (list $2 / $10 plus the regional 10%).
- **gpt-6-luna:** the same; accepted and answered by Azure, and Azure is its only zero-retention host. It bills
  $0.11 / $0.55 per 1M on azure/us.

## Sentences

- **The sentences** are the hearing eval's 100 per language (`../2026-12-hearing-all-languages`): those every recogniser
  answered and with an English FLEURS text, in #108's order (`code/prep.py` is #108's with N = 100). The first 25 are
  exactly #108's. **Icelandic has 45** (FLEURS' Icelandic test set is 45 sentences). Afrikaans, Burmese, Lao and Tamil
  have 98-99, Swahili 94 and Hausa 95; the rest have 100. That is 13,858 direction-sentences in all.
- **Inputs:** x→en takes what the best Standard recogniser heard, as in #108 (recogniser per language in
  [`items.json`](items.json)); en→x takes the FLEURS English.
- **Reuse:** Gemma's, sol's and terra's #108 translations of the first 25 are reused. Their request bodies are
  byte-identical to this run's, and lithos-server's prompt code is unchanged since #108.

## How the run went

- **Stage 1.**
  - gpt-6.2-sol and luna translated sentences 1-30 of every direction; Gemma, sol and terra translated 26-30.
  - One blind round graded sentences 1-30 with all five candidates
    (`code/grade100.py`, #108's `grade.py` for any candidate set; rounds `stage1` and `stage1b`).
  - The drop rules (`code/stage1.py`, below) used sentences 1-25 for Gemma and terra (their #108 translations, as
    asked) and 1-30 for the new models, each paired with sol on the same sentences.
  - **Choice made here:** the incumbents were graded again in the stage-1 round, rather than reusing #108's grades,
    so all five candidates in a direction were graded together.
- **Stage 2.** Every survivor ran to 100 (sentences 31-100). One final blind round graded sentences 31-100 with each
  direction's survivors. A direction's final scores join stage-1 grades (sentences 1-30) and final-round grades
  (31-100) per sentence. That is sound because the judge scores each candidate against the reference on its own.
  Dropped candidates keep their stage-1 numbers.
- **Limits.**
  - One call in flight per process, three processes per translator (the same-origin queueing lesson in #108).
  - OpenRouter models ran one after another, so at most 3 calls were in flight on OpenRouter.
  - sol on Foundry was held to 45 requests a minute; 30 s per attempt; 429/5xx retried.
- **OpenRouter credit.**
  - Stage 1 ran the account out: 64 terra calls got `402` (no credit).
  - After the owner topped it up, every OpenRouter batch (600 calls) checked the balance first
    (`code/or_guard.py`, `GET /api/v1/credits`) and would have paused below $8, since production shares the account.
  - Stage 2 ran in priority order in case it had to stop (`code/plan2.py`): terra where Talk routes it today, then
    terra and gpt-6.2-sol where they could change the routing, then the rest.
  - It never came near the floor: the balance went from $40.90 to $25.02. The 64 terra calls were rerun.
- **Failures.** Every direction's survivors answered every sentence, with two exceptions:
  - luna timed out (30 s) on 2 sentences; they are scored as no translation.
  - Gemma timed out on both hosts on en→uk 1735; on the one retry OpenRouter answered after Bedrock timed out again
    (production's host order).
- **Waste.** Restarting sol's shards to put sentences 26-30 first re-ran 450 sol calls (about $0.60).

### Latency (rule 1), on the stage-1 prompts against gpt-6-sol on the same prompts

| model | answers | median total | gpt-6-sol median total | difference | over 6 s | first word p50 | dropped everywhere? |
|---|---|---|---|---|---|---|---|
| 6.2-sol | 4200 | 1.27 s | 1.17 s | +0.09 s | 34 (0.8%) | 0.75 s | no |
| luna | 4200 | 2.26 s | 1.17 s | +1.09 s | 173 (4.1%) | 2.09 s | **yes** |

### Clear losers per direction (rule 2) and protection (rule 3)

| translator | clear loser in | dropped in |
|---|---|---|
| Gemma | 41 | 41 |
| terra | 0 | 0 |
| 6.2-sol | 0 | 0 |
| luna | 0 | 140 |

Protected clear losers kept: none.

Gemma dropped (stage-1 Gemma − sol [95% CI], Gemma's mean [95% CI]):

| direction | Gemma − sol | Gemma | why |
|---|---|---|---|
| am→en | -21.0 [-31.0, -12.0] | 71.0 [60.0, 81.0] | hi(Gemma - sol) < -5 |
| be (en→) | -15.0 [-24.0, -7.0] | 82.0 [73.0, 91.0] | hi(Gemma - sol) < -5 |
| ca→en | -19.0 [-30.0, -9.0] | 77.0 [64.0, 88.0] | hi(Gemma - sol) < -5 |
| da→en | -13.0 [-21.0, -6.0] | 67.0 [54.0, 79.0] | hi(Gemma - sol) < -5 |
| el (en→) | -18.0 [-27.0, -10.0] | 80.0 [70.0, 88.0] | hi(Gemma - sol) < -5 |
| et (en→) | -49.0 [-61.0, -37.0] | 50.0 [39.0, 61.0] | hi(Gemma - sol) < -5 |
| ha (en→) | -17.0 [-24.0, -10.0] | 79.0 [71.0, 86.0] | hi(Gemma - sol) < -5 |
| ha→en | -29.0 [-41.0, -18.0] | 49.0 [38.0, 61.0] | hi(Gemma - sol) < -5 |
| hr (en→) | -13.0 [-18.0, -8.0] | 86.0 [80.0, 91.0] | hi(Gemma - sol) < -5 |
| hr→en | -15.0 [-23.0, -8.0] | 82.0 [73.0, 89.0] | hi(Gemma - sol) < -5 |
| hu (en→) | -31.0 [-42.0, -21.0] | 67.0 [57.0, 77.0] | hi(Gemma - sol) < -5 |
| hy (en→) | -19.0 [-29.0, -10.0] | 78.0 [68.0, 88.0] | hi(Gemma - sol) < -5 |
| hy→en | -19.0 [-28.0, -11.0] | 74.0 [63.0, 84.0] | hi(Gemma - sol) < -5 |
| is (en→) | -43.0 [-54.0, -32.0] | 54.0 [44.0, 64.0] | hi(Gemma - sol) < -5 |
| jv→en | -15.0 [-28.0, -3.0] | 61.0 [49.0, 73.0] | hi(Gemma) < 80 and below sol |
| ka (en→) | -28.0 [-40.0, -17.0] | 68.0 [56.0, 79.0] | hi(Gemma - sol) < -5 |
| ka→en | -23.0 [-32.0, -15.0] | 68.0 [56.0, 80.0] | hi(Gemma - sol) < -5 |
| kk→en | -20.0 [-34.0, -6.0] | 68.0 [54.0, 82.0] | hi(Gemma - sol) < -5 |
| km→en | -9.0 [-14.0, -5.0] | 66.0 [54.0, 77.0] | hi(Gemma) < 80 and below sol |
| kn (en→) | -16.0 [-24.0, -9.0] | 84.0 [76.0, 91.0] | hi(Gemma - sol) < -5 |
| lo→en | -10.0 [-19.0, -3.0] | 62.0 [49.0, 74.0] | hi(Gemma) < 80 and below sol |
| lt (en→) | -33.0 [-46.0, -22.0] | 67.0 [55.0, 78.0] | hi(Gemma - sol) < -5 |
| lv (en→) | -47.0 [-58.0, -36.0] | 51.0 [41.0, 61.0] | hi(Gemma - sol) < -5 |
| lv→en | -18.0 [-29.0, -9.0] | 76.0 [64.0, 87.0] | hi(Gemma - sol) < -5 |
| mk (en→) | -14.0 [-23.0, -6.0] | 85.0 [76.0, 93.0] | hi(Gemma - sol) < -5 |
| mk→en | -19.0 [-32.0, -7.0] | 72.0 [60.0, 84.0] | hi(Gemma - sol) < -5 |
| mn (en→) | -25.0 [-36.0, -14.0] | 73.0 [62.0, 83.0] | hi(Gemma - sol) < -5 |
| mn→en | -9.0 [-18.0, -1.0] | 62.0 [49.0, 74.0] | hi(Gemma) < 80 and below sol |
| mr→en | -16.0 [-27.0, -6.0] | 74.0 [63.0, 85.0] | hi(Gemma - sol) < -5 |
| my→en | -10.0 [-21.0, -1.0] | 51.0 [36.0, 65.0] | hi(Gemma) < 80 and below sol |
| sd (en→) | -20.0 [-27.0, -13.0] | 78.0 [72.0, 84.0] | hi(Gemma - sol) < -5 |
| sd→en | -31.0 [-43.0, -19.0] | 53.0 [40.0, 66.0] | hi(Gemma - sol) < -5 |
| sk (en→) | -18.0 [-26.0, -11.0] | 80.0 [72.0, 87.0] | hi(Gemma - sol) < -5 |
| sl (en→) | -23.0 [-32.0, -14.0] | 76.0 [67.0, 84.0] | hi(Gemma - sol) < -5 |
| sl→en | -21.0 [-33.0, -11.0] | 77.0 [64.0, 88.0] | hi(Gemma - sol) < -5 |
| uz (en→) | -14.0 [-22.0, -7.0] | 83.0 [75.0, 90.0] | hi(Gemma - sol) < -5 |
| uz→en | -27.0 [-45.0, -11.0] | 58.0 [43.0, 73.0] | hi(Gemma - sol) < -5 |
| vi→en | -13.0 [-22.0, -6.0] | 75.0 [65.0, 85.0] | hi(Gemma - sol) < -5 |
| yue→en | -20.0 [-33.0, -8.0] | 74.0 [62.0, 86.0] | hi(Gemma - sol) < -5 |
| zu (en→) | -44.0 [-54.0, -35.0] | 54.0 [44.0, 63.0] | hi(Gemma - sol) < -5 |
| zu→en | -40.0 [-53.0, -27.0] | 35.0 [25.0, 46.0] | hi(Gemma - sol) < -5 |

**Never dropped** (rule 3): sol everywhere, and the translator Talk answers first with today in each direction.
That is read from lithos-server main (5d57fc2: #194, #197 and #199) by `code/routing_today.ts`: `autoPlan`
(`src/routes/plan.ts`) at Standard, mode talk, and terra in front of sol per `src/terra.ts` `terraDirection`.

- **Today:** terra first in 75 directions, Gemma in 54, sol alone in 11 ([`routing-today.json`](routing-today.json)).
  Private picks the same translator in every direction.
- **No early winners** (rule 4): nothing was chosen at stage 1. gpt-6.2-sol and terra were dropped nowhere, so they
  ran to 100 in every direction.

## The rule

1. Gemma against sol by the owner's rule: Gemma if it scores at least sol; below sol, only within 5 points **and** at
   least 80; otherwise sol. A Gemma dropped at stage 1 fails.
2. Where the route ends on sol, the cheapest of terra and gpt-6.2-sol (luna was dropped) that passes the same rule
   against sol goes in front of sol.
   - "Cheapest" uses the direction's own measured $/h.
   - terra is usually cheaper. Into English it reasons more (median $/h into English: terra $0.29, gpt-6.2-sol
     $0.37, sol $0.60; out of English $0.23, $0.43, $0.44), so in a few directions gpt-6.2-sol was cheaper.
3. Tier of the chosen translator: Excellent 95+, Great 90-94, Good 85-89, Fair 75-84, Basic under 75.

## Results

**Chosen across the 140 directions:** terra 89 (into English 50, out of English 39), Gemma 43 (12 / 31), gpt-6.2-sol
7 (all into English), sol alone 1 (my→en).

**Tiers:**
- Out of English: Excellent 55, Great 15.
- Into English: Excellent 7, Great 27, Good 23, Fair 11, Basic 2 (my→en 65.4 and zu→en 72.5).

**29 directions change from today:**
- Gemma → terra in 13.
- sol → terra in 6.
- sol → gpt-6.2-sol in 4 (ha, km, lo, mn into English).
- terra → gpt-6.2-sol in 3 (is, vi, zu into English).
- terra → sol in 1 (my→en).
- sol → Gemma in 1 (en→it); terra → Gemma in 1 (en→ur).

| | into English | out of English |
|---|---|---|
| mean score of the chosen translator | 88.8 | 96.3 |
| mean score of today's translator | 88.0 | 95.6 |

### Overall averages

Each translator over the directions it ran to 100 in (Gemma: those it survived). "Same directions": the 48 into English
and 51 out of English where all four ran to 100.

| translator | into English: adequacy / major / chrF (directions) | out of English: adequacy / major / chrF (directions) | same directions, into / out | $/h median into / out |
|---|---|---|---|---|
| Gemma 4 | 82.6 / 16.5% / 62.9 (48) | 92.7 / 2.8% / 57.0 (51) | 82.6 / 92.7 | 0.021 / 0.022 |
| gpt-6-sol | 89.4 / 8.8% / 62.2 (70) | 97.3 / 0.3% / 54.9 (70) | 91.8 / 97.3 | 0.602 / 0.440 |
| gpt-6.1-terra | 89.0 / 9.9% / 63.8 (70) | 97.3 / 0.7% / 56.3 (70) | 91.5 / 97.4 | 0.290 / 0.225 |
| gpt-6.2-sol | 89.8 / 8.8% / 62.0 (70) | 97.6 / 0.6% / 52.8 (70) | 92.1 / 97.6 | 0.365 / 0.429 |
| gpt-6-luna (stage 1 only) | dropped for latency | | | |

Latency, all calls:

| translator | first word p50 / p90 | last word p50 / p90 | over 6 s | calls |
|---|---|---|---|---|
| Gemma 4 (not streamed) | 0.52 / 1.11 s | 0.52 / 1.11 s | 21 | 11,055 |
| gpt-6-sol (Foundry, not streamed) | 1.13 / 2.08 s | 1.13 / 2.08 s | 9 | 13,858 |
| gpt-6.1-terra | 0.92 / 2.20 s | 1.44 / 2.48 s | 17 | 13,858 |
| gpt-6.2-sol | 0.76 / 1.32 s | 1.26 / 2.35 s | 120 (0.9%) | 13,858 |
| gpt-6-luna | 2.09 / 4.25 s | 2.26 / 4.48 s | 173 (4.1%) | 4,200 |

- **gpt-6.2-sol** is level with sol and terra on quality, and the judge's best in 56 directions (sol 50, terra 34). Its
  lead is outside noise only in ar→en, ml→en and en→sl. It is the fastest to the first word, and it costs about the
  same as sol out of English and less into English.
- **chrF never picks gpt-6.2-sol.** chrF's best is terra in 92 directions, Gemma in 44 and sol in 4.
  - The judge and chrF disagree in 120 of 140 directions; in 77 of those, chrF's pick is level with the judge's best.
  - In 17, chrF's pick scores 5+ judge points lower, and in 16 of the 17 it is Gemma (out of English mostly, as in
    #108: Gemma's wording is closer to FLEURS' literal references).
  - The judge is not a contestant this time.

### Changes from today

| direction | today (score) | chosen (score) | why |
|---|---|---|---|
| az→en | sol (85.0) | terra (83.5) | Gemma − sol -18.0 [-24.0, -12.5]: fails; terra − sol -1.5 [-5.2, 1.8]: passes; 6.2-sol − sol -1.0 [-5.0, 3.0]: passes |
| en→bg | Gemma (90.2) | terra (97.0) | Gemma − sol -7.0 [-10.2, -4.0]: fails; terra − sol -0.2 [-3.2, 2.5]: passes; 6.2-sol − sol -0.5 [-3.2, 1.8]: passes |
| my→en | terra (62.6) | sol (65.4) | Gemma dropped at stage 1; terra − sol -2.8 [-6.6, 0.8]: fails; 6.2-sol − sol -2.8 [-6.6, 1.0]: fails |
| en→cs | Gemma (87.0) | terra (97.8) | Gemma − sol -12.2 [-16.0, -8.5]: fails; terra − sol -1.5 [-4.2, 0.5]: passes; 6.2-sol − sol -0.2 [-2.8, 1.5]: passes |
| da→en | sol (85.0) | terra (83.0) | Gemma dropped at stage 1; terra − sol -2.0 [-4.8, 0.5]: passes; 6.2-sol − sol -1.2 [-4.5, 1.8]: passes |
| et→en | Gemma (81.5) | terra (95.0) | Gemma − sol -13.0 [-18.2, -8.2]: fails; terra − sol +0.5 [-1.8, 2.5]: passes; 6.2-sol − sol +0.5 [-1.5, 2.5]: passes |
| el→en | Gemma (81.8) | terra (93.2) | Gemma − sol -12.8 [-17.2, -8.5]: fails; terra − sol -1.2 [-3.5, 0.8]: passes; 6.2-sol − sol +0.0 [-3.2, 3.0]: passes |
| ha→en | sol (76.3) | 6.2-sol (76.3) | Gemma dropped at stage 1; terra − sol -2.1 [-6.3, 1.8]: fails; 6.2-sol − sol +0.0 [-3.4, 3.7]: passes |
| he→en | sol (88.0) | terra (88.8) | Gemma − sol -9.0 [-13.2, -5.0]: fails; terra − sol +0.8 [-1.0, 2.5]: passes; 6.2-sol − sol +1.8 [-0.2, 4.0]: passes |
| en→he | Gemma (91.0) | terra (99.0) | Gemma − sol -7.0 [-10.5, -3.8]: fails; terra − sol +1.0 [-0.2, 2.5]: passes; 6.2-sol − sol +0.2 [-1.5, 2.0]: passes |
| is→en | terra (87.8) | 6.2-sol (87.8) | Gemma − sol -12.8 [-21.1, -5.0]: fails; terra − sol -2.2 [-7.8, 4.4]: passes; 6.2-sol − sol -2.2 [-6.1, 1.1]: passes |
| id→en | sol (93.8) | terra (92.2) | Gemma − sol -6.5 [-11.0, -2.8]: fails; terra − sol -1.5 [-4.8, 1.5]: passes; 6.2-sol − sol +0.8 [-1.5, 3.0]: passes |
| en→it | sol (98.0) | Gemma (94.0) | Gemma − sol -4.0 [-6.5, -1.8]: passes; terra − sol -0.5 [-3.2, 2.0]: passes; 6.2-sol − sol +0.2 [-2.5, 2.5]: passes |
| km→en | sol (79.8) | 6.2-sol (80.0) | Gemma dropped at stage 1; terra − sol -1.8 [-4.8, 1.2]: fails; 6.2-sol − sol +0.2 [-2.2, 2.8]: passes |
| lo→en | sol (78.3) | 6.2-sol (79.3) | Gemma dropped at stage 1; terra − sol -3.8 [-7.1, -0.8]: fails; 6.2-sol − sol +1.0 [-2.5, 4.5]: passes |
| mn→en | sol (81.0) | 6.2-sol (83.2) | Gemma dropped at stage 1; terra − sol -1.8 [-4.5, 0.8]: fails; 6.2-sol − sol +2.2 [-1.0, 5.5]: passes |
| pl→en | Gemma (91.0) | terra (96.2) | Gemma − sol -5.2 [-9.0, -2.0]: fails; terra − sol +0.0 [-3.0, 3.0]: passes; 6.2-sol − sol -0.8 [-4.0, 2.5]: passes |
| ro→en | Gemma (86.5) | terra (93.0) | Gemma − sol -8.0 [-12.5, -3.8]: fails; terra − sol -1.5 [-3.5, 0.5]: passes; 6.2-sol − sol -0.5 [-2.2, 1.0]: passes |
| en→ru | Gemma (92.5) | terra (98.8) | Gemma − sol -5.8 [-9.2, -2.5]: fails; terra − sol +0.5 [-1.0, 2.0]: passes; 6.2-sol − sol +0.0 [-1.8, 1.8]: passes |
| sd→en | sol (82.0) | terra (80.5) | Gemma dropped at stage 1; terra − sol -1.5 [-5.0, 2.0]: passes; 6.2-sol − sol -1.2 [-4.0, 1.2]: passes |
| sv→en | Gemma (88.2) | terra (94.8) | Gemma − sol -6.2 [-10.5, -2.5]: fails; terra − sol +0.2 [-2.0, 2.0]: passes; 6.2-sol − sol +0.5 [-2.2, 3.0]: passes |
| en→sv | Gemma (92.5) | terra (98.0) | Gemma − sol -5.8 [-8.5, -3.2]: fails; terra − sol -0.2 [-1.8, 1.2]: passes; 6.2-sol − sol +0.2 [-1.2, 2.0]: passes |
| te→en | sol (90.0) | terra (86.5) | Gemma − sol -14.5 [-19.5, -10.0]: fails; terra − sol -3.5 [-6.2, -0.8]: passes; 6.2-sol − sol -1.5 [-4.0, 1.0]: passes |
| en→te | Gemma (91.2) | terra (98.8) | Gemma − sol -5.5 [-8.8, -2.5]: fails; terra − sol +2.0 [0.2, 3.8]: passes; 6.2-sol − sol +0.2 [-1.8, 2.2]: passes |
| tr→en | Gemma (85.0) | terra (95.2) | Gemma − sol -8.5 [-12.8, -4.5]: fails; terra − sol +1.8 [0.2, 3.5]: passes; 6.2-sol − sol +1.2 [-2.0, 4.5]: passes |
| en→uk | Gemma (91.0) | terra (97.2) | Gemma − sol -6.2 [-9.5, -3.0]: fails; terra − sol +0.0 [-2.2, 2.2]: passes; 6.2-sol − sol +1.5 [-0.5, 3.2]: passes |
| en→ur | terra (97.0) | Gemma (93.5) | Gemma − sol -4.0 [-6.5, -1.5]: passes; terra − sol -0.5 [-1.8, 0.5]: passes; 6.2-sol − sol +0.2 [-1.2, 1.8]: passes |
| vi→en | terra (81.8) | 6.2-sol (85.5) | Gemma dropped at stage 1; terra − sol -5.5 [-8.5, -2.5]: fails; 6.2-sol − sol -1.8 [-4.5, 0.8]: passes |
| zu→en | terra (73.0) | 6.2-sol (72.5) | Gemma dropped at stage 1; terra − sol +2.5 [-1.8, 6.5]: passes; 6.2-sol − sol +2.0 [-2.0, 6.2]: passes |

### Every direction

Adequacy 0-100 at up to 100 sentences (n per direction in `results.json`). Chosen: the rule's pick. Today: Talk's first translator (lithos-server main). Best: highest mean (ties: fewer major errors, then chrF); "=" lists the translators level with it (paired 95% interval includes 0). Dropped translators: "–".

| language | direction | n | Gemma | sol | terra | 6.2-sol | best | chosen (score, tier) | today (score) | change? | $/h chosen / sol |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Afrikaans | af→en | 99 | 74.7 | 92.9 | 94.7 | 93.7 | terra (= sol, 6.2-sol) | **terra** (94.7, Great) | terra (94.7) | no | 0.301 / 0.717 |
| Afrikaans | en→af | 99 | 93.4 | 98.0 | 98.2 | 97.5 | terra (= sol, 6.2-sol) | **Gemma** (93.4, Great) | Gemma (93.4) | no | 0.022 / 0.422 |
| Amharic | am→en | 100 | – | 86.5 | 85.0 | 87.2 | 6.2-sol (= sol, terra) | **terra** (85.0, Good) | terra (85.0) | no | 0.396 / 0.904 |
| Amharic | en→am | 100 | 86.0 | 94.0 | 95.8 | 96.5 | 6.2-sol (= sol, terra) | **terra** (95.8, Excellent) | terra (95.8) | no | 0.504 / 0.987 |
| Arabic | ar→en | 100 | 90.0 | 92.8 | 93.0 | 95.2 | 6.2-sol (clear) | **Gemma** (90.0, Great) | Gemma (90.0) | no | 0.021 / 0.442 |
| Arabic | en→ar | 100 | 95.2 | 97.2 | 96.8 | 97.0 | sol (= terra, 6.2-sol) | **Gemma** (95.2, Excellent) | Gemma (95.2) | no | 0.022 / 0.421 |
| Armenian | hy→en | 100 | – | 87.5 | 87.2 | 88.8 | 6.2-sol (= sol, terra) | **terra** (87.2, Good) | terra (87.2) | no | 0.310 / 0.693 |
| Armenian | en→hy | 100 | – | 96.5 | 98.2 | 97.8 | terra (= sol, 6.2-sol) | **terra** (98.2, Excellent) | terra (98.2) | no | 0.232 / 0.445 |
| Azerbaijani | az→en | 100 | 67.0 | 85.0 | 83.5 | 84.0 | sol (= terra, 6.2-sol) | **terra** (83.5, Fair) | sol (85.0) | **yes** | 0.331 / 0.760 |
| Azerbaijani | en→az | 100 | 86.2 | 94.0 | 96.2 | 95.5 | terra (= 6.2-sol) | **terra** (96.2, Excellent) | terra (96.2) | no | 0.219 / 0.433 |
| Belarusian | be→en | 100 | 88.5 | 95.5 | 94.8 | 94.2 | sol (= terra, 6.2-sol) | **terra** (94.8, Great) | terra (94.8) | no | 0.234 / 0.479 |
| Belarusian | en→be | 100 | – | 97.5 | 97.5 | 98.8 | 6.2-sol (= sol, terra) | **terra** (97.5, Excellent) | terra (97.5) | no | 0.247 / 0.488 |
| Bengali (India) | bn-IN→en | 100 | 82.5 | 91.5 | 91.5 | 90.0 | sol (= terra, 6.2-sol) | **terra** (91.5, Great) | terra (91.5) | no | 0.292 / 0.592 |
| Bengali (India) | en→bn-IN | 100 | 95.8 | 97.5 | 97.5 | 98.0 | 6.2-sol (= Gemma, sol, terra) | **Gemma** (95.8, Excellent) | Gemma (95.8) | no | 0.021 / 0.446 |
| Bulgarian | bg→en | 100 | 79.0 | 91.5 | 94.8 | 92.5 | terra (= 6.2-sol) | **terra** (94.8, Great) | terra (94.8) | no | 0.286 / 0.641 |
| Bulgarian | en→bg | 100 | 90.2 | 97.2 | 97.0 | 96.8 | sol (= terra, 6.2-sol) | **terra** (97.0, Excellent) | Gemma (90.2) | **yes** | 0.227 / 0.457 |
| Burmese | my→en | 99 | – | 65.4 | 62.6 | 62.6 | sol (= terra, 6.2-sol) | **sol** (65.4, Basic) | terra (62.6) | **yes** | 0.907 / 0.907 |
| Burmese | en→my | 99 | 93.7 | 96.0 | 98.5 | 97.2 | terra (= 6.2-sol) | **Gemma** (93.7, Great) | Gemma (93.7) | no | 0.026 / 0.627 |
| Cantonese | yue→en | 100 | – | 89.2 | 89.0 | 88.2 | sol (= terra, 6.2-sol) | **terra** (89.0, Good) | terra (89.0) | no | 0.314 / 0.731 |
| Cantonese | en→yue | 100 | 92.8 | 97.2 | 93.0 | 95.5 | sol (= 6.2-sol) | **Gemma** (92.8, Great) | Gemma (92.8) | no | 0.020 / 0.444 |
| Catalan | ca→en | 100 | – | 94.2 | 93.2 | 94.5 | 6.2-sol (= sol, terra) | **terra** (93.2, Great) | terra (93.2) | no | 0.286 / 0.558 |
| Catalan | en→ca | 100 | 88.0 | 99.2 | 98.8 | 98.2 | sol (= terra, 6.2-sol) | **terra** (98.8, Excellent) | terra (98.8) | no | 0.218 / 0.433 |
| Chinese (Simplified) | zh-Hans→en | 100 | 93.2 | 96.5 | 94.8 | 95.0 | sol (= terra, 6.2-sol) | **Gemma** (93.2, Great) | Gemma (93.2) | no | 0.020 / 0.432 |
| Chinese (Simplified) | en→zh-Hans | 100 | 96.5 | 98.2 | 96.5 | 97.0 | sol (= Gemma, terra, 6.2-sol) | **Gemma** (96.5, Excellent) | Gemma (96.5) | no | 0.020 / 0.404 |
| Croatian | hr→en | 100 | – | 92.2 | 91.2 | 91.5 | sol (= terra, 6.2-sol) | **terra** (91.2, Great) | terra (91.2) | no | 0.312 / 0.713 |
| Croatian | en→hr | 100 | – | 98.8 | 98.2 | 98.8 | sol (= terra, 6.2-sol) | **terra** (98.2, Excellent) | terra (98.2) | no | 0.223 / 0.431 |
| Czech | cs→en | 100 | 91.2 | 95.8 | 97.5 | 97.0 | terra (= sol, 6.2-sol) | **Gemma** (91.2, Great) | Gemma (91.2) | no | 0.020 / 0.481 |
| Czech | en→cs | 100 | 87.0 | 99.2 | 97.8 | 99.0 | sol (= terra, 6.2-sol) | **terra** (97.8, Excellent) | Gemma (87.0) | **yes** | 0.226 / 0.432 |
| Danish | da→en | 100 | – | 85.0 | 83.0 | 83.8 | sol (= terra, 6.2-sol) | **terra** (83.0, Fair) | sol (85.0) | **yes** | 0.347 / 0.711 |
| Danish | en→da | 100 | 94.2 | 96.5 | 98.5 | 97.2 | terra (= sol, 6.2-sol) | **Gemma** (94.2, Great) | Gemma (94.2) | no | 0.021 / 0.418 |
| Dutch | nl→en | 100 | 87.8 | 94.8 | 93.5 | 95.5 | 6.2-sol (= sol) | **terra** (93.5, Great) | terra (93.5) | no | 0.244 / 0.503 |
| Dutch | en→nl | 100 | 92.8 | 96.8 | 96.5 | 97.5 | 6.2-sol (= sol, terra) | **Gemma** (92.8, Great) | Gemma (92.8) | no | 0.021 / 0.399 |
| Estonian | et→en | 100 | 81.5 | 94.5 | 95.0 | 95.0 | terra (= sol, 6.2-sol) | **terra** (95.0, Excellent) | Gemma (81.5) | **yes** | 0.273 / 0.584 |
| Estonian | en→et | 100 | – | 97.8 | 96.5 | 96.8 | sol (= terra, 6.2-sol) | **terra** (96.5, Excellent) | terra (96.5) | no | 0.219 / 0.420 |
| Filipino | fil→en | 100 | 83.2 | 93.0 | 91.5 | 93.2 | 6.2-sol (= sol, terra) | **terra** (91.5, Great) | terra (91.5) | no | 0.291 / 0.559 |
| Filipino | en→fil | 100 | 92.2 | 97.0 | 96.8 | 97.8 | 6.2-sol (= sol, terra) | **Gemma** (92.2, Great) | Gemma (92.2) | no | 0.023 / 0.434 |
| Finnish | fi→en | 100 | 89.5 | 95.0 | 96.0 | 95.5 | terra (= sol, 6.2-sol) | **terra** (96.0, Excellent) | terra (96.0) | no | 0.226 / 0.472 |
| Finnish | en→fi | 100 | 87.5 | 95.5 | 95.8 | 97.2 | 6.2-sol (= sol, terra) | **terra** (95.8, Excellent) | terra (95.8) | no | 0.217 / 0.417 |
| French | fr→en | 100 | 93.2 | 96.2 | 96.2 | 96.0 | terra (= sol, 6.2-sol) | **Gemma** (93.2, Great) | Gemma (93.2) | no | 0.020 / 0.405 |
| French | en→fr | 100 | 95.5 | 97.0 | 96.2 | 96.5 | sol (= Gemma, terra, 6.2-sol) | **Gemma** (95.5, Excellent) | Gemma (95.5) | no | 0.021 / 0.418 |
| Galician | gl→en | 100 | 73.2 | 88.2 | 87.2 | 90.2 | 6.2-sol (= sol, terra) | **terra** (87.2, Good) | terra (87.2) | no | 0.324 / 0.732 |
| Galician | en→gl | 100 | 89.2 | 97.8 | 98.2 | 98.2 | terra (= sol, 6.2-sol) | **terra** (98.2, Excellent) | terra (98.2) | no | 0.211 / 0.416 |
| Georgian | ka→en | 100 | – | 85.0 | 84.5 | 86.2 | 6.2-sol (= sol, terra) | **terra** (84.5, Fair) | terra (84.5) | no | 0.356 / 0.833 |
| Georgian | en→ka | 100 | – | 97.0 | 96.0 | 97.0 | sol (= terra, 6.2-sol) | **terra** (96.0, Excellent) | terra (96.0) | no | 0.235 / 0.476 |
| German | de→en | 100 | 93.0 | 95.8 | 96.2 | 96.5 | 6.2-sol (= sol, terra) | **Gemma** (93.0, Great) | Gemma (93.0) | no | 0.019 / 0.411 |
| German | en→de | 100 | 96.0 | 96.8 | 97.0 | 97.8 | 6.2-sol (= Gemma, sol, terra) | **Gemma** (96.0, Excellent) | Gemma (96.0) | no | 0.020 / 0.381 |
| Greek | el→en | 100 | 81.8 | 94.5 | 93.2 | 94.5 | sol (= terra, 6.2-sol) | **terra** (93.2, Great) | Gemma (81.8) | **yes** | 0.268 / 0.556 |
| Greek | en→el | 100 | – | 97.8 | 97.2 | 97.8 | sol (= terra, 6.2-sol) | **terra** (97.2, Excellent) | terra (97.2) | no | 0.241 / 0.486 |
| Gujarati | gu→en | 100 | 76.0 | 86.5 | 85.8 | 88.5 | 6.2-sol (= sol, terra) | **terra** (85.8, Good) | terra (85.8) | no | 0.309 / 0.655 |
| Gujarati | en→gu | 100 | 93.5 | 96.8 | 98.5 | 97.8 | terra (= sol, 6.2-sol) | **Gemma** (93.5, Great) | Gemma (93.5) | no | 0.025 / 0.479 |
| Hausa | ha→en | 95 | – | 76.3 | 74.2 | 76.3 | 6.2-sol (= sol, terra) | **6.2-sol** (76.3, Fair) | sol (76.3) | **yes** | 0.354 / 0.871 |
| Hausa | en→ha | 95 | – | 97.6 | 94.2 | 95.5 | sol (= 6.2-sol) | **terra** (94.2, Great) | terra (94.2) | no | 0.230 / 0.460 |
| Hebrew | he→en | 100 | 79.0 | 88.0 | 88.8 | 89.8 | 6.2-sol (= sol, terra) | **terra** (88.8, Good) | sol (88.0) | **yes** | 0.256 / 0.535 |
| Hebrew | en→he | 100 | 91.0 | 98.0 | 99.0 | 98.2 | terra (= sol, 6.2-sol) | **terra** (99.0, Excellent) | Gemma (91.0) | **yes** | 0.222 / 0.435 |
| Hindi | hi→en | 100 | 82.2 | 90.0 | 88.8 | 88.5 | sol (= terra, 6.2-sol) | **terra** (88.8, Good) | terra (88.8) | no | 0.264 / 0.472 |
| Hindi | en→hi | 100 | 96.8 | 97.5 | 96.8 | 96.8 | sol (= Gemma, terra, 6.2-sol) | **Gemma** (96.8, Excellent) | Gemma (96.8) | no | 0.021 / 0.433 |
| Hungarian | hu→en | 100 | 79.5 | 93.0 | 91.8 | 94.0 | 6.2-sol (= sol, terra) | **terra** (91.8, Great) | terra (91.8) | no | 0.275 / 0.617 |
| Hungarian | en→hu | 100 | – | 96.8 | 96.5 | 97.0 | 6.2-sol (= sol, terra) | **terra** (96.5, Excellent) | terra (96.5) | no | 0.232 / 0.465 |
| Icelandic | is→en | 45 | 77.2 | 90.0 | 87.8 | 87.8 | sol (= terra, 6.2-sol) | **6.2-sol** (87.8, Good) | terra (87.8) | **yes** | 0.350 / 0.801 |
| Icelandic | en→is | 45 | – | 96.1 | 96.1 | 96.1 | terra (= sol, 6.2-sol) | **terra** (96.1, Excellent) | terra (96.1) | no | 0.237 / 0.448 |
| Indonesian | id→en | 100 | 87.2 | 93.8 | 92.2 | 94.5 | 6.2-sol (= sol, terra) | **terra** (92.2, Great) | sol (93.8) | **yes** | 0.243 / 0.448 |
| Indonesian | en→id | 100 | 97.0 | 97.2 | 97.2 | 97.2 | sol (= Gemma, terra, 6.2-sol) | **Gemma** (97.0, Excellent) | Gemma (97.0) | no | 0.020 / 0.394 |
| Italian | it→en | 100 | 93.8 | 97.2 | 96.2 | 96.8 | sol (= terra, 6.2-sol) | **Gemma** (93.8, Great) | Gemma (93.8) | no | 0.020 / 0.409 |
| Italian | en→it | 100 | 94.0 | 98.0 | 97.5 | 98.2 | 6.2-sol (= sol, terra) | **Gemma** (94.0, Great) | sol (98.0) | **yes** | 0.021 / 0.433 |
| Japanese | ja→en | 100 | 90.8 | 95.0 | 94.8 | 95.2 | 6.2-sol (= sol, terra) | **Gemma** (90.8, Great) | Gemma (90.8) | no | 0.020 / 0.447 |
| Japanese | en→ja | 100 | 97.0 | 97.8 | 97.8 | 97.2 | sol (= Gemma, terra, 6.2-sol) | **Gemma** (97.0, Excellent) | Gemma (97.0) | no | 0.020 / 0.432 |
| Javanese | jv→en | 100 | – | 77.8 | 78.0 | 77.0 | terra (= sol, 6.2-sol) | **terra** (78.0, Fair) | terra (78.0) | no | 0.396 / 0.868 |
| Javanese | en→jv | 100 | 92.2 | 95.8 | 96.2 | 96.8 | 6.2-sol (= sol, terra) | **Gemma** (92.2, Great) | Gemma (92.2) | no | 0.022 / 0.418 |
| Kannada | kn→en | 100 | 77.5 | 88.8 | 89.8 | 91.0 | 6.2-sol (= sol, terra) | **terra** (89.8, Good) | terra (89.8) | no | 0.287 / 0.592 |
| Kannada | en→kn | 100 | – | 98.2 | 97.5 | 97.5 | sol (= terra, 6.2-sol) | **terra** (97.5, Excellent) | terra (97.5) | no | 0.235 / 0.475 |
| Kazakh | kk→en | 100 | – | 85.0 | 85.8 | 88.0 | 6.2-sol (= sol, terra) | **terra** (85.8, Good) | terra (85.8) | no | 0.322 / 0.682 |
| Kazakh | en→kk | 100 | 83.0 | 97.8 | 98.2 | 98.5 | 6.2-sol (= sol, terra) | **terra** (98.2, Excellent) | terra (98.2) | no | 0.222 / 0.422 |
| Khmer | km→en | 100 | – | 79.8 | 78.0 | 80.0 | 6.2-sol (= sol, terra) | **6.2-sol** (80.0, Fair) | sol (79.8) | **yes** | 0.405 / 0.643 |
| Khmer | en→km | 100 | 86.2 | 97.5 | 96.0 | 97.8 | 6.2-sol (= sol, terra) | **terra** (96.0, Excellent) | terra (96.0) | no | 0.307 / 0.632 |
| Korean | ko→en | 100 | 86.2 | 91.0 | 91.0 | 92.8 | 6.2-sol (= sol, terra) | **Gemma** (86.2, Good) | Gemma (86.2) | no | 0.021 / 0.448 |
| Korean | en→ko | 100 | 97.8 | 96.8 | 98.0 | 98.0 | terra (= Gemma, sol, 6.2-sol) | **Gemma** (97.8, Excellent) | Gemma (97.8) | no | 0.022 / 0.426 |
| Lao | lo→en | 99 | – | 78.3 | 74.5 | 79.3 | 6.2-sol (= sol) | **6.2-sol** (79.3, Fair) | sol (78.3) | **yes** | 0.508 / 0.774 |
| Lao | en→lo | 99 | 88.9 | 97.7 | 98.7 | 98.7 | terra (= sol, 6.2-sol) | **terra** (98.7, Excellent) | terra (98.7) | no | 0.604 / 1.172 |
| Latvian | lv→en | 100 | – | 93.8 | 97.0 | 94.5 | terra (clear) | **terra** (97.0, Excellent) | terra (97.0) | no | 0.244 / 0.532 |
| Latvian | en→lv | 100 | – | 97.2 | 96.0 | 97.2 | sol (= terra, 6.2-sol) | **terra** (96.0, Excellent) | terra (96.0) | no | 0.235 / 0.457 |
| Lithuanian | lt→en | 100 | 78.0 | 89.5 | 90.5 | 92.0 | 6.2-sol (= terra) | **terra** (90.5, Great) | terra (90.5) | no | 0.291 / 0.642 |
| Lithuanian | en→lt | 100 | – | 98.0 | 96.5 | 96.0 | sol (= terra, 6.2-sol) | **terra** (96.5, Excellent) | terra (96.5) | no | 0.246 / 0.457 |
| Macedonian | mk→en | 100 | – | 93.8 | 94.5 | 95.2 | 6.2-sol (= sol, terra) | **terra** (94.5, Great) | terra (94.5) | no | 0.292 / 0.659 |
| Macedonian | en→mk | 100 | – | 97.2 | 98.2 | 99.2 | 6.2-sol (= terra) | **terra** (98.2, Excellent) | terra (98.2) | no | 0.236 / 0.452 |
| Malay | ms→en | 100 | 77.0 | 88.2 | 88.8 | 88.0 | terra (= sol, 6.2-sol) | **terra** (88.8, Good) | terra (88.8) | no | 0.303 / 0.600 |
| Malay | en→ms | 100 | 95.5 | 97.8 | 96.8 | 97.8 | sol (= terra, 6.2-sol) | **Gemma** (95.5, Excellent) | Gemma (95.5) | no | 0.021 / 0.396 |
| Malayalam | ml→en | 100 | 76.0 | 87.8 | 87.5 | 91.0 | 6.2-sol (clear) | **terra** (87.5, Good) | terra (87.5) | no | 0.269 / 0.565 |
| Malayalam | en→ml | 100 | 90.8 | 98.5 | 98.0 | 98.5 | sol (= terra, 6.2-sol) | **terra** (98.0, Excellent) | terra (98.0) | no | 0.238 / 0.480 |
| Marathi | mr→en | 100 | – | 88.8 | 89.2 | 90.0 | 6.2-sol (= sol, terra) | **terra** (89.2, Good) | terra (89.2) | no | 0.307 / 0.622 |
| Marathi | en→mr | 100 | 93.8 | 97.0 | 98.0 | 97.8 | terra (= sol, 6.2-sol) | **Gemma** (93.8, Great) | Gemma (93.8) | no | 0.021 / 0.475 |
| Mongolian | mn→en | 100 | – | 81.0 | 79.2 | 83.2 | 6.2-sol (= sol) | **6.2-sol** (83.2, Fair) | sol (81.0) | **yes** | 0.377 / 0.690 |
| Mongolian | en→mn | 100 | – | 95.8 | 95.2 | 97.2 | 6.2-sol (= sol, terra) | **terra** (95.2, Excellent) | terra (95.2) | no | 0.248 / 0.504 |
| Nepali | ne→en | 100 | 73.0 | 83.0 | 83.2 | 84.0 | 6.2-sol (= sol, terra) | **terra** (83.2, Fair) | terra (83.2) | no | 0.316 / 0.629 |
| Nepali | en→ne | 100 | 92.2 | 96.0 | 97.8 | 96.2 | terra (= sol, 6.2-sol) | **Gemma** (92.2, Great) | Gemma (92.2) | no | 0.022 / 0.439 |
| Norwegian Bokmål | nb→en | 100 | 80.5 | 94.8 | 94.0 | 94.2 | sol (= terra, 6.2-sol) | **terra** (94.0, Great) | terra (94.0) | no | 0.290 / 0.595 |
| Norwegian Bokmål | en→nb | 100 | 96.5 | 98.8 | 99.0 | 99.2 | 6.2-sol (= sol, terra) | **Gemma** (96.5, Excellent) | Gemma (96.5) | no | 0.022 / 0.403 |
| Persian | fa→en | 100 | 82.2 | 88.0 | 87.5 | 86.5 | sol (= terra, 6.2-sol) | **terra** (87.5, Good) | terra (87.5) | no | 0.272 / 0.580 |
| Persian | en→fa | 100 | 96.2 | 97.5 | 98.5 | 98.0 | terra (= sol, 6.2-sol) | **Gemma** (96.2, Excellent) | Gemma (96.2) | no | 0.021 / 0.427 |
| Polish | pl→en | 100 | 91.0 | 96.2 | 96.2 | 95.5 | sol (= terra, 6.2-sol) | **terra** (96.2, Excellent) | Gemma (91.0) | **yes** | 0.245 / 0.497 |
| Polish | en→pl | 100 | 94.5 | 98.8 | 97.2 | 97.8 | sol (= terra, 6.2-sol) | **Gemma** (94.5, Great) | Gemma (94.5) | no | 0.022 / 0.455 |
| Portuguese (Brazil) | pt-BR→en | 100 | 89.8 | 93.2 | 92.0 | 93.8 | 6.2-sol (= sol, terra) | **Gemma** (89.8, Good) | Gemma (89.8) | no | 0.019 / 0.446 |
| Portuguese (Brazil) | en→pt-BR | 100 | 98.2 | 98.0 | 97.8 | 98.8 | 6.2-sol (= Gemma, sol, terra) | **Gemma** (98.2, Excellent) | Gemma (98.2) | no | 0.020 / 0.376 |
| Punjabi | pa→en | 100 | 71.5 | 89.2 | 87.8 | 89.0 | sol (= terra, 6.2-sol) | **terra** (87.8, Good) | terra (87.8) | no | 0.357 / 0.712 |
| Punjabi | en→pa | 100 | 94.0 | 96.0 | 98.5 | 98.0 | terra (= 6.2-sol) | **Gemma** (94.0, Great) | Gemma (94.0) | no | 0.028 / 0.577 |
| Romanian | ro→en | 100 | 86.5 | 94.5 | 93.0 | 94.0 | sol (= terra, 6.2-sol) | **terra** (93.0, Great) | Gemma (86.5) | **yes** | 0.268 / 0.573 |
| Romanian | en→ro | 100 | 89.0 | 98.0 | 98.2 | 98.0 | terra (= sol, 6.2-sol) | **terra** (98.2, Excellent) | terra (98.2) | no | 0.218 / 0.437 |
| Russian | ru→en | 100 | 94.0 | 97.0 | 97.8 | 98.0 | 6.2-sol (= sol, terra) | **Gemma** (94.0, Great) | Gemma (94.0) | no | 0.020 / 0.390 |
| Russian | en→ru | 100 | 92.5 | 98.2 | 98.8 | 98.2 | terra (= sol, 6.2-sol) | **terra** (98.8, Excellent) | Gemma (92.5) | **yes** | 0.209 / 0.392 |
| Serbian | sr→en | 100 | 82.8 | 95.8 | 95.0 | 94.0 | sol (= terra, 6.2-sol) | **terra** (95.0, Excellent) | terra (95.0) | no | 0.280 / 0.604 |
| Serbian | en→sr | 100 | 90.0 | 97.0 | 97.2 | 97.8 | 6.2-sol (= sol, terra) | **terra** (97.2, Excellent) | terra (97.2) | no | 0.225 / 0.428 |
| Sindhi | sd→en | 100 | – | 82.0 | 80.5 | 80.8 | sol (= terra, 6.2-sol) | **terra** (80.5, Fair) | sol (82.0) | **yes** | 0.361 / 0.759 |
| Sindhi | en→sd | 100 | – | 98.5 | 97.5 | 98.0 | sol (= terra, 6.2-sol) | **terra** (97.5, Excellent) | terra (97.5) | no | 0.240 / 0.471 |
| Slovak | sk→en | 100 | 79.8 | 92.8 | 92.2 | 92.5 | sol (= terra, 6.2-sol) | **terra** (92.2, Great) | terra (92.2) | no | 0.278 / 0.574 |
| Slovak | en→sk | 100 | – | 98.2 | 97.0 | 98.2 | sol (= terra, 6.2-sol) | **terra** (97.0, Excellent) | terra (97.0) | no | 0.237 / 0.467 |
| Slovenian | sl→en | 100 | – | 90.8 | 92.8 | 92.2 | terra (= sol, 6.2-sol) | **terra** (92.8, Great) | terra (92.8) | no | 0.292 / 0.635 |
| Slovenian | en→sl | 100 | – | 97.8 | 97.5 | 99.2 | 6.2-sol (clear) | **terra** (97.5, Excellent) | terra (97.5) | no | 0.234 / 0.445 |
| Spanish | es→en | 100 | 94.0 | 97.0 | 94.5 | 95.5 | sol (= 6.2-sol) | **Gemma** (94.0, Great) | Gemma (94.0) | no | 0.020 / 0.420 |
| Spanish | en→es | 100 | 95.2 | 98.2 | 97.8 | 98.2 | sol (= terra, 6.2-sol) | **Gemma** (95.2, Excellent) | Gemma (95.2) | no | 0.021 / 0.401 |
| Swahili | sw→en | 94 | 67.6 | 78.5 | 78.7 | 79.5 | 6.2-sol (= sol, terra) | **terra** (78.7, Fair) | terra (78.7) | no | 0.364 / 0.799 |
| Swahili | en→sw | 94 | 88.8 | 96.5 | 97.9 | 97.1 | terra (= sol, 6.2-sol) | **terra** (97.9, Excellent) | terra (97.9) | no | 0.281 / 0.566 |
| Swedish | sv→en | 100 | 88.2 | 94.5 | 94.8 | 95.0 | 6.2-sol (= sol, terra) | **terra** (94.8, Great) | Gemma (88.2) | **yes** | 0.254 / 0.513 |
| Swedish | en→sv | 100 | 92.5 | 98.2 | 98.0 | 98.5 | 6.2-sol (= sol, terra) | **terra** (98.0, Excellent) | Gemma (92.5) | **yes** | 0.203 / 0.389 |
| Tamil | ta→en | 98 | 71.2 | 87.0 | 86.5 | 89.5 | 6.2-sol (= sol) | **terra** (86.5, Good) | terra (86.5) | no | 0.300 / 0.642 |
| Tamil | en→ta | 98 | 91.8 | 97.7 | 97.2 | 96.7 | sol (= terra, 6.2-sol) | **terra** (97.2, Excellent) | terra (97.2) | no | 0.245 / 0.492 |
| Telugu | te→en | 100 | 75.5 | 90.0 | 86.5 | 88.5 | sol (= 6.2-sol) | **terra** (86.5, Good) | sol (90.0) | **yes** | 0.299 / 0.613 |
| Telugu | en→te | 100 | 91.2 | 96.8 | 98.8 | 97.0 | terra (clear) | **terra** (98.8, Excellent) | Gemma (91.2) | **yes** | 0.235 / 0.479 |
| Thai | th→en | 100 | 82.0 | 88.2 | 87.5 | 88.2 | sol (= terra, 6.2-sol) | **terra** (87.5, Good) | terra (87.5) | no | 0.282 / 0.598 |
| Thai | en→th | 100 | 95.8 | 97.2 | 96.5 | 96.8 | sol (= Gemma, terra, 6.2-sol) | **Gemma** (95.8, Excellent) | Gemma (95.8) | no | 0.022 / 0.468 |
| Turkish | tr→en | 100 | 85.0 | 93.5 | 95.2 | 94.8 | terra (= 6.2-sol) | **terra** (95.2, Excellent) | Gemma (85.0) | **yes** | 0.246 / 0.489 |
| Turkish | en→tr | 100 | 96.2 | 96.5 | 97.0 | 97.0 | terra (= Gemma, sol, 6.2-sol) | **Gemma** (96.2, Excellent) | Gemma (96.2) | no | 0.021 / 0.405 |
| Ukrainian | uk→en | 100 | 95.0 | 95.8 | 96.2 | 96.2 | 6.2-sol (= Gemma, sol, terra) | **Gemma** (95.0, Excellent) | Gemma (95.0) | no | 0.020 / 0.432 |
| Ukrainian | en→uk | 100 | 91.0 | 97.2 | 97.2 | 98.8 | 6.2-sol (= sol, terra) | **terra** (97.2, Excellent) | Gemma (91.0) | **yes** | 0.229 / 0.451 |
| Urdu | ur→en | 100 | 67.0 | 83.8 | 86.0 | 83.8 | terra (= sol, 6.2-sol) | **terra** (86.0, Good) | terra (86.0) | no | 0.349 / 0.810 |
| Urdu | en→ur | 100 | 93.5 | 97.5 | 97.0 | 97.8 | 6.2-sol (= sol, terra) | **Gemma** (93.5, Great) | terra (97.0) | **yes** | 0.022 / 0.440 |
| Uzbek | uz→en | 100 | – | 86.2 | 86.8 | 87.0 | 6.2-sol (= sol, terra) | **terra** (86.8, Good) | terra (86.8) | no | 0.336 / 0.811 |
| Uzbek | en→uz | 100 | – | 96.0 | 99.0 | 99.0 | terra (= 6.2-sol) | **terra** (99.0, Excellent) | terra (99.0) | no | 0.228 / 0.448 |
| Vietnamese | vi→en | 100 | – | 87.2 | 81.8 | 85.5 | sol (= 6.2-sol) | **6.2-sol** (85.5, Good) | terra (81.8) | **yes** | 0.377 / 0.683 |
| Vietnamese | en→vi | 100 | 96.5 | 97.2 | 97.5 | 98.0 | 6.2-sol (= Gemma, sol, terra) | **Gemma** (96.5, Excellent) | Gemma (96.5) | no | 0.022 / 0.434 |
| Zulu | zu→en | 100 | – | 70.5 | 73.0 | 72.5 | terra (= sol, 6.2-sol) | **6.2-sol** (72.5, Basic) | terra (73.0) | **yes** | 0.352 / 0.969 |
| Zulu | en→zu | 100 | – | 94.8 | 96.0 | 96.5 | 6.2-sol (= sol, terra) | **terra** (96.0, Excellent) | terra (96.0) | no | 0.232 / 0.447 |

## Cost

| item | $ |
|---|---|
| gpt-6-sol (Foundry, list) | 14.24 |
| gpt-6.2-sol (OpenRouter's reported cost) | 13.92 |
| gpt-6.1-terra (OpenRouter's reported cost) | 6.65 |
| gpt-6-luna (OpenRouter's reported cost) | 0.42 |
| Gemma 4 (Bedrock, list) | 0.39 |
| judge: stage 1 $3.07, final $5.65 | 8.73 |
| **total, this run** | **44.35** |
| #108's reused translations (already spent) | 7.07 |

## Files

- **Item set:** `code/prep.py` (#108's with N = 100).
- **Today's routing:** `code/routing_today.ts`, written to [`routing-today.json`](routing-today.json).
- **Calls:** `code/run.ts` (#108's with the two new models and key subsets) and `code/or_guard.py` (OpenRouter
  batches with the balance guard).
- **Judging:** `code/grade100.py` (#108's judge for any candidate set and round).
- **Stages and analysis:** `code/stage1.py` (the drop rules), `code/plan2.py` (stage-2 order), `code/analyze100.py`
  (scores, rule, tiers) and `code/tables100.py` (the tables, also in [`results.md`](results.md)).
- **Data:** [`items.json`](items.json) (ids, recognisers), [`stage1.json`](stage1.json), [`stage2-plan.json`](stage2-plan.json),
  [`results.json`](results.json) and the judge keys (`judge-key-*.json`).
- **No FLEURS text is committed.** Transcripts, translations and judgments stay off-repo in
  `~/dev/eval-data/talk-translators-100-2026-12/`.
