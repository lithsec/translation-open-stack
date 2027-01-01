#!/usr/bin/env bash
# Install Fatiman-TTS-v2 (jsbeaudry, CC-BY-4.0; Kyutai's Pocket TTS) ONCE: its own
# virtualenv (Pocket TTS needs numpy 2, the stack pins 1.26) plus the pinned weights.
# run.sh then starts services/fatiman-tts/server.py from it when Haitian Creole is
# served, and server/engines/fatiman.py speaks [ht] through it.
#
#   bash scripts/prepare-fatiman.sh       # -> /workspace/venv_fatiman, weights in /workspace/models/fatiman
#
# The stack's Docker image already has the venv (FATIMAN_VENV=/opt/venv_fatiman,
# FATIMAN_VENV_ONLY=1 at build), so there this only fetches the weights (~0.5 GB).
set -euo pipefail
W="${STACK_HOME:-/workspace}"
DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$DIR/.." && pwd)"
VENV="${FATIMAN_VENV:-$W/venv_fatiman}"
export FATIMAN_DIR="${FATIMAN_DIR:-$W/models/fatiman}"
export HF_HOME="${HF_HOME:-$W/hf-cache}"
# One pod installs at a time, until this script ends. (The image build has only this script, and no volume.)
if [ "${FATIMAN_VENV_ONLY:-0}" != 1 ]; then
  # shellcheck source=volume.sh
  . "$DIR/volume.sh"
  vlock fatiman
fi
# The pins Live Translation's shared GPU measured (services/fatiman-tts/requirements.txt);
# torch comes from the stack (the same 2.8.0) through --system-site-packages.
REQ="$ROOT/services/fatiman-tts/requirements.txt"
if [ ! -x "$VENV/bin/python" ] || ! "$VENV/bin/python" -c "import pocket_tts" 2>/dev/null; then
  echo "== Fatiman venv (pocket-tts) -> $VENV"
  python3 -m venv --clear --system-site-packages "$VENV"
  "$VENV/bin/pip" -q install -c "$REQ" pocket-tts numpy websockets huggingface_hub
  "$VENV/bin/python" -c "import numpy, pocket_tts, torch; assert numpy.__version__.startswith('2.'), numpy.__version__; \
print('pocket-tts ok, numpy', numpy.__version__, 'torch', torch.__version__)"
fi
[ "${FATIMAN_VENV_ONLY:-0}" = 1 ] && exit 0   # the image build: no weights in the image
if [ -f "$FATIMAN_DIR/model.safetensors" ] && [ -d "$FATIMAN_DIR/voices" ]; then
  echo "== Fatiman weights already in $FATIMAN_DIR"
  exit 0
fi
echo "== Fatiman weights (jsbeaudry/Fatiman-TTS-v2, pinned in services/fatiman-tts/fatiman_tts.py) -> $FATIMAN_DIR"
mkdir -p "$FATIMAN_DIR"
# --fetch downloads the pinned snapshot and runs it once on the CPU.
"$VENV/bin/python" -u "$ROOT/services/fatiman-tts/server.py" --fetch
