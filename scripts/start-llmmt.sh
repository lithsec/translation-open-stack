#!/usr/bin/env bash
# Start the LLM translators languages.toml names with `llmmt` (Gemma 4 31B on :8101, MiLMMT-46 12B on :8102)
# in vLLM beside the stack, when the GPU has room for them. Without them the stack still serves: each llmmt
# direction uses its next translator (Hy-MT2 or MADLAD) and switches over by itself once the server answers
# (engines/llmmt.py checks every 30 s). So this runs in the background and the stack starts at once.
#
#   bash scripts/start-llmmt.sh            (scripts/runpod/runpod-start.sh runs it; logs to $LLMMT_LOG)
#
# LLMMT     auto (default): Gemma when one GPU has room for it beside the stack (below); gemma, milmmt or
#           gemma,milmmt: those, without the check (STACK_UNTRUSTED_VOLUME=1 checks gemma all the same); 0: none.
# EDITION=commercial: Gemma only (auto or gemma as above). Gemma 4 is Apache-2.0 (✅ in server/licences.py);
#           MiLMMT-46 is under Google's Gemma Terms of Use (restricted), which commercial leaves out unless
#           [licence_review] names it (Lao then uses Gemma 4, its second server line in languages.toml), so
#           milmmt is skipped here, with a log line, even when LLMMT names it. In nonprofit, auto starts Gemma
#           only too: Lao uses it until a MiLMMT server answers.
#
# Room, for auto, in GiB. The stack once warm, with all 25 languages (EDITION=both, without Omnilingual's 7B) held
# 44.5 on an 80 GB A100 (January 2027): the server 26.5, VoxCPM2 9.9, krama (hears Khmer live) 3.8 and Fatiman
# (Haitian Creole's voice) 3.8; FastConformer Lao runs on the CPU. So 37, and 4 each for krama and Fatiman when they
# run. With Omnilingual's 7B card (OMNI_LARGE=1) 53 in all, as before: measured in commercial, 46 with the 7B and
# without those two (eval/2026-11-commercial-edition); not measured with EDITION=both. SPARE_GB (2) more stays free
# beside the rounding. Gemma takes GEMMA_GB, as vLLM's share GEMMA_GB / total:
#   w4   32: 23.5 that is not cache (weights 19.8, the rest for running) and 8 or more of cache. One request of
#        8192 tokens, the longest allowed, needs 5-7; a sentence takes a few hundred, so some 30 fit at once.
#   fp8  49 where there is room, 44 at least: 12 more of weights (31.7), and 36 in all that is not cache. The
#        choice of weights and card goes by the 44; what the card has beyond that, up to 49, is more cache: more
#        sentences at once. Its cache is given to vLLM as a size (--kv-cache-memory-bytes), not left to be measured:
#        vLLM counts as its own what the stack loads meanwhile, and a first start on a 96 GB card (January 2027)
#        found too little left for one request, where the second, with the stack loaded, had 8.4 and needed about 5.
# Sizes are nvidia-smi's MiB / 1024, rounded down: a 96 GB card is 95 here, an H100 NVL 93, an 80 GB card 79 or 80.
# One GPU: total >= stack + Gemma + 2, so w4 on 80 GB (45 + 32 + 2 = 79), and with the 7B on 96 GB (53 + 32 + 2 = 87).
# fp8 (45 + 44 + 2 = 91, with the 7B 99) needs less when it replaces Hy-MT2 (HYMT, below): then it has its 49 on an
# H100 NVL (37 + 49 + 4 = 90 of 93), and with the 7B 46 on a 96 GB card (45 + 46 + 4 = 95) and 44 on the NVL.
# Several GPUs: Gemma goes on the last one, if it has GEMMA_GB + 4 (+ 16 with STACK_PROFILE=cuda-2gpu, which puts
# recognition and the voices there).
#
# HYMT      auto (default): without Hy-MT2 when Gemma at 8 bits is chosen (below): what it translated, in both
#           directions, goes to Gemma, with MADLAD behind it, and its memory counts as free (HYMT_GB, 8: about 9 were
#           seen). 1: with it, always; 0: never. With 4-bit Gemma or none, auto keeps it. The start asks
#           `start-llmmt.sh hymt` before it fetches or loads a model; that prints 1 (load it) or 0. So fp8 needs 83
#           (37 + 44 + 2) on one card, and with the 7B 91 (45 + 44 + 2).
#
# GEMMA_MAX_LEN (8192) is prompt and answer together. The stack's own prompts stay under about 2,500 (600 characters
# of earlier text, 300 of its translation, the sentence, 600 tokens of answer), but a prompt pack may have a line of
# 32,000 characters (server/gathering.py), so 8192 stays. A shorter limit frees no cache; it only lets vLLM start
# with less, so a start that found too little memory is tried again with 4096 (below).
#
# GEMMA_QUANT  auto: fp8 where it has room and 4 GB stay free (not 2), else w4, else none: for pods that get
#           whatever card is free. So 85 on one card, 93 with the 7B (an H100 NVL), and never an 80 GB card.
#           w4 (default): Google's 4-bit QAT weights (google/gemma-4-31B-it-qat-w4a16-ct, ~20 GB).
#           fp8: RedHatAI/gemma-4-31B-it-FP8-dynamic (Apache-2.0, ~32 GB). On a domain test it scored as full
#           precision did and far above 4-bit out of English into Khmer (major errors 7% against 43%); into English
#           and into Lao the three were close (eval/2026-12-gemma-precision-domain). Khmer goes to Gemma only with
#           these (llmmt_weights in languages.toml). It is served under languages.toml's model id too
#           (--served-model-name), so no language line changes. A GPU of its own needs 48 GB (44 + 4).
#
# On a pod nobody watches (STACK_UNTRUSTED_VOLUME=1, which STACK_DOWNLOAD=1 sets too) a Gemma that stops, or has not
# answered after LLMMT_START_S (1200), is started again, up to LLMMT_TRIES (4) times in a row: the first may have
# raced the stack for the card, so the next wait until the stack is up, and then ask for what is free. What it is
# doing goes to $STACK_LLMMT_STATE in a word or two: off, no room, starting, serving w4|fp8, retrying, failed.
#
# vLLM: the stack's image has it (VLLM_VENV=/opt/vllm-venv); on another image it is installed on the volume at the
# first start (~10 GB, ~5 min). The weights are the revision models.lock names (~20 GB to HF_HOME, the first time).
# Compiled code is not kept on the volume: each new container compiles again (40-54 s in the logs of eval/2026-11-
# commercial-edition; start to ready there, 3-4 min). With STACK_UNTRUSTED_VOLUME=1 (untrusted-start.sh) the weights
# are checked and copied to the container's disk first. vLLM needs ninja on PATH for FlashInfer, and its FlashInfer
# sampler off on these images (eval/2026-10-de-ru-ro).
#
# What it keeps: no prompt, no translation. vLLM 0.31.0 logs neither by default (--enable-log-requests and
# --enable-log-outputs are off; its access log has paths only); they are switched off here by name so that
# neither another default nor an environment variable of the pod's can turn them on.
set -uo pipefail
MODELS_TOKEN="${STACK_MODELS_TOKEN:-}"; unset STACK_MODELS_TOKEN      # for model_lock.py below, not for vLLM
# shellcheck source=volume.sh
. "$(cd "$(dirname "$0")" && pwd)/volume.sh"   # W, LOG_DIR, vlock
# shellcheck source=group.sh
. "$(cd "$(dirname "$0")" && pwd)/group.sh"    # OWN_GROUP, end_group
# Renamed into place: the server must not read it half written, as nothing.
state() { [ -z "${STACK_LLMMT_STATE:-}" ] || { echo "$*" > "$STACK_LLMMT_STATE.new" && mv -f "$STACK_LLMMT_STATE.new" "$STACK_LLMMT_STATE"; }; }
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HYMT="${HYMT:-auto}"
case "$HYMT" in auto|0|1) ;; *) echo "== llmmt: HYMT must be auto, 1 or 0 (got '$HYMT')" >&2; exit 1 ;; esac
if [ "${1:-}" = hymt ]; then
  if [ "$HYMT" = auto ]; then
    HYMT=1
    # Not for a Gemma that cannot start: a pod that serves others' volumes installs no vLLM.
    if [ "${STACK_UNTRUSTED_VOLUME:-0}" != 1 ] || [ -x "${VLLM_VENV:-$W/vllm-venv}/bin/vllm" ]; then
      plan="$(LLMMT_DRY_RUN=1 STACK_LLMMT_STATE='' bash "$0" || true)"
      if grep -qE '^== llmmt: (.* )?gemma .*on GPU .*Gemma weights fp8;' <<< "$plan"; then HYMT=0; fi
    fi
  fi
  echo "$HYMT"; exit 0
