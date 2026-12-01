# Hearing every language: characters wrong per recogniser (2026-12)

**Question.** Khmer turned out to be heard much worse than most languages. Are there others like it? Every language
Lithos Talk offers was heard by the recogniser that hears it today (Pair, Automatic, Standard: the server's route plan,
`routes/plan.ts`), on public read speech. Any language over 10% of characters wrong got a second pass with every other
recogniser that could hear it.

**Answer.** 62 of the 67 measured languages are under 10% of characters wrong; 41 are under 5%. Five are over 10%:

| Language | Today | Best measured | Notes |
|---|---:|---|---|
| Nepali | 27.9% (Azure, one utterance at a time) | Gemini Transcribe 4.8%, Omnilingual 7B 5.9%, Scribe v2 7.9%, Transcribe 9.3% | Azure's file API drops vowel signs (ा ि ी ो) in every sentence; Azure's live stream doesn't (11.1%) |
| Khmer | 13.2% (Omnilingual 7B) | Omnilingual 7B 13.2%, Scribe v2 14.6%, Transcribe 15.3% | Talk hears Khmer with Scribe v2 at Standard and Pair streams it to Amazon Transcribe |
| Burmese | 12.3% (Azure) | Omnilingual 7B 6.5% | Azure's live stream 10.0%, Transcribe 11.0% |
| Lao | 11.8% (Omnilingual 7B) | Gemini Transcribe 10.4%, Scribe v2 10.8% | within about a point of each other: no clear better choice |
| Hebrew | 11.6% (Azure) | 9.3% (Omnilingual 7B, Scribe v2, Gemini Transcribe) | about 2 points; most of Azure's gap is one garbled sentence |

Three more languages have no Azure language at all, so the routes that can't use Google (Private, and under-18
accounts) can't hear them today; at Standard an adult gets Gemini Live, not measured here. Omnilingual 7B hears them:
Belarusian 2.0%, Hausa 6.3%, Sindhi 10.4% (Gemini Transcribe 8.4%).

Amazon Transcribe, which Private may use while the AWS account's AI opt-out is verified (as Azure and MAI serve Private
today; Gemini never does, and Scribe at Private hasn't been decided), streams
Nepali (9.3%), Burmese (11.0%), Hebrew (9.4%), Tamil (7.7%), Belarusian (2.9%) and Khmer (15.3%), but not Lao,
Hausa or Sindhi (its streaming language list has none of them; Hausa is batch only). Where it streams it is never the
best of the recognisers measured, but it beats Azure in Nepali and Hebrew.

MAI, where the plan uses it, hears better than Azure in every one of its 14 languages (Swahili 3.7% against 11.4%).

