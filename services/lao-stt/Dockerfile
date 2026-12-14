# lao-stt: live Lao text from the FastConformer Lao streaming model (LuoYiSULIXAY/fastconformer-streaming-lao,
# CC-BY-4.0) on CPU, for Live Translation's TEST-ONLY "Lao live test service" (server.py, README.md). Built with
# LAO_GPU=1 the runtime has onnxruntime-gpu instead of onnxruntime, for the batch engine on an L4 (fc_batch.py,
# LAO_ENGINE=batch); the CPU engine still runs in that image.
#
# Two stages. The export stage installs NeMo 3.0 (CPU torch) only to turn the pinned .nemo into ONNX and to check
# the ONNX against NeMo's own stream (export_onnx.py). The runtime stage has no torch and no NeMo: onnxruntime,
# NumPy and websockets (fc_stream.py, server.py).
#
#   ./deploy.sh build     # Cloud Build -> Artifact Registry (private repository only)
#   ./deploy.sh deploy    # the lao-stt Cloud Run service, CPU only, scaled to zero
#   GPU=1 ./deploy.sh build / deploy   # the GPU image and its own service (lao-stt-gpu) on one L4
ARG BASE_IMAGE=python:3.12-slim-bookworm@sha256:34386ef0cb081344d7ec1c103ba398e6e9f64e9ab3a1509accc92a4e24a07258

FROM ${BASE_IMAGE} AS export
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/tmp/hf
WORKDIR /opt/export
RUN pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
COPY requirements-export.txt ./
RUN pip install -r requirements-export.txt
# The pinned .nemo and the card's streaming.py, staged by deploy.sh (the Hub repo is gated); checked by hash.
COPY model/ ./model/
COPY export_onnx.py fc_stream.py ./
RUN python export_onnx.py /opt/models/fc-lao ./model

FROM ${BASE_IMAGE}
ARG LAO_GPU=0
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /opt/stt
COPY requirements.txt requirements-gpu.txt ./
RUN if [ "$LAO_GPU" = 1 ]; then pip install -r requirements-gpu.txt; else pip install -r requirements.txt; fi && pip check

RUN useradd --uid 10001 --create-home stt && mkdir -p /opt/models && chown stt /opt/models
COPY --from=export --chown=stt /opt/models/fc-lao /opt/models/fc-lao
COPY server.py fc_stream.py fc_batch.py endpointer.py stack_auth.py ./
USER stt
ENV MODEL_DIR=/opt/models/fc-lao \
    SILERO_PATH=/opt/models/silero_vad.onnx
# Silero VAD v6.2 (MIT; the model Live Translation bundles, checked by hash), then one load and run of everything
# (on the CPU: the build has no GPU; the batch engine warms its CUDA shapes when the service starts).
RUN python server.py --fetch && python server.py --check && du -sh /opt/models/*

ENV PORT=8080
EXPOSE 8080
CMD ["python", "server.py"]
