# lowres-gpu: the low-resource languages' hearing on one L4

One Cloud Run service on one NVIDIA L4, scaled to zero, hosts the hearing engines a church needs for its
low-resource languages, each in its own process behind one port (`lowres.py`):

| Engine | Server | Hears | Protocol |
|---|---|---|---|
| `omni` | `services/omni-stt/server.py`, card `omniASR_LLM_300M` (stock) | Haitian Creole (and omni-stt's other languages) | `/listen?langs=...`, `/speak`, `/mic` |
| `omni-church` | the same server, card `omniASR_LLM_300M_gc` (church-trained; private image only) | the same | `/listen?langs=...` |
| `krama` | `services/krama-stt/server.py` (batched bf16) | Khmer | `/listen?lang=km` |
| `lao` | `services/lao-stt/server.py`, `LAO_ENGINE=batch` (onnxruntime-gpu), stock weights | Lao | `/listen?lang=lo` |
| `lao-church` | the same, church-trained weights (church-b; private image only) | Lao | `/listen?lang=lo` |
| `fatiman` | `services/fatiman-tts/server.py`, batched + CUDA graphs, stock voices `female6` and `man2` only | speaks Haitian Creole | `/speak` |

Why one GPU: at today's volume one L4 (about $1.05 an hour while up) carries all of them, where one L4 per
language would idle most of the time. Throughput is shared, so an engine that regularly carries about 15 or more
streams gets its own service ("Splitting an engine out").

**Deployed (owner, 2026-12-14): `ENGINES=krama,lao,lao-church`**, from the slim image (`Dockerfile.slim`).
Omnilingual stays on omni-stt for now: two Omnilingual processes on one L4 time-slice rather than batch (Haitian lag
3.8-4.7 s p50 at 4+4 streams against 1.15 s alone; live-translation `~/dev/audits/2026-12-14-shared-gpu.md`). It
remains available here behind `ENGINES` on the omni-based image.

Lao rides along: the managed server keeps lao-stt's CPU service as Lao's first path and sends a Lao stream here only
when this GPU is already up for krama or the CPU would have to scale out (lithos-server `laogpu.ts`); Lao alone does
not wake it.

**Fatiman (proposed, revision with tag `fatiman`): `ENGINES=krama,lao,lao-church,fatiman`.** Fatiman-TTS-v2 speaks
managed rooms' Haitian Creole only while this GPU is already awake for krama or Lao (lithos-server `fatimangpu.ts`);
a voice never wakes it, and otherwise Haitian keeps ElevenLabs. It starts with the others: measured, that costs
krama's and Lao's cold start nothing (`LOWRES_AFTER=fatiman` would start it late). Measurements: "Fatiman" below.

## Clients point here unchanged

The router reads what a WebSocket asks for:

- `/listen?lang=<code>` (krama-stt's protocol): the engine that hears `<code>`: `km` krama, `lo` one of the two Lao
  engines (below). A `lang=` nobody here hears is closed 4400.
- `/speak`: the first engine in `ENGINES` that speaks: `fatiman` when it runs, else `omni`.
- Anything else (`/listen?langs=ht&transcribe=ht`, ...): an Omnilingual variant, chosen per connection.

The token, the subprotocols and the close codes pass through unchanged: each engine checks the token itself with
omni-stt's secrets (`STT_TOKEN`, `STT_SIGNING_KEY`, `STT_TOKEN_NONPROFIT`), and a full engine's 4429 reaches the
client as sent.

### Which Omnilingual variant

- A signed token (the managed server's, `STT_SIGNING_KEY`) may carry `"omni": "church"` or `"omni": "stock"`.
  The managed server sets it from a church's `church_models` admin switch. The router checks the signature,
  expiry and audience itself (`stack_auth.signed_claims`) before it reads the claim.
- `"church"` reaches `omni-church`. Any other value is stock.
- A token without the claim (the static tokens, an older issuer) gets `LOWRES_OMNI_DEFAULT`, stock unless set.
  Set it to `church` only on a deployment whose claim-less tokens are the church's own (the way the church tag of
  omni-stt is used today).
- Nothing else picks the church card: not the URL, not a query parameter, not an unsigned or forged token.
- With only stock loaded, a church claim gets stock. With only `omni-church` loaded, a stock connection is closed
  4403.

### Which Lao weights

The same rule with the claim `"lao"`: `"lao": "church"` in a valid signed token reaches `lao-church` (church-b,
with church-b-bp14's decoding: blank penalty 1,3,14); anything else, or no claim, reaches `lao` (stock weights with
stock-fixed's decoding: penalty 1,3,14, greedy final), exactly lao-stt's two CPU revisions. The managed server sets
the claim from the church's `church_models` switch. Both Lao engines together take `LOWRES_LAO_STREAMS` (24)
streams; past that a Lao socket is closed 4429, as a full engine closes it, and the client hears elsewhere.

## Endpoints

- `GET /health?engine=krama` (also `/health/krama`, and `/health?lang=km` for the engine that hears `km`): 200 once
  that engine can hear. **What a client of one engine should probe**: another engine still loading never delays
  it. A plain krama-stt ignores the query, so the same probe works against an engine's own service.
- `GET /health`: 200 once every engine in `ENGINES` is up and answers its own `/health`.
- Either, while an engine it waits for is loading, is held until it is ready (`LOWRES_HOLD_S`, 90 s), then 503
  `warming: <engines>`. `?wait=0` answers at once instead.
- `GET /info`: `omni`'s own `/info` (what omni's clients read), plus a `lowres` block: the engines, which are
  ready (`ready`, `up_s`), their own `/info`, live connections per engine, Omnilingual connections per variant,
  and the container's GPU, CPU and memory use. Never held. `/info?engine=krama` is one engine's own `/info`,
  unchanged (held while it loads).
- `GET /mic`: omni's microphone test page.

If any engine exits, or is not up within `LOWRES_WAIT_S`, the others are stopped and the container exits
non-zero, and Cloud Run starts a new one.

## Cold start

The router opens port 8080 as soon as it starts (0.1 s), so Cloud Run's TCP startup probe passes at once and
requests reach the instance from its first second. Each engine is served as soon as **it** answers its own
`/health`; a request (a probe or a WebSocket) for an engine still loading is held until it is ready, as Cloud Run
held requests while the port was closed. A held WebSocket is open but gets no hello until its engine is up; past
`LOWRES_HOLD_S` it is closed 1013 (try again later). The clients' own waits (the managed server's 45 s, the
app's 40 s) end first, and both fall back to Google Chirp 3 for Khmer meanwhile.

krama's start is also shorter: its 20 CUDA graphs are captured after it is ready (`KRAMA_GRAPH_LAZY`, krama-stt's
README), and the slim image is a fraction of the omni-based one and sits in the service's own region.

Measured from a Mac (2026-12-14), time from the first request:

| Revision | Engines | Situation | Lao ready | krama ready |
|---|---|---|---|---|
| 00001 (old router) | omni, omni-church, krama | scaled to zero | – | 46.2 s (every engine) |
| 00002 (old image) | krama | scaled to zero, image cached | – | 22.6 s |
| 00003 (slim) | krama | scaled to zero | – | 18.8 s (WebSocket hello) |
| 00006 (slim) | krama, lao, lao-church | a deploy's first start | 17.7 s* | 27.0 s* |
| 00006 (slim) | krama, lao, lao-church | scaled to zero | **11.1 s** | **18.9 s** |

\* from the router's start. The port answers at about 2.6 s; `/health?engine=lao` answers at 11.1 s while krama is
still loading (`/health?engine=krama&wait=0` at 8 s: 503 "warming: krama"). An uncached host (the image streamed
from the registry for the first time) adds about 15 s: krama alone took 32.5 s on 00003 that way.

## Configuration

- `ENGINES`: `omni,krama` by default in `lowres.py` (stock only: a public image), `krama,lao,lao-church` in
  `Dockerfile.slim` and `deploy.sh`.
- `<ENGINE>__<NAME>` (two underscores; `omni-church` is `OMNI_CHURCH__`) reaches one engine only, as `<NAME>`:
  `KRAMA__STT_MAX_CONNECTIONS=16`, `OMNI_CHURCH__OMNI_CARD=omniASR_LLM_300M_gc`. Everything else reaches every
  engine. An engine's own defaults (its card; `STT_SERVE=listen` for `omni-church`) sit between the two.
- `LOWRES_OMNI_DEFAULT` (`stock`), `LOWRES_LAO_STREAMS` (24), `LOWRES_WAIT_S` (600), `LOWRES_HOLD_S` (90),
  `PORT` (8080).

## Build and deploy

Without Omnilingual (today: `ENGINES=krama,lao,lao-church`):

```sh
export PROJECT=lithos-talk
export LAO_IMAGE=<lao-stt's GPU image, stock weights, by digest>             # services/lao-stt: GPU=1 ./deploy.sh build
export LAO_CHURCH_IMAGE=<lao-stt's GPU image, church-b weights, by digest>  # GPU=1 VARIANT=church-b ./deploy.sh build
./deploy.sh build-slim   # Cloud Build in us-east4 -> us-east4-docker.pkg.dev/lithos-talk/omni-stt/lowres-gpu:<commit>-slim
IMAGE=<the built image, by digest> ./deploy.sh deploy
```

The slim build takes only the two Lao images' exported ONNX model directories and Silero; the Lao code is this
checkout's. The church-b weights stay in the private registry: both Lao images and the result must be Artifact
Registry images (a public registry is refused).

With Omnilingual (`ENGINES=omni,omni-church,krama` or a subset):

```sh
export PROJECT=lithos-talk BASE_IMAGE=<an omni-stt image with the church card, by digest>
./deploy.sh build     # Cloud Build -> lowres-gpu:<commit> in BASE_IMAGE's own (private) registry
ENGINES=omni,omni-church,krama IMAGE=<the built image, by digest> ./deploy.sh deploy
```

- Clients use the service's **main URL** (`https://lowres-gpu-989259374398.us-east4.run.app`), which serves the
  revision traffic is pinned to. `deploy` moves the `shared` tag to each new revision with no traffic, for
  testing; once it passes, move the main URL with `gcloud run services update-traffic lowres-gpu
  --to-revisions <revision>=100` (never `--set-tags`).

- The image is layered on an omni-stt image, as omni-stt's `Dockerfile.voices` is. The church card's weights
  stay in the private registry they are already in. A public registry is refused. A public, stock-only build is
  a stock omni-stt base with `ENGINES=omni,krama`.
- krama runs in its own virtual environment on top of the image's torch, because it needs transformers 5 and
  omni's voices were checked with the image's own.
- `deploy` makes one revision with no traffic, tagged `REVISION_TAG` (`shared`), min 0 / max 1 on one L4. The
  first deploy creates the service and its main URL goes to that revision (a service must route somewhere).
  Tags are only ever added with `--tag`.

## Sizing

Without Omnilingual: 4 vCPU, 16 GiB (the instance the managed server's `krama-gpu` and `lao-gpu` prices assume,
$1.0465 an hour), 24 krama streams (measured alone: committed lag 0.58/0.75 s p50/p90 at 24), krama's CUDA memory
capped at 6 GB, and 24 Lao streams over both Lao engines.

krama and Lao together on 4 vCPU / 16 GiB (revision 00006, 2026-12-14; 120 s real-time replays of local church
talks from a Mac, both languages at once; lag p50/p90 in seconds; CPU is the whole container's):

| Streams | krama committed | krama finals | Lao committed | Lao finals | CPU cores | GPU util mean (max) | GPU memory |
|---|---|---|---|---|---|---|---|
| krama 1 alone | 0.56/0.74 | 0.42/0.92 | – | – | – | – | – |
| 4 + 4 | 0.59/0.77 | 0.44/0.86 | 0.19/0.57 | 0.44/0.52 | 0.4 | 11% (62) | 9.9 GB |
| 8 + 8 | 0.60/0.77 | 0.44/0.91 | 0.23/0.61 | 0.48/0.59 | 0.8 | 29% (76) | 9.9 GB |
| 16 + 16 | 0.59/0.77 | 0.44/0.96 | 0.27/0.66 | 0.51/0.66 | 1.8 | 56% (99) | 10.0 GB |

Neither language slows the other: krama's lag at 16+16 is its lag alone, and Lao's stays at the batch engine's own
(0.68/1.05 s at 48 alone). CPU is the limit to watch: at 1.8 cores for 16+16 the full 24+24 should sit near 2.7 of
the 4. GPU memory with all three engines loaded: about 9.3 GB idle, 10 GB loaded, of 22.5.

Lao text is unchanged by the move: FLEURS lo through `lao` matches lao-stt's CPU engine 173/173 finals and every
committed message; through `lao-church` (the signed claim) it matches the live CPU church-b revision 172/172 finals
and the committed text of every utterance (the CPU groups some into fewer messages). With Omnilingual: 6 vCPU, 24 GiB, 12 streams per Omnilingual engine, 8 `/speak` sockets. `--concurrency` is
the sum over `ENGINES` plus 8, so a full engine answers with its own 4429 and not Cloud Run's 429. The measurements are in the audit (live-translation
`~/dev/audits/2026-12-14-shared-gpu.md`).

## Fatiman

Engine `fatiman`: `services/fatiman-tts` (its README), in its own venv (numpy 2, beside krama's numpy 1). The batched
engine uses `FATIMAN_STREAMS` (12, in `deploy.sh`) for both its slots and its socket cap. Past the cap, a `/speak`
socket is closed with 4429 and the managed server's ElevenLabs speaks.

Licence: Fatiman-TTS-v2 by jsbeaudry, based on Pocket TTS by Kyutai, both CC-BY-4.0. The credit is in
[services/fatiman-tts/README.md](../fatiman-tts/README.md#licence), in the image (`/opt/fatiman/LICENSE.model.txt`) and in
`/info`.

The 4 vCPU / 16 GiB above did not need to change: all four engines loaded take 13.1 GB of GPU memory (of 22.5) and
about 9 GB of RAM. Revision 00008 (2026-12-15) was measured from a Mac with 120 s real-time replays (as above) plus
`--tts-streams`. Each TTS stream speaks the 9 made-up sentences back to back for the whole run, voices alternating,
which is far busier than a room. Lag is p50/p90 in seconds:

| Streams km + lo + TTS | krama committed | krama finals | Lao committed | Lao finals | TTS first audio p50/p90/max | TTS RTF worst stream (sentence) | CPU cores | GPU util mean |
|---|---|---|---|---|---|---|---|---|
| 8 + 8 + 0 | 0.59/0.76 | 0.46/0.92 | 0.16/0.50 | 0.48/1.02 | – | – | 0.9 | 27% |
| 4 + 4 + 4 | 0.62/0.82 | 0.48/0.96 | 0.19/0.55 | 0.46/1.05 | 0.10/0.14/0.20 | 0.23 (0.26) | 1.8 | 97% |
| 8 + 8 + 8 | 0.62/0.80 | 0.49/0.95 | 0.26/0.57 | 0.59/1.07 | 0.14/0.20/0.34 | 0.43 (0.48) | 2.6 | 98% |
| 8 + 8 + 12 | 0.62/0.80 | 0.49/0.93 | 0.27/0.61 | 0.63/1.10 | 0.19/0.28/0.49 | 0.57 (0.66) | 2.6 | 97% |

- krama barely notices Fatiman: committed lag is +0.03-0.04 s. Lao's is +0.1 s: its batch shares the GPU with
  Fatiman's steps, which run whenever a sentence is being spoken. No errors at any load.
- Fatiman runs about 1.5x slower than alone on an L4 (#130's `fatiman-batch`: RTF 0.28 at 8 streams and 0.36 at
  12; first audio p90 126 and 199 ms). It stays far inside real time at 12. Its pace is unchanged by load: female6
  76 and man2 94 ms per character, including pauses, at 4, 8 and 12 streams. The sampled audio has no clipping
  (peaks 18-26k of 32k).
- 12 is the cap. 16 would also stay inside real time (#130: 0.49 alone), but at 12 continuous streams the GPU is
  already ~97% busy, and krama and Lao come first.

Cold start, each engine from the first request after the revision scaled to zero, with `LOWRES_AFTER=fatiman`
(lazy) and without it (eager):

| Revision | Fatiman starts | Lao ready | krama ready | Fatiman first audio |
|---|---|---|---|---|
| 00008 | after the others (lazy) | 12.9 s, 14.4 s | 20.5 s, 22.2 s | 35.6 s, 37.4 s |
| 00009 | with the others (eager) | 14.3 s, 14.3 s | 22.4 s, 21.9 s | 21.0 s, 20.8 s |
| 00006 (no Fatiman, above) | – | 11.1 s | 18.9 s | – |

Two runs each, from zero after 16 idle minutes. Eager costs krama and Lao nothing measurable: the router's own
`up_s` has krama at 17.2-17.5 s both ways. Both are well inside the managed server's 45 s and the app's 40 s
waits. Eager makes Fatiman ready about 15 s sooner, so it is the default. Against 00006, krama and Lao start about
2-3 s later with Fatiman's image: a bigger image, and a fourth process at start. `/speak` on a cold instance waits
for Fatiman like any engine, but the managed server never sends it there cold.

## Splitting an engine out

When one engine regularly carries about 15 or more streams, give it its own service:

1. Deploy the same image as a new service with `ENGINES=<that engine>`.
2. Point that language's clients at it.
3. Drop the engine from this service's `ENGINES`.

No code changes.

## Another engine

FastConformer Lao was added this way:

1. Entries in `ENGINE_SPECS` (`lowres.py`): its command, directory, port and `lang=` codes; for a variant pair, a
   `variant` on each and the `claim` that picks one; a `group` for one cap over several engines.
2. Its server, packages and models in `Dockerfile.slim` (its own venv: onnxruntime-gpu's CUDA libraries beside
   krama's torch), staged by `deploy.sh`.
3. Its name in `ENGINES`; its cap in `deploy.sh` (and `--concurrency`).

Its clients probe `/health?engine=<name>`. The managed server books every stream on this GPU as a share of it (one
count for all engines; lithos-server `sharedgpu.ts`).

## Bench

`bench.py` replays Haitian Creole (stock and church-trained) and Khmer together, in real time, and reads the GPU,
CPU and memory from `/info`. It writes lengths and times only, unless `--ht-texts` names a local file for a
hearing check. Church audio and text never leave the machine it runs on.

```sh
STT_TOKEN=... STT_SIGNING_KEY=... python3 bench.py https://<tag>---lowres-gpu-...run.app out.json \
  --ht HT.16.raw --ht-streams 4 --htc-streams 4 --ht-spacing 40 --km KM.24.raw --km-streams 4
```
