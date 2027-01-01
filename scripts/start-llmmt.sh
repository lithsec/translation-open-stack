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
# Room, for auto: the stack holds about 33 GB with all 25 languages (docs/user-guide.md, "GPUs and capacity"),
# 4 GB more with krama, which hears Khmer live (its cap, KRAMA_GPU_MEM_GB; FastConformer Lao runs on the CPU), 1 GB
# more with Fatiman (Haitian Creole's voice), 20 GB more with Omnilingual's 7B card (OMNI_LARGE=1), and Gemma 4 31B 4-bit takes GEMMA_GB (36) with an
# 8192-token context, as vLLM's share GEMMA_GB / total; SPARE_GB (4) more stays free. Sizes are nvidia-smi's
# MiB / 1024, rounded down: a 96 GB card reports 97887 MiB, so 95 here; an 80 GB card 81920, so 80.
# One GPU: total >= stack + Gemma + 4, so 80 GB cards without the 7B (38 + 36 + 4 = 78 <= 80) and 96 GB cards
# with it (53 + 36 + 4 = 93 <= 95, vLLM share 36 / 95 = 0.38); not 80 GB cards with it (93 > 80). Why 4 is enough
# there: the stack sizes are upper bounds. On the 96 GB card with the 7B, MADLAD 7B and VoxCPM2 the stack held 46 GB, not
# 53 (so krama and Fatiman are inside that 53 and are not added to it), and with Gemma at share 0.41 (GEMMA_GB=39)
# the card peaked at 95.9 of 97.9 GB (eval/2026-11-commercial-edition); auto's 0.38 leaves about 3 GB more than that. Without the 7B, a 96 GB card sat at ~69 GB with Gemma
# (eval/2026-10-room-capacity). Several GPUs: Gemma goes on the last one, if it has GEMMA_GB + 4 (+ 16 with
# STACK_PROFILE=cuda-2gpu, which puts recognition and the voices there).
#
# GEMMA_QUANT  auto: fp8 where it has room, else w4, else none: for pods that get whatever card is free.
#           w4 (default): Google's 4-bit QAT weights (google/gemma-4-31B-it-qat-w4a16-ct, ~20 GB).
#           fp8: RedHatAI/gemma-4-31B-it-FP8-dynamic (Apache-2.0, ~32 GB), and GEMMA_GB 48 unless set. On a domain test
#           it scored as full precision did and far above 4-bit out of English into Khmer (major errors 7% against
#           43%); into English and into Lao the three were close (eval/2026-12-gemma-precision-domain). It is served
#           under languages.toml's model id too (--served-model-name), so no language line changes. Room: 38 + 48 + 4
#           = 90 GB, so a 96 GB card without Omnilingual's 7B (OMNI_LARGE=0, not cuda-80gb), or a GPU of its own with
#           52 GB or more (48 + 4); not one 80 GB card, and not 96 GB with the 7B (105 > 95).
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
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LLMMT="${LLMMT:-auto}"
LLMMT_LOG="${LLMMT_LOG:-$LOG_DIR/llmmt.log}"
VLLM_VENV="${VLLM_VENV:-$W/vllm-venv}"
VLLM_VERSION="${VLLM_VERSION:-0.31.0}"
GEMMA_QUANT="${GEMMA_QUANT:-w4}"
GEMMA_MODEL="google/gemma-4-31B-it-qat-w4a16-ct"   # the id languages.toml's lines name, whatever the weights
SPARE_GB=4
MILMMT_MODEL="xiaomi-research/MiLMMT-46-12B-v1.0"
serves() { [[ ",${LANGS:-$1},${SRCS:-$1}," == *",$1,"* ]]; }      # all 25 when neither is set
STACK_GB=33
krama="${KRAMA:-auto}"
[ "$krama" != auto ] || { [ "${EDITION:-nonprofit}" = commercial ] && krama=0 || krama=1; }     # as run.sh
if [ "${LIVE_STT:-1}" = 1 ] && [ "$krama" = 1 ] && serves km; then
  STACK_GB=$((STACK_GB + $(awk -v g="${KRAMA_GPU_MEM_GB:-4}" 'BEGIN { print int(g) + (g > int(g)) }')))
fi
if [ "${FATIMAN:-1}" = 1 ] && serves ht; then STACK_GB=$((STACK_GB + 1)); fi
[ "${OMNI_LARGE:-0}" = 1 ] && STACK_GB=53

if [ "$LLMMT" = 0 ]; then echo "== llmmt: off (LLMMT=0)"; exit 0; fi

