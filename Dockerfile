# The stack as one image: every package installed and checked at build time,
# models kept OUT (they go on the /workspace volume, filled on first start).
#
#   docker build -t lithos-stack .
#   docker compose up -d        # from the repository root: see README "Quick start"
#
# Three of this project's worst days were environment, not code: Omnilingual
# silently missing so Khmer served confident nonsense; transformers pinned at
# 4.46.3 while the CT2 converter needs >=4.55; fairseq2 downgrading numpy and
# stranding scipy. The packages come from scripts/install-deps.sh, the same script a
# RunPod pod runs, so the image and the pods can't drift apart.
#
# Base: the exact image the RunPod pods run (torch 2.8, CUDA 12.8.1, Ubuntu
# 24.04). CUDA 12.8 is what Blackwell (sm_120) needs and runs fine on older
# cards. Keeping it also means this image can replace the stock one on RunPod:
# scripts/runpod/runpod-start.sh sees the packages and skips its ~3 min of installs, and the
# pod's own start command (which replaces CMD) still runs /start.sh for ssh.
# Do not float this tag: the CUDA/torch/CTranslate2 triple is the part most
# likely to break silently on someone else's GPU. Pinned by digest as well (a
# tag can be re-pushed): the multi-arch index of
#   runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404   (pushed 2025-10-09)
# To move it: docker buildx imagetools inspect <tag>, and take "Digest:".
ARG BASE_IMAGE=runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404@sha256:0a360022e8de4375af99430f84e8b38951acc397252163a37ceac7204d01be35
FROM ${BASE_IMAGE}

LABEL org.opencontainers.image.title="Translation Open Stack" \
      org.opencontainers.image.description="Self-hosted live speech translation: recognition, translation and voices on one GPU. No model weights inside; they download to /workspace on first start." \
      org.opencontainers.image.source="https://github.com/lithsec/translation-open-stack" \
      org.opencontainers.image.licenses="Apache-2.0 AND GPL-3.0-or-later"

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_BREAK_SYSTEM_PACKAGES=1

# espeak-ng: phonemiser fallback for Piper/Kokoro. lsof: scripts/run.sh's "port already
# in use" check. iproute2 (ss) + curl: the RunPod idle stop and health checks.
RUN apt-get update && apt-get install -y --no-install-recommends \
      espeak-ng lsof iproute2 curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# The base's torch is the one everything below is pinned against; stop here if
# the tag ever changes underneath us.
RUN python3 -c "import torch; v = torch.__version__; print('torch', v, 'cuda', torch.version.cuda); \
assert v.startswith('2.8.'), v"

WORKDIR /opt/stack

# Python packages: one layer, the pods' own script. STRICT: a missing optional
# extra fails the build instead of degrading a language at runtime.
# constraints.txt pins every version (see its header).
COPY constraints.txt constraints-voxcpm.txt ./
COPY scripts/install-deps.sh scripts/
RUN STRICT=1 bash scripts/install-deps.sh && rm -rf /root/.cache

# VoxCPM2's own virtualenv (it pins library versions the stack must not
# inherit), baked in; its weights still go on the volume.
ENV VOXCPM_VENV=/opt/venv_voxcpm
COPY scripts/prepare-voices.sh scripts/
RUN VOXCPM_VENV_ONLY=1 bash scripts/prepare-voices.sh && rm -rf /root/.cache \
 && /opt/venv_voxcpm/bin/python -c "import nanovllm_voxcpm, soundfile; print('nano-vllm-voxcpm ok')"

# Fatiman-TTS-v2's own virtualenv (Pocket TTS needs numpy 2), baked in; its
# weights go on the volume (scripts/prepare-fatiman.sh at first start).
ENV FATIMAN_VENV=/opt/venv_fatiman
COPY scripts/prepare-fatiman.sh scripts/
COPY services/fatiman-tts/requirements.txt services/fatiman-tts/
RUN FATIMAN_VENV_ONLY=1 bash scripts/prepare-fatiman.sh && rm -rf /root/.cache

# krama's own virtualenv (transformers 5), baked in; its weights and FastConformer Lao's
# export go on the volume (scripts/prepare-live-stt.sh at first start).
ENV KRAMA_VENV=/opt/venv_krama
COPY scripts/prepare-live-stt.sh scripts/
COPY services/krama-stt/requirements.txt services/krama-stt/
RUN LIVE_STT_VENV_ONLY=1 LIVE_STT=krama bash scripts/prepare-live-stt.sh && rm -rf /root/.cache

