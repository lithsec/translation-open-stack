# Which recogniser hears English best for Talk, and what it does to out-of-English translation (2026-12)

Owner-approved, 2026-12-02. [#115](../2026-12-talk-translators-english-heard/README.md) found that when Talk translates out
of English, what Azure fast transcription (en-US) hears from the speaker, not the translator, causes most of the major
errors: 0.5% on the clean FLEURS English text against 6.6% on Azure's transcript (answer-key contradictions dropped). This
eval puts two other recognisers on the same 449 FLEURS English recordings, and translates and grades the one that hears
better than Azure.

**Headline.** MAI-Transcribe-2-Streaming hears English better than Azure fast transcription: WER **3.80% against 4.99%**
(−1.19 points, 95% CI −1.64 to −0.75), CER 1.72% against 2.37%. Soniox stt-rt-v6 hears it worse: WER 5.77% with Talk's
own start message and 5.79% with a language hint of `en` (+0.78 and +0.80 points, CIs above 0). So only MAI was
translated and graded. With answer-key contradictions dropped, across 70 directions and 6,686 sentences, Talk's
translators given MAI's English make **5.20% major errors against 6.92% given Azure's** (−1.72 points, 95% CI −2.24 to
−1.20). Adequacy is 93.6 against 92.0 (+1.61, 95% CI +1.32 to +1.93). The clean text, graded in the same requests,
makes 0.49%. MAI closes about a quarter of the gap between Azure-heard and clean English.

Tiers by major-error rate (excellent ≤2%, great ≤5%, good ≤10%, fair ≤20%, basic above), drops removed:

| English given to the translator | excellent | great | good | fair | basic |
|---|---:|---:|---:|---:|---:|
| clean FLEURS text | 64 | 6 | 0 | 0 | 0 |
| Azure fast transcription | 0 | 15 | 44 | 11 | 0 |
| MAI-Transcribe-2-Streaming | 2 | 31 | 35 | 2 | 0 |

With MAI's English, 30 directions go up a tier against Azure and 2 go down (is, ml). The major-error rate is lower with
95% confidence in 5 directions (bn-IN, id, ms, ne, sr) and higher in none. Adequacy is higher in 13 directions and lower
in none. Most single directions can't show a difference at about 95 sentences each, so the pooled figure is the one to
use. Full tables: [results.md](results.md).

## Hearing

The 449 distinct English sentences behind #113's en→x items were heard from #115's audio: the first FLEURS en_us
recording of each id. Each sentence is one request or stream, as Talk sends a turn, three at a time or fewer.
Scoring follows #115's `score_en.py` exactly (`code/score_hear.py`; `code/cer.py` is #107's file, copied
verbatim). On Azure's transcripts it reproduces #115's CER 2.37% and WER 4.99%. Per sentence, per language and timing:
[hearing-en.json](hearing-en.json) (scores only).

