# English heard first: Talk's translators on recognised English, December 2026

What a listener gets in Talk when an English speaker talks: **English speech → Talk's Standard English recogniser →
the translator Talk answers with first → language x**. [#113](../2026-12-talk-translators-100/README.md) graded those
translators on the clean FLEURS English text; this eval (owner-approved, 2026-12-02) gives the same translators what
the recogniser actually heard from the FLEURS English recordings, and grades both side by side. 70 FLEURS languages,
#113's en→x sentences (up to 100 per direction, 6,929 direction-sentences, 449 distinct English sentences).

Headline (all sentences): pooled judge adequacy **97.8 clean → 92.2 heard**
(-5.64 points, 95% CI -6.02 to -5.24); major-error rate
**0.65% → 6.87%** (+6.22 points, 95% CI
5.64 to 6.80). By the languages page's major-error tiers,
**67 of 70 directions drop a tier or more, none rise**; heard: 3 excellent,
22 great, 38 good, 7 fair, 0 basic
(clean: 69 excellent, 1 great). The loss comes from the recogniser's
errors, not the translators: on the 3153 sentences Azure heard word for word, heard and clean grade
the same (0.7% vs 0.9% major).

Full tables: [results.md](results.md). Numbers: [results.json](results.json), [results-dropped.json](results-dropped.json).

## Recogniser: why Azure fast transcription, en-US

Talk's plan for each direction comes from lithos-server's `autoPlan` (`src/routes/plan.ts`), main 9764eb0, at
Standard, mode `talk` (`code/routing_now.ts`, read only; output [routing-now.json](routing-now.json)). For English
speakers it picks **Azure** in all 70 directions with Soniox off. With `TALK_AUTO_SONIOX` on (it is `"true"` in
`wrangler.jsonc`, owner 2026-11-16), **Soniox hears English instead in es, fr, vi, ar, fa, uk and hi conversations**
(`src/routes/sonioxtalk.ts`: both people's directions must qualify). This eval measures Azure only, so for those seven
directions the heard numbers describe Talk with the switch off (or when Soniox has no room); with it on they are not
measured here.

The English was heard once per sentence by Azure fast transcription (the per-utterance API Talk's `/v1/hear` uses),
locale en-US, from the first FLEURS en_us recording of each id (`code/fetch_en.py`, `code/hear_en.py`; three requests
at a time). Against the FLEURS English transcript (`code/score_en.py`): **CER 2.37%, WER 4.99%** over the 449
sentences; 204 of 449 heard exactly; no errors, nothing empty. Per language and per
sentence: [hearing-en.json](hearing-en.json) (scores only).

## Translations

Talk's first-answering translator per direction (`routing-now.json`, `sonioxOff.first`): gpt-6.1-terra in 38
directions, Gemma 4 in 31, gpt-6.2-sol for Khmer. Each was given the heard English with production's own request
bodies (`code/prompts_heard.ts`, #108's prompts with the heard text; `CLEAN=1` rebuilds #113's bodies as a check) and
#113's runner (`../2026-12-talk-translators-100/code/run.ts`): 6,929 translations, none failed or empty, ~$2.83.
The clean translations are #113's own calls of the same translator on the FLEURS English (its off-repo `calls/`).

## Grading: side by side, blind

`code/grade_heard.py`: #113's `grade100.py` rubric verbatim (checked identical), `gemini-flash-latest` (answered as
`gemini-3.8-flash`), temperature 0, thinking low, JSON, five items per request, three requests at a time.
Per item the judge sees SOURCE = the FLEURS English text (what was really said), REFERENCE = the FLEURS text in language
x, and **two candidates under letters shuffled per item** (seeded): the translator's translation of the clean English
and of the heard English. Both are scored in the same request, so the paired difference is not judge drift between
runs. Adequacy points = (1-5 − 1) / 4 × 100; major = the judge's major-error flag. 1387 requests, no failures,
**judge ~$2.83**.

Checks on the pairing:
- 1447 of 6,929 pairs were word-for-word identical (1,076 where the English was heard exactly, 371 where it was not).
- Sentences heard exactly: adequacy 97.6 clean vs 97.1 heard; so showing the two together
  does not by itself push one down.
- The clean candidates' paired grades are close to #113's stand-alone grades of the very same translations:
  adequacy 97.8 vs 96.3, major 0.65% vs
  0.89%. Slightly kinder next to a worse candidate; that makes the clean tiers here a
  little better than the page's current from-English tiers (which come from #113 alone and, for some directions, from
  #113's chosen translator rather than the first-answering one; e.g. am: terra answers first, the rule's translator is sol).

## Results

### All sentences

| sentence WER | sentences | clean adequacy | heard adequacy | clean major | heard major |
|---|---:|---:|---:|---:|---:|
| 0 | 3153 | 97.6 | 97.1 | 0.7% | 0.9% |
| 0-10 | 2759 | 97.9 | 89.9 | 0.5% | 9.9% |
| 10-20 | 863 | 97.9 | 84.7 | 0.8% | 14.5% |
| 20+ | 154 | 98.1 | 74.0 | 0.0% | 32.5% |

- Adequacy significantly lower when heard (95% CI below 0) in 65 of 70 directions, higher in none.
  Major-error rate significantly higher in 53, lower in none.
- Heard tiers: excellent cs, sd, uk; fair: af 17.2%, de 11.0%, fil 11.0%, fr 12.0%, id 12.0%, pa 11.0%, tr 11.0%.
- **Directions that change tier (clean → heard):** af (excellent -> fair), am (excellent -> great), ar (excellent -> good), az (excellent -> great), be (excellent -> good), bg (excellent -> great), bn-IN (excellent -> good), ca (excellent -> good), da (excellent -> good), de (excellent -> fair), el (excellent -> good), es (excellent -> good), et (excellent -> great), fa (excellent -> good), fi (excellent -> good), fil (excellent -> fair), fr (excellent -> fair), gl (excellent -> great), gu (excellent -> good), ha (excellent -> great), he (excellent -> great), hi (excellent -> good), hr (excellent -> great), hu (excellent -> great), hy (excellent -> great), id (excellent -> fair), is (excellent -> great), it (excellent -> good), ja (excellent -> good), jv (excellent -> good), ka (excellent -> great), kk (excellent -> good), km (excellent -> great), kn (excellent -> great), ko (excellent -> good), lo (excellent -> good), lt (excellent -> good), lv (excellent -> good), mk (excellent -> good), ml (excellent -> great), mn (excellent -> good), mr (excellent -> good), ms (excellent -> good), my (excellent -> good), nb (excellent -> good), ne (great -> good), nl (excellent -> good), pa (excellent -> fair), pl (excellent -> good), pt-BR (excellent -> good), ro (excellent -> good), ru (excellent -> great), sk (excellent -> good), sl (excellent -> great), sr (excellent -> good), sv (excellent -> great), sw (excellent -> good), ta (excellent -> good), te (excellent -> great), th (excellent -> great), tr (excellent -> fair), ur (excellent -> good), uz (excellent -> great), vi (excellent -> good), yue (excellent -> good), zh-Hans (excellent -> good), zu (excellent -> great).
- Unchanged: cs, sd, uk.
- Secondary, adequacy bands (Excellent 95+, Great 90-95, Good 85-90, Fair 75-85, Basic): clean {'Excellent': 70},
  heard {'Good': 13, 'Great': 45, 'Excellent': 12}; 58 directions change band.
- By translator (not controlled: each covers different languages), mean adequacy change: terra -4.4, Gemma
  -7.2, gpt-6.2-sol (km) -3.5; mean heard major rate terra 5.1%, Gemma 9.1%, gpt-6.2-sol 3.0%.
  The ten highest heard major rates are all Gemma directions. Whether Gemma copes worse with recognition errors would
  need the same languages through both translators; not measured here.

### With answer-key contradictions dropped

[answer-key-dropped.json](answer-key-dropped.json) is a copy of `eval/2026-12-answer-key-check/dropped.json` at commit
174be47 (branch `eval/answer-key-check-2026-12`, the parallel eval): per language, the FLEURS ids whose English key
contradicts the original text. 243 direction-sentences dropped, 6686 left.

- Pooled adequacy 98.0 clean → 92.4 heard (-5.56, 95% CI -5.92 to -5.17);
  major 0.51% → 6.61% (+6.10 points, 95% CI 5.50 to 6.67).
- Heard tiers: {'excellent': 1, 'great': 22, 'good': 40, 'fair': 7, 'basic': 0} (clean {'excellent': 68, 'great': 2, 'good': 0, 'fair': 0, 'basic': 0}); **69 directions change tier (69 down, 0 up):** af (excellent -> fair), am (excellent -> great), ar (excellent -> good), az (excellent -> great), be (excellent -> good), bg (excellent -> great), bn-IN (excellent -> good), ca (excellent -> good), cs (excellent -> great), da (excellent -> good), de (excellent -> fair), el (excellent -> good), es (excellent -> good), et (excellent -> good), fa (excellent -> fair), fi (excellent -> good), fil (excellent -> fair), fr (excellent -> fair), gl (excellent -> great), gu (excellent -> good), ha (excellent -> great), he (excellent -> great), hi (excellent -> good), hr (excellent -> great), hu (excellent -> great), hy (excellent -> great), id (excellent -> fair), is (excellent -> great), it (excellent -> good), ja (excellent -> good), jv (excellent -> good), ka (excellent -> great), kk (excellent -> good), km (excellent -> great), kn (excellent -> great), ko (excellent -> good), lo (excellent -> good), lt (excellent -> good), lv (excellent -> good), mk (excellent -> good), ml (excellent -> great), mn (great -> good), mr (excellent -> good), ms (excellent -> good), my (excellent -> good), nb (excellent -> good), ne (great -> good), nl (excellent -> good), pa (excellent -> good), pl (excellent -> good), pt-BR (excellent -> good), ro (excellent -> good), ru (excellent -> great), sd (excellent -> great), sk (excellent -> good), sl (excellent -> great), sr (excellent -> good), sv (excellent -> great), sw (excellent -> good), ta (excellent -> good), te (excellent -> great), th (excellent -> great), tr (excellent -> fair), ur (excellent -> good), uz (excellent -> great), vi (excellent -> good), yue (excellent -> good), zh-Hans (excellent -> good), zu (excellent -> good).
- Against all sentences, the tier changes that differ: cs: unchanged vs excellent -> great, et: excellent -> great vs excellent -> good, fa: excellent -> good vs excellent -> fair, mn: excellent -> good vs great -> good, pa: excellent -> fair vs excellent -> good, sd: unchanged vs excellent -> great, zu: excellent -> great vs excellent -> good.
- Heard excellent: uk; fair: af 16.7%, de 11.0%, fa 10.6%, fil 11.7%, fr 12.1%, id 11.5%, tr 10.2%.

## For the languages page

[languages-heard.json](languages-heard.json) (all sentences) and [languages-heard-dropped.json](languages-heard-dropped.json)
(answer-key contradictions dropped): lang → `heard_major_rate`, `heard_tier`, `heard_adequacy`, `clean_major_rate`,
`clean_tier`, `n`, with gen-languages-page.py's tier names (excellent ≤2%, great ≤5%, good ≤10%, fair ≤20%, basic
above). For lithos-server's `scripts/gen-languages-page.py` to read later; lithos-server is not changed here. The seven
languages FLEURS lacks (#110) are not covered.

## Reproduce

Data stays off-repo (`~/dev/eval-data/talk-translators-english-heard-2026-12`: audio, transcripts, translations,
judgments). This directory holds ids and scores only.

```
python3 -I code/fetch_en.py ../2026-12-talk-translators-100/items.json DATA/audio_en
AZURE_SPEECH_KEY=... AZURE_SPEECH_REGION=eastus python3 -I code/hear_en.py DATA/audio_en DATA/heard_en.json
python3 -I code/score_en.py DATA/audio_en/set.json DATA/heard_en.json ../2026-12-talk-translators-100/items.json hearing-en.json
python3 -I code/prep_heard.py DATA_113/items.json DATA/heard_en.json DATA
# routing-now.json: code/routing_now.ts (header); requests: code/prompts_heard.ts; calls: #113's run.ts
GEMINI_KEY=... ROUTING=routing-now.json LANGS=../2026-12-hearing-all-languages/code/languages.json \
  python3 -I code/grade_heard.py DATA_113 DATA
python3 -I code/analyze_heard.py DATA_113 DATA .
python3 -I code/analyze_heard.py DATA_113 DATA . answer-key-dropped.json
python3 -I code/tables_heard.py .
```

## Cost

Translations ~$2.83 (OpenRouter and Bedrock), judge ~$2.83 (Gemini eval key). Azure hearing: 4,573 s of audio, one
request per sentence (no extra calls in the grading step).
