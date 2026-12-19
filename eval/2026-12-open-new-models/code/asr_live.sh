#!/usr/bin/env bash
# krama (km) and FastConformer Lao (lo) as their own services, the way scripts/run.sh starts them (same env, same
# decoding), then asr_stack.py's whole-clip pass through engines/live_stt.py. One token made here, never printed.
set -uo pipefail
ROOT=/workspace/tos; W=/workspace/work; H="$ROOT/eval/2026-12-open-new-models/code"
. /workspace/env.sh
export LIVE_STT_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
(cd "$ROOT/services/krama-stt" && env HF_HUB_OFFLINE=1 PORT=8797 STT_TOKEN="$LIVE_STT_TOKEN" SILERO_PATH=/workspace/models/silero_vad.onnx \
  KRAMA_PT_DIR=/workspace/models/krama-pt KRAMA_GPU_MEM_GB=4 /workspace/venv_krama/bin/python server.py > "$W/krama.log" 2>&1) &
K=$!
(cd "$ROOT/services/lao-stt" && env HF_HUB_OFFLINE=1 PORT=8798 STT_TOKEN="$LIVE_STT_TOKEN" SILERO_PATH=/workspace/models/silero_vad.onnx \
  MODEL_DIR=/workspace/models/fc-lao LAO_BLANK_PENALTY=1,3,14 LAO_FINAL_BEAM=0 STT_MAX_CONNECTIONS=8 python3 server.py > "$W/fclao.log" 2>&1) &
F=$!
export KRAMA_URL=http://127.0.0.1:8797 FCLAO_URL=http://127.0.0.1:8798
python3 -I "$H/asr_stack.py" "$W/clips" "$W/asrout" krama km
python3 -I "$H/asr_stack.py" "$W/clips" "$W/asrout" fclao lo
tail -n 5 "$W/krama.log" "$W/fclao.log"
pkill -P $K; pkill -P $F; kill $K $F 2>/dev/null
