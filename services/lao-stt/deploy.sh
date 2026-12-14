#!/usr/bin/env bash
# Build lao-stt and deploy it to Cloud Run on CPU only, scaled to zero.
# TEST ONLY (server.py, README.md): Live Translation's "Lao live test service" developer option.
#
#   export PROJECT=my-project
#   ./deploy.sh build       # Cloud Build -> Artifact Registry (a private repository: refuses a public registry)
#   ./deploy.sh deploy      # gcloud run deploy: CPU only, min 0 / max MAX_INSTANCES, 60 min requests
#   ./deploy.sh teardown    # delete the service (the image stays in the registry)
#
# GPU=1 (the batch engine, fc_batch.py; README "GPU engine"): build makes the LAO_GPU=1 image (tag <commit>-gpu);
# deploy makes its OWN service, SERVICE lao-stt-gpu by default, on one NVIDIA L4 (4 vCPU, 16 GiB, instance-based
# billing: ~$1.05 an hour while up, nothing once scaled to zero), min 0 / max MAX_INSTANCES (1), LAO_ENGINE=batch,
# STREAMS (48; 64 is the edge, README "GPU engine") connections (STT_MAX_CONNECTIONS; --concurrency 8 more, so the next gets the service's own 4429),
# LAO_GPU_MEM_GB (4) caps onnxruntime's CUDA arena so the L4 can be shared. It refuses SERVICE=lao-stt: that is
# the CPU service live rooms use, and a GPU revision there would change its template and billing.
#
# Credentials: omni-stt's own secrets (its deploy.sh), so the token Live Translation already holds for the
# Omnilingual service opens this one too: SECRET (omni-stt-token) as STT_TOKEN, SIGNING_SECRET (STT_SIGNING_KEY)
# and NONPROFIT_SECRET (STT_TOKEN_NONPROFIT) when set. RUN_SA (omni-stt-run@PROJECT) may read them.
#
# Sizing (README "Sizing and cost"): CPU (1) vCPU, MEMORY (2Gi), MAX_STREAMS (4) connections an instance takes
# (--concurrency and STT_MAX_CONNECTIONS), MAX_INSTANCES (2). A stream used 0.10-0.15 of a core on Cloud Run; the
# memory is the model (about 1 GB). Request-based billing (CPU only while a socket is open): an idle instance
# costs nothing before it scales to zero.
#
# build needs FC_LAO_DIR: a folder with the pinned fastconformer-streaming-lao.nemo and the model card's
# streaming.py (LuoYiSULIXAY/fastconformer-streaming-lao at the revision export_onnx.py pins; the repo is gated, so
# download them once with a Hugging Face login that has accepted its terms). Both are checked by hash here and again
# in the build.
#
# VARIANT (stock): the weights. "church-b" and "church-c" (silence-padded) are private fine-tunes for one
# congregation's own rooms (export_onnx.py VARIANTS): FC_LAO_DIR then holds fc-lao-<variant>.nemo, copied from the
# private training bucket, never from a public place. Deploy a variant as a tagged revision with no traffic first: NO_TRAFFIC_TAG=church-b ./deploy.sh deploy gives
# it its own URL (https://church-b---<service URL>) while the stock revision keeps 100% of traffic. Moving traffic is
# a separate, deliberate step (gcloud run services update-traffic), not done here.
#
# Optional: REGION (us-east4, beside omni-stt and krama-stt), REPO (omni-stt), REPO_REGION (REGION), SERVICE
# (lao-stt), TAG (default: the git commit), LAO_PREROLL_MS (the onset pre-roll, server.py's default when unset),
# LAO_ONSET_RESET, LAO_BLANK_PENALTY and LAO_FINAL_BEAM (server.py's settings; its defaults when unset: stock-fixed,
# the stock weights with the decoding fixes, is VARIANT=stock with LAO_BLANK_PENALTY=1,3,14 and LAO_FINAL_BEAM=0, the
# beam off: owner 2026-12-14, its ~1.1 s on finals is too much; see README "Stock with the fixes"), DEPLOY_FLAGS,
# DRY_RUN=1 (print, run nothing).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"

run() {
  if [ "${DRY_RUN:-0}" = 1 ]; then printf '+'; printf ' %q' "$@"; printf '\n'; else "$@"; fi
}

