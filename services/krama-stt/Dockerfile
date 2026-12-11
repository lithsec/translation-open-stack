# krama-stt: live Khmer text from krama (Nukthean/krama-asr-khmer-onnx, INT8 ONNX)
# on CPU, for Live Translation's TEST-ONLY "krama live" recogniser (server.py), and
# Haitian Creole from Oswald-ASR-0.6-V2 (GGUF, Q8_0) on llama.cpp's server, for its
# TEST-ONLY "Oswald test service" (oswald_gguf.py).
# Python 3.12: onnxruntime has no wheel for newer Pythons. No PyTorch: krama's
# own NumPy log-mel, onnxruntime for the encoder and for Silero VAD.
#
#   ./deploy.sh build     # Cloud Build -> Artifact Registry (private repository only)
#   ./deploy.sh deploy    # the krama-stt Cloud Run service, CPU only, scaled to zero
ARG BASE_IMAGE=python:3.12-slim-bookworm@sha256:34386ef0cb081344d7ec1c103ba398e6e9f64e9ab3a1509accc92a4e24a07258

# llama.cpp's server at a pinned commit (Qwen3-ASR's audio projector, QWEN3A, is in it), static, CPU only,
# for any x86-64 with AVX2/FMA/F16C (not -march=native: Cloud Run's CPUs vary), no OpenMP (ggml's own threads).
FROM ${BASE_IMAGE} AS llama
ARG LLAMA_COMMIT=9a0a0c97b0614a1ac773eb3f7a5e36392bb3fea5
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends git cmake build-essential ca-certificates >/dev/null \
 && git clone -q https://github.com/ggml-org/llama.cpp.git /src && cd /src && git checkout -q "$LLAMA_COMMIT" \
 && cmake -B build -DCMAKE_BUILD_TYPE=Release -DLLAMA_CURL=OFF -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF \
      -DGGML_OPENMP=OFF -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON >/dev/null \
 && cmake --build build -j "$(nproc)" --target llama-server >/dev/null \
 && install -m 0755 build/bin/llama-server /usr/local/bin/llama-server && cp LICENSE /usr/local/share/LICENSE.llama.cpp.txt

FROM ${BASE_IMAGE}

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /opt/stt
COPY requirements.txt ./
RUN pip install -r requirements.txt && pip check

COPY --from=llama /usr/local/bin/llama-server /usr/local/bin/llama-server
COPY --from=llama /usr/local/share/LICENSE.llama.cpp.txt /usr/local/share/LICENSE.llama.cpp.txt

RUN useradd --uid 10001 --create-home stt && mkdir -p /opt/models && chown stt /opt/models
COPY . ./
USER stt
ENV KRAMA_DIR=/opt/models/krama \
    SILERO_PATH=/opt/models/silero_vad.onnx \
    OSWALD_DIR=/opt/models/oswald \
    HF_HOME=/opt/models/hf
# The pinned krama snapshot (greedy files: no decoder), Silero VAD v6.2 (MIT; the model Live Translation
# bundles, checked by hash) and Oswald's pinned GGUF files, loaded and run once by the server's own code.
RUN python server.py --fetch && du -sh /opt/models/*

ENV HF_HUB_OFFLINE=1 \
    PORT=8080
EXPOSE 8080
CMD ["python", "server.py"]
