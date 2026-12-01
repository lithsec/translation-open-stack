# Talk's translators for every language, December 2026

Which translator is best in each direction for every Lithos Talk language FLEURS covers? Four candidates, each
called exactly as production calls it, on the same sentences, graded blind in one round:

- **Gemma 4 31B**: Talk's Standard order (lithos-server `src/gemma.ts`): Amazon Bedrock (`google.gemma-4-31b`,
  bedrock-mantle us-east-2) first, OpenRouter's zero-retention host list second. Not streamed (as Talk).
- **gpt-6-sol**: Talk's Standard order (`src/sol.ts`): our Foundry deployment `gpt-6-sol-us` (`foundryPairFields`:
  `reasoning_effort: low`, `prompt_cache_key`) first, OpenRouter `openai/gpt-6-sol` pinned to `azure/us` second.
  Not streamed (as Talk).
- **gpt-6.1-terra**: as Live Translation calls it (`src/main/providers/openrouter.ts` `openRouterTerraStream`):
  OpenRouter `openai/gpt-6.1-terra`, streamed, reasoning low, provider `{zdr: true, data_collection: "deny", only:
  ["azure/us"], allow_fallbacks: false}`, with **Talk's** prompt so the comparison is fair.
- **Gemini 3.8 Flash**: Gemini API `gemini-3.8-flash` (confirmed with `models.list` on 2026-12-01), Live
  Translation's `geminiOnce` body (`streamGenerateContent`, temperature 0, `thinkingLevel: low`), streamed, Talk's prompt.

70 languages × 2 directions = **140 directions**, 25 sentences each, **14,000 translations** and 3,500 blind
judgments. Every number here is in [`results.json`](results.json); the full tables (per-direction scores, latency and
cost for every translator) are in [`results.md`](results.md).

## How it was run

