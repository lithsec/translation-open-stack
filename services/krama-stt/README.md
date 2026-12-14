# krama-stt: live Khmer text from krama on a GPU (TEST ONLY)

A small WebSocket service for Live Translation's **krama live** developer option. It hears Khmer with
[krama](https://huggingface.co/Nukthean/krama-asr-khmer), Nukthean's CTC recogniser, from its PyTorch checkpoint at
revision `1813eb4`, in bf16 on an NVIDIA GPU, with every live stream's re-decodes batched (`krama_batch.py`). It
decodes greedily and uses no language model. It sends live text with the 2026-12 church eval's method
(lithos-evals-church-bidirectional `eval/2026-12-krama-live-km`), which cut Khmer lag p90 from 21 s to 6.4 s at the
same meaning level:

- Silero VAD v6.2 (on the CPU) cuts utterances at a 0.5 s pause. A cut is forced at 12 s, at the longest pause in
  the last second.
- Each utterance is decoded again, greedily, after every 0.5 s of new audio.
- Characters within 0.5 s of the live edge are held back. Characters before that are sent as `committed`
  (append-only).
- The `final` is one greedy decode of the whole utterance.

**GPU only (2026-12-14).** The CPU engine (the INT8 ONNX export `Nukthean/krama-asr-khmer-onnx`, one stream per
4-vCPU instance) is retired, by the owner's decision (live-translation `docs/decisions.md#krama-gpu-only`): one L4
carries 24 streams at half the CPU engine's lag for one, and hears the same ("Measured" below). `KRAMA_ENGINE=cpu` is
refused at start. Without a CUDA device the same engine runs on the CPU, for tests and development only.

**Test only.** The krama repos say Apache-2.0, and so does their base, embeddinggemma-2, a Gemma 4 model whose
licence is the Apache text. Two of krama's training sets carry "research purposes only" notes, and two could not
be read. Until the owner decides, the app keeps it a developer option, never in presets or managed rooms
(live-translation `docs/decisions.md#krama-live-test-only`). Church audio is sent here only for that test.

The protocol, credentials and close codes are in `server.py`'s docstring. The credentials are omni-stt's own
secrets, so the app's Omnilingual token opens this service too.

**Privacy.** Nothing logs audio or text. Each connection logs one line of counts: seconds of audio, utterances,
decodes, mean decode time and ticks skipped.

## What a church running its own stack needs

- **An NVIDIA GPU** with about 4 GB free for krama (3.35 GB measured; `KRAMA_GPU_MEM_GB` caps it, 6 in the deploy).
  An L4 holds 24 live streams. On Cloud Run that is one L4 instance, scaled to zero when idle; on your own machine,
  any recent NVIDIA card with a CUDA 12.8 driver.
- Its https:// address in Live Translation's developer option (Providers › Omnilingual › Khmer test hearing
  service), with the Omnilingual token. The app wakes the GPU when it starts and when a room starts, waits up to
  40 s for a cold one, and lets Google Chirp 3 (or Amazon Transcribe) hear meanwhile.
- No GPU: leave the option empty. Khmer is heard by Chirp 3 or Transcribe as before.

## How the engine works (`krama_batch.py`)

- One model per process; one scheduler thread owns it. A stream's decode (partial or final) queues a request and its
  worker thread waits. The scheduler takes everything queued (up to `KRAMA_MAX_BATCH`, 16) into one forward pass;
  what arrives during a pass makes up the next one. Nothing waits on a timer.
- Each pass is padded to a batch bucket (1/2/4/8/16) and a length bucket (`KRAMA_LEN_BUCKETS`, 3/6/9/12.5 s).
  Padding is exact: log-mel zeroes frames past each row's length, the Conformer's attention and its causal
  convolution never look ahead, and the reader masks keys past each row's length. `tests/test_krama_stt.py` checks a
  padded batch against one decode per row on the real checkpoint (argmax identical, logits within 2e-5 in fp32).
