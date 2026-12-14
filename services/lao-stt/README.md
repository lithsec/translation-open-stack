# lao-stt: live Lao speech recognition (TEST ONLY)

A small CPU service that hears Lao as it is spoken (or, with `LAO_ENGINE=batch`, many rooms' Lao on one GPU:
"GPU engine" below). It runs the FastConformer Lao streaming model and speaks
krama-stt's WebSocket protocol, so Live Translation's KramaStream drives it unchanged. It sits behind Live
Translation's developer option **"Lao live test service (FastConformer Lao, testing only)"**, with Google Chirp 3
behind it (Live Translation docs/decisions.md#lao-live-test-only).

It is a test service. It is not in any preset or managed room, and it is off unless a room sets its address.

## Method: F-stream

The model is cache-aware: it hears audio in 1120 ms chunks with 1040 ms look-ahead, and keeps its state between
chunks. The service feeds each chunk once and appends the new tokens. Nothing is decoded again. This is the method
that won the 12-11 eval (lithos-evals eval/lo-km-batch-asr-1211, "F-stream + Pieces"): Lao lag p90 went from 25 s to
5.6 s at a meaning tie, with CER +5 against the batch decode.

- `fc_stream.py`: the stream. The log-mel is NeMo's own, in NumPy. The encoder runs as ONNX, with its caches carried
  between chunks, and greedy RNNT decoding runs on the joint and decoder graphs. The last 3 output frames wait one
  chunk, because their mel frames are not final yet.
- `endpointer.py`: Silero VAD cuts, copied from krama-stt. An utterance ends at a 500 ms pause or at 12 s.
- `server.py`: the socket. Each committed stretch of text is sent as it is decoded (`committed`), with the utterance
  so far (`partial`), and a `final` at the end. Words in the last second before the 12 s cap are held until the cut,
  so a cap never repeats words. At a pause or a cap, the stream is rewound to the snapshot at the cut and finished
  there, so the final is the text of exactly the audio up to the cut.

**Fidelity.** The ONNX port gives the same text as NeMo's own streaming code (the model card's `streaming.py`) on
100 of 100 FLEURS Lao clips: finals, every partial and the cut ends. The encoder matches NeMo's to 5e-6. The image
build checks both again (`export_onnx.py` check).

## Protocol

As krama-stt's. `GET /listen?lang=lo&rate=16000` as a WebSocket, with `Authorization: Bearer <token>` (omni-stt's
tokens, `stack_auth.py`). The client sends PCM16 mono 16 kHz as binary frames, `{"type":"flush"}` to finish what is
heard so far, and `{"type":"end"}` to finish and close.

The server sends:
- `hello`: service, langs, rate, chunk_ms, lookahead_ms, max_utterance_s, hold_from_s;
- `committed`: utt, text, start_ms, end_ms;
- `partial`: utt, text (the utterance so far), start_ms, end_ms, heard_ms;
- `final`: utt, text, start_ms, end_ms, reason (`pause`, `cap` or `flush`);
- `flushed`.

Close codes: 4400 for a bad query, 4401 for a bad token, 4429 when the instance is full.

`/health` and `/info` are plain HTTP.

## Deploy

```
export PROJECT=lithos-talk
FC_LAO_DIR=/path/to/fc-lao TAG=<tag> ./deploy.sh build
TAG=<tag> SIGNING_SECRET=omni-stt-signing-key NONPROFIT_SECRET=omni-stt-token-nonprofit ./deploy.sh deploy
./deploy.sh teardown
```

The model repo is gated, so the build does not download it. `FC_LAO_DIR` is a folder with the pinned
`fastconformer-streaming-lao.nemo` and the card's `streaming.py`, downloaded once by a Hugging Face login that has
accepted the repo's terms. Both are checked by hash here and again in the image. The image's first stage exports the
ONNX graphs; the runtime stage holds only onnxruntime, NumPy and websockets.

The service uses omni-stt's secrets through `--set-secrets`, so the token Live Translation already holds for the
Omnilingual service opens it too.

## Weights variants (private fine-tune, no traffic until the owner says so)

`VARIANT` picks the weights (`export_onnx.py` `VARIANTS`, each pinned by hash):

- `stock`, the default, is the published model as measured above. Every church but ours keeps it.
- `church-b` is a private fine-tune of the same model for one congregation's own rooms. The architecture, tokenizer
  and streaming config are the same, so the export and `fc_stream.py` are unchanged.
  - The weights are never in this repository and never public. `FC_LAO_DIR` gets them from a private bucket, and the
    image goes only to the private Artifact Registry.
  - Its attribution file says the weights were further fine-tuned.
- `church-c` is the same fine-tune recipe trained with random low-level noise padded before and after each training
  clip (dev-picked checkpoint). `church-c1500` is a later checkpoint of that run, for comparison only. Same rules as
  `church-b`.

A variant goes out as a tagged revision with no traffic. The stock revision keeps serving, and the tag gets its own
URL to test:

```
FC_LAO_DIR=/path/with/fc-lao-church-b.nemo+streaming.py VARIANT=church-b TAG=<tag> ./deploy.sh build
VARIANT=church-b NO_TRAFFIC_TAG=church-b TAG=<tag> SIGNING_SECRET=... NONPROFIT_SECRET=... ./deploy.sh deploy
```

Moving traffic to it is a separate step, and it needs the owner's go:

```
gcloud run services update-traffic lao-stt --project "$PROJECT" --region us-east4 --to-tags church-b=100   # to the variant
gcloud run services update-traffic lao-stt --project "$PROJECT" --region us-east4 --to-tags stock=100      # back to stock
```

Tag the stock revision first (`--update-tags stock=<revision>`), so it keeps its own URL and the way back is one
command. A new build without `VARIANT` is stock again: the default never changes.

**Measured 2026-12-12, stock v `church-b`** (`bench.py`, both tag URLs at once, warm, one stream each, 1 vCPU; CER after
NFC, lower case, no whitespace/punctuation/symbols/format characters; 95% paired bootstrap):

