# lowres-gpu: the low-resource languages' hearing on one L4

One Cloud Run service on one NVIDIA L4, scaled to zero, hosts the hearing engines a church needs for its
low-resource languages, each in its own process behind one port (`lowres.py`):

| Engine | Server | Hears | Protocol |
|---|---|---|---|
| `omni` | `services/omni-stt/server.py`, card `omniASR_LLM_300M` (stock) | Haitian Creole (and omni-stt's other languages) | `/listen?langs=...`, `/speak`, `/mic` |
| `omni-church` | the same server, card `omniASR_LLM_300M_gc` (church-trained; private image only) | the same | `/listen?langs=...` |
| `krama` | `services/krama-stt/server.py` (batched bf16) | Khmer | `/listen?lang=km` |

Why one GPU: at today's volume one L4 (about $1.05 an hour while up) carries all of them, where one L4 per
language would idle most of the time. Throughput is shared, so an engine that regularly carries about 15 or more
streams gets its own service ("Splitting an engine out").

## Clients point here unchanged

The router reads what a WebSocket asks for:

- `/listen?lang=<code>` (krama-stt's protocol): the engine that hears `<code>`. Today `km` goes to krama. A
  `lang=` nobody here hears is closed 4400.
- `/speak`: `omni` (the voices load there only).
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

## Endpoints

- `GET /health`: 200 only while every engine answers its own `/health`. The port opens only once every engine is
  up, so Cloud Run's startup probe passes when the whole service can hear.
- `GET /info`: `omni`'s own `/info` (what omni's clients read), plus a `lowres` block: the engines, their own
  `/info`, live connections per engine, Omnilingual connections per variant, and the container's GPU, CPU and
  memory use. `/info?engine=krama` is one engine's own `/info`, unchanged.
- `GET /mic`: omni's microphone test page.

If any engine exits, the others are stopped and the container exits non-zero, and Cloud Run starts a new one.

## Configuration

- `ENGINES`: `omni,krama` by default (stock only: a public image). `deploy.sh` deploys
  `omni,omni-church,krama`.
- `<ENGINE>__<NAME>` (two underscores; `omni-church` is `OMNI_CHURCH__`) reaches one engine only, as `<NAME>`:
  `KRAMA__STT_MAX_CONNECTIONS=16`, `OMNI_CHURCH__OMNI_CARD=omniASR_LLM_300M_gc`. Everything else reaches every
  engine. An engine's own defaults (its card; `STT_SERVE=listen` for `omni-church`) sit between the two.
- `LOWRES_OMNI_DEFAULT` (`stock`), `LOWRES_WAIT_S` (600), `PORT` (8080).

## Build and deploy

```sh
export PROJECT=lithos-talk BASE_IMAGE=<an omni-stt image with the church card, by digest>
./deploy.sh build     # Cloud Build -> lowres-gpu:<commit> in BASE_IMAGE's own (private) registry
IMAGE=<the built image, by digest> ./deploy.sh deploy
```

- The image is layered on an omni-stt image, as omni-stt's `Dockerfile.voices` is. The church card's weights
  stay in the private registry they are already in. A public registry is refused. A public, stock-only build is
  a stock omni-stt base with `ENGINES=omni,krama`.
- krama runs in its own virtual environment on top of the image's torch, because it needs transformers 5 and
  omni's voices were checked with the image's own.
- `deploy` makes one revision with no traffic, tagged `REVISION_TAG` (`shared`), min 0 / max 1 on one L4. The
  first deploy creates the service and its main URL goes to that revision (a service must route somewhere).
  Tags are only ever added with `--tag`.

## Sizing

The defaults are 6 vCPU, 24 GiB, 12 streams per Omnilingual engine, 8 `/speak` sockets, 16 krama streams and
krama's CUDA memory capped at 6 GB. `--concurrency` is their sum plus 8, so a full engine answers with its own
4429 and not Cloud Run's 429. The measurements are in the audit (live-translation
`~/dev/audits/2026-12-14-shared-gpu.md`).

## Splitting an engine out

When one engine regularly carries about 15 or more streams, give it its own service:

1. Deploy the same image as a new service with `ENGINES=<that engine>`.
2. Point that language's clients at it.
3. Drop the engine from this service's `ENGINES`.

No code changes.

## A third engine (FastConformer Lao)

`services/lao-stt` already speaks krama-stt's protocol (`/listen?lang=lo&rate=16000`) and the same tokens. To
add it:

1. Add `"lao": {"port": 8084, "cmd": [...], "dir": "/opt/lao", "langs": ("lo",)}` to `ENGINE_SPECS` in
   `lowres.py`.
2. Install its server, packages and models in the `Dockerfile` (its own venv if its packages clash), and stage
   them in `deploy.sh`.
3. Add `lao` to `ENGINES`, with `LAO__STT_MAX_CONNECTIONS` for its cap.

A Lao variant pair (stock and church-trained) would follow `omni-church`'s pattern: a `variant` on the spec and
a claim to choose it.

## Bench

`bench.py` replays Haitian Creole (stock and church-trained) and Khmer together, in real time, and reads the GPU,
CPU and memory from `/info`. It writes lengths and times only, unless `--ht-texts` names a local file for a
hearing check. Church audio and text never leave the machine it runs on.

```sh
STT_TOKEN=... STT_SIGNING_KEY=... python3 bench.py https://<tag>---lowres-gpu-...run.app out.json \
  --ht HT.16.raw --ht-streams 4 --htc-streams 4 --ht-spacing 40 --km KM.24.raw --km-streams 4
```
