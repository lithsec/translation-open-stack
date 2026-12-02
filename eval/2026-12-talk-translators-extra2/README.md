# Talk's translators for Albanian, Chinese (Traditional) and Bengali (Bangladesh), December 2026

The three Talk languages that had no rating yet: **Albanian (sq), Chinese Traditional (zh-Hant) and Bengali
(Bangladesh) (bn-BD)**, both directions with English, rated exactly as
[`../2026-12-talk-translators-extra`](../2026-12-talk-translators-extra/README.md) (PR #110) rated its seven languages:
FLORES-200 written text, **100 sentences a direction**. Owner-approved, 2026-12-02.

- **Translators:** Gemma 4 31B, gpt-6-sol, gpt-6.1-terra and gpt-6.2-sol, called exactly as in
  [`../2026-12-talk-translators-100`](../2026-12-talk-translators-100/README.md) (PR #113). No Flash.
- **Before scoring:** the answer-key check of [`../2026-12-answer-key-check`](../2026-12-answer-key-check/README.md)
  (PR #114).
- **Reported:** the major-error rate and the "meaning really changed" rate of
  [`../2026-12-major-error-split`](../2026-12-major-error-split/README.md) (PR #116), with tiers by both.

## Results

**Today** is what Talk answers with first, read from lithos-server main (ed79e8c). **Rule's pick** is the owner's
rule on these scores. Both are after the answer-key drops.

| direction | n | Talk today | rule's pick | adequacy [95% CI] | major errors | names only | meaning rate | tier by major | tier by meaning | change? |
|---|---|---|---|---|---|---|---|---|---|---|
| sq→en | 98 | terra | terra | 96.4 [94.6, 98.0] | 0 (0.0%) | 0 | 0.0% | Excellent | Excellent | no |
| en→sq | 98 | terra | terra | 98.5 [97.2, 99.5] | 0 (0.0%) | 0 | 0.0% | Excellent | Excellent | no |
| zh-Hant→en | 98 | Gemma | Gemma | 91.1 [87.8, 93.9] | 7 (7.1%) | 6 | 1.0% | Good | Excellent | no |
| en→zh-Hant | 98 | terra | **Gemma** | 94.1 [91.1, 96.7] | 3 (3.1%) | 1 | 2.0% | Great | Great | **yes**: terra → Gemma |
| bn-BD→en | 92 | terra | terra | 89.1 [85.3, 92.4] | 8 (8.7%) | 1 | 7.6% | Good | Good | no |
| en→bn-BD | 92 | Gemma | Gemma | 96.2 [94.0, 98.1] | 1 (1.1%) | 0 | 1.1% | Excellent | Excellent | no |

**en→zh-Hant, today's translator:** terra scores 98.7 with 0 of 98 major errors (Excellent by both rates).

Tiers by rate: Excellent ≤2%, Great ≤5%, Good ≤10%, Fair ≤20%, Basic >20%. These are the languages page's tiers
(lithos-server `scripts/gen-languages-page.py`). [`languages-extra2.json`](languages-extra2.json) has the rule's pick
per direction in that script's shape:

```
lang -> {x_en: {translator, adequacy, major_rate, meaning_rate, tier_major, tier_meaning, n}, en_x: {...}}
```

### Where the rule and today differ: en→zh-Hant

- **Today: terra.**
  - Chinese (Traditional) is not in `GEMMA_OUT_OF_ENGLISH`. That set lists Chinese by script, and only Simplified was
    measured (`src/testroutes.ts` `gemmaOutOfEnglish`).
  - So English into zh-Hant takes the sol chain, with terra in front (`src/terra.ts` `frontFor`). The plan's reason
    is "family default (pair not measured)".
- **Rule's pick: Gemma.**
  - Gemma scores 94.1 against sol's 98.2. That is −4.1 [−7.1, −1.5]: within 5 points and at least 80, so Gemma
    passes.
  - terra (98.7, 0 major errors) and gpt-6.2-sol (99.0, 0 major errors) score higher than Gemma. The rule doesn't
    weigh that.
- **Taking the rule's pick costs quality here:**
  - major errors go from 0 to 3 of 98 (Excellent → Great);
  - the meaning rate goes from 0% to 2.0% (Excellent → Great, at the boundary).
  - In return, $/h drops from 0.214 to 0.021.
- `languages-extra2.json` holds the rule's pick (Great). While Talk keeps terra, its real tier is Excellent.

### The other five directions agree with today

- **sq both ways: terra.**
  - Gemma fails the rule both ways: −9.4 into English, −9.9 out of English.
  - terra and gpt-6.2-sol both pass. terra is cheaper (0.228 / 0.235 $/h against 0.371 / 0.449).
  - Talk has terra today by default: Albanian is unmeasured, so it takes the sol chain with terra in front.
- **zh-Hant→en: Gemma.**
  - Gemma scores 91.1 against sol's 95.7, −4.6 [−7.9, −1.5]. That is within 5 points and above 80, so it passes.
  - Today it is Gemma because `GEMMA_INTO_ENGLISH` has `zh`. That entry was measured on Simplified; this eval
    measures Traditional, and Gemma passes there too.
  - Six of Gemma's seven major errors here are names only (four transliterated differently, two replaced). So its
    meaning rate is 1.0% (Excellent), while its major rate is 7.1% (Good).
- **bn-BD→en: terra.**
  - Gemma fails: −8.4 [−13.0, −4.3].
  - terra passes (−1.1 [−3.5, 1.1]) and is cheaper than gpt-6.2-sol (0.257 against 0.368 $/h).
  - Today it is terra because Bengali (India) was measured with sol (#113). bn-BD has the same base code.
- **en→bn-BD: Gemma.**
  - Gemma scores 96.2 against sol's 98.6, −2.4 [−4.6, −0.5]: it passes.
  - Today it is Gemma because `bn` is in `GEMMA_OUT_OF_ENGLISH` (measured as bn-IN).

Private and Soniox on give the same first translator as Standard in all six directions
([`routing-today.json`](routing-today.json)).

## Every translator (after the drops)

Adequacy 0-100 [95% CI]. Each "− sol" column is the paired difference from sol with its 95% interval.

| direction | Gemma | sol | terra | 6.2-sol | Gemma − sol | terra − sol | 6.2-sol − sol |
|---|---|---|---|---|---|---|---|
| sq→en | 85.7 [81.1, 90.1] | 95.2 [92.9, 97.2] | 96.4 [94.6, 98.0] | 95.7 [93.6, 97.4] | −9.4 [−14.8, −4.8] | +1.3 [−0.8, 3.3] | +0.5 [−1.8, 3.1] |
| en→sq | 88.3 [85.2, 91.1] | 98.2 [96.9, 99.5] | 98.5 [97.2, 99.5] | 98.2 [96.9, 99.5] | −9.9 [−13.3, −6.9] | +0.3 [−1.0, 1.5] | +0.0 [−1.3, 1.3] |
| zh-Hant→en | 91.1 [87.8, 93.9] | 95.7 [93.6, 97.4] | 95.2 [93.1, 96.9] | 96.2 [94.1, 98.0] | −4.6 [−7.9, −1.5] | −0.5 [−2.6, 1.5] | +0.5 [−1.0, 2.3] |
| en→zh-Hant | 94.1 [91.1, 96.7] | 98.2 [96.9, 99.5] | 98.7 [97.7, 99.7] | 99.0 [98.0, 99.7] | −4.1 [−7.1, −1.5] | +0.5 [−0.8, 1.8] | +0.8 [−0.3, 2.0] |
| bn-BD→en | 81.8 [76.6, 86.4] | 90.2 [87.0, 93.5] | 89.1 [85.3, 92.4] | 89.7 [85.9, 92.9] | −8.4 [−13.0, −4.3] | −1.1 [−3.5, 1.1] | −0.5 [−3.3, 2.4] |
| en→bn-BD | 96.2 [94.0, 98.1] | 98.6 [97.3, 99.7] | 99.2 [98.1, 100.0] | 99.2 [98.1, 100.0] | −2.4 [−4.6, −0.5] | +0.5 [−0.8, 1.9] | +0.5 [−0.8, 1.9] |

Major-error rate, corpus chrF and $/h at 9,000 English words an hour, in the order Gemma / sol / terra / 6.2-sol:

| direction | major | chrF | $/h |
|---|---|---|---|
| sq→en | 13% / 2% / 0% / 0% | 69.0 / 69.0 / 70.2 / 68.1 | 0.021 / 0.458 / 0.228 / 0.371 |
| en→sq | 2% / 0% / 0% / 0% | 62.4 / 62.2 / 63.7 / 61.0 | 0.023 / 0.485 / 0.235 / 0.449 |
| zh-Hant→en | 7% / 0% / 1% / 0% | 61.3 / 59.4 / 61.5 / 60.7 | 0.020 / 0.426 / 0.209 / 0.364 |
| en→zh-Hant | 3% / 0% / 0% / 0% | 37.4 / 37.9 / 36.8 / 35.5 | 0.021 / 0.428 / 0.214 / 0.412 |
| bn-BD→en | 15% / 4% / 9% / 7% | 64.3 / 64.4 / 66.1 / 63.6 | 0.020 / 0.514 / 0.257 / 0.368 |
| en→bn-BD | 1% / 0% / 0% / 0% | 51.9 / 48.7 / 50.1 / 47.6 | 0.021 / 0.466 / 0.237 / 0.457 |

Major-error rates here are rounded to whole percent; the results table above gives them exactly. chrF is low into
Chinese for every translator because chrF counts characters. Before the drops (all 100 sentences) the rule picks
the same translator in every direction. Every number, before and after the drops, is in
[`results.json`](results.json).

## Method

### Data

- **FLORES-200 devtest**, the same public archive as #110 (`flores200_dataset.tar.gz`, CC BY-SA 4.0).
- **Sentences:** the first 100 by id. `code/prep_flores.py` is #110's script with these three languages.
- **Codes:** `als_Latn` (Albanian), `zho_Hant` and `ben_Beng`.
- **bn-BD:** FLORES-200 has one Bengali, `ben_Beng`. It is standard written Bengali and not specific to Bangladesh.
  - Talk's bn-BD prompt was translated as Talk sends it ("Bengali (Bangladesh)").
  - The judge was told the reference is standard Bengali and not to count Bangladeshi spelling or vocabulary against
    a candidate (`code/judge_langs.json`), as #110 did for pt-PT.
- **Text only.**
  - en→x translates the FLORES English.
  - x→en translates the FLORES text itself, so these scores have no hearing errors.

### Translators

`code/prompts.ts` (#108's) builds the requests. `code/run.ts`, `code/or_guard.py` and `code/grade100.py` are #113's,
copied unchanged.

- **Source code:** the builds use lithos-server main (ed79e8c) and Live Translation main, both exported read-only
  with `git archive`. Talk's prompt code (`standard.ts`, `gemma.ts`, `sol.ts`, `foundry-effort.ts`) has not changed
  `speechPrompt` or any request body since #113.
- **Check:** this build gives request bodies byte-identical to #113's `requests.json` for 160 of #113's
  direction-sentences (Gemma Bedrock and OpenRouter, sol Foundry and OpenRouter, terra).
- **Hosts, as in #113:**
  - Gemma: Bedrock (`google.gemma-4-31b`, us-east-2, profile `lithos-evals`), then OpenRouter's zero-retention hosts.
  - sol: Foundry `gpt-6-sol-us`, reasoning low, then OpenRouter.
  - terra and gpt-6.2-sol: Live Translation's `openRouterSolBody`, streamed, reasoning low, zero retention, pinned
    to `azure/us`.
- **Limits:**
  - One call in flight per process, three processes per translator.
  - The translators ran one after another (`code/run_all.sh`), so no provider had more than 3 calls in flight.
  - sol was held to 45 requests a minute.
  - Each attempt timed out after 30 s; 429 and 5xx answers were retried.
  - OpenRouter batches checked the balance first and would pause below $8.
- **Failures:** 2 of 2,400 calls failed, both on timeouts. Each was retried once, as #113 did:
  - Gemma timed out on both hosts for en→sq 84. On the retry Bedrock timed out again and OpenRouter answered.
  - terra timed out on en→sq 3. On the retry it answered.

  Every translator answered every sentence.

### Judge

- `gemini-flash-latest` (it answered as `gemini-3.8-flash`), with #108's rubric.
- Blind: the candidates' order was shuffled per item (key in [`judge-key.json`](judge-key.json)).
- Five items a request, three requests at a time.
- Adequacy 1-5 rescaled to 0-100, with 2,000-sample bootstrap 95% intervals.

### The rule

As #113 and Talk apply it:

1. **Gemma or sol:** Gemma if it scores at least sol; if below sol, Gemma only when within 5 points **and** at
   least 80; otherwise sol.
2. **In front of sol:** where the route ends on sol, the cheaper of terra and gpt-6.2-sol (this direction's measured
   $/h) that passes the same test against sol goes first.

`code/analyze_x2.py` applies it.

### Today

`code/routing_today.ts` reads today's plan from lithos-server main:

- `autoPlan` at Standard and Private, mode talk, with Soniox off and on;
- `frontFor` for the translator in front of sol;
- `ruleGemmaTranslates`, `GEMMA_INTO_ENGLISH` and `gemmaOutOfEnglish` for which sets each direction falls in.

The output is [`routing-today.json`](routing-today.json).

### Answer-key check (PR #114's method)

`code/keycheck.py`, `code/keycheck_fable_batches.py` and `code/keycheck_merge.py` are #114's scripts, copied
unchanged.

1. **Flash:** `gemini-flash-latest`, text only. It saw only the original-language FLORES text and the English key,
   ten pairs a request. It flagged **23 of 300** (sq 4, zh-Hant 6, bn-BD 13).
2. **Fable:** one Claude Fable subagent judged the 23 flagged pairs with the same question and criteria. It agreed on
   12.
3. **Drop rule:** a sentence is dropped only when both judges say mismatch. **12 were dropped**
   ([`dropped.json`](dropped.json)), from both directions:
   - bn-BD 8 (34, 45, 51, 74, 75, 86, 88, 90);
   - sq 2 (80, 91);
   - zh-Hant 2 (31, 47).

   Kinds are in [`checks.json`](checks.json).

The drops matter most for bn-BD→en: terra goes from 87.2 and 10 major errors in 100 to 89.1 and 8 in 92.

### Major errors split (PR #116's method)

`code/split_classify.py` and `code/split_fable_batches.py` are #116's `classify.py` and `fable_batches.py`, with
only the language-name file changed.

1. **Flagged items:** every major-flagged translation of the rule's pick and of today's translator, after the drops:
   19 items (`code/analyze_x2.py collect`).
2. **Gemini:** `gemini-flash-latest` sorted each into "name only" or "meaning changed" (#116's rubric). It called
   **8 name only**.
3. **Fable:** one Claude Fable subagent judged those 8 with #116's brief. It agreed on **all 8**.
4. **Rule:** an item is name only only when both judges say so. Everything else is a meaning error.
5. **Meaning rate:** (major errors − names only) / n.

Item ids and labels are in [`labels.json`](labels.json).

## Cost

| item | $ |
|---|---|
| Gemma 4 (Bedrock, list price) | 0.03 |
| gpt-6-sol (Foundry, list price) | 0.70 |
| gpt-6.1-terra (OpenRouter's reported cost) | 0.35 |
| gpt-6.2-sol (OpenRouter's reported cost) | 0.61 |
| judge (list price) | 0.37 |
| answer-key check, Flash (list price) | 0.05 |
| major-error split, Gemini (list price) | 0.01 |
| **total** | **2.12** |

The Fable work was 2 Claude Code subagents on the plan, with no API billing.

## Files

- [`items.json`](items.json): FLORES ids, names and codes. **No FLORES text.**
- [`results.json`](results.json): every translator's numbers per direction before and after the drops, the rule,
  today's routing, the split, latency and cost.
- [`languages-extra2.json`](languages-extra2.json): for `gen-languages-page.py`.
- [`routing-today.json`](routing-today.json), [`dropped.json`](dropped.json), [`checks.json`](checks.json),
  [`labels.json`](labels.json), [`judge-key.json`](judge-key.json).
- Texts, translations, judgments and verdicts stay off-repo in `~/dev/eval-data/talk-translators-extra2-2026-12/`.

## Reproduce

Run from the data directory `DATA`. `CODE` is this folder's `code/`.

```
python3 -I CODE/prep_flores.py FLORES/devtest . 100                     # items.json, picks.json
# Bundle prompts.ts, run.ts and routing_today.ts with esbuild as their headers say (lithos-server and Live
# Translation beside this repo; --external:undici --external:ws; a cloudflare:workers stub for routing_today.ts).
node work/prompts.cjs items.json .                                       # requests.json
GEMINI_KEY=... python3 -I CODE/keycheck.py keycheck items.json picks.json items.json picks.json
python3 -I CODE/keycheck_fable_batches.py keycheck items.json picks.json items.json picks.json
# Fable verdict per batch -> keycheck/fable/verdict-NN.json
python3 -I CODE/keycheck_merge.py keycheck EVAL                         # dropped.json, checks.json
bash CODE/run_all.sh CODE                                                # the four translators
GEMINI_KEY=... ROUND=final KEYS_FILE=... CANDS_FILE=... LANGS=CODE/judge_langs.json python3 -I CODE/grade100.py .
venv/bin/python -I CODE/analyze_x2.py . EVAL collect split               # split/flagged.json
GEMINI_KEY=... python3 -I CODE/split_classify.py split/flagged.json split/verdicts-gemini.jsonl
python3 -I CODE/split_fable_batches.py split/flagged.json split/verdicts-gemini.jsonl split/fable
# Fable per batch (split/fable/INSTRUCTIONS.txt) -> split/fable/batch-N.verdicts.json
venv/bin/python -I CODE/analyze_x2.py . EVAL report split                # results.json, languages-extra2.json, labels.json
```
