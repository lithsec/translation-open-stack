# lowres-gpu: the low-resource languages' hearing engines on one GPU, behind one port (lowres.py). Layered on an
# omni-stt image, as omni-stt's Dockerfile.voices and duo/Dockerfile.duo are, so an image that carries a private
# fine-tuned card (deploy.sh build-ft) keeps it without a rebuild and without the weights leaving its registry:
#
#   omni    the base image's Omnilingual install and models; the server code replaced by this checkout's
#   krama   krama-stt (services/krama-stt) in its own virtual environment, its model fetched here
#
#   ./deploy.sh build      # Cloud Build: BASE_IMAGE -> lowres-gpu:<TAG> in the same private registry
#
# PRIVATE when BASE_IMAGE is (an omni-stt image with a fine-tuned card): build it only into a private Artifact
# Registry repository (deploy.sh refuses a public one). krama is cleared for testing only, so this image is
# private in any case.
#
# Build context (deploy.sh stage): omni/ (omni-stt's server files and the stack files it imports, as omni-stt's
# deploy.sh stages them), krama/ (krama-stt's server, engine, requirements and stack_auth.py), lowres.py.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

USER root

# krama's packages in their own virtual environment on top of the image's: torch 2.8.0 (the same build both use)
# and numpy come from the image, transformers 5.x (krama's Gemma4 audio tower) and the rest go into the venv, so
# omni keeps the transformers its voices were checked with. Its own step, before any code, so a code change
# reuses it.
COPY krama/requirements.txt /opt/krama/requirements.txt
RUN python -m venv --system-site-packages /opt/krama/venv \
 && /opt/krama/venv/bin/pip install --no-cache-dir -r /opt/krama/requirements.txt \
 && /opt/krama/venv/bin/python -c "import torch, transformers, onnxruntime, websockets; print('krama venv: torch', torch.__version__, 'transformers', transformers.__version__, 'onnxruntime', onnxruntime.__version__, 'websockets', websockets.__version__)" \
 && python -c "import transformers; print('omni keeps transformers', transformers.__version__)"

# krama's models: the pinned PyTorch snapshot and Silero VAD v6.2, by krama-stt's own --fetch (online for this
# step only). Kept apart from omni's under /opt/models/krama.
RUN mkdir -p /opt/models/krama && chown stt /opt/models/krama
COPY krama/ /opt/krama/
USER stt
ENV KRAMA_PT_DIR=/opt/models/krama/pt \
    SILERO_PATH=/opt/models/krama/silero_vad.onnx
RUN cd /opt/krama && HF_HUB_OFFLINE=0 HF_HOME=/opt/models/krama/hf /opt/krama/venv/bin/python server.py --fetch \
 && du -sh /opt/models/krama/*

# omni's server as of this checkout (the base may predate it; omni-stt's Dockerfile.voices does the same).
USER root
COPY omni/ /opt/stt/
COPY lowres.py /opt/lowres/lowres.py
USER stt

ENV PORT=8080 \
    ENGINES=omni,krama \
    HF_HUB_OFFLINE=1
EXPOSE 8080
CMD ["python", "/opt/lowres/lowres.py"]
