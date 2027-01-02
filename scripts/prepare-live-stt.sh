#!/usr/bin/env bash
# Install the live recognisers ONCE (server/engines/live_stt.py): krama for Khmer and
# FastConformer Lao for Lao, the services Live Translation streams to
# (services/krama-stt, services/lao-stt). run.sh starts them when km / lo are served.
#
#   bash scripts/prepare-live-stt.sh            # both, as LANGS asks
#   LIVE_STT=krama bash scripts/prepare-live-stt.sh
#
# krama: its own virtualenv (transformers 5; the stack stays on 4), torch shared with the
#   stack; the pinned bf16 snapshot (~1.3 GB) into $W/models/krama-pt. Runs on the GPU.
# FastConformer Lao: runs in the stack's own Python (onnxruntime, numpy, websockets at the
#   stack's pins). Its .nemo is exported to ONNX once, in a throwaway virtualenv with NeMo
#   (~3 GB, deleted after). The Hugging Face repo is GATED: accept its terms at
#   https://huggingface.co/LuoYiSULIXAY/fastconformer-streaming-lao and give HF_TOKEN.
#
# The image bakes the krama venv (LIVE_STT_VENV_ONLY=1); the weights go on the volume.
set -euo pipefail
W="${STACK_HOME:-/workspace}"
DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$DIR/.." && pwd)"
export HF_HOME="${HF_HOME:-$W/hf-cache}"
# One pod installs at a time, until this script ends. (The image build has only this script, and no volume.)
if [ "${LIVE_STT_VENV_ONLY:-0}" != 1 ]; then
  # shellcheck source=volume.sh
  . "$DIR/volume.sh"
  vlock live-stt
fi
LANGS="${LANGS:-km,lo}"
WANT="${LIVE_STT:-}"
if [ -z "$WANT" ]; then
  [[ ",$LANGS," == *,km,* ]] && WANT="krama"
  [[ ",$LANGS," == *,lo,* ]] && WANT="${WANT:+$WANT,}fclao"
fi
# English for rooms of the alignatt policy, a trial (server/first_pass.py).
if [ "${NEMOTRON:-0}" = 1 ] && [[ ",$LANGS," == *,en,* ]]; then WANT="${WANT:+$WANT,}nemotron"; fi
SILERO="$W/models/silero_vad.onnx"

if [[ ",$WANT," == *,krama,* || ",$WANT," == *,nemotron,* ]]; then
  VENV="${KRAMA_VENV:-$W/venv_krama}"
  REQ="$ROOT/services/krama-stt/requirements.txt"
  if [ ! -x "$VENV/bin/python" ] || ! "$VENV/bin/python" -c "import transformers, sys; sys.exit(not transformers.__version__.startswith('5.'))" 2>/dev/null; then
    echo "== krama venv (transformers 5) -> $VENV"
    python3 -m venv --clear --system-site-packages "$VENV"
    "$VENV/bin/pip" -q install -c "$REQ" transformers safetensors huggingface_hub soundfile soxr
    "$VENV/bin/python" -c "import transformers, numpy, torch; print('krama venv ok: transformers', transformers.__version__, 'numpy', numpy.__version__, 'torch', torch.__version__)"
  fi
  if [ "${LIVE_STT_VENV_ONLY:-0}" != 1 ] && [[ ",$WANT," == *,krama,* ]]; then
    export KRAMA_PT_DIR="${KRAMA_PT_DIR:-$W/models/krama-pt}"
    if [ -f "$KRAMA_PT_DIR/model.safetensors" ] && [ -f "$SILERO" ]; then
      echo "== krama weights already in $KRAMA_PT_DIR"
    else
      echo "== krama weights (Nukthean/krama-asr-khmer, pinned in services/krama-stt/krama_batch.py) -> $KRAMA_PT_DIR"
      mkdir -p "$KRAMA_PT_DIR" "$(dirname "$SILERO")"
      SILERO_PATH="$SILERO" "$VENV/bin/python" -u "$ROOT/services/krama-stt/server.py" --fetch
    fi
  fi
fi
[ "${LIVE_STT_VENV_ONLY:-0}" = 1 ] && exit 0

if [[ ",$WANT," == *,nemotron,* ]]; then
  # Checked against models.lock; what is there already stays.
  python3 "$ROOT/server/model_lock.py" fill --volume "$W" --sections nemotron
fi

if [[ ",$WANT," == *,fclao,* ]]; then
  OUT="${FCLAO_DIR:-$W/models/fc-lao}"
  if [ -f "$OUT/stream.json" ] && [ -f "$SILERO" ]; then
    echo "== FastConformer Lao already exported in $OUT"
  else
    mkdir -p "$OUT" "$(dirname "$SILERO")"
    if [ ! -f "$OUT/stream.json" ]; then
      if [ -z "${HF_TOKEN:-}" ] && [ ! -f "$HF_HOME/token" ]; then
        echo "note: FastConformer Lao not exported: its repo is gated. Accept its terms on Hugging Face and" >&2
        echo "      set HF_TOKEN, then run bash scripts/prepare-live-stt.sh (Lao keeps Omnilingual's turns)" >&2
        exit 0
      fi
      EXP="$(mktemp -d "${FCLAO_TMP:-$W}/fclao-export.XXXXXX")"
      echo "== FastConformer Lao export (NeMo, throwaway venv in $EXP) -> $OUT"
      rm -rf "$OUT.new"
      python3 -m venv "$EXP/venv"
      "$EXP/venv/bin/pip" -q install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
      "$EXP/venv/bin/pip" -q install -r "$ROOT/services/lao-stt/requirements-export.txt"
      (cd "$ROOT/services/lao-stt" && "$EXP/venv/bin/python" -u export_onnx.py "$OUT.new")
      # A new directory each time: onnx adds to a weights file it finds, so an export that was cut short once
      # would leave one twice the size.
      rm -rf "$OUT"; mv "$OUT.new" "$OUT"
      rm -rf "$EXP"
    fi
    MODEL_DIR="$OUT" SILERO_PATH="$SILERO" python3 -u "$ROOT/services/lao-stt/server.py" --fetch
    MODEL_DIR="$OUT" SILERO_PATH="$SILERO" python3 -u "$ROOT/services/lao-stt/server.py" --check
  fi
fi
