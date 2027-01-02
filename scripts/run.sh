#!/usr/bin/env bash
# Start the stack the way it is actually measured and run. Every flag here was
# chosen against a number, not a preference — see docs/dev/lessons-learned.md,
# "Latency and throughput".
#
#   EDITION=nonprofit|commercial|both bash scripts/run.sh [langs] [srcs]
#
# EDITION picks the voices whose licences fit the deployment (docs/licences.md §2):
#   nonprofit  (default) every configured voice, including Meta's MMS (CC-BY-NC)
#              for Haitian Creole and the non-commercial Piper voices.
#   commercial only what server/licences.py classifies as commercially usable:
#              no ⛔ voice or model ever loads, ❓ ones only with a
#              [licence_review] entry; the [<lang>.commercial] voices replace the
#              others (Coqui OpenBible for Haitian Creole, VoxCPM2 for ko tr ru ar
#              id sw vi); fa and ro get eSpeak NG only. The server enforces it
#              (--edition); check first: python3 server/stack_config.py check --edition commercial
# VoxCPM2 (Apache 2.0) speaks its languages when prepare-voices.sh has installed
# it; otherwise their fallback voice (MMS in nonprofit, eSpeak NG) or text only.
# In commercial it runs one instance per GPU by default (VOXCPM_INSTANCES, below).
# VOICES_DIR (default /workspace/voices): the Piper voices, as fetch-voices.sh puts them.
# OMNI_LARGE=1: Lao and Khmer on Omnilingual's 7B card (omni = "large" in languages.toml),
#   ~20 GB more; STACK_PROFILE=cuda-80gb sets it. Without it they use the 300M card.
# STACK_TOKEN, if set, is required from every client (Authorization: Bearer <token>;
# see docs/dev/protocol.md).
#
# Reads models from the warm cache on /workspace, so on a pod with the network
# volume attached this starts in about a minute.
set -euo pipefail
# STACK_HOME: where models, voices and caches live (a pod's volume, /workspace by default;
# any folder on your own machine).
W="${STACK_HOME:-/workspace}"
# RunPod's PyTorch image sets HF_HUB_ENABLE_HF_TRANSFER=1 without the hf_transfer package,
# and then EVERY Hugging Face download fails ("hf_transfer ... not available"). That quietly
# disabled language ID on launcher-started pods: every source was served as English (2026-09-29).
python3 -c "import hf_transfer" 2>/dev/null || export HF_HUB_ENABLE_HF_TRANSFER=0
DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$DIR/.." && pwd)"   # the repository: server/ lives there
# STACK_PROFILE: the hardware profile's script defaults (profiles/<name>.toml [env]).
# shellcheck source=profile-env.sh
. "$DIR/profile-env.sh"
# shellcheck source=volume.sh
. "$DIR/volume.sh"              # LOG_DIR: this pod's own on RunPod, $W elsewhere
ulimit -c 0 2>/dev/null || true # no core dumps: one holds the process's memory, speech included
# A crash inside a native library (a GPU runtime, a model loader) prints the Python
# stack of every thread instead of only "Segmentation fault".
export PYTHONFAULTHANDLER="${PYTHONFAULTHANDLER:-1}"
LANGS="${1:-${LANGS:-en,es,fr,pt,de,ru,uk,zh,ja,km,lo,ht,ar,hi,vi,ko,tl,fa,id,tr,bn,ur,it,sw,ro}}"
SRCS="${2:-${SRCS:-en,es,fr,pt,de,ru,uk,it,zh,ja,ko,sw,km,lo,ht,ar,hi,vi,tl,fa,id,tr,bn,ur,ro}}"
export HF_HOME="${HF_HOME:-$W/hf-cache}"
# Omnilingual's and Silero's caches with the models, not in $HOME (the Docker and RunPod starts set the same).
export TORCH_HOME="${TORCH_HOME:-$W/torch-cache}"
export FAIRSEQ2_CACHE_DIR="${FAIRSEQ2_CACHE_DIR:-$W/fairseq2-cache}"
# Less fragmentation: the default allocator holds on to blocks it cannot reuse, and the full stack
# (25 languages + VoxCPM2) sits right at a 32 GB card's limit.
export PYTORCH_CUDA_ALLOC_CONF="${PYTORCH_CUDA_ALLOC_CONF:-expandable_segments:True}"
# VoxCPM2: how many sentences a service decodes at once (its batch; see below). Set before
# `check` so it reports the same number. VOXCPM_MAX_INFLIGHT, when set, caps what the server
# sends each instance; unset, it sends what each instance's /health says (its batch).
export VOXCPM_BATCH="${VOXCPM_BATCH:-16}"
EDITION="${EDITION:-nonprofit}"
case "$EDITION" in
  nonprofit)  VOICE_ARGS=(--mms) ;;
  commercial) VOICE_ARGS=(--coqui) ;;
  # One server for both kinds of client (Lithos Talk and Live Translation): each
  # connection gets the voices its token's edition allows (server.py, connection_edition).
  both)       VOICE_ARGS=(--mms --coqui) ;;
  *) echo "EDITION must be nonprofit, commercial or both (got '$EDITION')" >&2; exit 1 ;;