| | stock | church-b |
|---|---|---|
| Private held-out clip, 12 min: CER (82 sentences) | 20.6 | **13.9** (−6.7 [−8.3, −5.2]) |
| first words after speech starts, p50 / p90 / worst | 1.16 / 1.21 / 2.28 s | 1.24 / 2.30 / 3.41 s |
| committed text behind its audio, p50 / p90 / worst | 0.25 / 0.57 / 1.19 s | 0.32 / 0.66 / 1.26 s |
| final after the utterance's end, p50 / p90 / worst | 0.56 / 0.69 / 2.10 s | 0.62 / 0.76 / 2.15 s |
| sentences missing ≥ 3 / ≥ 10 opening characters | 0 / 0 | 1 / 1 |
| FLEURS Lao test, first 100 clips joined with 1 s gaps: CER | 19.5 | 21.0 (+1.5 [+0.0, +3.1]) |
| first words p50 / p90 / worst | 1.15 / 1.27 / 3.52 s | 1.24 / 2.36 / 3.54 s |
| final after the utterance's end, p50 / p90 | 0.58 / 2.03 s | 0.65 / 2.10 s |
| clips missing ≥ 3 / ≥ 10 opening characters | 1 / 0 | **14 / 8** |
| CPU per stream on Cloud Run (`core/s`), held-out clip / FLEURS | 0.109 / 0.095 | 0.190 / 0.178 |
| CPU per stream on a fresh instance after a cold start (120 s) | 0.126 | 0.192 |
| CPU per stream, both images on one machine (90 s, 2 runs each) | 0.136-0.150 | 0.151-0.162 |
| cold start after scaling to zero: model loaded / ready / `hello` | 10.4 / 12.4 / 14.0 s | 12.3 / 14.8 / **16.9 s** |

- Latency is unchanged at the median (+0.07 s). The p90 of first words rises by one chunk (about 1.1 s): on about one
  utterance in ten after a pause (9 of 94 on the held-out clip), the fine-tune leaves out the first syllable or so and
  its first words come a chunk later. On FLEURS, where every clip starts after silence, this is 14 clips in 100. It is
  the head-deletion effect the offline eval found. A fine-tune trained with silence padding halved it offline.
- On Cloud Run the fine-tune used more CPU on three different instances (0.18-0.19 v 0.10-0.13 core/s). On one machine
  the two images cost about the same, and neither has subnormal weights, so the cause is not known. Billing is by the
  allocated vCPU while a socket is open, so the cost is unchanged (about $0.10 an hour); four streams still fit in one
  vCPU.
- The fine-tune's cold start (16.9 s to `hello`) is past Live Translation's 15 s cold timeout, so after a long idle the
  room hears through Chirp 3 for a few seconds until the service answers. Stock's was 14.0 s that day.
- Live Translation's own Lao client (KramaStream → TranscribeLive → LiveTextFeed, main 5d8ae688) on the held-out clip:
  sentence text behind its audio 0.24 / 0.56 s (stock) v 0.33 / 0.67 s (church-b), p50 / p90; the same CER; no
  fallback.

### Onset reset (a fine-tune's default)

The church-b fine-tune drops the first syllables of an utterance more often than stock (above). The service can start
each stream differently:

- **Pre-roll.** A stream starts `LAO_PREROLL_MS` (500) before the voice detector's first speech frame, not 100 ms.
- **Fresh stream after a pause.** When speech starts again inside an open utterance after at least
  `LAO_RESET_GAP_MS` (800) of non-speech, the stream so far is finished and a fresh one starts, with the same pre-roll.
  This happens only in utterances with under 3 s of speech, because a longer one closes at a 0.5 s pause.
  - Text already committed is kept, so nothing is lost or repeated.
  - It stays the same utterance, and the protocol is unchanged.
  - Between utterances the stream is fed nothing, as before.
- `LAO_ONSET_RESET`: `auto` (the default) turns it on for a fine-tune, whose model name carries `+<variant>`, and off
  for stock. `1` or `0` forces it on or off. `/info` shows the setting in force.

**Measured 2026-12-12.** The same two clips as above. The offline runs drive this server's own connection code
in-process on a Mac, 100 ms writes. They gave the same CER and openings as the live runs to the digit.

| | stock | church-b | church-b + reset (500 / 800) |
|---|---|---|---|
| FLEURS clips missing ≥ 3 / ≥ 10 opening characters | 1 / 0 | 14 / 8 | **9 / 3** |
| FLEURS CER | 19.5 | 21.0 | 20.9 (−0.1 [−1.2, +0.8] v church-b) |
| Private held-out clip: sentences missing ≥ 3 / ≥ 10 opening characters | 0 / 0 | 1 / 1 | **0 / 0** |
| Private held-out clip: CER | 20.6 | 13.9 | 13.9 (+0.0 [−0.5, +0.5]) |
| live, held-out clip: first words p50 / p90 | 1.16 / 1.21 s | 1.24 / 2.29 s | **0.81 / 1.91 s** |
| live, FLEURS: first words p50 / p90 | 1.15 / 1.27 s | 1.24 / 2.37 s | **0.78 / 1.90 s** |
| live, committed text behind its audio p50 / p90 (held-out) | 0.25 / 0.57 s | 0.31 / 0.65 s | 0.26 / 0.54 s |
| live, final after the utterance's end p50 / p90 (held-out) | 0.56 / 0.69 s | 0.62 / 0.74 s | 0.59 / 0.73 s |
| live CPU per stream, held-out / FLEURS (one instance each) | 0.109 / 0.095 | 0.189 / 0.170 | 0.143 / 0.132 |
| Mac CPU per stream, held-out (same machine) | 0.020 | 0.019 | 0.020 (+5%, 613 v 580 chunks) |

- **It removes about a third of the dropped FLEURS openings, not all.** 14 → 9 clips lose 3 or more opening
  characters, and 8 → 3 lose 10 or more. The bar set beforehand was 3 or fewer of 100, so the reset is not serving.