: "${PROJECT:?set PROJECT to the Google Cloud project id}"
REGION="${REGION:-us-east4}"
REPO="${REPO:-omni-stt}"
REPO_REGION="${REPO_REGION:-$REGION}"
GPU="${GPU:-0}"
[[ "$GPU" =~ ^[01]$ ]] || { echo "refusing: GPU must be 0 or 1" >&2; exit 3; }
if [ "$GPU" = 1 ]; then
  SERVICE="${SERVICE:-lao-stt-gpu}"
  TAG="${TAG:-$(git -C "$ROOT" rev-parse --short=12 HEAD 2>/dev/null || echo dev)-gpu}"
else
  SERVICE="${SERVICE:-lao-stt}"
  TAG="${TAG:-$(git -C "$ROOT" rev-parse --short=12 HEAD 2>/dev/null || echo dev)}"
fi
SECRET="${SECRET:-omni-stt-token}"
SIGNING_SECRET="${SIGNING_SECRET:-}"
NONPROFIT_SECRET="${NONPROFIT_SECRET:-}"
RUN_SA="${RUN_SA:-omni-stt-run@$PROJECT.iam.gserviceaccount.com}"
CPU="${CPU:-1}"
MEMORY="${MEMORY:-2Gi}"
MAX_STREAMS="${MAX_STREAMS:-4}"
if [ "$GPU" = 1 ]; then MAX_INSTANCES="${MAX_INSTANCES:-1}"; else MAX_INSTANCES="${MAX_INSTANCES:-2}"; fi
VARIANT="${VARIANT:-stock}"
STREAMS="${STREAMS:-48}"
LAO_GPU_MEM_GB="${LAO_GPU_MEM_GB:-4}"
[[ "$LAO_GPU_MEM_GB" =~ ^[0-9]+(\.[0-9]+)?$ ]] || { echo "refusing: LAO_GPU_MEM_GB must be a number" >&2; exit 3; }
NO_TRAFFIC_TAG="${NO_TRAFFIC_TAG:-}"
LAO_PREROLL_MS="${LAO_PREROLL_MS:-}"
[[ -z "$LAO_PREROLL_MS" || "$LAO_PREROLL_MS" =~ ^[0-9]+$ ]] || { echo "refusing: LAO_PREROLL_MS must be a number" >&2; exit 3; }
LAO_ONSET_RESET="${LAO_ONSET_RESET:-}"
LAO_BLANK_PENALTY="${LAO_BLANK_PENALTY:-}"
LAO_FINAL_BEAM="${LAO_FINAL_BEAM:-}"
[[ -z "$LAO_ONSET_RESET" || "$LAO_ONSET_RESET" =~ ^(auto|0|1)$ ]] || { echo "refusing: LAO_ONSET_RESET must be auto, 0 or 1" >&2; exit 3; }
[[ -z "$LAO_BLANK_PENALTY" || "$LAO_BLANK_PENALTY" =~ ^(auto|0|1|[0-9.]+,[0-9.]+,[0-9]+)$ ]] || { echo "refusing: LAO_BLANK_PENALTY must be auto, 0, 1 or <every>,<first>,<frames>" >&2; exit 3; }
[[ -z "$LAO_FINAL_BEAM" || "$LAO_FINAL_BEAM" =~ ^[0-9]+$ ]] || { echo "refusing: LAO_FINAL_BEAM must be a number" >&2; exit 3; }
# gcloud's --set-env-vars takes ^@^ as a custom separator, so a value may hold commas (LAO_BLANK_PENALTY).
ENV_VARS="^@^STT_MAX_CONNECTIONS=$MAX_STREAMS@DECODE_THREADS=$CPU${LAO_PREROLL_MS:+@LAO_PREROLL_MS=$LAO_PREROLL_MS}${LAO_ONSET_RESET:+@LAO_ONSET_RESET=$LAO_ONSET_RESET}${LAO_BLANK_PENALTY:+@LAO_BLANK_PENALTY=$LAO_BLANK_PENALTY}${LAO_FINAL_BEAM:+@LAO_FINAL_BEAM=$LAO_FINAL_BEAM}"
[[ "$VARIANT" =~ ^[a-z0-9-]+$ ]] || { echo "refusing: VARIANT must be a plain name" >&2; exit 3; }
[[ -z "$NO_TRAFFIC_TAG" || "$NO_TRAFFIC_TAG" =~ ^[a-z][a-z0-9-]{0,40}$ ]] || { echo "refusing: NO_TRAFFIC_TAG must be a revision tag" >&2; exit 3; }
IMAGE="$REPO_REGION-docker.pkg.dev/$PROJECT/$REPO/lao-stt:$TAG"