esac
echo "edition: $EDITION"
# What this edition serves, per language, with licences (and a non-zero exit if
# commercial would load a model it may not): printed before anything loads.
python3 "$ROOT/server/stack_config.py" check --edition "$EDITION"

# Models and revisions: languages.toml [models] (docs/user-guide.md, "Replace a model or a revision").
cfg() { python3 "$ROOT/server/stack_config.py" get "$1"; }
ASR_MODEL="$(cfg models.whisper.model)"
ASR_MULTI="$(cfg models.whisper.multi_model)"
ASR_ARGS=(--asr-model "$ASR_MODEL" --asr-multi-model "${ASR_MULTI:-$ASR_MODEL}" --asr-revision "$(cfg models.whisper.revision)"
          --asr-multi-revision "$(cfg models.whisper.multi_revision)")
# A translator built from another revision than languages.toml names: say so
# (prepare-mt.sh rebuilds it; runpod-start.sh and the Docker entrypoint run it first).
stamp() {
  local want; want="$(cfg "models.$2.repo") @ $(cfg "models.$2.revision")"
  if [ -f "$1/PROVENANCE.txt" ] && [ "$(head -1 "$1/PROVENANCE.txt")" != "$want" ]; then
    echo "WARNING: $1 was built from '$(head -1 "$1/PROVENANCE.txt")', languages.toml asks for '$want': run scripts/prepare-mt.sh" >&2
  fi
  return 0
}

# Translation: Hy-MT2 for the 36 languages it supports, MADLAD 7B for the rest,
# both built by prepare-mt.sh. Falls back to the older MADLAD 3B if not built yet.
MT_ARGS=()
# MADLAD=3b: the smaller fallback translator, to fit a 32 GB card (docs/user-guide.md,
# "Fitting a 32 GB card"): ~5 GB less, at some cost to Swahili and Haitian Creole.
if [ "${MADLAD:-7b}" = 3b ] && [ -f "$W/madlad-ct2/model.bin" ]; then
  MT_ARGS+=(--mt-ct2 "$W/madlad-ct2"); stamp "$W/madlad-ct2" madlad3b
elif [ -f "$W/mt/madlad7b-ct2/model.bin" ]; then
  MT_ARGS+=(--mt-ct2 "$W/mt/madlad7b-ct2"); stamp "$W/mt/madlad7b-ct2" madlad
elif [ -f "$W/madlad-ct2/model.bin" ]; then
  echo "note: MADLAD 7B not built (bash scripts/prepare-mt.sh) — using MADLAD 3B"
  MT_ARGS+=(--mt-ct2 "$W/madlad-ct2"); stamp "$W/madlad-ct2" madlad3b
else
  echo "note: no CTranslate2 model — MT will run through transformers (slower)"