fi
LLMMT="${LLMMT:-auto}"
LLMMT_LOG="${LLMMT_LOG:-$LOG_DIR/llmmt.log}"
VLLM_VENV="${VLLM_VENV:-$W/vllm-venv}"
VLLM_VERSION="${VLLM_VERSION:-0.31.0}"
GEMMA_QUANT="${GEMMA_QUANT:-w4}"
GEMMA_MAX_LEN="${GEMMA_MAX_LEN:-8192}"
GEMMA_MODEL="google/gemma-4-31B-it-qat-w4a16-ct"   # the id languages.toml's lines name, whatever the weights
SPARE_GB=2
FP8_GB=49 FP8_LEAST_GB=44 FP8_NOT_CACHE_GB=36
AUTO_FP8_SPARE_GB=4
MILMMT_MODEL="xiaomi-research/MiLMMT-46-12B-v1.0"
serves() { [[ ",${LANGS:-$1},${SRCS:-$1}," == *",$1,"* ]]; }      # all 25 when neither is set
STACK_GB=37
krama="${KRAMA:-auto}"
[ "$krama" != auto ] || { [ "${EDITION:-nonprofit}" = commercial ] && krama=0 || krama=1; }     # as run.sh
if [ "${LIVE_STT:-1}" = 1 ] && [ "$krama" = 1 ] && serves km; then
  STACK_GB=$((STACK_GB + $(awk -v g="${KRAMA_GPU_MEM_GB:-4}" 'BEGIN { print int(g) + (g > int(g)) }')))
