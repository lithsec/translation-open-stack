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

## Several Haitian rooms on one L4 (2026-12-13)

On a Cloud Run L4 the 12-12 scratch image ran one Haitian stream at a real-time factor (RTF) of 0.54; two at once
were at 1.01 and three at 1.68. Pocket TTS makes one 80 ms frame per step at batch 1 (~1,500 small kernels per
step), so Python, kernel launches and the GIL were the limit, not the GPU. `TTS_ENGINE` now picks how concurrent
`/speak` requests share the model:

| `TTS_ENGINE` | What it does |
|---|---|
| `lock` (default) | one model, one generation at a time (as before) |
| `copies` | `TTS_COPIES` models in one process, one generation each (the 12-12 scratch variant) |
| `procs` | `TTS_COPIES` worker processes, one model each (no shared GIL) |
| `batch` | `fatiman_batch.py`: one model, every live stream a slot in one batched step; `TTS_SLOTS` (8) slots; `TTS_CUDA_GRAPH=1` (default on cuda) replays each step as a CUDA graph |

How `batch` works: Pocket TTS's KV cache needs every batch row at the same position, but rooms start and stop
at different times. `fatiman_batch.py` gives each stream a slot with its own position. Each layer's cache is
zero-filled; each row writes its key and value at its own position and masks every key past it; RoPE uses the
row's own position (`tests/test_krama_stt.py` checks this against Pocket TTS's own cache). A step runs the flow
LM, the flow head and the Mimi decoder for every slot up to the highest live one, in buckets 1/2/4/8/12/16/...
Each bucket's step is a CUDA graph. New streams' text prompts run in one right-padded pass, also a graph. This
is exact, because a row never sees keys past its own position and a step overwrites its position before
attending. Text chunking and end-of-speech handling are Pocket TTS's own. On a Mac CPU at batch 1, the output
matches stock Pocket TTS to the last bit for about 40 frames, then drifts as float rounding feeds back (the length
differs by one frame).

### Measured 2026-12-13 (omni-stt-7b tagged revisions, no traffic, 1x L4, 4 vCPU, 16 GiB, us-east4)

N `/speak` sockets at once, each speaking 9 made-up sentences back to back (voices female1/man3/female6 in
turn), all started together from a Mac in Massachusetts. RTF = generation time / audio time, per stream (worst
stream) and per sentence (worst sentence). First audio is per sentence, measured at the client. CPU = cores used
by the server process; GPU = nvidia-smi utilisation, mean over the run.

| Engine | 1 | 2 | 4 | 6 | 8 | first audio p50 / p90 at 8 | CPU / GPU at 8 |
|---|---|---|---|---|---|---|---|
| copies x3 (12-12) | 0.54 | 1.01 (1.12) | - | - | - | - | - |
| procs x6, 4 vCPU | 0.52 | 0.58 (0.61) | 0.99 (1.02) | 0.98 (1.01) | - | 225 ms at 6 | 3.0 cores / 72% at 6 |
| procs x8, 8 vCPU / 32 GiB | 0.53 | - | 0.80 (0.83) | 1.08 (1.10) | 1.08 (1.10) | 224 / 239 ms | 5.0 cores / 86% |
| CUDA graphs per stream (batch, 8 copies x 1 slot) | 0.14 | 0.27 (0.29) | 0.53 (0.57) | 0.82 (0.87) | 1.07 (1.17) | 950 / 1063 ms | 1.2 / 97% |
| batched, no graphs (8 slots) | 0.45 | 0.46 (0.47) | 0.49 (0.50) | 0.51 (0.53) | 0.54 (0.56) | 111 / 157 ms | 1.1 / 43% |
| **batched + CUDA graphs (16 slots)** | **0.14** | 0.15 (0.16) | 0.19 (0.20) | 0.26 (0.28) | **0.28 (0.30)** | 102 / 126 ms | 1.1 / 90% |

Cells: worst stream (worst sentence).

Batched + CUDA graphs, more rooms:

| Streams | Slots | RTF worst stream (worst sentence) | First audio p50 / p90 / max | Step |
|---|---|---|---|---|
| 12 | 16 | 0.36 (0.42) | 130 / 199 / 305 ms | 16 ms |
| 16 | 16 | **0.49 (0.57)** | 165 / 206 / 288 ms | 21 ms |
| 16, starts 0.7 s apart | 16 | 0.46 (0.55) | 132 / 201 / 243 ms | 22 ms |
| 20 | 32 | 0.67 (0.82) | 192 / 297 / 433 ms | 29 ms |
| 24 | 32 | 0.75 (0.93) | 228 / 308 / 427 ms | 33 ms |
| 32 | 32 | 1.10 (1.43) | 295 / 431 / 1064 ms | 40 ms |

- **16 Haitian streams per L4** at RTF ≤ 0.5 each, first audio p90 ~0.2 s. 20 is the edge: worst stream 0.67,
  but its worst sentence is 0.82. 24 is past it. This is the worst case: every room speaks without pause, and all
  start together. Real rooms pause, so 16 leaves headroom. One stream is also faster than before (0.14 against
  0.54; first audio ~55 ms against ~145 ms).
- GPU memory 3.7 GB (16 slots), so the L4's 24 GB is not the limit. The step time is: 10 ms at 1 slot, 21 ms at
  16. The rest is the engine thread's per-row work and the sockets, on one core.
- Why the others lose: processes share the GPU by time-slicing, and each still issues every kernel from Python
  (4 at 0.80 with 8 vCPU). CUDA graphs per stream remove the Python, but each batch-1 step still takes ~10 ms of
  GPU time, and the graphs queue behind each other. Batching without graphs costs ~35 ms per step whatever the
  batch: the launch overhead stays.
- Voices: pace is unchanged by batching (female1 72-76 ms/char at 1, 8 and 16 streams).
- Cold start: 39 s from opening the socket to the hello after 30 min idle (27.9 s on 12-12). The graph capture
  takes 3.2 s of that.
- Cost at list price (~$1.05/h for an L4 with 4 vCPU and 16 GiB, instance-billed while up, $0 at min 0): about
  **$0.07 per Haitian stream-hour at 16 streams**, $0.13 at 8, $1.05 for one.

Deploy the winner as a tagged revision with no traffic, here on omni-stt-7b's L4 (TTS=gpu: CUDA torch 2.8.0):

```
PROJECT=lithos-talk TTS=gpu ./deploy.sh build
gcloud run deploy omni-stt-7b --project lithos-talk --region us-east4 --image <the TTS=gpu image> \
  --no-traffic --tag fatiman-batch --cpu 4 --memory 16Gi --concurrency 24 \
  --update-env-vars '^;^TTS_ENABLE=1;TTS_ENGINE=batch;TTS_SLOTS=16;TTS_CUDA_GRAPH=1;TTS_MAX_CONNECTIONS=16;TTS_VOICES=female1,man3,female6'
```

Note: a `gcloud run deploy` with `--no-traffic` still makes the new revision the service's template.

New voices: Fatiman clones a voice from a ~10 s clip. Put `<name>.wav` (or a `.safetensors` prompt state) in
`voices-extra/` (or `TTS_VOICE_DIR`), then name it in `TTS_VOICES`. Use only clips whose licence allows it and
whose speaker consented (the model card's rule). None are committed.