fi
# HYMT_QUANT=bf16 (AMD; prepare-mt.sh): the full-precision build; otherwise the 4-bit one.
HYMT_DIR="$W/mt/hymt2-7b-nf4"
[ "${HYMT_QUANT:-nf4}" = bf16 ] && HYMT_DIR="$W/mt/hymt2-7b-bf16"
if [ "${STACK_UNTRUSTED_VOLUME:-0}" = 1 ]; then
  # The release, checked (untrusted-start.sh), and made 4-bit as it loads (engines/hymt.py).
  HYMT_DIR="$W/$(python3 "$ROOT/server/model_lock.py" dir hymt)"
  [ "${HYMT_QUANT:-nf4}" = bf16 ] || export HYMT_LOAD_NF4=1
fi
# HYMT=0: not loaded; each language that names it uses its LLM server, then MADLAD (server/stack_config.py,
# without_hymt). auto: loaded here; the RunPod starts make it 0 when Gemma runs at 8 bits (start-llmmt.sh).
if [ "${HYMT:-auto}" = 0 ]; then
  echo "without Hy-MT2 (HYMT=0): its languages use Gemma (llmmt) while it answers, else MADLAD"
elif [ -f "$HYMT_DIR/config.json" ]; then
  MT_ARGS+=(--hymt "$HYMT_DIR"); stamp "$HYMT_DIR" hymt
else
  echo "note: Hy-MT2 not built (bash scripts/prepare-mt.sh) — MADLAD translates every language"
fi

# VoxCPM2 voice services, from their own venv on the volume: one instance per GPU the plan
# gives it (server/stack_config.py voxcpm_plan). An instance decodes VOXCPM_BATCH sentences
# (16) at once on its GPU (nano-vllm-voxcpm), and commercial routes ten languages to it, so there:
#   VOXCPM_INSTANCES=auto (the commercial default): one on the main GPU (GPU 0, with the rest of
#     the stack) plus one on each other GPU with >= 10 GB, up to VOXCPM_MAX_INSTANCES (4);
#     "1" is the nonprofit default (today's single instance), "0" = none (like VOXCPM=0);
#   VOXCPM_GPUS=0,1: exactly these GPUs, in order (two on one GPU only split its batch);
#   VOXCPM_BATCH (16): sentences one instance decodes at once; it says so on /health, and the
#     server sends it that many. It answers 503 rather than queue past its batch.
#     VOXCPM_KV_BLOCKS / VOXCPM_MAX_LEN size its cache (server/voxcpm_service.py, Memory).
#     With every instance full a sentence waits in the server for the first free one, up to
#     VOXCPM_QUEUE_S (2 s), then goes to the next voice in its chain (eSpeak NG at the end of
#     every commercial chain); with no voice after VoxCPM2 (km lo tl) up to VOXCPM_WAIT_S (15 s).
# Instances listen on 8791, 8792, ...; the server gets every URL that came up.
VOXCPM_VENV="${VOXCPM_VENV:-$W/venv_voxcpm}"
VOXCPM_LOG="${VOXCPM_LOG:-$LOG_DIR/voxcpm.log}"
# nvidia-smi numbers GPUs by PCI bus, CUDA by default fastest first: make CUDA_VISIBLE_DEVICES mean
# the same GPU to both.
export CUDA_DEVICE_ORDER="${CUDA_DEVICE_ORDER:-PCI_BUS_ID}"
vox_health() { curl -sf -m 5 "http://127.0.0.1:$1/health" >/dev/null 2>&1; }
vox_running() { pgrep -f "server/voxcpm_service[.]py --port $1( |\$)" >/dev/null; }
vox_log() { if [ "$1" = 8791 ]; then echo "$VOXCPM_LOG"; else echo "${VOXCPM_LOG%.log}-$1.log"; fi; }
if [ "${VOXCPM:-1}" = 1 ] && [ -x "$VOXCPM_VENV/bin/python" ]; then
  VOX_PLAN="$(python3 "$ROOT/server/stack_config.py" voxcpm-plan --edition "$EDITION")"
  VOX_PORTS=()
  while read -r gpu port; do
    [ -n "$port" ] || continue
    VOX_PORTS+=("$port")
    # Already running (e.g. the server alone was restarted)? A busy service can miss a quick
    # health check, so look for the process too, or a second copy loads and wastes ~7 GB.
    if vox_running "$port" || vox_health "$port"; then
      echo "VoxCPM2 on :$port already running"
      continue
    fi
    # languages.toml [models.voxcpm]; VOXCPM_REV in the environment wins. The instances start
    # together and warm up in parallel.
    if [ "$gpu" = - ]; then dev=(); else dev=(env "CUDA_VISIBLE_DEVICES=$gpu"); fi
    HF_HUB_OFFLINE=1 "${dev[@]}" "$VOXCPM_VENV/bin/python" -u "$ROOT/server/voxcpm_service.py" --port "$port" \
      --repo "$(cfg models.voxcpm.repo)" \
      --revision "${VOXCPM_REV:-$(cfg models.voxcpm.revision)}" > "$(vox_log "$port")" 2>&1 &
    echo "starting VoxCPM2 on :$port, GPU ${gpu/-/(default)} (log: $(vox_log "$port"))"
  done <<< "$VOX_PLAN"
  # No waiting here. The server starts loading its own models now, alongside VoxCPM2's
  # warm-up (~2 min on a fast host, 472 s on a slow one, 2026-09-29), and waits for the
  # services itself after its models and before warm-up and "ready" (engines/voxcpm.py,
  # wait_ready: up to VOXCPM_START_WAIT_S, 600 s from the server's start; an instance whose
  # process has gone is given up on, as this script used to). Waiting here first added the
  # two together: 2 min 40 s of every start (2026-10-01).
  if [ "${#VOX_PORTS[@]}" -gt 0 ]; then
    VOX_URLS=()
    for port in "${VOX_PORTS[@]}"; do VOX_URLS+=("http://127.0.0.1:$port"); done
    VOICE_ARGS+=(--voxcpm "$(IFS=,; echo "${VOX_URLS[*]}")")
    # Which languages it speaks: `voxcpm = true` in languages.toml for the edition, or VOXCPM_LANGS.
    [ -n "${VOXCPM_LANGS:-}" ] && VOICE_ARGS+=(--voxcpm-langs "$VOXCPM_LANGS")
  fi
