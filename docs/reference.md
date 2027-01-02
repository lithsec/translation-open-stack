# Reference

Everything an operator can set, run or check, in one place. For how to do a
task step by step, see the [user guide](user-guide.md); for licences,
[licences.md](licences.md); for the wire protocol, [protocol.md](dev/protocol.md).

**Contents**

- [Environment variables](#environment-variables)
- [languages.toml](#languagestoml)
- [Command line](#command-line)
- [Access, rooms and limits](#access-rooms-and-limits)
- [The models, stage by stage](#the-models-stage-by-stage)
- [Pins and the supply chain](#pins-and-the-supply-chain)
- [The Docker image](#the-docker-image)
- [The volume](#the-volume)
- [Repository layout and tests](#repository-layout-and-tests)

## Environment variables

Set these in `.env` (Docker: every line reaches the container) or in the pod's
environment (RunPod).

### Access

| Variable | Default | Meaning |
|---|---|---|
| `STACK_TOKEN` | unset | Static access token clients send as `Authorization: Bearer <token>` (subject `static`). RunPod also reads `/workspace/.stack-token`. |
| `STACK_SIGNING_KEY` | unset | Key for short-lived signed tokens issued by a launcher ([Signed tokens](#signed-tokens)). RunPod also reads `/workspace/.stack-signing-key`. |
| `STACK_OPEN` | `0` | Docker only: `1` = run with no credential (a private LAN only). RunPod always requires one. |
| `STACK_ACCEPT_LEGACY_TOKENS` | `0` | `1` = also accept signed tokens without an `aud` claim (issued before audiences existed). For a transition only; a `pod:` subject is refused even then. |
| `STACK_REPORT_URL` | unset | RunPod only: where the pod POSTs "ready" or "failed", signed with audience `report`. No default: unset (and no `/workspace/.stack-report-url` file) means no report and nothing leaves the pod. Set but empty also means no report. Needs `STACK_SIGNING_KEY`. |

### Languages, edition and models

| Variable | Default | Meaning |
|---|---|---|
| `LANGS` | all 25 | Languages people listen in (voices are fetched for these). |
| `SRCS` | all 25 | Languages people may speak. |
| `EDITION` | `nonprofit` | `nonprofit`, `commercial` or `both` ([licences.md §2](licences.md#2-editions-what-edition-changes); `both`: each connection is translated and voiced by its token's edition, [user guide](user-guide.md#one-server-for-both-editions)). |
| `COMMERCIAL_ALLOW_UNCLEAR` | unset | `1` = admit every ❓ item in commercial at once, with a loud warning at start-up and in `check`. Prefer `[licence_review]`. |
| `LLMMT` | `auto` | RunPod start (`scripts/start-llmmt.sh`): `auto` = start Gemma 4 31B in vLLM on :8101 when a GPU has room beside the stack (one card of 80 GB+, or 96 GB+ with `OMNI_LARGE=1`; or the last of several cards); `gemma`, `milmmt` or `gemma,milmmt` = those without the check; `0` = none. With `EDITION=commercial`, Gemma only: `milmmt` is skipped (MiLMMT-46 is under the Gemma terms, left out of commercial). Also `LLMMT_LOG` (`/workspace/logs/<pod id>/llmmt.log` on RunPod), `VLLM_VENV` (`/opt/vllm-venv` in the image, else `/workspace/vllm-venv`), `GEMMA_GB` (`32`; with fp8 `49`, or what the card has left down to `44`), `GEMMA_MAX_LEN` (`8192` tokens, the longest request with its answer: a prompt pack may be 32,000 characters). With `STACK_UNTRUSTED_VOLUME=1` or `STACK_DOWNLOAD=1`, a vLLM that dies or is not up after `LLMMT_START_S` (`1200`) seconds is started again, `LLMMT_TRIES` (`4`) times in all, with the memory that is free; `GET /status` says how it went ([protocol](dev/protocol.md#connect)). |
| `GEMMA_QUANT` | `w4` | Gemma 4's weights: `w4` (4-bit), `fp8` (8-bit, [below](#translators-per-direction)), or `auto`: fp8 where it has room and 4 GB stay free, else w4, else none. |
| `HYMT` | `auto` | Hy-MT2: `auto` = loaded, except when the RunPod start chooses Gemma's 8-bit weights: then Gemma takes its directions, into and out of each language, MADLAD stands in until Gemma answers and when it stops, and about 8 GB of GPU memory is free for Gemma. `1` = always loaded; `0` = never. Without it `/health` waits for the Gemma this start is starting, `STACK_GEMMA_WAIT_S` (`600`) seconds at most. |
| `LLMMT_HEALTH` | `1` | `0` = don't check the `llmmt` servers; treat every one as up. |
| `LLMMT_WORKERS` | `64` | Concurrent requests to the `llmmt` servers. |
| `MADLAD` | `7b` | `3b` = the smaller fallback translator, for a 32 GB card (`[models.madlad3b]`). |
| `STACK_CONFIG` | `languages.toml` at the repository root | Another model file (languages and `[models]`). |
| `STACK_PROFILE` | unset | A hardware profile: `profiles/<name>.toml`, or a path ([Profiles](#profiles-and-devices)). |
| `STACK_DEVICES` | unset | Per-model devices, winning over `[devices]` and the profile: `whisper=cuda:1,hymt=cuda:0`. |
| `STACK_ENGINES_PATH` | unset | Directories (`:`-separated) of extra engine files ([adding-an-engine.md](dev/adding-an-engine.md)). |

### VoxCPM2 and eSpeak NG

| Variable | Default | Meaning |
|---|---|---|
| `VOXCPM` | `1` | `0` = don't start the VoxCPM2 voice service (its languages fall back). |
| `VOXCPM_REV` | `[models.voxcpm]` revision | VoxCPM2 revision; wins over `languages.toml`. |
| `VOXCPM_LANGS` | from `languages.toml` (`voxcpm = true` for the edition) | Languages VoxCPM2 speaks. |
| `VOXCPM_INSTANCES` | `auto` (commercial), `1` (nonprofit) | VoxCPM2 services to start: `auto` = one on the main GPU plus one on each other GPU with ≥ 10 GB, a number, or `0` = none. |
| `VOXCPM_GPUS` | unset | Exactly these GPUs, in order, one instance each (`0,1`); a number in `VOXCPM_INSTANCES` then takes the first n. Two on one GPU only split its batch. |
| `FATIMAN` | `1` | `0` = don't start Fatiman-TTS-v2, Haitian Creole's first voice (Coqui OpenBible / MMS speak instead). Started only when `ht` is served and `scripts/prepare-fatiman.sh` has installed it. |
| `FATIMAN_PORT` | `8799` | Port of the Fatiman service (local only; the server reaches it with a token made at each start). |
| `FATIMAN_VOICES` | `female6,man2` | Stock voices the service loads; `fatiman = "..."` in `[ht]` picks one. |
| `LIVE_STT` | `1` | `0` = start neither live recogniser (krama, FastConformer Lao); simultaneous Khmer and Lao rooms then use Omnilingual's turns. Installed by `scripts/prepare-live-stt.sh` (FastConformer Lao needs `HF_TOKEN`: its repo is gated). |
| `KRAMA` | `auto` | krama, Khmer's live recogniser (GPU, its own venv): `auto` = on in nonprofit, off in commercial (licence unclear); `1` = on (commercial: also add `"krama"` to `[licence_review]`); `0` = off. `KRAMA_PORT` 8797, `KRAMA_GPU_MEM_GB` 4. |
| `FCLAO` | `1` | FastConformer Lao, Lao's live recogniser (CPU, the stack's Python): `0` = off. `FCLAO_PORT` 8798, `FCLAO_DIR` the export. |
| `LIVE_STT_RETRY_S` | `30` | After a live recogniser fails or is full, how long a room hears with its own turns before trying it again. |
| `NEMOTRON` | `0` | `1` = start Nemotron Speech Streaming for English (GPU, in krama's venv): in rooms of the policy `alignatt` whose source is set to `en`, its words come first and Whisper hears each turn once, at its end (`services/nemotron-stt`, a trial). When it fails, Whisper's passes take over. Install with `NEMOTRON=1 bash scripts/prepare-live-stt.sh`. |
| `NEMOTRON_DELAY_MS`, `NEMOTRON_STREAMS` | `160`, `8` | How much sound it waits for before it writes (80, 160, 560 or 1120 ms), and how many rooms it hears at once; the next ones use Whisper's passes. `NEMOTRON_PORT` 8796, `NEMOTRON_DIR` the model, `NEMOTRON_LOG`. |
| `NEMOTRON_STOPS_S` | `0` | Seconds between passes of Whisper over the turn so far, only for its full stops: where both heard the same words, they are put on Nemotron's, which has few. `0` = none. A trial (2.7): about a third of those it adds stand where the speaker's text has no sentence end. |
| `VOXCPM_MAX_INSTANCES` | `4` | Most instances `auto` starts. |
| `VOXCPM_BATCH` | `16` | Sentences one instance decodes at once (nano-vllm-voxcpm). It says so on `/health` (`X-Max-Inflight`), the server sends it that many, and it answers "busy" rather than queue past them, so the server does the queueing. |
| `VOXCPM_MAX_INFLIGHT` | unset | Caps the sentences the server sends each instance; unset, each instance's own `/health` number. |
| `VOXCPM_KV_BLOCKS`, `VOXCPM_MAX_LEN` | batch × 4096 tokens / 256, `4096` | The instance's fixed cache: nano-vllm's own sizing does not see the other processes on the GPU. |
| `VOXCPM_QUEUE_S` | `2` | How long a sentence waits for a free instance before the next voice in its chain (eSpeak NG) speaks it. |
| `VOXCPM_WAIT_S` | `15` | The same for a language with no voice after VoxCPM2 (km lo tl in commercial), before it is text only. |
| `VOXCPM_RETRY_S` | `15` | An unreachable instance is skipped this long, then tried again. |
| `VOXCPM_START_WAIT_S` | `600` | At start, how long the server waits for its VoxCPM2 services (counted from its own start). They load alongside the server's other models; the wait comes after those and before warm-up and "ready". A local service whose process has exited is given up on at once. |
| `VOXCPM_TIMEOUT_S` | `30` | Connect/read timeout for one request to an instance. |
| `VOXCPM_STATS_S` | `60` | Most frequent `VoxCPM2 stats` log line (per instance: served, peak in flight, errors; overflow), while there is traffic. |
| `VOXCPM_VENV` | `/workspace/venv_voxcpm` (`/opt/venv_voxcpm` in the image) | VoxCPM2's own virtualenv. |
| `VOXCPM_LOG` | `/workspace/logs/<pod id>/voxcpm.log` on RunPod, else `/workspace/voxcpm.log` | Log of the first instance; the others log to `voxcpm-<port>.log` beside it. |
| `VOXCPM_REF_DIR` | `/workspace/voices/voxcpm` | Reference voices the service clones (`<lang>.wav`). |
| `ESPEAK` | `1` | `0` = no eSpeak NG last-resort voice (VoxCPM2 overflow is then silent; fa, ro text only in commercial). |
| `ESPEAK_SPEED` | `160` | eSpeak NG speaking rate, words per minute. |

### Start-up

| Variable | Default | Meaning |
|---|---|---|
| `STACK_WARM_LANGS` | all served languages | Languages warmed before "ready" (e.g. `en,es`). Each voice engine warms its languages in parallel with the others; a language left out pays its first-call cost (a few seconds) on its first sentence. |

### Connection limits

| Variable | Default | Meaning |
|---|---|---|
| `STACK_MAX_PER_CLIENT` | `30` | Live connections per token subject (a room opens one per language). |
| `STACK_MAX_CONNECTIONS` | `60` | Live connections in total. |
| `STACK_MAX_SESSION_MIN` | `360` | Longest a single connection may last, in minutes. |

### Docker and RunPod

| Variable | Default | Meaning |
|---|---|---|
| `STACK_PORT` | `8790` | Docker only: host port. |
| `STACK_IDLE_MIN` | `15` | RunPod only: stop the pod after this many idle minutes (counted from ready). |
| `LOG_KEEP_DAYS` | `7` | RunPod only: how long the logs of a pod that no longer runs stay in `/workspace/logs`. |
| `STACK_MAX_UPTIME_H` | `8` | RunPod only: stop the pod after this many hours regardless. |

### Paths, caches and builds

| Variable | Default | Meaning |
|---|---|---|
| `STACK_HOME` | `/workspace` | Where models, voices and caches live: a pod's volume, or any folder on your own machine ([install without Docker](user-guide.md#install-without-docker-linux-nvidia-or-amd)). The paths below default to folders in it. |
| `STACK_UNTRUSTED_VOLUME` | `0` | `1` = the volume is data other pods may have changed: programs from the image only, every model file checked against `models.lock` and copied to `STACK_LOCAL` before it is loaded, `.stack-signing-key`, `.stack-token` and `.stack-report-url` never read from it, nothing written to it ([user guide](user-guide.md#a-volume-you-share-with-pods-you-do-not-trust)). The stack's image only. Anything but `0` or `1` stops the start. |
| `STACK_DOWNLOAD` | `0` | `1` = as `STACK_UNTRUSTED_VOLUME=1`, but no volume is needed: what a volume does not have is downloaded at each start, and checked ([user guide](user-guide.md#a-pod-with-no-volume)). |
| `STACK_MODELS_URL`, `STACK_MODELS_TOKEN` | unset | With `STACK_DOWNLOAD=1`: a mirror with each file at `<url>/<sha256>` (https), asked first, and the bearer token for it. MADLAD 7B and live Lao are only there. |
| `STACK_REFUSED_MIN` | `5` | RunPod, with either of them: a pod that refused to start, or whose server stopped twice while starting, stops after this many minutes. |
| `STACK_LOCAL` | `/var/lib/stack` | With `STACK_UNTRUSTED_VOLUME=1` or `STACK_DOWNLOAD=1`: the folder on the container's disk for the checked models, caches and logs (`stack.log`, `logs/`). |
| `STACK_FILL` | `0` | `1` = fill the volume with every model file these settings load, check it, and stop, instead of serving (`scripts/fill-volume.sh`). Wins over `STACK_UNTRUSTED_VOLUME`. `HF_TOKEN` is used for the live Lao recogniser only. |
| `FILL_STOP` | `1` | With `STACK_FILL=1` on RunPod: `0` = leave the pod running afterwards. |
| `SILERO_HUB_DIR`, `KRAMA_CODE` | the image's `/opt/silero-vad`, `/opt/krama/krama_asr.py` | The code those two models come with, in the image. Unset, or at another revision: from torch hub or the volume as before; krama's runs only if its sha256 is the pinned one. |
| `HYMT_LOAD_NF4` | `0` | `1` = load Hy-MT2 from its release weights and quantise while loading, instead of from a prepared nf4 build. `STACK_UNTRUSTED_VOLUME=1` sets it. |
| `HYMT_QUANT` | `nf4` | How `prepare-mt.sh` builds Hy-MT2 and `run.sh` loads it: `nf4` (4-bit, bitsandbytes, ~5.5 GB of GPU memory) or `bf16` (full precision, ~15 GB, no bitsandbytes: AMD). |
| `HF_HOME` | `/workspace/hf-cache` | Hugging Face cache on the volume. |
| `TORCH_HOME`, `FAIRSEQ2_CACHE_DIR` | `/workspace/torch-cache`, `/workspace/fairseq2-cache` | Silero VAD's and Omnilingual's caches on the volume, so a start doesn't download them again (~3 GB). |
| `VOICES_DIR` | `/workspace/voices` | Piper voices. |
| `VOICES_LOCK` | `voices.lock` at the repository root | The lock `fetch-voices.sh` checks against. |
| `MT_SCRATCH` | `/root/mt-build` (`/workspace/.mt-build` under Docker) | Scratch for the translator build's full-precision downloads (~45 GB), deleted afterwards. |
| `MT_DIR` | `/workspace/mt` | Where `prepare-mt.sh` builds Hy-MT2 and MADLAD 7B (`scripts/run.sh` reads `/workspace/mt`). |
| `CONSTRAINTS` | `constraints.txt` | The pins `install-deps.sh` installs with. |
| `STRICT` | `0` | `1` = `install-deps.sh` fails on any optional extra instead of warning (the image build). |
| `PYTORCH_CUDA_ALLOC_CONF` | `expandable_segments:True` | Less GPU memory fragmentation. |
| `CUDA_DEVICE_ORDER` | `PCI_BUS_ID` | So `nvidia-smi` and CUDA number GPUs the same way (`VOXCPM_GPUS`). |
| `STACK_GPUS` | unset | Stands in for `nvidia-smi` in `voxcpm-plan` (`0:81920,1:46068`: id and MB), for dry runs and tests. |

The start scripts also set `HF_HUB_ENABLE_HF_TRANSFER=0` when the
`hf_transfer` package is missing: RunPod's image sets it to 1 without the
package, and then every Hugging Face download fails.

### Tuning (`LITHOS_*`)

| Variable | Default | Meaning |
|---|---|---|
| `LITHOS_SENTENCE_CUT` | `1` | `0` = a forced cut lands at the quietest point, not after the last sentence end. |
| `LITHOS_STREAM_MAX_WORDS` | `8` | Simultaneous mode: uncommitted words that force a clause out with no punctuation. |
| `LITHOS_STREAM_MIN_WORDS` | `4` | Simultaneous mode: shortest clause spoken by itself, unless the turn is over. |
| `LITHOS_STREAM_COMMA_WORDS` | `6` | Simultaneous mode: words before a comma is accepted as a boundary. |
| `LITHOS_TRIM`, `LITHOS_TRIM_S` | off, `8` | Simultaneous mode: trim a turn's buffer past this many seconds. |
| `LITHOS_STREAM_POLICY` | `clause` | Simultaneous mode's default commit policy for rooms that don't pass `?policy=`: `clause`, `sentence` (every language waits for the end of a sentence or of the turn) `agree` (`server/agree.py`) or `alignatt` (a trial, `server/alignatt.py`: needs `GEMMA_QUANT=fp8` and calibrated heads; a language without them waits as with `sentence`). Anything else stops the start. |
| `LITHOS_UNFINISHED` | `0` | `1` = in simultaneous rooms, when a pause cuts an English sentence in two and the first piece has a negation, Gemma is told that it is unfinished and that the negation stays where it is (`server/lanes.py`): "Not everyone who …" was spoken as "Everyone who …". No extra wait. Every other request stays as it is. It goes by the missing full stop, so a cut where the recogniser wrote one is not seen. Tried with the policy `sentence`. |
| `LITHOS_ALIGNATT_HOLD` | `1` | Alignatt: how many committed source words must follow the last one that a spoken word may have read. |
| `LITHOS_ALIGNATT_AGREE`, `LITHOS_ALIGNATT_AGREE_DISPUTED`, `LITHOS_ALIGNATT_AGREE_UNSURE` | `2`, `3`, `4` | Alignatt: how many hearings in a row must have a source word (or its full stop) before it is translated; how many where an earlier hearing of the turn had another word; and how many where Whisper was not sure of it. |
| `LITHOS_ALIGNATT_SURE` | `0.5` | Alignatt: Whisper is not sure of a word below this probability. |
| `LITHOS_ALIGNATT_MIN_WORDS` | `4` | Alignatt: shortest piece spoken by itself, unless it ends a sentence or the turn. |
| `LITHOS_ALIGNATT_HEADS` | `server/alignatt_heads.json` | Alignatt: the attention heads for each pair, which `tools/gemma_heads.py` finds and writes, for all pairs in one session. Only pairs marked `"pass": true` are used; the others wait for whole sentences. No file: no pair. |
| `GEMMA_ATTENTION` | `0` | `1` = `start-llmmt.sh` starts 8-bit Gemma so that it can tell what its heads read (`services/gemma-attention`) also when the policy above is another one, for clients that send `?policy=alignatt`. vLLM's asynchronous scheduling is off in this mode. |
| `GEMMA_ATTENTION_SOCKET` | `/tmp/gemma-attention/socket` | The local socket over which vLLM hands those answers to the server: numbers only, from memory, forgotten once read or after a minute. No file is written. |
| `LITHOS_STREAM_REST` | `clause` | In an `agree` room, what the directions that cannot agree do, and all of them while Gemma does not answer: `clause`, or `sentence` = wait for the end of a sentence or of the turn. Each language waits alone. |
| `LITHOS_CONTEXT` | `0` | `1` = clients that do not send `?context=` get the previous pieces as context; `?context=0` still turns it off. |
| `LITHOS_CATCH_UP` | `0` | `1` = in simultaneous rooms that do not send `?catch_up=`, a language's voice that is behind speaks faster at the same pitch: 10% from 2.5 s behind, 20% from 5 s, 30% from 8 s, in steps of 10% a clip (`server/pace.py`). `early` = 10% from 1 s behind, 20% from 2 s, and no more: meant for `alignatt`, whose pieces are short. |
| `LITHOS_AGREE_MAX_PENDING` | `10` | Agree: past this many untranslated words, the latest translation is spoken whole. |
| `LLMMT_LATIN_RETRY_S` | `3` | A Khmer or Lao translation by a chat server (Gemma) with Latin letters its source does not have is asked for once more, for this many seconds at most; `0` = never. |
| `LITHOS_AGREE_MAX_CALLS` | `8` | Agree: translation calls per turn before it waits for the end. |
| `LITHOS_MT_BEAM` | `4` | MADLAD beam size. |
| `LITHOS_TTS_WORKERS` | `8` | Voice synthesis threads. |
| `LITHOS_SEG_STATS` | unset | `1` = log every Whisper segment's confidence numbers and length (never its text). |
| `LITHOS_ROOM_HEARTBEAT` | unset | `1` = a periodic per-room log line. |

Each is explained where it is read: `server/pipeline.py` (the `LITHOS_STREAM_*`,
`LITHOS_TRIM*`, `LITHOS_SENTENCE_CUT` and `LITHOS_TTS_WORKERS` settings),
`server/rooms.py` (`LITHOS_ROOM_HEARTBEAT`), `server/agree.py` and
the engine files; the measurements behind them are in
[lessons-learned §6](dev/lessons-learned.md#6-latency-and-throughput).

## languages.toml

At the repository root (Docker mounts it read-only into the container).
`server/server.py` and the scripts read it, or the file `STACK_CONFIG` names;
without it the built-in defaults in `server/stack_config.py` apply, and they
are exactly what the shipped file says (`tests/test_stack_config.py` fails if
the two drift). Validate with `python3 server/stack_config.py check`, which
also runs at every start. The file's own header lists every key.

### Language tables

`[<lang>]`, one per language. A section **replaces** that language's defaults
entirely. All keys are optional.

| Key | Value | Meaning |
|---|---|---|
| `kokoro` | `"<lang_code>:<voice>"` | Kokoro 82M (GPU), e.g. `"a:am_michael"`. Catalogue: `hexgrad/Kokoro-82M`. |
| `voxcpm` | `true` | VoxCPM2 (GPU), via `server/voxcpm_service.py`, in the language's reference voice. |
| `coqui` | `"<hugging face repo>"` | A Coqui VITS checkpoint (started in commercial). |
| `piper` | `"<voice name>"` | A Piper voice (CPU), e.g. `"de_DE-thorsten-high"`; must be in `voices.lock`. |
| `mms` | `"<hugging face repo>"` | Meta MMS-TTS (CC-BY-NC; nonprofit only). |
| `asr` | `"whisper"` \| `"omni:<code>"` | Recogniser when this language is **spoken**. |
| `omni` | `"large"` \| `"large-only"` \| `"base"` | With `asr = "omni:..."`: `[models.omnilingual_large]` (the 7B) when the server loaded it (`OMNI_LARGE=1`, `--omni-large`), the base card otherwise; `"large-only"`: Whisper otherwise. Lao and Khmer say `"large"`, Romanian `"large-only"`. |
| `endpoint_ms` | integer, 100–3000 | When this language is spoken (fixed `?src=`): the pause that ends an utterance, instead of `--endpoint-ms`. Set alone (without the two `long_` keys), it holds at any length: no shorter gap past `--long-utterance-s`. Japanese, Haitian Creole, Khmer, Lao, German: 900. |
| `max_utterance_s` | integer, 3–30 | ... and where an utterance with no such pause is cut, instead of `--max-utterance-s`. Japanese, Haitian Creole, Khmer, Lao: 15; German: 12. |
| `long_utterance_s` | integer, 2–30 | ... past this much audio a shorter pause will do (a clause gap), instead of `--long-utterance-s`. Japanese, Haitian Creole, Khmer, Lao, German: 8. |
| `long_endpoint_ms` | integer, 100–3000 | ... this one, instead of the built-in 280 ms. Japanese, Haitian Creole, Khmer, Lao, German: 500. |
| `min_speech_ms` | integer, 0–5000 | ... and a pause doesn't end an utterance holding less speech than this unless the quiet lasts 1.5 s: a short piece waits for the rest of its sentence. Japanese, Haitian Creole, Khmer, Lao, German: 2500 ([eval/2026-10-pauses](../eval/2026-10-pauses/)). Utterance mode only; simultaneous mode keeps its own rules. |
| `translator` | `"hymt"` \| `"madlad"` \| `"llmmt"`, or a list | Translator **into** this language. Hy-MT2 covers the 36 languages in `stack_config.HYMT_LANGS`; anything else must be `"madlad"`. A list is tried in order per request: the first engine that is running and can do the pair serves it, so `["llmmt", "hymt"]` is the LLM server while it answers and Hy-MT2 otherwise. |
| `translator_to_en` | as `translator` | Translator **from** this language **into English**. Without it, `[en]`'s `translator` serves every language into English. |
| `llmmt` | `"<style> <url> <model>"`, or a list of them | The LLM server (`engines/llmmt.py`, OpenAI-compatible, e.g. vLLM) for this language's pairs; style `chat` or `milmmt`. A list is in priority order: a pair goes to the first server that answers (and that the edition allows), e.g. Lao's `["milmmt ... MiLMMT-46 ...", "chat ... gemma-4 ..."]`. A pair uses the servers its source names, else its target's. |
| `madlad` | `"<code>"` | MADLAD's language tag, when it differs from the code (Tagalog: `fil`). |
| `voice` | `["<name>", ...]` | The voice chain in this order, instead of the default. |
| `<engine>` | per engine | A plug-in engine's own per-language value, under its name. |

The default voice chain is `kokoro`, `voxcpm`, `coqui`, `piper`, `mms`, with
eSpeak NG as the last resort where it speaks the language. An engine takes
part only when the server runs it: Kokoro with `--kokoro`, VoxCPM2 when its
service is up, Coqui with `--coqui` (commercial), MMS with `--mms`
(nonprofit), eSpeak NG with `--espeak`. A language with none is text only. An
unknown engine name is an error.

### Translators per direction

The shipped choices, from the full stack live on two clip sets
([eval/2026-10-full-stack](../eval/2026-10-full-stack/)):

| Direction | Translator | Without its LLM server |
|---|---|---|
| en → es, pt, fr, ja | Gemma 4 31B (`llmmt`, port 8101) | Hy-MT2 |
| en → km | Gemma 4 31B at 8 bits only (`llmmt_weights = "fp8"`) | Hy-MT2, also beside the 4-bit build |
| en → de, ru, zh, vi, tl ¹ | Gemma 4 31B | Hy-MT2 |
| en → uk, ar, fa ² | Gemma 4 31B | Hy-MT2 |
| en → sw ² | Gemma 4 31B | MADLAD |
| en ↔ ro ([tied live, ahead typed](../eval/2026-10-de-ru-ro/)) | Gemma 4 31B | MADLAD |
| ja, ru → en | Gemma 4 31B | Hy-MT2 |
| en ↔ it, ko, id, tr, bn, ur, hi ([live](../eval/2026-11-more-languages/)) | Gemma 4 31B | Hy-MT2 |
| zh, vi, tl, ar, fa → en ¹ | Gemma 4 31B | Hy-MT2 |
| en ↔ ht | Gemma 4 31B | MADLAD into ht, Hy-MT2 (after MADLAD's pivot) into en |
| en ↔ lo | MiLMMT-46 12B (`llmmt`, port 8102); Gemma 4 31B when MiLMMT doesn't answer, and in commercial | MADLAD into lo, Hy-MT2 into en |
| es, pt, fr, de, uk, km, sw → en | Hy-MT2 (sw after MADLAD's pivot) | — |

**With Gemma at 8 bits** and `HYMT=auto` every direction of every language, also between two languages other than
English, goes to Gemma first and MADLAD behind it (Lao to MiLMMT where that runs): `tests/test_gemma_routes.py` lists
them all.

¹ From Lithos Talk's route table: Gemma 4 within 5 points of gpt-5.6-sol and
scoring at least 80, measured hosted in bf16 on Azure or MAI transcripts. Not yet measured on
this stack's 4-bit build and recognisers.
² The router prefers gpt-5.6-sol here, but Gemma 4 beats the stack's own translator in the
short check (`eval/2026-10-language-short-check`): uk 88 vs Hy-MT2 75, ar 90 vs 85, fa 90 vs 88;
sw 87 vs MADLAD's 69 (September, round 8).

The two LLMs run in vLLM beside the stack. On RunPod, `scripts/start-llmmt.sh` starts
Gemma 4 by itself when the GPU has room (`LLMMT`, above); elsewhere, by hand:

```
vllm serve google/gemma-4-31B-it-qat-w4a16-ct --port 8101 ...
vllm serve xiaomi-research/MiLMMT-46-12B-v1.0 --port 8102 ...
```

**Gemma at 8 bits** (`GEMMA_QUANT=fp8` for `start-llmmt.sh`): `RedHatAI/gemma-4-31B-it-FP8-dynamic` (Apache 2.0,
~32 GB of weights) instead of the 4-bit build. On a private domain test it scored as full precision did, and out of English
into Khmer far above 4-bit (major errors 7% against 43%; Hy-MT2 11%); elsewhere the three were close
(`eval/2026-12-gemma-precision-domain`). So Khmer names `llmmt_weights = "fp8"`: the stack reads from the server's
`/v1/models` which build it serves, and translates into Khmer with Hy-MT2 unless it is this one. It takes 49 GB (44 at least), and
Hy-MT2 is then not loaded (`HYMT`): beside the other 37 GB of the stack it fits an H100 NVL (94 GB) or a 96 GB card, also
with Omnilingual's 7B, or a GPU of its own of 48 GB, not one 80 GB card. By hand, serve it under both ids:

```
vllm serve RedHatAI/gemma-4-31B-it-FP8-dynamic --served-model-name google/gemma-4-31B-it-qat-w4a16-ct \
  RedHatAI/gemma-4-31B-it-FP8-dynamic --port 8101 ...
```

The stack asks each named server for `/models` at start and every 30 s. While
one doesn't answer, its pairs use the language's next server line (Lao: Gemma 4
after MiLMMT-46), else the next translator in the list, and the log says so (`[stack] llmmt: <url> (<model>) not answering — ...`).
`LLMMT_HEALTH=0` skips the checks (a language with `llmmt_weights` then does not use the server). `EDITION=commercial` classifies each server
by the model it names (`server/licences.py`): Gemma 4 (Apache 2.0, ✅) serves
its directions as in nonprofit; MiLMMT-46 (Google's Gemma Terms of Use,
restricted, ❓) is left out until `[licence_review]` names
`xiaomi-research/MiLMMT-46-12B-v1.0` (or `llmmt`, for every server), so Lao runs
its next server line, Gemma 4, both ways (a language left with no server line
runs its next translator); so is any model with no entry there ([licences, section 5](licences.md#5-translation)).

### `[<lang>.commercial]`

The voice keys (`kokoro`, `voxcpm`, `piper`, …, `voice`) that replace the
language's voices when `EDITION=commercial`; `asr`, `translator` and `madlad`
still come from `[<lang>]`. Without one, commercial keeps the language's own
voices minus any it may not load.

### `[licence_review]`

```toml
[licence_review]
"ro_RO-mihai-medium" = "reviewed 2026-10-01 by Example Org: CC0 data; we accept the lessac fine-tune"
```

An informed opt-in for one unclear (❓) item after your own review of its
licence. The key is the voice name, repo or engine; the value says who, when
and why (`check` refuses an empty one). There is no override for ⛔: a review
naming one is an error. [licences.md §2](licences.md#2-editions-what-edition-changes).

### `[models.<name>]`

Every model that is not chosen per language, with its exact upstream
revision. A `[models.<name>]` table is **merged key by key** over the default,
so give only the keys you change. A revision of `""` means unpinned.

| `[models.<name>]` | Keys (defaults) | Read by | On a change |
|---|---|---|---|
| `whisper` | `model` (`large-v3`), `revision` (of `model`'s repo, Systran/faster-whisper-large-v3), `multi_model` (`""` = same model, loaded once), `multi_revision` (the revision of `multi_model` when it differs; `""` = unpinned, avoid) | `scripts/run.sh` → `--asr-model`, `--asr-revision`, `--asr-multi-model`, `--asr-multi-revision` | downloads on the next start |
| `omnilingual` | `card` (`omniASR_LLM_300M`; a fairseq2 card names one fixed checkpoint, no revision) | `server/engines/omnilingual.py` | downloads on the next start (fairseq2 cache) |
| `omnilingual_large` | `card` (`omniASR_LLM_7B`), for the `omni = "large"` languages | `server/engines/omnilingual.py`, only with `OMNI_LARGE=1` | downloads on the next start (~16 GB) |
| `lid` | `repo` (`speechbrain/lang-id-voxlingua107-ecapa`), `revision` | `server/pipeline.py` | downloads on the next start |
| `vad` | `repo` (`snakers4/silero-vad`), `ref` (a git tag, branch or commit; pinned to the commit of tag v6.2.3) | `server/pipeline.py` (torch.hub) | downloads on the next start |
| `hymt` | `repo` (`tencent/Hy-MT2-7B`), `revision` (required) | `scripts/prepare-mt.sh` | **rebuilt** (4-bit quantisation, needs the GPU) |
| `madlad` | `repo` (`google/madlad400-7b-mt`), `revision` (required) | `scripts/prepare-mt.sh` | **rebuilt** (CTranslate2 int8 conversion) |
| `madlad3b` | `repo` (`google/madlad400-3b-mt`), `revision` (required) | `scripts/prepare-mt.sh` with `MADLAD=3b`, `scripts/runpod/provision-runpod.sh` | **rebuilt** |
| `kokoro` | `repo` (`hexgrad/Kokoro-82M`), `revision` | `server/engines/kokoro.py` | downloads on the next start |
| `voxcpm` | `repo` (`openbmb/VoxCPM2`), `revision` (required) | `scripts/prepare-voices.sh`, `scripts/run.sh` → `voxcpm_service.py` | `prepare-voices.sh` downloads it; `VOXCPM_REV` wins |

The built-in defaults are `MODEL_DEFAULTS` in `server/stack_config.py`, pinned
by `tests/test_stack_config.py`. A plug-in engine may declare its own
`[models.<name>]` table. How to change one and what must be rebuilt:
[user guide, "Replace a model or a revision"](user-guide.md#replace-a-model-or-a-revision).

### Profiles and devices

A **profile** is the hardware half of a setup, kept apart from the languages
and the edition: `profiles/<name>.toml`, chosen with `STACK_PROFILE=<name>`.
It wins over `languages.toml`. Every table is optional:

| Table | What | Merged |
|---|---|---|
| `description = "..."` | One line, for `stack_config.py profiles`. | |
| `[env]` | Defaults for the scripts' variables (`MADLAD`, `VOXCPM_GPUS`, `LANGS`, …), applied by `scripts/profile-env.sh` at the start of `run.sh`, the Docker entrypoint and `runpod-start.sh`. | the environment wins |
| `[devices]` | Which device each model loads on (below). | key by key |
| `[models.<name>]` | As in `languages.toml`. | key by key over the file's |
| `[languages.<lang>]` | Keys of a language table, e.g. `asr = "whisper"` where Omnilingual can't run. | key by key over the language's table |

Shipped profiles:

| Profile | For |
|---|---|
| `cuda-48gb` | One 48 GB NVIDIA GPU, all 25 languages. The reference; the same as no profile. |
| `cuda-32gb` | One 32 GB NVIDIA GPU: `MADLAD=3b`. |
| `cuda-2gpu` | Two NVIDIA GPUs of 24 GB or more: translators on GPU 0, recognition and voices (and VoxCPM2) on GPU 1. |
| `cuda-80gb` | One NVIDIA GPU of 80 GB or more: the reference plus Omnilingual's 7B card for Lao and Khmer (`OMNI_LARGE=1`). |
| `radeon-32+16` | **Preview, not yet run:** AMD Radeon AI PRO R9700 32 GB + RX 9060 XT 16 GB under ROCm, installed without Docker (the image is CUDA only). Sets `HYMT_QUANT=bf16` and `MADLAD=3b`. |

**`[devices]`** (in `languages.toml`, a profile, or `STACK_DEVICES`, each
winning over the one before): keys `default`, any engine name (`whisper`,
`omni`, `hymt`, `madlad`, `kokoro`, `coqui`, `mms`, `cosyvoice`, a plug-in's
name) and `lid` (language ID, on the CPU unless set). Values: `auto` (the first
GPU, or the CPU), `cpu`, `cuda`, `cuda:<n>`, `mps`. AMD cards under ROCm are
`cuda` too: PyTorch and CTranslate2 keep the name. VoxCPM2 runs in processes of
its own, placed by `VOXCPM_GPUS`. A device that isn't there stops the start.
While loading, the server prints each model's share of its card
(`[stack] hymt on cuda:0: +5.6 GB (12.0 GB in use there)`), the numbers to
plan a split from.

## Command line

### `server/stack_config.py`

Python 3.11+, standard library only (it imports the engine files, which keep
heavy imports out of module level).

| Command | What it does |
|---|---|
| `check [--edition nonprofit\|commercial]` | Loads and validates `languages.toml`; prints per language the recogniser, translator and voice chain with licence classes, what the edition leaves out, the `[models]` entries, VoxCPM2's languages and instance plan, and a summary (text only, eSpeak NG only, credits owed). Non-zero exit on a bad file, or a `[models]` entry the edition may not load. `EDITION` is the default edition. |
| `get <path>` | One value, for scripts: `get models.hymt.revision`. |
| `engines` | Every registered engine: kind, name, title, licence and class, and its file. |
| `docs [--write]` | The generated tables of [licences.md](licences.md) (§3 and §7); `--write` updates them in place. `tests/test_licences.py` fails when they drift. |
| `voxcpm-plan [--edition …]` | Where VoxCPM2 instances would run on this machine: one `<gpu> <port>` line each (ports 8791, 8792, …; `-` = no `CUDA_VISIBLE_DEVICES`), with the summary on stderr. |
| `piper <langs>` | `<lang> <piper voice>` per line, for the edition (used by `fetch-voices.sh`). |
| `profiles` | The profiles in `profiles/`, with their descriptions. |
| `profile [<name>]` | What a profile changes: `[env]` (and which the environment overrides), devices, models, language routes. Default: `$STACK_PROFILE`. |
| `profile-env` | `export` lines for `$STACK_PROFILE`'s `[env]` values the environment lacks (for `scripts/profile-env.sh`). |

### Scripts

| Script | What it does |
|---|---|
| `scripts/run.sh [langs] [srcs]` | Starts the server the way it is deployed: prints `check`, starts the VoxCPM2 instances, picks the translators on the volume, and passes the flags in [Server flags](#server-flags). |
| `scripts/docker-entrypoint.sh` | The container's start: refuses without a credential or a GPU, then `fetch-voices.sh`, `prepare-mt.sh`, `prepare-voices.sh`, `run.sh`. |
| `scripts/runpod/runpod-start.sh` | The pod's start command: the same steps, plus the package install on the stock image, the idle stop and the ready report. |
| `scripts/runpod/provision-runpod.sh` | Installs the packages on a bare pod and converts MADLAD 3B (run by `runpod-start.sh` when needed). |
| `scripts/install-deps.sh` | Every Python package, pinned (the image and the pods). |
| `scripts/fetch-voices.sh <langs>` | Downloads and verifies the edition's Piper voices for these languages ([Piper voices](#piper-voices-voiceslock)). |
| `scripts/prepare-mt.sh` | Builds the translators from their pinned revisions; rebuilds on a revision change. |
| `scripts/prepare-voices.sh` | VoxCPM2's virtualenv, weights and reference voices. |
| `scripts/untrusted-start.sh`, `scripts/fill-volume.sh` | The starts behind `STACK_UNTRUSTED_VOLUME=1` and `STACK_FILL=1`, which both start scripts hand over to. The second also runs by hand. |
| `scripts/lock-models.py` | Writes `models.lock` ([Model files](#model-files-modelslock)). |
| `scripts/idle-stop.sh` | Stops an idle RunPod pod, or one that refused to start (started by `runpod-start.sh`). |
| `scripts/lock-voices.py [voice ...] [--revision <commit>]` | Writes `voices.lock`: adds voices, or moves to another upstream commit. |

### Tools

Against a running stack (`--url`, `--token` or `$STACK_TOKEN` where they
connect):

| Tool | What it does |
|---|---|
| `tools/smoke.py` | The end-to-end check after any model or dependency change ([user guide](user-guide.md#verify-with-the-smoke-test)). `--load N` is the VoxCPM2 capacity test. |
| `tools/client.py` | Streams a 24 kHz mono WAV at real-time pace, prints transcripts, saves `out-<lang>.wav`, reports end-of-utterance to first audio. `--url wss://…` (or `--host`/`--port`), `--token` or `$STACK_TOKEN`, `--lang`, `--src`. |
| `tools/bench.py` | Fan-out (one clip into N languages) and X→English latency. |
| `tools/cough-test.py`, `tools/coverage-test.py` | Does a cough make the stack speak; does a long reading lose words. |
| `tools/dev-cpu.sh` | The whole stack on CPU with stand-in models, then the bench: before renting a GPU. |
| `tools/voice_refs.py` | Generates and scores VoxCPM2 reference voice candidates. |

### Server flags

`server/server.py --help` lists every flag. What `scripts/run.sh` passes:

| Flag | Why |
|---|---|
| `--langs`, `--srcs` | `LANGS`, `SRCS`. |
| `--asr-model large-v3`, `--asr-multi-model`, `--asr-revision`, `--asr-multi-revision` | From `[models.whisper]`. large-v3 adds ~0.2 s for proper nouns and capitalisation, and replaces the multilingual model rather than adding one, so memory goes down. (`server.py` alone defaults to distil-large-v3.) |
| `--xeng --omni --kokoro` | Any-language sources, Omnilingual, Kokoro. |
| `--omni-large` (`OMNI_LARGE=1`) | Omnilingual's 7B card for the `omni = "large"` languages (Lao, Khmer). The server reads `OMNI_LARGE` itself; `STACK_PROFILE=cuda-80gb` sets it. |
| `--mms` (nonprofit) / `--coqui` (commercial), `--edition` | The edition's voices; the server enforces the edition. |
| `--voxcpm <urls>`, `--voxcpm-langs` | The VoxCPM2 instances that came up. |
| `--espeak` | The last-resort voice, when `espeak-ng` is installed and `ESPEAK=1`. |
| `--voices-dir /workspace/voices` | Every launch path passes it. |
| `--endpoint-ms 900` | +0.2 s, fewer sentences cut mid-thought (bare default 700). |
| `--max-utterance-s 12` | Forced cut for unbroken speech; only bites on genuinely unbroken speech (bare default 9). |
| `--mt-ct2 <dir>`, `--hymt <dir>` | The translators built on the volume. |

## Access, rooms and limits

The stack has no accounts: a token is the only lock
(`server/stack_auth.py`). The wire contract (token format and audiences,
rooms, close codes, message and audio-rate limits) is in
[protocol.md](dev/protocol.md#authentication); this section is the operator's
side.

**Credentials.** Clients send `Authorization: Bearer <token>`. The URL forms
(`wss://HOST/<token>/translate`, `?key=<token>`) still work, but a URL ends up
in proxy and server logs. A bad or missing token closes with 4401 and logs
`refused: bad or missing token`. `GET /health` needs no token and answers
`ok` once the models are loaded (and reveals nothing else). With neither
`STACK_TOKEN` nor `STACK_SIGNING_KEY` the start scripts refuse to run (Docker
allows `STACK_OPEN=1`).

### Signed tokens

`<payload>.<signature>`, both base64url; the signature is
HMAC-SHA256(`STACK_SIGNING_KEY`, payload); the payload is
`{"sub", "iat", "exp", "aud"}`. `sub` is the subject (`client:<name>`,
`talk:<account>`): connection limits and rooms are per subject. `aud` must be
`"stack"`, and a token may live at most **24 hours**
([protocol.md](dev/protocol.md#authentication) has the rules).
`stack_auth.sign(key, sub, ttl_s)` makes one (tests and tools). A static
`STACK_TOKEN` has subject `static`; both credentials may be set at once.

**Rooms** (`?room=<id>`) share one pipeline, and belong to the token subject
that opened them: two clients with different tokens that both say `room=main`
get separate rooms ([protocol.md, Rooms](dev/protocol.md#rooms)).

**Limits.** `STACK_MAX_PER_CLIENT` (30) connections per subject,
`STACK_MAX_CONNECTIONS` (60) in total, `STACK_MAX_SESSION_MIN` (360) minutes
per connection; audio at most 2x real time; messages at most 256 KB
([close codes](dev/protocol.md#limits-and-close-codes)). Clients may send
audio in messages of any size: the server buffers it into 96 ms blocks
(`server/audio_in.py`), and logs one line for a connection averaging under
20 ms per message. About 100 ms (4,800 bytes) per message is best.

**Long speech.** Every connection is cut at `--max-utterance-s` (12 s via
`scripts/run.sh`, or the language's `max_utterance_s`) when the speaker never
pauses, after the last sentence the recogniser heard.

**RunPod.** A pod URL is public, so `runpod-start.sh` refuses to start without
a credential; the pod stops after `STACK_IDLE_MIN` idle minutes and after
`STACK_MAX_UPTIME_H` hours regardless, so a credential holding a connection
open can't keep a pod billing. The ready report goes only to
`STACK_REPORT_URL` ([Access](#access)).

## The models, stage by stage

![The pipeline](images/pipeline.png)

### Detection: Silero VAD and VoxLingua107

Two small models decide *when* to translate and *which models* to use.
Together they use under 0.2 GB of GPU memory.

- **Silero VAD** marks speech and silence every few milliseconds, on the CPU.
  - It decides when a sentence is finished: 0.9 s of quiet (`--endpoint-ms
    900`), or a 0.28 s breath once someone has spoken for 5 s.
  - It keeps silence away from Whisper, which otherwise invents text ("thanks
    for watching", "gracias por su comentario") that the translator would speak.
  - The sentence-end cut for long speeches builds on it.
  - The stack can't work without it.
- **VoxLingua107** (SpeechBrain, 107 languages) names the language of each
  utterance, restricted to `SRCS`, when a room runs with `src=auto`. That
  choice:
  - picks the recogniser (Whisper, or Omnilingual for the `omni:` languages);
  - tells the translator the source language;
  - lets listeners who already speak that language hear the original instead
    of a translation.

  In testing it routed a clip mixing English, Spanish and French correctly,
  sentence by sentence, and sent every Khmer, Lao and Haitian Creole utterance
  to the right recogniser. Its only confusion was Ukrainian against Russian.
  It costs ~10 ms per utterance. Rooms with one fixed spoken language
  (`src=es`) skip it. Whisper's own language detection isn't a substitute: it
  is weakest in exactly the languages that need Omnilingual.

### Recognition: Whisper and Omnilingual

faster-whisper large-v3 for most sources; Meta's Omnilingual ASR 300M for
Persian, Bengali, Urdu, Hindi, Swahili, Haitian Creole, Khmer and Lao
(`asr = "omni:<code>"`), where Whisper is weak or produces fluent nonsense.
With `OMNI_LARGE=1`, Khmer and Lao use Omnilingual's 7B card (`omni =
"large"`), and Romanian uses it too (`omni = "large-only"`: Whisper when the
7B is not loaded).

**Long speeches: forced cuts land on sentence ends.** A speaker who never
pauses for `--max-utterance-s` is cut after the last sentence end the
recogniser heard (word timings; a clause comma past 4 s as the fallback), and
the unfinished sentence carries into the next utterance. On a 78 s pause-free
reading: es 90 -> 93%, de 89 -> 90%, ja 86 -> 90%, against a cut at the
quietest instant. Omnilingual sources have no word timings and keep the
quietest-point cut, as does `LITHOS_SENTENCE_CUT=0`.

### Translation: Hy-MT2, MADLAD 7B and the LLM servers

Gemma 4 and MiLMMT (`llmmt`) serve the directions in
[Translators per direction](#translators-per-direction) while their vLLM
servers answer; Hy-MT2 and MADLAD serve everything else, and those
directions whenever the LLMs are down.

`scripts/prepare-mt.sh` builds both into `/workspace/mt/` from the **pinned**
upstream revisions in `[models]` (full-precision downloads go to scratch; only
the results land on the volume). `scripts/run.sh` uses them when present, and
the server loads them from disk with `local_files_only`, so nothing is fetched
at runtime.

| | Model | Size on disk | Licence |
|---|---|---|---|
| the 36 languages it supports (incl. en es fr de pt ru uk zh ja km) | Hy-MT2 7B (Tencent), 4-bit NF4 | 4.4 GB | Apache 2.0 |
| everything else (ht sw lo ro) | MADLAD-400 7B, CTranslate2 int8 | 7.8 GB | Apache 2.0 |

In the September evaluation (24 sentences x 19 directions, the same audio
Gemini heard, through this stack's own ASR, graded blind): Hy-MT2 95% with 13 critical errors,
MADLAD 7B 87% / 23, MADLAD 3B 82% / 26, Gemini Live 79% / 38; the full stack
beat Gemini in 16 of 19 directions. Hy-MT2 does not support Haitian Creole
(10%): MADLAD 7B gets 78% there, Gemini 90%. A source Hy-MT2 does not know
pivots through English via MADLAD.

MADLAD still translates **sentence by sentence** (one batch): given two
sentences as one input it dropped one of them for Ukrainian and Japanese.
Hy-MT2's output cap is generous (10x the source tokens): Khmer took 136 tokens
for an 18-token English sentence, and a 3x cap truncated every Khmer line.

**Context from the previous pieces** (`?context=1`,
[protocol.md](dev/protocol.md#context-from-the-previous-pieces)): a client
may ask for the last two pieces and the last translation to be given to the
translator as context only, bounded (600 characters of source, 300 per
translation), forgotten on a language change and after 30 s idle. Hy-MT2 and
`llmmt` take it in the prompt; MADLAD cannot. Off by default. Its effect on
Hy-MT2's quality has not been measured.

**TranslateGemma 12B** (Google, Gemma licence) was also tested: 92% in the
major languages, 77% in Haitian Creole, but it lost in Khmer (67% vs 94%) and
into Lao ([licences.md §9](licences.md#9-evaluated-but-not-deployed),
[model-evaluation.md](dev/model-evaluation.md)).

### Voices

Which engine speaks each language, with its licence class, is in
[licences.md §3](licences.md#3-every-language-per-edition);
`python3 server/stack_config.py check` prints the table your `languages.toml`
produces. In short: Kokoro (GPU, Apache 2.0) for en es fr it pt ja zh hi,
VoxCPM2 (GPU, Apache 2.0, its own venv and service on :8791) for km lo tl
(and seven more in commercial), Piper (CPU, licence per voice) for the rest and
as the fallback, Coqui OpenBible (CC-BY-SA) or MMS (CC-BY-NC) for Haitian
Creole depending on the edition, and eSpeak NG as the last resort.

**Kokoro** (82M, Apache 2.0) was chosen by ear against Piper on identical
sentences. It emits **24 kHz, the pipeline's own rate**, so those languages
skip the resample step; one 82M model covers several languages, against a
63-114 MB Piper file each. It runs ~98x real time on the GPU but only **2x on
CPU**, so do not run it without one. End to end it changed first audio by
nothing (0.33-0.37 s either way). Piper covers every language Kokoro does not,
and takes over if Kokoro errors. Japanese and Mandarin need Kokoro's G2P extras,
`misaki[ja,zh]`, plus MeCab's dictionary (UniDic); without the dictionary both
Kokoro Japanese and Coqui fail at load with "Failed initializing MeCab". The
image and the provisioner install both.

**Piper** runs on the CPU at roughly 20x real time, so a voice is a small
share of the latency. The Japanese Piper
voice is phonemised by `pyopenjtalk`, not espeak-ng like every other Piper
voice: without it the voice loads and then throws at synthesis time. It is
installed in the image, and it is slow: **2.4x real time against Korean's
37x**, still faster than speech, but ~15x the cost of any other voice.

**MMS** (non-profit edition) has one model per language and no quality tiers,
so there is nothing to choose. It renders about 11 dB quieter than Piper; the
server normalises for that. Khmer, Lao and Haitian Creole have no Piper voice,
which is why MMS and VoxCPM2 serve them.

**VoxCPM2** runs as its own service (`server/voxcpm_service.py`, its own
virtualenv, ports 8791 and up) and clones a fixed reference voice per
language ([voices/voxcpm/](../voices/voxcpm/README.md)); without one it picks a
new speaker every sentence. Capacity:
[user guide, "GPUs and capacity"](user-guide.md#gpus-and-capacity).

**eSpeak NG** runs as a separate process per sentence (GPL-3.0, run, not
linked): robotic but intelligible, the last voice of every language it speaks,
and the only voice for fa and ro in commercial.

**Memory.** The server with everything loaded (both ASR models, Omnilingual,
both translators, all voices) peaked at ~25-26 GB; VoxCPM2 adds ~7 GB per
instance. Recognition and translation models are shared by every language.

## Pins and the supply chain

Everything the stack installs or downloads is pinned to an exact version,
revision or hash, and checked where it is fetched.

### Python packages: `constraints.txt`

`constraints.txt` holds every Python package in the image at the version a
real build resolved: the stack-image workflow's `installed-packages` artifact
(`pip freeze` of the image built from the pinned base, Python 3.12.3), taken
on 2026-09-30 from an unpinned `install-deps.sh` run that passed the
workflow's import and smoke tests. Local version labels are dropped
(`torch==2.8.0` matches the base image's `2.8.0+cu128`). `scripts/install-deps.sh`
(the image and every RunPod pod) installs with `pip install -c
constraints.txt`: a line pins a package, it never installs one. The base
image's own packages are listed too, so nothing the stack pulls in can move
them.

**The Coqui exception.** Omnilingual's fairseq2 needs numpy 1.x, so the last
step settles on numpy 1.26.4 and scipy 1.13.1, below what librosa 1.0.0 and
contourpy 1.4.0 (Coqui's) declare; `pip check` reports exactly those three
lines. That is the combination the pods run and Omnilingual was verified on.
`install-deps.sh`'s Coqui step therefore drops the numpy and scipy lines from
the constraints and pins numpy 2.5.3 and scipy 1.18.1 (what that step resolved
to in the measured build); the Omnilingual step then puts them back to the
constrained 1.26.4 and 1.13.1.

`constraints-voxcpm.txt` does the same for VoxCPM2's virtualenv
(`--system-site-packages`, so only what it adds: `pip freeze --local` of
`/opt/venv_voxcpm`). VoxCPM2 brings its own transformers 5 and numpy 2 there,
which is why it has a venv at all; `voxcpm==2.0.3` itself is pinned in
`scripts/prepare-voices.sh`.

**Refreshing them.** Remove the lines you want to move (or run
`install-deps.sh` with `CONSTRAINTS=/dev/null`), run the **Stack image**
workflow (Actions -> Stack image -> Run workflow), and rebuild the list from
its `installed-packages` artifact: `stack.txt` for `constraints.txt`,
`voxcpm-venv.txt` for `constraints-voxcpm.txt` (`pip-check.txt` shows the
expected conflicts). Review the diff against the pins below. The workflow
fails when an installed package differs from its pin, or isn't pinned.

### Pins you should not casually change

Each exists because of a specific failure ([lessons-learned §2](dev/lessons-learned.md#2-environment-and-dependency-pins)):

- **`transformers==4.57.6`, and below 5.** 5.x makes MADLAD generate
  `"ll ll ll…"`, and pulls `huggingface_hub` 1.x, which `fairseq2` rejects,
  taking Khmer, Lao, Haitian and Swahili with it. Anything in 4.x is fine:
  4.49.0 and 4.57.6 both generate MADLAD correctly and leave Omnilingual
  importing and transcribing.
- **`torchaudio==2.8.0`**: must match torch minor for minor.
- **`scipy==1.13.1`**: `fairseq2` downgrades numpy to 1.26, which strands
  newer scipy with `module 'numpy' has no attribute 'long'` at T5 import.
- **CUDA 12.8**: Blackwell (`sm_120`) needs it. Older cards are fine with it.

### Piper voices: `voices.lock`

`voices.lock` names the `rhasspy/piper-voices` commit the stack downloads
from and the sha256 of every voice file it may fetch: every Piper voice
`languages.toml` names in either edition, and every voice `server/licences.py`
has an entry for (the candidates an operator may switch to).
`server/licences.py` was read against that commit's model cards.

`scripts/fetch-voices.sh` downloads only from that commit and checks every
file, new or already on the volume, against the lock. A file on the volume
that doesn't match is fetched again; a download whose hash differs, or a voice
the lock doesn't list, is refused, and the script exits non-zero after trying
the rest, which **stops the start** (Docker and RunPod both run it before the
server).

**Adding a Piper voice** means locking it first:

```bash
python3 scripts/lock-voices.py de_DE-karlsson-low      # add a voice (the rest are kept)
python3 scripts/lock-voices.py                         # same commit, same voices + any new ones
python3 scripts/lock-voices.py --revision <commit>     # move to another upstream commit
```

It downloads and hashes each file; for the `.onnx` files (Git LFS) it also
checks the hash against the sha256 Hugging Face records for that commit, so a
corrupted download can't be locked in. Standard library only. Review the diff
before committing it.

### Model files: `models.lock`

`models.lock` names every model file the stack loads, in any edition, with its
repository, exact revision, size and sha256. Pods with
`STACK_UNTRUSTED_VOLUME=1` load nothing else, and `scripts/fill-volume.sh`
fills a volume from it. An ordinary start takes only the revisions of Gemma,
MiLMMT, MMS and Coqui from it. Prefer safetensors when adding a model: a pickled file
(language ID, Omnilingual, Kokoro, Silero) can run code when it is loaded, so its
hash is what keeps it safe.

Two models are built, not downloaded: MADLAD 7B (CTranslate2 int8) and
FastConformer Lao (ONNX). The fill builds them again, and accepts only the same
bytes. A build that differs is kept aside as `<folder>.unchecked`, and the log
says how to record it. Not in the lock: Omnilingual's 7B card (`OMNI_LARGE=1`) and
MADLAD 3B (`MADLAD=3b`); with them an untrusted start refuses.

```bash
python3 server/model_lock.py list                          # what these settings load
python3 server/model_lock.py verify --volume /workspace    # check a volume
python3 scripts/lock-models.py                             # lock the revisions languages.toml now names
```

`constraints-vllm.txt` pins vLLM's environment (`/opt/vllm-venv`) as
`constraints.txt` does the stack's.

### Models, images and downloads

| What | Pinned by | Where |
|---|---|---|
| Shared models (Whisper, language ID, Hy-MT2, MADLAD 7B/3B, Kokoro, VoxCPM2) | exact Hugging Face revision | `[models]` in `languages.toml` |
| Silero VAD | a git **commit** (tag v6.2.3's; a tag can be moved), loaded by torch.hub | `[models.vad] ref` |
| Omnilingual ASR | a fairseq2 model card, one fixed checkpoint | `[models.omnilingual]` |
| Translator builds | `PROVENANCE.txt` (`<repo> @ <revision>`) beside each build | `/workspace/mt/…`, `/workspace/madlad-ct2` |
| Base image | tag **and digest** (`runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404@sha256:0a36…`, a tag can be re-pushed); the build also asserts torch 2.8 | `Dockerfile` `BASE_IMAGE`; to move it, `docker buildx imagetools inspect <tag>` and take `Digest:` |
| spaCy `en_core_web_sm` 3.8.0 | release wheel URL and sha256 (pip checks the `#sha256=` fragment), not `spacy download` | `scripts/install-deps.sh` |
| UniDic 3.1.0 (MeCab dictionary) | zip URL and sha256, unpacked with unidic's own routine, not `python -m unidic download` (which picks a URL from GitHub at install time) | `scripts/install-deps.sh` |
| `voxcpm` | `==2.0.3` | `scripts/prepare-voices.sh` |

## The Docker image

**What's in it.** The pinned `runpod/pytorch` base (torch 2.8, CUDA 12.8.1,
Ubuntu 24.04: the same image the RunPod pods run), `espeak-ng`, `lsof`,
`iproute2` and `curl`; every Python package from `scripts/install-deps.sh`
with `STRICT=1` (a missing optional extra fails the build); VoxCPM2's
virtualenv at `/opt/venv_voxcpm`; and this repository at `/opt/stack`. The
build fails if any import the server needs is missing, if spaCy's model
doesn't load, or if transformers isn't 4.x. The image and the pods share the
install script and base image, so the image can replace the stock one on
RunPod (`runpod-start.sh` sees the packages and skips its ~3 minutes of
installs).

**What's not in it: model weights.** They are ~38 GB, they change
independently of this code, and a mounted `/workspace` lets several machines
share one warm copy. They go on the volume on the first start.

**Users.** The image adds an unprivileged user `stack` (uid and gid 10001).
`docker-compose.yml` runs the stack as that user, after a one-shot
`volume-init` service (as root) re-owns the model volume to 10001:10001 (a
fresh volume needs nothing; one filled by an older root container is re-owned
once). The image's *default* user stays root on purpose: RunPod's start
command replaces the image's command and must `exec /start.sh`, whose SSH
server needs root, and RunPod mounts its network volume at `/workspace` owned
by root. Everything the stack writes at run time goes to `/workspace` or
`$HOME`.

**Not published.** The image is built locally (Compose) or by the manual
**Stack image** workflow, which also lints the scripts, runs the unit tests
inside it, checks the unprivileged user and the entrypoint's refusals, and
records the installed packages. Publishing it would redistribute the stack,
including GPL-3.0 binaries ([licences.md §8](licences.md#8-libraries)), so it
is a deliberate decision left disabled in the workflow.

## The volume

Everything big lives on `/workspace` (a Docker named volume, or a RunPod
network volume):

| Path | What |
|---|---|
| `/workspace/mt/hymt2-7b-nf4`, `/workspace/mt/madlad7b-ct2` | The translators, each with `PROVENANCE.txt` and (Hy-MT2) its `LICENSE.txt` |
| `/workspace/madlad-ct2` | MADLAD 3B (`MADLAD=3b`) |
| `/workspace/voices` | Piper voices (checked against `voices.lock`) |
| `/workspace/voices/voxcpm` | VoxCPM2 reference voices (copied from `voices/voxcpm/`, never overwritten) |
| `/workspace/hf-cache` | Hugging Face cache (Whisper, language ID, Kokoro, VoxCPM2, MMS, Coqui) |
| `/workspace/torch-cache`, `/workspace/fairseq2-cache` | Silero VAD, Omnilingual (Docker) |
| `/workspace/venv_voxcpm` | VoxCPM2's virtualenv (RunPod; the image has its own) |
| `/workspace/translation-open-stack` | This repository (RunPod) |
| `/workspace/logs/<pod id>/` | RunPod: that pod's logs (`stack.log`, `llmmt.log`, `llmmt-<model>.log`, `voxcpm.log`, `voxcpm-<port>.log`, `fatiman.log`, `krama.log`, `fclao.log`, `idle-stop.log`). Deleted by the next pod that starts once its pod has not run for `LOG_KEEP_DAYS` (7). Elsewhere these files are in `/workspace` itself, and the stack's own output goes where you send it (`docker compose logs`) |
| `/workspace/stack.log` | RunPod: where the start command sends every pod's output; it only says which pod logs where |
| `/workspace/.locks` | Who is building or downloading something for the whole volume, and what has started once (`scripts/volume.sh`) |
| `/workspace/.stack-token`, `/workspace/.stack-signing-key`, `/workspace/.stack-report-url` | Optional credential and report files (RunPod) |

A volume prepared for the non-profit edition holds MMS and ⛔ Piper voices:
don't hand it out ([licences.md §10](licences.md#10-before-you-deploy-commercially)).

## Repository layout and tests

| Path | What |
|---|---|
| `languages.toml` | Which model serves each language, and every shared model's pinned revision (`[models]`); edit this one. |
| `profiles/` | Hardware profiles: devices, smaller models and script defaults per setup ([Profiles](#profiles-and-devices)). |
| `Dockerfile`, `docker-compose.yml`, `.env.example` | The Docker path. |
| `constraints.txt`, `constraints-voxcpm.txt`, `constraints-vllm.txt`, `voices.lock`, `models.lock` | The pins ([Pins and the supply chain](#pins-and-the-supply-chain)). |
| `server/` | The server (`server.py`, the entry point, with `pipeline.py`, `connection.py`, `rooms.py` and `handlers.py`), config (`stack_config.py`), tokens (`stack_auth.py`), licences as data (`licences.py`), the VoxCPM2 service, and the rest: every file in the [module map](dev/architecture.md#module-map). |
| `server/engines/` | The recognisers, translators and voices, one file each, and the routing between them ([adding-an-engine.md](dev/adding-an-engine.md)). |
| `services/omni-stt/` | A stand-alone Omnilingual recognition service ([its README](../services/omni-stt/README.md)). |
| `scripts/`, `scripts/runpod/` | Start, install, download and build scripts ([Scripts](#scripts)). |
| `tests/` | Unit tests (no GPU, no models, no server); `tests/test_protocol.py`, the real server on CPU with stand-in models; `tests/audio/`, short test clips. |
| `tools/` | Tools against a running stack ([Tools](#tools)). |
| `voices/voxcpm/` | The VoxCPM2 reference voices. |
| `docs/`, `eval/` | Documentation (contributors' docs in `docs/dev/`), and the evaluations' data ([eval/README.md](../eval/README.md)). |

Every `tests/test_*.py` except `test_protocol.py` needs no GPU and runs under
pytest, all in one process from the repository root (`pytest.ini`), as the
`checks` job in `.github/workflows/checks.yml` runs them. The eSpeak NG case
is skipped without `espeak-ng`, the batched-model cases without torch, and
`test_protocol.py` without its packages (below):

```bash
pip install pytest numpy scipy websockets
python -m pytest                                  # everything
python -m pytest tests/test_engines.py -k chain   # one file, some tests
python3 server/stack_config.py check
```

The protocol tests start the real `server/server.py` on CPU with stand-in
models (whisper tiny, t5-small, two Piper voices; ~0.6 GB downloaded once) and
check auth, limits, the hello message, frame sizes, `route=to`, `cands` and
concurrent connections. They run in CI (`.github/workflows/protocol.yml`) and
take about a minute once the models are cached:

```bash
pip install torch==2.8.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements-test.txt
python -m pytest tests/test_protocol.py -v
```

On a GPU, after any model or dependency change: `tools/smoke.py`
([user guide](user-guide.md#verify-with-the-smoke-test)).
