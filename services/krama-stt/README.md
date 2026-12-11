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

## Haitian Creole: Oswald (TEST ONLY)

`/listen?lang=ht`, or omni-stt's `?langs=ht&transcribe=ht`, is the address Live Translation's "Oswald test service"
developer option takes. It runs jsbeaudry/Oswald-ASR-0.6-V2-GGUF (Q8_0 decoder and audio projector, pinned) on
llama.cpp's server (pinned commit, built static in the Dockerfile) as a subprocess on 127.0.0.1. See
`oswald_gguf.py`. It is cleared for testing only: the training data's rights are unstated (live-translation
`docs/decisions.md#oswald-test-only`).

- **Method.** The same Silero endpointer, but a 300 ms pause (`OSWALD_SIL_MS`) ends any utterance; the 12 s cap is
  the same. Each utterance is decoded once, greedy, with a cap of 10 tokens per second of audio and loop collapse.
  There are no partials. Replies are omni-stt's `language` then `inputTranscript`.
- **Accuracy** (lithos-evals eval/2026-12-ht-oswald, 205 church pieces), character error rate:

  | Decode | CER |
  |---|---|
  | Q8_0, greedy | 24.5 |
  | fp16, beam 4 | 23.9 |
  | fp16, greedy | 24.4 |
  | Q4_K_M | 24.6, with one loop |

  For reference, the 300M_gc scores 22.3 and Transcribe 26.7.
- **Sizing.** One ht socket per instance (`OSWALD_MAX_CONNECTIONS=1`, inside `STT_MAX_CONNECTIONS=1`). An instance
  hears km or ht. llama.cpp gets every vCPU (`OSWALD_THREADS=$CPU`). Resident memory after a 68 s socket was 661 MB
  for the server and krama, plus 1352 MB for llama-server: about 2 GB of the 4 GiB.
- **Speed** (2026-12-11, us-east4, the same public CMU read sentences as omni-stt-oswald, streamed in real time):

  | | 3 s clips | 8 s clips | 15 s clips |
  |---|---|---|---|
  | End of speech to last words, warm | 1.5 / 2.2 s | 2.6 / 3.1 s | 3.7 / 2.1 s |
  | End of speech to last words, after 21 idle minutes | 1.6 / 2.1 s | 1.7 / 4.3 s | 3.6 / 3.4 s |

  The 15 s clips were cut into utterances by the endpointer. A cold instance takes 28.6 s from connect to hello:
  the image loads, then krama 10 s and Oswald 13 s. The mean decode was 1.64 s per utterance, a real-time factor
  of about 0.42 on Cloud Run's 4 vCPU. That is about twice the 0.22 measured on 4 vCPU of a Cloud Build E2 machine.
  omni-stt-oswald on an L4 is about 1 s quicker per utterance (0.9 to 2.3 s), at about 2.7 times the cost per hour.
- **Cost.** It is billed as krama: $0.38 per instance-hour while a Haitian Creole socket is open.
- **Raspberry Pi 5** (an estimate, not measured). The Arm cores should land near the 4 vCPU x86 figure, a real-time
  factor of 0.25 to 0.4 on 4 threads. The memory, about 1.7 GB, fits in 8 GB, but 4 decode threads compete with the
  church server for CPU.