fi

# Fatiman-TTS-v2 (CC-BY-4.0): Haitian Creole's first voice when ht is served, in its own
# venv (scripts/prepare-fatiman.sh) as services/fatiman-tts/server.py on FATIMAN_PORT (8799),
# on the main GPU (Pocket TTS: ~1 GB, up to TTS_SLOTS=16 sentences batched). The server
# finds it through FATIMAN_URL and a token made for this start; Coqui OpenBible and MMS stay
# behind it in [ht]'s chain. FATIMAN=0 leaves it out.
FATIMAN_VENV="${FATIMAN_VENV:-$W/venv_fatiman}"
FATIMAN_PORT="${FATIMAN_PORT:-8799}"
if [ "${FATIMAN:-1}" = 1 ] && [[ ",$LANGS," == *,ht,* ]] && [ -x "$FATIMAN_VENV/bin/python" ] \
   && [ -f "${FATIMAN_DIR:-$W/models/fatiman}/model.safetensors" ]; then
  FATIMAN_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
  if pgrep -f "fatiman-tts/server[.]py" >/dev/null; then
    # A token is made per start, so a service left from an earlier one is restarted with this one.
    pkill -f "fatiman-tts/server[.]py" || true
    sleep 1
  fi
  HF_HUB_OFFLINE=1 PORT="$FATIMAN_PORT" STT_TOKEN="$FATIMAN_TOKEN" FATIMAN_DIR="${FATIMAN_DIR:-$W/models/fatiman}" \
    TTS_VOICES="${FATIMAN_VOICES:-female6,man2}" \
    "$FATIMAN_VENV/bin/python" -u "$ROOT/services/fatiman-tts/server.py" > "${FATIMAN_LOG:-$LOG_DIR/fatiman.log}" 2>&1 &
  echo "starting Fatiman (Haitian Creole voice) on :$FATIMAN_PORT (log: ${FATIMAN_LOG:-$LOG_DIR/fatiman.log})"
  export FATIMAN_URL="http://127.0.0.1:$FATIMAN_PORT" FATIMAN_TOKEN
