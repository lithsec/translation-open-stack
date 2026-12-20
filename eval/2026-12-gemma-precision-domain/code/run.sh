#!/usr/bin/env bash
# Pod side, one RTX PRO 6000 96 GB, image ghcr.io/lithsec/translation-open-stack:2026.11.05. Each model is served alone
# by the stack's own vLLM (scripts/start-llmmt.sh's version, 0.31.0, the same flags) and gets the whole card, so the
# only difference between the three Gemmas is the weights:
#   gemma-w4    google/gemma-4-31B-it-qat-w4a16-ct   what the stack ships (4-bit QAT)
#   gemma-fp8   RedHatAI/gemma-4-31B-it-FP8-dynamic  8-bit (if this vLLM can't load it: the bf16 weights, --quantization fp8)
#   gemma-bf16  google/gemma-4-31B-it                full precision
#   milmmt      xiaomi-research/MiLMMT-46-12B-v0.1   the stack's first Lao translator in the nonprofit edition
# then Hy-MT2 7B NF4 through the stack's engine (km both ways, lo->en). Logs and calls in /workspace/work.
#   bash run.sh ITEMS.json
set -uo pipefail
ITEMS=$1; ROOT=/workspace/tos; W=/workspace/work; C="$ROOT/eval/2026-12-gemma-precision-domain/code"
mkdir -p "$W"
export HF_HOME=/workspace/hf-cache VLLM_CACHE_ROOT=/workspace/vllm-cache VLLM_USE_FLASHINFER_SAMPLER=0 STACK=$ROOT
export EDITION=nonprofit MADLAD=3b
[ -f /workspace/.hf_token ] && export HF_TOKEN="$(cat /workspace/.hf_token)"
V=/workspace/vllm-venv
( python3 -m venv $V && $V/bin/pip install -q "vllm==0.31.0" ninja && echo vllm ok ) > $W/setup-vllm.log 2>&1 &
( cd $ROOT && bash scripts/prepare-mt.sh ) > $W/setup-mt.log 2>&1 &
( pip install -q huggingface_hub hf_transfer >/dev/null 2>&1
  for m in google/gemma-4-31B-it-qat-w4a16-ct RedHatAI/gemma-4-31B-it-FP8-dynamic google/gemma-4-31B-it \
           xiaomi-research/MiLMMT-46-12B-v0.1; do
    hf download "$m" > /dev/null && echo "weights $m ok"
  done ) > $W/setup-weights.log 2>&1 &
wait
echo "== $(date -u +%T) setup done"; tail -2 $W/setup-*.log
export PATH="$V/bin:$PATH"

serve() {   # serve NAME MODEL [extra vllm args]: start, wait until ready (or dead), leave PID in $VPID
  local name=$1 model=$2; shift 2
  echo "== $(date -u +%T) $name: serving $model $*"
  nohup vllm serve "$model" --port 8101 --host 127.0.0.1 --gpu-memory-utilization 0.90 --max-model-len 8192 \
    --enable-prefix-caching "$@" > $W/vllm-$name.log 2>&1 < /dev/null &
  VPID=$!
  for _ in $(seq 1 240); do
    curl -sf http://127.0.0.1:8101/v1/models > /dev/null && { echo "== $(date -u +%T) $name ready"; return 0; }
    kill -0 $VPID 2>/dev/null || { echo "== $name: vLLM died"; tail -5 $W/vllm-$name.log; return 1; }
    sleep 10
  done
  return 1
}
stop() { kill $VPID 2>/dev/null; wait $VPID 2>/dev/null; sleep 5; }
gpu() { nvidia-smi --query-gpu=memory.used --format=csv,noheader > $W/gpu-$1.txt; }

run() {   # run NAME STYLE MODEL [vllm args]
  local name=$1 style=$2 model=$3; shift 3
  if serve $name $model "$@"; then
    gpu $name
    python3 -I $C/mt.py $ITEMS $W $name $style http://127.0.0.1:8101/v1 $model > $W/mt-$name.log 2>&1
    stop; return 0
  fi
  stop; return 1
}
run gemma-w4 chat google/gemma-4-31B-it-qat-w4a16-ct
run gemma-fp8 chat RedHatAI/gemma-4-31B-it-FP8-dynamic \
  || run gemma-fp8 chat google/gemma-4-31B-it --quantization fp8
run gemma-bf16 chat google/gemma-4-31B-it
run milmmt milmmt xiaomi-research/MiLMMT-46-12B-v0.1
# the stack's own Python: the vLLM venv is first on PATH by now
/usr/bin/python3 -I $C/mt.py $ITEMS $W hymt > $W/mt-hymt.log 2>&1
echo "== $(date -u +%T) all done"
