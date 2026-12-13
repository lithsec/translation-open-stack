# krama-stt: live Khmer text from krama (Nukthean/krama-asr-khmer-onnx, INT8 ONNX)
# on CPU, for Live Translation's TEST-ONLY "krama live" recogniser (server.py).
# Python 3.12: onnxruntime has no wheel for newer Pythons. No PyTorch: krama's
# own NumPy log-mel, onnxruntime for the encoder and for Silero VAD.
#
#   ./deploy.sh build     # Cloud Build -> Artifact Registry (private repository only)
#   ./deploy.sh deploy    # the krama-stt Cloud Run service, CPU only, scaled to zero
#   TTS=1 ./deploy.sh build   # also Fatiman-TTS-v2 for /speak (TEST ONLY; README \"Haitian voice\")
#   TTS=gpu ./deploy.sh build # the same with CUDA torch, for an L4 (README \"Several Haitian rooms on one L4\")
ARG BASE_IMAGE=python:3.12-slim-bookworm@sha256:34386ef0cb081344d7ec1c103ba398e6e9f64e9ab3a1509accc92a4e24a07258
FROM ${BASE_IMAGE}

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /opt/stt
ARG TTS=0
COPY requirements.txt requirements-tts.txt requirements-tts-gpu.txt ./
RUN pip install -r requirements.txt && \
    if [ "$TTS" = 1 ]; then pip install -r requirements-tts.txt; fi && \
    if [ "$TTS" = gpu ]; then pip install -r requirements-tts-gpu.txt; fi && pip check

RUN useradd --uid 10001 --create-home stt && mkdir -p /opt/models && chown stt /opt/models
COPY . ./
USER stt
ENV KRAMA_DIR=/opt/models/krama \
    SILERO_PATH=/opt/models/silero_vad.onnx \
    HF_HOME=/opt/models/hf
# The pinned krama snapshot (greedy files: no decoder) and Silero VAD v6.2 (MIT; the model Live Translation
# bundles, checked by hash), loaded and run once by the server's own code.
RUN python server.py --fetch && du -sh /opt/models/*
# TTS=1 (TEST ONLY): Fatiman-TTS-v2 at a pinned revision for /speak (fatiman_tts.py), loaded once at build.
ENV FATIMAN_DIR=/opt/models/fatiman
RUN if [ "$TTS" != 0 ]; then python server.py --fetch-tts && du -sh /opt/models/fatiman; fi

ENV HF_HUB_OFFLINE=1 \
    PORT=8080
EXPOSE 8080
CMD ["python", "server.py"]
