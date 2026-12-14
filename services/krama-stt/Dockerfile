# krama-stt: live Khmer text from krama (Nukthean/krama-asr-khmer, bf16) on a GPU, every live stream's re-decodes
# batched (krama_batch.py), for Live Translation's TEST-ONLY "krama live" recogniser (server.py). GPU only since
# 2026-12-14: the CPU INT8 engine is retired. Python 3.12: onnxruntime (Silero VAD) has no wheel for newer Pythons.
# PyPI's torch for Linux bundles its CUDA 12.8 libraries, so the base needs no CUDA; the host gives the driver.
#
#   ./deploy.sh build     # Cloud Build -> Artifact Registry (private repository only)
#   ./deploy.sh deploy    # a Cloud Run service on one NVIDIA L4, scaled to zero
ARG BASE_IMAGE=python:3.12-slim-bookworm@sha256:34386ef0cb081344d7ec1c103ba398e6e9f64e9ab3a1509accc92a4e24a07258
FROM ${BASE_IMAGE}

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /opt/stt
COPY requirements.txt ./
RUN pip install -r requirements.txt && pip check

RUN useradd --uid 10001 --create-home stt && mkdir -p /opt/models && chown stt /opt/models
COPY . ./
USER stt
ENV KRAMA_PT_DIR=/opt/models/krama-pt \
    SILERO_PATH=/opt/models/silero_vad.onnx \
    HF_HOME=/opt/models/hf
# krama's pinned PyTorch snapshot (krama_batch.py) and Silero VAD v6.2 (MIT; the model Live Translation bundles,
# checked by hash). The build has no GPU: the model loads, warms and captures its CUDA graphs when the service starts.
RUN python server.py --fetch && du -sh /opt/models/*

ENV HF_HUB_OFFLINE=1 \
    PORT=8080
EXPOSE 8080
CMD ["python", "server.py"]