- **Sentences.** For each language, the first 25 FLEURS sentence ids (in the hearing eval's file order) that every
  recogniser in `../2026-12-hearing-all-languages` (PR #107, branch `eval/hearing-all-languages-2026-12`) answered, and that have an
  English FLEURS text. The ids and the recogniser per language are in [`items.json`](items.json). FLEURS is parallel,
  so the same id has an English reference (en_us, fetched from the test/dev/train lists as `code/fetch.py` does).
- **Into English (x→en).** The source is what the best Standard recogniser heard: lowest CER among azure, azurert,
  mai, transcribe, scribe, gemini and chirp3 in the hearing eval's `results.json`, with Omnilingual (live7b, else
  omni7b) only when 3+ points better (it never was). Chirp 3 for he, km, lo, mn; Gemini for be, my, ne, sd; Scribe
  for ha; MAI where the hearing eval ran it; Azure elsewhere. Graded against the FLEURS English text.
- **Out of English (en→x).** The source is the FLEURS English text, graded against the FLEURS text in language x.
- **Prompt.** Talk's `speechPrompt` (lithos-server `src/standard.ts`, the correct-then-translate prompt) for all four,
  imported from the production code and bundled (`code/prompts.ts`); the request bodies are the production builders'
  (`gemmaBody`, `foundryPairFields`, `solRequest`, Live Translation's `openRouterSolBody`). One sentence per request,
  **no earlier context** (`context = []`).
- **Live Translation's prompt differs** (`translateMessages`, `src/main/providers/translate-common.ts`): it says
  "live speech recognition" without "in a conversation", leaves out "keeping its meaning and tone", wraps the text in
  `<speech>` instead of `<sentence>`, has no context section, and adds a not-speech rule (noise, filler or a few
  unconnected words: answer nothing). terra in Live Translation therefore runs on a slightly different prompt than it
  had here; the differences don't touch FLEURS' full sentences except possibly the tone line.
- **Concurrency and latency.** One translator and one call in flight per process, three processes per translator (at
  most 3 in flight per provider). A first run with all lanes in one Node process was set aside: in one process a
  request waits behind another open request to the same origin (the 2026-11-23 translator bench, section 6), which
  inflated every latency. sol was held to 45 requests a minute (the Foundry deployment's 100 a minute is shared with
  production). Talk's Gemma and sol are not streamed, so their first token is the whole answer.
- **Timeouts and retries (eval only).** 30 s per attempt instead of production's (Gemma 8 s, Foundry first 8 s,
  OpenRouter 6 s, Gemini 6 s), so slow answers were measured, not lost; the records keep how many passed production's
  timeout. 429/5xx retried on the same host with backoff. Every one of the 14,000 calls answered: Gemma all on
  Bedrock, sol all on Foundry (one 500, retried), terra none retried, Flash one 503 and one 30 s timeout (retried).
- **Judge.** `gemini-flash-latest` (it answered as `gemini-3.8-flash`, the same model as the Flash contestant),
  temperature 0, `thinkingLevel: low`. Per item the four translations were shuffled under A-D with a per-item seed and
  the key kept apart ([`judge-key.json`](judge-key.json)); five items of one direction per request, each with the
  source, the reference and the four candidates. Adequacy 1-5 (reported here as 0-100: (a − 1) / 4 × 100), fluency
  1-5, and a major-error flag (meaning changed, omission, added content, wrong language, no translation).
- **chrF** (sacrebleu 2.6.0, corpus chrF per direction and translator) against the same reference, as a check that
  does not depend on an LLM, since the judge is the same model as one contestant.
- **Statistics.** 95% bootstrap intervals (2,000 resamples) on each mean, and **paired** bootstrap intervals on the
  winner's lead over the runner-up and on each candidate's difference from sol. A lead is "outside noise" when its
  paired interval is above 0.
- **$/h** at 9,000 English words an hour (the FLEURS English words of the same sentences), from the provider's
  reported cost where given (OpenRouter's `usage.cost`: terra) and list prices otherwise (lithos-server
  `src/prices.ts`: Gemma on Bedrock $0.14/$0.40, sol on Foundry Data Zone $2.20/$11 per 1M tokens; Flash $0.75/$3.75,
  the Gemini API standard tier), reasoning tokens counted as output.
- **Not covered:** the nine Talk languages FLEURS has no recordings of (ak, sq, eu, zh-Hant, rw, pt-PT, si, su, ht),
  so Haitian Creole is not in this eval. English itself (no en→en).
- **Texts stay off-repo.** Transcripts, references and translations are in `~/dev/eval-data/talk-translators-2026-12/`
  (`items.json`, `requests.json`, `calls/`, `judgments.jsonl`); this folder holds ids, scores and names only.

## Findings

1. **Gemini 3.8 Flash, gpt-6-sol and gpt-6.1-terra are level on quality almost everywhere.** Into English Flash
   averages 90.4 against sol's 89.0 and terra's 88.8; out of English the three are at 97.1-97.3. In 136 of 140
   directions the winner's lead is within noise (n = 25). The four clear wins are all Flash's: az→en, my→en, cs→en
   and en→pa.
2. **Gemma 4 is well behind out of English in many languages Talk gives it today**, and behind into English almost
   everywhere: 78.4 into English (20.8% of sentences with a major error, against sol's 8.9%) and 87.8 out of English
   (8.1% major, sol 0.1%). Out of English it collapses in several European and African languages: Icelandic 53 vs 98,
   Estonian 58 vs 100, Latvian 58 vs 99, Zulu 55 vs 95, Georgian 67 vs 96, Hungarian 71 vs 97, Lithuanian 72 vs 99
   (judge fluency 2.3-3.6 there). chrF agrees on the direction of every one of these gaps.
3. **Flash is the slowest and the least predictable.** First word 2.67 s p50 / 6.16 s p90, against sol's whole answer
   in 1.18 / 2.19 s, terra's first word in 0.95 / 2.29 s and Gemma's whole answer in 0.57 / 1.34 s. 397 of 3,500 Flash
   answers (11%) took longer than the 6 s Live Translation gives Gemini, so in production those would have gone to the
   fallback. Its quality lead does not come free.
4. **Cost, median $/h per listener language** (into / out of English): Gemma 0.02 / 0.02, Flash 0.17 / 0.15, terra
   0.29 / 0.23, sol 0.60 / 0.44. terra is half of sol's cost on the same Azure host; Flash a quarter.
5. **The judge is not visibly favouring Flash.** chrF ranks Flash first in both directions too (65.7 into English,
   58.4 out), and picks Flash as the best translator in 86 directions where the judge picked it in 66. Where the two
   disagree (80 directions), the judge's lead is always within noise; in 24 of them chrF's pick scores 5+ judge
   points lower, and 17 of those are chrF preferring Gemma out of English (its wording is closer to FLEURS' literal
   references while the judge flags meaning errors; e.g. en→sd Gemma 77 vs terra 98, en→uz 84 vs 98).
6. **The hardest directions are into English from what the recogniser misheard:** Burmese (Flash 76), Lao (sol 73),
   Mongolian (Flash 78), Khmer (sol 77), Javanese (terra 76), Zulu (Flash 80), Hebrew (Flash 82). There, every
   translator is limited by the transcript; differences between them are small.

## Overall

| translator | into English: adequacy / major / chrF / wins | out of English: adequacy / major / chrF / wins | first token p50 / p90 (s) | last word p50 / p90 (s) | $/h median (into / out of en) | failed calls | over production timeout |
|---|---|---|---|---|---|---|---|
| Gemma 4 | 78.4 / 20.8% / 62.3 / 0 | 87.8 / 8.1% / 56.6 / 2 | 0.57 / 1.34 | 0.57 / 1.34 | 0.021 / 0.023 | 0 | 2 |
| gpt-6-sol | 89.0 / 8.9% / 63.1 / 14 | 97.3 / 0.1% / 55.2 / 19 | 1.18 / 2.19 | 1.18 / 2.19 | 0.599 / 0.444 | 0 | 2 |
| gpt-6.1-terra | 88.8 / 9.9% / 64.8 / 14 | 97.3 / 0.6% / 56.7 / 25 | 0.95 / 2.29 | 1.50 / 2.56 | 0.287 / 0.227 | 0 | 5 |
| Gemini 3.8 Flash | 90.4 / 7.2% / 65.7 / 42 | 97.1 / 0.7% / 58.4 / 24 | 2.67 / 6.16 | 2.80 / 6.31 | 0.171 / 0.153 | 0 | 397 |

"Wins": directions where the translator has the highest mean adequacy (ties broken by fewer major errors, then chrF). Gemma and sol are not streamed in Talk, so their first token is the whole answer. "Over production timeout": answers slower than production waits (Gemma 8 s, sol on Foundry 8 s, terra 6 s, Gemini 6 s).

## Winners per direction

Winner: highest mean judge adequacy (✓ = lead over the runner-up outside noise; otherwise tied with the listed). Std / Priv: the rule's pick at Standard / Private. Today: Talk's Gemma-or-sol as it runs (* = Live Translation runs terra here).

| language | x→en winner | tied | Std / Priv / today | en→x winner | tied | Std / Priv / today |
|---|---|---|---|---|---|---|
| Afrikaans (af) | Flash | sol, terra | Flash / terra / sol | Flash | sol, terra | Gemma / Gemma / gemma |
| Amharic (am) | Flash | sol, terra | Flash / terra / sol | Flash | sol, terra | Flash / terra / gemma |
| Arabic (ar) | Flash | sol, terra | Flash / terra / gemma | Flash | sol, terra | Flash / terra / sol |
| Armenian (hy) | Flash | sol, terra | Flash / terra / sol | Flash | sol, terra | Flash / terra / gemma |
| Azerbaijani (az) | Flash ✓ | - | Flash / sol / sol | sol | terra | terra / terra / gemma |
| Belarusian (be) | Flash | sol, terra | Flash / terra / sol | sol | terra, Flash | Flash / terra / gemma |
| Bengali (India) (bn-IN) | terra | sol, Flash | Flash / terra / sol | Flash | Gemma, sol, terra | Gemma / Gemma / gemma |
| Bulgarian (bg) | terra | sol, Flash | Flash / terra / sol | terra | Flash | Flash / terra / gemma |
| Burmese (my) | Flash ✓ | - | Flash / terra / sol | terra | Gemma, sol, Flash | Gemma / Gemma / gemma |
| Cantonese (yue) | sol | terra, Flash | Flash / terra / sol | terra | Gemma, sol, Flash | Gemma / Gemma / gemma |
| Catalan (ca) | sol | terra, Flash | Flash / terra / sol | Flash | sol, terra | Flash / terra / gemma |
| Chinese (Simplified) (zh-Hans) | Flash | sol, terra | Flash / Gemma / gemma | Flash | sol, terra | Flash / Gemma / gemma |
| Croatian (hr) | terra | sol, Flash | Flash / terra / sol | sol | terra, Flash | Flash / terra / gemma |
| Czech (cs) | Flash ✓ | - | Flash / Gemma / sol | terra | sol, Flash | Flash / terra / gemma |
| Danish (da) | Flash | Gemma, sol, terra | Flash / sol / sol | terra | sol, Flash | Flash / terra / gemma |
| Dutch (nl) | terra | sol, Flash | Flash / terra / sol | terra | Gemma, sol, Flash | Gemma / Gemma / gemma |
| Estonian (et) | Flash | Gemma, sol, terra | Gemma / Gemma / sol | Flash | sol, terra | Flash / terra / gemma |
| Filipino (fil) | sol | terra, Flash | Flash / terra / gemma | terra | Gemma, sol, Flash | Gemma / Gemma / gemma |
| Finnish (fi) | Flash | sol, terra | Flash / terra / sol | terra | sol, Flash | Flash / terra / gemma |
| French (fr) | sol | terra, Flash | Gemma / Gemma / gemma* | terra | Gemma, sol, Flash | Gemma / Gemma / gemma* |
| Galician (gl) | Flash | sol, terra | Flash / terra / sol | sol | terra, Flash | Flash / terra / gemma |
| Georgian (ka) | sol | terra, Flash | terra / terra / sol | Flash | sol, terra | Flash / terra / gemma |
| German (de) | Flash | sol, terra | Gemma / Gemma / sol | sol | Gemma, terra, Flash | Gemma / Gemma / gemma |
| Greek (el) | terra | sol, Flash | Flash / terra / sol | Flash | sol, terra | Flash / terra / gemma |
| Gujarati (gu) | Flash | sol, terra | Flash / terra / sol | Gemma | sol, terra, Flash | Gemma / Gemma / gemma |
| Hausa (ha) | Flash | sol, terra | Flash / sol / sol | sol | terra, Flash | Flash / terra / gemma |
| Hebrew (he) | Flash | sol | Flash / sol / sol | terra | Gemma, sol, Flash | Gemma / Gemma / gemma |
| Hindi (hi) | sol | terra | Flash / terra / sol | Flash | Gemma, sol, terra | Gemma / Gemma / gemma |
| Hungarian (hu) | Flash | sol, terra | Flash / terra / sol | terra | sol, Flash | Flash / terra / gemma |
| Icelandic (is) | Flash | sol, terra | Flash / terra / sol | sol | terra, Flash | Flash / terra / gemma |
| Indonesian (id) | sol | Flash | Flash / sol / sol | Gemma | sol, terra, Flash | Gemma / Gemma / gemma |
| Italian (it) | Flash | Gemma, sol, terra | Gemma / Gemma / sol | sol | terra, Flash | Flash / sol / gemma |
| Japanese (ja) | terra | Gemma, sol, Flash | Gemma / Gemma / sol | sol | Gemma, terra, Flash | Gemma / Gemma / sol |
| Javanese (jv) | terra | sol, Flash | terra / terra / sol | Flash | Gemma, sol, terra | Gemma / Gemma / gemma |
| Kannada (kn) | terra | sol, Flash | Flash / terra / sol | sol | terra, Flash | Flash / terra / gemma |
| Kazakh (kk) | terra | sol, Flash | Flash / terra / sol | terra | sol, Flash | Flash / terra / gemma |
| Khmer (km) | sol | Gemma, terra, Flash | sol / sol / sol* | Flash | sol, terra | Flash / terra / sol* |
| Korean (ko) | Flash | Gemma, sol, terra | Gemma / Gemma / sol | terra | Gemma, sol, Flash | Gemma / Gemma / gemma |
| Lao (lo) | sol | terra, Flash | sol / sol / sol | terra | sol, Flash | Flash / terra / sol |
| Latvian (lv) | terra | sol, Flash | Flash / terra / sol | Flash | sol, terra | Flash / terra / gemma |
| Lithuanian (lt) | Flash | sol, terra | Flash / terra / sol | sol | terra, Flash | Flash / terra / gemma |
| Macedonian (mk) | terra | sol, Flash | Flash / terra / sol | Flash | sol, terra | Flash / terra / gemma |
| Malay (ms) | Flash | sol, terra | Flash / terra / sol | sol | Gemma, terra, Flash | Gemma / Gemma / gemma |
| Malayalam (ml) | sol | terra, Flash | Flash / terra / sol | sol | terra, Flash | Flash / terra / gemma |
| Marathi (mr) | sol | terra, Flash | Flash / terra / sol | sol | Gemma, terra, Flash | Gemma / Gemma / gemma |
| Mongolian (mn) | Flash | sol | Flash / sol / sol | sol | terra, Flash | Flash / terra / gemma |
| Nepali (ne) | terra | sol, Flash | Flash / terra / sol | terra | sol, Flash | Flash / terra / gemma |
| Norwegian Bokmål (nb) | Flash | sol, terra | Flash / terra / sol | terra | Gemma, sol, Flash | Gemma / Gemma / gemma |
| Persian (fa) | Flash | terra | Flash / terra / gemma | Flash | sol, terra | Flash / terra / sol |
| Polish (pl) | Flash | Gemma, sol, terra | Gemma / Gemma / sol | Flash | Gemma, sol, terra | Gemma / Gemma / gemma |
| Portuguese (Brazil) (pt-BR) | Flash | Gemma, sol, terra | Gemma / Gemma / sol* | sol | Gemma, terra, Flash | Gemma / Gemma / gemma* |
| Punjabi (pa) | Flash | sol, terra | Flash / terra / sol | Flash ✓ | sol | Flash / Gemma / gemma |
| Romanian (ro) | Flash | Gemma, sol, terra | Flash / Gemma / sol | terra | sol, Flash | Flash / terra / gemma |
| Russian (ru) | terra | Gemma, sol, Flash | Gemma / Gemma / sol | Flash | Gemma, sol, terra | Gemma / Gemma / gemma |
| Serbian (sr) | Flash | terra | Flash / terra / sol | Flash | sol, terra | Flash / terra / gemma |
| Sindhi (sd) | Flash | sol, terra | Flash / sol / sol | terra | sol, Flash | Flash / terra / gemma |
| Slovak (sk) | terra | sol, Flash | Flash / terra / sol | terra | sol, Flash | Flash / terra / gemma |
| Slovenian (sl) | sol | terra, Flash | Flash / terra / sol | sol | terra, Flash | Flash / terra / gemma |
| Spanish (es) | Flash | Gemma, sol, terra | Gemma / Gemma / gemma* | terra | sol, Flash | Gemma / Gemma / gemma* |
| Swahili (sw) | Flash | terra | Flash / terra / sol* | Flash | sol, terra | Flash / terra / sol* |
| Swedish (sv) | Flash | Gemma, sol, terra | Gemma / Gemma / sol | Flash | Gemma, sol, terra | Gemma / Gemma / gemma |
| Tamil (ta) | Flash | sol, terra | Flash / terra / sol | terra | sol, Flash | Flash / terra / gemma |
| Telugu (te) | Flash | sol | Flash / sol / sol | Flash | terra | Flash / terra / gemma |
| Thai (th) | Flash | sol, terra | Flash / terra / sol | Flash | Gemma, sol, terra | Gemma / Gemma / gemma |
| Turkish (tr) | Flash | Gemma, sol, terra | Gemma / Gemma / sol | terra | Gemma, sol, Flash | Gemma / Gemma / gemma |
| Ukrainian (uk) | Flash | Gemma, sol, terra | Gemma / Gemma / sol | terra | Gemma, sol, Flash | Gemma / Gemma / sol |
| Urdu (ur) | Flash | terra | Flash / terra / sol | sol | terra, Flash | Flash / terra / gemma |
| Uzbek (uz) | sol | terra, Flash | Flash / terra / sol | terra | sol, Flash | Flash / terra / gemma |
| Vietnamese (vi) | sol | terra, Flash | Flash / terra / gemma | terra | Gemma, sol, Flash | Gemma / Gemma / gemma |
| Zulu (zu) | Flash | sol, terra | Flash / terra / sol | sol | terra, Flash | terra / terra / gemma |

## Comparison with today's routing

**What "today" means here.** Talk's Gemma-or-sol choice on its Gemma routes (lithos-server
`src/testroutes.ts`: `ruleGemmaTranslates`, the owner's rule's table, and `gemmaTranslates`, as it runs, which differs
only for en→fr, Gemma by the owner's decision), read from the production code by `code/routing.ts` into
[`routing-today.json`](routing-today.json). hybrid-gemma and mai-gemma give the same answer for every direction here.
Other engines a Talk direction may run (Gemini Live, Soniox, on-device) are not compared. Live Translation's terra
directions: `src/shared/terra.ts` `terraPair` (en↔km, ht, sw, es, pt, fr; ht is not in this eval).

**The owner's rule**, applied to these scores: Gemma if it scores at least sol; below sol, Gemma only when within 5
points **and** at least 80; otherwise sol. The same test for terra and Flash against sol. For one pick across all
four: the cheapest translator (Gemma < Flash < terra < sol, by the measured $/h) that scores at least the direction's
best, or within 5 points of it and at least 80. At Private the same over Gemma, terra and sol (Private never uses
Gemini).

**Read with the noise in mind.** With 25 sentences a direction, a paired 95% interval is typically ±4-8 points, wider
than the rule's 5-point margin. A change whose Gemma − sol interval includes 0 is not evidence by itself; the changes
marked "outside" are.

### Gemma or sol: what the rule would change

**53 of 140 directions change** (34 from Gemma to sol, 19 from sol to Gemma):

- **Gemma → sol, outside noise (30): out of English** into am, az, be, ca, el, et, gl, ha, hr, hu, hy, is, it, ka,
  kk, kn, lt, lv, mk, ml, mn, sd, sk, sl, sr, ur, uz, zu; **into English** from fil and vi. These are the actionable
  ones: Gemma is 6-45 points behind sol and most fail the 80 floor or the 5-point margin by far.
- **Gemma → sol, within noise (4):** en→fi, en→ro, en→ta (each 6-8 points behind), fa→en (6 behind).
- **sol → Gemma (19), all within noise but one:** into English from cs, de, el, et, it, ja, ko, pl, pt-BR, ro, ru,
  sv, tr, uk; out of English into ar, fa, fr, ja, uk. Only pt-BR→en is outside noise, and it goes the other way (Gemma
  4 points *behind*, inside the 5-point margin and above 80, so the rule passes it anyway). en→fr matches the owner's
  existing decision (Gemma, 94 vs 94).
- Unchanged: Khmer and Lao stay sol both ways; km→en and lo→en fail the 80 floor for every translator.

Only the directions where the rule's pick changes. Today: lithos-server `ruleGemmaTranslates` on hybrid-gemma/mai-gemma (as it runs, `gemmaTranslates`, differs only for en→fr: Gemma by the owner's decision). Gemma − sol: paired mean difference in points, 95% bootstrap interval; "noise": whether that interval includes 0.

| direction | today (rule) | today (as it runs) | rule on these scores | Gemma | sol | Gemma − sol [95% CI] | difference vs noise |
|---|---|---|---|---|---|---|---|
| en→ar | sol | sol | **gemma** | 93.0 | 97.0 | -4.0 [-10.0, 2.0] | within |
| en→fr | sol | gemma | **gemma** | 94.0 | 94.0 | +0.0 [-6.0, 6.0] | within |
| en→ja | sol | sol | **gemma** | 98.0 | 98.0 | +0.0 [-4.0, 4.0] | within |
| en→fa | sol | sol | **gemma** | 92.0 | 97.0 | -5.0 [-11.0, 0.0] | within |
| en→uk | sol | sol | **gemma** | 93.0 | 97.0 | -4.0 [-10.0, 2.0] | within |
| cs→en | sol | sol | **gemma** | 90.0 | 92.0 | -2.0 [-13.0, 7.0] | within |
| et→en | sol | sol | **gemma** | 89.0 | 94.0 | -5.0 [-12.0, 1.0] | within |
| de→en | sol | sol | **gemma** | 92.0 | 94.0 | -2.0 [-7.0, 2.0] | within |
| el→en | sol | sol | **gemma** | 89.0 | 94.0 | -5.0 [-14.0, 2.0] | within |
| it→en | sol | sol | **gemma** | 99.0 | 97.0 | +2.0 [-2.0, 7.0] | within |
| ja→en | sol | sol | **gemma** | 93.0 | 94.0 | -1.0 [-6.0, 4.0] | within |
| ko→en | sol | sol | **gemma** | 90.0 | 90.0 | +0.0 [-4.0, 4.0] | within |
| pl→en | sol | sol | **gemma** | 90.0 | 95.0 | -5.0 [-15.0, 3.0] | within |
| pt-BR→en | sol | sol | **gemma** | 94.0 | 98.0 | -4.0 [-8.0, -1.0] | outside |
| ro→en | sol | sol | **gemma** | 85.0 | 90.0 | -5.0 [-12.0, 2.0] | within |
| ru→en | sol | sol | **gemma** | 95.0 | 97.0 | -2.0 [-7.0, 3.0] | within |
| sv→en | sol | sol | **gemma** | 86.0 | 86.0 | +0.0 [-7.0, 6.0] | within |
| tr→en | sol | sol | **gemma** | 91.0 | 92.0 | -1.0 [-6.0, 5.0] | within |
| uk→en | sol | sol | **gemma** | 92.0 | 97.0 | -5.0 [-14.0, 2.0] | within |
| en→am | gemma | gemma | **sol** | 86.0 | 94.0 | -8.0 [-15.0, -1.0] | outside |
| en→hy | gemma | gemma | **sol** | 81.0 | 96.0 | -15.0 [-24.0, -6.0] | outside |
| en→az | gemma | gemma | **sol** | 85.0 | 98.0 | -13.0 [-20.0, -6.0] | outside |
| en→be | gemma | gemma | **sol** | 78.0 | 99.0 | -21.0 [-30.0, -13.0] | outside |
| en→ca | gemma | gemma | **sol** | 89.0 | 100.0 | -11.0 [-17.0, -6.0] | outside |
| en→hr | gemma | gemma | **sol** | 85.0 | 98.0 | -13.0 [-19.0, -8.0] | outside |
| en→et | gemma | gemma | **sol** | 58.0 | 100.0 | -42.0 [-53.0, -31.0] | outside |
| en→fi | gemma | gemma | **sol** | 90.0 | 98.0 | -8.0 [-17.0, 0.0] | within |
| en→gl | gemma | gemma | **sol** | 89.0 | 99.0 | -10.0 [-17.0, -4.0] | outside |
| en→ka | gemma | gemma | **sol** | 67.0 | 96.0 | -29.0 [-41.0, -16.0] | outside |
| en→el | gemma | gemma | **sol** | 79.0 | 99.0 | -20.0 [-29.0, -12.0] | outside |
| en→ha | gemma | gemma | **sol** | 80.0 | 96.0 | -16.0 [-22.0, -9.0] | outside |
| en→hu | gemma | gemma | **sol** | 71.0 | 97.0 | -26.0 [-39.0, -14.0] | outside |
| en→is | gemma | gemma | **sol** | 53.0 | 98.0 | -45.0 [-55.0, -35.0] | outside |
| en→it | gemma | gemma | **sol** | 90.0 | 99.0 | -9.0 [-15.0, -4.0] | outside |
| en→kn | gemma | gemma | **sol** | 88.0 | 99.0 | -11.0 [-18.0, -5.0] | outside |
| en→kk | gemma | gemma | **sol** | 89.0 | 97.0 | -8.0 [-14.0, -2.0] | outside |
| en→lv | gemma | gemma | **sol** | 58.0 | 99.0 | -41.0 [-50.0, -32.0] | outside |
| en→lt | gemma | gemma | **sol** | 72.0 | 99.0 | -27.0 [-39.0, -16.0] | outside |
| en→mk | gemma | gemma | **sol** | 86.0 | 99.0 | -13.0 [-21.0, -5.0] | outside |
| en→ml | gemma | gemma | **sol** | 92.0 | 98.0 | -6.0 [-10.0, -2.0] | outside |
| en→mn | gemma | gemma | **sol** | 72.0 | 96.0 | -24.0 [-34.0, -15.0] | outside |
| en→ro | gemma | gemma | **sol** | 93.0 | 99.0 | -6.0 [-12.0, 0.0] | within |
| en→sr | gemma | gemma | **sol** | 87.0 | 98.0 | -11.0 [-18.0, -4.0] | outside |
| en→sd | gemma | gemma | **sol** | 77.0 | 96.0 | -19.0 [-28.0, -10.0] | outside |
| en→sk | gemma | gemma | **sol** | 77.0 | 98.0 | -21.0 [-29.0, -13.0] | outside |
| en→sl | gemma | gemma | **sol** | 76.0 | 99.0 | -23.0 [-31.0, -16.0] | outside |
| en→ta | gemma | gemma | **sol** | 92.0 | 98.0 | -6.0 [-13.0, 0.0] | within |
| en→ur | gemma | gemma | **sol** | 93.0 | 100.0 | -7.0 [-12.0, -2.0] | outside |
| en→uz | gemma | gemma | **sol** | 84.0 | 97.0 | -13.0 [-21.0, -6.0] | outside |
| en→zu | gemma | gemma | **sol** | 55.0 | 95.0 | -40.0 [-48.0, -33.0] | outside |
| fil→en | gemma | gemma | **sol** | 82.0 | 93.0 | -11.0 [-19.0, -5.0] | outside |
| fa→en | gemma | gemma | **sol** | 84.0 | 90.0 | -6.0 [-13.0, 1.0] | within |
| vi→en | gemma | gemma | **sol** | 75.0 | 88.0 | -13.0 [-22.0, -5.0] | outside |

### Live Translation's terra directions

terra passes the rule against sol in 9 of its 10 measured directions. The exception is **km→en** (terra 75 vs sol
77: within 5 points but under 80; sol, Flash and Gemma are all under 80 there too, so the rule's floor, not terra, is
what fails). Everywhere terra leads or trails sol by at most 3 points, all within noise; en→es (+1) and es→en (0) are
level. Outside Live Translation's list, terra fails the rule in 10 more directions (az, da, ha, he, id, mn, sd, te,
lo into English; en→it), mostly into English from weaker transcripts.

