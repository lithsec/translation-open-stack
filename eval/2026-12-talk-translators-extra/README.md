# Talk's translators for the seven languages FLEURS lacks, December 2026

The follow-up to [`../2026-12-talk-translators`](../2026-12-talk-translators/README.md) (PR #108) for the Talk
languages FLEURS has no recordings of: **Haitian Creole (ht), Akan/Twi (ak), Basque (eu), Kinyarwanda (rw), Sundanese
(su), Sinhala (si) and Portuguese (Portugal) (pt-PT)**. Same four translators, called exactly as #108 calls them
(that folder's `code/prompts.ts`, `code/run.ts`, `code/grade.py`, unchanged), same blind judge and scoring, on
**FLORES-200 text**, **100 sentences a direction**: 14 directions, 5,600 translations, 1,400 blind judgments.

## What differs from #108

- **Data: FLORES-200 devtest** (FLEURS was built from FLORES), the public archive
  `https://dl.fbaipublicfiles.com/nllb/flores200_dataset.tar.gz` (CC BY-SA 4.0), no sign-in. The first 100 sentences
  by id (line 1-100). `code/prep_flores.py`; ids in [`items.json`](items.json). Downloaded into its own directory and
  read with `python3 -I`. (openlanguagedata/flores_plus is gated behind accepted terms, so it was not used; its file
  list has only `por_Latn` for Portuguese.)
- **Codes, all present:** `hat_Latn`, `eus_Latn`, `kin_Latn`, `sun_Latn`, `sin_Sinh`, `por_Latn`, and both `aka_Latn`
  and `twi_Latn`. **Akan uses `twi_Latn`**: Talk's `ak` is "Akan (Twi)", and the hearing eval's Akan set is Twi.
  `aka_Latn` was not run.
- **† Portuguese: no European reference exists.** FLORES-200 `por_Latn` is **Brazilian** (in devtest: "ônibus" 11
  times, "econômico" 3, "você" 61, "equipe" 22; no "autocarro", "comboio", "económico" or "registo"). Portugal's
  Portuguese was run as Talk would run it (`pt-PT`, "Portuguese (Portugal)" in the prompt) and graded against the
  Brazilian reference. The judge was told the reference is Brazilian and not to count European spelling, vocabulary or
  grammar against a candidate (`code/judge_langs.json`). All four translators did write European Portuguese out of
  English (12-13 European spelling or usage markers each, 0 Brazilian ones). chrF has no such allowance, so it reads
  low for every translator there.
- **Text only.** en→x translates the FLORES English and is graded against the FLORES x text. x→en translates the
  **FLORES x text itself** (no recogniser) and is graded against the English. **Into English here leaves out hearing
  errors**: in Talk the translator gets what the recogniser heard, which #108 showed costs points (its into-English
  scores were on recognised speech). See "Into English with hearing" below.
- Everything else as #108: Talk's `speechPrompt` (no earlier context), Gemma on Bedrock then OpenRouter's ZDR hosts,
  sol on Foundry `gpt-6-sol-us` (reasoning low) then OpenRouter, terra as Live Translation's `openRouterTerraStream`
  body (streamed; Talk now calls terra with the same body unstreamed, lithos-server `src/terra.ts` `terraRequest`),
  Flash `gemini-3.8-flash` with `thinkingLevel: low`. One call in flight per process, 3 processes per translator; sol
  held to 45 a minute; 30 s per attempt (records keep production's timeouts), 429/5xx retried. Judge
  `gemini-flash-latest` (it answered as `gemini-3.8-flash`), blind, five items a request, adequacy reported 0-100,
  major-error flag, corpus chrF (sacrebleu 2.6.0), 95% bootstrap intervals (2,000), $/h at 9,000 English words an hour.
- **Bundling note:** Live Translation's checkout no longer had `node_modules`, so `undici` and `ws` (imported by its
  connection module, not by the request builders) were marked external and installed beside the bundle, off-repo.
  lithos-server was at main (a0de571) and Live Translation's provider files matched main.
- **One failed call:** Gemma on en→ak sentence 95 timed out on both hosts (30 s each), twice. It is scored as "no
  translation"; in production Talk would have fallen back to terra, then sol. Every other call answered.

## The rule, today and the change

**The rule**, as Talk applies it since lithos-server #194: Gemma if it scores at least sol; below sol, Gemma only within
5 points **and** at least 80; otherwise sol, **with terra in front of sol** unless terra fails the same rule against
sol. "Rule's pick" is the translator that answers first under that rule.

**Today** is lithos-server main (a0de571), read from the code by `code/routing_today.ts` into
[`routing-today.json`](routing-today.json): `autoPlan` (`src/routes/plan.ts:147`) → `chooseRoute`
(`src/routes/resolver.ts:687`) at Standard, mode talk, Soniox off. The answering translator is the same at Private.

- Every direction here is on hybrid-gemma except pt-PT→en (mai-gemma). Who translates is `ruleGemmaTranslates`
  (`src/testroutes.ts:238`):
  - **Into English:** sol unless the source is in `GEMMA_INTO_ENGLISH` (`src/testroutes.ts:283`). Of these languages
    only `pt` is in it, so pt-PT→en goes to Gemma (base language `pt`, measured on Brazilian). The other six go to sol.
  - **Out of English:** Gemma unless the target is in `SOL_TARGETS` (`src/testroutes.ts:273`: km, ht, lo) or
    `SOL_OUT_OF_ENGLISH` (`src/testroutes.ts:277`, none of these languages). So en→ht goes to sol, and
    en→ak/eu/rw/su/si/pt-PT go to Gemma. The plan's reason for ak, eu, rw, su and si is "family default (pair not
    measured)" (`src/routes/resolver.ts:769`).