- **The fresh stream after a pause adds nothing measurable.** The pre-roll does all of it. Pre-roll 500 gives 9 / 3
  with any gap (400, 800, 1500 ms, or no reset at all).
- **The pre-roll length matters.**
  - 0 ms: 34 / 13.
  - 150 ms: 12 / 3.
  - 300 ms: 12 / 4.
  - 500 ms: 9 / 3.
  - 900 ms: 8 / 5, but first words come about 0.3 s *later* than today (offline p50 1.37 v 1.05 s), because the
    first 1.1 s chunk then holds little speech.
- **Context before the onset does not help.** These tests were offline.
  - A stream fed the 2 s before each utterance: 8 / 4.
  - 5 s: 18 / 9.
  - One stream across the whole clip: 22 / 8.
  - The dropped openings are in the weights, not in the stream's state.
- **Words come sooner.** With 500 ms of pre-roll, the first 1.1 s chunk ends 0.6 s after the onset rather than 1.0 s.
  First words p50 falls by about 0.4 s and p90 by about 0.4 s.
  - Stock with the same pre-roll (offline) gains the p50 (1.04 → 0.63 s) but loses p90 (1.08 → 1.69 s).
  - Stock's openings and CER are unchanged (1 / 0; 19.7 v 19.5).
  - So stock keeps it off.
- **CPU.** The reset revision used less CPU per stream on Cloud Run than church-b, on one instance each. That fits
  the unexplained instance-to-instance spread above. On one machine it costs about 5% more (more first chunks).

### church-c: the silence-padded fine-tune (2026-12-12, deployed with no traffic, NOT serving)

The question: does padding the training clips with silence fix the dropped openings? The bar for serving was set
beforehand: FLEURS openings dropped (≥ 3 characters) ≤ 3 of 100; held-out CER no worse than church-b's 13.9 beyond
noise; first words p50 no more than 0.2 s behind `church-b-reset`'s 0.81 s.

Offline sweep first (the in-process harness, which again matched live to the digit). CER plain / norm2 (norm2 also
reads numbers out in Lao words and folds old ພຣະ/ຣ/ຼ spellings, so every system is scored the same way). First words
offline are algorithmic only: live adds about 0.1-0.2 s.

| weights, onset setting | FLEURS openings ≥3 / ≥10 | FLEURS CER | held-out openings ≥3 / ≥10 | held-out CER | first words p50 / p90 (held-out) |
|---|---|---|---|---|---|
| stock, off | 1 / 0 | 19.5 / 17.8 | 0 / 0 | 20.6 / 19.6 | 1.05 / 1.08 s |
| church-b, off | 14 / 8 | 21.0 / 20.9 | 1 / 1 | 13.9 / 14.0 | 1.06 / 2.11 s |
| church-b, pre-roll 500 | 9 / 3 | 20.9 / 20.7 | 0 / 0 | 13.9 / 14.0 | 0.67 / 1.76 s |
| church-c, off | 6 / 2 | 19.9 / 19.0 | 0 / 0 | 15.0 / 15.1 | 1.05 / 1.09 s |
| church-c, pre-roll 0 | 17 / 4 | 20.3 / 19.6 | 0 / 0 | 15.8 / 15.7 | 1.14 / 1.18 s |
| church-c, pre-roll 150 | 6 / 2 | 20.0 / 19.4 | 1 / 1 | 15.5 / 15.6 | 0.99 / 1.08 s |
| church-c, pre-roll 300 | 7 / 2 | 19.6 / 18.7 | 1 / 0 | 15.9 / 16.0 | 0.88 / 1.96 s |
| church-c, pre-roll 500 | 11 / 2 | 20.2 / 19.5 | 0 / 0 | 14.7 / 14.6 | 0.66 / 1.76 s |
| church-c1500 (extra, not dev-picked), off | 6 / 4 | 20.1 / 20.0 | 1 / 1 | 13.7 / 13.7 | 1.06 / 2.11 s |
| church-c1500, pre-roll 150 / 300 / 500 | 12 / 12 / 9 (≥3) | 20.3 / 20.1 / 20.8 | 1 | 14.4 / 14.3 / 14.0 | 0.99 / 0.88 / 0.66 s (p50) |

- church-c halves the dropped openings (6 v 14 of 100), but no setting reaches 3. Unlike church-b, a long pre-roll
  makes it worse (500 ms: 11); the gap reset changes nothing at any pre-roll.
- church-c (step 500) is 1.1 [0.3, 1.9] worse than church-b on the held-out clip (off v off), and better on FLEURS
  (−1.2 [−2.4, −0.1] plain, −1.9 [−3.2, −0.8] norm2). The later checkpoint (1500) ties church-b on the held-out clip
  (−0.2 [−0.9, +0.5]) and keeps FLEURS −0.9 [−1.8, −0.2], but its openings are no better at a pre-roll that speeds
  first words.