elif [ "${FATIMAN:-1}" = 1 ] && [[ ",$LANGS," == *,ht,* ]]; then
  echo "note: Fatiman not installed (bash scripts/prepare-fatiman.sh) — Haitian Creole speaks with Coqui OpenBible / MMS"
fi

# Live recognisers for simultaneous rooms (server/engines/live_stt.py): krama hears Khmer
# (its venv, on the main GPU: 3.35 GB measured, capped at KRAMA_GPU_MEM_GB=4; up to 24 streams) and FastConformer Lao hears Lao (the
# stack's own Python, on the CPU: ~4 streams per vCPU), each as its service from services/,
# installed by scripts/prepare-live-stt.sh. One token made per start opens both. LIVE_STT=0
# starts neither; KRAMA=0 / FCLAO=0 one. EDITION=commercial leaves krama out unless reviewed
# (its licence is unclear: server/licences.py), so it is not started there either.
LIVE_STT_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
live_started=0
start_live() {   # name port python dir log env...
  local name="$1" port="$2" py="$3" dir="$4" log="$5"; shift 5
  pkill -f "$dir/server[.]py" 2>/dev/null || true    # a token is made per start: restart an old one
  (cd "$dir" && env HF_HUB_OFFLINE=1 PORT="$port" STT_TOKEN="$LIVE_STT_TOKEN" SILERO_PATH="$W/models/silero_vad.onnx" \
     "$@" "$py" -u "$dir/server.py" > "$log" 2>&1 &)
  echo "starting $name on :$port (log: $log)"
  live_started=1
}
KRAMA_VENV="${KRAMA_VENV:-$W/venv_krama}"
# In commercial only with KRAMA=1, after your own review in [licence_review] (else the server refuses it anyway).
KRAMA_ON="${KRAMA:-auto}"; [ "$KRAMA_ON" = auto ] && { [ "$EDITION" = commercial ] && KRAMA_ON=0 || KRAMA_ON=1; }
if [ "${LIVE_STT:-1}" = 1 ] && [ "$KRAMA_ON" = 1 ] && [[ ",$SRCS," == *,km,* || ",$LANGS," == *,km,* ]]; then
  if [ -x "$KRAMA_VENV/bin/python" ] && [ -f "${KRAMA_PT_DIR:-$W/models/krama-pt}/model.safetensors" ]; then
    start_live krama "${KRAMA_PORT:-8797}" "$KRAMA_VENV/bin/python" "$ROOT/services/krama-stt" "${KRAMA_LOG:-$LOG_DIR/krama.log}" \
      KRAMA_PT_DIR="${KRAMA_PT_DIR:-$W/models/krama-pt}" KRAMA_GPU_MEM_GB="${KRAMA_GPU_MEM_GB:-4}"
    export KRAMA_URL="http://127.0.0.1:${KRAMA_PORT:-8797}"
  else
    echo "note: krama not installed (bash scripts/prepare-live-stt.sh) — Khmer streams with Omnilingual's turns"
  fi