- **terra:** wherever routing ends on sol, terra goes first (`src/index.ts:2100-2105`, `src/terra.ts`
  `translateSolTerraFirst`) unless the direction is in `TERRA_NOT_DIRECTIONS` (`src/terra.ts:60`, `terraDirection`
  `:73`). None of these 14 directions is in it. So today the first translator is terra on every x→en except pt-PT→en
  (Gemma), terra on en→ht, and Gemma on the other en→x.

**Tier** (of the rule's pick): Excellent 95+, Great 90-94, Good 85-89, Fair 75-84, Basic under 75.

| language | direction | today: translator (score) | best (score) | rule's pick (score) | tier | change? |
|---|---|---|---|---|---|---|
| Haitian Creole | ht→en | terra (90.5) | Flash (93.2, tied with terra) | terra (90.5) | Great | no |
| Haitian Creole | en→ht | terra (96.0) | sol (96.8, tied with terra) | terra (96.0) | Excellent | no |
| Akan (Twi) | ak→en | terra (74.5) | Flash (78.2, tied with sol, terra) | sol (76.2) | Fair | **yes**: terra → sol |
| Akan (Twi) | en→ak | Gemma (30.0) | sol (92.0, tied with terra) | terra (91.8) | Great | **yes**: Gemma → terra |
| Basque | eu→en | terra (95.2) | Flash (98.5 (clear)) | terra (95.2) | Excellent | no |
| Basque | en→eu | Gemma (40.5) | terra (97.8, tied with sol, Flash) | terra (97.8) | Excellent | **yes**: Gemma → terra |
| Kinyarwanda | rw→en | terra (80.8) | Flash (85.0, tied with sol) | terra (80.8) | Fair | no |
| Kinyarwanda | en→rw | Gemma (40.2) | terra (94.0, tied with sol, Flash) | terra (94.0) | Great | **yes**: Gemma → terra |
| Sundanese | su→en | terra (87.2) | Flash (90.2, tied with sol) | terra (87.2) | Good | no |
| Sundanese | en→su | Gemma (92.5) | terra (98.2 (clear)) | Gemma (92.5) | Great | no |
| Sinhala | si→en | terra (95.2) | Flash (95.2, tied with sol, terra) | terra (95.2) | Excellent | no |
| Sinhala | en→si | Gemma (92.5) | terra (98.0, tied with sol, Flash) | terra (98.0) | Excellent | **yes**: Gemma → terra |
| Portuguese (Portugal)† | pt-PT→en | Gemma (92.2) | Flash (97.2 (clear)) | Gemma (92.2) | Great | no |
| Portuguese (Portugal)† | en→pt-PT | Gemma (96.2) | terra (99.2, tied with sol, Flash) | Gemma (96.2) | Excellent | no |

"Best": highest mean judge adequacy. "Tied with": translators whose paired difference from the best has a 95%
interval including 0; "clear": none.

**What the rule changes (5 of 14 directions):**

- **en→ak, en→eu, en→rw: Gemma → terra.** Gemma is not usable into these: 30.0 / 40.5 / 40.2, with major errors in
  81% / 74% / 61% of sentences, against terra's 91.8 / 97.8 / 94.0. The gap is 52-62 points, far outside noise.
  These are the "family default (pair not measured)" picks.
- **en→si: Gemma → terra.** Gemma 92.5 against sol 97.8. Gemma − sol is −5.2 [−8.2, −2.5]: just over the 5-point
  margin and outside noise.
- **ak→en: terra → sol.** terra 74.5 against sol 76.2: within 5 points but under 80, so terra fails the rule. The
  difference, −1.8 [−5.8, 2.0], is within noise; no translator reaches 80 here (Flash 78.2 is best).
- **Unchanged:** ht both ways (terra), eu→en, rw→en, su→en and si→en (terra), en→su (Gemma 92.5 vs sol 96.0, within 5
  and ≥ 80; terra 98.2 is the clear best but the rule keeps Gemma), and pt-PT both ways (Gemma within 5 of sol).
- Flash has the best score into English in all seven languages (clear only for eu→en and pt-PT→en), but it isn't part
  of Talk's rule, and its first word takes 2.5 s at p50 / 6.2 s at p90, with 179 of 1,400 answers over Gemini's 6 s
  production timeout.

## Scores

Adequacy 0-100 [95% CI], paired differences against sol, corpus chrF and major-error rate (Gemma / sol / terra / Flash).

| direction | Gemma | sol | terra | Flash | Gemma − sol [95% CI] | terra − sol [95% CI] | chrF G / s / t / F | major G / s / t / F |
|---|---|---|---|---|---|---|---|---|
| ht→en | 77.2 [72.0, 82.2] | 89.2 [84.5, 93.5] | 90.5 [86.5, 94.0] | 93.2 [89.5, 96.0] | -12.0 [-17.2, -6.8] | +1.2 [-2.2, 5.0] | 67.7 / 67.9 / 69.1 / 71.4 | 17% / 12% / 8% / 4% |
| en→ht | 84.8 [81.0, 88.2] | 96.8 [93.8, 99.0] | 96.0 [93.0, 98.5] | 94.5 [91.2, 97.0] | -12.0 [-15.2, -8.8] | -0.8 [-2.8, 1.0] | 57.6 / 56.6 / 58.0 / 59.5 | 7% / 2% / 2% / 3% |
| ak→en | 26.8 [21.5, 31.8] | 76.2 [71.2, 81.0] | 74.5 [69.2, 79.5] | 78.2 [73.2, 82.8] | -49.5 [-55.5, -43.5] | -1.8 [-5.8, 2.0] | 44.9 / 55.9 / 56.6 / 59.3 | 84% / 21% / 28% / 16% |
| en→ak | 30.0 [25.8, 34.2] | 92.0 [89.5, 94.5] | 91.8 [89.2, 94.0] | 84.2 [80.8, 87.5] | -62.0 [-66.5, -57.2] | -0.2 [-3.5, 3.0] | 36.3 / 42.3 / 42.0 / 43.4 | 81% / 1% / 2% / 4% |
| eu→en | 78.5 [72.8, 84.0] | 95.0 [92.5, 97.2] | 95.2 [92.5, 97.5] | 98.5 [97.2, 99.5] | -16.5 [-21.8, -11.8] | +0.2 [-2.2, 3.0] | 59.9 / 61.5 / 63.8 / 65.1 | 21% / 2% / 3% / 0% |
| en→eu | 40.5 [36.2, 44.8] | 97.5 [95.8, 99.0] | 97.8 [96.2, 99.0] | 97.2 [95.5, 98.8] | -57.0 [-61.8, -52.5] | +0.2 [-1.8, 2.2] | 51.3 / 62.3 / 63.4 / 61.6 | 74% / 0% / 0% / 0% |
| rw→en | 56.2 [49.8, 62.5] | 81.8 [77.0, 86.0] | 80.8 [76.0, 85.2] | 85.0 [80.5, 89.2] | -25.5 [-31.5, -19.5] | -1.0 [-4.2, 2.2] | 54.2 / 58.8 / 60.2 / 62.9 | 49% / 16% / 15% / 10% |
| en→rw | 40.2 [35.0, 45.5] | 92.5 [89.2, 95.2] | 94.0 [91.0, 96.5] | 91.5 [88.2, 94.2] | -52.2 [-57.8, -46.8] | +1.5 [-0.8, 3.8] | 46.6 / 57.1 / 57.2 / 56.3 | 61% / 2% / 2% / 1% |
| su→en | 82.0 [77.8, 86.0] | 87.8 [84.2, 91.0] | 87.2 [83.8, 90.8] | 90.2 [86.8, 93.2] | -5.8 [-9.5, -1.8] | -0.5 [-2.8, 2.0] | 66.6 / 65.5 / 67.2 / 70.6 | 11% / 9% / 11% / 7% |
| en→su | 92.5 [89.8, 95.0] | 96.0 [94.2, 97.8] | 98.2 [96.8, 99.2] | 95.2 [93.2, 97.2] | -3.5 [-6.8, -0.5] | +2.2 [0.5, 4.0] | 53.6 / 51.0 / 52.6 / 53.4 | 1% / 0% / 0% / 1% |
| si→en | 82.5 [78.0, 86.5] | 94.5 [92.0, 96.8] | 95.2 [92.8, 97.5] | 95.2 [92.8, 97.5] | -12.0 [-16.2, -8.2] | +0.8 [-1.0, 2.5] | 63.5 / 64.4 / 66.4 / 67.4 | 18% / 2% / 3% / 2% |
| en→si | 92.5 [89.8, 95.0] | 97.8 [96.2, 99.0] | 98.0 [96.5, 99.5] | 97.5 [96.0, 99.0] | -5.2 [-8.2, -2.5] | +0.2 [-1.8, 2.2] | 51.6 / 52.3 / 52.9 / 53.7 | 1% / 0% / 0% / 0% |
| pt-PT→en | 92.2 [88.8, 95.5] | 94.8 [92.0, 97.2] | 93.5 [90.0, 96.2] | 97.2 [95.2, 98.8] | -2.5 [-5.5, 0.2] | -1.2 [-3.5, 0.8] | 73.9 / 69.7 / 72.9 / 75.6 | 7% / 6% / 7% / 2% |
| en→pt-PT | 96.2 [94.0, 98.0] | 99.2 [98.2, 100.0] | 99.2 [98.2, 100.0] | 98.2 [97.0, 99.5] | -3.0 [-5.2, -1.0] | +0.0 [-1.0, 1.0] | 69.8 / 64.2 / 65.0 / 68.7 | 2% / 0% / 0% / 0% |

## Into English with hearing

The text-only into-English numbers above **exclude hearing errors**. Beside them is what the hearing eval measured for
the same languages (`../2026-12-hearing-all-languages`, section "Languages FLEURS doesn't have",
`results_extra.json`): the Standard recogniser and its characters wrong on its own set. **Those sets are not FLORES
and are not the same sentences**, so the two numbers can't be combined into one score. Read them side by side: a
direction is only as good as both.

| language | Standard recogniser (CER %, its own set) | best translator on FLORES text | rule's pick on text |
|---|---|---|---|
| Haitian Creole | transcribe 5.2 | Flash 93.2 | terra 90.5 |
| Akan (Twi) | omni7b 9.1 | Flash 78.2 | sol 76.2 |
| Basque | transcribe 1.8 | Flash 98.5 | terra 95.2 |
| Kinyarwanda | omni7b 3.5 | Flash 85.0 | terra 80.8 |
| Sundanese | transcribe 1.7 | Flash 90.2 | terra 87.2 |
| Sinhala | scribe 2.3 | Flash 95.2 | terra 95.2 |
| Portuguese (Portugal)† | mai 4.6 | Flash 97.2 | Gemma 92.2 |

- Basque, Sundanese, Sinhala and Kinyarwanda are heard with under 4% of characters wrong (Kinyarwanda's set is a
  stand-in of picture descriptions, and 6.6% through the live service), so their text scores are a fair guide.
- **Akan** is weak on both sides: 9.1% CER in the batch run (12.5% through the live service, 19.3% on spontaneous
  speech) and the lowest text score (rule's pick 76.2, Fair). Expect Akan into English to land below its text tier.
- **Haitian Creole** (Transcribe 5.2%) and **European Portuguese** (MAI 4.6%, a parliamentary stand-in) sit between.

## Overall (these 7 languages)

| translator | into English: adequacy / major / chrF | out of English: adequacy / major / chrF | first token p50 / p90 (s) | last word p50 / p90 (s) | $/h median into / out | over production timeout |
|---|---|---|---|---|---|---|
| Gemma | 70.8 / 29.6% / 61.5 | 68.1 / 32.4% / 52.4 | 0.55 / 1.35 | 0.55 / 1.35 | 0.021 / 0.023 | 1 |
| sol | 88.5 / 9.7% / 63.4 | 96.0 / 0.7% / 55.1 | 1.28 / 2.25 | 1.28 / 2.25 | 0.512 / 0.448 | 2 |
| terra | 88.1 / 10.7% / 65.2 | 96.4 / 0.9% / 55.9 | 1.01 / 2.22 | 1.66 / 2.62 | 0.269 / 0.237 | 2 |
| Flash | 91.1 / 5.9% / 67.5 | 94.0 / 1.3% / 56.7 | 2.52 / 6.22 | 2.81 / 6.47 | 0.144 / 0.161 | 179 |

Gemma and sol are not streamed in Talk, so their first token is the whole answer. "Over production timeout": answers
slower than production waits (Gemma 8 s, sol on Foundry 8 s, terra 6 s, Gemini 6 s).

## Judge and chrF

The judge (`gemini-3.8-flash`) is also the Flash contestant. The judge and chrF agree on the best translator in all 7
into-English directions (Flash). They disagree in 5 of 7 out-of-English directions, and **in none of the 5 did the
judge pick Flash**:
- en→ht: judge sol (96.8), chrF Flash.
- en→ak: judge sol (92.0), chrF Flash (judge 84.2). This is the largest gap.
- en→su: judge terra (98.2), chrF Gemma (judge 92.5).
- en→si: judge terra (98.0), chrF Flash (97.5).
- en→pt-PT: judge terra (99.2), chrF Gemma (96.2). chrF is against the Brazilian reference here.

So there is no sign of the judge favouring Flash. Its leads are within noise everywhere but the three clear ones
(eu→en Flash, pt-PT→en Flash, en→su terra).

## Cost

| item | $ |
|---|---|
| Gemma 4 (Bedrock, list price) | 0.08 |
| gpt-6-sol (Foundry, list price) | 1.82 |
| gpt-6.1-terra (OpenRouter's reported cost) | 0.93 |
| Gemini 3.8 Flash (list price) | 0.56 |
| judge (list price) | 0.89 |
| **total** | **4.28** |

## Files

- `code/prep_flores.py`: the item set from FLORES-200 devtest. `code/routing_today.ts`: today's plan from
  lithos-server main. `code/judge_langs.json`: the language names the judge sees. `code/analyze_extra.py`: scores,
  the rule, tiers, the hearing view and the tables here.
- The translation and judging code is #108's, unchanged: `../2026-12-talk-translators/code/prompts.ts`, `run.ts`,
  `grade.py`.
- `items.json` (FLORES ids), `judge-key.json`, `routing-today.json`, `results.json`. **No FLORES text.** Texts,
  translations and judgments stay off-repo in `~/dev/eval-data/talk-translators-extra-2026-12/`.
