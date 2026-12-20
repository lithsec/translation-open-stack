#!/usr/bin/env bash
# MiLMMT-46 12B v0.1 (the stack's), 12B v1.0 and 4B v1.0, one at a time, the stack's vLLM 0.31.0 and flags.
set -uo pipefail
W=/workspace/work; G=/workspace/mil; mkdir -p $W
export HF_HOME=/workspace/hf-cache VLLM_CACHE_ROOT=/workspace/vllm-cache VLLM_USE_FLASHINFER_SAMPLER=0
V=/workspace/vllm-venv
MODELS="v01:xiaomi-research/MiLMMT-46-12B-v0.1 v10:xiaomi-research/MiLMMT-46-12B-v1.0 v10-4b:xiaomi-research/MiLMMT-46-4B-v1.0"
git clone -q --depth 1 https://github.com/lithsec/translation-open-stack /workspace/tos
# pip backtracked for 15+ min on vLLM 0.31.0's dependencies here; uv resolves it in seconds
( python3 -m venv $V && $V/bin/pip install -q uv && VIRTUAL_ENV=$V $V/bin/uv pip install "vllm==0.31.0" ninja \
    --torch-backend=auto && echo vllm ok ) > $W/setup-vllm.log 2>&1 &
( pip install -q huggingface_hub hf_transfer >/dev/null 2>&1
  for q in $MODELS; do hf download "${q#*:}" > /dev/null && echo "weights ${q#*:} ok"; done ) > $W/setup-weights.log 2>&1 &
wait
echo "== $(date -u +%T) setup done"; tail -3 $W/setup-*.log
export PATH="$V/bin:$PATH"
for q in $MODELS; do
  n=${q%%:*}; m=${q#*:}
  echo "== $(date -u +%T) $n: serving $m"
  nohup vllm serve "$m" --port 8102 --host 127.0.0.1 --gpu-memory-utilization 0.90 --max-model-len 8192 \
    --enable-prefix-caching > $W/vllm-$n.log 2>&1 < /dev/null &
  VPID=$!; ok=0
  for _ in $(seq 1 180); do
    curl -sf http://127.0.0.1:8102/v1/models > /dev/null && { ok=1; break; }
    kill -0 $VPID 2>/dev/null || break
    sleep 10
  done
  if [ $ok = 1 ]; then
    echo "== $(date -u +%T) $n ready"
    /usr/bin/python3 -I $G/mtmil.py $G/items.json $W $n http://127.0.0.1:8102/v1 $m > $W/mt-$n.log 2>&1
    echo "== $(date -u +%T) $n done: $(grep -c ERR $W/mt-$n.log) errors"
  else echo "== $n: vLLM did not start"; tail -5 $W/vllm-$n.log; fi
  kill $VPID 2>/dev/null; wait $VPID 2>/dev/null; sleep 5
done
echo "== $(date -u +%T) all done"