- `KRAMA_CUDA_GRAPH=1` (default on CUDA): each of the 20 (batch, length) buckets is a captured CUDA graph (6.5-6.9 s
  to capture). With `KRAMA_GRAPH_LAZY=1` (the default) they are captured after the engine is ready, by the
  scheduler thread, one at a time while no decode waits (largest first); a bucket without its graph yet runs eager,
  exact either way. That takes the capture out of the cold start; a decode that arrives during one capture waits
  for it (~0.35 s), only in an instance's first seconds. The audio tower's attention mask is built from tensors (krama_asr's own path checks values on
  the host, which a graph can't capture); it gives bit-identical logits to krama_asr's `encode`.
- `KRAMA_GPU_MEM_GB` caps this process's CUDA memory, so krama can share an L4.

| Variable | Default | |
|---|---|---|
| `KRAMA_ENGINE` | `batch` | the only engine; `cpu` (retired) is refused |
| `KRAMA_MAX_BATCH` | 16 | decodes per pass |
| `KRAMA_LEN_BUCKETS` | 3,6,9,12.5 | seconds; a longer decode runs eager at its own length |
| `KRAMA_CUDA_GRAPH` | 1 | 0: eager passes |
| `KRAMA_GRAPH_LAZY` | 1 | 0: capture every graph before the engine is ready (the start before 2026-12-14) |
| `KRAMA_BF16` | 1 | 0: fp32 |
| `KRAMA_GPU_MEM_GB` | none (6 in `deploy.sh`) | the process's CUDA memory cap |
| `STT_MAX_CONNECTIONS` | 4 (24 in `deploy.sh`) | live streams; past it, close 4429 |

## Deploy

```
export PROJECT=my-project
./deploy.sh build                        # Cloud Build -> the omni-stt Artifact Registry (CUDA torch: E2_HIGHCPU_8)
TAG=<the built tag> SIGNING_SECRET=omni-stt-signing-key NONPROFIT_SECRET=omni-stt-token-nonprofit ./deploy.sh deploy
./deploy.sh teardown                     # delete the service
```

`deploy` makes its own Cloud Run service, `krama-gpu` by default: one L4, 4 vCPU, 16 GiB, min instances 0, max 1,
`STREAMS` (24) streams. A GPU needs instance-based billing, so an instance costs ~$1.05 an hour while it is up
(including Cloud Run's idle tail, up to ~15 minutes) and nothing once it has scaled to zero. The service account is
omni-stt-run, and the labels are `managed-by=krama-stt-deploy` and `testing-only=true`. `deploy` and `teardown`
refuse `SERVICE=krama-stt`, the retired CPU service's name, unless `REPLACE_CPU=1`, and the CPU engine's old
variables (`CPU`, `MEMORY`, `MAX_STREAMS`, `INTRA_THREADS`, `DECODE_THREADS`, `KRAMA_GPU`) are refused.

**Lithos's deployment** shares an L4 instead: `gpu-tag` deploys the image as a tagged revision with **no traffic**
on an existing GPU service (`GPU_SERVICE`, default omni-stt-7b; tag `GPU_TAG`, default `krama-gpu`), min 0 / max 1:

```
PROJECT=lithos-talk ./deploy.sh build
PROJECT=lithos-talk TAG=<the image tag> ./deploy.sh gpu-tag     # tag krama-gpu on omni-stt-7b
```

`gpu-tag` uses `--update-env-vars` on top of omni-stt-7b's template and leaves `--set-tags` and traffic alone, but
any `gcloud run deploy` makes its revision the service's template. Put it back afterwards: deploy the previous
template's image with `--no-traffic`, no tag, reversing the variables (`--update-env-vars STT_MAX_CONNECTIONS=<old>
--remove-env-vars KRAMA_ENGINE,KRAMA_GPU_MEM_GB --concurrency <old>`), and compare `gcloud run services describe
--format export` before and after. (`services replace` needs the Cloud Resource Manager API, off in lithos-talk.)

Lithos's CPU service `krama-stt` stays deployed as it is until the GPU has carried a real Sunday; this script no
longer builds its image.

## Measured 2026-12-14 (omni-stt-7b tag `krama-gpu`, revision 00047-vuy, no traffic; 1x L4, 4 vCPU, 16 GiB, us-east4)

N streams at once, each a different 120 s stretch of the six local Khmer church talks (100 s apart), replayed in
real time from a Mac in Massachusetts, all started together (`bench.py --streams N --spacing 100 --info`; no audio
or text is written). Lags are in seconds:
- **committed**: arrival minus the end of the committed characters' audio. This includes the 0.5 s hold.
- **final**: arrival minus the utterance's end. This includes the 0.5 s pause that ends it.

GPU and CPU are means over the run from `/info` (nvidia-smi, the process's CPU seconds).

| Streams | Committed p50 / p90 | Final p50 / p90 | Pass mean / batch mean (max) | GPU util mean | CPU cores | Errors |
|---|---|---|---|---|---|---|
| CPU krama, 1 (retired; 12-11) | 1.23 / 1.80 | 2.12 / 3.06 | 0.80 s decode | - | ~2 of 4 | - |
| 1 | **0.57 / 0.74** | **0.41 / 0.87** | 15 ms / 1.0 (1) | 2% | 0.05 | 0 |
| 4 | 0.57 / 0.73 | 0.41 / 0.91 | 16 ms / 1.0 (3) | 12% | 0.18 | 0 |
| 8 | 0.57 / 0.72 | 0.43 / 0.96 | 16 ms / 1.0 (5) | 23% | 0.35 | 0 |
| 16 | 0.63 / 0.86 | 0.47 / 1.03 | 19 ms / 1.3 (10) | 42% | 0.66 | 0 |
| **24** | **0.58 / 0.75** | **0.46 / 1.00** | 24 ms / 1.6 (13) | **66%** | 1.0 | 0 |
| 32 | 0.92 / 1.10 | 0.93 / 1.37 | 153 ms / 8.9 (16) | 94% | 1.4 | 0 |

- **24 live Khmer streams per L4** at the one-stream lag; 32 is the edge (the GPU saturates, passes back up into
  batches of 9-16, lag +0.35 s, still under the CPU engine's one stream). A decode takes 15-25 ms, against 0.8 s on
  Cloud Run CPU, so no tick is skipped.
- GPU memory 3.35 GB in all (torch reserved 2.7 GB, peak allocated 2.5 GB at batch 16 x 12.5 s, plus the CUDA
  context); it never grew during the runs. Hello 0.13-0.42 s warm.
- **Hearing unchanged.** 30 FLEURS km sentences through `/listen` (`hyp` = joined finals; CER without spaces and
  punctuation): GPU bf16 **10.75%**, the retired CPU INT8 engine 10.91%, PyTorch fp32 on a Mac 10.86%. 21 of 30 texts
  identical to INT8; the rest differ by 1-2 clusters either way.
- **Cold start 28 s** from zero instances to the first answer (`/info` from the Mac, 2026-12-14 19:44 UTC: model
  load 19.4 s, then warm-up and the 20 graphs); 34.5 s on the instance's own clock at its first start. Live
  Translation waits 40 s for a hello and wakes the GPU when the app and a room start, so a cold start no longer hands
  the opening to Chirp 3.
- **Cost** at list price (L4 + 4 vCPU + 16 GiB instance-based, us-east4: $1.0465/h while up, $0 at min 0 after the
  idle tail): **$0.044 per Khmer stream-hour at 24 streams**, $0.065 at 16, $0.13 at 8, $1.05 for one stream alone.
  The retired CPU engine cost $0.38 per stream-hour at any load.
- **Sharing an L4 with Fatiman** (not built): Fatiman's batched engine uses 3.7 GB at 16 slots and krama 3.35 GB,
  about 7 GB of the L4's 22.5 GB, so memory allows both. Compute was not tested together: both are GPU-bound near
  their edges (Fatiman 16 streams ~90%, krama 24 streams 66%), so each would need its stream cap lowered.

## Cloud Run's 60-minute cap

A request ends at 60 minutes (`--timeout 3600`). The app's client (live-translation
`src/main/providers/krama.ts`) opens a new socket at a final after 50 minutes, or after 57 minutes even mid-
utterance. It sends `{"type":"end"}` to the old socket, which finishes what it heard. If a socket drops, the
client reconnects and replays the audio from the last final. `bench.py --drop-at` tests this: a 723 s run on 2026-12-11
(the retired CPU engine; the protocol is the same) reconnected at 300 s and lost nothing.