- Pre-roll 150 was the best church-c setting with first words faster than none, so it went live:
  `VARIANT=church-c TAG=church-c-1 NO_TRAFFIC_TAG=church-c-p150 LAO_PREROLL_MS=150 ./deploy.sh deploy`
  (revision 00007; the build's ONNX-v-NeMo check: max |diff| 2.4e-6).

Live, both tag URLs at once, warm, one stream each, 1 vCPU:

| | church-b + reset (pre-roll 500) | church-c, pre-roll 150 |
|---|---|---|
| FLEURS openings dropped ≥ 3 / ≥ 10 | 9 / 3 | 6 / 2 |
| FLEURS CER plain / norm2 | 20.9 / 20.7 | 20.0 / 19.4 (−0.9 [−1.9, +0.2]; norm2 −1.3 [−2.3, −0.3]) |
| FLEURS first words p50 / p90 | 0.80 / 1.92 s | 1.14 / 1.80 s |
| held-out openings dropped ≥ 3 / ≥ 10 | 0 / 0 | 1 / 1 |
| held-out CER plain / norm2 | 13.9 / 14.0 | 15.5 / 15.6 (+1.7 [+0.9, +2.4]) |
| held-out first words p50 / p90 | 0.79 / 1.89 s | 1.13 / 1.24 s |
| held-out final after the utterance's end, p50 / p90 | 0.56 / 0.73 s | 0.57 / 0.71 s |
| CPU per stream, Cloud Run (`core/s`), held-out / FLEURS | 0.136 / 0.129 | 0.142 / 0.134 |
| cold start after scaling to zero, both at once: model loaded / ready / `hello` | 13.2 / 15.3 / 17.2 s | 12.6 / 14.8 / 16.5 s |

- **church-c fails all three conditions**: openings 6 (bar 3), held-out CER +1.7 beyond noise, first words p50 +0.34 s.
  `church-b-reset` stays the best of the five candidates (stock / church-b / church-b-reset / church-c / church-c-p150).
- church-c's one gain is fewer late first words (held-out p90 1.24 v 1.89 s) and better everyday Lao (FLEURS).
- The tag stays for comparison with no traffic; it costs nothing idle.

### Openings: a blank penalty in greedy decoding (a fine-tune's default)

Why church-b drops openings: the missing syllables are in no message (committed, partial or final), so nothing in
the stream logic loses them. Over the last frames of a stream's first 1.12 s chunk the right first token is the
joint's runner-up behind blank (for example −2.4 v −0.2, and −1.3 v −0.5). The fine-tune emits blank too readily,
most of all at a stream's start. The pre-roll, priming and the onset reset only move that margin.

The fix needs no retraining. Greedy decoding takes `every` nats off the blank logit on every frame, and `first` nats
over a stream's first `first_frames` encoder frames (80 ms each), before its argmax (`fc_stream.Model.greedy`).

- `LAO_BLANK_PENALTY`: `auto` (the default) is 1 nat everywhere and 3 over the first 14 frames (1.12 s, a stream's
  first chunk) for a fine-tune, and off for stock. `1` forces that on, `0` off, and `<every>,<first>,<first_frames>`
  sets it.
- `/info` shows the setting in force (`blank_penalty`), and the start-up log line too.

**Measured offline 2026-12-12** (the in-process harness; the patched service reproduced it message for message), on
church-b with the onset reset (500 / 800). CER norm2, 95% paired bootstrap against church-b-reset:

| | church-b-reset | + 1 everywhere, 3 over 20 frames | **+ 1 everywhere, 3 over 14 frames** |
|---|---|---|---|
| FLEURS first 100: openings dropped ≥ 3 / ≥ 10 | 9 / 3 | 1 / 0 | **1 / 0** |
| FLEURS first 100: CER | 20.7 | 18.5 (−2.1 [−3.0, −1.4]) | 18.3 |
| FLEURS first 100: first words p50 / p90 (algorithmic) | 0.64 / 1.76 s | 0.63 / 1.03 s | 0.63 / 1.03 s |
| FLEURS first 100: clips with a repeated-token stutter | 1 | **4** | 1 |
| Private held-out clip: openings / CER | 0 / 0, 14.0 | 0 / 0, 12.8 (−1.2 [−2.0, −0.5]) | 0 / 0, 12.6 |
| FLEURS held-out 305 (never used for tuning): openings ≥ 3 / ≥ 10 | 32 / 13 | 12 / 1 (stock 9 / 2) | |
| FLEURS held-out 305: CER (stock 15.4) | 18.4 | 17.1 (−1.3 [−1.9, −0.8]) | |
| FLEURS held-out 305: final after the utterance's end, p90 | 0.90 s | 1.93 s | |
| two more private held-out talks: utterances dropping ≥ 3 opening characters against stock's text | 7 / 99, 6 / 70 | 0 / 99, 1 / 70 | |

- The one FLEURS opening left is a spoken Latin-script name, which stock also drops.
- Weaker or narrower penalties were swept too: 1 nat everywhere alone leaves 6; 3 over the first 14 frames alone leaves
  2. Beam search on the first chunk was worse (11), and so was falling back to stock's first chunk (5).
- Recovered openings are often sound-alike words, as stock's are.
- **Stutters.** A stutter here is a unit of two or more Lao words, or one holding a digit, written twice back to back,
  or any unit three times (one reduplicated syllable is ordinary Lao and not counted; the references have none). The
  3-over-20 setting stutters on spoken years in 3 more FLEURS clips (a year read as "year 1 year 1 …"). Ending the
  opening penalty with the first chunk (14 frames) keeps the openings and loses the stutters, so that is the default.
- The held-out final p90 rises because 8 short utterances that had come back empty now have text, and a short
  utterance closes at the 2 s silence rule, as stock's do. Finals per utterance are unchanged at the median.
- Stock is unchanged (off by default). Not yet tried on music or hymns.

**Live 2026-12-12** (`bench.py`, warm, one stream per clip; all four tag URLs at once, two clips at a time per tag;
`church-b-bp` = 3 over 20 frames, `church-b-bp14` = 3 over 14, both from image `lao-stt:church-b-bp-1`, the 14-frame
one by `LAO_BLANK_PENALTY=1,3,14`). The bar for serving, set beforehand: FLEURS openings ≤ 3 of 100; held-out CER no
worse than 13.9 beyond noise; first words p50 no more than 0.2 s behind church-b-reset; final p90 on the held-out clip
no more than 0.3 s behind; stutters in at most 2 FLEURS clips.

| | stock | church-b-reset | church-b-bp (3 / 20) | **church-b-bp14 (3 / 14)** |
|---|---|---|---|---|
| FLEURS openings dropped ≥ 3 / ≥ 10 | 1 / 0 | 9 / 3 | 1 / 0 | **1 / 0** |
| FLEURS CER plain / norm2 | 19.5 / 17.8 | 20.9 / 20.7 | 19.0 / 18.5 | **18.9 / 18.3** (−2.0 [−2.8, −1.3]) |
| FLEURS first words p50 / p90 | 1.22 / 1.28 s | 0.78 / 1.90 s | 0.79 / 1.29 s | 0.83 / 1.40 s |
| FLEURS final after the end p50 / p90 | 0.63 / 2.08 s | 0.61 / 2.08 s | 0.63 / 2.10 s | 0.67 / 2.15 s |
| FLEURS clips with a stutter | 3 | 1 | **4 (fails)** | 1 |
| held-out clip: openings ≥ 3 / ≥ 10 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| held-out clip: CER plain / norm2 | 20.6 / 19.6 | 13.9 / 14.0 | 13.0 / 12.8 | **12.7 / 12.6** (−1.2 [−2.0, −0.6]) |
| held-out clip: first words p50 / p90 | 1.17 / 1.25 s | 0.90 / 1.90 s | 0.82 / 1.92 s | 0.91 / 1.92 s |
| held-out clip: final after the end p50 / p90 | 0.56 / 0.79 s | 0.60 / 0.89 s | 0.61 / 0.88 s | 0.65 / 0.94 s |
| held-out clip: finals with a stutter (of 94) | 1 | 1 | 3 | 2 |
| talk 1: openings dropped against stock's text, ≥ 3 / ≥ 10 of 99 | | 7 / 1 | 0 / 0 | 1 / 1 |
| talk 1: CER norm2 against published text (shared floor) | 39.2 | 35.6 | 35.0 | 34.7 |
| talk 1: first words p50 / p90; final p90 | 1.25 / 1.59; 0.97 s | 1.86 / 2.32; 1.09 s | 0.87 / 1.91; 1.07 s | 0.96 / 2.01; 1.17 s |
| talk 2: openings dropped against stock's text, ≥ 3 / ≥ 10 of 70 | | 6 / 1 | 1 / 0 | 1 / 0 |
| talk 2: CER norm2 against published text (shared floor) | 51.7 | 44.7 | 44.1 | 44.0 |
| talk 2: first words p50 / p90; final p90 | 1.27 / 2.30; 1.30 s | 1.29 / 2.03; 1.33 s | 1.20 / 1.87; 1.30 s | 1.31 / 1.94; 1.43 s |
| CPU per stream, Cloud Run (`core/s`), held-out / FLEURS / talks | 0.109 / 0.099 / 0.18-0.19 | 0.139 / 0.128 / 0.15 | 0.159 / 0.147 / 0.13 | 0.211 / 0.195 / 0.22 |

- Live matched offline to the digit on FLEURS and the held-out clip, both settings.
- **church-b-bp14 meets every condition** (openings 1; held-out CER −1.2 beyond noise; first words p50 +0.01 s
  held-out, +0.05 s FLEURS; final p90 +0.05 s; 1 stutter clip). **church-b-bp fails on stutters (4).**
- Talks: openings 7 → 1 and 6 → 1, talk CER down 0.9 and 0.8; final p90 up about 0.1 s (more short utterances with
  text), first words p90 about the same.
- CPU: the penalty costs one subtraction per joint call (offline: no change). The live spread follows the instance,
  as before: stock's own streams ran at 0.10 on one instance and 0.19 on another in this run. Four streams still fit
  one vCPU; billing is by allocated vCPU, so the cost is unchanged.
- **Since 2026-12-12 18:26 UTC church-b-bp14 serves 100%** (`--to-tags church-b-bp14=100`). Back to the previous
  setting: `--to-tags church-b-reset=100`; to stock: `--to-tags stock=100`.

### Stock with the fixes (`stock-fixed`, 2026-12-14): Faster Lao hearing for other churches

The owner asked (2026-12-14) to offer the **stock** model (never trained on Church audio or text) to other churches as
an opt-in "Faster Lao hearing", after trying on it the decoding fixes measured on church-b. It is the revision tagged
`stock-fixed`: the stock image's weights with the blank penalty. **The final beam was tried and dropped** (owner
2026-12-14: "1.1 s is too much, do not do the wider search"); its code stays, off by default, and `stock-fixed` runs
`LAO_FINAL_BEAM=0` (see "Beam dropped" below).

