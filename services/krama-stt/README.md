# krama-stt: live Khmer text from krama on CPU (TEST ONLY)

A small WebSocket service for Live Translation's **krama live** developer option. It hears Khmer with
[krama](https://huggingface.co/Nukthean/krama-asr-khmer-onnx), Nukthean's INT8 CTC recogniser, at revision
`babc41e`. It decodes greedily on CPU and uses no language model. It sends live text with the 2026-12 church
eval's method (lithos-evals-church-bidirectional `eval/2026-12-krama-live-km`), which cut Khmer lag p90 from
21 s to 6.4 s at the same meaning level:

- Silero VAD v6.2 cuts utterances at a 0.5 s pause. A cut is forced at 12 s, at the longest pause in the
  last second.
- Each utterance is decoded again, greedily, after every 0.5 s of new audio.
- Characters within 0.5 s of the live edge are held back. Characters before that are sent as `committed`
  (append-only).
- The `final` is one greedy decode of the whole utterance.

**Test only.** The krama repos say Apache-2.0, and so does their base, embeddinggemma-2, a Gemma 4 model whose
licence is the Apache text. Two of krama's training sets carry "research purposes only" notes, and two could not
be read. Until the owner decides, the app keeps it a developer option, never in presets or managed rooms
(live-translation `docs/decisions.md#krama-live-test-only`). Church audio is sent here only for that test.

The protocol, credentials and close codes are in `server.py`'s docstring. The credentials are omni-stt's own
secrets, so the app's Omnilingual token opens this service too.

**Privacy.** Nothing logs audio or text. Each connection logs one line of counts: seconds of audio, utterances,
decodes, mean decode time and ticks skipped.

## Deploy

```
export PROJECT=lithos-talk
./deploy.sh build                        # Cloud Build -> us-east4 omni-stt Artifact Registry
TAG=<the built tag> SIGNING_SECRET=omni-stt-signing-key NONPROFIT_SECRET=omni-stt-token-nonprofit ./deploy.sh deploy
./deploy.sh teardown                     # delete the service
```

The service is CPU only, with min instances 0 and request-based billing. CPU is charged only while a socket is
open, so an idle service costs nothing. The service account is omni-stt-run, and the labels are
`managed-by=krama-stt-deploy` and `testing-only=true`.

## Sizing (measured 2026-12-11, us-east4, from a Mac in Massachusetts)

The clip is the eval's Khmer talk, replayed in real time in 100 ms chunks (`bench.py`; audio and text are never
written). Lags are in seconds:
- **committed**: arrival minus the end of the committed characters' audio. This includes the 0.5 s hold.
- **final**: arrival minus the utterance's end. This includes the 0.5 s pause that ends it.

| Instance | Threads per decode | Streams | Mean decode | Committed p50 / p90 | Final p50 / p90 |
|---|---|---|---|---|---|
| eval, local, 1 Mac core | 1 | 1 | 0.6 s at 6 s | 0.84 / 1.21 | 0.98 / 1.99 |
| 4 vCPU, 4 GiB (723 s, forced reconnect at 300 s) | 1 | 1 | 0.77-1.07 s | 1.29 / 2.05 | 2.37 / 3.85 |
| **4 vCPU, 4 GiB (the default)** | **2** | **1** | **0.80 s** | **1.23 / 1.80** | **2.12 / 3.06** |
| 2 vCPU, 2 GiB | 2 | 1 | 0.90 s | 1.31 / 2.08 | 2.42 / 4.10 |
| 4 vCPU, 4 GiB | 1 | 3 | 1.67-1.77 s | 1.85 / 2.77 | 4.08 / 5.99 |

Cloud Run's vCPUs are slower than a Mac core. Decodes take 0.8-1 s against a 0.5 s step, so about half the
ticks are skipped. Committed text therefore lags about 0.4-0.6 s more than in the eval, and finals about 1 s
more.

Streams do not share an instance well. With 3 streams on 4 vCPU, decodes are twice as slow and the final p90
reaches 6 s. So the default is **one stream per instance** (`MAX_STREAMS=1`, `INTRA_THREADS=2`) and at most
2 instances. A second room gets a second instance. Past that, the instance cap makes Cloud Run refuse the
connection, and the app falls back to Chirp 3.

**Cold start**, after 19 idle minutes (scaled to zero): the hello arrived 14.0 s after connecting. That is about
2 s to schedule the instance and 12 s for the container to start, 9 s of it loading the model. The app waits
15 s for a hello before Chirp 3 hears the room, so a cold start is just covered. If it runs longer, the fallback
hears the opening, krama is retried a minute later, and nothing is lost. Warm, the hello takes 0.1-0.15 s.

## Cost