for v in CPU MAX_STREAMS MAX_INSTANCES STREAMS; do
  [[ "${!v}" =~ ^[0-9]+$ ]] || { echo "refusing: $v must be a number" >&2; exit 3; }
done
case "$IMAGE" in
  *ghcr.io*|*docker.io*|*quay.io*|*public.ecr.aws*) echo "refusing: $IMAGE names a public registry" >&2; exit 3 ;;
esac
[[ "$IMAGE" =~ ^[a-z0-9-]+-docker\.pkg\.dev/[a-z0-9-]+/[a-z0-9._-]+/lao-stt:[A-Za-z0-9._-]+$ ]] \
  || { echo "refusing: $IMAGE is not an Artifact Registry image" >&2; exit 3; }

SECRETS="STT_TOKEN=$SECRET:latest"
for pair in "STT_SIGNING_KEY=$SIGNING_SECRET" "STT_TOKEN_NONPROFIT=$NONPROFIT_SECRET"; do
  name="${pair#*=}"
  [ -z "$name" ] && continue
  [[ "$name" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "refusing: ${pair%%=*}'s secret name must be a plain Secret Manager name" >&2; exit 3; }
  SECRETS="$SECRETS,${pair%%=*}=$name:latest"
done

pinned_sha() {   # the hash export_onnx.py pins for a file
  sed -n "s/^$1 = \"\\([0-9a-f]\\{64\\}\\)\"$/\\1/p" "$HERE/export_onnx.py"
}

variant_file() {   # VARIANTS entry: "<name>": ("<file>", "<sha256>") -> "<file> <sha256>"
  sed -n "s/^    \"$1\": (\"\\([A-Za-z0-9._-]*\\)\", \"\\([0-9a-f]\\{64\\}\\)\"),$/\\1 \\2/p" "$HERE/export_onnx.py"
}

sha_of() {
  if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi
}

# The build context: this service, the stack's token check and the pinned model files, nothing else (no .git, no
# audio).
stage() {
  local dir
  : "${FC_LAO_DIR:?set FC_LAO_DIR to the folder with the model .nemo and streaming.py}"
  local model
  if [ "$VARIANT" = stock ]; then
    model="fastconformer-streaming-lao.nemo:$(pinned_sha MODEL_SHA256)"
  else
    model="$(variant_file "$VARIANT" | tr ' ' ':')"
    [ -n "$model" ] || { echo "refusing: no VARIANTS entry for $VARIANT in export_onnx.py" >&2; exit 3; }
  fi
  for pair in "$model" "streaming.py:$(pinned_sha CARD_SHA256)"; do
    f="$FC_LAO_DIR/${pair%%:*}"
    [ -f "$f" ] || { echo "refusing: $f is missing" >&2; exit 3; }
    [ "$(sha_of "$f")" = "${pair#*:}" ] || { echo "refusing: $f is not the pinned file" >&2; exit 3; }
  done
  dir="$(mktemp -d)"
  cp "$HERE/server.py" "$HERE/fc_stream.py" "$HERE/fc_batch.py" "$HERE/endpointer.py" "$HERE/export_onnx.py" \
     "$HERE/requirements.txt" "$HERE/requirements-gpu.txt" "$HERE/requirements-export.txt" "$HERE/Dockerfile" "$dir/"
  cp "$ROOT/server/stack_auth.py" "$dir/"
  mkdir "$dir/model"
  cp "$FC_LAO_DIR/${model%%:*}" "$FC_LAO_DIR/streaming.py" "$dir/model/"
  printf '%s\n' "$VARIANT" > "$dir/model/VARIANT"
  printf '%s' "$dir"
}

case "${1:-}" in
  build)
    ctx="$(stage)"
    # The export stage installs NeMo and torch: a larger builder than the default, and time for it.
    if [ "$GPU" = 1 ]; then
      # --tag takes no build argument: a config file with LAO_GPU=1 (and the same machine and timeout).
      printf 'steps:\n- name: gcr.io/cloud-builders/docker\n  args: [build, --build-arg, LAO_GPU=1, -t, "%s", .]\nimages: ["%s"]\noptions:\n  machineType: E2_HIGHCPU_8\ntimeout: 3600s\n' "$IMAGE" "$IMAGE" > "$ctx/cloudbuild.yaml"
      run gcloud builds submit "$ctx" --config "$ctx/cloudbuild.yaml" --project "$PROJECT" --region "$REPO_REGION"
    else
      run gcloud builds submit "$ctx" --tag "$IMAGE" --project "$PROJECT" --region "$REPO_REGION" \
        --machine-type e2-highcpu-8 --timeout 3600s
    fi
    rm -rf "$ctx"
    echo "built $IMAGE (deploy with TAG=$TAG ./deploy.sh deploy)"
    ;;
  deploy)
    if [ "$GPU" = 1 ]; then
      [ "$SERVICE" = lao-stt ] && { echo "refusing: lao-stt is the CPU service live rooms use; deploy the GPU engine as its own service (SERVICE, default lao-stt-gpu)" >&2; exit 3; }
      # --no-cpu-throttling: required with a GPU. --no-gpu-zonal-redundancy: cheaper and the smaller quota (as
      # omni-stt and krama-gpu). The startup probe allows 3 minutes (load, then every batch shape warmed on CUDA).
      GPU_ENV="${ENV_VARS%%@DECODE_THREADS=*}"
      GPU_ENV="${GPU_ENV/STT_MAX_CONNECTIONS=$MAX_STREAMS/STT_MAX_CONNECTIONS=$STREAMS}@LAO_ENGINE=batch@LAO_GPU_MEM_GB=$LAO_GPU_MEM_GB${ENV_VARS#*@DECODE_THREADS=$CPU}"
      run gcloud run deploy "$SERVICE" --project "$PROJECT" --region "$REGION" --image "$IMAGE" \
        --service-account "$RUN_SA" \
        --gpu 1 --gpu-type nvidia-l4 --no-gpu-zonal-redundancy \
        --cpu 4 --memory 16Gi --no-cpu-throttling --cpu-boost \
        --min-instances 0 --max-instances "$MAX_INSTANCES" \
        --concurrency $(( STREAMS + 8 )) --timeout 3600 --port 8080 \
        --startup-probe "tcpSocket.port=8080,initialDelaySeconds=0,periodSeconds=2,timeoutSeconds=2,failureThreshold=90" \
        --set-env-vars "$GPU_ENV" \
        --set-secrets "$SECRETS" \
        --labels "managed-by=lao-stt-deploy,testing-only=true,variant=$VARIANT,engine=batch" \
        ${NO_TRAFFIC_TAG:+--no-traffic --tag "$NO_TRAFFIC_TAG"} \
        --no-invoker-iam-check --quiet ${DEPLOY_FLAGS:-}
      exit 0
    fi
    # No --no-cpu-throttling: CPU is billed only while a socket is open, and all the work happens then.
    # --timeout 3600: Cloud Run's ceiling; the client opens a new socket before it (krama.ts rotates).
    # --no-invoker-iam-check: the service checks omni-stt's token itself (a WebSocket client cannot attach a
    # Google identity token).
    run gcloud run deploy "$SERVICE" --project "$PROJECT" --region "$REGION" --image "$IMAGE" \
      --service-account "$RUN_SA" \
      --cpu "$CPU" --memory "$MEMORY" --cpu-boost \
      --min-instances 0 --max-instances "$MAX_INSTANCES" \
      --concurrency "$MAX_STREAMS" --timeout 3600 --port 8080 \
      --startup-probe "tcpSocket.port=8080,initialDelaySeconds=0,periodSeconds=2,timeoutSeconds=2,failureThreshold=90" \
      --set-env-vars "$ENV_VARS" \
      --set-secrets "$SECRETS" \
      --labels "managed-by=lao-stt-deploy,testing-only=true,variant=$VARIANT" \
      ${NO_TRAFFIC_TAG:+--no-traffic --tag "$NO_TRAFFIC_TAG"} \
      --no-invoker-iam-check --quiet ${DEPLOY_FLAGS:-}
    ;;
  teardown)
    run gcloud run services delete "$SERVICE" --project "$PROJECT" --region "$REGION" --quiet
    ;;
  *)
    sed -n '2,/^set -euo/p' "$0" | sed '$d'
    exit 2
    ;;
esac