- **`LAO_FINAL_BEAM`** (new; tried at 8, now 0 on `stock-fixed`): an utterance's final is re-decoded by an RNN-T beam search of width 8 over the
  encoder frames the stream already has (`fc_stream.Model.beam_search`). The hypotheses run as one batch through the
  decoder+joint, at most 3 tokens a frame, and same-token hypotheses merge. The live text (committed, partial) stays
  greedy; only the final changes. With the onset reset on, every segment of the utterance is re-decoded at its end.
  `0` or unset is off (every other revision). `/info` shows `final_beam`.
- **`LAO_BLANK_PENALTY=1,3,14`**: the fine-tune's opening fix, forced on. Stock has no blank bias (1 opening of 100
  dropped), so it changes little; it is kept for the live text. It cannot change the beam's choice: every finished
  hypothesis takes exactly one blank per frame, so the beam doesn't use it.
- **Not the onset reset.** On stock it brings first words 0.4 s sooner. With the beam, though, it keeps less than half
  the beam's gain on FLEURS (17.94 → 17.48, against 16.84 for the beam alone; reset + beam is +0.64 [+0.12, +1.14]
  worse than the beam alone).

**Measured offline** (the in-process harness, stock weights). CER norm2 with a 95% paired bootstrap against stock as
it is. "First words" is algorithmic (audio time):

| | stock (as `stock`) | onset reset | penalty 1/3/14 | reset + penalty | **beam 8** | reset + penalty + beam 8 |
|---|---|---|---|---|---|---|
| FLEURS first 100: CER norm2 | 17.94 | 17.86 | 17.64 (−0.3 [−0.7, +0.1]) | 17.89 | **16.84 (−1.1 [−1.7, −0.5])** | 17.48 (−0.5 [−1.1, +0.1]) |
| FLEURS first 100: openings dropped ≥ 3 / ≥ 10 | 1 / 0 | 2 / 0 | 1 / 0 | 1 / 0 | 1 / 0 | 1 / 0 |
| FLEURS first 100: first words p50 / p90 | 1.04 / 1.08 s | 0.63 / 1.69 s | 1.04 / 1.08 s | 0.63 / 0.99 s | 1.04 / 1.08 s | 0.63 / 0.99 s |
| FLEURS held-out 305: CER norm2 | 15.45 | | | | **14.98 (−0.47 [−0.74, −0.19])** | |
| FLEURS held-out 305: openings ≥ 3 / ≥ 10 | 10 / 2 | | | | 8 / 1 | |
| **FLEURS all 405: CER norm2** | **16.06** | | | | **15.44 (−0.62 [−0.89, −0.37])** | |
| private held-out church clip: CER norm2 | 19.68 | 19.72 | 19.48 | 19.29 | 19.15 (−0.5 [−1.3, +0.2]) | 19.55 |
| stutters (clips) | 0 | 0 | 0 | 0 | 0 | 0 |