Google Chirp 3, one sentence per request, hears Lao (8.4%), Hebrew (8.7%) and Mongolian (5.9%) better than anything
else measured, ties Omnilingual 7B for Khmer (13.2%), and is worse for Cantonese (11.2% against Azure's 8.1%) and
Burmese (41.3%, from one sentence it looped on; 8.4% without it). It has no Sindhi. Standard only, and turn by turn
only ([below](#chirp-3-one-sentence-per-request)). Cut into pieces by the app's gate its errors roughly double
([below](#chirp-3-in-pieces-cut-by-the-apps-gate)).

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
Traditional Chinese (Mandarin) or European Portuguese. Bengali (Bangladesh) and Norwegian use the Bengali (India) and
Bokmål recordings. Soniox, which hears some languages when both people's languages qualify, wasn't run again here.

`runs/` keeps, per recogniser, language and sentence, the characters in the normalised reference and hypothesis, the edits between them, and the seconds per request; not the transcripts. Rerunning the code writes the transcripts, and `code/score.py code/languages.json DATA RUNS results.json` then `code/table.py` rebuild `results.json` and the tables.

## The second pass

Characters wrong (%), best per language in bold.

| Language | Azure | Azure live | MAI | Transcribe | Omnilingual 7B | Omnilingual 7B, live service | Omnilingual 300M | Scribe v2 | Gemini Transcribe | Chirp 3 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Belarusian |  |  |  | 2.9 | **2.0** |  | 4.0 | 2.7 | 2.1 |  |
| Hausa |  |  |  |  | **6.3** |  | 8.2 | **6.3** | 6.6 |  |
| Sindhi |  |  |  |  | 10.4 |  | 10.6 | 10.2 | **8.4** |  |
| Nepali | 27.9 | 11.1 |  | 9.3 | 5.9 | 8.8 | 8.5 | 7.9 | **4.8** |  |
| Khmer | 30.4 |  |  | 15.3 | **13.2** | 17.0 | 17.2 | 14.6 | 15.3 | **13.2** |
| Burmese | 12.3 | 10.0 |  | 11.0 | **6.5** | 8.9 | 10.4 | 9.6 | 9.3 | 41.3 |
| Lao | 19.0 |  |  |  | 11.8 | 14.4 | 17.4 | 10.8 | 10.4 | **8.4** |
| Hebrew | 11.6 | 11.3 |  | 9.4 | 9.3 |  | 13.2 | 9.3 | 9.3 | **8.7** |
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
| Khmer | 13.2 | Omnilingual 7B 13.2 | same set (n=100) |
| Burmese | 41.3 | Omnilingual 7B 6.5 | same set (n=100) |
| Lao | 8.4 | Gemini Transcribe 10.4 | same set (n=99) |
| Hebrew | 8.7 | Gemini Transcribe 9.3 | same set (n=100) |
| Mongolian | 5.9 | Azure 8.7 | same set (n=100) |

- Burmese's 41.3% is one sentence: Chirp 3 looped, repeating a phrase for hundreds of characters, which is 80% of its
  Burmese errors. Without that sentence it is 8.4%. A loop like that on a turn is a garbled turn, so it counts.
- Cantonese: Chirp 3 writes spoken Cantonese where the FLEURS transcripts use written Chinese, and swaps some words
  outright; Azure stays ahead.
- **Response time** (request sent to response received, whole sentences of about 12 s): median 1.6 s, 90th
  percentile 2.2 s across the 599 requests (Hebrew and Cantonese fastest, median 1.4 s; Khmer slowest, 1.8 s).
- **Standard only.** Chirp 3 is a Google AI service, so it never serves Private.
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
| Nepali | 5.9% | 8.8% | 2.2 / 4.1 s | Gemini Transcribe 4.8%, Scribe v2 7.9%, Transcribe 9.3% |
| Burmese | 6.5% | 8.9% | 2.0 / 5.8 s | Gemini Transcribe 9.3%, Scribe v2 9.6%, Azure live 10.0% |
| Khmer | 13.2% | 17.0% | 2.6 / 5.5 s | Scribe v2 14.6%, Transcribe 15.3% |
| Lao | 11.8% | 14.4% | 2.4 / 4.9 s | Gemini Transcribe 10.4%, Scribe v2 10.8% |

Through the service, Omnilingual lost 2.4 to 3.8 points. It stays ahead for Burmese, roughly ties Scribe v2 and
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
| Khmer | 0.6 s (app) | 23.1% | 1.78 / 2.33 s (60) | 1.65 / 2.26 s | 1.05 s | 2.33 | 57% | 12.9% |
| Khmer | 0.4 s | 43.2% | 1.38 / 1.78 s (28) | 1.18 / 1.56 s | 0.78 s | 3.97 | 75% | 34.3% |
| Khmer | 0.3 s | 52.7% | 1.11 / 1.6 s (18) | 1.06 / 1.33 s | 0.76 s | 4.68 | 79% | 43.1% |
| Khmer | 0.6 s, level 0.12 | 18.4% | 1.9 / 2.3 s (75) | 1.74 / 2.26 s | 1.15 s | 2.08 | 52% | 6.2% |
| Lao | 0.6 s (app) | 19.7% | 1.37 / 1.84 s (54) | 1.46 / 1.94 s | 0.86 s | 3.6 | 72% | 14.0% |
| Lao | 0.4 s | 30.5% | 1.14 / 1.77 s (33) | 1.22 / 1.48 s | 0.82 s | 5.08 | 80% | 25.2% |
| Lao | 0.3 s | 37.2% | 1.02 / 1.53 s (29) | 1.1 / 1.33 s | 0.8 s | 5.43 | 82% | 32.7% |
| Lao | 0.6 s, level 0.12 | 15.5% | 1.47 / 2.05 s (64) | 1.51 / 1.99 s | 0.91 s | 3.42 | 71% | 10.8% |
| Mongolian | 0.6 s (app) | 11.0% | 1.48 / 2.08 s (64) | 1.62 / 2.02 s | 1.01 s | 2.48 | 60% | 6.0% |
| Mongolian | 0.4 s | 19.5% | 1.22 / 1.65 s (35) | 1.27 / 1.57 s | 0.87 s | 3.49 | 71% | 13.9% |
| Mongolian | 0.3 s | 31.7% | 0.96 / 1.3 s (22) | 1.07 / 1.34 s | 0.77 s | 4.53 | 78% | 24.8% |
| Mongolian | 0.6 s, level 0.12 | 8.9% | 1.69 / 2.2 s (78) | 1.65 / 2.09 s | 1.05 s | 2.16 | 54% | 4.1% |

Baselines on the same sentences: Chirp 3 one whole sentence per request, Khmer 13.5%, Lao
8.4%, Mongolian 6.0%. Amazon Transcribe streaming each whole Khmer clip at real speed
(`code/pieces_transcribe.py`, 100 ms chunks): 16.0%, its final covering a sentence 0.97 / 9.08 s (p50 / p90) after
the sentence's speech ended; its finals often run across a 0.6-1.5 s pause into the next sentence, hence the long
tail (only finals counted, not partials). Transcribe streaming has no Mongolian (`mn-MN` is refused) and no Lao.

- **Waits.** "Sentence end" is the end of the sentence's last loud 20 ms frame in the recording; the wait counts only
  sentences whose end went out in some piece (n). "Piece end" is the end of the piece's last chunk the gate called
  speech, so it includes the gate's own quiet wait (0.3-0.6 s). 0 errors and 0 runaway outputs (over 40 characters
  per second of audio plus 60) in 4,232 requests.
- **Pieces cost accuracy.** At the app's 0.6 s, CER roughly doubles against whole sentences (Khmer 13.5 to 23.1,
  Lao 8.4 to 19.7, Mongolian 6.0 to 11.0); at 0.12 RMS it is 18.4, 15.5 and 8.9. Shorter settings are much worse
  (Khmer 43-53%) and save only 0.3-0.7 s of wait. Much of the extra error is missing text: the pieces' transcripts
  are 86% (Khmer), 88% (Lao) and 96% (Mongolian) as long as the references at 0.6 s, and 54-75% at 0.3 s.
- **The gate drops some speech.** "Sentence time in no piece" is the share of each sentence (start to speech end)
  that no piece carried. Most of it is quiet (median chunk RMS 0.002-0.004: pauses inside sentences and quiet
  endings), but at 0.6 s some is speech: 100 ms chunks over 0.02 RMS that no piece carried add up to 23 s in Khmer,
  14 s in Lao and 2.4 s in Mongolian, against speech chunks sent at a median of about 0.035. Every one of them was
  below the gate's bar because the noise floor had risen (to a median of 0.033 in Khmer, so the bar was 0.08): the
  floor follows whatever the shut gate hears, speech included. Shorter settings shut the gate more often, and the
  gate sent 36% less Khmer audio at 0.3 s than at 0.6 s. How much of the CER rise is this, and how much is
  Chirp hearing short pieces worse, wasn't separated.
- 3-12% of pieces came back empty (Mongolian fewest, Lao most).
- **For Pair.** Khmer: Chirp 3 pieces (23.1%, 18.4% at the louder level) hear worse than Transcribe streaming the
  same clips (16.0%); their wait is steadier (p90 2.3 s against Transcribe's 9.1 s for finals) but longer at the
  median (1.8 s against 1.0 s). Lao: pieces (19.7%, 15.5%) are far behind Chirp 3 on whole sentences (8.4%) and
  behind every whole-sentence recogniser measured above (10.4-11.8%); Pair's own turn-by-turn Lao wasn't run on
  these clips. Mongolian: pieces (11.0%, 8.9%) are behind Chirp 3 whole (6.0%) and level with or behind Azure on
  whole sentences (8.7%); Azure's live stream wasn't run on these clips.
- Cost: 209 Chirp 3 billed minutes (per second, rounded up per request) at $0.016, about $3.34;
  22 minutes of Transcribe streaming at $0.024, about $0.53.

## Every language, on its recogniser today

| Language | Heard by (Pair, Standard) | Characters wrong | Sentences |
|---|---|---:|---:|
| Belarusian | Gemini Live for adults at Standard; nothing else can (no Azure language) | not measured | |
| Hausa | Gemini Live for adults at Standard; nothing else can (no Azure language) | not measured | |
| Sindhi | Gemini Live for adults at Standard; nothing else can (no Azure language) | not measured | |
| Cantonese | test routes only (Azure: 8.1%) | n/a | |
| Nepali | Azure | **27.9%** | 100 |
| Khmer | Omnilingual 7B | **13.2%** | 100 |
| Burmese | Azure | **12.3%** | 100 |
| Lao | Omnilingual 7B | **11.8%** | 99 |
| Hebrew | Azure | **11.6%** | 100 |
| Mongolian | Azure | 8.7% | 100 |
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
| Telugu | Azure | 5.2% | 100 |
| Kazakh | Azure | 4.9% | 100 |
| Macedonian | Azure | 4.9% | 100 |
| Marathi | Azure | 4.9% | 100 |
| Azerbaijani | Azure | 4.8% | 100 |
| Serbian | Azure | 4.2% | 100 |
| Gujarati | Azure | 4.1% | 100 |
| Lithuanian | Azure | 4.1% | 100 |
| Bulgarian | Azure | 4.0% | 100 |
| Persian | MAI | 4.0% | 100 |
| Hungarian | Azure | 3.9% | 100 |
| Malayalam | Azure | 3.7% | 100 |
| Norwegian Bokmål | Azure | 3.7% | 100 |
| Swahili | MAI | 3.7% | 100 |
| Filipino | MAI | 3.5% | 100 |
| Korean | MAI | 3.5% | 100 |
| Romanian | Azure | 3.5% | 100 |
| Kannada | Azure | 3.4% | 100 |
| Bengali (India) | Azure | 3.3% | 100 |
| Greek | Azure | 3.3% | 100 |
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