fi
if [ "${NEMOTRON:-0}" = 1 ] && serves en; then STACK_GB=$((STACK_GB + 4)); fi
if [ "${FATIMAN:-1}" = 1 ] && serves ht; then STACK_GB=$((STACK_GB + 4)); fi
[ "${OMNI_LARGE:-0}" = 1 ] && STACK_GB=53
HYMT_GB="${HYMT_GB:-8}"
[ "$HYMT" != 0 ] || STACK_GB=$((STACK_GB - HYMT_GB))

if [ "$LLMMT" = 0 ]; then echo "== llmmt: off (LLMMT=0)"; state off; exit 0; fi

# GPU totals in GB, one per line (LLMMT_GPUS_GB="96" or "48 48" stands in for nvidia-smi, for tests).
gpus=${LLMMT_GPUS_GB:-$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | awk '{printf "%d ", $1/1024}')}
read -r -a GB <<< "$gpus"
models=() gpu="" util=""
# A card that holds Gemma at $1 GB: its own, the last of several (profiles/cuda-2gpu puts recognition and the
# voices, ~16 GB, there too), or the one it shares with the whole stack. Nothing when there is none.
room() {      # GB [SPARE]
  local n=${#GB[@]} shared=0
  [ "${STACK_PROFILE:-}" = cuda-2gpu ] && shared=16
  if [ "$n" -ge 2 ] && [ "${GB[$((n - 1))]}" -ge $(($1 + 4 + shared)) ]; then echo $((n - 1))
  elif [ "$n" -ge 1 ] && [ "${GB[0]}" -ge $((STACK_GB + $1 + ${2:-$SPARE_GB})) ]; then echo 0; fi
}
with_hymt=$STACK_GB SPARE=$SPARE_GB grow=0
# fp8 takes Hy-MT2's place, unless HYMT=1.
case "$GEMMA_QUANT" in auto|fp8) [ "$HYMT" != auto ] || STACK_GB=$((STACK_GB - HYMT_GB)) ;; esac
if [ "$GEMMA_QUANT" = auto ]; then
  if [ -n "$(room "${GEMMA_GB:-$FP8_LEAST_GB}" "$AUTO_FP8_SPARE_GB")" ]; then GEMMA_QUANT=fp8 SPARE=$AUTO_FP8_SPARE_GB; else GEMMA_QUANT=w4 STACK_GB=$with_hymt; fi