# GPU totals in GB, one per line (LLMMT_GPUS_GB="96" or "48 48" stands in for nvidia-smi, for tests).
gpus=${LLMMT_GPUS_GB:-$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | awk '{printf "%d ", $1/1024}')}
read -r -a GB <<< "$gpus"
models=() gpu="" util=""
# A card that holds Gemma at $1 GB: its own, the last of several (profiles/cuda-2gpu puts recognition and the
# voices, ~16 GB, there too), or the one it shares with the whole stack. Nothing when there is none.
room() {
  local n=${#GB[@]} shared=0
  [ "${STACK_PROFILE:-}" = cuda-2gpu ] && shared=16
  if [ "$n" -ge 2 ] && [ "${GB[$((n - 1))]}" -ge $(($1 + 4 + shared)) ]; then echo $((n - 1))
  elif [ "$n" -ge 1 ] && [ "${GB[0]}" -ge $((STACK_GB + $1 + SPARE_GB)) ]; then echo 0; fi
}
if [ "$GEMMA_QUANT" = auto ]; then
  if [ -n "$(room "${GEMMA_GB:-48}")" ]; then GEMMA_QUANT=fp8; else GEMMA_QUANT=w4; fi
fi
case "$GEMMA_QUANT" in
  w4)  GEMMA_WEIGHTS=$GEMMA_MODEL; GEMMA_GB="${GEMMA_GB:-36}" ;;
  fp8) GEMMA_WEIGHTS="RedHatAI/gemma-4-31B-it-FP8-dynamic"; GEMMA_GB="${GEMMA_GB:-48}" ;;
  *) echo "== llmmt: GEMMA_QUANT must be w4 or fp8, or auto (got '$GEMMA_QUANT')"; exit 1 ;;
esac
# A pod that serves others' volumes starts unattended: a forced Gemma still has to fit there.
if [ "$LLMMT" = auto ] || { [ "$LLMMT" = gemma ] && [ "${STACK_UNTRUSTED_VOLUME:-0}" = 1 ]; }; then
  gpu="$(room "$GEMMA_GB")"
  if [ -z "$gpu" ]; then
    echo "== llmmt: no room for Gemma 4 31B (GPUs: ${gpus:-none} GB; it needs ${GEMMA_GB} GB beside the stack's" \
         "${STACK_GB} GB + ${SPARE_GB}): its directions use Hy-MT2 or MADLAD. LLMMT=gemma starts it anyway."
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
# vLLM's share of the card: GEMMA_GB of it, or most of a card of its own.
if [ "${#GB[@]}" -ge 2 ] && [ "${STACK_PROFILE:-}" != cuda-2gpu ]; then util=$([ "${#models[@]}" -ge 2 ] && echo 0.42 || echo 0.85)
else util=$(awk -v g="$GEMMA_GB" -v t="$total" 'BEGIN { printf "%.2f", g / t }'); fi
echo "== llmmt: ${models[*]} on GPU $gpu (${total} GB, vLLM share $util); Gemma weights $GEMMA_QUANT; log $LLMMT_LOG"
[ "${LLMMT_DRY_RUN:-0}" = 1 ] && exit 0

(
  set -e
  export HF_HOME="${HF_HOME:-$W/hf-cache}" VLLM_USE_FLASHINFER_SAMPLER=0 CUDA_VISIBLE_DEVICES="$gpu"
  export VLLM_CACHE_ROOT="${VLLM_CACHE_ROOT:-${XDG_CACHE_HOME:-$HOME/.cache}/vllm}"     # compiled code: not from a volume
  # Nothing of what it translates is written down, and no usage report leaves the pod.
  export VLLM_LOGGING_LEVEL=INFO VLLM_DEBUG_LOG_API_SERVER_RESPONSE=False VLLM_SERVER_DEV_MODE=0 VLLM_TRACE_FUNCTION=0
  export VLLM_NO_USAGE_STATS=1
  ulimit -c 0 2>/dev/null || true      # a core dump is the process's memory, prompts included
  vlock vllm-venv
  if [ ! -x "$VLLM_VENV/bin/vllm" ] || ! "$VLLM_VENV/bin/python" -c "import vllm, sys; sys.exit(vllm.__version__ != '$VLLM_VERSION')"; then
    if [ "${STACK_UNTRUSTED_VOLUME:-0}" = 1 ]; then
      echo "== llmmt: this image has no vLLM $VLLM_VERSION in $VLLM_VENV: Gemma is left out"; exit 0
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
      if [ "$code" != 0 ]; then echo "== llmmt: $m is left out (above)"; continue; fi
      serve="$W/$(lock dir "$section")" rev=""
      [ "${#names[@]}" -gt 0 ] || names=(--served-model-name "$model")
    fi
    # The first start of a model downloads into the cache every pod on the volume uses: one pod at a time,
    # until it answers.
    seen="$W/.locks/started-$(echo "$model $VLLM_VERSION $total $gpu_name" | cksum | tr ' ' -)"
    [ -e "$seen" ] || vlock "vllm-$m"
    echo "== $(date -u +%T) starting $model on :$port"
    nohup vllm serve "$serve" ${rev:+--revision "$rev" --tokenizer-revision "$rev"} \
      --port "$port" --host 127.0.0.1 --gpu-memory-utilization "$util" \
      --max-model-len 8192 --enable-prefix-caching \
      --no-enable-log-requests --no-enable-log-outputs --no-log-error-stack ${names[@]+"${names[@]}"} > "${LLMMT_LOG%.log}-$m.log" 2>&1 < /dev/null &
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
      if curl -sf -m 5 "http://127.0.0.1:$port/health" > /dev/null; then touch "$seen" || true; vunlock "vllm-$m"
      elif ! _vlock_alive "$pid"; then vunlock "vllm-$m"
      else left+=("$s"); fi
    done
    started=(${left[@]+"${left[@]}"})
  done
) >> "$LLMMT_LOG" 2>&1 &