# vLLM, for Gemma 4 beside the stack (scripts/start-llmmt.sh): its own virtualenv, torch included, because it needs
# another torch than the stack's. In the image, not on the volume: no pod runs a program another pod could have
# written there. Its own layer (~10 GB), before anything that changes often.
ENV VLLM_VENV=/opt/vllm-venv
COPY constraints-vllm.txt ./
RUN python3 -m venv "$VLLM_VENV" \
 && "$VLLM_VENV/bin/pip" install -q -c constraints-vllm.txt vllm==0.31.0 ninja \
 && rm -rf /root/.cache \
 && "$VLLM_VENV/bin/python" -c "import importlib.metadata as m; print('vllm', m.version('vllm'), 'torch', m.version('torch'))"

# Fail the BUILD if anything the server needs is missing, rather than at the
# moment someone starts speaking. Every import listed has broken this stack at
# least once.
RUN python3 -c "\
import importlib.util; \
need=['torch','torchaudio','transformers','faster_whisper','ctranslate2','onnxruntime',\
'speechbrain','kokoro','misaki','omnilingual_asr','piper','numpy','scipy','websockets','pyopenjtalk','TTS',\
'accelerate','bitsandbytes','sentencepiece','unidic']; \
missing=[m for m in need if not importlib.util.find_spec(m)]; \
exit('MISSING: '+', '.join(missing)) if missing else print('all runtime imports present')" \
 && python3 -c "import spacy; spacy.load('en_core_web_sm'); print('spacy model ok')" \
 && python3 -c "import transformers; assert transformers.__version__.startswith('4.'), transformers.__version__" \
 && command -v ct2-transformers-converter

# GPL-3.0 programs ship in this image (espeak-ng, piper-tts, phonemizer-fork):
# their licence and complete source go in with them, /opt/stack/licences/.
COPY scripts/collect-gpl-source.sh scripts/
RUN bash scripts/collect-gpl-source.sh /opt/stack/licences

# The stack itself (.dockerignore keeps local voices and caches out).
COPY . ./
RUN chmod +x scripts/*.sh scripts/runpod/*.sh

# Programs that come with a model, at their pinned revisions, so they are not read from the volume either.
#   Silero VAD: what torch.hub would download (languages.toml [models.vad]); git checks the commit's content.
#   krama's model code: one file, by the sha256 services/krama-stt/krama_batch.py runs it by.
ENV SILERO_HUB_DIR=/opt/silero-vad KRAMA_CODE=/opt/krama/krama_asr.py
RUN repo="$(python3 server/stack_config.py get models.vad.repo)" && ref="$(python3 server/stack_config.py get models.vad.ref)" \
 && git init -q "$SILERO_HUB_DIR" && cd "$SILERO_HUB_DIR" \
 && git fetch -q --depth 1 "https://github.com/$repo" "$ref" && git checkout -q FETCH_HEAD \
 && [ "$(git rev-parse HEAD)" = "$ref" ] && rm -rf .git && echo "$repo:$ref" > .revision \
 && python3 -c "import torch; torch.hub.load('$SILERO_HUB_DIR', 'silero_vad', source='local'); print('silero ok')"
RUN python3 -c "import sys; sys.path.insert(0, 'server'); import model_lock as m, urllib.request, hashlib, os; \
f = [f for f in m.read()['krama'].files if f.path.endswith('/krama_asr.py')][0]; \
b = urllib.request.urlopen(f.url, timeout=60).read(); \
assert hashlib.sha256(b).hexdigest() == f.sha256, 'krama_asr.py is not the locked file'; \
os.makedirs('/opt/krama'); open('/opt/krama/krama_asr.py', 'wb').write(b); print('krama code ok')"

# An unprivileged user for the Docker / compose path (docker-compose.yml runs
# the stack as it). The image's default user stays root ON PURPOSE: RunPod's
# start command replaces CMD and must exec /start.sh, whose sshd needs root, and
# RunPod mounts its network volume at /workspace owned by root. Everything the
# stack writes at run time goes to /workspace (models, caches, logs) or $HOME, and with
# STACK_UNTRUSTED_VOLUME=1 to /var/lib/stack only.
RUN groupadd --gid 10001 stack \
 && useradd --uid 10001 --gid stack --create-home --home-dir /home/stack --shell /bin/bash stack \
 && mkdir -p /workspace /var/lib/stack && chown stack:stack /workspace /var/lib/stack

# Models, voices and caches: the volume. HF_HOME matches the pods'.
ENV HF_HOME=/workspace/hf-cache
VOLUME /workspace
EXPOSE 8790

# CMD, not ENTRYPOINT: RunPod replaces CMD with the pod's start command.
CMD ["/opt/stack/scripts/docker-entrypoint.sh"]