- `stock-fixed` = penalty + beam 8 without the reset. Its finals are the beam-8 column (the beam doesn't depend on
  the greedy path); its committed text is the penalty column's.
- Beam cost: about 0.03 core-seconds per second of audio on an M-series Mac core, roughly 170 ms of CPU at the end
  of a 5 s utterance, in the final's latency (the live text doesn't wait for it). On Cloud Run's 1 vCPU it costs much more: see the live table.
- Chirp 3 for comparison (Live Translation's evals; not re-run): FLEURS 99 CER norm2 7.7 against stock's 15.9, and
  23 of 99 sentences lost in translation against stock's 47. On the church clip both lose about as much meaning, and
  stock's heard lag p90 is about 7 s against Chirp 3's 31 s. So stock-fixed is still about twice Chirp 3's error on
  everyday Lao. The beam narrows the gap a little; it is a speed option, not an accuracy one.

**Live 2026-12-14** (a copy of `bench.py` that keeps the text, real time from a Mac, warm, both tags at once, each with
two streams (FLEURS 100 and the private held-out clip) on one 1 vCPU instance). CER matched offline to the digit.

| | `stock` | **`stock-fixed`** |
|---|---|---|
| FLEURS first 100: CER norm2 | 17.94 | **16.84** (−1.1 [−1.7, −0.5]) |
| held-out clip: CER norm2 | 19.68 | 19.15 (−0.5 [−1.3, +0.2]) |
| FLEURS: first words p50 / p90 | 1.24 / 1.31 s | 1.29 / **2.40 s** |
| FLEURS: committed text behind its audio p50 / p90 | 0.33 / 0.64 s | 0.38 / 0.97 s |
| FLEURS: final after the utterance's end p50 / p90 | 0.65 / 2.10 s | **1.69 / 2.52 s** |
| held-out clip: first words p50 / p90 | 1.20 / 1.27 s | 1.56 / **2.93 s** |
| held-out clip: final after the end p50 / p90 | 0.59 / 0.70 s | **1.84 / 2.91 s** |

- **The beam is not free on 1 vCPU.** A final arrives about 1.1 s later at the median. A connection's work runs in
  order, so the next utterance's first words wait behind the beam too (p90 +1.1 to +1.7 s).
- That is still far ahead of Chirp 3 (heard lag p90 about 31 s on the church clip, against about 7 s for stock), but
  it is a real cost against a gain of about 0.6 CER points.
- `LAO_FINAL_BEAM=0` on a new revision gives stock's latency with the penalty alone (a tiny change from stock). A
  smaller beam, or 2 vCPU, are untried middles.

Deployed 2026-12-14 as `lao-stt-00012-cez`, tag `stock-fixed` (image `lao-stt:stock-fixed-1`, `VARIANT=stock`), no
traffic, 1 vCPU / 2 GiB, min 0, max 2, as the stock revision. Main traffic and the `stock` tag didn't move. Remove the
tag with `gcloud run services update-traffic lao-stt --project lithos-talk --region us-east4 --remove-tags stock-fixed`.
lithos-server's `LAO_STT_STOCK_URL` points at it (Faster Lao hearing, a per-church admin switch, off by default).

#### Beam dropped (2026-12-14): `stock-fixed` = penalty only

The owner judged the beam's ~1.1 s on finals too high for 0.6 CER points. `lao-stt-00013-sun` (the same image
`lao-stt:stock-fixed-1`, `LAO_BLANK_PENALTY=1,3,14`, `LAO_FINAL_BEAM=0`; `/info` shows `final_beam: null`) now carries
the tag `stock-fixed`, no traffic. The beam revision `lao-stt-00012-cez` is tagged `stock-fixed-beam8` (no traffic, for
comparison; remove with `--remove-tags stock-fixed-beam8`). Re-measured live the same way (one FLEURS stream and one
held-out-clip stream on one 1 vCPU instance, warm):

| | `stock` | **`stock-fixed` (penalty, no beam)** | beam 8 (`00012-cez`) |
|---|---|---|---|
| FLEURS first 100: CER norm2 | 17.94 | **17.64** (offline: 17.64) | 16.84 |
| held-out clip: CER norm2 | 19.68 | **19.48** (offline: 19.48) | 19.15 |
| FLEURS: first words p50 / p90 | 1.24 / 1.31 s | **1.28 / 1.45 s** | 1.29 / 2.40 s |
| FLEURS: final after the utterance's end p50 / p90 | 0.65 / 2.10 s | **0.70 / 2.17 s** | 1.69 / 2.52 s |
| held-out clip: final after the end p50 / p90 | 0.59 / 0.70 s | **0.68 / 1.00 s** | 1.84 / 2.91 s |

So finals are back to stock's timing and CER is the penalty column's, to the digit.

**Streams per instance** (a no-traffic `cap-test` revision of the same image with concurrency 10 and max 1 instance,
removed afterwards; N FLEURS streams 37 s apart, 150 s each, real time):

| streams | 1 | 2 | 4 | 6 |
|---|---|---|---|---|
| final p50 / p90 | 0.65 / 0.79 s | 0.67 / 1.03 s | 1.08 / 1.52 s | 16.6 / 23.6 s |
| first words p90 | 1.30 s | 1.49 s | 1.74 s | 25.8 s |
| instance CPU (Cloud Monitoring p50) | ~0.2 | ~0.55 | ~0.97 | 1.0 |