### Flash against sol, and the pick across all four

- Flash fails the rule against sol in 5 directions: km→en, lo→en, ka→en (85 vs 91), en→az (92 vs 98) and en→zu
  (88 vs 95). It passes everywhere else.
- **Standard, cheapest that passes:** Flash in 94 directions, Gemma in 40, terra in 4 (az en→x, en→zu, jv→en, ka→en),
  sol in 2 (km→en and lo→en, where nothing reaches 80 and sol scores best). Gemma qualifies mostly out of English
  into the well-resourced languages (af, bn, de, es, fil, fr, gu, he, hi, id, ja, jv, ko, mr, ms, my, nb, nl, pl,
  pt-BR, ru, sv, th, tr, uk, vi, yue) and into English from de, es, et, fr, it, ja, ko, pl, pt-BR, ru, sv, tr, uk.
- **Flash's latency is not in the rule.** Its first word comes about 1.5 s later than sol's whole answer at the median
  and 11% of its answers passed Gemini's 6 s production timeout. Where Flash wins on cost, the rule's pick should be
  read as "Flash if its latency is acceptable for the direction", else terra (the next cheapest that passes almost
  everywhere).
- **Private (no Gemini):** terra in 84 directions, Gemma in 45, sol in 11 (az, da, ha, he, id, km, lo, mn, sd, te into
  English; en→it).