fi
case "$GEMMA_QUANT" in
  w4)  GEMMA_WEIGHTS=$GEMMA_MODEL; GEMMA_GB="${GEMMA_GB:-32}" LEAST_GB=28 ;;
  fp8) GEMMA_WEIGHTS="RedHatAI/gemma-4-31B-it-FP8-dynamic" LEAST_GB=40
       [ -n "${GEMMA_GB:-}" ] || grow=1
       GEMMA_GB="${GEMMA_GB:-$FP8_LEAST_GB}" ;;
  *) echo "== llmmt: GEMMA_QUANT must be w4 or fp8, or auto (got '$GEMMA_QUANT')"; exit 1 ;;
esac
# A pod that serves others' volumes starts unattended: a forced Gemma still has to fit there.
if [ "$LLMMT" = auto ] || { [ "$LLMMT" = gemma ] && [ "${STACK_UNTRUSTED_VOLUME:-0}" = 1 ]; }; then
  gpu="$(room "$GEMMA_GB")"
  if [ -z "$gpu" ]; then
    echo "== llmmt: no room for Gemma 4 31B (GPUs: ${gpus:-none} GB; it needs ${GEMMA_GB} GB beside the stack's" \
         "${STACK_GB} GB + ${SPARE_GB}): its directions use Hy-MT2 or MADLAD. LLMMT=gemma starts it anyway."
    state no room
    exit 0
  fi
  models=(gemma)