Four streams is the most one 1 vCPU instance carries in real time (it is then saturated); six fall behind for good.
That is the deployed `--concurrency 4` / `STT_MAX_CONNECTIONS=4`. With max 2 instances on the revision, `stock-fixed`
serves 8 streams at once (the service's own max of 10 instances is shared with the church route).

The service template: deploying `stock-fixed` with partial flags left the service's template on the stock image. A
no-traffic, untagged revision `lao-stt-00011-rgm` (church-b-bp14's exact image digest and env) put it back, so the
template again matches what main traffic serves. `deploy.sh deploy` sets every setting explicitly and never depended
on it; an ad-hoc `gcloud run services update` does.

## Sizing and cost

Cloud Run, us-east4: CPU only, 1 vCPU, 2 GiB, `--concurrency 4` (and `STT_MAX_CONNECTIONS=4`), min 0, max 2
instances, 60-minute requests, CPU boost at start, request-based billing.

Measured on 2026-12-11 with `bench.py`, replaying 100 FLEURS Lao test clips (public audio) joined with 1 s gaps, in
real time from a Mac to the service:

| | 1 vCPU, 1 stream | 1 vCPU, 4 streams | 2 vCPU, 1 stream | 2 vCPU, 4 streams |
|---|---|---|---|---|
| first words after speech starts, p50 / p90 | 1.19 / 1.24 s | 1.27 / 1.63 s | 1.15 / 1.20 s | 1.18 / 1.29 s |
| committed text behind its audio, p50 / p90 | 0.29 / 0.57 s | 0.45 / 0.85 s | 0.26 / 0.53 s | 0.29 / 0.59 s |
| final after the utterance's end, p50 | 0.57 s | 0.83 s | 0.57 s | 0.58 s |
| CPU per stream (the service's `core/s` line) | 0.13 | 0.14-0.15 | 0.10 | 0.10 |

"First words" includes the 1040 ms look-ahead the model needs; it is the floor of this method. A final waits for the
0.5 s pause that ends an utterance. Connect to `hello` on a warm instance: 0.1-0.15 s.

A dropped socket, reconnected at once and replayed from the last final (as Live Translation does), lost nothing.

**Why 1 vCPU.** One stream is as fast on 1 vCPU as on 2. Four streams on one instance cost about 0.3 s at p90. A
church room has one Lao stream, so 1 vCPU with room for four is the default (`CPU=2` for more headroom).

**Cost** (request-based billing, us-east4 tier 1: $0.000024 per vCPU-second, $0.0000025 per GiB-second):
- 1 vCPU / 2 GiB: about **$0.10 an hour** while any socket to the instance is open, for up to four streams.
- 2 vCPU / 2 GiB: about $0.19 an hour.
- Idle: **$0**. With min-instances 0 the service scales to zero, and with request-based billing an idle instance is
  not billed before it does.
- Requests and network are negligible: one socket a stream, about 115 MB of audio in an hour.

When three or four streams are open, Cloud Run may start a second instance in advance (its scaling target is below
the concurrency cap). It is billed only while it carries a socket, plus its start.

**Cold start.** After the service had scaled to zero (Cloud Monitoring showed no instance for two minutes), a
connection got its `hello` in **12.9 s**: the instance started, the model loaded in 9.6 s, and it was ready in
11.4 s. That is under Live Translation's 15 s cold timeout, so the app holds the audio and sends it once `hello`
arrives; nothing is lost, and words then appear as usual (1.1 s p50 on that run). The first sentence after a long
idle is about 13 s late. A slower start hands the room to Chirp 3 until the service answers.

## GPU engine (`LAO_ENGINE=batch`, 2026-12-14; CPU stays the default)

`fc_batch.py` runs the same graphs on an NVIDIA L4 for many streams at once, the way krama-stt's batch engine does.
The CPU engine is unchanged and stays the default (`LAO_ENGINE=cpu`, or unset), for churches without a GPU.

- **Batching.** Each stream's chunk step (encoder on one 1.12 s chunk, then greedy RNN-T over its new frames) is a
  request to one scheduler thread. A pass takes whatever is queued (up to `LAO_MAX_BATCH`, 32), runs one encoder call
  for first chunks and one for later chunks, then one batched greedy over every row. Nothing waits on a timer
  (`LAO_BATCH_WAIT_MS`, 0, exists for the tests).
- **No re-export.** The exported graphs already take a batch dimension, and each row's `cache_last_channel_len` masks
  its own cache, so streams at different points share a call. The image build now checks this (rows at cache lengths
  14-56 against each row alone: exact on stock).
- **Tails.** An utterance's last, shorter chunk is zero-padded to a full chunk, with its true length in `length`. That
  gives the same frames (within 5e-6). The caches that come out are wrong, but nothing reads them: it is the stream's
  last chunk. Run at its own length, each tail was one more ~40 ms encoder call per pass.
- **Why onnxruntime-gpu, not PyTorch/NeMo.** The same graphs give parity by construction, and the image stays without
  torch or NeMo (onnxruntime-gpu 1.26, the last CUDA 12 release, with pip's CUDA 12 wheels; 19 s start). The cost: a
  pass is bound by kernel launches and the host, not the GPU (18% busy at 64 streams). CUDA graphs or a PyTorch port
  would raise the ceiling, but no deployment needs more than 64 Lao streams.
- **Pinned BLAS threads.** `server.py` sets one OpenBLAS/OpenMP thread before NumPy loads. Without it, OpenBLAS's
  spinning workers (8 on the 4 vCPU instance) burned 0.66 of a core for one stream and 2.8 for eight. Cloud Run then
  refused sockets past 8 with 429.
- **Settings:** `LAO_MAX_BATCH` (32), `LAO_DECODER_DEVICE` (cuda), `LAO_GPU_MEM_GB` (deploy 4: onnxruntime's arena
  cap), `LAO_TF32` (0).

**Parity.**

- FLEURS Lao (100 test clips, public), cut at 8 clip gaps and replayed as 8 concurrent streams through the GPU
  service: **173 of 173 finals and every committed message identical** to the CPU engine. CER is the same on both
  (plain 20.16, norm2 18.26).
- church-b on the GPU against the CPU tag `church-b-bp` (same penalty 1/3/20, onset reset on), on the 6 pieces both
  heard: 129 of 129 finals identical.
- Locally with the CPU provider, batches averaging 4.6 (max 8) also gave identical text.
- Tests: batched greedy equals greedy per stream, and five streams through the engine equal `fc_stream`.

**Lag and capacity** (2026-12-14, `bench.py --info`):

- Method: real-time replays of ten local Lao church talks (100 min, never committed), from a Mac.
- Each stream is a different 120 s stretch, 100 s apart (90 s at N=64, 60 s at N=96), all opened together.
- GPU: 1x L4, 4 vCPU, 16 GiB, instance-based, $1.0465/h.
- CPU: `stock-fixed` (00013-sun, 1 vCPU), measured the same way the same day.

| Streams | First words p50 / p90 (s) | Committed p50 / p90 (s) | Finals p50 / p90 (s) | GPU util mean (max) | CPU cores | Mean batch | Pass | Errors | $ / stream-hour |
|---|---|---|---|---|---|---|---|---|---|
| CPU, 1 | 1.19 / 1.27 | 0.34 / 0.69 | 0.59 / 0.71 | – | – | – | – | 0 | $0.104 |
| CPU, 4 | 1.30 / 1.49 | 0.53 / 0.87 | 0.88 / 1.11 | – | – | – | – | 0 | $0.026 |
| GPU, 1 | 1.01 / 1.05 | 0.16 / 0.49 | 0.41 / 0.49 | 1% (9) | 0.05 | 1.0 | 26 ms | 0 | $1.05 |
| 4 | 1.01 / 1.05 | 0.17 / 0.55 | 0.41 / 0.47 | 3% (17) | 0.17 | 1.0 | 27 ms | 0 | $0.26 |
| 8 | 1.01 / 1.06 | 0.17 / 0.53 | 0.43 / 0.56 | 6% (27) | 0.37 | 1.05 | 32 ms | 0 | $0.13 |
| 16 | 1.05 / 1.16 | 0.19 / 0.51 | 0.46 / 0.67 | 12% (26) | 0.85 | 1.3 | 51 ms | 0 | $0.065 |
| 24 | 1.16 / 1.29 | 0.26 / 0.58 | 0.56 / 0.80 | 13% (30) | 1.28 | 2.1 | 83 ms | 0 | $0.044 |
| 32 | 1.21 / 1.33 | 0.30 / 0.61 | 0.59 / 0.92 | 13% (34) | 1.50 | 3.3 | 108 ms | 0 | $0.033 |
| 40 | 1.24 / 1.40 | 0.33 / 0.66 | 0.64 / 1.01 | 15% (35) | 1.64 | 4.8 | 127 ms | 0 | $0.026 |
| **48** | **1.26 / 1.41** | **0.35 / 0.68** | **0.66 / 1.05** | 15% (36) | 1.75 | 6.0 | 134 ms | 0 | **$0.022** |
| 64 (edge) | 1.32 / 1.52 | 0.44 / 0.79 | 0.77 / 1.19 | 18% (41) | 1.99 | 10.7 | 180 ms | 0 | $0.016 |
| 96 | 19.6 / 38.8 | 6.5 / 27.2 | 18.3 / 33.9 | 20% (44) | 1.92 | 14.1 | 188 ms | 0 | (falls behind) |

- GPU memory (nvidia-smi, whole device) was 3.1 GB idle and 4.2 GB at 32 streams and above.
- 96 streams fall behind: the scheduler thread runs about 5 passes a second, while the GPU is 20% busy. The deploy
  default is therefore **48** (`STREAMS`), with 64 as the edge.
- **Against the CPU:** a lone stream on the GPU is 0.20 s sooner at the committed p90 (0.49 against 0.69 s) and 0.22 s
  sooner for finals (0.49 against 0.71 s). Against a full 1 vCPU instance (4 streams) it is 0.32 s and 0.64 s sooner.
- **Cost:** the GPU costs less per stream than the CPU from about 10 concurrent streams up, and only while it is
  awake. A lone stream costs $1.05/h on the GPU against $0.10/h on the CPU.

**Cold start** (after scaling to zero, 2026-12-14 22:48 UTC): **23.0 s** from the Mac to the first `/info` answer.
The engine loaded in 17.6 s on a fresh node, and in 7.6 s when the node already had the image. Warm `/info` answers in
0.12 s. CPU `stock-fixed`'s cold start is 14 s, and the app waits 15 s before Chirp 3 takes over.

**Deploy (test):**

```
FC_LAO_DIR=... GPU=1 ./deploy.sh build
GPU=1 LAO_BLANK_PENALTY=1,3,14 LAO_FINAL_BEAM=0 ./deploy.sh deploy
GPU=1 ./deploy.sh teardown
```

- `GPU=1 ./deploy.sh deploy` makes the service `lao-stt-gpu`: min 0, max 1, `LAO_ENGINE=batch`. It refuses
  `SERVICE=lao-stt`, the CPU service live rooms use.
- church-b builds the same way, with `VARIANT=church-b` and its own `TAG`. Its weights stay in the private registry.

## Licence

The service code is this repository's licence.

The model is **FastConformer Lao streaming** by LuoYiSULIXAY (`LuoYiSULIXAY/fastconformer-streaming-lao`, revision
`588013019e5315d5fab95d6f1442ec0b57edd824`), licensed **CC-BY-4.0**
(https://creativecommons.org/licenses/by/4.0/). The image converts it to ONNX (a format change only) and carries the
attribution in `/opt/models/fc-lao/LICENSE.model.txt`. The model is built on NVIDIA NeMo's FastConformer.

Silero VAD v6.2 (MIT) is fetched at build time and checked by hash.