The rates are Cloud Run request-based billing in us-east4 (Cloud Billing catalog, 2026-12-11):
- $0.000024 per vCPU-second;
- $0.0000025 per GiB-second;
- requests are negligible.

| Instance | Per instance-hour | Per Khmer-hour |
|---|---|---|
| 4 vCPU, 4 GiB, 1 stream (the default) | $0.38 | **$0.38** |
| 2 vCPU, 2 GiB, 1 stream | $0.19 | $0.19 (final p90 about 1 s later) |

The instance is billed only while a socket is open. The 15 minutes Cloud Run keeps an idle instance before
scaling to zero cost nothing under request-based billing. The free tier is not counted here.

## Cloud Run's 60-minute cap

A request ends at 60 minutes (`--timeout 3600`). The app's client (live-translation
`src/main/providers/krama.ts`) opens a new socket at a final after 50 minutes, or after 57 minutes even mid-
utterance. It sends `{"type":"end"}` to the old socket, which finishes what it heard. If a socket drops, the
client reconnects and replays the audio from the last final. `bench.py --drop-at` tests this: the 723 s run
above reconnected at 300 s and lost nothing.

## Haitian voice: /speak with Fatiman-TTS-v2 (TEST ONLY, 2026-12-12)

An image built with `TTS=1` also carries [Fatiman-TTS-v2](https://huggingface.co/jsbeaudry/Fatiman-TTS-v2)
(revision `e61a0a6`). It is a 336M Haitian Creole fine-tune of Kyutai's Pocket TTS (French 24-layer). A revision
with `TTS_ENABLE=1` serves it on `/speak`, with omni-stt's protocol (streamed; `server.py`). It loads after the
recogniser, so `/listen` is ready as before. `TTS_MAX_CONNECTIONS` (1) caps `/speak` sockets per instance,
separately from `/listen`. Numbers are spelled in Kreyòl by omni-stt's `ht_numbers.py`, which `deploy.sh` stages
into the image.

```
PROJECT=lithos-talk TTS=1 ./deploy.sh build
gcloud run deploy krama-stt --project lithos-talk --region us-east4 --image <the TTS image> \
  --no-traffic --tag fatiman-test --concurrency 2 --update-env-vars TTS_ENABLE=1,TTS_MAX_CONNECTIONS=1
```

`--no-traffic --tag` makes a tagged revision that gets no traffic, so the live Khmer revision keeps all of it.
`--concurrency 2` lets one `/listen` and one `/speak` share an instance (`STT_MAX_CONNECTIONS` stays 1).

Licences, if it is ever used:
- Fatiman-TTS-v2: CC-BY-4.0. Credit "Fatiman-TTS-v2 by jsbeaudry, based on Pocket TTS by Kyutai".
- Pocket TTS weights: CC-BY-4.0, with Kyutai's terms. The kyutai/pocket-tts repo is gated, and its terms forbid
  voice cloning without consent and deception. The pocket-tts code is MIT.
- The nine voices were recorded with their speakers' signed consent (the card).
- Risk: 24.7 h of the 40 h training set are Kreyòl Bible readings (`jsbeaudry/bible-kreyol-aligned`). That
  dataset is not public, and its source recording's licence is unknown.

### Measured 2026-12-12 (tagged revisions with no traffic, us-east4, female6, 3-9 made-up sentences)

| Revision | Instance | Torch threads | int8 | First audio | Real-time factor |
|---|---|---|---|---|---|
| Mac M5 Pro (local, for scale) | 1 core | 1 | no | 70-110 ms | 0.22-0.24 |
| fatiman-test (00007) | 4 vCPU / 4 GiB | 1 | no | 0.7-1.0 s | 1.9-2.0 |
| fatiman-t4 (00008) | 4 vCPU / 4 GiB | 4 | no | 0.5-0.6 s | **1.18-1.22** |
| fatiman-q4 (00009) | 4 vCPU / 4 GiB | 4 | yes | 3.8-6.1 s | 4.0-4.1 |
| fatiman-q8 (00010) | 8 vCPU / 8 GiB | 8 | yes | 0.7-1.3 s | 3.2-3.7 |
| fatiman-f8 (00011) | 8 vCPU / 8 GiB | 8 | no | 0.7-0.8 s | 2.8-3.1 |

**Not real time on Cloud Run CPU.** The best result is 1.2x slower than speech, so a Haitian voice would fall
further behind with every sentence. Cloud Run's vCPUs are 5-8x slower than a Mac core here. int8 (torchao) and
more threads are slower still. Memory is fine: RSS is 2.5 GB with krama and Fatiman both loaded, inside 4 GiB.
Cold start with both models is 35-50 s (krama alone is 14 s). It would need a GPU, or a Mac/PC runner, which
were not tried.