### terra against sol in its directions

| direction | terra | sol | terra − sol [95% CI] | rule (terra vs sol) |
|---|---|---|---|---|
| fr→en | 93.0 | 95.0 | -2.0 [-5.0, 0.0] | terra |
| en→fr | 97.0 | 94.0 | +3.0 [-1.0, 8.0] | terra |
| km→en | 75.0 | 77.0 | -2.0 [-5.0, 0.0] | **sol** |
| en→km | 96.0 | 96.0 | +0.0 [-4.0, 4.0] | terra |
| pt-BR→en | 96.0 | 98.0 | -2.0 [-6.0, 2.0] | terra |
| en→pt-BR | 96.0 | 99.0 | -3.0 [-6.0, 0.0] | terra |
| es→en | 95.0 | 95.0 | +0.0 [0.0, 0.0] | terra |
| en→es | 100.0 | 99.0 | +1.0 [0.0, 3.0] | terra |
| sw→en | 85.0 | 81.0 | +4.0 [-3.0, 11.0] | terra |
| en→sw | 94.0 | 92.0 | +2.0 [-2.0, 6.0] | terra |

### Where terra or Flash fails the rule against sol

| direction | candidate | candidate | sol | candidate − sol [95% CI] |
|---|---|---|---|---|
| az→en | terra | 80.0 | 87.0 | -7.0 [-16.0, 1.0] |
| en→az | Flash | 92.0 | 98.0 | -6.0 [-11.0, -1.0] |
| da→en | terra | 78.0 | 83.0 | -5.0 [-13.0, 0.0] |
| ka→en | Flash | 85.0 | 91.0 | -6.0 [-14.0, 1.0] |
| ha→en | terra | 78.0 | 81.0 | -3.0 [-11.0, 5.0] |
| he→en | terra | 77.0 | 80.0 | -3.0 [-8.0, 0.0] |
| id→en | terra | 90.0 | 97.0 | -7.0 [-12.0, -2.0] |
| en→it | terra | 93.0 | 99.0 | -6.0 [-16.0, 1.0] |
| km→en | terra | 75.0 | 77.0 | -2.0 [-5.0, 0.0] |
| km→en | Flash | 74.0 | 77.0 | -3.0 [-9.0, 1.0] |
| lo→en | terra | 71.0 | 73.0 | -2.0 [-5.0, 0.0] |
| lo→en | Flash | 69.0 | 73.0 | -4.0 [-10.0, 1.0] |
| mn→en | terra | 69.0 | 74.0 | -5.0 [-11.0, 0.0] |
| sd→en | terra | 75.0 | 79.0 | -4.0 [-12.0, 2.0] |
| te→en | terra | 80.0 | 87.0 | -7.0 [-15.0, 1.0] |
| en→zu | Flash | 88.0 | 95.0 | -7.0 [-15.0, 0.0] |

## Cost

| item | $ |
|---|---|
| Gemma 4 (Bedrock, list price) | 0.19 |
| gpt-6-sol (Foundry, list price) | 4.62 |
| gpt-6.1-terra (OpenRouter's reported cost) | 2.26 |
| Gemini 3.8 Flash (list price) | 1.48 |
| judge (gemini-flash-latest, list price) | 2.17 |
| set-aside first run in one process, and a 2-sentence smoke test | 0.16 |
| **total** | **about 10.90** |

## Files

- `code/prep.py`: the item set (ids, recogniser per language) from the hearing eval.
- `code/prompts.ts`: every request body from the production builders (bundled with esbuild from lithos-server and
  live-translation, read only); `code/run.ts`: the calls; `code/routing.ts`: today's routing from the production code.
- `code/grade.py`: the blind judge; `code/analyze.py`: scores, chrF, bootstrap intervals, the rule; `code/tables.py`:
  the tables in `results.md` and here.
- `items.json` (ids and recognisers), `judge-key.json` (letters per item), `routing-today.json`, `results.json`,
  `results.md`. No FLEURS text.