else
  IFS=, read -r -a models <<< "$LLMMT"
  gpu=$(( ${#GB[@]} >= 2 ? ${#GB[@]} - 1 : 0 ))
fi
if [ "${EDITION:-nonprofit}" = commercial ]; then
  kept=()
  for m in "${models[@]}"; do
    if [ "$m" = milmmt ]; then
      echo "== llmmt: not starting milmmt ($MILMMT_MODEL): EDITION=commercial leaves it out (Gemma Terms of" \
           "Use, restricted; Lao uses Gemma 4). After your own [licence_review], start it yourself."
    else
      kept+=("$m")
    fi
  done
  models=(${kept[@]+"${kept[@]}"})
  if [ "${#models[@]}" -eq 0 ]; then echo "== llmmt: nothing to start in commercial"; exit 0; fi
fi
total=${GB[$gpu]:-96}
if [ "$grow" = 1 ]; then       # fp8 takes what the card has left, from its least to FP8_GB
  if [ "$gpu" -ge 1 ]; then beside=20; else beside=$((STACK_GB + SPARE)); fi     # cuda-2gpu's 16 + 4, as in room()
  left=$((total - beside))
  [ "$left" -le "$FP8_GB" ] || left=$FP8_GB
  [ "$left" -le "$GEMMA_GB" ] || GEMMA_GB=$left
fi
# vLLM's share of the card: GEMMA_GB of it, or most of a card of its own.
if [ "${#GB[@]}" -ge 2 ] && [ "${STACK_PROFILE:-}" != cuda-2gpu ]; then util=$([ "${#models[@]}" -ge 2 ] && echo 0.42 || echo 0.85)
else util=$(awk -v g="$GEMMA_GB" -v t="$total" 'BEGIN { printf "%.2f", g / t }'); fi
if [ "$GEMMA_QUANT" = fp8 ] && [ "$util" = 0.85 ]; then util=0.92; fi      # a 48 GB card of its own: 44 of it
# For the policy alignatt (server/alignatt.py, a trial): vLLM also keeps what enters the layers of the calibrated heads,
# and answers what they read (services/gemma-attention). 8-bit weights only, and 1 GB more that is not cache. Prefill
# in one piece: vLLM asks for it in this mode.
ATTENTION=()
if [ "${LITHOS_STREAM_POLICY:-}" = alignatt ] || [ "${GEMMA_ATTENTION:-0}" = 1 ]; then
  heads="$(python3 - "${LITHOS_ALIGNATT_HEADS:-$ROOT/server/alignatt_heads.json}" 2>/dev/null <<'PY' || true
import json, sys
pairs = [p for p in json.load(open(sys.argv[1]))["pairs"].values() if p.get("pass", True)]
heads = sorted({tuple(map(int, h.split("."))) for p in pairs for h in p["heads"].split(",")})
print(",".join(f"{a}.{b}" for a, b in heads), ",".join(str(a) for a in sorted({a for a, _ in heads})))
PY
)"
  if [ "$GEMMA_QUANT" != fp8 ] || [ -z "${heads% *}" ]; then
    echo "== llmmt: no attention from Gemma (it needs fp8 and calibrated heads): alignatt waits for whole sentences"
  else
    ATTENTION=(--no-enable-chunked-prefill --max-num-batched-tokens "$GEMMA_MAX_LEN"
      --speculative-config "{\"method\": \"extract_hidden_states\", \"num_speculative_tokens\": 1, \"draft_model_config\": {\"hf_config\": {\"eagle_aux_hidden_state_layer_ids\": [${heads#* }]}}}"
      --kv-transfer-config "{\"kv_connector\": \"GemmaAttention\", \"kv_role\": \"kv_producer\", \"kv_connector_module_path\": \"gemma_attention\", \"kv_connector_extra_config\": {\"heads\": \"${heads% *}\", \"socket\": \"${GEMMA_ATTENTION_SOCKET:-/tmp/gemma-attention/socket}\"}}")
    FP8_NOT_CACHE_GB=$((FP8_NOT_CACHE_GB + 1))
    echo "== llmmt: Gemma answers what its heads ${heads% *} read"
  fi
fi
# cache_of SHARE: the bytes of cache fp8 is told to take at that share; nothing (vLLM measures) for a share too small.
cache_of() { awk -v s="$1" -v t="$total" -v o="$FP8_NOT_CACHE_GB" 'BEGIN { c = s * t - o; if (c >= 6) printf "%.0f", c * 1024 * 1024 * 1024 }'; }
echo "== llmmt: ${models[*]} on GPU $gpu (${total} GB, vLLM share $util); Gemma weights $GEMMA_QUANT; log $LLMMT_LOG"
[ "${LLMMT_DRY_RUN:-0}" = 1 ] && exit 0
# From here, its download included: without Hy-MT2 the server's /health waits for it (server.py, GemmaWait).
case " ${models[*]} " in *" gemma "*) state starting ;; esac

# vllm_serve SHARE MAX_LEN: what both starts run, in the background. Its log is this start's alone.
vllm_serve() {
  local fixed=()
  if [ "$port" = 8101 ] && [ "$GEMMA_QUANT" = fp8 ]; then
    local cache; cache="$(cache_of "$1")"; [ -z "$cache" ] || fixed=(--kv-cache-memory-bytes "$cache")
  fi
  [ "$port" != 8101 ] || [ "${#ATTENTION[@]}" -eq 0 ] || fixed+=("${ATTENTION[@]}")
  nohup "${OWN_GROUP[@]}" vllm serve "$serve" ${rev:+--revision "$rev" --tokenizer-revision "$rev"} \
    --port "$port" --host 127.0.0.1 --gpu-memory-utilization "$1" \
    --max-model-len "$2" ${fixed[@]+"${fixed[@]}"} --enable-prefix-caching \
    --no-enable-log-requests --no-enable-log-outputs --no-log-error-stack ${names[@]+"${names[@]}"} > "$log" 2>&1 < /dev/null &
}
stack_loaded() { curl -s -o /dev/null -m 5 http://127.0.0.1:8790/health; }     # any answer: it may be 503, waiting for us
answers() { curl -sf -m 5 "http://127.0.0.1:$1/health" > /dev/null; }

# Keep one model served (see the top). Its own subshell, so that the variables are its own.
look_after() {
  local tries=0 share="$util" len="$GEMMA_MAX_LEN" up began silent why free was
  while :; do
    state starting
    echo "== $(date -u +%T) starting $model on :$port (share $share, at most $len tokens)"
    [ "$HYMT" != 0 ] || echo "== without Hy-MT2: MADLAD translates every language until $model answers"
    vllm_serve "$share" "$len"
    pid=$! up="" began=$SECONDS silent=0
    while _vlock_alive "$pid"; do
      sleep "${LLMMT_POLL_S:-10}"
      if answers "$port"; then
        silent=0
        [ -n "$up" ] || { up=$SECONDS; state "serving $GEMMA_QUANT"; echo "== $(date -u +%T) $model answers"; }
      elif [ -n "$up" ]; then
        silent=$((silent + 1)); [ "$silent" -lt 6 ] || { echo "== $model no longer answers"; break; }
      elif [ $((SECONDS - began)) -gt "${LLMMT_START_S:-1200}" ]; then
        echo "== $model did not answer in ${LLMMT_START_S:-1200} s"; break
      fi
    done
    end_group "$pid"
    if [ -n "$up" ] && [ $((SECONDS - up)) -ge 300 ]; then tries=0; else tries=$((tries + 1)); fi
    # Only these words and sizes of its log: a crash can quote what it was translating.
    why="$(grep -oE 'Free memory on device \([^)]*\)( on startup)? is less than desired|CUDA out of memory|No available memory for the cache blocks|(\(?[0-9.]+ GiB KV cache is needed, which is )?larger than the available KV cache memory( \([0-9.]+ GiB\))?' "$log" | tail -n 1 || true)"
    echo "== $(date -u +%T) $model stopped (${why:-see $log}), $tries of ${LLMMT_TRIES:-4}"
    if [ "$tries" -ge "${LLMMT_TRIES:-4}" ]; then
      [ "$HYMT" != 0 ] || echo "== without Hy-MT2 and Gemma, MADLAD translates every language: HYMT=1 at the next start brings Hy-MT2 back"
      state failed; return 0
    fi
    state retrying
    # The stack takes most of its memory as it loads: measure what is free after that.
    for _ in $(seq 1 90); do stack_loaded && break; sleep "${LLMMT_POLL_S:-10}"; done
    case "$why" in
      '') continue ;;
      *cache*) len=4096; continue ;;       # a share that is too small, not too large
    esac
    was=$share
    free="${LLMMT_FREE_MIB:-$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i "$gpu" 2>/dev/null || true)}"
    share="$(awk -v s="$share" -v f="${free:-0}" -v t="$total" -v least="$LEAST_GB" -v again="$tries" 'BEGIN {
      n = f > 0 ? (f / 1024 - 1.5) / t : s - 0.02       # no reading: a little less
      if (n > s) n = s
      if (again > 1 && n > s - 0.01) n = s - 0.01       # there was room, and it failed again
      if (n < least / t) n = least / t
      printf "%.2f", n }')"
    [ "$share" = "$was" ] || len=4096
  done
}