fi
if [ "${LIVE_STT:-1}" = 1 ] && [ "${FCLAO:-1}" = 1 ] && [[ ",$SRCS," == *,lo,* || ",$LANGS," == *,lo,* ]]; then
  if [ -f "${FCLAO_DIR:-$W/models/fc-lao}/stream.json" ]; then
    start_live "FastConformer Lao" "${FCLAO_PORT:-8798}" python3 "$ROOT/services/lao-stt" "${FCLAO_LOG:-$LOG_DIR/fclao.log}" \
      MODEL_DIR="${FCLAO_DIR:-$W/models/fc-lao}" LAO_BLANK_PENALTY="${LAO_BLANK_PENALTY:-1,3,14}" LAO_FINAL_BEAM=0 \
      STT_MAX_CONNECTIONS="${FCLAO_STREAMS:-8}"     # Live Translation's stock-fixed decoding
    export FCLAO_URL="http://127.0.0.1:${FCLAO_PORT:-8798}"
  else
    echo "note: FastConformer Lao not exported (bash scripts/prepare-live-stt.sh, HF_TOKEN) — Lao streams with Omnilingual's turns"
  fi
fi
# A streaming recogniser for English in simultaneous rooms of the alignatt policy (server/first_pass.py), a trial: off
# unless NEMOTRON=1. krama's venv has the transformers it needs.
if [ "${NEMOTRON:-0}" = 1 ] && [[ ",$SRCS," == *,en,* ]]; then
  NEMOTRON_DIR="${NEMOTRON_DIR:-$W/$(python3 "$ROOT/server/model_lock.py" dir nemotron)}"
  if [ -x "$KRAMA_VENV/bin/python" ] && [ -f "$NEMOTRON_DIR/model.safetensors" ]; then
    start_live nemotron "${NEMOTRON_PORT:-8796}" "$KRAMA_VENV/bin/python" "$ROOT/services/nemotron-stt" \
      "${NEMOTRON_LOG:-$LOG_DIR/nemotron.log}" NEMOTRON_DIR="$NEMOTRON_DIR" NEMOTRON_DELAY_MS="${NEMOTRON_DELAY_MS:-160}" \
      STT_MAX_CONNECTIONS="${NEMOTRON_STREAMS:-8}"
    export NEMOTRON_URL="http://127.0.0.1:${NEMOTRON_PORT:-8796}"
  else
    echo "note: nemotron not installed (NEMOTRON=1 bash scripts/prepare-live-stt.sh) — English streams with Whisper's passes"
  fi
fi
[ "$live_started" = 1 ] && export LIVE_STT_TOKEN

# eSpeak NG: the last voice of every language it speaks (VoxCPM2's overflow; fa and ro in
# commercial). A separate process per sentence (GPL-3.0, run, not linked: docs/licences.md §8).
if [ "${ESPEAK:-1}" = 1 ]; then
  if command -v espeak-ng >/dev/null; then VOICE_ARGS+=(--espeak)
  else echo "note: espeak-ng not installed — no last-resort voice (VoxCPM2 overflow is silent; fa, ro text only)"; fi
fi

[ -n "${STACK_TOKEN:-}" ] && echo "access token required (STACK_TOKEN set)"

# Refuse to start on a port something else already holds: a second server binds
# nothing, logs "address already in use", and leaves the OLD build serving while
# everything looks fine. That cost a debugging round.
if command -v lsof >/dev/null && lsof -ti tcp:8790 >/dev/null 2>&1; then
  echo "port 8790 is already in use by pid $(lsof -ti tcp:8790) — stop it first" >&2
  exit 1
fi

# --asr-model large-v3 (languages.toml [models.whisper]): +0.20s for proper nouns and
#   capitalisation, and it REPLACES the multilingual model rather than adding one
#   (multi_model = "" passes the same name), so VRAM goes down.
# --endpoint-ms 900: +0.20s, fewer sentences cut mid-thought.
# --max-utterance-s 12: only bites on genuinely unbroken speech.
exec python3 -u "$ROOT/server/server.py" \
  --langs "$LANGS" --srcs "$SRCS" \
  "${ASR_ARGS[@]}" \
  --xeng --omni --kokoro "${VOICE_ARGS[@]}" --edition "$EDITION" \
  --voices-dir "${VOICES_DIR:-$W/voices}" \
  --endpoint-ms 900 --max-utterance-s 12 \
  "${MT_ARGS[@]}" \
  --port 8790
