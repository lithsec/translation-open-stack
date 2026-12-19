#!/usr/bin/env bash
# Pod side, everything in parallel, logs in /workspace/work/setup-*.log:
#   gemma     scripts/start-llmmt.sh (LLMMT=gemma): vLLM venv + Gemma 4 31B 4-bit, served on :8101
#   mt        scripts/prepare-mt.sh (MADLAD=3b; Hy-MT2 7B NF4 is what this round uses)
#   live      scripts/prepare-live-stt.sh (krama + FastConformer Lao) and scripts/prepare-fatiman.sh
#   vllmnew   /workspace/vllm-new: the newest vLLM, Index-Translate 9B and PLaMo 3 Translate 31B FP8 weights
#   nemo      /opt/venv_nemo: Transformers from source, Nemotron 3.5 Transcribe weights
#   clips     FLEURS test clips, 20 per language (../../2026-12-hearing-all-languages/code/fetch.py)
#   bash setup.sh      (HF token in /workspace/.hf_token, read only into HF_TOKEN)
set -uo pipefail
ROOT=/workspace/tos; W=/workspace/work; H="$ROOT/eval/2026-12-open-new-models"
mkdir -p "$W"
cat > /workspace/env.sh <<'ENV'
export STACK_PROFILE=cuda-80gb HF_HOME=/workspace/hf-cache TORCH_HOME=/workspace/torch-cache
export FAIRSEQ2_CACHE_DIR=/workspace/fairseq2-cache HF_HUB_ENABLE_HF_TRANSFER=0 MADLAD=3b EDITION=nonprofit
export STACK=/workspace/tos
[ -f /workspace/.hf_token ] && export HF_TOKEN="$(cat /workspace/.hf_token)"
ENV
. /workspace/env.sh
cd "$ROOT"
( . scripts/profile-env.sh; LLMMT=gemma LLMMT_LOG=/workspace/llmmt.log bash scripts/start-llmmt.sh ) > "$W/setup-gemma.log" 2>&1 &
bash scripts/prepare-mt.sh > "$W/setup-mt.log" 2>&1 &
( LANGS=en,km,lo,ht SRCS=en,km,lo,ht bash scripts/prepare-live-stt.sh; LANGS=en,ht bash scripts/prepare-fatiman.sh ) > "$W/setup-live.log" 2>&1 &
( python3 -m venv /workspace/vllm-new && /workspace/vllm-new/bin/pip install -q -U vllm ninja \
  && /workspace/vllm-new/bin/python -c "import vllm; print('vllm', vllm.__version__)" \
  && /workspace/vllm-new/bin/hf download IndexTeam/Index-Translate-9B > /dev/null \
  && /workspace/vllm-new/bin/hf download pfnet/plamo-3-translate-31b-FP8 > /dev/null && echo weights ok ) > "$W/setup-vllmnew.log" 2>&1 &
( python3 -m venv /opt/venv_nemo && /opt/venv_nemo/bin/pip install -q torch torchaudio accelerate soundfile librosa \
    "git+https://github.com/huggingface/transformers" \
  && /opt/venv_nemo/bin/python -c "import transformers, torch; print(transformers.__version__, torch.__version__, torch.cuda.is_available())" \
  && /opt/venv_nemo/bin/hf download nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B > /dev/null && echo weights ok ) > "$W/setup-nemo.log" 2>&1 &
( python3 -I "$ROOT/eval/2026-12-hearing-all-languages/code/fetch.py" "$H/code/asr_langs.json" "$W/clips" 20 \
  && cd "$W/clips" && python3 -c "
import json, os
for l in json.load(open('$H/code/asr_langs.json'))['languages']:
    os.path.exists(l['code']) or os.symlink(l['fleurs'], l['code'])
print('linked')" ) > "$W/setup-clips.log" 2>&1 &
wait
echo "== $(date -u +%T) setup done"
