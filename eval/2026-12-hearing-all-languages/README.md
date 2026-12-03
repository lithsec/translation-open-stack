# Hearing every language: characters wrong per recogniser (2026-12)

**Question.** Khmer turned out to be heard much worse than most languages. Are there others like it? Every language
Lithos Talk offers was heard by the recogniser that hears it today (Pair, Automatic, Standard: the server's route plan,
`routes/plan.ts`), on public read speech. Any language over 10% of characters wrong got a second pass with every other
recogniser that could hear it.

**Answer.** 63 of the 67 measured languages are under 10% of characters wrong; 42 are under 5%. Four are over 10%
(corrected 2026-12-03: Khmer was counted a fifth before zero-width characters were left out of the CER; see
[Correction](#correction-2026-12-03-zero-width-and-other-format-characters)):

| Language | Today | Best measured | Notes |
|---|---:|---|---|
| Nepali | 27.8% (Azure, one utterance at a time) | Gemini Transcribe 4.8%, Omnilingual 7B 5.9%, Scribe v2 7.9%, Transcribe 9.2% | Azure's file API drops vowel signs (ा ि ी ो) in every sentence; Azure's live stream doesn't (11.1%) |
| Burmese | 12.3% (Azure) | Omnilingual 7B 6.5% | Azure's live stream 10.0%, Transcribe 11.0% |
| Lao | 11.8% (Omnilingual 7B) | Gemini Transcribe 10.4%, Scribe v2 10.8% | within about a point of each other: no clear better choice |
| Hebrew | 11.6% (Azure) | 9.3% (Omnilingual 7B, Scribe v2, Gemini Transcribe) | about 2 points; most of Azure's gap is one garbled sentence |

Three more languages have no Azure language at all, so the routes that can't use Google (Private, and under-18
accounts) can't hear them today; at Standard an adult gets Gemini Live, not measured here. Omnilingual 7B hears them:
Belarusian 2.0%, Hausa 6.3%, Sindhi 10.4% (Gemini Transcribe 8.4%).

Amazon Transcribe, which Private may use while the AWS account's AI opt-out is verified (as Azure and MAI serve Private
today; Gemini never does, and Scribe at Private hasn't been decided), streams
Nepali (9.2%), Burmese (11.0%), Hebrew (9.4%), Tamil (7.7%), Belarusian (2.9%) and Khmer (10.8%), but not Lao,
Hausa or Sindhi (its streaming language list has none of them; Hausa is batch only). Where it streams it is never the
best of the recognisers measured, but it beats Azure in Nepali and Hebrew.

MAI, where the plan uses it, hears better than Azure in every one of its 14 languages (Swahili 3.7% against 11.4%).

Google Chirp 3, one sentence per request, hears Lao (8.4%), Hebrew (8.7%), Mongolian (5.9%) and Khmer (7.5%; Gemini
Transcribe 7.6%, Omnilingual 7B 8.6%) better than anything else measured, and is worse for Cantonese (11.2% against Azure's 8.1%) and
Burmese (41.3%, from one sentence it looped on; 8.4% without it). It has no Sindhi. Both privacy levels (owner, 2026-12-01: GA, Speech-to-Text's
terms, nothing stored), and turn by turn only ([below](#chirp-3-one-sentence-per-request)). Cut into pieces by the app's gate its errors roughly double
([below](#chirp-3-in-pieces-cut-by-the-apps-gate)).

## Correction (2026-12-03): zero-width and other format characters

- **The bug:** `code/cer.py` removed spaces and punctuation but not Unicode format characters (category Cf). FLEURS'
  Khmer references carry zero-width spaces (U+200B) between words: 737 in the 100 sentences. Chirp 3, Gemini and
  Scribe write some, the others none, so each missing one counted as a character wrong. Persian, Kannada, Malayalam
  and Telugu references (and a handful in Nepali, Tamil, Marathi and Gujarati) carry zero-width non-joiners or joiners
  (U+200C/U+200D); in Persian the non-joiner is a spelling mark (the half-space), which MAI writes too. Dropping it
  scores it like the space it stands for, which CER already leaves out. Found while scoring other read speech in Khmer and Lao.
- **The fix:** `code/cer.py` now drops every Cf character from both the reference and the transcript. Rescored from
  the saved transcripts only (no recogniser was called again): `code/score.py` rebuilt `results.json`,
  `code/recount.py` rewrote the edit counts in `runs/`, `code/pieces_score.py` rebuilt `pieces/results.json`, and
  `code/table.py` the tables. The references were re-read from FLEURS' `test.tsv` where the local copy was gone, and
  every sentence's old reference length and edit count were reproduced exactly with the old normalisation before
  rescoring. The old `results.json` was reproduced exactly too.
- **Before → after**, every recogniser that moved (production hearer in bold):

| Language | Recogniser | before | after |
|---|---|---:|---:|
| Khmer | **Omnilingual 7B** | 13.2 | 8.6 |
| Khmer | Chirp 3 | 13.2 | 7.5 |
| Khmer | Gemini Transcribe | 15.3 | 7.6 |
| Khmer | Scribe v2 | 14.6 | 10.1 |
| Khmer | Transcribe | 15.3 | 10.8 |
| Khmer | Omnilingual 7B, live service | 17.0 | 12.6 |
| Khmer | Omnilingual 300M | 17.2 | 12.8 |
| Khmer | Azure | 30.4 | 26.7 |
| Khmer, pieces at 0.6 s / 0.4 s / 0.3 s / 0.6 s level 0.12 | Chirp 3 | 23.1 / 43.2 / 52.7 / 18.4 | 17.5 / 39.5 / 49.8 / 12.3 |
| Khmer, same sentences whole | Chirp 3 | 13.5 | 7.7 |
| Khmer, whole clips streamed | Transcribe | 16.0 | 11.5 |
| Persian | **MAI** | 4.0 | 3.2 |
| Persian | Azure | 7.5 | 6.0 |
| Telugu | **Azure** | 5.2 | 4.9 |
| Kannada | **Azure** | 3.4 | 3.1 |
| Malayalam | **Azure** | 3.7 | 3.4 |
| Marathi | **Azure** | 4.9 | 4.8 |
| Nepali | **Azure** | 27.9 | 27.8 |
| Nepali | Transcribe | 9.3 | 9.2 |

  A few single sentences moved in Gujarati, Tamil and Nepali without changing their rates at one decimal. Lao's FLEURS
  references have no format characters: Lao is unchanged.
- **What moves in the conclusions:**
  - **Khmer is no longer over 10%** on its recogniser (8.6%). Four languages are over 10%, not five; 63 of 67 are
    under 10% and 42 under 5% (Telugu crossed).
  - **Chirp 3 is the best Khmer recogniser measured** (7.5%), level with Gemini Transcribe (7.6%) and a point ahead of
    Omnilingual 7B (8.6%); it was a tie with Omnilingual 7B at 13.2%. This supports Talk's Chirp-3-first Khmer hearing.
  - Khmer for Pair: Transcribe streaming whole clips (11.5%) still beats Chirp 3 in pieces (17.5%; 12.3% at the
    louder level), so that conclusion holds. Pieces still roughly double the errors of whole sentences (7.7 → 17.5).
  - Omnilingual through the live service still trails Scribe v2 and Transcribe for Khmer (12.6% against 10.1% and
    10.8%).
- **Not rescored:** the languages FLEURS doesn't have (`runs_extra/`, `runs_extra_live/`) keep edit counts only, not
  transcripts. Their references, where checked (Sinhala's full OpenSLR line list; the 20-sentence subsets kept for
  Haitian Creole, Akan, Basque, Kinyarwanda, Sundanese and European Portuguese), have no format characters, so they
  could only move if a recogniser wrote one.

## Method

- **Sentences:** the first 100 recordings of distinct sentences in each language's FLEURS test tarball (CC BY 4.0;
  Icelandic has 45), `code/fetch.py`. About 20 minutes of audio per language, 24.3 hours in all. Read speech: real
  conversation is harder for every recogniser.
- **Scoring:** characters wrong against the FLEURS transcript, after NFC, lower case, and removing spaces,
  punctuation and symbols (`code/cer.py`), so languages written without spaces score like the rest. Each language is
  scored on the sentences every recogniser of it answered: Omnilingual refuses audio over 40 s, which dropped 5 Hausa,
  2 Tamil and 1 Lao recording (production cuts an utterance at 10-15 s, so never meets one). With those two long
  recordings back in, Azure's Tamil reads 11.1% (one of them it repeated words in); without them, 6.4%.
- **One sentence per request**, the language given (a phone's own direction knows it), three requests at a time.
- **Recognisers:**
  - Azure: fast transcription, the per-utterance API (`code/hear_azure.py`).
  - Azure live and MAI-Transcribe-2-Streaming: Speech SDK 1.52.0, each sentence one recognition, audio pushed as fast
    as the SDK takes it, not at real time (`code/hear_mai.py`; `SYSTEM=azurert` for Azure's standard model).
  - Omnilingual 7B (bf16) and 300M: a Cloud Run job on one NVIDIA L4, the omni-stt 7B image, `batch_size` 1, no
    language ID (`code/omni_job.py`).
  - Scribe v2 through OpenRouter (zero retention, ElevenLabs only, as Talk sends it) and Gemini 3.5 Transcribe
    (Standard only) (`code/hear_cloud.py`).
  - Google Chirp 3, one sync request per sentence, `us` (`code/hear_chirp.py`; see the Chirp 3 section).
  - Amazon Transcribe streaming, us-east-2, each sentence one stream sent in 200 ms chunks as fast as the socket
    takes them, as Talk sends a turn (`code/hear_transcribe.py`).
- **Cost:** about $22. Azure 23 h at $0.36, MAI 5 h at $0.54, Azure live 1.4 h at $1, Scribe $0.77, Gemini about $1,
  Transcribe about $3, Chirp 3 about $2.10, Omnilingual about 2 GPU-hours.

Not covered: FLEURS has no recordings for Haitian Creole, Akan, Albanian, Basque, Kinyarwanda, Sundanese, Sinhala,
Traditional Chinese (Mandarin) or European Portuguese; seven of them were measured on other public sets
([below](#languages-fleurs-doesnt-have)), Albanian and Traditional Chinese weren't. Bengali (Bangladesh) and Norwegian use the Bengali (India) and
Bokmål recordings. Soniox, which hears some languages when both people's languages qualify, wasn't run again here.

`runs/` keeps, per recogniser, language and sentence, the characters in the normalised reference and hypothesis, the edits between them, and the seconds per request; not the transcripts. Rerunning the code writes the transcripts, and `code/score.py code/languages.json DATA RUNS results.json` then `code/table.py` rebuild `results.json` and the tables.

## The second pass

Characters wrong (%), best per language in bold.

| Language | Azure | Azure live | MAI | Transcribe | Omnilingual 7B | Omnilingual 7B, live service | Omnilingual 300M | Scribe v2 | Gemini Transcribe | Chirp 3 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Belarusian |  |  |  | 2.9 | **2.0** |  | 4.0 | 2.7 | 2.1 |  |
| Hausa |  |  |  |  | **6.3** |  | 8.2 | **6.3** | 6.6 |  |
| Sindhi |  |  |  |  | 10.4 |  | 10.6 | 10.2 | **8.4** |  |
| Nepali | 27.8 | 11.1 |  | 9.2 | 5.9 | 8.8 | 8.5 | 7.9 | **4.8** |  |
| Burmese | 12.3 | 10.0 |  | 11.0 | **6.5** | 8.9 | 10.4 | 9.6 | 9.3 | 41.3 |
| Lao | 19.0 |  |  |  | 11.8 | 14.4 | 17.4 | 10.8 | 10.4 | **8.4** |
| Hebrew | 11.6 | 11.3 |  | 9.4 | 9.3 |  | 13.2 | 9.3 | 9.3 | **8.7** |
| Khmer | 26.7 |  |  | 10.8 | 8.6 | 12.6 | 12.8 | 10.1 | 7.6 | **7.5** |
| Tamil | **6.4** | 9.7 |  | 7.7 | 7.5 |  | 9.7 | 8.7 | 6.5 |  |

## Chirp 3, one sentence per request

Google's Chirp 3 (Speech-to-Text v2, model `chirp_3`) heard each sentence as one sync `Recognize` request, the
language given, three at a time: a finished turn, as a turn-by-turn hearer sends it (`code/hear_chirp.py`). Setup: a
Google Cloud project with the Speech-to-Text API enabled, the `us` endpoint (`us-speech.googleapis.com`, the implicit
recognizer `_`), and a token from `gcloud auth print-access-token` in `GCP_TOKEN`; Speech data logging was left off.
Chirp 3's locales (the v2 supported-languages list): Khmer `km-KH`, Lao `lo-LA`, Burmese `my-MM`, Hebrew `iw-IL`,
Mongolian `mn-MN`, Cantonese `yue-Hant-HK`, in `us` and `eu`. It has no Sindhi (chirp and chirp_2 only), so Sindhi
wasn't run. Sync `Recognize` takes at most 60 s of audio: it refused the one long Lao recording Omnilingual also refused.

| Language | Chirp 3 | Best other measured | Chirp 3, all its sentences |
|---|---:|---|---:|
| Cantonese | 11.2 | Azure 8.1 | same set (n=100) |
| Burmese | 41.3 | Omnilingual 7B 6.5 | same set (n=100) |
| Lao | 8.4 | Gemini Transcribe 10.4 | same set (n=99) |
| Hebrew | 8.7 | Gemini Transcribe 9.3 | same set (n=100) |
| Mongolian | 5.9 | Azure 8.7 | same set (n=100) |
| Khmer | 7.5 | Gemini Transcribe 7.6 | same set (n=100) |

- Burmese's 41.3% is one sentence: Chirp 3 looped, repeating a phrase for hundreds of characters, which is 80% of its
  Burmese errors. Without that sentence it is 8.4%. A loop like that on a turn is a garbled turn, so it counts.
- Cantonese: Chirp 3 writes spoken Cantonese where the FLEURS transcripts use written Chinese, and swaps some words
  outright; Azure stays ahead.
- **Response time** (request sent to response received, whole sentences of about 12 s): median 1.6 s, 90th
  percentile 2.2 s across the 599 requests (Hebrew and Cantonese fastest, median 1.4 s; Khmer slowest, 1.8 s).
- **Both privacy levels.** First written as Standard only (a Google AI service). The owner allowed Private on
  2026-12-01: chirp_3 is GA at `us` for km-KH, lo-LA and mn-MN (Speech v2 Locations API), so Cloud Speech-to-Text's
  data terms apply (sync audio processed in memory, not stored, not used for training without data-logging opt-in).
  Never for under-18 accounts (the no-Google route).
- **Turn by turn only.** Streaming Chirp 3 sends its text in blocks about 5.5 s apart (the 2026-11 Lao and Khmer
  eval, `../2026-11-chirp3-lao-khmer`), so it fits hearing a finished turn, not live captions.
- Cost: 131 billed minutes (per second, rounded up per request) at $0.016, about $2.10.

## Omnilingual as a call hears it

The Omnilingual columns above hand the recogniser each sentence whole. A call goes through the omni-stt service
instead, which cuts speech itself (the 7B service's settings: a piece ends after 700 ms of quiet, at 15 s at the
latest, and needs 400 ms of speech). `code/live_job.py` ran that service's own code (the 7B image) on one L4 and
streamed each sentence to `/listen` at real speed, then flushed, four sentences at a time. The service doesn't serve
Nepali or Burmese today (its `OMNI_CODES`), so the job added them for the test.

| Language | Whole sentence | Live service | Wait after the speech ended (p50 / p90) | Best other |
|---|---:|---:|---|---|
| Nepali | 5.9% | 8.8% | 2.2 / 4.1 s | Gemini Transcribe 4.8%, Scribe v2 7.9%, Transcribe 9.2% |
| Burmese | 6.5% | 8.9% | 2.0 / 5.8 s | Gemini Transcribe 9.3%, Scribe v2 9.6%, Azure live 10.0% |
| Khmer | 8.6% | 12.6% | 2.6 / 5.5 s | Chirp 3 7.5%, Gemini Transcribe 7.6%, Scribe v2 10.1%, Transcribe 10.8% |
| Lao | 11.8% | 14.4% | 2.4 / 4.9 s | Gemini Transcribe 10.4%, Scribe v2 10.8% |

Through the service, Omnilingual lost 2.4 to 4.0 points. It stays ahead for Burmese, roughly ties Scribe v2 and
Transcribe for Nepali, and falls behind Transcribe and Scribe v2 for Khmer and Gemini and Scribe v2 for Lao. The
waits are with the GPU warm; a cold one adds tens of seconds.

## Chirp 3 in pieces, cut by the app's gate

Could Chirp 3 serve Pair's live calls for Khmer, Lao and Mongolian if the phone cut the speech at pauses and sent
each piece to sync `Recognize` (its own streaming answers only every ~5.5 s)? Pair today streams Khmer to Amazon
Transcribe, hears Lao turn by turn (the whole utterance after a pause) and streams Mongolian to Azure.

**Clips** (`code/pieces_clips.py`, layouts in `pieces/clips_*.json`): the same FLEURS sentences as above, in order,
in runs of 4-6 consecutive sentences (seeded), each trimmed of its recording's silence, joined by 0.6-1.5 s pauses of
faint room noise (RMS 0.002) after a 1 s lead; 19-21 clips and 97-99 sentences per language (Lao's one 159 s
recording dropped). Each sentence is brought to a phone microphone's speech level, 0.05 RMS (its 75th-percentile
100 ms chunk), because FLEURS levels vary widely (Lao's are near 0.014, below the gate's fixed 0.012 floor plus
margin); a logged call measured 0.05 on AirPods and 0.12 on the phone, so 0.12 was also run at the app's setting.

**The cutter** (`code/pieces_gate.py`) is the app's own gate (`RouteHearHub.gate()`), ported line for line: 100 ms
chunks; a chunk is speech above `max(0.012, noiseFloor * 2.5)`; the floor follows each chunk's RMS by 5% while the
gate is shut; 3 chunks of preroll; N quiet chunks end a piece (the app: 6, 0.6 s; also 4 and 3, 0.4 s and 0.3 s, the
nearest to 250 ms the 100 ms chunks allow); 15 s cuts a piece; under 0.3 s is dropped. `code/pieces_chirp.py` sends
each piece (preroll, speech and quiet tail, as the app does) as one request, three at a time, on an exactly simulated
clock: sent when the gate closes it, answered the measured request time later, delivered in order.

| Language | Setting | CER | Sentence end to its text, p50 / p90 (n) | Piece end to its answer, p50 / p90 | Request alone, p50 | Pieces per sentence | Pieces cut mid-sentence | Sentence time in no piece |
|---|---|---:|---|---|---:|---:|---:|---:|
| Khmer | 0.6 s (app) | 17.5% | 1.78 / 2.33 s (60) | 1.65 / 2.26 s | 1.05 s | 2.33 | 57% | 12.9% |
| Khmer | 0.4 s | 39.5% | 1.38 / 1.78 s (28) | 1.18 / 1.56 s | 0.78 s | 3.97 | 75% | 34.3% |
| Khmer | 0.3 s | 49.8% | 1.11 / 1.6 s (18) | 1.06 / 1.33 s | 0.76 s | 4.68 | 79% | 43.1% |
| Khmer | 0.6 s, level 0.12 | 12.3% | 1.9 / 2.3 s (75) | 1.74 / 2.26 s | 1.15 s | 2.08 | 52% | 6.2% |
| Lao | 0.6 s (app) | 19.7% | 1.37 / 1.84 s (54) | 1.46 / 1.94 s | 0.86 s | 3.6 | 72% | 14.0% |
| Lao | 0.4 s | 30.5% | 1.14 / 1.77 s (33) | 1.22 / 1.48 s | 0.82 s | 5.08 | 80% | 25.2% |
| Lao | 0.3 s | 37.2% | 1.02 / 1.53 s (29) | 1.1 / 1.33 s | 0.8 s | 5.43 | 82% | 32.7% |
| Lao | 0.6 s, level 0.12 | 15.5% | 1.47 / 2.05 s (64) | 1.51 / 1.99 s | 0.91 s | 3.42 | 71% | 10.8% |
| Mongolian | 0.6 s (app) | 11.0% | 1.48 / 2.08 s (64) | 1.62 / 2.02 s | 1.01 s | 2.48 | 60% | 6.0% |
| Mongolian | 0.4 s | 19.5% | 1.22 / 1.65 s (35) | 1.27 / 1.57 s | 0.87 s | 3.49 | 71% | 13.9% |
| Mongolian | 0.3 s | 31.7% | 0.96 / 1.3 s (22) | 1.07 / 1.34 s | 0.77 s | 4.53 | 78% | 24.8% |
| Mongolian | 0.6 s, level 0.12 | 8.9% | 1.69 / 2.2 s (78) | 1.65 / 2.09 s | 1.05 s | 2.16 | 54% | 4.1% |

Baselines on the same sentences: Chirp 3 one whole sentence per request, Khmer 7.7%, Lao
8.4%, Mongolian 6.0%. Amazon Transcribe streaming each whole Khmer clip at real speed
(`code/pieces_transcribe.py`, 100 ms chunks): 11.5%, its final covering a sentence 0.97 / 9.08 s (p50 / p90) after
the sentence's speech ended; its finals often run across a 0.6-1.5 s pause into the next sentence, hence the long
tail (only finals counted, not partials). Transcribe streaming has no Mongolian (`mn-MN` is refused) and no Lao.

- **Waits.** "Sentence end" is the end of the sentence's last loud 20 ms frame in the recording; the wait counts only
  sentences whose end went out in some piece (n). "Piece end" is the end of the piece's last chunk the gate called
  speech, so it includes the gate's own quiet wait (0.3-0.6 s). 0 errors and 0 runaway outputs (over 40 characters
  per second of audio plus 60) in 4,232 requests.
- **Pieces cost accuracy.** At the app's 0.6 s, CER roughly doubles against whole sentences (Khmer 7.7 to 17.5,
  Lao 8.4 to 19.7, Mongolian 6.0 to 11.0); at 0.12 RMS it is 12.3, 15.5 and 8.9. Shorter settings are much worse
  (Khmer 40-50%) and save only 0.3-0.7 s of wait. Much of the extra error is missing text: the pieces' transcripts
  are 88% (Khmer), 88% (Lao) and 96% (Mongolian) as long as the references at 0.6 s, and 57-75% at 0.3 s.
- **The gate drops some speech.** "Sentence time in no piece" is the share of each sentence (start to speech end)
  that no piece carried. Most of it is quiet (median chunk RMS 0.002-0.004: pauses inside sentences and quiet
  endings), but at 0.6 s some is speech: 100 ms chunks over 0.02 RMS that no piece carried add up to 23 s in Khmer,
  14 s in Lao and 2.4 s in Mongolian, against speech chunks sent at a median of about 0.035. Every one of them was
  below the gate's bar because the noise floor had risen (to a median of 0.033 in Khmer, so the bar was 0.08): the
  floor follows whatever the shut gate hears, speech included. Shorter settings shut the gate more often, and the
  gate sent 36% less Khmer audio at 0.3 s than at 0.6 s. How much of the CER rise is this, and how much is
  Chirp hearing short pieces worse, wasn't separated. Most of these losses came from the noise the recordings
  carried, scaled up with the speech, setting off the floor's feedback: see
  [Does the turn gate drop speech?](#does-the-turn-gate-drop-speech).
- 3-12% of pieces came back empty (Mongolian fewest, Lao most).
- **For Pair.** Khmer: Chirp 3 pieces (17.5%, 12.3% at the louder level) hear worse than Transcribe streaming the
  same clips (11.5%); their wait is steadier (p90 2.3 s against Transcribe's 9.1 s for finals) but longer at the
  median (1.8 s against 1.0 s). Lao: pieces (19.7%, 15.5%) are far behind Chirp 3 on whole sentences (8.4%) and
  behind every whole-sentence recogniser measured above (10.4-11.8%); Pair's own turn-by-turn Lao wasn't run on
  these clips. Mongolian: pieces (11.0%, 8.9%) are behind Chirp 3 whole (6.0%) and level with or behind Azure on
  whole sentences (8.7%); Azure's live stream wasn't run on these clips.
- Cost: 209 Chirp 3 billed minutes (per second, rounded up per request) at $0.016, about $3.34;
  22 minutes of Transcribe streaming at $0.024, about $0.53.

## Does the turn gate drop speech?

**Question.** The pieces test above found speech the app's gate never sent. Does the gate drop real speech, when,
and why? The gate is `RouteHearHub.gate()` (lithos-translate `LithosSpike/RouteHearHub.swift`); `AzureStreamHub.gate()`
and `StandardHub`'s gate (`StandardTranslateSession.swift`) use the same floor rule with other timings. While the gate
is shut, its noise floor moves 5% toward every 100 ms chunk it hears, speech included; a chunk is speech above
`max(0.012, floor * 2.5)`.

**Answer.** Yes, from about 20 dB SNR down, and the cause is the floor rule itself, not the recordings. Clean speech
at 0.05 RMS loses 10% of its speech chunks at 20 dB SNR, 26% at 15 dB and 63% at 10 dB, in every language tried and
with stationary or babble noise alike. While the gate is shut, speech under the bar pulls the floor up, which raises
the bar, so more speech falls under it. From 10 dB up, 99-100% of the missed speech was missed with the floor
above what the noise alone would have set (2.4 times it at 10 dB, 6 times at 20 dB), and each lockout ended only at
a chunk 1.4-1.9 times the speech's usual level (median). At 0.05 RMS any of the three candidate rules keeps 99-100%
of the speech down to 8 dB; they differ in how often noise alone opens the gate. Capping the floor at a fifth of the
recent speech level (c) was the only one that never opened on a rising noise and stayed under 4 pieces a minute on
babble alone; (a) opened less on babble down to 10 dB but can't follow noise that rises. Simulated only: nothing
here was measured on a phone.

**Method** (`code/gate_sim.py`, tables `code/gate_table.py`, numbers `gate/results.json`; local signal processing, no
requests):

- **Speech:** FLEURS recordings whose own SNR is 35 dB or more (75th-percentile 100 ms RMS against the 10th-percentile
  20 ms frame), 6 languages (Khmer, Mongolian, Spanish, French, Nepali, Arabic) x 5 clips x 5 sentences, about
  20 minutes of speech, trimmed as `pieces_clips.py` does, each sentence brought to 0.05 or 0.12 RMS (its
  75th-percentile 100 ms chunk), joined by 0.6-1.5 s pauses of digital silence after a 1 s lead. Lao has no
  recording at 35 dB (median 23 dB), so it isn't in this set.
- **Noise,** added at SNR = level / noise RMS: **pink** (stationary); **babble** (6 other FLEURS speakers in other
  languages, continuous, summed); **step** (pink at 30 dB, plus a pink burst at the SNR from 3 s to 13 s);
  **swell** (the same burst rising over 5 s, so a shut gate's floor can follow it up).
- **The gate** runs on the mixture's chunk RMS (its decisions depend on nothing else); on 18 earlier clips it cuts
  exactly the pieces `pieces_gate.py`'s line-for-line port does. RouteHearHub: 3 chunks of preroll, 6 quiet chunks
  end a piece, 15 s cuts one, under 0.3 s is dropped; AzureStreamHub: 5 and 10; StandardHub: 3 and 4.
  NearVoiceGate (Talk at the table and Pair put it in front of the hub) is ported on chunk RMS too.
- **Recall:** the share of the clean track's active chunks (over 0.1 x level, -20 dB) inside what the gate sent.
  **Strong** chunks are over 0.5 x level. A **lockout** is a run of unsent chunks holding over 1 s of active speech.
  **On noise alone:** the same noise without the speech, through the same gate: pieces a minute and the share of
  time sent (for a streaming hub, billed audio; for RouteHearHub, uploads of nothing).
- **Why a strong chunk was missed:** "floor raised by speech" when the gate's floor was over 1.5 x the floor the
  same rule would have from the noise alone (an always-shut 5% average of the noise-only track).
- **Candidate floor rules** (simulated only): **(a)** move the floor only on chunks under 1.5 x floor;
  **(b)** fall fast toward quieter chunks (0.3), rise slowly toward louder ones (0.005), as the app's `SpeechGate`
  and `NearVoiceGate` already track theirs; **(c)** the app's rule, then the floor capped at a fifth of the
  speech level (the loud chunks' running level, 10% a loud chunk, x0.999 a chunk otherwise). All three move the
  floor only while the gate is shut, as today; **(b) updated while open too** is (b) on every chunk.

**Level 0.05, pink noise, RouteHearHub** (recall / on noise alone: pieces a minute (share of time sent))

| Floor rule | 40 dB | 30 dB | 20 dB | 15 dB | 10 dB | 8 dB | 6 dB |
|---|---:|---:|---:|---:|---:|---:|---:|
| app today | 99% / 0.0 (0%) | 99% / 0.0 (0%) | 90% / 0.0 (0%) | 74% / 0.0 (0%) | 37% / 0.0 (0%) | 25% / 0.0 (0%) | 21% / 0.1 (0%) |
| (a) floor from quiet chunks only | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 99% / 0.0 (0%) | 100% / 1.1 (2%) | 100% / 8.5 (100%) |
| (b) fall fast, rise slowly | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 3.8 (16%) |
| (c) floor capped at speech / 5 | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 99% / 0.0 (0%) | 99% / 0.0 (0%) | 99% / 0.7 (15%) |
| (b) updated while open too | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 99% / 0.0 (0%) | 96% / 0.0 (0%) | 87% / 0.0 (0%) | 71% / 1.7 (3%) |

**Level 0.05, babble noise, RouteHearHub** (recall / on noise alone: pieces a minute (share of time sent))

| Floor rule | 40 dB | 30 dB | 20 dB | 15 dB | 10 dB | 8 dB | 6 dB |
|---|---:|---:|---:|---:|---:|---:|---:|
| app today | 99% / 0.0 (0%) | 99% / 0.0 (0%) | 90% / 0.4 (1%) | 75% / 0.5 (1%) | 42% / 0.7 (1%) | 29% / 0.9 (1%) | 39% / 1.5 (5%) |
| (a) floor from quiet chunks only | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.7 (1%) | 100% / 1.1 (2%) | 100% / 2.4 (4%) | 100% / 6.7 (13%) | 100% / 19.9 (80%) |
| (b) fall fast, rise slowly | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.8 (1%) | 100% / 16.1 (31%) | 100% / 16.5 (43%) | 100% / 19.9 (53%) | 100% / 22.0 (77%) |
| (c) floor capped at speech / 5 | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.5 (1%) | 100% / 3.6 (7%) | 99% / 2.1 (19%) | 100% / 2.9 (43%) | 100% / 3.9 (84%) |
| (b) updated while open too | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.8 (1%) | 100% / 14.6 (28%) | 98% / 15.2 (31%) | 96% / 17.7 (37%) | 91% / 18.0 (41%) |

**Level 0.05, swell noise, RouteHearHub** (recall / on noise alone: pieces a minute (share of time sent))

| Floor rule | 40 dB | 30 dB | 20 dB | 15 dB | 10 dB | 8 dB | 6 dB |
|---|---:|---:|---:|---:|---:|---:|---:|
| app today | 99% / 0.0 (0%) | 99% / 0.0 (0%) | 99% / 0.0 (0%) | 99% / 0.0 (0%) | 99% / 0.0 (0%) | 97% / 0.0 (0%) | 97% / 0.0 (0%) |
| (a) floor from quiet chunks only | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 1.2 (14%) | 100% / 1.1 (15%) | 100% / 1.1 (16%) |
| (b) fall fast, rise slowly | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 1.2 (14%) | 100% / 1.1 (15%) | 100% / 1.1 (16%) |
| (c) floor capped at speech / 5 | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) |
| (b) updated while open too | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 1.2 (14%) | 100% / 1.1 (15%) | 100% / 1.1 (16%) |

**Level 0.12, pink noise, RouteHearHub** (recall / on noise alone: pieces a minute (share of time sent))

| Floor rule | 40 dB | 30 dB | 20 dB | 15 dB | 10 dB | 8 dB | 6 dB |
|---|---:|---:|---:|---:|---:|---:|---:|
| app today | 100% / 0.0 (0%) | 99% / 0.0 (0%) | 94% / 0.0 (0%) | 85% / 0.0 (0%) | 87% / 3.9 (85%) | 93% / 4.6 (100%) | 97% / 4.5 (100%) |
| (a) floor from quiet chunks only | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 7.9 (13%) | 100% / 4.5 (100%) | 100% / 4.5 (100%) | 100% / 4.5 (100%) |
| (b) fall fast, rise slowly | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.1 (0%) | 100% / 4.5 (100%) | 100% / 4.5 (100%) | 100% / 4.5 (100%) |
| (c) floor capped at speech / 5 | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 4.5 (100%) | 100% / 4.5 (100%) | 100% / 4.5 (100%) |
| (b) updated while open too | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.0 (0%) | 100% / 0.1 (0%) | 96% / 1.7 (11%) | 88% / 1.9 (14%) | 73% / 1.7 (16%) |

**Level 0.12, babble noise, RouteHearHub** (recall / on noise alone: pieces a minute (share of time sent))

| Floor rule | 40 dB | 30 dB | 20 dB | 15 dB | 10 dB | 8 dB | 6 dB |
|---|---:|---:|---:|---:|---:|---:|---:|
| app today | 100% / 0.0 (0%) | 99% / 0.4 (1%) | 94% / 0.5 (1%) | 87% / 1.1 (2%) | 90% / 3.7 (40%) | 92% / 4.6 (75%) | 96% / 5.2 (90%) |
| (a) floor from quiet chunks only | 100% / 0.0 (0%) | 100% / 0.4 (1%) | 100% / 1.5 (2%) | 100% / 9.2 (21%) | 100% / 4.7 (100%) | 100% / 4.5 (100%) | 100% / 4.5 (100%) |
| (b) fall fast, rise slowly | 100% / 0.0 (0%) | 100% / 0.4 (1%) | 100% / 14.9 (37%) | 100% / 21.3 (51%) | 100% / 4.8 (100%) | 100% / 4.5 (100%) | 100% / 4.5 (100%) |
| (c) floor capped at speech / 5 | 100% / 0.0 (0%) | 100% / 0.4 (1%) | 100% / 3.2 (13%) | 100% / 3.1 (58%) | 100% / 4.5 (100%) | 100% / 4.5 (100%) | 100% / 4.5 (100%) |
| (b) updated while open too | 100% / 0.0 (0%) | 100% / 0.4 (1%) | 100% / 13.8 (29%) | 100% / 18.0 (37%) | 98% / 17.5 (45%) | 97% / 18.2 (50%) | 92% / 17.5 (51%) |

At 0.12 RMS the swell runs as at 0.05 (the app's gate sent 99% of the speech; (a) and (b) 15-19% of the swell alone from 15 dB, (c) 0-1%).

- **Pieces.** The candidate rules don't cut speech into more pieces: at 0.05 RMS and 10-20 dB pink they send 7-12
  pieces a minute of speech against the app's 9-12, all of them fewer lockouts (0-2 against 27-117 in 30 clips).
- **Where each rule fails.** (a) never raises a floor that starts below the noise: from 8 dB at 0.05 RMS the noise
  alone holds the gate open (100% of the time at 6 dB). (b) sits at the noise's quietest moments, and babble's
  peaks are far above them: 16-22 pieces a minute on babble alone from 15 dB. Both follow a rising noise too
  slowly (swell: 14-19% of the noise alone sent from 10 dB). (c) never opened on the swell and opened 2-4 times a
  minute on babble alone from 15 dB (the app: 0.5-1.5); its share of time sent on babble alone climbs at low SNR
  (19% at 10 dB, 84% at 6 dB), since there the cap holds the bar below babble's peaks. (b) updated while open too
  loses speech of its own at low SNR (96% at 10 dB, 71% at 6 dB): the floor creeps up during long speech.
- **A second trap: the floor learns only while the gate is shut.** If the noise is over 0.025 RMS from the start
  (the starting floor 0.01 x 2.5), the first chunk opens the gate and the floor never moves: at 0.12 RMS and 10 dB or
  less, every rule but (b) updated while open too sent 85-100% of pink noise alone (the app's rule 40-90% of babble),
  cut every 15 s by RouteHearHub (the streaming hubs have no such cut: their gate would never shut). The same happens
  to an abrupt noise step over the bar (from 10 dB at 0.05 RMS, 15 dB at 0.12): the burst opens the gate and all of
  it is sent (21% of each clip, the burst's share), with every rule.
  The high recall in those cells is the gate held open, not the gate working.

**Every hub, the app's floor rule, level 0.05, pink noise** (recall)

| Hub | 40 dB | 30 dB | 20 dB | 15 dB | 10 dB | 8 dB | 6 dB |
|---|---:|---:|---:|---:|---:|---:|---:|
| RouteHearHub (0.3 s preroll, 0.6 s end) | 99% | 99% | 90% | 74% | 37% | 25% | 21% |
| AzureStreamHub (0.5 s, 1 s) | 100% | 100% | 98% | 94% | 61% | 43% | 34% |
| StandardHub (0.3 s, 0.4 s) | 89% | 87% | 67% | 45% | 24% | 18% | 13% |
| NearVoiceGate, then RouteHearHub | 100% | 99% | 99% | 88% | 65% | 62% | 52% |
| NearVoiceGate, then AzureStreamHub | 100% | 100% | 100% | 99% | 86% | 77% | 60% |

**Why the app's gate missed speech** (level 0.05, RouteHearHub: strong chunks missed, seconds)

| Noise | SNR | Missed | Floor raised by speech | Other | Lockouts over 1 s | Floor when missed / noise-only floor (p50) | Lockout ended by a chunk at (x level, p50) |
|---|---:|---:|---:|---:|---:|---:|---:|
| pink | 40 dB | 2.7 | 2.7 | 0.0 | 4 | 30.84 | 1.62 |
| pink | 30 dB | 3.9 | 3.9 | 0.0 | 5 | 10.97 | 1.62 |
| pink | 20 dB | 80.0 | 80.0 | 0.0 | 27 | 5.97 | 1.44 |
| pink | 15 dB | 212.0 | 212.0 | 0.0 | 65 | 3.68 | 1.69 |
| pink | 10 dB | 531.5 | 526.2 | 5.3 | 117 | 2.37 | 1.93 |
| pink | 8 dB | 637.6 | 620.3 | 17.3 | 112 | 2.03 | 2.11 |
| pink | 6 dB | 675.4 | 614.5 | 60.9 | 89 | 1.74 | 2.31 |

- **Not a slow fall after noise.** A 10 s burst that rises over 5 s lifts the floor with it; in the 5 s after it stops
  the app's gate still sent 96-99% of the active speech (0.05 RMS), and almost nothing was attributed to the burst's
  leftover floor (0.1 s). An abrupt burst never lifts the floor at all (above). The losses on these clips are the
  same speech-raised floor as without the burst.
- **The hubs.** AzureStreamHub's 1 s hangover leaves the gate shut less often, so speech feeds its floor less, but
  it loses the same way (61% at 10 dB). StandardHub's 0.4 s shuts at most pauses and loses 11-13% even at 30-40 dB.
  NearVoiceGate in front helps, because the chunks it holds back reach the hub as quiet noise at its own
  (minimum-tracking) floor, which pulls the hub's floor down; at 10 dB and below NearVoiceGate itself holds back
  speech (the candidate rules behind it reach only 95% at 10 dB and 63% at 6 dB).
- **Every language alike.** At 0.05 RMS and 15 dB pink, recall ran 59-83% across the six languages; at 10 dB 30-42%.
- **Level.** The gate's rule is a ratio, so 0.12 RMS behaves like 0.05 except where the fixed 0.012 bar or the
  0.01 starting floor matters: 94% at 20 dB, 85% at 15 dB, then the held-open trap from 10 dB.

**The earlier result was partly the recordings' own noise.** The pieces clips scaled each FLEURS sentence to 0.05
RMS with the noise it was recorded with. Lao's recordings are at 23 dB SNR (median; none at 35 dB), Khmer's tenth
percentile is 13 dB. Counted again here, every chunk over 0.02 RMS that no piece carried (the earlier counts of
23 s, 14 s and 2.4 s were made another way): 89.5 s in Khmer, 65.9 s in Lao and 10.2 s in Mongolian (4.1, 2.9 and
0.6 s a minute). Sentences recorded under 25 dB lost the most (Khmer 9.5-11.9 s a minute against 0.9-3.3 s at
25 dB and over; Lao 3.0-7.3 against 2.4). Clean sentences lose some too, because a raised floor carries over the
next pause into the next sentence:

**The earlier clips** (pieces_clips.py, level 0.05, the app's gate): chunks over 0.02 RMS no piece carried

| Language | Lost, s | Floor when lost (p50) | under 15 dB | 15-25 dB | 25-35 dB | 35 dB and over |
|---|---:|---:|---:|---:|---:|---:|
| km | 89.5 | 0.0343 | 11.88 s/min (13) | 9.48 s/min (5) | 0.93 s/min (27) | 3.25 s/min (52) |
| lo | 65.9 | 0.0246 | 7.27 s/min (14) | 2.95 s/min (63) | 2.4 s/min (22) | none |

With clean recordings and 30 dB pink noise, about as loud as those clips' pauses, the app's gate lost 0.2 s a minute
of speech over 0.02 RMS (Khmer's recall 97%). So the earlier losses came from the same feedback, set off by noise the
recordings carried. Speech at real-world SNRs of 20 dB and less triggers it on its own.

- **Not measured:** real calls. The app's input path changes the SNR the gate sees: Apple's voice processing
  (`setVoiceProcessingEnabled`, on for the speaker and the AirPods mic) suppresses noise, the browser does for a
  Pair guest, and AudioIO's make-up gain (up to 12x) raises noise and speech together. No phone audio was used
  here.

### A guard for the gate held open

Rule (c) leaves the second trap: its floor never moves while the gate is open, so noise over the bar from the first
chunk, or a noise that steps up over it, holds the gate open (RouteHearHub cuts a piece every 15 s; the streaming
hubs never shut). Guards on top of (c), simulated in `code/gate_guard.py` (numbers `gate/guards.json`; the same clips
and noises, every hub's timings) plus two new cases: **(i)** pink or babble at 0.04 or 0.06 RMS from the very first
chunk, speech at 0.12 or 0.2 RMS; **(ii)** fast continuous speech, 2 clips a language of sentences with their inner
pauses cut to 60 ms and no gap between them, 20-22 s each, to see whether a guard shuts the gate inside speech.

- **g1** (open 2 s / 3 s: floor = max(floor, the quietest chunk of that window), speech level reset),
  **g3** (open 5 s, no chunk of the last 3 s under 2 x floor: floor = their median) and **g4** (open 3 s / 2 s and
  the window's 90th percentile under twice its 10th: floor = the median) all fire inside speech too: 2-9% of the
  speech lost even at 40 dB (g1-2s, g4-2s), and 31-52% at 6 dB (all of them).
- **g2** (an always-on minimum tracker n, rising 0.002 / 0.005 a chunk; bar from max(floor, n)) loses less speech but
  clears slowly (first shut on loud pink noise alone after 7.6-14.9 s) and opens on babble alone 46-80% of the time.
- **g5** (added here): open for 5 s and even the quietest chunk of those 5 s is over 40% of their median, so nothing
  in them dips the way speech does between syllables. Then floor = max(floor, 0.7 x that quietest chunk) and the
  speech level is reset. Variants: 3 s, 8 s, 50% / 35%, x1.0 / x0.85.

**route** (recall / share of the noise alone sent; (i): speech at 0.12 RMS, noise at 0.06 RMS from the first chunk)

| Guard | 0.05 pink 15 dB | 0.05 pink 10 dB | 0.05 pink 6 dB | 0.05 babble 10 dB | 0.12 pink 10 dB | 0.12 pink 6 dB | 0.12 babble 10 dB | 0.05 step 8 dB | (i) pink 0.06 | (i) babble 0.06 | (i) first shut on noise alone, p50 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| current | 74.3% / 0% | 38.0% / 0% | 19.7% / 0% | 40.7% / 1% | 88.0% / 87% | 96.7% / 100% | 90.7% / 44% | 96.8% / 21% | 96.7% / 100% | 97.3% / 90% | 14.9 s |
| c | 99.5% / 0% | 99.3% / 0% | 99.3% / 17% | 99.3% / 16% | 100.0% / 100% | 100.0% / 100% | 100.0% / 100% | 99.9% / 21% | 100.0% / 100% | 100.0% / 100% | 14.9 s |
| g1-2s | 95.7% / 0% | 83.9% / 0% | 54.4% / 1% | 87.8% / 6% | 84.4% / 5% | 52.7% / 5% | 87.2% / 11% | 92.7% / 6% | 50.7% / 5% | 60.1% / 9% | 2.5 s |
| g1-3s | 99.0% / 0% | 97.1% / 0% | 67.1% / 1% | 96.5% / 7% | 96.9% / 7% | 65.7% / 7% | 98.2% / 14% | 98.7% / 8% | 65.4% / 7% | 83.6% / 14% | 3.5 s |
| g2-002 | 99.4% / 0% | 97.9% / 0% | 85.3% / 1% | 99.0% / 10% | 98.9% / 28% | 89.4% / 39% | 99.6% / 76% | 99.9% / 21% | 89.8% / 40% | 98.2% / 80% | 14.9 s |
| g2-005 | 99.2% / 0% | 95.2% / 0% | 70.0% / 1% | 97.6% / 7% | 96.2% / 11% | 72.5% / 16% | 98.4% / 46% | 99.5% / 20% | 72.8% / 16% | 90.4% / 46% | 7.6 s |
| g3 | 98.6% / 0% | 91.8% / 0% | 64.7% / 2% | 89.3% / 10% | 82.0% / 11% | 56.7% / 11% | 83.4% / 28% | 88.8% / 11% | 57.0% / 11% | 61.9% / 17% | 5.5 s |
| g4 | 98.2% / 0% | 93.0% / 0% | 68.9% / 1% | 95.4% / 6% | 93.8% / 7% | 65.7% / 7% | 94.4% / 12% | 95.8% / 8% | 68.6% / 7% | 69.9% / 12% | 3.5 s |
| g4-2s | 88.0% / 0% | 81.0% / 0% | 47.6% / 1% | 77.7% / 5% | 75.6% / 5% | 47.0% / 5% | 80.9% / 9% | 84.3% / 6% | 48.2% / 5% | 51.6% / 9% | 2.5 s |
| g5-3s-50 | 99.3% / 0% | 98.4% / 0% | 67.2% / 1% | 97.4% / 7% | 97.9% / 7% | 65.3% / 7% | 99.3% / 16% | 98.4% / 8% | 64.5% / 7% | 84.3% / 15% | 3.5 s |
| g5-3s-40 | 99.2% / 0% | 96.9% / 0% | 67.2% / 1% | 96.5% / 7% | 96.4% / 7% | 65.7% / 7% | 98.8% / 14% | 98.6% / 8% | 65.4% / 7% | 84.6% / 14% | 3.5 s |
| g5-5s-40 | 99.5% / 0% | 99.2% / 0% | 84.5% / 2% | 99.3% / 13% | 99.7% / 11% | 82.5% / 11% | 99.8% / 37% | 99.3% / 11% | 82.2% / 11% | 98.1% / 25% | 5.5 s |
| g5-5s-40-x07 | 99.5% / 0% | 99.3% / 0% | 96.1% / 2% | 99.3% / 14% | 99.9% / 11% | 99.8% / 11% | 100.0% / 82% | 99.8% / 11% | 99.8% / 11% | 100.0% / 71% | 5.5 s |
| g5-5s-40-x085 | 99.5% / 0% | 99.3% / 0% | 93.2% / 2% | 99.3% / 12% | 99.9% / 11% | 97.6% / 11% | 99.9% / 44% | 99.8% / 11% | 94.1% / 11% | 99.7% / 43% | 5.5 s |
| g5-5s-35-x085 | 99.5% / 0% | 99.3% / 0% | 93.2% / 2% | 99.3% / 12% | 99.9% / 11% | 97.6% / 11% | 99.9% / 44% | 99.8% / 11% | 94.1% / 11% | 99.7% / 43% | 5.5 s |
| g5-8s-40 | 99.5% / 0% | 99.2% / 0% | 90.1% / 3% | 99.3% / 12% | 99.7% / 17% | 86.7% / 17% | 100.0% / 55% | 99.8% / 17% | 87.8% / 17% | 99.9% / 47% | 8.5 s |

In fast continuous speech (ii), times the gate shut while the speech went on:

**(ii) fast continuous speech** (12 clips of 20-22 s; recall / times the gate shut while the speech went on, quiet closes; RouteHearHub)

| Guard | 0.05 pink 30 dB | 0.05 pink 20 dB | 0.05 pink 10 dB | 0.05 babble 30 dB | 0.05 babble 20 dB | 0.05 babble 10 dB | 0.12 pink 30 dB | 0.12 pink 20 dB | 0.12 pink 10 dB | 0.12 babble 30 dB | 0.12 babble 20 dB | 0.12 babble 10 dB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| current | 98.8% / 7 | 98.4% / 12 | 77.8% / 34 | 98.8% / 7 | 98.3% / 12 | 82.3% / 29 | 100.0% / 3 | 100.0% / 3 | 100.0% / 0 | 100.0% / 3 | 100.0% / 3 | 100.0% / 0 |
| c | 100.0% / 3 | 100.0% / 4 | 100.0% / 11 | 100.0% / 3 | 100.0% / 4 | 99.8% / 9 | 100.0% / 2 | 100.0% / 2 | 100.0% / 0 | 100.0% / 2 | 100.0% / 2 | 100.0% / 0 |
| g1-2s | 98.2% / 21 | 98.2% / 23 | 86.5% / 63 | 98.2% / 22 | 93.5% / 25 | 80.8% / 55 | 98.2% / 21 | 98.2% / 27 | 71.1% / 46 | 98.2% / 20 | 93.8% / 23 | 71.1% / 53 |
| g1-3s | 98.9% / 7 | 98.9% / 9 | 97.9% / 46 | 98.9% / 6 | 98.9% / 9 | 98.4% / 34 | 98.9% / 7 | 98.9% / 9 | 89.2% / 43 | 98.9% / 6 | 98.9% / 10 | 98.6% / 36 |
| g2-002 | 100.0% / 3 | 99.8% / 7 | 98.3% / 38 | 100.0% / 3 | 99.8% / 5 | 98.9% / 31 | 100.0% / 3 | 100.0% / 7 | 99.0% / 16 | 100.0% / 3 | 100.0% / 7 | 99.5% / 12 |
| g2-005 | 99.2% / 12 | 99.1% / 17 | 94.2% / 87 | 99.3% / 11 | 99.0% / 18 | 96.9% / 71 | 99.2% / 11 | 99.1% / 16 | 95.1% / 65 | 99.3% / 11 | 99.1% / 17 | 96.9% / 53 |
| g3 | 99.3% / 4 | 99.3% / 5 | 99.4% / 12 | 99.3% / 4 | 99.3% / 5 | 99.1% / 10 | 93.3% / 26 | 98.5% / 8 | 43.5% / 40 | 93.8% / 26 | 92.9% / 10 | 50.7% / 46 |
| g4 | 98.8% / 4 | 98.8% / 5 | 86.4% / 23 | 98.8% / 4 | 98.8% / 5 | 79.0% / 22 | 98.8% / 3 | 98.8% / 3 | 83.4% / 8 | 98.8% / 3 | 98.8% / 3 | 84.0% / 13 |
| g4-2s | 83.9% / 22 | 82.5% / 22 | 59.0% / 31 | 83.9% / 22 | 83.9% / 23 | 53.1% / 36 | 83.9% / 21 | 75.9% / 21 | 55.1% / 23 | 83.9% / 21 | 75.9% / 21 | 59.3% / 24 |
| g5-3s-50 | 98.9% / 4 | 98.9% / 5 | 98.9% / 17 | 98.9% / 4 | 98.9% / 5 | 98.1% / 17 | 100.0% / 2 | 100.0% / 2 | 98.5% / 20 | 98.9% / 3 | 98.9% / 3 | 98.6% / 11 |
| g5-3s-40 | 98.9% / 5 | 98.9% / 6 | 93.7% / 42 | 98.9% / 4 | 98.9% / 6 | 98.4% / 32 | 98.9% / 4 | 98.9% / 4 | 96.3% / 41 | 98.9% / 3 | 98.9% / 4 | 94.1% / 27 |
| g5-5s-40 | 100.0% / 3 | 100.0% / 4 | 99.6% / 23 | 100.0% / 3 | 100.0% / 4 | 99.6% / 14 | 100.0% / 2 | 100.0% / 2 | 99.8% / 19 | 100.0% / 2 | 100.0% / 2 | 100.0% / 8 |
| g5-5s-40-x07 | 100.0% / 3 | 100.0% / 4 | 100.0% / 12 | 100.0% / 3 | 100.0% / 4 | 99.8% / 10 | 100.0% / 2 | 100.0% / 2 | 100.0% / 4 | 100.0% / 2 | 100.0% / 2 | 100.0% / 1 |
| g5-5s-40-x085 | 100.0% / 3 | 100.0% / 4 | 100.0% / 15 | 100.0% / 3 | 100.0% / 4 | 99.6% / 13 | 100.0% / 2 | 100.0% / 2 | 100.0% / 10 | 100.0% / 2 | 100.0% / 2 | 100.0% / 5 |
| g5-5s-35-x085 | 100.0% / 3 | 100.0% / 4 | 100.0% / 16 | 100.0% / 3 | 100.0% / 4 | 99.8% / 11 | 100.0% / 2 | 100.0% / 2 | 100.0% / 12 | 100.0% / 2 | 100.0% / 2 | 100.0% / 5 |
| g5-8s-40 | 100.0% / 3 | 100.0% / 4 | 99.6% / 16 | 100.0% / 3 | 100.0% / 4 | 99.8% / 9 | 100.0% / 2 | 100.0% / 2 | 100.0% / 7 | 100.0% / 2 | 100.0% / 2 | 99.8% / 3 |
| c (azure) | 100.0% / 0 | 100.0% / 0 | 100.0% / 4 | 100.0% / 0 | 100.0% / 0 | 100.0% / 4 | 100.0% / 0 | 100.0% / 0 | 100.0% / 0 | 100.0% / 0 | 100.0% / 0 | 100.0% / 0 |
| g5-5s-40-x07 (azure) | 100.0% / 0 | 100.0% / 0 | 100.0% / 4 | 100.0% / 0 | 100.0% / 0 | 100.0% / 4 | 100.0% / 0 | 100.0% / 0 | 100.0% / 0 | 100.0% / 0 | 100.0% / 0 | 100.0% / 0 |
| c (standard) | 100.0% / 15 | 100.0% / 17 | 100.0% / 21 | 100.0% / 15 | 100.0% / 17 | 100.0% / 23 | 100.0% / 5 | 100.0% / 6 | 100.0% / 0 | 100.0% / 5 | 100.0% / 6 | 100.0% / 0 |
| g5-5s-40-x07 (standard) | 100.0% / 15 | 100.0% / 17 | 99.9% / 23 | 100.0% / 15 | 100.0% / 17 | 100.0% / 25 | 100.0% / 5 | 100.0% / 6 | 100.0% / 15 | 100.0% / 5 | 100.0% / 6 | 100.0% / 7 |

(At 0.12 RMS and 10 dB, (c) alone is held open by the noise from the first chunk, so it never shuts at all; the
guarded gate shuts there like the others.)

**Pick: g5 at 5 s, 40%, x0.7.** It loses the least speech of the guards: within half a point of (c) alone in every
case down to 8 dB, on all three hubs; the most it costs is 3.2 points, at 6 dB (RouteHearHub, 0.05 RMS pink: 96.1%
against 99.3%; StandardHub, 0.12 RMS babble: 96.9% against 100%, where (c) alone is held open). In fast continuous
speech it shuts the gate inside speech about as often as (c) alone (12 against 11 at 10 dB). Lockouts over 1 s,
summed over every level, noise and SNR: RouteHearHub 13 (74 s of speech) against (c)'s 8 (27 s) and today's 1,168
(6,569 s); g1-3s 303, g4 528, g2 at 0.005 421. It ends the hold on
steady noise after 5.5 s (11-12% of the noise alone sent, against 100%) on all three hubs alike (AzureStreamHub:
99.5-100% recall, 12% sent; StandardHub: 98.9-100%, 10%). Its limit is babble: talk-like noise dips like speech, so
the guard rarely fires on it (66-87% of babble alone at 0.06 RMS or 10 dB sent; (c) alone 100%). In Talk at the table
and in Pair, NearVoiceGate in front already turns distant voices into quiet noise. With x0.85 instead of x0.7, babble
drops to 38-52% sent, at a cost of 2-6 points of recall at 6 dB.

## Languages FLEURS doesn't have

Seven of the nine languages FLEURS lacks were heard on other public sets, 100 sentences each (Akan's read set has 90),
by every recogniser that lists the language. **These sets are not FLEURS**: other speakers, other domains, other
recording conditions, and two are stand-ins that aren't read speech, so their numbers don't compare directly with the
FLEURS tables above, or with each other. They compare recognisers within one set.

| Set | Source | Licence | Speech | Speakers | Minutes |
|---|---|---|---|---:|---:|
| Haitian Creole | CMU Haitian Creole speech (DIPLOMAT, recorded in Haiti, 1998), [speech.cs.cmu.edu/haitian](http://www.speech.cs.cmu.edu/haitian/) | CMU LTI data licence (permissive, attribution) | read, laptop microphone | 100 | 16.9 |
| Akan (Twi) | [Google WAXAL](https://huggingface.co/datasets/google/WaxalNLP) TTS, Twi, test + validation | CC BY 4.0 | read, studio | 4 | 17.9 |
| Akan, spontaneous | WAXAL ASR, Akan test (UGSpeechData; Twi and Fante) | CC BY 4.0 | describing pictures | 33 | 32.5 |
| Basque | [OpenSLR 76](https://openslr.org/76/) (Google, crowd-sourced) | CC BY-SA 4.0 | read | 52 | 11.7 |
| Kinyarwanda (stand-in) | Digital Umuganda AfriVoice, test, from an ungated CC BY copy on Hugging Face | CC BY 4.0 | describing pictures, lower case, no punctuation | unknown | 33.0 |
| Sundanese | [OpenSLR 44](https://openslr.org/44/) (Google with Universitas Pendidikan Indonesia) | CC BY-SA 4.0 | read | 40 | 7.5 |
| Sinhala | [OpenSLR 30](https://openslr.org/30/) (Google, Sri Lanka) | CC BY-SA 4.0 | read, studio | 12 | 9.7 |
| European Portuguese (stand-in) | [INESC-ID FalAR](https://huggingface.co/datasets/inesc-id/FalAR), Portuguese Parliament 2022-2025, test | CC BY 4.0 | parliamentary speeches | 10 | 37.1 |

- **Sentences:** `code/fetch_extra.py` with `code/languages_extra.json`, seeded (not the first in the file): one
  sentence per recording, 2-30 s, at most one per speaker until every speaker has one. Only the OpenSLR and CMU sets
  have no test split; their sentences come from the whole set.
- **Stand-ins.** Kinyarwanda: the better sets (FLEURS sentences read in Kinyarwanda, and AfriVoice itself) need a
  Hugging Face sign-in and terms. Portuguese: Common Voice's pt-PT recordings need a Mozilla Data Collective account;
  FalAR's references are the edited parliamentary record, so only sentences within 5% CER of the corpus' own automatic
  transcript were taken, which favours clearly spoken ones. Albanian and Traditional Chinese have no open read-speech
  set outside Common Voice.
- **Numbers.** These references spell numbers out ("hirurogeita hamar"); a recogniser that writes "70" is right but
  scores as wrong. In Basque, Azure, Chirp 3 and Gemini wrote digits and Transcribe wrote words, so Basque's spread is partly that. The
  second table scores only the sentences where neither the reference nor any recogniser's text has a digit.
- **Overlap with training.** These are old, widely used public sets; a recogniser may have trained on them, which
  can't be checked. Transcribe's Basque (1.8%) and Omnilingual's Haitian Creole (2.9%) are the most likely to be helped.
- Same method as above otherwise: the language given, one sentence per request, `code/cer.py`, each set scored on the
  sentences every recogniser of it answered (Azure gave up on one Portuguese sentence; 0 empty answers).
  Omnilingual 7B ran on one L4 as before (`code/omni_job.py`, its model codes given directly: the service's
  `OMNI_CODES` has only Haitian Creole and Portuguese of these). Gemini and Scribe one request at a time.

Characters wrong (%), best per set in bold; the picks follow the routing rule: Standard takes the best of everything,
Private the best without Gemini (Transcribe only while the AWS AI opt-out is verified), and Omnilingual only when it is
3+ points better than the best alternative.

| Set | Azure | Azure live | MAI | Transcribe | Omnilingual 7B | Scribe v2 | Gemini Transcribe | Chirp 3 | Standard | Private |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| Haitian Creole |  |  |  | 5.2 | **2.9** |  | 7.4 |  | Transcribe 5.2 | Transcribe 5.2 |
| Akan (Twi) |  |  |  |  | **9.1** |  |  |  | Omnilingual 7B 9.1 | Omnilingual 7B 9.1 |
| Akan, spontaneous |  |  |  |  | **19.3** |  |  |  | Omnilingual 7B 19.3 | Omnilingual 7B 19.3 |
| Basque | 9.8 | 9.8 |  | **1.8** | 3.3 |  | 9.2 | 6.8 | Transcribe 1.8 | Transcribe 1.8 |
| Kinyarwanda (stand-in) |  |  |  |  | **3.5** |  |  |  | Omnilingual 7B 3.5 | Omnilingual 7B 3.5 |
| Sundanese |  |  |  | **1.7** | 2.7 |  | 6.1 |  | Transcribe 1.7 | Transcribe 1.7 |
| Sinhala | 16.3 | 3.3 |  | 3.0 | 10.9 | **2.3** | 16.9 |  | Scribe v2 2.3 | Scribe v2 2.3 |
| European Portuguese (stand-in) | 5.5 | 5.9 | **4.6** | 5.8 | 6.9 | 4.7 | 5.2 | 5.2 | MAI 4.6 | MAI 4.6 |

Only the sentences with no digits anywhere (sentences in brackets):

| Set | Azure | Azure live | MAI | Transcribe | Omnilingual 7B | Scribe v2 | Gemini Transcribe | Chirp 3 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Haitian Creole (90) |  |  |  | 3.7 | **1.9** |  | 6.8 |  |
| Basque (70) | 5.4 | 4.1 |  | **1.7** | 3.5 |  | 4.6 | 2.3 |
| Sundanese (85) |  |  |  | **1.7** | 3.0 |  | 2.3 |  |
| Sinhala (92) | 16.1 | 2.9 |  | 3.0 | 10.9 | **2.3** | 16.9 |  |
| European Portuguese (64) | 2.9 | 3.3 | **1.9** | 3.2 | 5.1 | 3.1 | 2.8 | 2.9 |

(Akan and Kinyarwanda: only Omnilingual, and their sentences have no digits.)

- **Haitian Creole:** Omnilingual is 2.3 points better than Transcribe (1.8 without digits), under the 3-point bar,
  so Transcribe is the pick by the rule. Gemini is behind both.
- **Akan and Kinyarwanda:** only Omnilingual hears them. Azure, MAI, Chirp 3, Scribe v2 and Gemini don't list
  them, and Transcribe has Kinyarwanda in batch only, not streaming. Spontaneous Akan (19.3%) is about twice the read
  set (9.1%), and the read set has only four voices.
- **Akan's read result is suspect.** It was run with the model code `twi_Latn`, which omnilingual-asr's
  `supported_langs` doesn't list (0.1.0 and 0.2.0; `aka_Latn` is listed), and the pipeline accepts an unknown code
  without complaint, so it may have run with no language hint. The service sends `aka_Latn` for Akan.
- **Heard again through the live service (2026-12-01).** Both sets went through the deployed omni-stt-7b
  (revision `omni-stt-7b-00031-quq`, image `omni-stt:5e7c028-7b`, Akan as `aka_Latn`), one `/listen` per clip with the
  language alone (`langs=ak`, `langs=rw`), as Talk asks:
  - **Akan (Twi), read: 12.5%** (90 sentences), against 9.1% in the batch run above.
  - **Kinyarwanda (stand-in): 6.6%** (100 sentences), against 3.5%.
  - **The two runs differ in more than the code.** The service cuts a clip at its pauses and hears the pieces: 36
    of 90 Akan clips and 97 of 100 Kinyarwanda clips came back in two or more pieces. The batch run heard each clip
    whole. So the rise can't be put on `aka_Latn` alone.
  - **This is one sample.** The service's 7B isn't fully deterministic run to run.
  - Treat Akan as about 12-19% (read and spontaneous) and Kinyarwanda as about 7% as Talk hears them.
  - `code/score_live.py` scores it; `runs_extra_live/` has the edit counts.
- **Sinhala:** Azure's file API drops vowel signs, as it does in Nepali (16.3% against its live stream's 3.3%).
  Gemini mixes in letters from other scripts. Scribe v2, Transcribe and Azure live are within a point of each other.
- **Portuguese:** everything is within 2.3 points (1.2 among the top six), on a stand-in set.
- Chirp 3 (Basque and Portuguese, the only GA locales here) is never the best, so whether it may serve Private
  changes no pick.
- Not measured: Azure LLM Speech, the only Azure model with Haitian Creole and Sundanese; Albanian and Traditional
  Chinese (no set).
- **Cost:** about $7.50. Azure 59 min, $0.35; Azure live 59 min, $0.98; MAI 37 min, $0.33; Transcribe 83 min
  ($3.30 with its 15 s minimum per stream); Chirp 3 51 billed min, $0.81; Scribe v2 $0.17 (OpenRouter's reported
  cost); Gemini about $0.50 (estimated at the earlier pass's rate); Omnilingual one L4 job for 35 min, plus a first
  attempt that ran out of memory (32 GiB instead of 16 for this job), about $1.

`runs_extra/` keeps edit counts only (no transcripts), and `code/score_extra.py code/languages_extra.json DATA
runs_extra results_extra.json` rebuilds `results_extra.json` and these tables from them. Rerunning the hear scripts on
the fetched sets writes the transcripts.

## Every language, on its recogniser today

| Language | Heard by (Pair, Standard) | Characters wrong | Sentences |
|---|---|---:|---:|
| Belarusian | Gemini Live for adults at Standard; nothing else can (no Azure language) | not measured | |
| Hausa | Gemini Live for adults at Standard; nothing else can (no Azure language) | not measured | |
| Sindhi | Gemini Live for adults at Standard; nothing else can (no Azure language) | not measured | |
| Cantonese | test routes only (Azure: 8.1%) | n/a | |
| Nepali | Azure | **27.8%** | 100 |
| Burmese | Azure | **12.3%** | 100 |
| Lao | Omnilingual 7B | **11.8%** | 99 |
| Hebrew | Azure | **11.6%** | 100 |
| Mongolian | Azure | 8.7% | 100 |
| Khmer | Omnilingual 7B | 8.6% | 100 |
| Afrikaans | Azure | 7.9% | 100 |
| Zulu | Azure | 7.7% | 100 |
| Danish | Azure | 7.4% | 100 |
| Croatian | Azure | 7.3% | 100 |
| Amharic | Azure | 7.2% | 100 |
| Thai | Azure | 6.8% | 100 |
| Slovenian | Azure | 6.6% | 100 |
| Tamil | Azure | 6.4% | 98 |
| Urdu | Azure | 6.3% | 100 |
| Javanese | Azure | 6.2% | 100 |
| Uzbek | Azure | 6.2% | 100 |
| Galician | Azure | 6.1% | 100 |
| Icelandic | Azure | 5.8% | 45 |
| Georgian | Azure | 5.7% | 100 |
| Chinese (Simplified) | MAI | 5.7% | 100 |
| Slovak | Azure | 5.6% | 100 |
| Estonian | Azure | 5.3% | 100 |
| Armenian | Azure | 5.2% | 100 |
| Punjabi | Azure | 5.2% | 100 |
| Kazakh | Azure | 4.9% | 100 |
| Macedonian | Azure | 4.9% | 100 |
| Telugu | Azure | 4.9% | 100 |
| Azerbaijani | Azure | 4.8% | 100 |
| Marathi | Azure | 4.8% | 100 |
| Serbian | Azure | 4.2% | 100 |
| Gujarati | Azure | 4.1% | 100 |
| Lithuanian | Azure | 4.1% | 100 |
| Bulgarian | Azure | 4.0% | 100 |
| Hungarian | Azure | 3.9% | 100 |
| Norwegian Bokmål | Azure | 3.7% | 100 |
| Swahili | MAI | 3.7% | 100 |
| Filipino | MAI | 3.5% | 100 |
| Korean | MAI | 3.5% | 100 |
| Romanian | Azure | 3.5% | 100 |
| Malayalam | Azure | 3.4% | 100 |
| Bengali (India) | Azure | 3.3% | 100 |
| Greek | Azure | 3.3% | 100 |
| Persian | MAI | 3.2% | 100 |
| Kannada | Azure | 3.1% | 100 |
| Vietnamese | MAI | 3.0% | 100 |
| Latvian | Azure | 2.9% | 100 |
| Catalan | Azure | 2.7% | 100 |
| Czech | Azure | 2.7% | 100 |
| Hindi | MAI | 2.7% | 100 |
| Swedish | Azure | 2.5% | 100 |
| Arabic | MAI | 2.4% | 100 |
| English | Azure | 2.4% | 100 |
| Finnish | Azure | 2.4% | 100 |
| Japanese | MAI | 2.3% | 100 |
| Polish | Azure | 2.3% | 100 |
| Malay | Azure | 2.2% | 100 |
| Dutch | Azure | 2.1% | 100 |
| French | MAI | 1.5% | 100 |
| Indonesian | Azure | 1.5% | 100 |
| Turkish | Azure | 1.5% | 100 |
| Portuguese (Brazil) | MAI | 1.4% | 100 |
| German | Azure | 1.3% | 100 |
| Italian | Azure | 1.1% | 100 |
| Ukrainian | MAI | 1.1% | 100 |
| Spanish | MAI | 1.0% | 100 |
| Russian | MAI | 1.0% | 100 |