| recogniser | CER | WER | heard exactly | WER − Azure (95% CI) | sentences with fewer / more word errors than Azure |
|---|---:|---:|---:|---|---|
| Azure fast transcription, en-US (#115's run) | 2.37% | 4.99% | 204 | | |
| MAI-Transcribe-2-Streaming, en-US | 1.72% | 3.80% | 249 | −1.19 (−1.64 to −0.75) | 126 / 37 |
| Soniox stt-rt-v6, Talk's start message (no hint) | 2.72% | 5.77% | 191 | +0.78 (+0.30 to +1.23) | 75 / 119 |
| Soniox stt-rt-v6, `language_hints: ["en"]` | 2.70% | 5.79% | 190 | +0.80 (+0.33 to +1.30) | 74 / 117 |

No recogniser returned an error or an empty transcript.

- **MAI** (`code/hear_stream.py`, `SYSTEM=mai`) used Speech SDK 1.52.0 with `model = "mai-transcribe-2-streaming"`,
  pinned to en-US, the call #107's `hear_mai.py` makes. The audio went at real time in 100 ms chunks, then the
  stream was closed and the finals joined. The resource is **Lithos-Speech-eus2** (East US 2, lithos-winaudio-rg).
  Lithos-Speech (East US) answers "the requested speech model is not enabled", and lithos-server's `invoice.ts` bills
  production MAI to Lithos-Speech-eus2.
- **Soniox** (`SYSTEM=soniox`) used `stt-rt-v6` (lithos-server `src/soniox-s2s.json` `sttModel`) with the start
  message Talk's app sends (lithos-translate-app main, `SonioxStreamHub.swift`). That message turns on language
  identification, speaker labels and endpoint detection (1500 ms), and sends no language hint. It carries no
  translation, because this is the English speaker's own transcript. The audio went at real time, then 1 s of silence
  and the end of audio, as `eval/2026-11-talk-soniox/soniox_s2s.py` does. The owner asked for a hint of `en`, so
  `SYSTEM=sonioxhint` adds `language_hints: ["en"]`. Production sends no hint, so both arms were run. They hear the
  same: language ID labelled every token English in both (17,621 and 17,614 tokens).
- **Why Soniox scores worse.** Of the edit spans between transcript and reference (local check, not committed),
  numbers account for 80 of Soniox's 429 against 43 of Azure's 372 and 31 of MAI's 285. Most are spelled-out
  numbers written as digits ("two" as "2", "one" as "1"). That is a formatting difference a translator would not
  mind. Without the number spans Soniox still has more edits than Azure (349 against 329), so it does not hear
  English better. Its translations were not graded, as the brief only grades recognisers with lower WER. Note this
  for Talk's Soniox switch (`TALK_AUTO_SONIOX`), where Soniox hears English in es, fr, vi, ar, fa, uk and hi
  conversations: on this read English it hears worse than Azure.

### Latency and cost

| recogniser | what is timed | median | p90 | $ per audio hour | this run (4,573 s) |
|---|---|---:|---:|---:|---:|
| Azure fast transcription | whole recording uploaded, request to text (#115) | 0.46 s | 0.72 s | $0.36 | $0.46 |
| MAI streaming | last final text after the last audio chunk | −0.30 s | 0.22 s | $0.54 | $0.69 |
| | end of stream after the stream is closed | 0.16 s | 0.27 s | | |
| Soniox (either arm) | last final text after the last audio chunk | −0.64 s | 0.30 s | $0.12 | $0.15 each |
| | end of stream (after 1 s of silence and the end of audio) | 1.55 s | 1.64 s | | |

A negative time means the recogniser finalised the text before the recording's trailing silence ended. The streaming
times measure only the wait after the speaker stops. Azure's time also includes uploading the whole turn after the
speaker stops, which is how Talk's `/v1/hear` uses it. All three are under a second at the median.

Prices come from lithos-server `src/prices.ts` (main 766c1d1): MAI-Transcribe-2 $0.54/hour and Soniox real-time
$0.12/hour of stream time. Azure fast transcription is $0.36/hour, the retail price #107 used. Moving English speakers
from Azure fast transcription to MAI would add $0.18 per hour of English speech.

## Translations and grading

- MAI's transcripts went through #115's pipeline unchanged. `code/prep_rec.py` builds the items, #115's bundled
  `prompts_heard.ts` builds production's request bodies, and #113's `run.ts` makes the calls under #115's OpenRouter
  balance guard (floor $8). The pipeline was checked first by rebuilding #115's 6,929 request bodies from Azure's
  transcripts: all 6,929 were byte-identical. Each direction used the translator Talk answers with first today
  (`routing-now.json`, #115's copy: terra in 38 directions, Gemma 4 in 31, gpt-6.2-sol for km). That came to 6,929
  translations and about $2.73. One terra call timed out and succeeded on retry.
- Judging used `code/grade_multi.py`, which is #115's `grade_heard.py` with more candidates; the rubric was checked
  identical. Settings: `gemini-flash-latest` (answered as `gemini-3.8-flash`), temperature 0, thinking low, five items
  per request, three requests at a time. Per item the judge saw the FLEURS English as SOURCE, the FLEURS target text as
  REFERENCE, and **three candidates under letters shuffled per item**. The candidates were the same translator on the
  clean text (#113's calls), on Azure's transcript (#115's calls) and on MAI's transcript (this eval's calls). The
  1,387 requests had no failures and cost about $3.64.
- **Check.** On the 3,892 sentences where MAI and Azure heard the same words, their translations grade alike: 3.73%
  against 3.75% major, adequacy 95.2 against 95.4. On the 2,794 where they heard differently, MAI's translations make
  7.27% major errors against Azure's 11.35%. The gain comes from what was heard.
- Azure's figures here (6.92% major with drops removed) differ slightly from #115's (6.61%). These are the same
  translations, but the judge saw three candidates instead of two. Compare within one eval: the paired difference is
  what this eval measures.
- By translator (not controlled, since each covers different languages), MAI's mean change in major-error rate is
  −2.11 points for the 31 Gemma directions and −1.29 for the 38 terra directions.

### All sentences (secondary)

With answer-key contradictions kept (6,929 sentences), the major-error rate is 5.43% given MAI against 7.16% given
Azure (−1.73 points, 95% CI −2.24 to −1.24), and the clean text makes 0.68%. Tiers: MAI 6 / 32 / 31 / 1 / 0, Azure
2 / 19 / 39 / 10 / 0. Details: [results-all.json](results-all.json) and [results.md](results.md).

## For the languages page

[languages-heard-mai.json](languages-heard-mai.json) has the same shape as #115's `languages-heard-dropped.json`, with
answer-key contradictions dropped. It maps each language to `heard_major_rate`, `heard_tier`, `heard_adequacy`,
`clean_major_rate`, `clean_tier` and `n`, where heard means English heard by MAI. `languages-heard-mai-all.json` keeps
every sentence. `languages-heard-azure.json` and `languages-heard-azure-all.json` are Azure's numbers from this
three-way round, for a like-for-like page. They are for lithos-server's `scripts/gen-languages-page.py` to read later.
lithos-server and the app are not changed.

## Recommendation (not applied)

Hear English speakers in Talk with **MAI-Transcribe-2-Streaming (en-US)** instead of Azure fast transcription. It makes
fewer recognition errors (WER −1.19 points). It cuts out-of-English major errors by about 1.7 points pooled (6.9% → 5.2%)
without making any direction significantly worse. It streams, so the text is final about as soon as the speaker stops,
and it costs $0.18/hour more. MAI runs on Azure AI Speech, which Private already uses (lithos-server `privacy.ts`). Do
not move English hearing to Soniox: on this English it hears worse than Azure with or without a hint, partly but not
only because it writes numbers as digits. Talk's Soniox switch, which gives English to Soniox in seven directions'
conversations, deserves a look in that light.

Before changing production, check on other English recordings: varied speakers, accents and conversation. FLEURS is read speech from one recording per
sentence, graded by one judge, and conversational speech and accents may rank the recognisers differently. MAI still
leaves translation about 4.7 points of major errors above clean text, so recognition remains the larger part of the
out-of-English error.

## Reproduce

Data stays off-repo in `~/dev/eval-data/english-recognisers-2026-12`: transcripts, items, requests, translations and
judgments. This directory holds ids and scores only. The other paths are #115's data directory (`DATA_115`), #113's
(`DATA_113`) and #115's bundled `work/` (`prompts.cjs`, `run.cjs`, `or_guard.py`, `lane.sh`).

```
AZURE_SPEECH_KEY=... AZURE_SPEECH_REGION=eastus2 SYSTEM=mai python -I code/hear_stream.py DATA_115/audio_en WORK/heard_mai.json
SONIOX_API_KEY=... CONC=2 SYSTEM=sonioxhint python -I code/hear_stream.py DATA_115/audio_en WORK/heard_sonioxhint.json
SONIOX_API_KEY=... CONC=2 SYSTEM=soniox python -I code/hear_stream.py DATA_115/audio_en WORK/heard_soniox.json
python3 -I code/score_hear.py DATA_115/audio_en/set.json ../2026-12-talk-translators-100/items.json hearing-en.json \
  azure=DATA_115/heard_en.json mai=WORK/heard_mai.json soniox=WORK/heard_soniox.json sonioxhint=WORK/heard_sonioxhint.json
python3 -I code/prep_rec.py DATA_113/items.json WORK/heard_mai.json DATA_115 WORK/mai
# in WORK/mai, with work -> DATA_115/work: node work/prompts.cjs items.json . ; then or_guard.py terra / sol62, lane.sh gemma
GEMINI_KEY=... ROUTING=routing-now.json LANGS=../2026-12-hearing-all-languages/code/languages.json CANDS=clean,azure,mai \
  python3 -I code/grade_multi.py DATA_113 DATA_115 WORK
CANDS=clean,azure,mai python3 -I code/analyze_multi.py WORK . answer-key-dropped.json ""
CANDS=clean,azure,mai python3 -I code/analyze_multi.py WORK . "" -all
python3 -I code/tables_multi.py .
```

`answer-key-dropped.json` is `eval/2026-12-answer-key-check/dropped.json` at 174be47 (PR #114), identical to #115's
copy. `routing-now.json` is #115's. Both #115 and #107 are open PRs, so their files referenced here (`languages.json`,
`prompts_heard.ts`, `grade_heard.py`) live on those branches until they merge.

## Cost

About $7.40 in total:

| item | cost |
|---|---:|
| MAI hearing | $0.69 |
| Soniox hearing (two arms) | $0.30 |
| translations (OpenRouter and Bedrock) | $2.73 |
| judge (Gemini eval key) | $3.64 |