(
  set -e
  export HF_HOME="${HF_HOME:-$W/hf-cache}" VLLM_USE_FLASHINFER_SAMPLER=0 CUDA_VISIBLE_DEVICES="$gpu"
  export VLLM_CACHE_ROOT="${VLLM_CACHE_ROOT:-${XDG_CACHE_HOME:-$HOME/.cache}/vllm}"     # compiled code: not from a volume
  # Nothing of what it translates is written down, and no usage report leaves the pod.
  export VLLM_LOGGING_LEVEL=INFO VLLM_DEBUG_LOG_API_SERVER_RESPONSE=False VLLM_SERVER_DEV_MODE=0 VLLM_TRACE_FUNCTION=0
  export VLLM_NO_USAGE_STATS=1
  [ "${#ATTENTION[@]}" -eq 0 ] || export PYTHONPATH="$ROOT/services/gemma-attention${PYTHONPATH:+:$PYTHONPATH}"
  ulimit -c 0 2>/dev/null || true      # a core dump is the process's memory, prompts included
  vlock vllm-venv
  if [ ! -x "$VLLM_VENV/bin/vllm" ] || ! "$VLLM_VENV/bin/python" -c "import vllm, sys; sys.exit(vllm.__version__ != '$VLLM_VERSION')"; then
    if [ "${STACK_UNTRUSTED_VOLUME:-0}" = 1 ]; then
      echo "== llmmt: this image has no vLLM $VLLM_VERSION in $VLLM_VENV: Gemma is left out"; state failed; exit 0
    fi
    echo "== $(date -u +%T) installing vLLM $VLLM_VERSION in $VLLM_VENV"
    python3 -m venv "$VLLM_VENV"
    "$VLLM_VENV/bin/pip" install -q -c "$ROOT/constraints-vllm.txt" "vllm==$VLLM_VERSION" ninja
  fi
  vunlock vllm-venv
  export PATH="$VLLM_VENV/bin:$PATH"
  gpu_name="$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | tr '\n' ' ' || true)"
  started=()
  for m in "${models[@]}"; do
    names=() section=milmmt
    case "$m" in
      gemma)  model=$GEMMA_WEIGHTS port=8101 section=gemma-$GEMMA_QUANT
              # the FP8 weights answer to the configured id too, so the stack's lines reach them unchanged
              [ "$model" != "$GEMMA_MODEL" ] && names=(--served-model-name "$GEMMA_MODEL" "$model") ;;
      milmmt) model=$MILMMT_MODEL port=8102 ;;
      *) echo "== llmmt: unknown model '$m' (gemma, milmmt)"; continue ;;
    esac
    lock() { python3 "$ROOT/server/model_lock.py" "$@"; }
    serve="$model" rev="$(lock revision "$model")"
    if [ "${STACK_UNTRUSTED_VOLUME:-0}" = 1 ]; then
      # Checked as it is copied from the volume, or downloaded; the copy is served, by its path and under its usual name.
      code=0
      from=(--volume "$STACK_VOLUME"); [ "${STACK_DOWNLOAD:-0}" != 1 ] || from+=(--download)
      STACK_MODELS_TOKEN="$MODELS_TOKEN" STACK_REFUSED_FILE="$W/refused-llmmt" \
        python3 "$ROOT/server/model_lock.py" stage "${from[@]}" --to "$W" --sections "$section" || code=$?
      if [ "$code" = 3 ]; then mv "$W/refused-llmmt" "$STACK_REFUSED_FILE"; exit 1; fi     # untrusted-start.sh stops the stack
      if [ "$code" != 0 ]; then echo "== llmmt: $m is left out (above)"; state failed; continue; fi
      serve="$W/$(lock dir "$section")" rev=""
      [ "${#names[@]}" -gt 0 ] || names=(--served-model-name "$model")
      log="${LLMMT_LOG%.log}-$m.log"
      look_after &
      continue
    fi
    # The first start of a model downloads into the cache every pod on the volume uses: one pod at a time,
    # until it answers.
    seen="$W/.locks/started-$(echo "$model $VLLM_VERSION $total $gpu_name" | cksum | tr ' ' -)"
    [ -e "$seen" ] || vlock "vllm-$m"
    echo "== $(date -u +%T) starting $model on :$port"
    log="${LLMMT_LOG%.log}-$m.log"
    vllm_serve "$util" "$GEMMA_MAX_LEN"
    [ -e "$seen" ] && continue
    started+=("$m $port $! $seen")
  done
  # Hold the locks until each answers, or has given up, for an hour at most.
  for _ in $(seq 1 360); do
    [ "${#started[@]}" -gt 0 ] || break
    sleep "${LLMMT_POLL_S:-10}"
    left=()
    for s in "${started[@]}"; do
      read -r m port pid seen <<< "$s"
      if answers "$port"; then touch "$seen" || true; vunlock "vllm-$m"
      elif ! _vlock_alive "$pid"; then vunlock "vllm-$m"
      else left+=("$s"); fi
    done
    started=(${left[@]+"${left[@]}"})
  done
) >> "$LLMMT_LOG" 2>&1 &
